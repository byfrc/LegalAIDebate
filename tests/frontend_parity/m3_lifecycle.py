"""Check the user entry point from outside the repo, using a fresh home on Mac."""
import os
from pathlib import Path
import subprocess
import tempfile
import time


def eventually(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for isolated client lifecycle")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    exe = root / "dist/m3/LegalAIDebate-Preview.app/Contents/MacOS/Preview"
    with tempfile.TemporaryDirectory() as temp:
        env = {**os.environ, "HOME": temp}
        env.pop("LAD_ROOT", None)
        target = Path(temp) / "Library/Application Support/LegalAIDebate-Flutter-Preview"
        with subprocess.Popen([exe], env=env, cwd=temp) as process:
            try:
                eventually(lambda: (target / "learning_agent.db").is_file())
                assert int((target / ".desktop.lock").read_text()) == process.pid
                children = subprocess.check_output(["pgrep", "-P", str(process.pid)], text=True)
                owned = [int(pid) for pid in children.split() if "desktop/server.py" in
                         subprocess.check_output(["ps", "-p", pid, "-o", "command="], text=True)]
                assert len(owned) == 1
                print("PASS direct Release launch from outside repository and isolated first-run data")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
        eventually(lambda: subprocess.run(["ps", "-p", str(owned[0])],
                                         stdout=subprocess.DEVNULL).returncode != 0)
        print("PASS interrupted only test client, its backend exited on parent pipe closure")
