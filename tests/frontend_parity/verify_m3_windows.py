"""Offline verification of synthetic M3 outputs without re-running Actions."""
import sys
from pathlib import Path
from PIL import Image


def passes(path):
    rows = path.read_text(encoding="utf-8-sig").splitlines()
    if any("FAIL" in row for row in rows):
        raise ValueError(f"failure in {path}")
    return [row for row in rows if row.startswith("PASS ")]


def verify(folder, mac):
    for name in ("check.log", "interface.log"):
        expected = passes(mac / name)
        actual = passes(folder / name)
        if not expected or actual != expected:
            raise ValueError(f"{name} differs from Mac: {actual!r}")
        print("PASS", name, len(actual), "checks")
    for name in ("login", "home", "answer", "settings", "models", "documents", "empty-tutor", "split"):
        with Image.open(folder / f"{name}.png") as image:
            dark, light = image.convert("L").getextrema()
            if light - dark < 40 or min(image.size) < 300:
                raise ValueError(f"unexpected capture {name}")
            if name in {"login", "home", "answer", "empty-tutor", "split"}:
                colors = image.convert("RGB").getcolors(image.width * image.height)
                palette = {color: count for count, color in colors}
                if palette.get((49, 91, 215), 0) < 100:
                    raise ValueError(f"missing original blue in {name}")
                if name in {"answer", "split"} and palette.get((237, 242, 254), 0) < 100:
                    raise ValueError(f"missing light blue message in {name}")
            print("PASS", name, image.size)


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
