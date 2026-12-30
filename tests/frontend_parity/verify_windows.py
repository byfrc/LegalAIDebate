"""Read CI artifacts offline. A matching action log cannot prove that pixels rendered."""
from pathlib import Path
import sys

from PIL import Image


def verify(folder: Path, reference: Path):
    def lines(path):
        return path.read_text(encoding="utf-8-sig").splitlines()

    if not any(row.startswith("PASS desktop login,") for row in lines(folder / "bridge.log")):
        raise ValueError("Dart bridge did not complete")
    expected = lines(reference)
    if not expected or not expected[-1].startswith("PASS stream, preview isolation and live actions:"):
        raise ValueError("Missing successful Mac reference")
    for run in (1, 2):
        if lines(folder / f"windows-{run}.log") != expected:
            raise ValueError(f"Run {run} differs from the Mac trace")
    print("PASS bridge and two Windows action traces match the Mac portable run")
    # RepaintBoundary may fail to capture an external texture even when JS runs.
    samples = set()
    for i in range(6):
        with Image.open(folder / f"windows-{i}.png") as shot:
            if shot.format != "PNG" or min(shot.size) < 100:
                raise ValueError(f"Invalid frame {i}")
            pixels = shot.convert("RGBA")
            image = Image.new("RGB", shot.size, "white")
            image.paste(pixels, mask=pixels.getchannel("A"))
            low, high = image.convert("L").getextrema()
            print(i, *image.size, low, high)
            if high - low < 30:
                raise ValueError(f"Insufficient contrast in frame {i}. Review texture capture.")
            samples.add(image.resize((32, 32)).tobytes())
    if len(samples) < 3:
        raise ValueError("Expected three distinct workspace layouts")
    print("PASS six captures with visible contrast. Inspect layouts separately.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: verify_windows.py ARTIFACT_DIRECTORY PORTABLE_MACOS_LOG")
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
