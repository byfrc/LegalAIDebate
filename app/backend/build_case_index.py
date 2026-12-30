"""Rebuild the offline case corpus from pinned public inputs."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from app import case_index as index
from app.law_library import catalog, valid

MODEL = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781/"
REV = json.loads(Path(__file__).with_name("app").joinpath("law_titles.json").read_text("utf8"))["revision"]


def build(db, archive):
    if archive.comment.decode() != REV:
        raise ValueError("数据版本与法律目录不一致")
    db.executescript("""
        CREATE TABLE docs(key TEXT UNIQUE, data BLOB, vectors BLOB);
        CREATE VIRTUAL TABLE search USING fts5(title,body,content='',detail=full);
    """)
    keys = sorted(k for k in catalog() if not k.startswith("laws/"))
    for i in range(0, len(keys), 4):
        batch = {}
        for key in keys[i:i+4]:
            doc = json.loads(archive.read(f"chinese-law-dataset-{REV}/{key}.json"))
            if not valid(doc, key):
                raise ValueError(key)
            batch[key] = doc
        vectors = index.embed([s for doc in batch.values() for s in index.profiles(doc)])
        for j, (key, doc) in enumerate(batch.items()):
            index.add_document(db, key, doc, vectors[2*j:2*j+2])
        if i % 80 == 0:
            print(i, "/", len(keys), flush=True)
    db.execute("INSERT INTO search(search) VALUES('optimize')")
    if db.execute("SELECT bm25(search) FROM search WHERE search MATCH '止令' LIMIT 1").fetchone()[0] >= 0:
        raise ValueError("全文索引缺少词频信息")
    db.commit()
    print("Indexed", len(keys))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    index.ASSETS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=index.ASSETS) as tmp:
        for name, digest in index.MODEL_FILES.items():
            target = index.ASSETS / name
            if not target.exists():
                with urlopen(MODEL + ("onnx/model_quantized.onnx" if name.endswith("onnx") else name), timeout=90) as r:
                    data = r.read()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(name)
                (Path(tmp) / name).write_bytes(data)
                os.replace(Path(tmp) / name, target)
        archive = args.archive or Path(tmp) / "source.zip"
        if not args.archive:
            with urlopen("https://codeload.github.com/lttxzmj/chinese-law-dataset/zip/" + REV, timeout=90) as r:
                archive.write_bytes(r.read())
        target = Path(tmp) / "cases.sqlite"
        with ZipFile(archive) as source, closing(sqlite3.connect(target)) as db:
            build(db, source)
        os.replace(target, index.INDEX)


if __name__ == "__main__":
    main()
