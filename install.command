#!/usr/bin/env bash
# macOS double-click entry point: delegates to install.sh.
set -euo pipefail
cd "$(dirname "$0")"
exec ./install.sh "$@"
