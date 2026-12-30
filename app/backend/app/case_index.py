"""Read-only public case corpus. No user text is persisted or sent to a model server."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import zlib

import numpy as np

ASSETS = Path(__file__).resolve().parents[1] / "case_assets"
INDEX = ASSETS / "cases.sqlite"
MODEL_FILES = {
    "model.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}


@lru_cache(maxsize=1)
def encoder():
    from tokenizers import Tokenizer
    import onnxruntime as ort

    for name, digest in MODEL_FILES.items():
        if hashlib.sha256((ASSETS / name).read_bytes()).hexdigest() != digest:
            raise ValueError("案例模型文件校验失败")
    tokenizer = Tokenizer.from_file(str(ASSETS / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=384)
    tokenizer.enable_padding()
    config = ort.SessionOptions()
    config.intra_op_num_threads = 4
    model = ort.InferenceSession(str(ASSETS / "model.onnx"), config, providers=["CPUExecutionProvider"])
    return tokenizer, model


def embed(texts):
    tokenizer, model = encoder()
    tokens = tokenizer.encode_batch(texts) if len(texts) > 1 else [tokenizer.encode(texts[0])]
    ids = np.array([t.ids for t in tokens], dtype=np.int64)
    masks = np.array([t.attention_mask for t in tokens], dtype=np.int64)
    output = model.run(None, {"input_ids": ids, "attention_mask": masks,
                              "token_type_ids": np.zeros_like(ids)})[0][:, 0]
    return output / np.maximum(np.linalg.norm(output, axis=1, keepdims=True), 1e-8)


def grams(text):
    return [word[i:i+2] for word in re.findall(r"[\w]+", text.lower()) for i in range(len(word)-1)]


def profiles(doc):
    title = doc["title"]
    if "facts" in doc:
        return [title + " ".join(doc["keywords"] + doc["gist"]), title + "".join(doc["facts"])]
    body = "".join(doc["body"])
    facts = re.search("经审理查明|经审理查|查明[：，]|认定事实|经查明|诉称[：，]", body)
    reasons = list(re.finditer("本院认为|法院认为|法院经审理认为", body))
    return [title + "".join(doc["summary"]) + body[reasons[-1].start() if reasons else 0:],
            title + body[facts.start() if facts else 0:]]


def add_document(db, key, doc, vectors):
    row = db.execute("INSERT INTO docs VALUES(?,?,?)", (key, zlib.compress(json.dumps(
        doc, ensure_ascii=False).encode()), vectors.astype("<f4").tobytes())).lastrowid
    fields = ("keywords", "summary", "gist", "relatedLaws", "facts", "result", "reasoning", "body")
    body = "\n".join(t for field in fields for t in doc.get(field, []))
    db.execute("INSERT INTO search(rowid,title,body) VALUES(?,?,?)", (
        row, " ".join(grams(doc["title"] + " " + doc.get("caseNumber", ""))), " ".join(grams(body))))


def focus_text(text):
    text = text.replace("跳单", "绕开中介私下成交")
    return re.sub(r"请|帮我|为我|给我|查找|搜索|找|推荐|提供|一个|一起|一则|关于|涉及|真实|类似|典型|指导性?|公报|案例|判例|案件|裁判文书|并讲解|[，。！？?]", "", text).strip(" 的")


def similarities(db, text):
    query = embed(["为这个句子生成表示以用于检索相关文章：" + text])[0]
    rows, blobs = zip(*db.execute("SELECT rowid,vectors FROM docs ORDER BY rowid"))
    vectors = np.frombuffer(b"".join(blobs), dtype="<f4").reshape(len(rows), 2, 512)
    return dict(zip(rows, np.einsum("ijk,k->ij", vectors, query).max(axis=1)))


def retrieve(query, plan, selected, excluded):
    """None means the installed index cannot be used. Empty hits mean no match."""
    from .law_library import catalog, compact, GUIDE, valid

    if not INDEX.is_file():
        return None
    try:
        with closing(sqlite3.connect(INDEX.as_uri() + "?mode=ro", uri=True)) as db:
            exact = [key for key in selected if not key.startswith("laws/") and (
                GUIDE.search(query) or any(compact(x) in query for x in catalog()[key] if x))]
            if exact:
                doc = db.execute("SELECT data FROM docs WHERE key=?", (exact[0],)).fetchone()
                if not doc:
                    return None
                data = json.loads(zlib.decompress(doc[0]))
                return ({exact[0]: data}, "精确定位") if valid(data, exact[0]) else None
            if GUIDE.search(query):
                return {}, "精确定位"
            text = focus_text(plan.description or query)
            words = list(dict.fromkeys(grams(text)))[:96]
            if not words:
                return {}, "全文检索"
            expression = " OR ".join(f'"{w}"' for w in words)
            lexical = {i: -score for i, score in db.execute(
                "SELECT rowid,bm25(search,5,1) FROM search WHERE search MATCH ?", (expression,))}
            try:
                semantic = similarities(db, text)
            except Exception:
                # Optional native runtime/model may be unavailable on a target platform.
                semantic = {}
            best = max(lexical.values(), default=1) or 1
            candidates = []
            for i, key in db.execute("SELECT rowid,key FROM docs"):
                if key not in catalog() or key in excluded or catalog()[key][0] in excluded:
                    continue
                if ("公报案例" in query and not key.startswith("gazette-")) or (
                        re.search("指导性?案例", query) and not key.startswith("guiding-")):
                    continue
                sim = float(semantic.get(i, 0))
                if not lexical.get(i) and sim < .56 and key not in selected and not plan.filters:
                    continue
                score = .36 * lexical.get(i, 0) / best + 2 * sim + .18 * (key in selected)
                candidates.append((-score, key, sim))
            hits = {}
            for _, key, sim in sorted(candidates):
                doc = json.loads(zlib.decompress(db.execute("SELECT data FROM docs WHERE key=?", (key,)).fetchone()[0]))
                if not valid(doc, key):
                    continue
                body = "\n".join(s for field in ("facts", "gist", "result", "reasoning", "body", "summary", "relatedLaws")
                                 for s in doc.get(field, []))
                full = doc["title"] + "\n" + body
                if not plan.matches_topic(full):
                    continue
                if not plan.matches_scene(full, "".join(doc.get("result", [])), "".join(doc.get("facts", []))):
                    continue
                overlap = sum(w in full for w in words) / len(words)
                if key not in selected and sim < .56 and overlap < .45 and not (
                        (plan.topic and plan.filters) or (sim >= .50 and len(plan.filters) >= 2)):
                    continue
                hits[key] = doc
                if len(hits) == (1 if plan.single else 3):
                    break
            return hits, "全文与语义检索" if semantic else "全文检索（向量模型不可用）"
    except (OSError, sqlite3.Error, ValueError, zlib.error, KeyError, TypeError):
        return None
