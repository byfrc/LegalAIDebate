"""Versioned configuration contract shared by storage, APIs and future builders."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator


AgentTemplate = Literal["tutor", "planner", "quiz", "coach"]
AGENT_FIELDS = (
    "name", "description", "template", "role", "instructions",
    "response_style", "use_public_knowledge_default",
)
AGENT_GENERATION_FIELDS = tuple(field for field in AGENT_FIELDS if field != "template")
SPEC_FIELDS = (*AGENT_GENERATION_FIELDS, "workflow", "workspace")
AGENT_FIELD_LABELS = {
    "name": "名称",
    "description": "简介",
    "role": "辩论角色",
    "instructions": "专属指令",
    "response_style": "回答风格",
    "use_public_knowledge_default": "默认参考公共知识库",
    "workflow": "辩论阶段流程",
    "workspace": "专属工作台页面",
}


class DebateStage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=40)
    objective: str = Field(min_length=1, max_length=240)
    guidance: str = Field(min_length=1, max_length=600)

    @field_validator("title", "objective", "guidance", mode="before")
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class WorkspaceDataField(BaseModel):
    """A proposed data field; storage is a later capability."""
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=80)
    kind: Literal["text", "number", "boolean", "date", "list"] = "text"


WorkspaceActionKind = Literal[
    "save_record", "list_records", "delete_record", "retrieve_knowledge",
    "generate_text", "export_text",
]


class WorkspaceAction(BaseModel):
    """A declared bridge operation, bound to the conversation snapshot."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=80)
    kind: WorkspaceActionKind


class WorkspaceFile(BaseModel):
    """A free-form source file owned by a versioned Agent workspace."""

    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=120)
    content: str = Field(max_length=24000)

    @field_validator("path", mode="before")
    @classmethod
    def validate_path(cls, value):
        if not isinstance(value, str):
            return value
        path = value.strip().replace("\\", "/")
        if (
            not path or path.startswith("/") or path.startswith(".")
            or ".." in path.split("/")
            or any(part in {"", "."} for part in path.split("/"))
            or any(ord(char) < 32 for char in path)
        ):
            raise ValueError("工作台文件路径无效")
        return path


class WorkspaceCapability(BaseModel):
    """A model-visible capability declaration independent of page source."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=80)
    kind: WorkspaceActionKind
    input_schema: dict[str, Any] = Field(default_factory=dict)

    @field_validator("input_schema")
    @classmethod
    def limit_schema(cls, value):
        if len(value) > 32:
            raise ValueError("能力参数定义过多")
        return value


WorkspacePatchOperation = Literal[
    "add_file", "replace_file", "delete_file", "insert_after",
    "insert_before", "replace_between", "append",
]


class WorkspacePatchChange(BaseModel):
    """One deterministic edit against one workspace source file."""

    model_config = ConfigDict(extra="forbid")
    file: str = Field(min_length=1, max_length=120)
    operation: WorkspacePatchOperation
    anchor: str | None = Field(default=None, max_length=12000)
    end_anchor: str | None = Field(default=None, max_length=12000)
    content: str | None = Field(default=None, max_length=24000)

    @field_validator("file", mode="before")
    @classmethod
    def validate_file(cls, value):
        if not isinstance(value, str):
            return value
        path = value.strip().replace("\\", "/")
        if (
            not path or path.startswith("/") or path.startswith(".")
            or ".." in path.split("/")
            or any(part in {"", "."} for part in path.split("/"))
            or any(ord(char) < 32 for char in path)
        ):
            raise ValueError("工作台文件路径无效")
        return path

    @model_validator(mode="after")
    def validate_operation(self):
        requires_anchor = {"insert_after", "insert_before", "replace_between"}
        if self.operation in requires_anchor and not self.anchor:
            raise ValueError("该 Patch 操作必须提供 anchor")
        if self.operation == "replace_between" and not self.end_anchor:
            raise ValueError("replace_between 必须提供 end_anchor")
        if self.operation in {"add_file", "replace_file", "insert_after", "insert_before", "replace_between", "append"} and self.content is None:
            raise ValueError("该 Patch 操作必须提供 content")
        if self.operation == "delete_file" and self.content is not None:
            raise ValueError("delete_file 不应提供 content")
        return self


class WorkspacePatch(BaseModel):
    """A bounded, reviewable edit plan for a free-form workspace."""

    model_config = ConfigDict(extra="forbid")
    changes: list[WorkspacePatchChange] = Field(default_factory=list, max_length=24)
    capabilities: list[WorkspaceCapability] | None = Field(default=None, max_length=16)
    data_fields: list[WorkspaceDataField] | None = Field(default=None, max_length=24)

    @model_validator(mode="after")
    def unique_paths(self):
        # Repeated edits to one file are allowed and applied in order. A patch
        # can therefore insert a new anchor created by an earlier change.
        if self.capabilities is not None:
            ids = [item.id for item in self.capabilities]
            if len(ids) != len(set(ids)):
                raise ValueError("Patch 中的能力标识不能重复")
        if self.data_fields is not None:
            keys = [item.key for item in self.data_fields]
            if len(keys) != len(set(keys)):
                raise ValueError("Patch 中的数据字段不能重复")
        return self


class WorkspacePage(BaseModel):
    """Versioned single-page source, rendered only inside an opaque-origin iframe."""
    model_config = ConfigDict(extra="forbid")
    # Legacy source fields remain readable for old Agent versions and API
    # clients. New pages additionally carry `files` and `capabilities`.
    entry_html: str = Field(default="", max_length=24000)
    styles_css: str = Field(default="", max_length=16000)
    script_js: str = Field(default="", max_length=16000)
    data_fields: list[WorkspaceDataField] = Field(default_factory=list, max_length=24)
    required_capabilities: list[str] = Field(default_factory=list, max_length=12)
    actions: list[WorkspaceAction] = Field(default_factory=list, max_length=16)
    files: list[WorkspaceFile] | None = Field(default=None, max_length=8)
    capabilities: list[WorkspaceCapability] | None = Field(default=None, max_length=16)
    # An uploaded, owner-scoped image. The bytes stay outside version JSON.
    background_image_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    @model_serializer(mode="wrap")
    def serialize_compatibly(self, handler):
        result = handler(self)
        # Do not add phase-one fields to historical v2 snapshots. This keeps
        # old version JSON stable while v3 pages serialize their file and
        # capability declarations normally.
        if self.files is None:
            result.pop("files", None)
        if self.background_image_id is None:
            result.pop("background_image_id", None)
        if self.capabilities is None:
            result.pop("capabilities", None)
        elif self.files is not None:
            # v3 is the canonical file/capability representation. The model
            # still exposes legacy attributes in memory for old renderers, but
            # newly persisted JSON does not duplicate source code and action
            # declarations in two places.
            for key in ("entry_html", "styles_css", "script_js", "actions"):
                result.pop(key, None)
        return result

    @model_validator(mode="before")
    @classmethod
    def normalize_workspace_formats(cls, value):
        if not isinstance(value, dict):
            return value
        result = dict(value)
        raw_files = result.get("files")
        if raw_files is None:
            # Do not materialize compatibility fields into v2's serialized
            # shape. Legacy snapshots must round-trip byte-for-byte; the
            # canonical file view is available through `workspace_files()`.
            pass
        else:
            file_map = {
                str(item.get("path", "")): item.get("content", "")
                for item in raw_files if isinstance(item, dict)
            }
            result.setdefault("entry_html", file_map.get("index.html"))
            result.setdefault("styles_css", file_map.get("styles.css", ""))
            result.setdefault("script_js", file_map.get("script.js", ""))

        raw_capabilities = result.get("capabilities")
        if raw_capabilities is None:
            # Legacy v2 keeps only actions. A new file-based workspace must
            # explicitly get the separate capability view as well.
            if raw_files is not None:
                raw_capabilities = []
                for action in result.get("actions") or []:
                    if isinstance(action, dict):
                        raw_capabilities.append({
                            "id": action.get("id"),
                            "label": action.get("label"),
                            "kind": action.get("kind"),
                        })
                result["capabilities"] = raw_capabilities
        else:
            # Keep the old `actions` view for existing API and iframe code.
            from .workspace_capabilities import get_capability_definition
            for item in raw_capabilities:
                if isinstance(item, dict) and get_capability_definition(item.get("kind")) is None:
                    raise ValueError(f"不支持的工作台能力：{item.get('kind')}")
            result["actions"] = [
                {"id": item.get("id"), "label": item.get("label"), "kind": item.get("kind")}
                for item in raw_capabilities if isinstance(item, dict)
            ]
        return result

    @field_validator("entry_html")
    @classmethod
    def require_visible_markup(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("页面内容不能为空")
        return value

    @field_validator("required_capabilities")
    @classmethod
    def clean_capabilities(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 80 for value in cleaned) or len(set(cleaned)) != len(cleaned):
            raise ValueError("所需能力必须是互不重复的简短名称")
        return cleaned

    @model_validator(mode="after")
    def unique_data_keys(self):
        if self.files is not None and not self.entry_html.strip():
            raise ValueError("工作台必须包含 index.html 页面文件")
        if self.files is not None and not any(item.path == "index.html" for item in self.files):
            raise ValueError("工作台必须包含 index.html 页面文件")
        if self.files is not None:
            file_paths = [item.path for item in self.files]
            if len(file_paths) != len(set(file_paths)):
                raise ValueError("工作台文件路径不能重复")
            if sum(len(item.content) for item in self.files) > 56000:
                raise ValueError("工作台文件总大小超出限制")
        keys = [field.key for field in self.data_fields]
        if len(keys) != len(set(keys)):
            raise ValueError("数据字段标识不能重复")
        actions = [action.id for action in self.actions]
        if len(actions) != len(set(actions)):
            raise ValueError("页面操作标识不能重复")
        if self.capabilities is not None:
            capability_ids = [item.id for item in self.capabilities]
            if len(capability_ids) != len(set(capability_ids)):
                raise ValueError("页面能力标识不能重复")
            if set(actions) != set(capability_ids):
                raise ValueError("页面操作和能力清单必须保持一致")
            from .workspace_capabilities import get_capability_definition
            for capability in self.capabilities:
                definition = get_capability_definition(capability.kind)
                if definition is None:
                    raise ValueError(f"不支持的工作台能力：{capability.kind}")
        if any(action.kind in {"save_record", "list_records", "delete_record"} for action in self.actions) and not self.data_fields:
            raise ValueError("保存和读取数据的页面必须声明数据字段")
        return self


def workspace_files(workspace: WorkspacePage | dict[str, Any] | None) -> list[WorkspaceFile]:
    """Return the canonical file view for both v2 and v3 workspaces."""
    if workspace is None:
        return []
    page = workspace if isinstance(workspace, WorkspacePage) else WorkspacePage.model_validate(workspace)
    if page.files is not None:
        return list(page.files)
    return [
        WorkspaceFile(path="index.html", content=page.entry_html or ""),
        WorkspaceFile(path="styles.css", content=page.styles_css),
        WorkspaceFile(path="script.js", content=page.script_js),
    ]


def workspace_capabilities(workspace: WorkspacePage | dict[str, Any] | None) -> list[WorkspaceCapability]:
    """Return the canonical capability view for both v2 and v3 workspaces."""
    if workspace is None:
        return []
    page = workspace if isinstance(workspace, WorkspacePage) else WorkspacePage.model_validate(workspace)
    if page.capabilities is not None:
        return list(page.capabilities)
    return [
        WorkspaceCapability(id=action.id, label=action.label, kind=action.kind)
        for action in page.actions
    ]


def upgrade_workspace(workspace: WorkspacePage | dict[str, Any] | None) -> dict[str, Any] | None:
    """Create a v3-compatible payload without changing the source snapshot."""
    if workspace is None:
        return None
    page = workspace if isinstance(workspace, WorkspacePage) else WorkspacePage.model_validate(workspace)
    result = page.model_dump()
    result["files"] = [item.model_dump() for item in workspace_files(page)]
    result["capabilities"] = [item.model_dump() for item in workspace_capabilities(page)]
    return result


class AgentFields(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    description: str = Field(default="", max_length=240)
    # Kept only to read old versions and bridge the legacy non-null DB column.
    # New Agent generation and conversations do not use this classification.
    template: AgentTemplate | None = None
    role: str = Field(default="法学辩论教练", min_length=1, max_length=64)
    instructions: str = Field(default="", max_length=4000)
    response_style: str = Field(default="", max_length=800)
    use_public_knowledge_default: bool = False
    workflow: list[DebateStage] = Field(default_factory=list, max_length=6)
    workspace: WorkspacePage | None = None

    @field_validator("name", "description", "role", "instructions", "response_style", mode="before")
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class AgentSpec(AgentFields):
    # Missing workspace keeps historical v1 configurations readable.
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1, 2, 3] = 1

    @model_validator(mode="before")
    @classmethod
    def default_version_for_workspace(cls, value):
        if isinstance(value, dict) and value.get("workspace") is not None and "schema_version" not in value:
            workspace = value.get("workspace") or {}
            version = 3 if isinstance(workspace, dict) and (
                "files" in workspace or "capabilities" in workspace
            ) else 2
            return {**value, "schema_version": version}
        return value

    @model_validator(mode="after")
    def version_for_workspace(self):
        if self.workspace is not None and self.schema_version not in {2, 3}:
            raise ValueError("工作台页面必须使用配置版本 2 或 3")
        if self.schema_version == 3 and self.workspace is not None:
            if self.workspace.files is None or self.workspace.capabilities is None:
                raise ValueError("配置版本 3 的工作台必须同时提供 files 和 capabilities")
        return self
