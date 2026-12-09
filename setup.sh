#!/usr/bin/env bash
# One-time (and idempotent) setup: checks prerequisites, creates .env,
# installs backend and frontend dependencies, and migrates the database.
set -Eeuo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/lib.sh"
trap 'die "setup.sh failed on line $LINENO"' ERR

info "Checking prerequisites"
py=$(find_python) || die "Python 3.$MIN_PYTHON_MINOR+ is required. $(python_install_hint)"
ok "Python: $("$py" --version 2>&1) ($py)"
check_node
ok "Node.js: $(node --version), npm $(npm --version)"
for tool in git docker minikube kubectl; do
  if command -v "$tool" >/dev/null 2>&1; then ok "$tool: found (optional)"; else warn "$tool not found (optional; see README)"; fi
done

chmod +x "$ROOT_DIR"/*.sh "$ROOT_DIR"/deploy/scripts/*.sh "$ROOT_DIR"/ci/*.sh "$ROOT_DIR"/ci/*.py 2>/dev/null || true
ensure_env_file
load_env
setup_backend
setup_frontend

echo
ok "Setup complete. Next:"
echo "    ./backend.sh    (terminal 1)  -> http://localhost:$(backend_port)/docs"
echo "    ./frontend.sh   (terminal 2)  -> http://localhost:$(frontend_port)"
echo "    or ./run.sh to start both"
