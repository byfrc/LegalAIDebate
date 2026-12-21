"""One optional decision per turn. The working plan stays with the editor."""
import re

from pydantic import BaseModel, ConfigDict, Field

from .schemas import CloudChoice


class Guidance(BaseModel):
    message: str
    choices: list[str] = Field(default_factory=list)
    ask: bool = False


class TrialExchange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    user: str = Field(min_length=1, max_length=4000)
    assistant: str = Field(min_length=1, max_length=16000)


class TrialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: str = Field(min_length=1, max_length=64)
    instructions: str = Field(min_length=1, max_length=4000)
    response_style: str = Field(max_length=800)
    prompt: str = Field(min_length=1, max_length=4000)
    history: list[TrialExchange] = Field(default_factory=list, max_length=4)
    cloud: CloudChoice | None = None


GUIDE_PROMPT = """
你也是正在与创作者聊天的制作助手。创作者可能是给自己学习的学生、队友、教师或研究者。不要默认在授课。title 是可直接保存的名称，不要抄写“助教名称”等字段说明。先理解他遇到的实际困难，适合用对话解决时用 chat。用已有方案和其中 questions 的上一个问题理解本次短回答，优先采用新决定，不要把制作过程写成助手的职责。
在上述 JSON 另加 choices 字段。想法模糊时，questions 只写一个影响使用体验、紧扣具体困难的问题，choices 给出 2 到 4 个互不重复、可以直接作为回答的简短建议。不要例行询问身份、课程或教学目标。需求充分、已回答关键问题或让你自行决定时，questions 和 choices 都填 []。即使还要询问，也给出可用的暂定方案。"""


def guide(plan, prompt, previous, choices, direct, turns):
    """Keep an escape hatch and deterministic choices for small/offline models."""
    prior = previous.questions[0] if previous and previous.questions else ""
    original = " ".join(r.request for r in plan.requirements if r.origin == "explicit")
    text = original + " " + prompt
    model_question = plan.questions[0] if plan.questions else ""
    plan.questions = []

    def ask(question, options):
        plan.questions = [question]
        return Guidance(message=question, choices=list(dict.fromkeys(options))[:4], ask=True)

    ready = Guidance(message=plan.goal)
    # Short replies like “多轮” refer to the pending decision, even on the
    # last turn. Resolve that decision before applying the question limit.
    debate = re.search(r"辩论|辩词|辩题|辩手|辩赛|辩论队", text)
    chat = re.search(r"纯对话|(?:只|仅)(?:用|通过|需要)?对话|不(?:要|需要)工作台", prompt)
    multi = re.search(r"多轮|[2-8二三四五六七八]轮|轮数|二辩|三辩|逐轮", prompt)
    compare = re.search(r"对比|对照|分析.{0,12}辩词|辩词.{0,10}(分析|复盘)|训练复盘|单轮|一轮", prompt)
    if debate and not chat and plan.mode != "custom" and (prior or not previous):
        if multi:
            plan.mode = "debate"
        elif compare:
            plan.mode = "compare"
    if plan.title in ("助教名称", "助手名称", "标题"):
        plan.title = previous.title if previous else ("辩论训练助手" if debate else "法学学习助手")
    skip = re.search(r"你看着|你决定|你来定|你来设计|直接(?:生成|做|创建)|先做|先生成|不用问|跳过|都行|随便", prompt)
    if direct or turns >= 2 or skip or (previous and not prior):
        return ready
    if re.search("冲突|矛盾|二选一", model_question):
        return ask(model_question, choices or ["只用对话", "使用工作台"])
    if debate and not chat:
        if multi:
            return ready
        if compare:
            if not re.search("左右|双栏|单轮|一轮|只分析|工作台|同一轮", text):
                return ask("训练时，你们更想对照一次发言，还是跟踪几轮攻防？",
                           ["只对照一轮双方辩词", "多轮辩论，分别记录一辩、二辩和三辩"])
            return ready
        if not previous and not re.search("工作台|对话|模拟|分析|整理|质询|生成|复盘|准备立论|查找|批改|裁判|攻防|对练", prompt):
            return ask("这场辩论里，你最想让助手帮你做什么？",
                       ["梳理辩题和双方论据", "只用对话模拟对方质询", "分析双方训练时的辩词"])
    if previous or chat:
        return ready
    if re.search(r"工作台|纯对话|只用对话|仅用对话|批改|先.{1,40}再|每次|对照|逐项|按钮|左右|分步|对练", prompt):
        return ready
    if re.search("记不住|分不清|容易混|混淆|总是忘|记忆", prompt):
        return ask("遇到容易混淆的知识点，你希望怎么练？",
                   ["双栏对照两个概念和例子", "只用对话，每次给我一个小案例让我判断", "先让我回忆，再提示遗漏"])
    if len(prompt) < 60 and (model_question or choices):
        return ask(model_question or "你希望先从哪一步开始？", choices)
    if re.search("案例|案情|判决书", prompt):
        return ask("读案例时，哪一步最需要帮助？",
                   ["只用对话带我梳理案情", "让我先提炼争点和事实，再分析案例", "按我的评分标准批改答案"])
    if len(prompt) <= 25:
        return ask(model_question or "你希望怎么使用这个助手？",
                   choices or ["用对话帮我理清思路", "先让我作答，再逐项批改", "双栏对照材料和观点"])
    return ready
