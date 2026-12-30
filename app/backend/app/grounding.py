"""Check verifiable references against this turn before displaying or storing an answer."""
from __future__ import annotations

import re
from .law_library import ARTICLE, GUIDE, NUMBER, article_ref, compact, number

_CITATIONS = re.compile(rf"(?:证据|来源|引用)\s*[：:#]?\s*((?:{NUMBER})(?:\s*[,、，和及]\s*{NUMBER})*)|[【\[]([0-9]+)[】\]]")
_URL = re.compile(r"https?://[^\s\]）)】<>，。；]+")
_DOCKET = re.compile(r"[（(][0-9]{4}[）)][\u4e00-\u9fffA-Za-z0-9]{1,22}号")
_DETAIL = re.compile(r"\d+(?:\.\d+)?(?:万元|元|年|个月|月|日|岁|人死亡)|"
                     r"(?:有期徒刑|拘役|判处|判刑)[零一二三四五六七八九十百\d]+年?|"
                     r"[\u4e00-\u9fff]某(?:某|甲|乙|丙)?")
_NAME = re.compile(r"(?:案名|案例名称|案件名称)\s*[:：]\s*[《“「]?([^，。\n（(】\[》”]{2,50}?案)(?:[》”「（(\s，。]|$)")
_TITLE = re.compile(r"(?:案名|案件名称|案例名称|案例分析|典型案例|案例[一二三四五]|真实案例)[：:]\s*([^（(，。\n：:]{2,52}?案)(?:[（(，。\s]|$)")
_INVENTED = re.compile(r"教学假设|假设案例|模拟案例|虚构案例|根据.{0,8}推断案情|案情.{0,8}推断|还原案情")
_CASE_SIGNAL = re.compile("案情|被告|判决|裁判|判处|原告|审理|审判|宣判|判刑|公诉|起诉|案号")


def case_sources(rows):
    return [row for row in rows if row.document_type == "case" or
            (row.document_type != "law" and _CASE_SIGNAL.search(row.text))]


def _normalized(s):
    return re.sub(r"[\s,*，]", "", compact(s))


def unsupported(answer, evidence, case=False):
    plain = answer.replace("*", "")
    for match in _CITATIONS.finditer(plain):
        for token in re.findall(NUMBER, match[1] or match[2]):
            if len(token) > 10 or not 1 <= number(token) <= len(evidence):
                return True
    urls = {row.source for row in evidence if row.source}
    if any(link.rstrip(".,;") not in urls for link in _URL.findall(plain)):
        return True
    if not case and not evidence:
        return False
    # A valid reference number can still point to the wrong document.
    for line in plain.splitlines():
        cited = [int(n) for n in re.findall(r"[【\[]证据\s*([0-9]{1,4})[】\]｜]", line)]
        if not cited:
            continue
        linked = " ".join(evidence[i - 1].source_file + " " + evidence[i - 1].text for i in cited)
        available = {number(m[1]) for m in GUIDE.finditer(linked) if len(m[1]) < 11}
        if any(len(m[1]) > 10 or number(m[1]) not in available for m in GUIDE.finditer(line)):
            return True
    source = "\n".join(f"{r.source_file} {r.location or ''} {r.text}" for r in evidence)
    guides = {number(m[1]) for m in GUIDE.finditer(source) if len(m[1]) < 11}
    if any(len(m[1]) > 10 or number(m[1]) not in guides for m in GUIDE.finditer(plain)):
        return True
    articles = {article_ref(m) for m in ARTICLE.finditer(source) if len(m[0]) < 30}
    for ref in ARTICLE.finditer(plain):
        if ref[0].startswith("第") and (len(ref[0]) >= 30 or article_ref(ref) not in articles):
            return True
    normalized = _normalized(source)
    if any(_normalized(item) not in normalized for item in _DOCKET.findall(plain)):
        return True
    if case:
        if _INVENTED.search(plain) or any(_normalized(n) not in normalized
                                        for n in _NAME.findall(plain) + _TITLE.findall(plain)):
            return True
        if "案情" in plain and all(r.document_type == "law" or
                (r.document_type == "case" and "基本案情" not in (r.location or "") and
                 "/body/" not in r.chunk_id) for r in evidence):
            return True
        if any(m[0] not in normalized for m in _DETAIL.finditer(_normalized(plain))):
            return True
    return False


def missing_answer(plan, rows):
    if plan.missing:
        return "请补充要查找的主题、案名或编号，以便确定你指的是哪一起案件。"
    if plan.case and plan.filters and not any(
            r.document_type == "case" or (r.knowledge_scope == "web" and plan.matches_scene(r.source_file + r.text))
            or (plan.matches_topic(r.text) and plan.matches_scene(r.text)) for r in case_sources(rows)):
        labels = "、".join(dict.fromkeys(filter(None, (plan.topic, plan.scene, *plan.filters))))
        other = "且不同于前文" if plan.more else ""
        return f"本轮没有找到同时符合「{labels}」{other}的可核实案例。可以放宽其中一项条件，或提供案号。"
    if plan.case and not case_sources(rows):
        if plan.more:
            return "本轮没有找到符合条件且不同于前文的可核实案例。请补充法院、年份或案号。"
        return "本轮没有找到可核实的案例原文或裁判摘录，无法据此说明具体案情及裁判结果。请补充案名、案号或提供原文。"
    return ""


def checked_answer(answer, rows, plan):
    missing = missing_answer(plan, rows)
    if missing:
        return missing
    if not unsupported(answer, rows, plan.case):
        return answer
    # Discard the entire unsupported narrative, including uncited follow-on claims.
    if not rows:
        return "本轮缺少可核实的引用来源。请补充原文或开启检索后重试。"
    result = ["有些引文或细节无法从本轮资料核实。以下仅列出可核对的原文摘录。"]
    cases = case_sources(rows)
    for i, row in enumerate(rows, 1):
        if plan.case and row not in cases and row.document_type != "law":
            continue
        heading = f"【证据{i}】{row.source_file} · {row.location or '摘录'}"
        # Render untrusted material as literal text, not active Markdown.
        result.append("    " + (heading + "\n" + row.text).replace("\n", "\n    "))
    return "\n\n".join(result)
