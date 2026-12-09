#!/usr/bin/env bash
# Start the FastAPI backend on http://localhost:8000 (Swagger at /docs).
# Creates backend/venv, installs requirements when they change, applies
# migrations, then runs Uvicorn. Never installs Python packages globally.
set -Eeuo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/lib.sh"
trap 'die "backend.sh failed on line $LINENO"' ERR

ensure_env_file
load_env
setup_backend
trap - ERR

port=$(backend_port)
host="${BACKEND_HOST:-127.0.0.1}"
if port_in_use "$port"; then
  die "Port $port is already in use. Stop the other process (./stop.sh) or set BACKEND_PORT in .env."
fi

echo
ok "Backend starting"
echo "    API:      http://localhost:$port"
echo "    Swagger:  http://localhost:$port/docs"
echo "    ReDoc:    http://localhost:$port/redoc"
echo "    Database: ${DATABASE_URL:-sqlite (backend/data/dashboard.db)}" | sed -E 's#(://[^:]+:)[^@]+@#\1****@#'
echo

reload_args=()
if [ "${BACKEND_RELOAD:-true}" = "true" ]; then reload_args=(--reload --reload-dir app); fi
exec python -m uvicorn app.main:app --host "$host" --port "$port" ${reload_args[@]+"${reload_args[@]}"}
