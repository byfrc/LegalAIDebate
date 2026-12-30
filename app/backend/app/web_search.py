"""Exa search for chat. Never fetch result URLs or send conversation history."""
from __future__ import annotations

import asyncio
from datetime import date
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

import httpx

from .rag import RetrievedChunk

ENDPOINT = "https://mcp.exa.ai/mcp"
MAX_BYTES = 512 * 1024
OBJECTIVE = "优先原始出处和权威机构，提供与查询直接相关的事实和来源。"
_HEADER = re.compile(r"^Title:[ \t]*(.+?)\nURL:[ \t]*(https?://[^\s]+)[ \t]*$", re.M)
_BODY = re.compile(r"^(?:Highlights|Text|Summary|Snippet):[ \t]*", re.M)


# Best effort only. The UI also exposes a switch for private questions.
_PRIVATE = re.compile(
    r"(?i)(?:https?://\S+|[\w.+-]+@[\w.-]+|(?<!\d)\d[\d -]{9,}\d[Xx]?|"
    r"(?:密码|密钥|验证码|password|api[_ -]?key|bearer|token)\s*[:：=]?\s*\S+|"
    r"\bsk-[\w-]{10,})"
)


def query_for(question: str) -> str:
    """Build a bounded query solely from this turn's text."""
    text = " ".join(_PRIVATE.sub(" ", question).split())
    return text[:240].strip() if any(c.isalnum() for c in text) else ""


def _safe_host(url):
    if len(url) > 2048 or re.search(r'[\x00-\x20\\<>"\x7f]', url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.username is not None or parts.port not in (None, 80, 443):
            return None
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", host) or host.endswith((".local", ".localhost")):
            return None
        return host
    except ValueError:
        return None


def _decode(raw):
    text = raw.decode("utf-8").strip()
    if text.startswith("{"):
        return json.loads(text)
    # Streamable HTTP returns an SSE message or a single JSON-RPC object.
    for event in text.replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(line[5:].strip() for line in event.splitlines() if line.startswith("data:"))
        if data:
            obj = json.loads(data)
            if isinstance(obj, dict) and obj.get("id") == 1:
                return obj
    raise ValueError("no search response")


def _rows(content, limit):
    rows, seen = [], set()
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "text":
            continue
        text = block["text"].replace("\r\n", "\n")
        headers = list(_HEADER.finditer(text))
        for i, header in enumerate(headers):
            title, url = header.groups()
            url = url.split("#", 1)[0]
            host = _safe_host(url)
            if not host or url in seen:
                continue
            part = text[header.end():headers[i + 1].start() if i + 1 < len(headers) else len(text)]
            marker = _BODY.search(part)
            if not marker:
                continue
            snippet = " ".join(part[marker.end():].split())
            if not snippet:
                continue
            seen.add(url)
            key = "web/" + sha256(url.encode()).hexdigest()[:24]
            rows.append(RetrievedChunk(
                chunk_id=key + "/excerpt", doc_id=key, source_file=title.strip()[:180],
                location=f"Exa 网页摘录 · {host} · 检索于 {date.today().isoformat()}",
                text=snippet[:1200] + ("…" if len(snippet) > 1200 else ""),
                source=url, document_type="web", knowledge_scope="web",
                score=round(1 / (len(rows) + 1), 3),
            ))
            if len(rows) >= limit:
                return rows
    return rows


async def search(query: str, limit: int):
    if not query.strip() or limit <= 0:
        return [], "未启用网页搜索。"
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "web_search_exa", "arguments": {
            "query": query, "numResults": max(3, limit), "objective": OBJECTIVE,
        }}}
    try:
        async with asyncio.timeout(15), httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
            async with client.stream("POST", ENDPOINT, json=request,
                                     headers={"Accept": "application/json, text/event-stream"}) as response:
                if response.status_code == 429:
                    return [], "Exa 搜索达到频率或额度限制，请稍后重试。"
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes(16384):
                    raw.extend(chunk)
                    if len(raw) > MAX_BYTES:
                        raise ValueError("oversized response")
        obj = _decode(raw)
        if obj.get("result", {}).get("isError") and re.search(
                r"rate.limit|quota|too many requests", str(obj["result"].get("content", "")), re.I):
            return [], "Exa 搜索达到频率或额度限制，请稍后重试。"
        if obj["id"] != 1 or obj["result"].get("isError"):
            return [], "Exa 暂时无法完成搜索，请稍后重试。"
        rows = _rows(obj["result"]["content"], limit)
    except (httpx.TimeoutException, TimeoutError):
        return [], "Exa 网页搜索超时，请稍后重试。"
    except httpx.HTTPError:
        return [], "Exa 网页搜索失败，请检查网络或稍后重试。"
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return [], "Exa 返回异常，无法核对网页来源。"
    return (rows, "") if rows else ([], "Exa 未返回可引用的网页摘录，请调整搜索词。")


def combine(local, web, limit, plan=None):
    """Reserve one web slot, then preserve the existing case/statute ordering."""
    if plan and plan.single and web and limit:
        from .law_library import GUIDE, number, pack_sections
        cases = [r for r in local if r.document_type == "case" and r.knowledge_scope == "library"]
        laws = [r for r in local if r.document_type == "law"]
        if cases:
            name = cases[0].source_file.split(" · ")[-1]
            match = next((r for r in web if name in r.source_file + r.text or
                          ((m := GUIDE.search(r.source_file)) and cases[0].doc_id == f"guiding-cases/guiding-{number(m[1])}")), None)
            if not match and plan.explicit_web:
                return [web[0], *laws[:1]][:limit]
            if not match or limit <= 1 + bool(laws):
                return local[:limit]
            parts = pack_sections(cases, limit - 1 - bool(laws))
            return (parts[:1] + laws[:1] + parts[1:] + [match])[:limit]
        return [web[0], *local][:limit]
    if local and limit == 1 and local[0].knowledge_scope == "library" and (
            local[0].document_type == "case" or local[0].score == 1):
        return local[:1]
    if not web or limit <= 0:
        return local[:max(0, limit)]
    rows, seen = [], set()
    keep = 2 if len(local) > 1 and local[0].document_type == "case" and local[1].document_type == "law" else 1
    for row in [web[0], *local[:keep], *web[1:2], *local[keep:], *web[2:]]:
        fingerprint = " ".join(row.text.lower().split())
        if fingerprint in seen:
            continue
        rows.append(row)
        seen.add(fingerprint)
        if len(rows) == limit:
            break
    return rows


def authority(url):
    """Rank by the actual host, never by a keyword in a path or a page title."""
    host = _safe_host(url) or ""
    tiers = (
        (5, ("www.court.gov.cn", "court.gov.cn", "www.spp.gov.cn", "spp.gov.cn", "rmfyalk.court.gov.cn",
             "flk.npc.gov.cn", "www.npc.gov.cn")),
        (4, ("court.gov.cn", "spp.gov.cn", "jcy.gov.cn", "npc.gov.cn")),
        (3, ("gov.cn", "chinacourt.org", "legaldaily.com.cn")),
        (2, ("news.cn", "xinhuanet.com", "people.com.cn", "cctv.com", "chinanews.com.cn")),
    )
    for weight, domains in tiers:
        if weight == 4 and host.endswith(("court.gov.cn", "jcy.gov.cn")):
            return weight
        if any(host == d or (weight != 5 and host.endswith("." + d)) for d in domains):
            return weight
    return 1


def _title_key(title):
    return re.sub(r"[\W_]+", "", re.split(r"\s+[-|_]\s+", title)[0]).casefold()


def rank_results(rows, plan):
    from .law_library import GUIDE, number

    candidates = []
    excluded_titles = {_title_key(v) for v in plan.exclude if v and not v.startswith(("web/", "guiding-", "gazette-"))}
    for row in rows:
        text = row.source_file + " " + row.text
        if row.doc_id in plan.exclude or _title_key(row.source_file) in excluded_titles:
            continue
        if plan.case:
            if not plan.matches_topic(text):
                continue
            if not plan.matches_scene(text) or (plan.focus and plan.focus not in text):
                continue
            if not re.search(r"案例|判决|裁判|判处|审理|被告人|案情|案号|判刑|宣判|审判|起诉", text):
                continue
            guide = GUIDE.search(text)
            required = GUIDE.search(plan.local)
            if required and (not guide or number(guide[1]) != number(required[1])):
                continue
            if guide and "guiding-cases/guiding-" + str(number(guide[1])) in plan.exclude:
                continue
            if any(name in text for name in plan.exclude if name and name.endswith("案")):
                continue
        candidates.append(row)
    candidates.sort(key=lambda row: (-authority(row.source),
                                      not (plan.topic and plan.topic in row.source_file), -row.score))
    selected, titles, snippets = [], set(), set()
    for row in candidates:
        title = _title_key(row.source_file)
        fragment = re.sub(r"\W+", "", row.text)[:160]
        if not title or not fragment or title in titles or fragment in snippets:
            continue
        if any(r.doc_id == row.doc_id for r in selected):
            continue
        titles.add(title)
        snippets.add(fragment)
        selected.append(row)
    return selected


async def planned_search(queries, plan, limit):
    """Try a second, official-source query only when the first lacks a good match."""
    candidates, notice = [], ""
    try:
        async with asyncio.timeout(18):
            for query in queries:
                rows, notice = await search(query, max(limit, 6) if plan.case else limit)
                candidates = rank_results(candidates + rows, plan)
                if candidates and authority(candidates[0].source) >= 3:
                    break
                if notice and "未返回" not in notice:
                    break
    except TimeoutError:
        notice = "Exa 网页搜索超时，请稍后重试。"
    if not candidates:
        return [], notice or "未检索到符合本轮条件的新网页。"
    return candidates[:limit], ""
