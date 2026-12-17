"""On-demand Chinese Law Dataset. Only bundled catalog IDs leave the machine."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import tempfile
from threading import RLock
import time

import httpx

from .rag import RetrievedChunk

BASES = (
    "https://cdn.jsdelivr.net/gh/lttxzmj/chinese-law-dataset@master",
    "https://raw.githubusercontent.com/lttxzmj/chinese-law-dataset/master",
)
MAX_FILE = 3 * 1024 * 1024
CACHE_LIMIT = 50 * 1024 * 1024
REFRESH_SECONDS = 86400
_LOCK = RLock()
NUMBER = r"[0-9零〇一二两三四五六七八九十百千万]+"
ARTICLE = re.compile(rf"第?({NUMBER})条(?:之({NUMBER}))?")
GUIDE = re.compile(rf"指导(?:性)?案例第?({NUMBER})号?")
TOPICS = {
    "civil-code": "违约责任|合同违约|违约金|侵权责任|善意取得|不当得利|无因管理|诉讼时效|人格权|离婚|遗产继承|民事行为能力|合同无效|合同解除|撤销权|居住权|物权",
    "criminal-law": "正当防卫|紧急避险|犯罪未遂|犯罪中止|共同犯罪|刑事责任年龄|盗窃罪|诈骗罪|故意杀人罪|故意伤害罪|自首|累犯",
    "criminal-procedure-law": "刑诉法|取保候审|刑事拘留|监视居住",
    "civil-procedure-law": "民诉法|民事诉讼管辖|财产保全",
    "labor-contract-law": "劳动合同|试用期|违法辞退|经济补偿金",
    "labor-law": "加班工资|工作时间和休息休假",
    "company-law": "股东出资|股东知情权|股东会|注册资本",
    "administrative-penalty-law": "行政处罚",
    "administrative-reconsideration-law": "行政复议",
    "personal-information-protection-law": "个人信息保护",
    "sfjs-mfd-hetong": "合同编通则解释|合同编通则司法解释",
}


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name("law_titles.json").read_text("utf-8"))["entries"]


def number(token):
    if not token:
        return 0
    digits = token.translate(str.maketrans("零〇一二两三四五六七八九", "001223456789"))
    if digits.isdecimal():
        return int(digits)
    value = current = 0
    for ch in digits:
        if ch.isdecimal():
            current = int(ch)
        else:
            value += (current or 1) * {"十": 10, "百": 100, "千": 1000, "万": 10000}[ch]
            current = 0
    return value + current


def article_ref(match):
    return tuple(number(t) for t in match.groups())


def compact(text):
    return re.sub(r"[\s《》]", "", text.replace("中华人民共和国", "")).replace("（", "(").replace("）", ")")


@lru_cache(maxsize=1)
def titles():
    return sorted(((compact(name), compact(case_no), key) for key, (name, case_no) in catalog().items()),
                  key=lambda row: -len(row[0]))


def select(query, manual):
    """Prefer explicit references. Never construct a URL from free-form input."""
    guide = GUIDE.search(query)
    if guide:
        key = f"guiding-cases/guiding-{number(guide[1])}"
        return [key] if key in catalog() else []
    matches = []
    rest = query
    for title, case_no, key in titles():
        if title in rest or (len(case_no) > 6 and case_no in rest):
            matches.append(key)
            rest = rest.replace(title, "")
            if case_no:
                rest = rest.replace(case_no, "")
    if matches:
        return matches[:2]
    for slug, pattern in TOPICS.items():
        if re.search(pattern, query):
            return ["laws/" + slug]
    if manual:
        part = ARTICLE.sub("", query).removeprefix("公报案例")
        if len(part) >= 3:
            return [key for title, _, key in reversed(titles()) if part in title
                    and ("公报案例" not in query or key.startswith("gazette-"))][:2]
    return []


def valid(data, key):
    if not isinstance(data, dict) or data.get("id") != key.split("/")[1] or data.get("title") != catalog()[key][0]:
        return False
    if key.startswith("laws/"):
        rows = data.get("articles")
        return (isinstance(rows, list) and bool(rows) and data.get("status") in ("effective", "pending")
                and isinstance(data.get("effectiveDate"), str)
                and all(isinstance(row, dict) and all(isinstance(row.get(k), str)
                        for k in ("id", "text", "displayNumber")) for row in rows))
    fields = ("gist", "facts", "result", "reasoning") if key.startswith("guiding-") else ("body",)
    return (any(data.get(k) for k in fields) and all(isinstance(data.get(k), list)
            and all(isinstance(t, str) for t in data[k]) for k in fields))


async def download(key):
    # No cookies, chat content, private documents, or user credentials.
    async with httpx.AsyncClient(timeout=3, follow_redirects=False) as client:
        for base in BASES:
            try:
                async with asyncio.timeout(4), client.stream("GET", f"{base}/{key}.json") as response:
                    response.raise_for_status()
                    body = bytearray()
                    async for block in response.aiter_bytes(65536):
                        body.extend(block)
                        if len(body) > MAX_FILE:
                            raise ValueError("oversized document")
                    doc = json.loads(body)
                    if valid(doc, key):
                        return doc
            except (httpx.HTTPError, ValueError, TimeoutError, RecursionError):
                continue
    return None


def terms(text):
    return {text[i:i+2] for i in range(len(text)-1)}


def rank(text, query, words):
    if not words:
        return 0
    hits = len(words & terms(text))
    if not hits:
        return 0
    return round(min(.94, .58 * hits / len(words) + (.32 if query in text else 0)
                     + min(.15, hits / max(len(text), 1))), 3)


def passages(doc, key, query, stamp):
    title = doc["title"]
    name = compact(title)
    query = query.replace(name, "")
    online = "Chinese Law Dataset · " + stamp
    if key.startswith("laws/"):
        effective = doc["effectiveDate"]
        if doc["status"] != "effective" or effective > date.today().isoformat():
            return []
        refs = {article_ref(m) for m in ARTICLE.finditer(query)}
        query = re.sub(r"请问|如何|什么是|解释|规定|什么|[，。？?]", "", query)
        focus = re.findall(TOPICS.get(doc["id"], r"(?!)"), query)
        words = terms(query)
        rows = []
        last_heading = None
        for i, row in enumerate(doc["articles"]):
            text = row["text"]
            if refs:
                m = ARTICLE.fullmatch(row["displayNumber"])
                if not m or article_ref(m) not in refs:
                    continue
                score = 1.
            elif not query:
                score = .5 / (i+1)
            else:
                score = rank(text, query, words)
                # A chapter heading is often a better match than an incidental mention.
                path = row.get("path")
                if isinstance(path, list) and path and isinstance(path[-1], str):
                    heading = re.sub(r"^第.+?[章节]", "", path[-1])
                    if len(heading) >= 2 and heading in query and heading in text:
                        score += .4 if heading != last_heading else .25
                    last_heading = heading
                if any(topic in text for topic in focus):
                    score += .25
                score = min(.96, score)
                if score < .12:
                    continue
            rows.append(RetrievedChunk(
                chunk_id=key + "/" + row["id"], doc_id=key, source_file=title,
                location=row["displayNumber"], document_type="law", score=round(score, 3),
                text=excerpt(text), jurisdiction="中华人民共和国", effective_date=effective or None,
                source=online, knowledge_scope="library",
            ))
        best = max((row.score for row in rows), default=0)
        return [row for row in rows if row.score >= best * .55] if query else rows

    guiding = key.startswith("guiding-")
    label = "指导性案例" + key.split("-")[-1] + "号" if guiding else "最高人民法院公报案例"
    fields = (("gist", "裁判要点"), ("result", "裁判结果"), ("reasoning", "裁判理由"),
              ("facts", "基本案情")) if guiding else (("body", catalog()[key][1] or "裁判文书"),)
    words = terms(GUIDE.sub("", query))
    rows = []
    for field, location in fields:
        paragraphs = doc[field]
        if field == "body":
            paragraphs = ["\n".join(paragraphs[j:j+10]) for j in range(0, len(paragraphs), 10)]
        for i, paragraph in enumerate(paragraphs):
            if not paragraph.strip():
                continue
            score = max(rank(paragraph, query, words), .99 if field == "gist" else .6 / (i+1))
            rows.append(RetrievedChunk(
                chunk_id=f"{key}/{field}/{i}", doc_id=key, source_file=f"{label} · {title}",
                location=location, text=excerpt(paragraph), score=round(score, 3), document_type="case",
                jurisdiction="中华人民共和国", source=online, knowledge_scope="library",
            ))
    return rows


def excerpt(text):
    return text if len(text) <= 1800 else text[:1800] + "…（节选）"


class LawLibrary:
    def __init__(self, base, username):
        self.root = base / "cache" / "law-library" / hashlib.sha256(username.encode()).hexdigest()

    def status(self):
        with _LOCK:
            sizes = [p.stat().st_size for p in self.root.glob("*.json")]
        return {"count": len(sizes), "bytes": sum(sizes), "limit": CACHE_LIMIT,
                "titles": len(catalog()), "online": not (self.root / "offline").exists()}

    def set_online(self, online):
        with _LOCK:
            self.root.mkdir(parents=True, exist_ok=True)
            flag = self.root / "offline"
            if online:
                flag.unlink(missing_ok=True)
            else:
                flag.touch()

    def clear(self):
        with _LOCK:
            for path in self.root.glob("*.json"):
                path.unlink(missing_ok=True)

    def save(self, path, doc):
        with _LOCK:
            self.root.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
                tmp = Path(f.name)
                f.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode())
            try:
                tmp.replace(path)
                files = sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime)
                total = sum(p.stat().st_size for p in files)
                for old in files:
                    if total <= CACHE_LIMIT:
                        break
                    total -= old.stat().st_size
                    old.unlink()
            finally:
                tmp.unlink(missing_ok=True)

    async def load(self, key):
        path = self.root / (key.split("/")[1] + ".json")
        cached = None
        try:
            modified = path.stat().st_mtime
            doc = json.loads(path.read_bytes())
            if valid(doc, key):
                cached = doc
        except (ValueError, OSError, RecursionError):
            pass
        if cached and time.time() - modified < REFRESH_SECONDS:
            return cached, "缓存 " + datetime.fromtimestamp(modified).date().isoformat()
        if not (self.root / "offline").exists():
            try:
                fresh = await download(key)
            except (OSError, httpx.HTTPError):
                fresh = None
            if fresh and not (self.root / "offline").exists():
                try:
                    self.save(path, fresh)
                except OSError:
                    return fresh, "在线读取，未能缓存"
                return fresh, "获取于 " + date.today().isoformat()
        if cached:
            return cached, "旧缓存，待核实 " + datetime.fromtimestamp(modified).date().isoformat()
        return None, "未获取正文，请检查联网设置或稍后重试"

    async def search(self, question, limit, manual=False):
        query = compact(question[:2000])
        keys = select(query, manual)
        if not keys:
            return [], "未匹配目录，请输入法规名称、指导案例编号或公报案名。" if manual else ""
        results = await asyncio.gather(*(self.load(key) for key in keys))
        rows, notices = [], []
        for key, (doc, stamp) in zip(keys, results):
            part = query
            if len(keys) > 1 and ARTICLE.search(query):
                start = query.find(compact(catalog()[key][0]))
                end = min((pos for other in keys if (pos := query.find(compact(catalog()[other][0]))) > start),
                          default=len(query))
                part = query[start:end]
            found = passages(doc, key, part, stamp) if doc else []
            if not found:
                reason = "未匹配到可用条文，条号或效力状态待核实" if doc else stamp
                notices.append(f"{catalog()[key][0]} · {reason}")
            rows.extend(found)
        rows.sort(key=lambda item: item.score, reverse=True)
        return rows[:limit], "。".join(notices)
