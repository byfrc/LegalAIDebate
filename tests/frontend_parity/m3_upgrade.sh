#!/bin/bash
# macOS regression with synthetic data only. No installed account or model access.
set -euo pipefail
cd "$(dirname "$0")/../.."
old="$(mktemp -d)"
trap 'rm -rf "$old"' EXIT
git archive 4b0324f62681633d33ce5dd78ff60ea4197a8428 app/backend/app app/desktop app/frontend | tar -xf - -C "$old"
ln -s "$PWD/app/backend/.venv" "$old/app/backend/.venv"
app/backend/.venv/bin/python - "$old/samples" <<'PY'
from pathlib import Path
import sys
import fitz
from pptx import Presentation
from pptx.util import Inches

out = Path(sys.argv[1])
out.mkdir()
for ext, content in [('md', '# 合同成立'), ('txt', '要约与承诺'), ('csv', '编号,名称\n1,合同')]:
    (out / f'case.{ext}').write_text(content, encoding='utf8')
with fitz.open() as pdf:
    pdf.new_page().insert_text((55, 55), 'Public contract reading material')
    pdf.save(out / 'case.pdf')
deck = Presentation()
slide = deck.slides.add_slide(deck.slide_layouts[6])
slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = 'Contract case slides'
deck.save(out / 'case.pptx')
PY
if command -v soffice >/dev/null; then
  soffice --headless --convert-to ppt --outdir "$old/samples" "$old/samples/case.pptx"
  test -s "$old/samples/case.ppt"
fi
app/backend/.venv/bin/python tests/frontend_parity/m3.py \
  "$PWD/dist/m1/flutter/bin/cache/dart-sdk/bin/dart" app/client/tool/upgrade_check.dart "$old"
