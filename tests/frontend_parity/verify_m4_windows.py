"""Verify synthetic creator evidence locally or compare Mac and Windows runs."""
from pathlib import Path
import sys

from PIL import Image

from verify_m3_windows import passes


CHECKS = {"check.log": 6, "interface.log": 20, "forms.log": 42, "consent.log": 18}
SCREENS = ("library", "plan", "source", "style", "workflow", "operations",
           "example", "diagnostic", "search", "consent")


def check_frame(path, target):
    with Image.open(path) as image:
        panel = image.convert("RGB").crop((image.width // 2, 0, image.width, image.height))
        colors = panel.getcolors(panel.width * panel.height)
        count = sum(n for n, rgb in colors if max(abs(a-b) for a, b in zip(rgb, target)) <= 3)
        if count < 1000:
            raise ValueError(f"{path}: missing expected preview heading background {target}")
        print("PASS", path, "preview heading", count, "pixels")


def verify_preview(folder, prefix=""):
    # Only the first load fills the field. The second title is blue only
    # when the required input retained that value during the CSS update.
    check_frame(folder / f"{prefix}source.png", (214, 244, 239))
    check_frame(folder / f"{prefix}style.png", (214, 232, 255))


def verify_platform(folder, *, mac):
    checks = {}
    for name, count in CHECKS.items():
        path = folder / ("check-extra.log" if mac and name == "check.log" else name)
        rows = passes(path)
        if len(rows) != count or len(set(rows)) != count:
            raise ValueError(f"{path}: expected {count} distinct checks, found {len(set(rows))}")
        print("PASS", path, count, "distinct checks")
        checks[name] = rows
    for name in SCREENS:
        path = folder / f"{name}.png"
        with Image.open(path) as image:
            colors = image.convert("RGB").getcolors(image.width * image.height)
            palette = {color: count for count, color in colors}
            if min(image.size) < 300 or palette.get((49, 91, 215), 0) < 100 or (
                palette.get((255, 255, 255), 0) < image.width * image.height * 0.1
            ):
                raise ValueError(f"unexpected size or palette in {path}")
            print("PASS", path, image.size)
    # Mac uses a separate native window outside the captured Flutter layer.
    verify_preview(folder, "preview-" if mac else "")
    return checks


def verify(windows, mac):
    actual = verify_platform(windows, mac=False)
    reference = verify_platform(mac, mac=True)
    for name in CHECKS:
        if actual[name] != reference[name]:
            raise ValueError(f"{name} differs from Mac: {actual[name]!r}")
        print("PASS", name, "identical checks in identical order")


if __name__ == "__main__":
    if sys.argv[1] == "--mac-preview":
        verify_preview(Path(sys.argv[2]), "preview-")
    elif sys.argv[1] in ("--mac", "--windows"):
        verify_platform(Path(sys.argv[2]), mac=sys.argv[1] == "--mac")
    else:
        verify(Path(sys.argv[1]), Path(sys.argv[2]))
