#!/usr/bin/env bash
# Shared helpers for the deploy scripts (sourced, not executed).
set -euo pipefail
# Never fail silently: name the command and line that stopped the script.
trap 'printf "\033[1;31merror:\033[0m %s failed at line %s: %s\n" "$(basename "$0")" "$LINENO" "$BASH_COMMAND" >&2' ERR

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
NAMESPACE="${K8S_NAMESPACE:-pipeline-dashboard}"
ARGOCD_VERSION="${ARGOCD_VERSION:-v3.5.7}"

info()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn()  { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die()   { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

need() {
  command -v "$1" >/dev/null 2>&1 || die "'$1' is not installed. $2"
}

# Read KEY from the project-root .env without executing the file.
env_value() {
  local key=$1 file="$ROOT_DIR/.env"
  [[ -f "$file" ]] || return 0
  # A key that is not in .env is empty, never an error (set -e would stop the caller).
  { grep -E "^${key}=" "$file" || true; } | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}

random_secret() { openssl rand -hex 24 2>/dev/null || head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

require_cluster() {
  need kubectl "Install it: https://kubernetes.io/docs/tasks/tools/"
  kubectl cluster-info >/dev/null 2>&1 || die "kubectl cannot reach a cluster. Run deploy/scripts/minikube-up.sh first."
}
