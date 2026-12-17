"""Generate the title-only catalog from a Chinese Law Dataset source ZIP (CC0).
Usage: python build_law_catalog.py chinese-law-dataset-master.zip
Source: https://github.com/lttxzmj/chinese-law-dataset
"""
import json
from pathlib import Path
import sys
from zipfile import ZipFile


def build(archive):
    entries = {}
    for path in sorted(archive.namelist()):
        folder, _, filename = path.rpartition("/")
        family = folder.rsplit("/", 1)[-1]
        if family not in ("laws", "guiding-cases", "gazette-cases"):
            continue
        if not filename.endswith(".json") or filename in ("manifest.json", "index.json"):
            continue
        row = json.loads(archive.read(path))
        assert filename == row["id"] + ".json"
        entries[family + "/" + row["id"]] = [row["title"], row.get("caseNumber") or ""]
    return {"revision": archive.comment.decode(), "entries": entries}


if __name__ == "__main__":
    with ZipFile(sys.argv[1]) as archive:
        catalog = build(archive)
    Path(__file__).with_name("app").joinpath("law_titles.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
