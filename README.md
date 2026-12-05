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

Runs as **Docker containers with host networking**. The iperf3 servers are
supervised **child processes inside the console container** (not host systemd);
each is `iperf3 -s -p <port> [-B <ip>]`, kept alive by a background supervisor,
with desired state + per-port logs persisted on a Docker volume.

## Layout
```
app/manage.py        process supervisor (single source of truth)
app/main.py          FastAPI REST API + WebSocket streams + serves the web UI
app/mcp_server.py    MCP server (FastMCP, streamable HTTP :8765) — thin REST client
app/static/          web console (index.html)
Dockerfile           image: python + iperf3 + iproute2
docker-compose.yml   two services (console :8080, mcp :8765), network_mode host
deploy.sh            build + up (retires any legacy host-systemd deployment)
undeploy.sh          down  (--wipe also removes the state/log volume)
```

## Deploy / update (on the host)
```bash
./deploy.sh           # docker compose build && up -d
./undeploy.sh         # docker compose down (keeps volume)
./undeploy.sh --wipe  # also wipe desired-state + logs volume
```
Host networking means the iperf3 ports + `:8080` + `:8765` are on the host IP.
`NET_ADMIN` is granted so per-client `ss -K` close works. The default pool
(`BASE_PORT`/`NUM_PORTS` in docker-compose.yml) is seeded on first run.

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
iperf3 -c <host> -p 5201          # TCP
iperf3 -c <host> -p 5201 -u -b 500M   # UDP (reports jitter + loss)
```

## Unit tests
Fast suite (no real iperf3 spawned — the supervisor + shell calls are mocked):
```bash
pip install -r requirements-dev.txt
pytest                      # 15 tests: supervisor logic + REST API
```
Or inside the running container:
```bash
docker exec iperf3-console pip install -q pytest
docker cp tests iperf3-console:/app/tests && docker cp pytest.ini iperf3-console:/app/
docker exec -w /app iperf3-console python -m pytest
```
