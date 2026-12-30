"""Plan legal searches locally. Never forward prior messages to a search provider."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .law_library import (GUIDE, TOPICS, catalog, compact, contextual_query,
                          followup, number, wants_case)

# Only these public topic labels and catalogue IDs may cross turns in a web query.
_TOPICS = re.compile("|".join([*TOPICS.values(),
    "强制猥亵|猥亵儿童|猥亵|盗窃|合同诈骗|诈骗|抢劫|故意伤害|杀人|强奸|交通肇事|"
    "校园霸凌|校园欺凌|未成年人保护|劳动争议|侵犯著作权|知识产权|著作权|名誉权|"
    "民间借贷|借贷|工伤|侵权|危险驾驶|贪污|受贿|网络暴力|个人信息|高空抛物|劳动仲裁"]))
_SCENE = re.compile("大学校园|高校|校园|学校|宿舍|入室|超市|公交车|网络|未成年人|大学生")
_MORE = re.compile(r"再(?:给我|帮我|为我)?(?:来|找|查|搜|举|提供|推荐)|再给我|另一个|换一|不同的|不一样|类似|相似|别的|其他案例")
_RULING = re.compile(r"判决|裁判结果|怎么判|如何判|判了|判刑|判罚|量刑|裁判理由|法院.*判")
_MULTI = re.compile(r"(?:[2-9二两三四五六几多数]个|[2-9二两三四五六几多数][起则件]|对比|比较|多个案例)")
_EXAMPLE = re.compile(r"虚构|假设|模拟案例|编写案例|编一个|创作|写一篇|润色|翻译|改写|撰写")
_FETCH = re.compile(r"查|找|搜索|举|推荐|提供|给我|输出|真实|判例|指导性?案例|典型案例|案例[。？?]?$")


@dataclass(frozen=True)
class Plan:
    local: str
    topic: str = ""
    scene: str = ""
    case: bool = False
    single: bool = False
    more: bool = False
    ruling: bool = False
    missing: bool = False
    exclude: frozenset[str] = frozenset()
    focus: str = ""
    explicit_web: bool = False
    web_focus: str = ""
    filters: tuple[str, ...] = ()
    description: str = ""

    def matches_topic(self, text):
        if self.topic in ("校园霸凌", "校园欺凌"):
            return bool(re.search(r"(校园|学生|同学).{0,8}(霸凌|欺凌|欺负)", text))
        return not self.topic or self.topic in text

    def matches_scene(self, text, result="", facts=""):
        if "不构成犯罪" in self.filters and self.topic:
            negative = r"(?:不构成|不认定为|未认定为|不能认定为|不成立)" + re.escape(self.topic)
            # A defence argument quoted by the court is not a finding.
            ruling = result or "\n".join(s for s in re.split("[。；\n]", text)
                                        if re.search("法院|判决|裁判|本院", s)
                                        and not re.search("辩护|辩解|主张|诉称|抗辩|上诉称", s))
            if not re.search(negative, ruling):
                return False
        for label in self.filters:
            source = (result or text) if label in ("未判实刑", "无罪", "缓刑") else text
            if not re.search(_CONDITIONS[label][1], source):
                return False
            if label == "未成年人" and re.search("未成年人(?:实施|作案|犯罪)", self.description):
                if not re.search(r"未成年人犯罪|未成年被告人|被告人[^。；]{0,35}(?:未成年|1[0-7]周岁|十[一二三四五六七]周岁)", facts or text):
                    return False
        aliases = {"大学校园": r"大学|高校|学院", "高校": r"大学|高校|学院", "校园": _CONDITIONS["校园"][1], "学校": _CONDITIONS["校园"][1],
                   "未成年人": _CONDITIONS["未成年人"][1]}
        return not self.scene or bool(re.search(aliases.get(self.scene, re.escape(self.scene)), text))

    def searches(self, current):
        if not current or self.missing or self.web_focus:
            return []
        if not self.case:
            return [current]
        ref = GUIDE.search(self.local)
        terms = " ".join(dict.fromkeys(filter(None, (self.topic, self.scene, *self.filters, self.focus))))
        if not self.topic and not self.focus and not ref and self.description == self.local:
            return [current]
        if ref:
            terms = f"指导案例{number(ref[1])}号"
        if not terms:
            return [current]
        detail = "判决结果 裁判理由" if self.ruling else "真实案例 基本案情 裁判结果"
        if self.more:
            detail = "法院公开判决 典型案件 判处"
        return [f"{terms} {detail}", f"{terms} 典型案例 法院 判决 site:gov.cn"]


def _topic(text):
    match = _TOPICS.search(text)
    if not match:
        return ""
    return match[0] if match[0] == "共同犯罪" else match[0].removesuffix("罪")


def _scene(text):
    match = _SCENE.search(text)
    return match[0] if match else ""


def case_plan(question, history=()):
    query = compact(question[:2000])
    continuing = followup(query)
    earlier = []
    earlier_query = ""
    scene = _scene(query)
    constraints = list(conditions(query))
    descriptions = [query]
    previous = []
    if continuing and history and history[-1]["role"] == "assistant":
        previous = history[-1].get("evidence") or []
    if continuing:
        for item in reversed(history):
            if item["role"] == "assistant":
                earlier.extend(item.get("evidence") or [])
                continue
            if item["role"] == "user":
                earlier_query = compact(item["content"][:2000])
                scene = scene or _scene(earlier_query)
                constraints.extend(conditions(earlier_query))
                descriptions.append(earlier_query)
                if not followup(earlier_query):
                    break
    resolved = contextual_query(query, history)
    topic = _topic(query) or _topic(resolved)
    if continuing and wants_case(earlier_query) and not followup(earlier_query):
        topic = _topic(earlier_query) or topic
        if followup(resolved):
            resolved = earlier_query
    more = continuing and bool(_MORE.search(query))
    ruling = bool(_RULING.search(query) and "案情" not in query)
    web_focus = ""
    focus = ""
    if continuing and not more and not conditions(query) and (ruling or "案情" in query or "本案" in query):
        key = next((row.get("doc_id") for row in previous if row.get("document_type") == "case"
                    and row.get("knowledge_scope") == "library" and row.get("doc_id") in catalog()), None)
        if key:
            focus = catalog()[key][0]
            resolved = focus + "案例"
            topic = topic or _topic(focus)
        elif topic or wants_case(earlier_query):
            web_focus = next((row["doc_id"] for row in previous if row.get("knowledge_scope") == "web"
                              and row.get("document_type") == "web" and row.get("doc_id")), "")
    if continuing and topic and followup(resolved):
        resolved = topic + "案例"
    missing = continuing and followup(resolved) and not web_focus
    if continuing and (more or scene) and topic and not focus:
        resolved = topic + "案例"
    case = bool((wants_case(resolved) or GUIDE.search(resolved) or focus or web_focus) and
                (_FETCH.search(resolved) or continuing or topic or focus) and not _EXAMPLE.search(resolved))
    excluded = set()
    if more:
        for row in earlier:
            if row.get("knowledge_scope") not in ("web", "library"):
                continue
            excluded.update(v for v in (row.get("doc_id"), row.get("source_file")) if v)
            if row.get("document_type") == "case" and row.get("source_file"):
                excluded.add(row["source_file"].split(" · ")[-1])
            match = GUIDE.search(row.get("source_file", ""))
            if match:
                excluded.add("guiding-cases/guiding-" + str(number(match[1])))
    return Plan(local=resolved, topic=topic, scene=scene, case=case,
                single=case and not _MULTI.search(resolved), more=more, ruling=ruling,
                missing=missing, exclude=frozenset(excluded), focus=focus, web_focus=web_focus,
                filters=tuple(dict.fromkeys(constraints)) if case else (),
                description=" ".join(reversed(descriptions))[:2000] if case else "",
                explicit_web=bool(re.search("网页|互联网|联网|网站|网址", query)))

# Only these fixed labels can be carried into a subsequent web search.
_CONDITIONS = {
    "不构成犯罪": (r"(?:不构成|没有认定构成|未认定构成|不成立|不认定为).{1,10}罪", r"不构成|不认定为|未认定为|不能认定为|不成立"),
    "校园": (r"学校|校园|高校", r"学校|校园|中学|小学|大学|高校|校内|学院"),
    "未成年人": (r"未成年|不满18周岁", r"未成年|不满十八周岁|1[0-7]周岁|十[一二三四五六七]周岁"),
    "未判实刑": (r"(?:没有|未|不)(?:被)?判(?:处)?实刑", r"(?<!不适用)(?<!撤销)(?<!不得适用)(?<!未判)缓刑|免予刑事处罚|免除处罚|宣告.{0,15}无罪|单处罚金|判处管制"),
    "共同犯罪": (r"共同犯罪|共同作案|结伙作案", r"共同犯罪|共同实施|伙同|共犯|共同作案"),
    "缓刑": (r"(?<!不适用)(?<!撤销)(?<!未判)缓刑", r"(?<!不适用)(?<!撤销)(?<!不得适用)(?<!未判)缓刑"),
    "未适用缓刑": (r"不适用缓刑|未判缓刑|撤销缓刑", r"不适用缓刑|未判缓刑|撤销缓刑|不得适用缓刑"),
    "无罪": (r"无罪", r"宣告.{0,18}无罪|判决.{0,18}无罪|判处.{0,18}无罪"),
    "外卖": (r"外卖|送餐", r"外卖|送餐"),
    "学生霸凌": (r"被同学围殴|学生被欺负", r"同学|学生霸凌|校园欺凌"),
    "网吧": (r"网吧", r"网吧|互联网上网服务营业场所"),
    "自助结账": (r"自助结账|漏扫码|少扫码", r"自助结账|自助收银|漏扫|少扫"),
}


def conditions(text):
    return tuple(label for label, (pattern, _) in _CONDITIONS.items() if re.search(pattern, text))
