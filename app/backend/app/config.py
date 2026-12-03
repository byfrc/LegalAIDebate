from __future__ import annotations

import os
import hashlib
from pathlib import Path
from functools import lru_cache

from dotenv import load_dotenv

from .subjects import DEFAULT_SUBJECT, normalize_subject

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")


class Settings:
    app_name = os.getenv("APP_NAME", "Legal AI Debate API")
    api_host = os.getenv("API_HOST", "127.0.0.1")
    api_port = int(os.getenv("API_PORT", "8000"))
    cors_origins = [x.strip() for x in os.getenv(
        "CORS_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"
    ).split(",") if x.strip()]

    model_provider = os.getenv("MODEL_PROVIDER", "openai_compatible").lower()
    vllm_base_url = os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8001/v1").rstrip("/")
    vllm_api_key = os.getenv("VLLM_API_KEY", "EMPTY")
    vllm_model = os.getenv("VLLM_MODEL", "gemma4-base")

    bootstrap_admin_on_start = os.getenv("BOOTSTRAP_ADMIN_ON_START", "true").lower() == "true"
    auth_username = os.getenv("AUTH_USERNAME", "admin")
    auth_password = os.getenv("AUTH_PASSWORD", "admin123")
    auth_secret_key = os.getenv(
        "AUTH_SECRET_KEY",
        "gemma4-learning-agent-local-secret-change-me",
    )
    session_ttl_hours = int(os.getenv("SESSION_TTL_HOURS", "12"))
    app_timezone = os.getenv("APP_TIMEZONE", "Asia/Shanghai").strip() or "Asia/Shanghai"
    app_environment = os.getenv("APP_ENV", "development").strip().lower()
    auth_max_failed_logins = int(os.getenv("AUTH_MAX_FAILED_LOGINS", "5"))
    auth_lockout_seconds = int(os.getenv("AUTH_LOCKOUT_SECONDS", "60"))

    ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    ollama_model = os.getenv("OLLAMA_MODEL", "gemma4:12b")
    ollama_think = os.getenv("OLLAMA_THINK", "false").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    # Ollama's own default (4096 in 0.34) is nearly filled by an Agent builder
    # prompt. 0 keeps the server default (OLLAMA_CONTEXT_LENGTH).
    ollama_num_ctx = max(0, int(os.getenv("OLLAMA_NUM_CTX", "16384")))
    # Opt-in: keep rejected Agent builder outputs for local diagnosis.
    # They contain user configuration; use a git-ignored local directory.
    # Relative paths resolve from app/backend.
    agent_build_debug_dir = os.getenv("AGENT_BUILD_DEBUG_DIR", "").strip()
    # The staged builder is opt-in until the real-model and browser acceptance
    # work in the handoff plan is complete.
    agent_builder_pipeline = os.getenv("AGENT_BUILDER_PIPELINE", "legacy").strip().lower()

    rag_top_k_default = int(os.getenv("RAG_TOP_K_DEFAULT", "3"))
    rag_chunk_size = int(os.getenv("RAG_CHUNK_SIZE", "500"))
    rag_chunk_overlap = int(os.getenv("RAG_CHUNK_OVERLAP", "90"))
    max_upload_mb = int(os.getenv("MAX_UPLOAD_MB", "30"))
    document_ocr_enabled = os.getenv("DOCUMENT_OCR_ENABLED", "auto").lower()
    document_ocr_lang = os.getenv("DOCUMENT_OCR_LANG", "ch")
    document_ocr_device = os.getenv("DOCUMENT_OCR_DEVICE", "cpu")
    office_converter = os.getenv("OFFICE_CONVERTER", "soffice")
    office_converter_timeout = int(os.getenv("OFFICE_CONVERTER_TIMEOUT", "120"))
    default_subject = normalize_subject(
        os.getenv("DEFAULT_SUBJECT", DEFAULT_SUBJECT)
    )

    knowledge_dir = Path(os.getenv("KNOWLEDGE_DIR", str(BACKEND_DIR / "data" / "subjects" / "law" / "knowledge")))
    rag_index_path = Path(os.getenv("RAG_INDEX_PATH", str(BACKEND_DIR / "data" / "subjects" / "law" / "hybrid_rag.joblib")))
    chat_log_path = Path(os.getenv("CHAT_LOG_PATH", str(BACKEND_DIR / "data" / "subjects" / "law" / "qa_history.jsonl")))
    feedback_log_path = Path(os.getenv("FEEDBACK_LOG_PATH", str(BACKEND_DIR / "data" / "subjects" / "law" / "feedback.jsonl")))
    subject_base_dir = Path(
        os.getenv(
            "SUBJECT_BASE_DIR",
            str(BACKEND_DIR / "data" / "subjects"),
        )
    )
    agent_knowledge_dir = Path(
        os.getenv(
            "AGENT_KNOWLEDGE_DIR",
            str(BACKEND_DIR / "data" / "agent_knowledge"),
        )
    )
    conversation_db_path = Path(
        os.getenv(
            "CONVERSATION_DB_PATH",
            str(BACKEND_DIR / "data" / "learning_agent.db"),
        )
    )
    image_dir = Path(os.getenv("IMAGE_DIR", str(BACKEND_DIR / "data" / "images")))

    def validate_security(self) -> None:
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(self.app_timezone)
        except Exception as exc:
            raise RuntimeError(f"APP_TIMEZONE 无效：{self.app_timezone}") from exc

        if self.app_environment not in {"production", "prod"}:
            return

        weak_secrets = {
            "change-this-to-a-random-long-secret",
            "gemma4-learning-agent-local-secret-change-me",
        }
        if len(self.auth_secret_key) < 32 or self.auth_secret_key in weak_secrets:
            raise RuntimeError(
                "生产环境必须通过 AUTH_SECRET_KEY 配置至少 32 个字符的随机密钥。"
            )
        if self.auth_password == "admin123" or len(self.auth_password) < 12:
            raise RuntimeError(
                "生产环境的 AUTH_PASSWORD 至少需要 12 个字符，并且不能使用默认密码。"
            )
        if self.model_provider == "mock":
            raise RuntimeError("生产环境不能使用 MODEL_PROVIDER=mock。")
        if self.model_provider not in {"ollama", "openai_compatible"}:
            raise RuntimeError(f"生产环境模型提供方无效：{self.model_provider}")
        if "*" in self.cors_origins:
            raise RuntimeError("生产环境不能使用通配符 CORS_ORIGINS。")
        if self.max_upload_mb < 1 or self.max_upload_mb > 100:
            raise RuntimeError("生产环境 MAX_UPLOAD_MB 必须在 1 到 100 之间。")


    def subject_key(self, subject: str | None = None) -> str:
        if subject is None:
            return self.default_subject
        return normalize_subject(subject)

    def knowledge_dir_for(self, subject: str | None = None) -> Path:
        key = self.subject_key(subject)
        if key == self.default_subject:
            path = self.knowledge_dir
        else:
            path = self.subject_base_dir / key / "knowledge"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def rag_index_path_for(self, subject: str | None = None) -> Path:
        key = self.subject_key(subject)
        if key == self.default_subject:
            path = self.rag_index_path
        else:
            path = self.subject_base_dir / key / "hybrid_rag.joblib"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def chat_log_path_for(self, subject: str | None = None) -> Path:
        key = self.subject_key(subject)
        if key == self.default_subject:
            path = self.chat_log_path
        else:
            path = self.subject_base_dir / key / "qa_history.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def feedback_log_path_for(self, subject: str | None = None) -> Path:
        key = self.subject_key(subject)
        if key == self.default_subject:
            path = self.feedback_log_path
        else:
            path = self.subject_base_dir / key / "feedback.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def agent_knowledge_dir_for(self, username: str, agent_id: str) -> Path:
        owner_key = hashlib.sha256(username.strip().lower().encode("utf-8")).hexdigest()
        path = self.agent_knowledge_dir / owner_key / agent_id / "knowledge"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def agent_rag_index_path_for(self, username: str, agent_id: str) -> Path:
        path = self.agent_knowledge_dir_for(username, agent_id).parent / "hybrid_rag.joblib"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.knowledge_dir.mkdir(parents=True, exist_ok=True)
    settings.rag_index_path.parent.mkdir(parents=True, exist_ok=True)
    settings.chat_log_path.parent.mkdir(parents=True, exist_ok=True)
    settings.feedback_log_path.parent.mkdir(parents=True, exist_ok=True)
    settings.conversation_db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.subject_base_dir.mkdir(parents=True, exist_ok=True)
    return settings
