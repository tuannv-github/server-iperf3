#!/usr/bin/env python3
"""iPerf3 Server Console — MCP interface (streamable HTTP).

Exposes the server-management actions as MCP tools. It is a thin client of the
REST API (default http://127.0.0.1:8080) rather than importing the process
supervisor, so there is exactly ONE supervisor (in the web container) even
though web and MCP run as separate processes.

Served at http://<host>:8765/mcp. Run: python -m app.mcp_server
"""
import json
import os
import urllib.request
from typing import Optional

from fastmcp import FastMCP

BASE = os.environ.get("CONSOLE_API", "http://127.0.0.1:8080").rstrip("/")
mcp = FastMCP("iPerf3 Server Console")


def _req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except Exception:
            raise RuntimeError("HTTP %s: %s" % (e.code, e.reason))


@mcp.tool()
def list_servers() -> list:
    """List all managed iperf3 servers with status, bind, PID and connected clients."""
    return _req("GET", "/api/servers")


@mcp.tool()
def get_server(port: int) -> dict:
    """Get full status of the iperf3 server on the given port."""
    return _req("GET", "/api/servers/%d" % port)


@mcp.tool()
def create_server(port: int, bind: str = "0.0.0.0") -> dict:
    """Create and start a new iperf3 -s server. bind=0.0.0.0 for all interfaces, or a local IP."""
    return _req("POST", "/api/servers", {"port": port, "bind": bind})


@mcp.tool()
def deploy_servers(start_port: int = 5201, count: int = 1, bind: str = "0.0.0.0") -> dict:
    """Deploy `count` iperf3 servers starting at start_port (skips ports already in use)."""
    return _req("POST", "/api/servers/bulk", {"start_port": start_port, "count": count, "bind": bind})


@mcp.tool()
def delete_server(port: int) -> dict:
    """Stop and remove the iperf3 server on the given port."""
    return _req("DELETE", "/api/servers/%d" % port)


@mcp.tool()
def undeploy_all() -> dict:
    """Stop and remove ALL iperf3 servers."""
    return _req("DELETE", "/api/servers")


@mcp.tool()
def server_action(port: int, action: str) -> dict:
    """Control a server: action is 'start', 'stop' or 'restart'."""
    return _req("POST", "/api/servers/%d/action" % port, {"action": action})


@mcp.tool()
def list_connections(port: int) -> dict:
    """List client connections currently established to the server on the given port."""
    return _req("GET", "/api/servers/%d/connections" % port)


@mcp.tool()
def disconnect(port: int, peer: Optional[str] = None) -> dict:
    """Close a client connection. Give peer='ip:port' for one, or omit to drop ALL on that server."""
    return _req("POST", "/api/servers/%d/disconnect" % port, {"peer": peer})


@mcp.tool()
def get_logs(port: int, lines: int = 60) -> str:
    """Return the last N log lines of the server on the given port."""
    return _req("GET", "/api/servers/%d/logs?lines=%d" % (port, lines)).get("log", "")


@mcp.tool()
def list_interfaces() -> list:
    """List host interfaces/IPs an iperf3 server can bind to (plus 0.0.0.0 = all)."""
    return _req("GET", "/api/interfaces").get("interfaces", [])


if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8765, path="/mcp")
