#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="${SCRIPT_DIR}/../backend"
PYTHON="${BACKEND_DIR}/.venv/bin/python"

if [ ! -x "${PYTHON}" ]; then
  echo "Python environment not found. Create it and install backend/requirements.txt first." >&2
  exit 1
fi

exec "${PYTHON}" "${SCRIPT_DIR}/start_local.py"
