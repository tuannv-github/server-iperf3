# server-iperf3 — iPerf3 Server Console

Manage multiple `iperf3 -s` servers on a host via a web console, a RESTful API
(with Swagger docs), and an MCP interface. Runs on `server-iperf3`
(10.1.101.153) in the FCCLab lab.

## Components
- **Web console** — `http://<host>:8080` (NeuroRAN-styled): add/remove servers,
  start/stop/restart, pick bind interface + port, see & close client
  connections, tail logs.
- **REST API** — resourced under `/api/servers`; interactive docs at **`/docs`**
  (Swagger UI), `/redoc`, schema `/openapi.json`.
- **MCP** — streamable HTTP at `http://<host>:8765/mcp`, same actions as tools.

Each managed server is a systemd template instance `iperf3@<port>.service`; its
bind args live in `/opt/iperf3-console/servers/<port>.env` (`IPERF3_ARGS=...`).

## Layout
```
app/manage.py      shared management logic (single source of truth)
app/main.py        FastAPI REST API + serves the web UI
app/mcp_server.py  MCP server (FastMCP, streamable HTTP :8765)
app/static/        web console (index.html)
systemd/           iperf3@.service (template), iperf3-web.service, iperf3-mcp.service
deploy.sh          install/update on the host (idempotent)
```

## Deploy / update (on the host)
```bash
./deploy.sh
```
Installs iperf3 + a Python venv, syncs to `/opt/iperf3-console`, installs the
systemd units, and enables `iperf3@5201`, `iperf3-web`, `iperf3-mcp`.

## API examples
```bash
curl localhost:8080/api/servers                                   # list
curl -X POST localhost:8080/api/servers -H 'Content-Type: application/json' \
     -d '{"port":5202,"bind":"0.0.0.0"}'                          # create
curl -X POST localhost:8080/api/servers/5202/action -H 'Content-Type: application/json' \
     -d '{"action":"restart"}'
curl -X POST localhost:8080/api/servers/5202/disconnect -H 'Content-Type: application/json' \
     -d '{}'                                                       # drop all clients
curl -X DELETE localhost:8080/api/servers/5202                     # remove
```

## Test against a server
```bash
iperf3 -c <host> -p 5201
```
