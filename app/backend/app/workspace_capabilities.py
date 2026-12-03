"""The host-owned capability registry for free-form Agent workspaces.

Page source remains user/model-authored, but the operations it may request are
defined here.  This is intentionally a small registry in phase one: it gives
the new file/capability contract one source of truth without changing the
existing execution endpoints yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CapabilityDefinition:
    kind: str
    label: str
    input_schema: dict[str, Any]
    destructive: bool = False
    model_visible: bool = True


CAPABILITY_REGISTRY: dict[str, CapabilityDefinition] = {
    "save_record": CapabilityDefinition(
        kind="save_record", label="保存记录",
        input_schema={"data": {"type": "object", "required": True},
                      "record_id": {"type": "string", "required": False}},
    ),
    "list_records": CapabilityDefinition(
        kind="list_records", label="读取记录", input_schema={},
    ),
    "delete_record": CapabilityDefinition(
        kind="delete_record", label="删除记录",
        input_schema={"record_id": {"type": "string", "required": True}},
        destructive=True,
    ),
    "retrieve_knowledge": CapabilityDefinition(
        kind="retrieve_knowledge", label="检索资料",
        input_schema={"query": {"type": "string", "required": True},
                      "top_k": {"type": "integer", "minimum": 1, "maximum": 6}},
    ),
    "generate_text": CapabilityDefinition(
        kind="generate_text", label="生成文字",
        input_schema={"prompt": {"type": "string", "required": False},
                      "context": {"type": "string", "required": False},
                      "use_rag": {"type": "boolean", "required": False}},
    ),
    "export_text": CapabilityDefinition(
        kind="export_text", label="导出文本",
        input_schema={"content": {"type": "string", "required": True},
                      "filename": {"type": "string", "required": False}},
    ),
}


def get_capability_definition(kind: str) -> CapabilityDefinition | None:
    return CAPABILITY_REGISTRY.get(kind)


def capability_kinds() -> tuple[str, ...]:
    return tuple(CAPABILITY_REGISTRY)


def canonical_capability(capability: dict[str, Any]) -> dict[str, Any]:
    """Return a host-owned declaration while preserving a custom page id."""
    kind = capability.get("kind")
    definition = get_capability_definition(kind)
    if definition is None:
        raise ValueError(f"不支持的工作台能力：{kind}")
    return {
        "id": capability.get("id"),
        "label": capability.get("label") or definition.label,
        "kind": kind,
        "input_schema": capability.get("input_schema") or definition.input_schema,
    }
