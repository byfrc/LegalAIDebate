"""Compile a bounded lesson description into a self-contained v3 workspace."""
from __future__ import annotations

import html
from pathlib import Path
import re
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

from .agent_spec import WorkspacePage

if TYPE_CHECKING:
    from .teaching_builder import TeachingPlan


class Components(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rounds: int = Field(default=3, ge=1, le=8)
    hints: bool = True
    search: bool = False
    records: bool = False
    export: bool = False


MODES = {"case": "案例分析", "grading": "答题批改", "debate": "辩论对练", "compare": "双栏对照",
         "explain": "输入与讲解"}
TOOLS = {
    "search": r"检索|查找资料|搜索资料|查询资料",
    "records": r"保存|存档|记录练习|历史记录|查看记录|加载记录",
    "export": r"导出|下载文本",
    "hints": r"提示|线索",
}
NUMBERS = "一二三四五六七八"
NEGATED = re.compile(r"无需|禁止|取消|关闭|移除|不(?:要|需|允许|提供|启用|用|必|含|支持|保存|检索|导出|给|提示|记录|可|能|再|做|带|使用)")


def configure(plan: TeachingPlan, prompt: str, previous: TeachingPlan | None) -> None:
    # Explicit requests take precedence over inferred page type. Never enable
    # optional storage, retrieval or export on a model's suggestion alone.
    options = previous.components.model_copy() if previous else Components()
    for clause in re.split(r"[，。；,;\n]|但|改为|改成", prompt):
        for name, pattern in TOOLS.items():
            if match := re.search(pattern, clause):
                setattr(options, name, not NEGATED.search(clause[:match.end()]))
    number = re.search(r"(?<![第0-9一二三四五六七八九十])([0-9]+|[一二三四五六七八九十]+)\s*轮", prompt)
    if number:
        raw = number[1]
        count = int(raw) if raw.isascii() and len(raw) < 4 else 0
        if len(raw) == 1 and raw in NUMBERS:
            count = NUMBERS.index(raw) + 1
        if 1 <= count <= 8:
            options.rounds = count
        else:
            plan.limitations = ["内置对练支持 1 至 8 轮。请调整轮数或选择自定义工作台。", *plan.limitations[:5]]
    elif not previous and not re.search(r"第\s*[0-9一二三四五六七八九十]+\s*轮", prompt):
        options.rounds = plan.components.rounds
    plan.components = options
    chat = re.search(r"纯对话|(?:仅|只)(?:需要|需|用|要|通过)?(?:文字)?对话|(?:不要|不需要|无需)(?:专属)?(?:页面|工作台)", prompt)
    special = re.search(r"自定义(?:页面|工作台)|倒计时|计时器|排行榜|配色|颜色|画布|拖拽|动画|流程图|上传(?:文档|附件)|PDF|Excel|直接示范", prompt, re.I)
    explain = (re.search(r"左(?:侧|边|栏).{0,8}输入.{1,36}右(?:侧|边|栏).{0,8}(?:输出|显示|生成|展示|讲解|解释)", prompt, re.S)
               and re.search(r"讲解|解释|释义|概念|知识点", prompt)
               and not re.search(r"自定义|多轮|对练|计时|分栏输入|多个输入|两个输入|分别输入|对照|对比|批改|图表|选择题|按钮|第三栏|中间|联网|不要.{0,4}输入", prompt))
    if chat:
        plan.mode = "chat"
    elif special:
        plan.mode = "custom"
        plan.limitations = [f"内置组件未覆盖“{special[0]}”。可调整需求，或尝试自定义页面并在预览中核对。", *plan.limitations[:5]]
    elif explain:
        plan.mode = "explain"
    elif "直接讲解" in prompt and plan.mode != "explain":
        plan.mode = "custom"
    elif re.search(r"辩论|辩词|二辩|三辩|正反方|辩题", prompt) and re.search(
            r"多轮|轮数|对练|模拟|练.{0,5}辩论|[一二三四五六七八九十0-9]轮|二辩|三辩", prompt):
        plan.mode = "debate"
    elif re.search(r"对照|对比|比较|双栏|左右.{0,8}(辩词|观点|主张)", prompt):
        plan.mode = "compare"
    elif re.search(r"批改|批阅|改卷|答题训练|案例题点评", prompt):
        plan.mode = "grading"
    elif re.search(r"案例|案情|判决书|争点分析", prompt) and not re.search("生成辩词|题库|出题|选择题", prompt):
        plan.mode = "case"
    elif previous and not re.search(r"工作台|页面|按钮|对话", prompt):
        plan.mode = previous.mode
    elif re.search(r"页面|工作台|按钮", prompt) and plan.mode == "chat":
        plan.mode = "custom"
    if plan.mode == "explain" and not previous and "提示" not in prompt:
        options.hints = False
    if plan.mode in MODES and plan.title == "法学学习助教":
        plan.title = MODES[plan.mode] + "助教"


def teaching_rules(plan: TeachingPlan) -> str:
    if plan.mode == "explain":
        return ("根据当前输入直接讲解，不要求先作答。涉及条文时区分法条原文、概括和举例。"
                "没有直接对应的法条时如实说明，不能确认的条号、版本或原文标注待核实。")
    if plan.mode not in MODES:
        return ""
    rules = {
        "grading": "首次提交引用学生原句逐项评价并引导修改，补答后比较两次答案，再展示参考分析。",
        "case": "先让学生从案例中独立提炼争点、区分事实与推断，指出缺失材料。先点评，补答后再给参考分析。",
        "debate": "区分双方、轮次和辩手。按所选范围逐轮指出论据、回应和遗漏，给出下一轮改进建议。",
        "compare": "按双方原文对照主张、依据和论证缺口，分别给出可追问的问题。",
    }
    return (rules[plan.mode] + "未作答前不展示参考答案。提示只给线索。优先使用本次提供的标准，没有明确分值时仅给定性反馈。"
            "只依据本次输入和可靠资料作答，不补造缺失的发言或事实。")


ROOT = Path(__file__).with_name("teaching_assets")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def component_page(plan: TeachingPlan) -> WorkspacePage:
    """All executable source comes from bundled files. Plan strings are HTML text only."""
    kind, opts = plan.mode, plan.components
    lesson = {"case": "practice", "grading": "practice", "explain": "explain"}.get(kind, "sides")
    civil = any("民法" in r.request for r in plan.requirements) or "民法" in plan.title
    labels = ("正方", "反方") if kind == "debate" or any(
        re.search("辩词|正反方|辩题", r.request) for r in plan.requirements) else ("观点甲", "观点乙")
    values = dict(kind=kind, label=MODES[kind], title=plan.title, goal=plan.goal, feedback=plan.feedback,
                  left=labels[0], right=labels[1], rounds=str(opts.rounds),
                  subject="民法概念" if civil else "概念或问题", sample="善意取得" if civil else "请举例说明权利与义务的区别。",
                  explanation="相关法条与详细讲解" if civil else "讲解结果",
                  result=plan.result, sampleLabel="填入示例" if kind == "explain" else "填入模拟题",
                  problem="案例题" if kind == "grading" else "案件材料",
                  answer="我的作答" if kind == "grading" else "我的分析",
                  topic="辩题" if labels[0] == "正方" else "对照主题",
                  submit="提交作答" if kind == "grading" else "提交分析")
    enabled = {kind, lesson, *(k for k in TOOLS if getattr(opts, k))}
    fields = []
    capabilities = [{"id": "coach", "label": "学习反馈", "kind": "generate_text"}]
    if opts.search:
        capabilities.append({"id": "find", "label": "检索资料", "kind": "retrieve_knowledge"})
    if opts.records:
        fields = [{"key": key, "label": label, "kind": "text"} for key, label in
                  (("exercise", "练习输入"), ("review", "学习反馈"))]
        capabilities.extend([{"id": "save", "label": "保存练习", "kind": "save_record"},
                             {"id": "list", "label": "读取练习", "kind": "list_records"}])
    if opts.export:
        capabilities.append({"id": "export", "label": "导出复盘", "kind": "export_text"})

    def select(source):
        return re.sub(r"@@if (\w+)@@(.*?)@@end@@",
                      lambda m: m[2] if m[1] in enabled else "", source, flags=re.S)

    markup = read("index.html").replace("@@lesson@@", read(lesson + ".html"))
    markup = re.sub(r"@@(\w+)@@", lambda m: html.escape(values[m[1]]), select(markup))
    script = read("script.js").replace("/* lesson */", read(lesson + ".js"))
    script = select(script.replace("/* tools */", read("tools.js")))
    return WorkspacePage(files=[
        {"path": "index.html", "content": markup},
        {"path": "styles.css", "content": read("styles.css")},
        {"path": "script.js", "content": script},
    ], data_fields=fields, capabilities=capabilities)
