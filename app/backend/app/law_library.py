"""On-demand Chinese Law Dataset. Only bundled catalog IDs leave the machine."""
from __future__ import annotations

import asyncio
from dataclasses import replace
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
from . import case_index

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


CASE_REQUEST = re.compile(r"案例|判例|案件|裁判文书")
LAW_REQUEST = re.compile(r"法条|条文|法律依据|法律规定|法规|条款")
FOLLOWUP = re.compile(
    r"(?:请|麻烦|你能|能否|可以|直接|还有|有没有|有|再|另|换|继续|来|举|推荐|提供|不同|别|其他|类似|相似|同类|不一样|帮我|给我|为我|就此|上面|这个|该|相关|的|真实|典型|"
    r"联网|上网|在线|搜索|检索|查找|查询|查|搜|找|一下|一找|一查|一个|几个|一份|"
    r"指导性?|公报|案例|判例|法条|条文|法律依据|原文|出处|来源|并讲解|吗|吧|呢|[，。！？?,!])++"
)
NO_CONTEXT = "请补充要查找的主题、案名或编号。法律库仅检索内置目录，未搜索全网。"


def wants_case(query):
    return bool(CASE_REQUEST.search(re.sub(r"(?:不要|无需|不用|不需要)(?:找|查)?案例", "", query)))


def wants_law(query):
    return bool(ARTICLE.search(query) or LAW_REQUEST.search(
        re.sub(r"(?:不要|无需|不用|不需要)(?:找|查)?(?:法条|条文)", "", query)))


def followup(query):
    query = compact(query[:2000])
    if len(query) <= 80 and re.fullmatch(
            r"(?:最好是|最好|要求|最后|最终|有没有|再找一个|类似的|但是|而且|涉及|发生在|的|实施|作案|被|判处|判|未成年人|未|没有|"
            r"共同犯罪|共同作案|缓刑|无罪|实刑|学校|校园|网吧|超市|宿舍|[，。！？?,!])++", query
    ) and re.search("未成年人|共同犯罪|共同作案|缓刑|无罪|实刑|网吧", query):
        return True
    if len(query) <= 80 and re.fullmatch(
            r"(?:那|请问|请|有没有|有无|有|能否|是否|还有|发生在|在|关于|涉及|这个案子|这个|该案|本案|这起案件|"
            r"法院|最终|最后|后来|具体|判了|是什么|是|怎么|如何|判决|判刑|判|裁判结果|裁判理由|判罚|判的|量刑|"
            r"大学校园|高校|校园|学校|宿舍|入室|超市|公交车|网络|未成年人|大学生|基本案情|案情|里|中|的|案例|呢|吗|[，。！？?,!])++", query
    ) and re.search(r"判|量刑|案情|校园|高校|学校|宿舍|入室|超市|公交车|网络|未成年人|大学生", query):
        return True
    return bool(len(query) <= 80 and FOLLOWUP.fullmatch(query)
                and re.search(r"查|找|搜|类似|相似|再给我|换一个|再来|另一个|再举|有别的|检索|案例|判例|法条|条文|依据|原文|出处|来源", query))


def contextual_query(question, history):
    """Resolve only short, explicit continuations of consecutive user turns."""
    query = compact(question[:2000])
    if not followup(query):
        return query
    for message in reversed(history):
        if message["role"] != "user":
            continue
        previous = compact(message["content"][:2000])
        if followup(previous):
            if not (wants_case(query) or wants_law(query)):
                query = previous
            continue
        if not select(previous, False) and not (wants_case(query) and topic_cases(previous)):
            return query
        if GUIDE.search(previous):
            return previous
        if wants_law(query) or wants_case(query):
            previous = CASE_REQUEST.sub("", LAW_REQUEST.sub("", previous))
            return previous + "，" + query
        return previous
    return query


def topic_cases(query):
    # Only complete topic phrases or known legal terms qualify, never a loose
    # character overlap with a party name. Rank before fetching any documents.
    phrases = re.split(
        r"请|帮我|为我|给我|查找|查询|检索|搜索|找|举|推荐|讲解|分析|关于|涉及|有关|相关|"
        r"一个|一则|一起|几个|个|典型|真实|指导性?|公报|案例|判例|案件|裁判文书|的|与|和|[，。、？！：]", query)
    topics = {p for p in phrases if len(p) >= 3 or p in {"盗窃", "诈骗", "抢劫", "侵权", "工伤", "借贷"}}
    topics.update(p.removesuffix("罪") for p in tuple(topics) if p.endswith("罪"))
    for pattern in TOPICS.values():
        topics.update(re.findall(pattern, query))
    if not topics:
        return []
    candidates = []
    guiding_only = re.search(r"指导性?案例", query)
    for title, _, key in titles():
        if key.startswith("laws/") or ("公报案例" in query and not key.startswith("gazette-")):
            continue
        if guiding_only and not key.startswith("guiding-"):
            continue
        length = max((len(p) for p in topics if p in title), default=0)
        if length:
            candidates.append((-length, not key.startswith("guiding-"), len(title), key))
    return [item[-1] for item in sorted(candidates)[:2]]


def select(query, manual):
    """Prefer explicit references. Never construct a URL from free-form input."""
    guide = GUIDE.search(query)
    matches = []
    if guide:
        key = f"guiding-cases/guiding-{number(guide[1])}"
        if key not in catalog():
            return []
        if not wants_law(query):
            return [key]
        matches.append(key)
    rest = query
    for title, case_no, key in titles():
        if title in rest or (len(case_no) > 6 and case_no in rest):
            matches.append(key)
            rest = rest.replace(title, "")
            if case_no:
                rest = rest.replace(case_no, "")
    cases = [k for k in matches if not k.startswith("laws/")]
    laws = [k for k in matches if k.startswith("laws/")]
    if not laws:
        laws = ["laws/" + slug for slug, pattern in TOPICS.items() if re.search(pattern, query)][:1]
    if cases or wants_case(query):
        cases = cases or topic_cases(query)
        if wants_law(query) or (cases and any(k in matches for k in laws)):
            return cases[:1] + laws[:1]
        return cases[:2]
    if matches:
        return matches[:2]
    if manual and not wants_law(query):
        part = ARTICLE.sub("", query).removeprefix("公报案例")
        if len(part) >= 3:
            partial = [key for title, _, key in reversed(titles()) if part in title
                       and ("公报案例" not in query or key.startswith("gazette-"))][:2]
            if partial:
                return partial
    return laws


def merge_evidence(library, other, limit):
    """Keep one requested case and its companion statute before score ranking."""
    # Structured single-case sections are already in requested reading order.
    single_case = len({r.doc_id for r in library if r.document_type == "case"}) == 1
    if not single_case or library[0].document_type != "case":
        library = sorted(library, key=lambda row: -row.score)
    priority = []
    for kind in ("case", "law"):
        best = next((row for row in library if row.document_type == kind), None)
        if best and (kind == "case" or priority or best.score == 1):
            priority.append(best)
    if single_case and priority and priority[0].document_type == "case":
        priority.extend(row for row in library if row.doc_id == priority[0].doc_id)
    result, seen = [], set()
    for row in priority + sorted(library + other, key=lambda r: -r.score):
        if len(result) >= limit:
            break
        fingerprint = " ".join(row.text.lower().split())
        if fingerprint and fingerprint not in seen:
            result.append(row)
            seen.add(fingerprint)
    return result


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
                location=(f"{location} · 第{i*10+1}–{min(i*10+10, len(doc[field]))}段" if field == "body"
                          else f"{location} · 第{i+1}段"), text=excerpt(paragraph), score=round(score, 3), document_type="case",
                jurisdiction="中华人民共和国", source=online, knowledge_scope="library",
            ))
    return rows


def matched_sections(doc, rows, plan):
    """Surface the matching original paragraph even beyond the default excerpt."""
    if not rows:
        return rows
    focus = case_index.focus_text(plan.description or plan.local)
    words = set(case_index.grams(focus))
    if not words:
        return rows
    key = rows[0].doc_id
    def relevance(text):
        return sum(w in text for w in words) + 3 * sum(w in text for w in plan.filters)

    def passage(field, i, text, label):
        # Centre long excerpts on the densest matching window.
        offset = max(range(0, max(1, len(text)-800), 850), key=lambda j: relevance(text[j:j+1600]))
        snippet = ("…（节选）" if offset else "") + excerpt(text[offset:])
        return replace(rows[0], text=snippet, chunk_id=f"{key}/{field}/{i}",
                       location=f"{label} · 第{i+1}段", score=.98)

    if "body" in doc:
        ranked = sorted(enumerate(doc["body"]), key=lambda pair: -relevance(pair[1]))
        return [passage("body", i, t, doc.get("caseNumber") or "裁判文书")
                for i, t in ranked if t.strip()][:10]
    for field, label in (("facts", "基本案情"), ("reasoning", "裁判理由"), ("result", "裁判结果")):
        if not doc[field]:
            continue
        i, value = max(enumerate(doc[field]), key=lambda pair: relevance(pair[1]))
        if relevance(value) and value not in excerpt("\n".join(doc[field])):
            rows = [r for r in rows if f"/{field}/" not in r.chunk_id]
            rows.append(passage(field, i, value, label))
    return rows


def excerpt(text):
    return text if len(text) <= 1800 else text[:1800] + "…（节选）"


def _section(rows, field):
    """Keep consecutive original paragraphs with their exact range and field."""
    parts = [r for r in rows if r.chunk_id.split("/")[-2] == field]
    if not parts:
        return None
    first = parts[0]
    if len(parts) == 1 or field == "body":
        return first
    text = []
    for item in parts:
        text.append(item.text)
        if sum(map(len, text)) >= 1800:
            break
    last = int(parts[len(text)-1].chunk_id.split("/")[-1])
    return replace(first, text=excerpt("\n".join(text)),
                   location=first.location.replace("第1段", f"第1–{last+1}段"),
                   chunk_id=f"{first.chunk_id}-{last}")


def pack_sections(rows, limit):
    """Fit a single case into the remaining evidence slots without losing provenance."""
    if limit <= 0:
        return []
    if len(rows) <= limit:
        return rows
    tail = rows[limit-1:]
    budget = 3000 // len(tail)
    text = "\n\n".join(f"【{r.location}】\n" + (r.text if len(r.text) <= budget else r.text[:budget] + "…（节选）")
                       for r in tail)
    return rows[:limit-1] + [replace(tail[0], text=text, location="；".join(r.location for r in tail),
                                   chunk_id=tail[0].doc_id + "/" + "+".join(r.chunk_id.split("/")[-2] for r in tail))]


def case_sections(rows, limit, ruling=False):
    if not rows:
        return []
    if rows[0].doc_id.startswith("gazette-"):
        return rows[:limit]
    fields = ("result", "reasoning", "facts") if ruling else ("facts", "result", "reasoning")
    parts = [part for field in fields if (part := _section(rows, field))]
    if not any("/reasoning/" in part.chunk_id for part in parts):
        gist = next((r for r in rows if "/gist/" in r.chunk_id), None)
        if gist:
            parts.insert(0 if len(parts) < 2 else len(parts), gist)
    return pack_sections(parts, limit)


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
        if (self.root / "offline").exists():
            return None, "离线且无可用缓存，未获取正文"
        return None, "下载失败，未获取正文，请稍后重试"

    async def search(self, question, limit, manual=False, *, previous_cases=(), plan=None):
        query = compact(question[:2000])
        if limit <= 0:
            return [], "证据数量为 0，已关闭检索。"
        keys = select(query, manual)
        if plan is None:
            from .case_search import case_plan
            plan = case_plan(query)
        local_docs = {}
        mode = ""
        manual_description = manual and not keys and not wants_law(query)
        case_lookup = plan.case or wants_case(query) or any(not k.startswith("laws/") for k in keys)
        if manual_description or (not plan.missing and case_lookup):
            indexed = await asyncio.to_thread(case_index.retrieve, query, plan, keys, previous_cases)
            if indexed is not None:
                local_docs, mode = indexed
                keys = list(local_docs) + [k for k in keys if k.startswith("laws/")]
                if not keys:
                    return [], mode + "未匹配到符合条件的案例。"
        if not keys and followup(query):
            return [], NO_CONTEXT
        if not keys:
            if manual or wants_case(query) or GUIDE.search(query):
                return [], "未匹配目录，请输入法规名称、指导案例编号或公报案名。"
            return [], ""

        async def resolve(key):
            if key in local_docs:
                return local_docs[key], "内置案例库 · " + mode
            return await self.load(key)

        results = await asyncio.gather(*(resolve(key) for key in keys))
        rows, notices = [], []
        for key, (doc, stamp) in zip(keys, results):
            part = query
            if len(keys) > 1 and all(k.startswith("laws/") for k in keys) and ARTICLE.search(query):
                start = query.find(compact(catalog()[key][0]))
                end = min((pos for other in keys if (pos := query.find(compact(catalog()[other][0]))) > start),
                          default=len(query))
                part = query[start:end]
            found = passages(doc, key, part, stamp) if doc else []
            if not found:
                reason = "未匹配到可用条文，条号或效力状态待核实" if doc else stamp
                notices.append(f"{catalog()[key][0]} · {reason}")
            if key in local_docs and mode != "精确定位":
                found = matched_sections(doc, found, plan)
            if key not in local_docs and (plan.scene or plan.filters) and found and found[0].document_type == "case":
                if not plan.matches_scene("".join(r.text for r in found) + found[0].source_file,
                                          "".join(doc.get("result", [])), "".join(doc.get("facts", []))):
                    continue
            rows.extend(found)
        if previous_cases:
            alternatives = [r for r in rows if r.doc_id not in previous_cases]
            if any(r.document_type == "case" for r in alternatives):
                rows = alternatives
            elif any(r.document_type == "case" for r in rows):
                rows = alternatives
                notices.append("本次匹配中没有其他可用案例")
        if wants_case(query) and not previous_cases and not any(r.document_type == "case" for r in rows):
            notices.append("仅检索到法条，未匹配可用案例。" if rows else "未取得可用案例。")
        if local_docs and not plan.single and len(local_docs) > 1:
            # Preserve document rank when passage scores tie, and diversify before adding details.
            chosen = []
            for i, key in enumerate(local_docs):
                group = [r for r in rows if r.doc_id == key]
                if group:
                    chosen.append(replace(max(group, key=lambda r: r.score), score=1-i*.01))
            laws = [r for r in rows if r.document_type == "law"]
            return merge_evidence(chosen + laws, [], limit), "。".join(notices)
        if plan and plan.single:
            cases = [r for r in rows if r.document_type == "case"]
            if cases:
                laws = sorted((r for r in rows if r.document_type == "law"), key=lambda r: -r.score)
                group = [r for r in cases if r.doc_id == cases[0].doc_id]
                sections = case_sections(group, max(1, limit - bool(laws)), plan.ruling)
                return (sections[:1] + laws[:1] + sections[1:] + laws[1:])[:limit], "。".join(notices)
        rows.sort(key=lambda r: -r.score)
        return merge_evidence(rows, [], limit), "。".join(notices)
