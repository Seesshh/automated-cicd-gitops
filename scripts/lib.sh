#!/usr/bin/env bash
# Shared functions for setup.sh, backend.sh, frontend.sh, run.sh and stop.sh.
# Written for bash 3.2 (the macOS default) as well as Linux bash 4/5.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
RUN_DIR="$ROOT_DIR/.run"
MIN_PYTHON_MINOR=11   # Python 3.11 or newer
NODE_REQUIREMENT="20.19+ or 22.12+"   # Vite 8 / Rolldown engines: ^20.19.0 || >=22.12.0

if [ -t 1 ]; then
  C_BLUE=$'\033[1;34m'; C_GREEN=$'\033[1;32m'; C_YELLOW=$'\033[1;33m'; C_RED=$'\033[1;31m'; C_OFF=$'\033[0m'
else
  C_BLUE=""; C_GREEN=""; C_YELLOW=""; C_RED=""; C_OFF=""
fi

info() { printf '%s==>%s %s\n' "$C_BLUE" "$C_OFF" "$*"; }
ok()   { printf '%s✓%s %s\n' "$C_GREEN" "$C_OFF" "$*"; }
warn() { printf '%swarning:%s %s\n' "$C_YELLOW" "$C_OFF" "$*" >&2; }
die()  { printf '%serror:%s %s\n' "$C_RED" "$C_OFF" "$*" >&2; exit 1; }

os_name() { case "$(uname -s)" in Darwin) echo macos ;; Linux) echo linux ;; *) echo other ;; esac; }

sha256_of() {
  if command -v shasum >/dev/null 2>&1; then cat "$@" | shasum -a 256 | cut -d' ' -f1
  else cat "$@" | sha256sum | cut -d' ' -f1; fi
}

# True when something is listening on 127.0.0.1:<port>.
port_in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; }

# Export KEY=VALUE lines from .env without executing it as a script.
load_env() {
  local file="$ROOT_DIR/.env" line key value
  [ -f "$file" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|\#*) continue ;; esac
    key="${line%%=*}"
    value="${line#*=}"
    case "$key" in *[!A-Za-z0-9_]*|'') continue ;; esac
    # strip one pair of surrounding quotes
    case "$value" in \"*\") value="${value#\"}"; value="${value%\"}" ;; \'*\') value="${value#\'}"; value="${value%\'}" ;; esac
    # variables already set in the shell win over .env
    if [ -z "${!key+x}" ]; then export "$key=$value"; fi
  done < "$file"
}

ensure_env_file() {
  if [ ! -f "$ROOT_DIR/.env" ]; then
    cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
    ok "Created .env from .env.example (edit it to connect GitHub or Kubernetes)"
  fi
}

python_install_hint() {
  if [ "$(os_name)" = macos ]; then echo "Install it with Homebrew: brew install python@3.13  (or from https://www.python.org/downloads/)"
  else echo "Install it with your package manager, e.g. sudo apt install python3 python3-venv  (Debian/Ubuntu)"; fi
}

find_python() {
  local candidate version minor
  for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    version=$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) || continue
    minor=${version#3.}
    if [ "${version%%.*}" = 3 ] && [ "$minor" -ge "$MIN_PYTHON_MINOR" ] 2>/dev/null; then
      echo "$candidate"; return 0
    fi
  done
  return 1
}

# Create backend/venv if needed and install requirements only when they changed.
setup_backend() {
  local py stamp want
  py=$(find_python) || die "Python 3.$MIN_PYTHON_MINOR or newer is required. $(python_install_hint)"
  cd "$BACKEND_DIR"
  if [ ! -x venv/bin/python ]; then
    info "Creating virtual environment backend/venv with $py ($("$py" --version 2>&1))"
    "$py" -m venv venv || die "Could not create the virtual environment. $(python_install_hint)"
  fi
  # shellcheck disable=SC1091
  . venv/bin/activate
  stamp="venv/.requirements.sha256"
  want=$(sha256_of requirements.txt requirements-dev.txt)
  if [ ! -f "$stamp" ] || [ "$(cat "$stamp")" != "$want" ]; then
    info "Upgrading pip"
    python -m pip install --quiet --upgrade pip || die "pip upgrade failed (check your network connection)"
    info "Installing backend requirements into backend/venv"
    python -m pip install --quiet -r requirements.txt -r requirements-dev.txt \
      || die "Installing requirements failed; see the pip output above."
    echo "$want" > "$stamp"
    ok "Backend dependencies installed"
  else
    ok "Backend dependencies up to date (backend/venv)"
  fi
  mkdir -p data
  info "Applying database migrations"
  python -m alembic upgrade head || die "Database migration failed; check DATABASE_URL in .env."
  ok "Database ready"
}

node_install_hint() {
  if [ "$(os_name)" = macos ]; then echo "Install Node.js 24 LTS: brew install node@24  (or https://nodejs.org/)"
  else echo "Install Node.js 24 LTS from https://nodejs.org/ or with nvm: nvm install 24"; fi
}

# Node.js installed by this project lives here (never system-wide, no sudo).
TOOLS_DIR="$ROOT_DIR/.tools"
NODE_DIST_URL="${NODE_DIST_URL:-https://nodejs.org/dist/latest-v24.x}"

# Put a project-local Node.js (from install_local_node) first on PATH.
use_local_node() {
  case ":$PATH:" in *":$TOOLS_DIR/node/bin:"*) return 0 ;; esac
  if [ -x "$TOOLS_DIR/node/bin/node" ]; then PATH="$TOOLS_DIR/node/bin:$PATH"; export PATH; fi
}

# True when the node on PATH satisfies ^20.19.0 || >=22.12.0 (what Vite 8 and its
# native Rolldown binding declare). On older versions npm silently skips the
# native binding, and Vite then fails with "Cannot find native binding".
node_version_ok() {
  local v major minor
  v=$(node -p 'process.versions.node' 2>/dev/null) || return 1
  major=${v%%.*}; minor=${v#*.}; minor=${minor%%.*}
  case "$major$minor" in *[!0-9]*|'') return 1 ;; esac
  if [ "$major" -eq 20 ] && [ "$minor" -ge 19 ]; then return 0; fi
  if [ "$major" -eq 22 ] && [ "$minor" -ge 12 ]; then return 0; fi
  [ "$major" -ge 23 ]
}

# Download the current Node.js 24 LTS build for this OS/CPU from nodejs.org,
# verify it against the published SHA-256 checksum, and unpack it into .tools/node.
install_local_node() {
  local os arch sums line file sum actual tmp
  case "$(uname -s)" in Darwin) os=darwin ;; Linux) os=linux ;; *) die "Automatic Node.js install supports macOS and Linux only. $(node_install_hint)" ;; esac
  case "$(uname -m)" in x86_64|amd64) arch=x64 ;; arm64|aarch64) arch=arm64 ;; *) die "Unsupported CPU $(uname -m) for automatic Node.js install. $(node_install_hint)" ;; esac
  command -v curl >/dev/null 2>&1 || die "curl is needed to download Node.js. $(node_install_hint)"
  command -v tar >/dev/null 2>&1 || die "tar is needed to unpack Node.js. $(node_install_hint)"
  info "Installing Node.js 24 LTS into .tools/node (project-local, no sudo)"
  sums=$(curl -fsSL "$NODE_DIST_URL/SHASUMS256.txt") || die "Could not reach $NODE_DIST_URL. $(node_install_hint)"
  line=$(printf '%s\n' "$sums" | grep -E "  node-v[0-9.]+-$os-$arch\.tar\.gz\$" | head -n 1)
  [ -n "$line" ] || die "No Node.js build for $os-$arch at $NODE_DIST_URL. $(node_install_hint)"
  sum=${line%%  *}; file=${line##*  }
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/node-install.XXXXXX")
  curl -fL --progress-bar -o "$tmp/$file" "$NODE_DIST_URL/$file" || { rm -rf "$tmp"; die "Download of $file failed."; }
  actual=$(sha256_of "$tmp/$file")
  if [ "$actual" != "$sum" ]; then rm -rf "$tmp"; die "Checksum mismatch for $file (expected $sum, got $actual); not installing."; fi
  tar -xzf "$tmp/$file" -C "$tmp" || { rm -rf "$tmp"; die "Could not unpack $file."; }
  mkdir -p "$TOOLS_DIR"
  rm -rf "$TOOLS_DIR/node"
  mv "$tmp/${file%.tar.gz}" "$TOOLS_DIR/node"
  rm -rf "$tmp"
  use_local_node
  ok "Installed $("$TOOLS_DIR/node/bin/node" --version) to .tools/node"
}

# Make sure a recent Node.js and npm are available; install a project-local
# copy when they are missing or too old (set AUTO_INSTALL_NODE=0 to refuse).
check_node() {
  use_local_node
  local reason=""
  if ! command -v node >/dev/null 2>&1; then reason="Node.js is not installed."
  elif ! command -v npm >/dev/null 2>&1; then reason="npm is not installed."
  elif ! node_version_ok; then reason="Node.js $(node --version) is too old for Vite 8 (need $NODE_REQUIREMENT)."
  fi
  [ -z "$reason" ] && return 0
  if [ "${AUTO_INSTALL_NODE:-1}" = "0" ]; then die "$reason $(node_install_hint)"; fi
  warn "$reason"
  install_local_node
  command -v npm >/dev/null 2>&1 || die "npm is still missing after installing Node.js. $(node_install_hint)"
}

# True when Vite's native bundler (Rolldown) loads with the current Node.js.
frontend_native_ok() {
  (cd "$FRONTEND_DIR" && node -e "import('rolldown').then(() => process.exit(0), (e) => { console.error(e.message); process.exit(1) })") >/dev/null 2>&1
}

# Install frontend packages when package-lock.json, the Node.js version or the
# platform changed, and verify the native bundler actually loads afterwards.
setup_frontend() {
  local stamp want
  check_node
  cd "$FRONTEND_DIR"
  stamp="node_modules/.deps.sha256"
  want="$(sha256_of package.json package-lock.json) $(node -p 'process.version + "-" + process.platform + "-" + process.arch')"
  if [ -d node_modules ] && [ -f "$stamp" ] && [ "$(cat "$stamp")" = "$want" ] && frontend_native_ok; then
    ok "Frontend dependencies up to date (frontend/node_modules)"
    return 0
  fi
  if [ -d node_modules ]; then
    info "Reinstalling frontend dependencies for Node.js $(node --version) on $(node -p 'process.platform + "-" + process.arch') (npm ci)"
  else
    info "Installing frontend dependencies (npm ci)"
  fi
  rm -rf node_modules
  npm ci --no-audit --no-fund || die "npm ci failed; see the output above."
  if ! frontend_native_ok; then
    (node -e "import('rolldown').catch((e) => { console.error(e.message); process.exit(1) })" || true) >&2
    die "Vite's native bundler did not load with Node.js $(node --version). Install Node.js 22 LTS or 24 LTS (brew install node@24, or nvm install 24), then run this script again."
  fi
  echo "$want" > "$stamp"
  ok "Frontend dependencies installed"
}

backend_port() { echo "${BACKEND_PORT:-8000}"; }
frontend_port() { echo "${VITE_PORT:-5173}"; }

# Scripts (and the backend's local pipeline) see a project-local Node.js if present.
use_local_node
