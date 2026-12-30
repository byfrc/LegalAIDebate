#!/bin/bash
cd "$(dirname "$0")/../.." || exit 1
exec app/client/tool/desktop-macos.sh
