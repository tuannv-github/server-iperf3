#!/usr/bin/env python3
"""iPerf3 Server Console — REST API + web UI.

A management API for running MULTIPLE iperf3 -s server instances on this box
(each a systemd `iperf3@<port>.service`). Interactive API docs (Swagger UI) are
served at /docs, ReDoc at /redoc, and the OpenAPI schema at /openapi.json.

The same operations are exposed over MCP by app.mcp_server (streamable HTTP).
All logic lives in app.manage so REST and MCP stay in lockstep.
"""
import asyncio
import os
from typing import Optional, List

from fastapi import FastAPI, Path, Query, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import manage

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

tags_metadata = [
    {"name": "servers", "description": "Create, list, control and delete iperf3 server instances."},
    {"name": "connections", "description": "Inspect and close client connections on a server."},
    {"name": "system", "description": "Host interfaces, iperf3 version and health."},
]

app = FastAPI(
    title="iPerf3 Server Console API",
    version="1.0.0",
    description=("Manage multiple `iperf3 -s` servers in this container. "
                 "Each server is a supervised child process (restart-on-exit). "
                 "The same actions are available over MCP (streamable HTTP on :8765/mcp)."),
    openapi_tags=tags_metadata,
)


@app.on_event("startup")
def _start_supervisor():
    manage.start_supervisor()


# ---- schemas --------------------------------------------------------------
class ServerCreate(BaseModel):
    port: int = Field(..., ge=1, le=65535, examples=[5201])
    bind: str = Field("0.0.0.0", description="Interface IP to bind, or 0.0.0.0 for all",
                      examples=["0.0.0.0"])


class ActionReq(BaseModel):
    action: str = Field(..., description="start | stop | restart", examples=["restart"])


class DisconnectReq(BaseModel):
    peer: Optional[str] = Field(None, description="Client 'ip:port' to close; omit to drop ALL")


def _err(e: Exception):
    raise HTTPException(status_code=400, detail=str(e))


# ---- servers --------------------------------------------------------------
@app.get("/api/servers", tags=["servers"], summary="List all iperf3 servers")
def list_servers():
    return manage.list_servers()


@app.post("/api/servers", tags=["servers"], summary="Create & start a new server", status_code=201)
def create_server(req: ServerCreate):
    try:
        return manage.create_server(req.port, req.bind)
    except ValueError as e:
        _err(e)


class BulkCreate(BaseModel):
    start_port: int = Field(5201, ge=1, le=65535, examples=[5201])
    count: int = Field(1, ge=1, le=256, examples=[16])
    bind: str = Field("0.0.0.0", examples=["0.0.0.0"])


@app.post("/api/servers/bulk", tags=["servers"], summary="Deploy N servers from a start port")
def bulk_create(req: BulkCreate):
    try:
        return manage.create_many(req.start_port, req.count, req.bind)
    except ValueError as e:
        _err(e)


@app.delete("/api/servers", tags=["servers"], summary="Undeploy ALL servers")
def undeploy_all():
    return manage.delete_all()


@app.get("/api/servers/{port}", tags=["servers"], summary="Get one server's status")
def get_server(port: int = Path(..., ge=1, le=65535)):
    if manage.read_instance(port) is None:
        raise HTTPException(404, "no server on port %d" % port)
    return manage.status(port)


@app.delete("/api/servers/{port}", tags=["servers"], summary="Stop & remove a server")
def delete_server(port: int = Path(..., ge=1, le=65535)):
    try:
        return manage.delete_server(port)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/servers/{port}/action", tags=["servers"], summary="start / stop / restart")
def server_action(req: ActionReq, port: int = Path(..., ge=1, le=65535)):
    try:
        return manage.server_action(port, req.action)
    except ValueError as e:
        _err(e)


# ---- connections ----------------------------------------------------------
@app.get("/api/servers/{port}/connections", tags=["connections"],
         summary="List clients connected to a server")
def connections(port: int = Path(..., ge=1, le=65535)):
    if manage.read_instance(port) is None:
        raise HTTPException(404, "no server on port %d" % port)
    peers = manage.connected_clients(port)
    return {"port": port, "clients": peers, "client_count": len(peers)}


@app.post("/api/servers/{port}/disconnect", tags=["connections"],
          summary="Close one client (peer) or all (omit peer)")
def disconnect(req: DisconnectReq, port: int = Path(..., ge=1, le=65535)):
    try:
        return manage.disconnect(port, req.peer)
    except ValueError as e:
        _err(e)


@app.get("/api/servers/{port}/logs", tags=["connections"], summary="Tail the server's journal log")
def server_logs(port: int = Path(..., ge=1, le=65535), lines: int = Query(60, ge=1, le=500)):
    if manage.read_instance(port) is None:
        raise HTTPException(404, "no server on port %d" % port)
    return {"port": port, "log": manage.logs(port, lines)}


# ---- system ---------------------------------------------------------------
@app.get("/api/interfaces", tags=["system"], summary="Bindable host interfaces")
def interfaces():
    return {"interfaces": manage.host_interfaces()}


@app.get("/api/health", tags=["system"], summary="Health & iperf3 version")
def health():
    return {"ok": True, "hostname": os.uname().nodename,
            "iperf3": manage.iperf3_version(), "servers": len(manage.list_ports())}


# ---- WebSocket streams (server -> console) --------------------------------
@app.websocket("/ws/servers")
async def ws_servers(ws: WebSocket):
    """Push the full server list (status + connections) every ~2s."""
    await ws.accept()
    loop = asyncio.get_event_loop()
    try:
        while True:
            servers = await loop.run_in_executor(None, manage.list_servers)
            await ws.send_json({"type": "servers", "servers": servers})
            await asyncio.sleep(2)
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:
        try:
            await ws.close()
        except Exception:
            pass


@app.websocket("/ws/logs/{port}")
async def ws_logs(ws: WebSocket, port: int):
    """Stream a server's journal live (journalctl -f) line by line."""
    await ws.accept()
    if manage.read_instance(port) is None:
        await ws.send_json({"type": "error", "message": "no server on port %d" % port})
        await ws.close()
        return
    logf = manage.log_file(port)
    proc = await asyncio.create_subprocess_exec(
        "tail", "-n", "40", "-F", logf,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            await ws.send_json({"type": "log", "port": port,
                                "line": line.decode("utf-8", "replace").rstrip()})
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception:
        pass
    finally:
        try:
            proc.kill()
        except Exception:
            pass


# ---- UI -------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


app.mount("/", StaticFiles(directory=STATIC), name="static")
