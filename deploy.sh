#!/usr/bin/env bash
# Deploy the iPerf3 Server Console (multi-server mgmt + REST + Swagger + MCP).
# Run ON the VM as a sudoer. Idempotent.
set -euo pipefail

APP_DIR=/opt/iperf3-console
WEB_USER=fcp
SRC="$(cd "$(dirname "$0")" && pwd)"

echo "==> packages (iperf3, python venv)"
export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -y
sudo apt-get install -y iperf3 python3-venv python3-pip

echo "==> syncing app to $APP_DIR"
sudo mkdir -p "$APP_DIR" "$APP_DIR/servers"
sudo cp -r "$SRC/app" "$APP_DIR/"
sudo cp "$SRC/requirements.txt" "$APP_DIR/"
sudo chown -R "$WEB_USER":"$WEB_USER" "$APP_DIR"

echo "==> python venv + deps"
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  sudo -u "$WEB_USER" python3 -m venv "$APP_DIR/.venv"
fi
sudo -u "$WEB_USER" "$APP_DIR/.venv/bin/pip" install --upgrade pip -q
sudo -u "$WEB_USER" "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

echo "==> systemd units"
sudo cp "$SRC/systemd/iperf3@.service"     /etc/systemd/system/
sudo cp "$SRC/systemd/iperf3-web.service"  /etc/systemd/system/
sudo cp "$SRC/systemd/iperf3-mcp.service"  /etc/systemd/system/
sudo systemctl daemon-reload

# --- migrate a legacy single-server unit (iperf3-server.service on :5201) ---
if systemctl list-unit-files | grep -q '^iperf3-server.service'; then
  echo "==> migrating legacy iperf3-server.service -> iperf3@5201"
  sudo systemctl disable --now iperf3-server.service || true
  sudo rm -f /etc/systemd/system/iperf3-server.service /opt/iperf3-console/server.env
  sudo systemctl daemon-reload
fi

# --- ensure the default server pool exists (16 ports: BASE_PORT .. +15) ---
BASE_PORT="${BASE_PORT:-5201}"
NUM_PORTS="${NUM_PORTS:-16}"
echo "==> default server pool: ${NUM_PORTS} ports from ${BASE_PORT}"
for ((p=BASE_PORT; p<BASE_PORT+NUM_PORTS; p++)); do
  if [ ! -f "$APP_DIR/servers/$p.env" ]; then
    echo "IPERF3_ARGS=-s -p $p" | sudo tee "$APP_DIR/servers/$p.env" >/dev/null
    sudo chown "$WEB_USER":"$WEB_USER" "$APP_DIR/servers/$p.env"
  fi
  sudo systemctl enable "iperf3@$p.service" >/dev/null 2>&1 || true
  sudo systemctl reset-failed "iperf3@$p.service" 2>/dev/null || true
  sudo systemctl restart "iperf3@$p.service"
done

echo "==> web + mcp services (restart to load updated code)"
sudo systemctl enable iperf3-web.service iperf3-mcp.service
sudo systemctl restart iperf3-web.service
sudo systemctl restart iperf3-mcp.service

sleep 2
echo "==> status"
systemctl --no-pager --lines=0 status 'iperf3@5201.service' iperf3-web.service iperf3-mcp.service || true
IP=$(hostname -I | awk '{print $1}')
echo
echo "DONE."
echo "  Console   : http://$IP:8080"
echo "  API docs  : http://$IP:8080/docs   (Swagger)   ·   /redoc   ·   /openapi.json"
echo "  MCP        : http://$IP:8765/mcp   (streamable HTTP)"
echo "  default pool  : ${NUM_PORTS} servers on ports ${BASE_PORT}..$((BASE_PORT+NUM_PORTS-1))  (e.g. iperf3 -c $IP -p ${BASE_PORT})"
