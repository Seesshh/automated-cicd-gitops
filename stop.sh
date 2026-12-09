#!/usr/bin/env bash
# Stop the backend and frontend started by run.sh (or found on their ports).
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/lib.sh"
load_env

stop_pid() {
  local name=$1 pid=$2
  kill -0 "$pid" 2>/dev/null || return 0
  # Signal the whole process group (uvicorn reloader, npm -> vite children).
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
  for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  if kill -0 "$pid" 2>/dev/null; then kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; fi
  ok "Stopped $name (pid $pid)"
}

stopped=false
for name in frontend backend; do
  pidfile="$RUN_DIR/$name.pid"
  if [ -f "$pidfile" ]; then
    stop_pid "$name" "$(cat "$pidfile")"
    rm -f "$pidfile"
    stopped=true
  fi
done

# Processes started in separate terminals (./backend.sh, ./frontend.sh) have no
# pid file; find them by port when lsof is available.
if command -v lsof >/dev/null 2>&1; then
  for port in "$(backend_port)" "$(frontend_port)"; do
    for pid in $(lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null); do
      cmd=$(ps -o command= -p "$pid" 2>/dev/null || true)
      case "$cmd" in
        *uvicorn*|*vite*|*node*) kill -TERM "$pid" 2>/dev/null && ok "Stopped process on port $port (pid $pid)" && stopped=true ;;
        *) warn "Port $port is used by another program (pid $pid); left running." ;;
      esac
    done
  done
fi
[ "$stopped" = true ] || info "Nothing was running."
exit 0
