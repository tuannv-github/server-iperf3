#!/usr/bin/env python3
"""iPerf3 Server Console — MCP interface (streamable HTTP).

Exposes the same multi-server management actions as the REST API, as MCP tools,
so an MCP client (e.g. Claude) can list/create/control iperf3 servers.
Served at http://<host>:8765/mcp. Reuses app.manage (single source of truth).

Run: python -m app.mcp_server   (systemd: iperf3-mcp.service)
"""
from typing import Optional

from fastmcp import FastMCP

from app import manage

mcp = FastMCP("iPerf3 Server Console")


@mcp.tool()
def list_servers() -> list:
    """List all managed iperf3 servers with status, bind, PID and connected clients."""
    return manage.list_servers()


@mcp.tool()
def get_server(port: int) -> dict:
    """Get full status of the iperf3 server on the given port."""
    if manage.read_instance(port) is None:
        raise ValueError("no server on port %d" % port)
    return manage.status(port)


@mcp.tool()
def create_server(port: int, bind: str = "0.0.0.0") -> dict:
    """Create and start a new iperf3 -s server. bind=0.0.0.0 for all interfaces, or a local IP."""
    return manage.create_server(port, bind)


@mcp.tool()
def deploy_servers(start_port: int = 5201, count: int = 1, bind: str = "0.0.0.0") -> dict:
    """Deploy `count` iperf3 servers starting at start_port (skips ports already in use)."""
    return manage.create_many(start_port, count, bind)


@mcp.tool()
def delete_server(port: int) -> dict:
    """Stop and remove the iperf3 server on the given port."""
    return manage.delete_server(port)


@mcp.tool()
def undeploy_all() -> dict:
    """Stop and remove ALL iperf3 servers."""
    return manage.delete_all()


@mcp.tool()
def server_action(port: int, action: str) -> dict:
    """Control a server: action is 'start', 'stop' or 'restart'."""
    return manage.server_action(port, action)


@mcp.tool()
def list_connections(port: int) -> dict:
    """List client connections currently established to the server on the given port."""
    peers = manage.connected_clients(port)
    return {"port": port, "clients": peers, "client_count": len(peers)}


@mcp.tool()
def disconnect(port: int, peer: Optional[str] = None) -> dict:
    """Close a client connection. Give peer='ip:port' for one, or omit to drop ALL on that server."""
    return manage.disconnect(port, peer)


@mcp.tool()
def get_logs(port: int, lines: int = 60) -> str:
    """Return the last N journal log lines of the server on the given port."""
    if manage.read_instance(port) is None:
        raise ValueError("no server on port %d" % port)
    return manage.logs(port, lines)


@mcp.tool()
def list_interfaces() -> list:
    """List host interfaces/IPs an iperf3 server can bind to (plus 0.0.0.0 = all)."""
    return manage.host_interfaces()


if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8765, path="/mcp")
