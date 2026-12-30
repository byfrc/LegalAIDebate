from __future__ import annotations

from typing import Any, Literal
import json
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer
from .agent_spec import AgentFields, AgentSpec, AgentTemplate, WorkspacePatch

SubjectKey = Literal["law"]
UserRole = Literal["admin", "student"]
AgentMode = Literal["study", "qa", "learning_path", "quiz", "coach", "custom"]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str = Field(max_length=16000)
    document_ids: list[str] = Field(default_factory=list, max_length=4)
    image_ids: list[str] = Field(default_factory=list, max_length=4)


class LocalModelRequest(BaseModel):
    tag: str = Field(min_length=1, max_length=512)


class CloudChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["deepseek", "qwen", "glm"]
    handle: str = Field(min_length=32, max_length=80)
    confirmed: Literal[True]
    images: bool = False
    documents: bool = False
    history: bool = False
    evidence: bool = False


class ChatRequest(BaseModel):
    cloud: CloudChoice | None = None
    messages: list[ChatMessage] = Field(min_length=1, max_length=24)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=100)
    agent_mode: AgentMode | None = None
    subject: SubjectKey | None = None
    agent_id: str | None = Field(default=None, min_length=1, max_length=80)
    use_public_knowledge: bool | None = None
    
    # 前端语言模式
    language: Literal["zh", "en"] = "zh"
    
    use_rag: bool = True
    use_law_library: bool = True
    # Clients with a visible network switch opt in. Legacy callers stay local.
    use_web_search: bool = False
    stream_progress: bool = False
    stream_preview: bool = False
    top_k: int = Field(default=3, ge=0, le=6)
    temperature: float = Field(default=0.35, ge=0, le=1.5)
    max_tokens: int = Field(default=8192, ge=64, le=12288)


class Evidence(BaseModel):
    chunk_id: str
    doc_id: str
    source_file: str
    score: float
    text: str
    location: str | None = None
    document_type: str | None = None
    knowledge_scope: Literal["public", "agent", "library", "web"] | None = None
    jurisdiction: str | None = None
    source: str | None = None
    effective_date: str | None = None
    retrieved_at: str | None = None


class ChatResponse(BaseModel):
    answer: str
    truncated: bool = False
    model_used: str
    evidence: list[Evidence]
    library_notice: str = ""
    title: str
    subject: SubjectKey = "law"
    conversation_id: str | None = None
    assistant_message_id: str | None = None

class FeedbackRequest(BaseModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    rating: int = Field(ge=1, le=5)
    feedback: str = Field(default="", max_length=6000)
    subject: SubjectKey | None = None
    agent_mode: str = "study"
    model_used: str = ""


class LibraryQuery(BaseModel):
    query: str = Field(min_length=1, max_length=300)


class LibraryPreference(BaseModel):
    online: bool


class KnowledgeStatus(BaseModel):
    subject: SubjectKey = "law"
    file_count: int
    chunk_count: int
    sources: list[str]
    library: dict[str, int | bool]


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="新对话", min_length=1, max_length=120)
    agent_mode: AgentMode = "study"
    subject: SubjectKey | None = None
    agent_id: str | None = Field(default=None, min_length=1, max_length=80)
    use_public_knowledge: bool | None = None


class ConversationRenameRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    agent_mode: AgentMode | None = None
    use_public_knowledge: bool | None = None


class ConversationStageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage_index: int = Field(ge=0)


class ConversationSummary(BaseModel):
    conversation_id: str
    subject: SubjectKey
    title: str
    agent_mode: str
    agent_id: str | None = None
    agent_config: dict[str, Any] | None = None
    agent_version_id: str | None = None
    current_stage_index: int = 0
    use_public_knowledge: bool = True
    created_at: str
    updated_at: str

class SubjectInfo(BaseModel):
    subject: SubjectKey
    label_zh: str
    label_en: str
    description_zh: str
    description_en: str


class WorkspaceCapabilityInfo(BaseModel):
    id: str
    label: str
    kind: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    destructive: bool = False

class MessageFeedbackSaveRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    feedback: str = Field(default="", max_length=6000)
    training_selected: bool = False


class MessageFeedbackResponse(BaseModel):
    assistant_message_id: str
    conversation_id: str
    rating: int
    feedback: str
    training_selected: bool
    created_at: str
    updated_at: str


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)
    subject: SubjectKey


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: UserRole
    subject: SubjectKey
    expires_at: int


class RegisterRequest(BaseModel):
    username: str = Field(
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    password: str = Field(min_length=6, max_length=256)
    password_confirm: str = Field(min_length=6, max_length=256)


class RegisterResponse(BaseModel):
    username: str
    message: str


class StoredMessage(BaseModel):
    message_id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    documents: list[dict[str, Any]] = Field(default_factory=list)
    images: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    model_used: str | None = None
    created_at: str
    quality_feedback: MessageFeedbackResponse | None = None

class ConversationDetail(ConversationSummary):
    messages: list[StoredMessage] = Field(default_factory=list)


class WorkspaceActionRequest(BaseModel):
    use_rag: bool = True
    use_law_library: bool = True
    top_k: int = Field(default=6, ge=0, le=6)
    cloud: CloudChoice | None = None
    model_config = ConfigDict(extra="forbid")
    action_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    payload: dict[str, Any] = Field(default_factory=dict)
    image_ids: list[str] = Field(default_factory=list, max_length=4)

    @field_validator("payload")
    @classmethod
    def limit_payload(cls, value):
        if len(json.dumps(value, ensure_ascii=False)) > 34000:
            raise ValueError("页面操作内容过长")
        return value


class WorkspaceActionResponse(BaseModel):
    result: dict[str, Any]


class AgentBuildRequest(BaseModel):
    cloud: CloudChoice | None = None
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(max_length=4000)
    image_ids: list[str] = Field(default_factory=list, max_length=4)

    @field_validator("prompt", mode="before")
    @classmethod
    def strip_prompt(cls, value):
        return value.strip() if isinstance(value, str) else value


class StudioRefineRequest(AgentBuildRequest):
    spec: AgentSpec


class AgentBuildOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spec: AgentSpec
    summary: str = Field(min_length=1, max_length=600)
    assumptions: list[str] = Field(max_length=6)
    limitations: list[str] = Field(max_length=6)

    @field_validator("summary")
    @classmethod
    def clean_summary(cls, value):
        if not value.strip():
            raise ValueError("summary cannot be empty")
        return value.strip()

    @field_validator("assumptions", "limitations")
    @classmethod
    def clean_notes(cls, values):
        if any(not value.strip() or len(value) > 300 for value in values):
            raise ValueError("notes must contain 1 to 300 characters")
        return [value.strip() for value in values]


class AgentBuildPreview(AgentBuildOutput):
    model_used: str
    # Generation-time findings about the page, e.g. declared actions it never calls.
    warnings: list[str] = Field(default_factory=list)
    requirement_checks: list["AgentRequirementCheck"] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def serialize_optional_checks(self, handler):
        result = handler(self)
        if not self.requirement_checks:
            result.pop("requirement_checks", None)
        return result


class AgentRequirementCheck(BaseModel):
    request: str = Field(min_length=1, max_length=240)
    status: Literal["verified", "pending", "unmet"]
    evidence: str = Field(min_length=1, max_length=300)


StudioScope = Literal["auto", "style", "layout", "content", "interaction", "rules", "page"]
StudioFile = Literal["index.html", "styles.css", "script.js"]
StudioProbeIssue = Literal["blank", "duplicate", "result", "retain", "order", "edit", "remove", "script", "control", "style", "overflow", "empty"]


class StudioPatchRequest(AgentBuildRequest):
    repair_round: int | None = Field(default=None, ge=0, le=3)
    spec: AgentSpec
    scope: StudioScope = "auto"
    protected_files: list[StudioFile] = Field(default_factory=list, max_length=3)
    repair_issue: StudioProbeIssue | None = None


class StudioPatchPreview(AgentBuildPreview):
    changed_files: list[StudioFile]
    scope: StudioScope = "page"
    repaired: bool = False
    checks: list[str] = Field(default_factory=list)


class AgentRefineRequest(AgentBuildRequest):
    base_version_id: str = Field(min_length=1, max_length=80)
    expected_revision: int = Field(ge=1)


class AgentPatchRequest(AgentBuildRequest):
    base_version_id: str = Field(min_length=1, max_length=80)
    expected_revision: int = Field(ge=1)


class AgentPatchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patch: WorkspacePatch
    summary: str = Field(min_length=1, max_length=600)
    assumptions: list[str] = Field(max_length=6)
    limitations: list[str] = Field(max_length=6)

    @field_validator("summary")
    @classmethod
    def clean_patch_summary(cls, value):
        if not value.strip():
            raise ValueError("summary cannot be empty")
        return value.strip()

    @field_validator("assumptions", "limitations")
    @classmethod
    def clean_patch_notes(cls, values):
        if any(not value.strip() or len(value) > 300 for value in values):
            raise ValueError("notes must contain 1 to 300 characters")
        return [value.strip() for value in values]


class WorkspaceFileChange(BaseModel):
    file: str
    operation: str
    changed: bool
    before: str | None = None
    after: str | None = None
    detail: str | None = None


class AgentPatchPreview(AgentPatchOutput):
    model_used: str
    base_version_id: str
    base_version_number: int
    agent_revision: int
    spec: AgentSpec
    file_changes: list[WorkspaceFileChange]
    changes: list["AgentFieldChange"]
    warnings: list[str] = Field(default_factory=list)


class AgentRefinePreview(AgentBuildPreview):
    base_version_id: str
    base_version_number: int
    agent_revision: int
    changes: list["AgentFieldChange"]


class AgentCreateRequest(AgentFields):
    subject: SubjectKey | None = None
    publish: bool = True


class AgentUpdateRequest(AgentFields):
    expected_revision: int = Field(ge=1)
    publish: bool = False


class AgentPublishRequest(BaseModel):
    version_id: str = Field(min_length=1, max_length=80)
    expected_revision: int = Field(ge=1)


class AgentRestoreRequest(BaseModel):
    expected_revision: int = Field(ge=1)
    publish: bool = False


class AgentFieldChange(BaseModel):
    field: str
    label: str
    before: Any
    after: Any


class AgentVersionDiffResponse(BaseModel):
    before_version_id: str
    before_version_number: int
    after_version_id: str
    after_version_number: int
    changed: bool
    changes: list[AgentFieldChange]


class AgentVersionResponse(BaseModel):
    version_id: str
    agent_id: str
    version_number: int
    spec: AgentSpec
    status: Literal["draft", "published"]
    created_by: str
    created_at: str
    published_at: str | None = None


class AgentSummary(AgentFields):
    imported_version: int | None = None
    agent_id: str
    subject: SubjectKey
    created_at: str
    updated_at: str
    file_count: int = 0
    chunk_count: int = 0
    published_version_id: str | None = None
    current_draft_version_id: str | None = None
    published_version_number: int | None = None
    revision: int


class AgentCopyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=48)
