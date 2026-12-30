"""Rebuild an inventory from the pinned release, never from a moving working tree."""
import hashlib
import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
REV = "4b0324f"
ASSETS = {
    "macos/LegalAIDebate-v1.5.1-arm64.dmg": "321d0ba23b0e5618ff3f68f1824d4e3351c9b10286bf2b6ea932f640bbd14ae7",
    "windows/LegalAIDebate-v1.5.1-windows-x64-setup.exe": "0c0c0e24cad621cd24883323fc58b2a35fbdda451d83eb961aa71f9cce5fc8cb",
    "民法概念讲解助教.zip": "717da2363633c75762983a2afaa3ef4291d7e77ddd6f28273794821d98a598e2",
    "青简·证据手记.zip": "25ea7bc655bdb5237ea67e9516047bff418f5bae443340babf36270000ee29cc",
}


def verify(name):
    with (DIST / name).open('rb') as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ASSETS[name]:
            raise ValueError(f"Asset mismatch: {name}")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode()


class Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.controls = {}

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if "id" in fields:
            self.controls[fields["id"]] = [tag, fields.get("aria-label") or fields.get("title", ""), "is-hidden" in fields.get("class", "")]


def inventory():
    for name in ASSETS:
        verify(name)
    files = git("ls-tree", "-r", "--name-only", REV, "app/frontend", "app/backend/app").splitlines()
    read = lambda path: git("show", f"{REV}:{path}")
    controls = Controls()
    controls.feed(read("app/frontend/index.html"))
    api, events, storage, keys = {}, {}, {}, {}
    for path in files:
        if path.endswith(".py"):
            routes = re.findall(r'@\w+\.(get|post|patch|put|delete)\("([^"]*)"', read(path))
            if routes:
                api[path] = routes
        if path.endswith(".js") and "/vendor/" not in path and "/preview/" not in path:
            code = read(path)
            events[path] = sorted(set(re.findall(r'addEventListener\(["\x27]([\w-]+)', code)))
            storage[path] = sorted(set(re.findall(r'(?:session|local)Storage\.\w+\(([^,)\n]+)', code)))
            keys[path] = sorted(set(re.findall(r'\.key\s*[!=]+\s*["\x27](\w+)', code)))
    return dict(release=git("rev-parse", REV).strip(), assets=ASSETS, controls=controls.controls,
                routes=api, events=events, storage=storage, keys=keys)


if __name__ == "__main__":
    target = Path(__file__).with_name("baseline.json")
    data = inventory()
    rendered = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if target.exists() and target.read_text(encoding="utf8") != rendered:
        raise SystemExit("baseline inventory changed")
    target.write_text(rendered, encoding="utf8")
    print(len(data["controls"]), sum(map(len, data["routes"].values())))
