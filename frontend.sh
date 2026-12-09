#!/usr/bin/env bash
# Start the Vite development server (default http://localhost:5173).
# Installs node_modules only when package-lock.json changed. API calls go to
# the backend through Vite's proxy (VITE_BACKEND_URL, default http://localhost:8000).
set -Eeuo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/lib.sh"
trap 'die "frontend.sh failed on line $LINENO"' ERR

ensure_env_file
load_env
setup_frontend
trap - ERR

port=$(frontend_port)
if port_in_use "$port"; then
  die "Port $port is already in use. Stop the other process (./stop.sh) or set VITE_PORT in .env."
fi
if ! port_in_use "$(backend_port)"; then
  warn "The backend is not running on port $(backend_port) yet. Start it with ./backend.sh in another terminal."
fi

echo
ok "Frontend starting"
echo "    Dashboard: http://localhost:$port"
echo "    API proxy: /api -> ${VITE_BACKEND_URL:-http://localhost:$(backend_port)}"
echo
exec npx vite --port "$port" --strictPort
