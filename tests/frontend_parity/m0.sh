#!/bin/bash
# Requires the pinned installers, installed Mac app, Playwright + Chrome, and 7zz.
set -euo pipefail
cd "$(dirname "$0")/../.."
root="$PWD"
out="$root/dist/m1"
mkdir -p "$out"
python="$root/app/backend/.venv/bin/python"
"$python" tests/frontend_parity/baseline.py
git diff --exit-code 4b0324f c16cfda -- app/backend/app app/backend/tests app/frontend app/desktop
work=$(mktemp -d "$out/old.XXXXXX")
7zz x -y "-o$work" dist/windows/LegalAIDebate-v1.5.1-windows-x64-setup.exe 'frontend/*' >"$out/extract.log"
mac="$HOME/Applications/LegalAIDebate.app/Contents/Resources/frontend"
# M2 onward the working tree intentionally diverges. Compare installers to
# the immutable release tree, and replay the candidate separately.
git archive 4b0324f app/frontend | tar -xf - -C "$work"
for dir in "$mac" "$work/frontend"; do
  diff -qr -x preview "$work/app/frontend" "$dir"
done
export LEGACY_ROOTS=$("$python" -c 'import json,sys; print(json.dumps(dict(macOS=sys.argv[1],Windows=sys.argv[2],candidate=sys.argv[3])))' "$mac" "$work/frontend" "$root/app/frontend")
"$python" tests/frontend_parity/lab.py node tests/frontend_parity/legacy.cjs | tee "$out/legacy.log"
(cd app/backend && "$python" -m unittest discover -s tests -q) >"$out/api.log" 2>&1
"$python" -m unittest discover -s app/desktop/tests -q >"$out/desktop.log" 2>&1
(cd app/backend && PATH=/usr/bin:/bin "$python" -m unittest discover -s tests -p 'test_teaching*.py' -q) >"$out/offline.log" 2>&1
(cd app/backend && "$python" tests/teaching_browser.py) >"$out/browser.log" 2>&1
grep -E '^Ran |^OK|^PASS' "$out"/{api,desktop,offline,browser}.log
