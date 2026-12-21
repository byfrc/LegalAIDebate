"""Decide which surfaces can change and enforce that decision after generation."""
from __future__ import annotations

from html.parser import HTMLParser
import re

from .agent_spec import workspace_capabilities


class BuildIssue(Exception):
    def __init__(self, code, message, status=502, *, file=None, line=None, column=None,
                 phase="generation", suggestion="请检查本次要求后重试。", reason=None):
        self.code, self.message, self.status = code, message, status
        self.file, self.line, self.column = file, line, column
        self.phase, self.suggestion, self.reason = phase, suggestion, reason or code
        self.recovery = None
        super().__init__(message)

    def detail(self, stage, diagnostic):
        return dict(stage=stage, phase=self.phase, file=self.file, line=self.line, column=self.column,
                    code=self.code, reason=self.reason, suggestion=self.suggestion, diagnostic=diagnostic,
                    retryable=self.status != 422, message=self.message, recovery=self.recovery)


FILES = {
    "style": {"styles.css"}, "layout": {"index.html", "styles.css"},
    "content": {"index.html"}, "interaction": {"script.js"},
    "page": {"index.html", "styles.css", "script.js"}, "rules": set(),
}
GUIDANCE = {
    "style": "只追加必要的样式，使用页面已有选择器。",
    "layout": "只调整布局。保留现有文字、输入、按钮、标识和交互，优先用 CSS 完成。",
    "content": "只修改可见文字、标题、占位或说明。不得修改标签结构、控件 id 和代码。",
    "interaction": "只修改当前脚本逻辑，保留现有控件和平台能力。仅返回必要的文件片段。",
    "page": "仅修改本次提到的部分，保留已有功能和未涉及的外观。",
}
REPAIR = {
    "blank": "空输入不能提交生成请求。",
    "duplicate": "请求完成前应阻止重复提交。",
    "result": "请绑定生成按钮并在可见区域展示返回的 text。",
    "retain": "请求失败时请保留输入并恢复提交按钮。",
    "order": "新增事件后应按日期升序显示。",
    "edit": "编辑时请回填事件并在保存时更新原记录。",
    "remove": "删除时只移除所选事件。",

    "script": "脚本无法启动。核对语法、变量作用域及元素引用，不要使用其他闭包的变量。",
    "control": "新增按钮未绑定事件。为新增按钮逐一绑定操作并保留原有控件标识。",
    "style": "样式无法应用。核对 HTML 中实际存在的选择器、属性名和值。",
    "overflow": "页面在窄屏横向溢出。允许控件收缩换行，避免固定最小宽度。",
    "empty": "页面没有可见内容。保留原有可见页面和输入区域。",
    "scope": "上次修改超出允许范围。保留受保护的文件、能力及标识。",
    "markup": "上次 HTML 有重复控件或非法标签。仅用唯一标识，不复制已存在的控件。",
    "binding": "有控件引用失效。保留原控件 id 并正确绑定事件。",
    "patch": "上次文件修改无法应用。请使用原文件内唯一的原文锚点，返回最小有效改动。",
    "interaction": "检查交互代码、元素标识、按钮和已声明的平台调用。",
    "format": "严格遵循指定 JSON 格式和字段长度，不要使用代码围栏。",
}


def choose_scope(prompt, requested="auto"):
    if requested != "auto":
        return requested
    # Ignore preservation clauses, e.g. “只改配色，保留倒计时和布局”.
    text = re.sub(r"(?:不要改|保持|保留|别动|不要动|不改变)[^，,。；;\n]*", "", prompt)
    rules = re.search(r"助[教手](?:的)?(?:角色|指令|语气|口吻|提示词|教学规则)|(?:回答|回复|对话)(?:的)?(?:风格|语气|口吻)|教学规则|系统提示词", text)
    if rules:
        text = text.replace(rules[0], "")
    style = re.search(r"立体|颜色|配色|背景|[红橙黄绿青蓝紫黑白灰]色|阴影|渐变|圆角|边框|字号|字体|样式|美化|间距|风格|对比度|CSS", text, re.I)
    layout = re.search(r"排版|布局|分栏|排列|左右互换|并排|上下排列|移到|移动到|放到|宽度|高度|响应式|窄屏|适配手机|@media", text, re.I)
    content = re.search(r"文案|占位符|按钮文字|标题文字|提示文字|改名|重命名|改写.*标题|[”」\"]\s*(?:改为|改成|换成|替换为)\s*[“「\"]", text)
    behavior = re.search(r"交互|点击|逻辑|脚本|JS\b|轮数|自动计算|校验|触发|计时.*(?:改|变|调整)|默认.*秒", text, re.I)
    add = re.search(r"(?:新增|增加|添加|加上|加一个|加个|删除|移除|插入|去掉)(?![^，。]{0,4}(?:阴影|圆角|边框|渐变|背景色))", text)
    if rules:
        if (style or layout or content or behavior) and re.search(r"页面|工作台|按钮|输入框|配色|布局", text):
            raise BuildIssue("scope", "本次同时涉及助教指令和页面。请分别修改，或先选择其中一个范围。", 422)
        return "rules"
    if add or re.search(r"HTML|新增功能|检索资料|保存练习|导出复盘", text, re.I):
        return "page"
    if sum(bool(item) for item in (style or layout, content, behavior)) > 1:
        return "page"
    if layout:
        return "layout"
    if style:
        return "style"
    if content:
        return "content"
    if behavior:
        return "interaction"
    return "page"


class _Markup(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags, self.words, self.controls, self.executable = [], [], [], []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        fixed = tuple(sorted((name, value or "") for name, value in attrs
                             if name not in {"placeholder", "aria-label", "title", "alt"}))
        self.tags.append((tag, fixed))
        if tag in {"button", "input", "textarea", "select", "form"}:
            self.controls.append((tag, dict(attrs).get("id") or "", dict(attrs).get("type") or ""))
        if tag in {"script", "iframe", "object", "embed", "base", "link", "meta"} or any(
                name.startswith("on") or (value or "").strip().lower().startswith("javascript:")
                for name, value in attrs):
            self.executable.append((tag, fixed))

    def handle_endtag(self, tag):
        self.tags.append(("/" + tag, ()))

    def handle_data(self, data):
        if data.strip():
            self.words.append(data.strip())


def enforce_scope(scope, allowed, before, after, changed):
    if not set(changed) <= allowed:
        raise BuildIssue("scope", "修改涉及受保护的文件，请调整范围或取消对应保护。")
    if scope != "page" or "script.js" not in allowed:
        if (workspace_capabilities(before) != workspace_capabilities(after) or
                before.data_fields != after.data_fields or before.required_capabilities != after.required_capabilities):
            raise BuildIssue("scope", "本次修改不能变更平台操作或记录字段。")
    if "index.html" not in changed:
        return
    old, new = _Markup(before.entry_html), _Markup(after.entry_html)
    if new.executable != old.executable:
        raise BuildIssue("markup", "页面含有新增的内联脚本或外部嵌入，请将操作放入独立脚本。")
    if scope == "content" and new.tags != old.tags:
        raise BuildIssue("scope", "只改文案时不能改变标签结构或控件标识。")
    if scope == "layout" and (sorted(old.controls) != sorted(new.controls) or sorted(old.words) != sorted(new.words)):
        raise BuildIssue("scope", "布局修改改变了原有文字或控件，已保留上次预览。")
