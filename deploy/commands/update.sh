#!/bin/bash
# Runs on the server as root, through the diplomacy-web-update SSM document.
set -euo pipefail
cd /opt/diplomacy-web

as_app() { sudo -u diplomacy -H "$@"; }

deploy() {
  as_app git reset --hard --quiet "$1"
  as_app /usr/local/bin/uv sync --frozen --no-dev --quiet
  systemctl restart diplomacy-web
  for _ in $(seq 15); do
    sleep 2
    if curl -fs -m 5 -o /dev/null http://127.0.0.1:5050/; then return 0; fi
  done
  return 1
}

old=$(as_app git rev-parse HEAD)
if [ -f /var/lib/diplomacy-web/game.db ]; then /usr/local/bin/diplomacy-web backup; fi
as_app git fetch --quiet origin main
if deploy origin/main; then
  echo "Updated to $(as_app git rev-parse --short HEAD)"
else
  echo "The new version didn't start, so going back to ${old:0:7}" >&2
  deploy "$old" || echo "The old version didn't start either" >&2
  exit 1
fi
