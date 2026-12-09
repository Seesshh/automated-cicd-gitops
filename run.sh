#!/usr/bin/env bash
# Start backend and frontend together. Logs go to .run/*.log.
#   ./run.sh        start both and follow the logs; Ctrl+C stops both
#   ./run.sh -d     start both in the background; stop later with ./stop.sh
set -Eeuo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/lib.sh"

detach=false
if [ "${1:-}" = "-d" ] || [ "${1:-}" = "--detach" ]; then detach=true; fi

ensure_env_file
load_env
mkdir -p "$RUN_DIR"
for name in backend frontend; do
  if [ -f "$RUN_DIR/$name.pid" ] && kill -0 "$(cat "$RUN_DIR/$name.pid")" 2>/dev/null; then
    die "$name is already running (pid $(cat "$RUN_DIR/$name.pid")). Use ./stop.sh first."
  fi
done
# Install/migrate in the foreground so errors are visible here.
( setup_backend )
( setup_frontend )

set -m   # give each background job its own process group, so stop.sh can stop its children too
"$ROOT_DIR/backend.sh" > "$RUN_DIR/backend.log" 2>&1 &
echo $! > "$RUN_DIR/backend.pid"

info "Waiting for the backend to become ready"
ready=false
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$(backend_port)/healthz/ready" >/dev/null 2>&1; then ready=true; break; fi
  kill -0 "$(cat "$RUN_DIR/backend.pid")" 2>/dev/null || break
  sleep 1
done
if [ "$ready" != true ]; then
  tail -n 30 "$RUN_DIR/backend.log" >&2 || true
  "$ROOT_DIR/stop.sh" >/dev/null 2>&1 || true
  die "The backend did not start; its log is above (.run/backend.log)."
fi
ok "Backend ready"

"$ROOT_DIR/frontend.sh" > "$RUN_DIR/frontend.log" 2>&1 &
echo $! > "$RUN_DIR/frontend.pid"
for _ in $(seq 1 60); do
  port_in_use "$(frontend_port)" && break
  kill -0 "$(cat "$RUN_DIR/frontend.pid")" 2>/dev/null || { tail -n 30 "$RUN_DIR/frontend.log" >&2; "$ROOT_DIR/stop.sh" >/dev/null 2>&1; die "The frontend did not start (.run/frontend.log)."; }
  sleep 1
done
set +m

echo
ok "Both services are running"
echo "    Dashboard: http://localhost:$(frontend_port)"
echo "    API docs:  http://localhost:$(backend_port)/docs"
echo "    Logs:      .run/backend.log, .run/frontend.log"
if [ "$detach" = true ]; then
  echo "    Stop with: ./stop.sh"
  exit 0
fi
echo "    Press Ctrl+C to stop both."
trap '"$ROOT_DIR/stop.sh"; exit 0' INT TERM
tail -n 0 -f "$RUN_DIR/backend.log" "$RUN_DIR/frontend.log" &
wait $!
