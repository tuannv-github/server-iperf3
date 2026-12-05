#!/usr/bin/env bash
# Undeploy the iPerf3 Server Console containers.
#   ./undeploy.sh        stop + remove containers (keeps the state/log volume)
#   ./undeploy.sh --wipe  also remove the iperf3-data volume (desired state + logs)
set -euo pipefail
cd "$(dirname "$0")"

if docker info >/dev/null 2>&1; then SUDO=""; else SUDO="sudo"; fi
DC="$SUDO docker compose"
$DC version >/dev/null 2>&1 || DC="$SUDO docker-compose"

if [ "${1:-}" = "--wipe" ]; then
  echo "==> down + remove volume (wipes desired state + logs)"
  $DC down -v
else
  echo "==> down (keeping iperf3-data volume)"
  $DC down
  echo "note: state/logs volume kept; re-run deploy.sh to bring it back, or ./undeploy.sh --wipe to clear."
fi
