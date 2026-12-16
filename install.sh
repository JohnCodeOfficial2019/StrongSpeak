#!/usr/bin/env bash
# strongspeak quick install (Linux + Windows via py). Usage: bash install.sh
set -euo pipefail
cd "$(dirname "$0")"
if command -v pipx >/dev/null 2>&1; then
    pipx install . || pipx upgrade strongspeak 2>/dev/null || true
else
    python3 -m pip install --user .
    echo "note: make sure ~/.local/bin is on PATH"
fi
echo "now run: strongspeak --help"
