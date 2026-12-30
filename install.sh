#!/usr/bin/env bash
# CloudForge installer for Linux and macOS.
#
#   Local checkout:   ./install.sh [options] [COMMAND...]
#   One-liner:        curl -fsSL https://raw.githubusercontent.com/mishraxram/Cloudforge-/main/install.sh | bash
#
# In one-liner mode this script downloads the repository tarball, then hands
# off to scripts/bootstrap.py (the single cross-platform implementation).
# Override the source with CLOUDFORGE_REPO (owner/name), CLOUDFORGE_REF
# (branch, tag, or commit), or CLOUDFORGE_ARCHIVE_URL (mirror/testing).
set -euo pipefail

REPO="${CLOUDFORGE_REPO:-mishraxram/Cloudforge-}"
REF="${CLOUDFORGE_REF:-main}"

find_python() {
  local cand
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && \
       "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 1
}

if ! PY="$(find_python)"; then
  cat >&2 <<'EOF'
CloudForge needs Python 3.10 or newer, but no suitable python3/python was found.

  macOS:          brew install python    (or https://www.python.org/downloads/)
  Ubuntu/Debian:  sudo apt update && sudo apt install -y python3 python3-venv
  Fedora:         sudo dnf install -y python3
  Arch:           sudo pacman -S --needed python

Then re-run this installer.
EOF
  exit 1
fi

SRC=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
  if [ -f "$HERE/scripts/bootstrap.py" ]; then
    SRC="$HERE"
  fi
fi

TMP_DIR=""
cleanup() {
  if [ -n "$TMP_DIR" ]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

if [ -z "$SRC" ]; then
  if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
    echo "curl or wget is required to download CloudForge. Install one and re-run." >&2
    exit 1
  fi
  if ! command -v tar >/dev/null 2>&1; then
    echo "tar is required to unpack the CloudForge archive. Install it and re-run." >&2
    exit 1
  fi

  TMP_DIR="$(mktemp -d 2>/dev/null || mktemp -d -t cloudforge)"
  ARCHIVE="$TMP_DIR/cloudforge.tar.gz"
  URL="${CLOUDFORGE_ARCHIVE_URL:-https://github.com/${REPO}/archive/${REF}.tar.gz}"
  echo "Downloading CloudForge (${REPO} @ ${REF}) ..."
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 3 --connect-timeout 20 "$URL" -o "$ARCHIVE"
  else
    wget -q --tries=3 --timeout=20 -O "$ARCHIVE" "$URL"
  fi
  tar -xzf "$ARCHIVE" -C "$TMP_DIR"
  SRC="$(find "$TMP_DIR" -mindepth 1 -maxdepth 1 -type d -exec test -f '{}/scripts/bootstrap.py' ';' -print | head -n 1)"
  if [ -z "$SRC" ]; then
    echo "Downloaded archive did not contain scripts/bootstrap.py. Check CLOUDFORGE_REPO/CLOUDFORGE_REF." >&2
    exit 1
  fi
fi

"$PY" "$SRC/scripts/bootstrap.py" "$@"
