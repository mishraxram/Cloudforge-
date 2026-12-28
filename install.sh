#!/usr/bin/env bash
# CloudAI Launcher installer for Linux and macOS.
# Windows: use install.ps1 (PowerShell). This script only locates Python and
# hands off to the cross-platform Python bootstrap -- no business logic here.
set -euo pipefail
cd "$(dirname "$0")"

PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python >= 3.10 not found. Install from https://www.python.org and re-run." >&2
  echo "  macOS: brew install python   Linux: use your package manager" >&2
  exit 1
fi
exec "$PY" scripts/bootstrap.py "$@"
