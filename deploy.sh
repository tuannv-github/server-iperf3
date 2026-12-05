#!/usr/bin/env bash
# Deploy the iPerf3 Server Console as Docker containers (host networking).
# iperf3 servers run as supervised processes INSIDE the console container.
# Idempotent. Run on the host.
set -euo pipefail
cd "$(dirname "$0")"

# docker may need sudo unless the user is in the docker group
if docker info >/dev/null 2>&1; then SUDO=""; else SUDO="sudo"; fi
DC="$SUDO docker compose"
$DC version >/dev/null 2>&1 || DC="$SUDO docker-compose"   # fall back to v1

# --- retire any legacy host systemd deployment (frees ports 8080/8765/5201..) ---
# NB: capture into a var — `... | grep -q` under `pipefail` reports failure via
# SIGPIPE even on a match, which would wrongly skip this block.
legacy="$(systemctl list-unit-files 2>/dev/null | grep -E '^iperf3-(web|mcp)\.service|^iperf3@\.service' || true)"
if [ -n "$legacy" ]; then
  echo "==> retiring legacy host systemd services"
  sudo systemctl disable --now iperf3-web.service iperf3-mcp.service 2>/dev/null || true
  for u in $(systemctl list-units --all --plain --no-legend 'iperf3@*' 2>/dev/null | awk '{print $1}'); do
    sudo systemctl stop "$u" 2>/dev/null || true
    sudo systemctl reset-failed "$u" 2>/dev/null || true
  done
  sudo rm -f /etc/systemd/system/iperf3@.service \
             /etc/systemd/system/iperf3-web.service \
             /etc/systemd/system/iperf3-mcp.service
  sudo rm -rf /opt/iperf3-console 2>/dev/null || true
  sudo systemctl daemon-reload
fi

echo "==> build"
$DC build

echo "==> up"
$DC up -d

sleep 4
echo "==> status"
$DC ps
IP=$(hostname -I | awk '{print $1}')
echo
echo "DONE."
echo "  Console  : http://$IP:8080   (Swagger /docs)"
echo "  MCP       : http://$IP:8765/mcp"
echo "  default pool seeded on first run: BASE_PORT..+NUM_PORTS (see docker-compose.yml)"
echo "  test      : iperf3 -c $IP -p 5201"
