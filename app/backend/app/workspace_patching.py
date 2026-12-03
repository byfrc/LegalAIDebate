"""Deterministic file-level patches for free-form Agent workspaces."""
from __future__ import annotations

from dataclasses import dataclass

from .agent_spec import (
    AgentSpec, WorkspaceFile, WorkspacePage, WorkspacePatch, WorkspacePatchChange,
    upgrade_workspace,
)


class WorkspacePatchError(ValueError):
    """A patch cannot be applied without guessing user intent."""


@dataclass(frozen=True)
class AppliedFileChange:
    file: str
    operation: str
    changed: bool
    before: str | None
    after: str | None
    detail: str | None = None


def _one_anchor(text: str, anchor: str, label: str) -> int:
    count = text.count(anchor)
    if count == 0:
        raise WorkspacePatchError(f"{label} 在文件中不存在")
    if count > 1:
        raise WorkspacePatchError(f"{label} 在文件中出现 {count} 次，无法安全定位")
    return text.index(anchor)


def _apply_change(files: dict[str, str], change: WorkspacePatchChange) -> AppliedFileChange:
    path = change.file
    before = files.get(path)
    op = change.operation
    content = change.content or ""

    if op == "add_file":
        if before is not None:
            raise WorkspacePatchError(f"文件 {path} 已存在，不能重复新增")
        files[path] = content
        return AppliedFileChange(path, op, True, None, content)
    if op == "replace_file":
        if before is None:
            raise WorkspacePatchError(f"文件 {path} 不存在，不能替换")
        files[path] = content
        return AppliedFileChange(path, op, before != content, before, content)
    if op == "delete_file":
        if before is None:
            raise WorkspacePatchError(f"文件 {path} 不存在，不能删除")
        if path == "index.html":
            raise WorkspacePatchError("不能删除工作台入口文件 index.html")
        del files[path]
        return AppliedFileChange(path, op, True, before, None)
    if before is None:
        raise WorkspacePatchError(f"文件 {path} 不存在，不能执行 {op}")
    if op == "append":
        files[path] = before + content
    elif op in {"insert_after", "insert_before"}:
        start = _one_anchor(before, change.anchor or "", "anchor")
        end = start + len(change.anchor or "")
        at = end if op == "insert_after" else start
        files[path] = before[:at] + content + before[at:]
    elif op == "replace_between":
        start = _one_anchor(before, change.anchor or "", "anchor")
        end_anchor = change.end_anchor or ""
        end = _one_anchor(before, end_anchor, "end_anchor")
        if end <= start + len(change.anchor or ""):
            raise WorkspacePatchError("replace_between 的 end_anchor 必须位于 anchor 之后")
        inner_start = start + len(change.anchor or "")
        files[path] = before[:inner_start] + content + before[end:]
    else:  # pragma: no cover - Pydantic prevents this
        raise WorkspacePatchError(f"不支持的 Patch 操作：{op}")
    return AppliedFileChange(path, op, before != files[path], before, files[path])


def _canonical_base(base_spec: dict) -> AgentSpec:
    base = AgentSpec.model_validate(base_spec)
    if base.workspace is None:
        raise WorkspacePatchError("该 Agent 没有可修改的工作台页面")
    upgraded = upgrade_workspace(base.workspace)
    assert upgraded is not None
    return AgentSpec.model_validate({
        **base.model_dump(),
        "schema_version": 3,
        "workspace": upgraded,
    })


def apply_workspace_patch(base_spec: dict, patch: WorkspacePatch) -> tuple[AgentSpec, list[AppliedFileChange]]:
    """Apply a validated patch and validate the complete resulting AgentSpec."""
    base = _canonical_base(base_spec)
    workspace = base.workspace
    assert workspace is not None
    files = {item.path: item.content for item in workspace.files or []}
    applied: list[AppliedFileChange] = []
    try:
        for change in patch.changes:
            applied.append(_apply_change(files, change))
    except WorkspacePatchError:
        raise

    file_models = [WorkspaceFile(path=path, content=content) for path, content in files.items()]
    if not any(item.path == "index.html" for item in file_models):
        raise WorkspacePatchError("Patch 后缺少 index.html")
    capability_data = (
        [item.model_dump() for item in patch.capabilities]
        if patch.capabilities is not None
        else [item.model_dump() for item in (workspace.capabilities or [])]
    )
    data_fields = (
        [item.model_dump() for item in patch.data_fields]
        if patch.data_fields is not None
        else [item.model_dump() for item in workspace.data_fields]
    )
    new_workspace = {
        "files": [item.model_dump() for item in file_models],
        "data_fields": data_fields,
        "required_capabilities": list(workspace.required_capabilities),
        "capabilities": capability_data,
        "background_image_id": workspace.background_image_id,
    }
    try:
        result = AgentSpec.model_validate({
            **base.model_dump(),
            "schema_version": 3,
            "workspace": new_workspace,
        })
    except Exception as exc:
        raise WorkspacePatchError(f"Patch 后配置校验失败：{exc}") from exc
    return result, applied
