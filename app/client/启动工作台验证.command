#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
unset LAD_FRAMES LAD_AUTO
binary="$PWD/dist/m1/LegalAI-Lab.app/Contents/MacOS/Lab"
if [[ ! -x "$binary" ]]; then
    exec app/client/tool/macos.sh
fi
exec app/backend/.venv/bin/python tests/frontend_parity/lab.py "$binary"
