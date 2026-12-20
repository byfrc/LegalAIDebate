"""Refresh the bundled public catalog, without a user account or API credentials."""
import asyncio
import json
from pathlib import Path

from app.public_models import REGIONS, SOURCES, fetch, parse


async def main():
    snapshot = {}
    for source, text in zip(SOURCES, await asyncio.gather(*(fetch(s) for s in SOURCES))):
        for region in REGIONS if source == "qwen" else [""]:
            name = "qwen/" + region if region else source
            snapshot[name] = parse(source, text, region)
            print(name, len(snapshot[name]["models"]))
    path = Path(__file__).resolve().parents[1] / "frontend" / "model_reference.json"
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
