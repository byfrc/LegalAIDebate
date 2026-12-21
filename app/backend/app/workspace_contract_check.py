"""Conservative checks for generated page calls against the platform bridge."""
from __future__ import annotations

import re

try:
    import quickjs
except (ImportError, OSError):
    quickjs = None

from .agent_spec import WorkspacePage


_SDK = re.compile(r"\bagentSDK\.(action|generate_text|retrieve_knowledge|save_record|list_records|delete_record|export_text)\s*\(")


def bridge_script(script):
    """Check SDK payloads and declared ids using the legacy bridge contract."""
    return _SDK.sub("agentAction(", script)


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
    script = bridge_script(page.script_js)
    kinds = {item.id: item.kind for item in page.capabilities or []}
    issues: list[str] = []
    for call in _SDK.finditer(page.script_js):
        literal = re.match(r"""\s*['"]([a-z][a-z0-9_]*)['"]""", page.script_js[call.end():])
        if literal and call[1] != "action" and kinds.get(literal[1]) != call[1]:
            issues.append("bridge.kind_mismatch")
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


# Keep punctuation within a quoted CSS value or a comment out of structural
# checks. Report offsets in the actual file, before any normalization.
_CSS_TOKENS = re.compile(r"""\/\*[\s\S]*?(?:\*\/|$)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\\.|[{}]""")
_JS_NON_CODE = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60(?:\\.|[^\x60\\])*\x60""")


def css_issues(css: str) -> dict[str, int]:
    stack = []
    problems = {}
    for m in _CSS_TOKENS.finditer(css):
        token = m.group()
        if token == r"\n":
            problems.setdefault("css.literal_newline_escape", m.start())
        elif token == "{":
            stack.append(m.start())
        elif token == "}":
            if not stack:
                problems.setdefault("css.unbalanced_braces", m.start())
            else:
                stack.pop()
    if stack:
        problems.setdefault("css.unbalanced_braces", stack[-1])
    return problems


def fix_css_newlines(css):
    """Normalize only literal separators after a rule, never a quoted CSS value."""
    def replace(match):
        if match.group() == r"\n" and match.start() and css[match.start()-1] == "}":
            return "\n"
        return match.group()
    return _CSS_TOKENS.sub(replace, css)


def script_code(script):
    return _JS_NON_CODE.sub(lambda match: " " * len(match.group()), script)


def modal_offset(script):
    code = script_code(script)
    hit = re.search(r"(?<![\w$.])(?:window\.)?(?:alert|confirm|prompt)\s*\(", code)
    return hit.start() if hit else None


def workspace_source_issues(page: WorkspacePage, prompt: str) -> list[str]:
    """Check generated files and the minimum visible result surface."""
    html = page.entry_html
    issues = []
    if not re.search(r"<\w+", html):
        issues.append("html.missing_markup")
    needs_style = any(word in prompt for word in ("样式", "背景", "页眉", "布局", "颜色"))
    css = page.styles_css
    if needs_style and not css.strip():
        issues.append("css.missing_stylesheet")
    elif css:
        issues.extend(css_issues(css))
    if any(item.kind == "generate_text" for item in page.capabilities or []):
        if not (re.search(r"<textarea\b", html, re.I)
                or re.search(r"\bcontenteditable\s*=\s*['\"]?true", html, re.I)):
            issues.append("generate_text.missing_editable_result")
        if not re.search(r"\.(?:value|textContent|innerText)\s*=\s*\w+\.text\b", page.script_js):
            issues.append("generate_text.result_not_rendered")
    script = page.script_js
    if re.search(r"\bwindow\.agentAction\s*=", script):
        issues.append("script.overrides_platform_bridge")
    if modal_offset(script) is not None:
        issues.append("script.modal")
    try:
        if script and script_syntax_error(script):
            issues.append("script.syntax_error")
    except ParserUnavailable:
        issues.append("script.parser_unavailable")
    return issues


class ParserUnavailable(RuntimeError):
    """The checker did not produce a verdict. Never retry the model for this."""


def script_syntax_error(script: str) -> tuple[int, int] | None:
    """Compile only, discard bytecode. Return 1-based row and 0-based character offset."""
    if quickjs is None or not hasattr(quickjs.Context, 'compile'):
        raise ParserUnavailable
    if '\0' in script:
        prefix = script.split('\0', 1)[0]
        return prefix.count('\n') + 1, len(prefix.rsplit('\n', 1)[-1])
    try:
        context = quickjs.Context()
        context.set_max_stack_size(256 * 1024)
        context.set_memory_limit(16 * 1024 * 1024)
        context.compile(script)
    except quickjs.JSException as exc:
        # The exception can quote private source. Extract only the final location.
        if not str(exc).startswith('SyntaxError:'):
            raise ParserUnavailable from None
        match = re.search(r'at <input>:(\d+):(\d+)\s*$', str(exc))
        if not match:
            return 0, 0
        row, byte_column = map(int, match.groups())
        lines = re.split(r'\r\n?|\n|\u2028|\u2029', script)
        if not 1 <= row <= len(lines):
            return 0, 0
        prefix = lines[row - 1].encode('utf-8')[:max(0, byte_column - 1)]
        return row, len(prefix.decode('utf-8', errors='ignore'))
    except (MemoryError, RuntimeError, ValueError, OSError):
        raise ParserUnavailable from None
    return None


def fix_script_newlines(script: str) -> str:
    """Only attempt a correction at a parser-confirmed bad token.

    JSON can leave a literal backslash-n between statements, or decode a
    newline inside a JS string. Never do a global unescape of model code.
    """
    candidate = script
    for _ in range(3):
        location = script_syntax_error(candidate)
        if not location:
            return candidate
        row, col = location
        lines = candidate.split("\n")
        if not 1 <= row <= len(lines):
            break
        line = lines[row - 1]
        tail = line[col:]
        if tail.startswith(r"\n"):
            lines[row - 1] = line[:col] + "\n" + tail[2:]
        elif (row < len(lines) and tail.startswith(("'", '"'))
              and tail[0] not in tail[1:] and not tail.endswith("\\")
              and tail[0] in lines[row]):
            lines[row - 1:row + 1] = [line + r"\n" + lines[row]]
        else:
            break
        candidate = "\n".join(lines)
    # A partially repaired script must still fail the original validation.
    return script if candidate == script or script_syntax_error(candidate) else candidate
