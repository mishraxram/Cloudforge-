#!/usr/bin/env bash
# macOS double-click entry point: delegates to install.sh next to this file.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$HERE/install.sh" "$@"
