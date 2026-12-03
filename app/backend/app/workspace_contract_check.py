"""Conservative checks for generated page calls against the platform bridge."""
from __future__ import annotations

import re
import shutil
import subprocess

from .agent_spec import WorkspacePage


_CALL = re.compile(r"\b(?:window\.)?agentAction\s*\(\s*(['\"])([a-z][a-z0-9_]{0,39})\1\s*,\s*\{", re.S)
_KEY = re.compile(r"(?:^|,)\s*(?:([a-z][a-z0-9_]*)|['\"]([a-z][a-z0-9_]*)['\"])\s*:", re.S)
_REQUIRED = {"generate_text": "prompt", "retrieve_knowledge": "query",
             "save_record": "data", "delete_record": "record_id", "export_text": "content"}


def _object_body(script: str, start: int) -> str | None:
    """Find the closing brace of a literal payload, ignoring quoted strings."""
    depth = 1
    quote = ""
    escaped = False
    for index in range(start, len(script)):
        char = script[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return script[start:index]
    return None


def workspace_contract_issues(page: WorkspacePage) -> list[str]:
    """Return safe issue codes; never include source or user input in diagnostics."""
    script = page.script_js
    kinds = {item.id: item.kind for item in page.capabilities or []}
    issues: list[str] = []
    for match in _CALL.finditer(script):
        kind = kinds.get(match.group(2))
        required = _REQUIRED.get(kind)
        if not required:
            continue
        body = _object_body(script, match.end())
        # An expression or computed payload needs a runtime check. Do not
        # assume it is wrong merely because static analysis cannot read it.
        if body is None:
            continue
        keys = {a or b for a, b in _KEY.findall(body)}
        if required not in keys:
            code = f"{kind}.missing_{required}"
            if code not in issues:
                issues.append(code)
    if any(item.kind == "generate_text" for item in page.capabilities or []):
        # The bridge returns {text, model_used, evidence, preview}. A page
        # reading only `content` would silently discard a valid response.
        reads_text = bool(re.search(r"\.text\b|\{\s*text\s*\}", script))
        if not reads_text:
            issues.append("generate_text.missing_text_read")
    if any(item.kind == "retrieve_knowledge" for item in page.capabilities or []):
        if re.search(r"\.(?:innerText|textContent|value)\s*=\s*(?:\w+\.)?evidence\b", script):
            issues.append("retrieve_knowledge.unformatted_evidence")
        if re.search(r"\.(?:innerText|textContent)\s*=\s*(?:item|evidence)\s*;", script):
            issues.append("retrieve_knowledge.unformatted_evidence_item")
        if re.search(r"\.innerHTML\s*=\s*`[^`]*\$\{\s*\w+\.(?:text|content|source)", script, re.S):
            issues.append("retrieve_knowledge.unsafe_evidence_html")
    if re.search(r"context\s*:\s*\{", script):
        issues.append("generate_text.context_not_string")
    if any(item.kind == "generate_text" for item in page.capabilities or []):
        if not re.search(r"\b\w+\.preview\b", script):
            issues.append("generate_text.preview_marker_unused")
        finally_block = re.search(r"\bfinally\s*\{([\s\S]*?)\n\s*\}", script)
        clears_marker = bool(finally_block and re.search(
            r"(?:preview|simulat|marker)\w*\.(?:classList\.add\s*\(\s*['\"](?:hidden|is-hidden|loading-hidden)|style\.display\s*=\s*['\"]none)",
            finally_block.group(1), re.I))
        resets_status = bool(finally_block and re.search(
            r"\.textContent\s*=\s*['\"](?:正在生成|生成成功)", finally_block.group(1)))
        if "预览模拟" in script and (clears_marker or resets_status):
            issues.append("generate_text.preview_marker_cleared")
        # A status label may be set to "预览模拟" and then immediately replaced
        # by a later success message in the same try block.
        overwritten = re.search(
            r"\b(\w+)\.(innerHTML|innerText|textContent)\s*\+?=[^;]*预览模拟[^;]*;"
            r"(?:(?!\bcatch\b|\bfinally\b)[\s\S])*?"
            r"\b\1\.\2\s*=(?!=)", script)
        if overwritten and "generate_text.preview_marker_cleared" not in issues:
            issues.append("generate_text.preview_marker_cleared")
    return issues


def workspace_layout_issues(page: WorkspacePage, prompt: str) -> list[str]:
    """Flag a proven narrow-screen width floor; visual QA remains separate."""
    if not ("手机" in prompt or "移动端" in prompt):
        return []
    css = page.styles_css
    if not re.search(r"min-width\s*:\s*[4-9]\d\dpx", css):
        return []
    media = re.search(r"@media\s*\(\s*max-width\s*:\s*\d+px\s*\)\s*\{([\s\S]*)", css)
    if media and re.search(r"min-width\s*:\s*(?:0|auto)(?:px)?\s*(?:;|\})", media.group(1)):
        return []
    return ["layout.mobile_min_width"]


def workspace_source_issues(page: WorkspacePage, prompt: str) -> list[str]:
    """Check generated files and the minimum visible result surface."""
    files = {item.path: item.content for item in page.files or []}
    html = page.entry_html
    issues = []
    if not re.search(r"<\w+", html):
        issues.append("html.missing_markup")
    needs_style = any(word in prompt for word in ("样式", "背景", "页眉", "布局", "颜色"))
    css = files.get("styles.css", "")
    if needs_style and not css.strip():
        issues.append("css.missing_stylesheet")
    elif css:
        # A literal backslash-n is a common JSON escape mistake. In CSS it
        # changes the selector/property token rather than starting a line.
        if "\\n" in css:
            issues.append("css.literal_newline_escape")
        if css.count("{") != css.count("}"):
            issues.append("css.unbalanced_braces")
    if any(item.kind == "generate_text" for item in page.capabilities or []):
        if not (re.search(r"<textarea\b", html, re.I)
                or re.search(r"\bcontenteditable\s*=\s*['\"]?true", html, re.I)):
            issues.append("generate_text.missing_editable_result")
        if not re.search(r"\.(?:value|textContent|innerText)\s*=\s*\w+\.text\b", page.script_js):
            issues.append("generate_text.result_not_rendered")
    script = files.get("script.js", "")
    if re.search(r"\bwindow\.agentAction\s*=", script):
        issues.append("script.overrides_platform_bridge")
    if script and shutil.which("node"):
        try:
            result = subprocess.run(["node", "--check", "-"], input=script, text=True,
                                    capture_output=True, timeout=3, check=False)
            if result.returncode:
                issues.append("script.syntax_error")
        except (OSError, subprocess.TimeoutExpired):
            pass
    return issues
