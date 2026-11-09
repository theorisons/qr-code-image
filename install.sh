#!/usr/bin/env bash
# One-command setup: checks this Mac, installs the dependencies and builds the frontend.
# Safe to run again: a step whose inputs have not changed is skipped.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"

# uv installs to ~/.local/bin, and sysctl is in /usr/sbin, which some shells leave out.
export PATH="$HOME/.local/bin:$PATH:/usr/sbin"

UV_VERSION=0.13.7
MIN_RAM_GIB=16
MIN_DISK_GIB=10
MIN_NODE_MAJOR=20
MIN_NODE_MINOR=9
MIN_NODE="$MIN_NODE_MAJOR.$MIN_NODE_MINOR"

fail() {
  printf 'Error: %s\n' "$1" >&2
  printf 'What to do: %s\n' "$2" >&2
  exit 1
}

check_mac() {
  [[ "$(uname -s)" == Darwin ]] ||
    fail "this tool runs only on macOS." "Run it on a Mac with Apple Silicon."
  [[ "$(uname -m)" == arm64 ]] ||
    fail "this tool needs Apple Silicon, and this shell reports $(uname -m)." \
      "Run it on an Apple Silicon Mac, in a terminal that is not using Rosetta."
}

check_ram() {
  local bytes
  bytes="$(sysctl -n hw.memsize 2>/dev/null || true)"
  [[ "$bytes" =~ ^[0-9]+$ ]] ||
    fail "could not read the amount of RAM." "Check that 'sysctl -n hw.memsize' prints a number."
  ((bytes >= MIN_RAM_GIB * 1024 * 1024 * 1024)) ||
    fail "this Mac has $((bytes / 1024 / 1024 / 1024)) GB of RAM, and $MIN_RAM_GIB GB is the minimum." \
      "Use a Mac with at least $MIN_RAM_GIB GB of RAM."
}

check_disk() {
  local kib
  kib="$(df -Pk "$root" 2>/dev/null | awk 'NR==2 {print $4}' || true)"
  [[ "$kib" =~ ^[0-9]+$ ]] ||
    fail "could not read the free disk space." "Check that 'df -Pk .' works in this folder."
  ((kib >= MIN_DISK_GIB * 1024 * 1024)) ||
    fail "only $((kib / 1024 / 1024)) GB is free on this disk, and $MIN_DISK_GIB GB is needed." \
      "Free up disk space until at least $MIN_DISK_GIB GB is available, then run ./install.sh again."
}

check_node() {
  local get_node="Install Node.js $MIN_NODE or newer from https://nodejs.org, then run ./install.sh again."
  command -v node >/dev/null 2>&1 || fail "Node.js is not installed." "$get_node"

  local version
  version="$(node -v 2>/dev/null || true)"
  [[ "$version" =~ ^v([0-9]+)\.([0-9]+) ]] ||
    fail "could not read the Node.js version (got '$version')." "$get_node"
  local major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}"
  ((major > MIN_NODE_MAJOR || (major == MIN_NODE_MAJOR && minor >= MIN_NODE_MINOR))) ||
    fail "Node.js $version is too old, and $MIN_NODE or newer is needed." "$get_node"

  command -v npm >/dev/null 2>&1 ||
    fail "npm is not installed." "Reinstall Node.js from https://nodejs.org, which includes npm."
}

install_uv() {
  command -v uv >/dev/null 2>&1 && return 0

  echo "Installing uv $UV_VERSION..."
  local installer status=0
  installer="$(mktemp)"
  # ~/.local/bin is added to PATH here and in ./qr, so shell profiles stay as they are.
  curl -fsSL "https://astral.sh/uv/$UV_VERSION/install.sh" -o "$installer" &&
    UV_INSTALL_DIR="$HOME/.local/bin" INSTALLER_NO_MODIFY_PATH=1 sh "$installer" ||
    status=$?
  rm -f "$installer"

  local retry="Check the internet connection and run ./install.sh again, or see https://docs.astral.sh/uv/."
  ((status == 0)) || fail "could not install uv." "$retry"
  command -v uv >/dev/null 2>&1 || fail "uv is not in $HOME/.local/bin after installing it." "$retry"
}

# Runs a step unless its stamp already holds this hash. The stamp sits inside the folder
# the step produces, so deleting that folder runs the step again, and it is removed first
# so that a step that fails is not taken for done.
run_unless_done() {
  local label="$1" stamp="$2" hash="$3"
  shift 3
  if [[ -f "$stamp" && "$(cat "$stamp")" == "$hash" ]]; then
    echo "$label: already done."
    return 0
  fi
  echo "$label..."
  rm -f "$stamp"
  "$@" || fail "$label failed." "Read the messages above, fix the problem and run ./install.sh again."
  printf '%s\n' "$hash" >"$stamp"
}

install_frontend() { (cd frontend && npm ci --no-audit --no-fund); }

build_frontend() { (cd frontend && npm run build); }

lockfile_hash() { shasum -a 256 frontend/package-lock.json | cut -d' ' -f1; }

# Everything in frontend/ except what installing, building and testing generate.
frontend_hash() {
  (
    cd frontend &&
      find . \( -name node_modules -o -name .next -o -name test-results -o -name playwright-report \) -prune \
        -o -type f ! -name next-env.d.ts ! -name '*.tsbuildinfo' ! -name .DS_Store -print |
      LC_ALL=C sort | tr '\n' '\0' | xargs -0 shasum -a 256 | shasum -a 256 | cut -d' ' -f1
  )
}

check_mac
check_ram
check_disk
check_node

install_uv

echo "Python dependencies..."
# --frozen installs exactly uv.lock and never rewrites it. uv skips what is already there.
uv sync --frozen ||
  fail "Python dependencies failed to install." "Read the messages above, fix the problem and run ./install.sh again."

run_unless_done "Frontend dependencies" frontend/node_modules/.install-stamp "$(lockfile_hash)" install_frontend
run_unless_done "Frontend build" frontend/.next/.install-stamp "$(frontend_hash)" build_frontend

echo "Installed. Start the tool with: ./qr start"
