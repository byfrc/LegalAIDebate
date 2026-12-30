from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .auth import normalize_username
from .subjects import normalize_subject

DB_SCHEMA_VERSION = 8


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_conn(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone() is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {
        row["name"]
        for row in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
    }


def _migrate_to_v1(
    conn: sqlite3.Connection,
    legacy_owner_username: str,
) -> bool:
    """Create the current core schema and adopt pre-account conversations."""
    had_conversations = _table_exists(conn, "conversations")
    conversation_columns = (
        _table_columns(conn, "conversations") if had_conversations else set()
    )
    adopted_legacy_conversations = False

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conversations (
            conversation_id TEXT PRIMARY KEY,
            username TEXT NOT NULL DEFAULT 'admin',
            subject TEXT NOT NULL DEFAULT 'ai',
            title TEXT NOT NULL,
            agent_mode TEXT NOT NULL DEFAULT 'qa',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    if had_conversations and "username" not in conversation_columns:
        conn.execute(
            "ALTER TABLE conversations ADD COLUMN username TEXT NOT NULL DEFAULT 'admin'"
        )
        if had_conversations:
            conn.execute(
                "UPDATE conversations SET username = ?",
                (normalize_username(legacy_owner_username),),
            )
            adopted_legacy_conversations = True
    if had_conversations and "subject" not in conversation_columns:
        conn.execute(
            "ALTER TABLE conversations ADD COLUMN subject TEXT NOT NULL DEFAULT 'ai'"
        )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student'
        )
        """
    )
    if "role" not in _table_columns(conn, "users"):
        conn.execute(
            "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'student'"
        )
    conn.execute(
        "UPDATE users SET role = 'student' WHERE role IS NULL OR role NOT IN ('admin', 'student')"
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            message_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            evidence_json TEXT,
            model_used TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(conversation_id)
                REFERENCES conversations(conversation_id)
                ON DELETE CASCADE
        )
        """
    )
    message_columns = _table_columns(conn, "messages")
    if "evidence_json" not in message_columns:
        conn.execute("ALTER TABLE messages ADD COLUMN evidence_json TEXT")
    if "model_used" not in message_columns:
        conn.execute("ALTER TABLE messages ADD COLUMN model_used TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS message_feedback (
            assistant_message_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            feedback TEXT NOT NULL DEFAULT '',
            training_selected INTEGER NOT NULL DEFAULT 0
                CHECK(training_selected IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(assistant_message_id)
                REFERENCES messages(message_id)
                ON DELETE CASCADE,
            FOREIGN KEY(conversation_id)
                REFERENCES conversations(conversation_id)
                ON DELETE CASCADE
        )
        """
    )

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_messages_conversation_created "
        "ON messages(conversation_id, created_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversations_updated "
        "ON conversations(updated_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversations_owner_subject_updated "
        "ON conversations(username, subject, updated_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_message_feedback_training "
        "ON message_feedback(training_selected, rating, updated_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_message_feedback_conversation "
        "ON message_feedback(conversation_id, updated_at DESC)"
    )
    return adopted_legacy_conversations


def _migrate_to_v2(conn: sqlite3.Connection) -> None:
    """Add user-created agents and persist their configuration on sessions."""
    conversation_columns = _table_columns(conn, "conversations")
    for name, declaration in (
        ("agent_id", "TEXT"),
        ("agent_config_json", "TEXT"),
        ("use_public_knowledge", "INTEGER NOT NULL DEFAULT 1"),
    ):
        if name not in conversation_columns:
            conn.execute(
                f'ALTER TABLE conversations ADD COLUMN "{name}" {declaration}'
            )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agents (
            agent_id TEXT PRIMARY KEY,
            owner_username TEXT NOT NULL,
            subject TEXT NOT NULL DEFAULT 'ai' CHECK(subject IN ('ai', 'java')),
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            template TEXT NOT NULL DEFAULT 'tutor',
            role TEXT NOT NULL DEFAULT '学习助教',
            instructions TEXT NOT NULL DEFAULT '',
            response_style TEXT NOT NULL DEFAULT '',
            use_public_knowledge_default INTEGER NOT NULL DEFAULT 0
                CHECK(use_public_knowledge_default IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(owner_username) REFERENCES users(username) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agents_owner_subject_updated "
        "ON agents(owner_username, subject, updated_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversations_agent "
        "ON conversations(username, agent_id, updated_at DESC)"
    )


def _migrate_to_v3(conn: sqlite3.Connection) -> None:
    """Add user-owned learning plans and actionable tasks."""
    if _table_exists(conn, "learning_plans") and "source_file" not in _table_columns(conn, "learning_plans"):
        conn.execute("ALTER TABLE learning_plans ADD COLUMN source_file TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_plans (
            plan_id TEXT PRIMARY KEY,
            username TEXT NOT NULL,
            subject TEXT NOT NULL DEFAULT 'ai' CHECK(subject IN ('ai', 'java')),
            title TEXT NOT NULL,
            goal TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'manual'
                CHECK(source IN ('agent', 'manual', 'upload')),
            source_file TEXT,
            source_conversation_id TEXT,
            start_date TEXT NOT NULL,
            end_date TEXT,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK(status IN ('active', 'completed', 'archived')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(username) REFERENCES users(username) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learning_tasks (
            task_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            due_date TEXT,
            estimated_minutes INTEGER NOT NULL DEFAULT 30,
            status TEXT NOT NULL DEFAULT 'todo'
                CHECK(status IN ('todo', 'in_progress', 'completed', 'skipped')),
            completed_at TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(plan_id) REFERENCES learning_plans(plan_id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_learning_plans_owner_subject_status "
        "ON learning_plans(username, subject, status, updated_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_learning_tasks_plan_due "
        "ON learning_tasks(plan_id, due_date, sort_order)"
    )


def _migrate_to_v4(conn: sqlite3.Connection) -> None:
    """Add the legal debate subject without deleting historical records.

    Legacy subject values remain valid for preserved archives. Public APIs only
    admit law; resetting the existing workspace is a separate, explicit action.
    Foreign keys are disabled by init_db only during this parent-table rebuild.
    """
    for table in ("conversations", "agents", "learning_plans"):
        original = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()["sql"]
        indexes = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
            (table,),
        ).fetchall()
        replacement = re.sub(
            r'CREATE TABLE\s+(?:IF NOT EXISTS\s+)?[\w\"]+',
            f'CREATE TABLE "{table}_v4"',
            original,
            count=1,
            flags=re.I,
        )
        replacement = replacement.replace("DEFAULT 'ai'", "DEFAULT 'law'")
        replacement = replacement.replace(
            "CHECK(subject IN ('ai', 'java'))",
            "CHECK(subject IN ('ai', 'java', 'law'))",
        )
        conn.execute(replacement)
        conn.execute(f'INSERT INTO "{table}_v4" SELECT * FROM "{table}"')
        conn.execute(f'DROP TABLE "{table}"')
        conn.execute(f'ALTER TABLE "{table}_v4" RENAME TO "{table}"')
        for index in indexes:
            conn.execute(index["sql"])


def _migrate_to_v5(conn: sqlite3.Connection) -> None:
    """Remove retired plan management while preserving the debate workspace."""
    conn.execute("DROP TABLE IF EXISTS learning_tasks")
    conn.execute("DROP TABLE IF EXISTS learning_plans")


def _migrate_to_v6(conn: sqlite3.Connection) -> None:
    """Adopt existing Agent configurations as immutable published v1 records."""
    from .agent_spec import AGENT_FIELDS

    conn.execute("""CREATE TABLE agent_versions (
        version_id TEXT PRIMARY KEY,
        agent_id TEXT NOT NULL REFERENCES agents(agent_id) ON DELETE CASCADE,
        version_number INTEGER NOT NULL CHECK(version_number >= 1),
        spec_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('draft', 'published')),
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        published_at TEXT,
        UNIQUE(agent_id, version_number),
        CHECK((status = 'draft' AND published_at IS NULL)
           OR (status = 'published' AND published_at IS NOT NULL))
    )""")
    conn.execute("ALTER TABLE agents ADD COLUMN published_version_id TEXT REFERENCES agent_versions(version_id) ON DELETE SET NULL")
    conn.execute("ALTER TABLE agents ADD COLUMN current_draft_version_id TEXT REFERENCES agent_versions(version_id) ON DELETE SET NULL")
    conn.execute("ALTER TABLE agents ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
    conn.execute("ALTER TABLE conversations ADD COLUMN agent_version_id TEXT REFERENCES agent_versions(version_id) ON DELETE SET NULL")
    for agent in conn.execute("SELECT * FROM agents").fetchall():
        spec = {key: agent[key] for key in AGENT_FIELDS}
        spec["use_public_knowledge_default"] = bool(spec["use_public_knowledge_default"])
        spec["schema_version"] = 1
        version_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO agent_versions VALUES (?, ?, 1, ?, 'published', ?, ?, ?)""",
            (version_id, agent["agent_id"], json.dumps(spec, ensure_ascii=False),
             agent["owner_username"], agent["created_at"], agent["updated_at"]),
        )
        conn.execute("UPDATE agents SET published_version_id = ? WHERE agent_id = ?",
                     (version_id, agent["agent_id"]))
        # A prior conversation may hold an older configuration. Only assign v1
        # when its snapshot actually matches; preserve all other snapshots.
        conversations = conn.execute(
            "SELECT * FROM conversations WHERE agent_id = ? AND username = ? AND subject = ?",
            (agent["agent_id"], agent["owner_username"], agent["subject"]),
        ).fetchall()
        for conversation in conversations:
            try:
                snapshot = json.loads(conversation["agent_config_json"] or "null")
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(snapshot, dict) or not all(snapshot.get(key) == spec[key] for key in AGENT_FIELDS):
                continue
            snapshot.update(agent_version_id=version_id, version_number=1)
            conn.execute(
                "UPDATE conversations SET agent_version_id = ?, agent_config_json = ? WHERE conversation_id = ?",
                (version_id, json.dumps(snapshot, ensure_ascii=False), conversation["conversation_id"]),
            )
    conn.execute("""CREATE TRIGGER agent_version_content_immutable
        BEFORE UPDATE OF version_id, agent_id, version_number, spec_json, created_by, created_at ON agent_versions
        BEGIN SELECT RAISE(ABORT, 'Agent version content is immutable'); END""")
    conn.execute("""CREATE TRIGGER agent_version_publication_immutable
        BEFORE UPDATE OF status, published_at ON agent_versions WHEN OLD.status = 'published'
        BEGIN SELECT RAISE(ABORT, 'Published Agent version is immutable'); END""")


def _migrate_to_v7(conn: sqlite3.Connection) -> None:
    """Track a conversation's selected stage outside its immutable Agent snapshot."""
    conn.execute("ALTER TABLE conversations ADD COLUMN current_stage_index INTEGER NOT NULL DEFAULT 0 CHECK(current_stage_index >= 0)")


def _migrate_to_v8(conn: sqlite3.Connection) -> None:
    """Store Agent workspace records per owner, Agent and conversation."""
    conn.execute("""CREATE TABLE workspace_records (
        record_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
        agent_id TEXT NOT NULL REFERENCES agents(agent_id) ON DELETE CASCADE,
        owner_username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        data_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX idx_workspace_records_scope ON workspace_records(owner_username, agent_id, conversation_id, updated_at DESC)")


def _backup_before_migration(
    conn: sqlite3.Connection,
    db_path: Path,
    target_version: int,
) -> Path | None:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None

    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(backup_dir, 0o700)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / (
        f"{db_path.stem}.pre-v{target_version}.{timestamp}.sqlite3"
    )
    backup_path.touch(mode=0o600, exist_ok=False)
    os.chmod(backup_path, 0o600)
    with sqlite3.connect(str(backup_path)) as backup_conn:
        conn.backup(backup_conn)
    return backup_path


def init_db(db_path: Path, legacy_owner_username: str = "admin") -> bool:
    """Apply all pending, transactional SQLite migrations.

    Returns whether this run adopted conversations from a schema that had no
    owner column. The return value is retained for callers using the old API.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    adopted_legacy_conversations = False

    with get_conn(db_path) as conn:
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if current_version > DB_SCHEMA_VERSION:
            raise RuntimeError(
                f"数据库版本 {current_version} 高于当前程序支持的版本 {DB_SCHEMA_VERSION}。"
            )

        if current_version < DB_SCHEMA_VERSION:
            _backup_before_migration(conn, db_path, DB_SCHEMA_VERSION)

        # Rebuilding parent tables with foreign_keys ON would cascade-delete
        # their children. Validate all references before committing instead.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if current_version > DB_SCHEMA_VERSION:
            raise RuntimeError(
                f"数据库版本 {current_version} 高于当前程序支持的版本 {DB_SCHEMA_VERSION}。"
            )
        if current_version < 1:
            adopted_legacy_conversations = _migrate_to_v1(
                conn,
                legacy_owner_username,
            )
            conn.execute("PRAGMA user_version = 1")
            current_version = 1
        if current_version < 2:
            _migrate_to_v2(conn)
            conn.execute("PRAGMA user_version = 2")
            current_version = 2
        if current_version < 3:
            _migrate_to_v3(conn)
            conn.execute("PRAGMA user_version = 3")
            current_version = 3
        if current_version < 4:
            _migrate_to_v4(conn)
            conn.execute("PRAGMA user_version = 4")
            current_version = 4
        if current_version < 5:
            _migrate_to_v5(conn)
            conn.execute("PRAGMA user_version = 5")
            current_version = 5
        if current_version < 6:
            _migrate_to_v6(conn)
            conn.execute("PRAGMA user_version = 6")
            current_version = 6
        if current_version < 7:
            _migrate_to_v7(conn)
            conn.execute("PRAGMA user_version = 7")
            current_version = 7
        if current_version < 8:
            _migrate_to_v8(conn)
            conn.execute("PRAGMA user_version = 8")
        from .image_attachments import init_attachments
        init_attachments(conn)
        from .chat_documents import init_documents
        init_documents(conn)
        # Additive metadata, like attachments. Keep existing v8 databases readable.
        conn.execute("""CREATE TABLE IF NOT EXISTS studio_progress (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
            subject TEXT NOT NULL, title TEXT NOT NULL, revision INTEGER NOT NULL,
            updated_at TEXT NOT NULL, snapshots TEXT NOT NULL, backgrounds TEXT NOT NULL
        )""")
        # Keep provenance separate from the portable spec and legacy progress JSON.
        conn.execute("""CREATE TABLE IF NOT EXISTS studio_imports (
            progress_id TEXT PRIMARY KEY REFERENCES studio_progress(id) ON DELETE CASCADE,
            source_version INTEGER NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_imports (
            agent_id TEXT PRIMARY KEY REFERENCES agents(agent_id) ON DELETE CASCADE,
            owner_username TEXT NOT NULL, subject TEXT NOT NULL,
            package_hash TEXT, source_version INTEGER NOT NULL, imported_at TEXT NOT NULL,
            UNIQUE(owner_username, subject, package_hash)
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_import_staging (
            agent_id TEXT PRIMARY KEY, image_id TEXT, owner_username TEXT NOT NULL,
            subject TEXT NOT NULL, package_hash TEXT NOT NULL,
            UNIQUE(owner_username, subject, package_hash)
        )""")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("数据库迁移外键检查失败，已回滚。")

    return adopted_legacy_conversations


def create_conversation(
    db_path: Path,
    title: str = "新对话",
    agent_mode: str = "study",
    subject: str = "law",
    username: str = "admin",
    agent_id: str | None = None,
    agent_config: dict[str, Any] | None = None,
    use_public_knowledge: bool = True,
    agent_version_id: str | None = None,
) -> dict[str, Any]:
    username = normalize_username(username)
    subject = normalize_subject(subject)
    conversation_id = str(uuid.uuid4())
    now = now_iso()

    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO conversations (
                conversation_id, username, subject, title, agent_mode, created_at, updated_at
                , agent_id, agent_config_json, use_public_knowledge, agent_version_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                conversation_id,
                username,
                subject,
                title,
                agent_mode,
                now,
                now,
                agent_id,
                json.dumps(agent_config, ensure_ascii=False) if agent_config else None,
                int(use_public_knowledge),
                agent_version_id,
            ),
        )

    return {
        "conversation_id": conversation_id,
        "username": username,
        "subject": subject,
        "title": title,
        "agent_mode": agent_mode,
        "agent_id": agent_id,
        "agent_config": agent_config,
        "agent_version_id": agent_version_id,
        "current_stage_index": 0,
        "use_public_knowledge": use_public_knowledge,
        "created_at": now,
        "updated_at": now,
    }


def list_conversations(
    db_path: Path,
    subject: str | None = None,
    limit: int = 100,
    username: str | None = None,
) -> list[dict[str, Any]]:
    normalized_subject = normalize_subject(subject) if subject else None
    normalized_username = normalize_username(username) if username else None
    conditions: list[str] = []
    params: list[Any] = []

    if normalized_subject is not None:
        conditions.append("subject = ?")
        params.append(normalized_subject)
    if normalized_username is not None:
        conditions.append("username = ?")
        params.append(normalized_username)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(limit)

    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT conversation_id, username, subject, title, agent_mode,
                   agent_id, agent_version_id, agent_config_json, current_stage_index, use_public_knowledge, created_at, updated_at
            FROM conversations
            {where_clause}
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()

    return [_conversation_row_to_dict(row) for row in rows]


def _conversation_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    raw_config = item.pop("agent_config_json", None)
    try:
        item["agent_config"] = json.loads(raw_config) if raw_config else None
    except (TypeError, json.JSONDecodeError):
        item["agent_config"] = None
    item["use_public_knowledge"] = bool(item.get("use_public_knowledge", 1))
    return item


def get_conversation(
    db_path: Path,
    conversation_id: str,
    username: str | None = None,
) -> dict[str, Any] | None:
    normalized_username = normalize_username(username) if username else None
    owner_clause = "AND username = ?" if normalized_username is not None else ""
    params: tuple[Any, ...] = (
        (conversation_id, normalized_username)
        if normalized_username is not None
        else (conversation_id,)
    )

    with get_conn(db_path) as conn:
        row = conn.execute(
            f"""
            SELECT conversation_id, username, subject, title, agent_mode,
                   agent_id, agent_version_id, agent_config_json, current_stage_index, use_public_knowledge, created_at, updated_at
            FROM conversations
            WHERE conversation_id = ? {owner_clause}
            """,
            params,
        ).fetchone()

    return _conversation_row_to_dict(row) if row else None


def set_conversation_stage(db_path: Path, conversation_id: str, username: str,
                           stage_index: int) -> dict[str, Any] | None:
    """Atomically validate against the session snapshot and select its stage."""
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM conversations WHERE conversation_id = ? AND username = ?",
            (conversation_id, normalize_username(username)),
        ).fetchone()
        if row is None:
            return None
        conversation = _conversation_row_to_dict(row)
        workflow = (conversation.get("agent_config") or {}).get("workflow") or []
        if not isinstance(workflow, list) or not 0 <= stage_index < len(workflow):
            raise ValueError("该会话没有对应的辩论阶段。")
        conn.execute(
            "UPDATE conversations SET current_stage_index = ?, updated_at = ? WHERE conversation_id = ?",
            (stage_index, now_iso(), conversation_id),
        )
    return get_conversation(db_path, conversation_id, username=username)


def get_messages(
    db_path: Path,
    conversation_id: str,
) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                m.message_id,
                m.conversation_id,
                m.role,
                m.content,
                m.evidence_json,
                m.model_used,
                m.created_at,
                f.rating AS feedback_rating,
                f.feedback AS feedback_text,
                f.training_selected AS feedback_training_selected,
                f.created_at AS feedback_created_at,
                f.updated_at AS feedback_updated_at
            FROM messages AS m
            LEFT JOIN message_feedback AS f
                ON m.message_id = f.assistant_message_id
            WHERE m.conversation_id = ?
            ORDER BY m.created_at ASC
            """,
            (conversation_id,),
        ).fetchall()
        documents = {}
        for row in conn.execute("""SELECT message_id,document_id,name,length(body) AS characters
                FROM chat_documents WHERE conversation_id=? AND message_id IS NOT NULL ORDER BY rowid""",
                (conversation_id,)):
            doc = dict(row)
            mid = doc.pop("message_id")
            documents.setdefault(mid, []).append(doc)
    messages: list[dict[str, Any]] = []

    for row in rows:
        item = dict(row)

        try:
            item["evidence"] = (
                json.loads(item["evidence_json"])
                if item["evidence_json"]
                else []
            )
        except json.JSONDecodeError:
            item["evidence"] = []

        item.pop("evidence_json", None)

        if item["role"] == "assistant" and item["feedback_rating"] is not None:
            item["quality_feedback"] = {
                "assistant_message_id": item["message_id"],
                "conversation_id": item["conversation_id"],
                "rating": item["feedback_rating"],
                "feedback": item["feedback_text"] or "",
                "training_selected": bool(
                    item["feedback_training_selected"]
                ),
                "created_at": item["feedback_created_at"],
                "updated_at": item["feedback_updated_at"],
            }
        else:
            item["quality_feedback"] = None

        item.pop("feedback_rating", None)
        item.pop("feedback_text", None)
        item.pop("feedback_training_selected", None)
        item.pop("feedback_created_at", None)
        item.pop("feedback_updated_at", None)

        messages.append(item)

    from .image_attachments import list_message_images
    for item in messages:
        item["documents"] = documents.get(item["message_id"], [])
        item["images"] = list_message_images(db_path, item["message_id"])
    return messages


def get_message(
    db_path: Path,
    message_id: str,
) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            """
            SELECT message_id, conversation_id, role, content, created_at
            FROM messages
            WHERE message_id = ?
            """,
            (message_id,),
        ).fetchone()

    return dict(row) if row else None


def add_message(
    db_path: Path,
    conversation_id: str,
    role: str,
    content: str,
    evidence: list[dict[str, Any]] | None = None,
    model_used: str | None = None,
    username: str | None = None,
) -> dict[str, Any]:
    if role not in {"user", "assistant"}:
        raise ValueError("role 必须是 user 或 assistant")

    message_id = str(uuid.uuid4())
    now = now_iso()
    evidence_json = json.dumps(evidence or [], ensure_ascii=False)

    with get_conn(db_path) as conn:
        normalized_username = normalize_username(username) if username else None
        owner_clause = "AND username = ?" if normalized_username is not None else ""
        params: tuple[Any, ...] = (
            (conversation_id, normalized_username)
            if normalized_username is not None
            else (conversation_id,)
        )
        exists = conn.execute(
            f"""
            SELECT 1
            FROM conversations
            WHERE conversation_id = ? {owner_clause}
            """,
            params,
        ).fetchone()

        if not exists:
            raise ValueError(f"会话不存在：{conversation_id}")

        conn.execute(
            """
            INSERT INTO messages (
                message_id,
                conversation_id,
                role,
                content,
                evidence_json,
                model_used,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message_id,
                conversation_id,
                role,
                content,
                evidence_json,
                model_used,
                now,
            ),
        )

        conn.execute(
            """
            UPDATE conversations
            SET updated_at = ?
            WHERE conversation_id = ?
            """,
            (now, conversation_id),
        )

    return {
        "message_id": message_id,
        "conversation_id": conversation_id,
        "role": role,
        "content": content,
        "evidence": evidence or [],
        "model_used": model_used,
        "created_at": now,
    }


def add_chat_exchange(
    db_path: Path,
    conversation_id: str,
    username: str,
    question: str,
    answer: str,
    evidence: list[dict[str, Any]],
    model_used: str,
    image_ids: list[str] | None = None,
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Persist one completed user/assistant turn atomically."""
    owner = normalize_username(username)
    if image_ids and (len(image_ids) > 4 or len(image_ids) != len(set(image_ids))):
        raise ValueError("每轮最多附加 4 张不同图片。")
    user_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
    user_time, assistant_time = now_iso(), now_iso()
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM conversations WHERE conversation_id = ? AND username = ?",
            (conversation_id, owner),
        ).fetchone()
        if not exists:
            raise ValueError("会话不存在。")
        conn.executemany(
            """INSERT INTO messages (message_id, conversation_id, role, content,
               evidence_json, model_used, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (user_id, conversation_id, "user", question, "[]", None, user_time),
                (assistant_id, conversation_id, "assistant", answer,
                 json.dumps(evidence, ensure_ascii=False), model_used, assistant_time),
            ],
        )
        if image_ids:
            from .image_attachments import bind_images
            bind_images(conn, image_ids, owner, user_id)
        if document_ids:
            from .chat_documents import bind
            bind(conn, conversation_id, document_ids, user_id)
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
            (assistant_time, conversation_id),
        )
    return {
        "message_id": assistant_id,
        "conversation_id": conversation_id,
        "role": "assistant",
        "content": answer,
        "evidence": evidence,
        "model_used": model_used,
        "created_at": assistant_time,
    }


def update_conversation(
    db_path: Path,
    conversation_id: str,
    title: str | None = None,
    agent_mode: str | None = None,
    subject: str | None = None,
    username: str | None = None,
    use_public_knowledge: bool | None = None,
) -> dict[str, Any] | None:
    current = get_conversation(db_path, conversation_id, username=username)

    if current is None:
        return None

    new_title = title if title is not None else current["title"]
    new_agent_mode = (
        agent_mode if agent_mode is not None else current["agent_mode"]
    )
    new_subject = (
        normalize_subject(subject)
        if subject is not None
        else current.get("subject", "law")
    )
    now = now_iso()

    with get_conn(db_path) as conn:
        normalized_username = normalize_username(username) if username else None
        owner_clause = "AND username = ?" if normalized_username is not None else ""
        params: tuple[Any, ...] = (
            (
                new_subject,
                new_title,
                new_agent_mode,
                now,
                conversation_id,
                normalized_username,
            )
            if normalized_username is not None
            else (new_subject, new_title, new_agent_mode, now, conversation_id)
        )
        conn.execute(
            f"""
            UPDATE conversations
            SET subject = ?, title = ?, agent_mode = ?,
                use_public_knowledge = COALESCE(?, use_public_knowledge), updated_at = ?
            WHERE conversation_id = ? {owner_clause}
            """,
            (
                *params[:3],
                int(use_public_knowledge) if use_public_knowledge is not None else None,
                *params[3:],
            ),
        )

    return get_conversation(db_path, conversation_id, username=username)


def delete_conversation(
    db_path: Path,
    conversation_id: str,
    username: str | None = None,
) -> bool:
    normalized_username = normalize_username(username) if username else None
    owner_clause = "AND username = ?" if normalized_username is not None else ""
    params: tuple[Any, ...] = (
        (conversation_id, normalized_username)
        if normalized_username is not None
        else (conversation_id,)
    )
    with get_conn(db_path) as conn:
        result = conn.execute(
            f"""
            DELETE FROM conversations
            WHERE conversation_id = ? {owner_clause}
            """,
            params,
        )

    return result.rowcount > 0


def get_message_feedback(
    db_path: Path,
    assistant_message_id: str,
) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                assistant_message_id,
                conversation_id,
                rating,
                feedback,
                training_selected,
                created_at,
                updated_at
            FROM message_feedback
            WHERE assistant_message_id = ?
            """,
            (assistant_message_id,),
        ).fetchone()

    if row is None:
        return None

    item = dict(row)
    item["training_selected"] = bool(item["training_selected"])
    return item


def save_message_feedback(
    db_path: Path,
    assistant_message_id: str,
    rating: int,
    feedback: str = "",
    training_selected: bool = False,
) -> dict[str, Any]:
    if not 1 <= rating <= 5:
        raise ValueError("rating 必须在 1 到 5 之间。")

    with get_conn(db_path) as conn:
        message = conn.execute(
            """
            SELECT message_id, conversation_id, role
            FROM messages
            WHERE message_id = ?
            """,
            (assistant_message_id,),
        ).fetchone()

        if message is None:
            raise ValueError("目标消息不存在。")

        if message["role"] != "assistant":
            raise ValueError("只能对 assistant 消息保存评分。")

        now = now_iso()

        conn.execute(
            """
            INSERT INTO message_feedback (
                assistant_message_id,
                conversation_id,
                rating,
                feedback,
                training_selected,
                created_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(assistant_message_id) DO UPDATE SET
                rating = excluded.rating,
                feedback = excluded.feedback,
                training_selected = excluded.training_selected,
                updated_at = excluded.updated_at
            """,
            (
                assistant_message_id,
                message["conversation_id"],
                rating,
                feedback.strip(),
                int(training_selected),
                now,
                now,
            ),
        )

    result = get_message_feedback(db_path, assistant_message_id)

    if result is None:
        raise RuntimeError("评分保存后读取失败。")

    return result


def list_selected_training_samples(
    db_path: Path,
    min_rating: int = 4,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                f.assistant_message_id,
                f.conversation_id,
                f.rating,
                f.feedback,
                f.training_selected,
                f.created_at AS feedback_created_at,
                f.updated_at AS feedback_updated_at,
                c.title AS conversation_title,
                c.subject,
                c.agent_mode,
                m.content AS assistant_answer,
                m.model_used
            FROM message_feedback AS f
            INNER JOIN messages AS m
                ON f.assistant_message_id = m.message_id
            INNER JOIN conversations AS c
                ON f.conversation_id = c.conversation_id
            WHERE f.training_selected = 1
              AND f.rating >= ?
            ORDER BY f.updated_at DESC
            LIMIT ?
            """,
            (min_rating, limit),
        ).fetchall()

    rows_as_dict = []

    for row in rows:
        item = dict(row)
        item["training_selected"] = bool(item["training_selected"])
        rows_as_dict.append(item)

    return rows_as_dict


def list_reviewable_training_pairs(
    db_path: Path,
    min_rating: int = 4,
) -> list[dict[str, Any]]:
    """Return every selected, sufficiently rated answer and its direct question.

    A subquery selects the nearest preceding user message inside the same
    conversation. This avoids the old export script's 100-conversation cap.
    """
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT f.assistant_message_id, f.rating, f.feedback,
                   c.conversation_id, c.subject, c.agent_mode,
                   m.content AS assistant_answer, m.model_used,
                   (SELECT u.content FROM messages AS u
                    WHERE u.conversation_id = m.conversation_id
                      AND u.role = 'user'
                      AND (u.created_at < m.created_at OR
                           (u.created_at = m.created_at AND u.rowid < m.rowid))
                    ORDER BY u.created_at DESC, u.rowid DESC LIMIT 1) AS user_question
            FROM message_feedback AS f
            JOIN messages AS m ON m.message_id = f.assistant_message_id
            JOIN conversations AS c ON c.conversation_id = m.conversation_id
            WHERE f.training_selected = 1 AND f.rating >= ?
              AND m.role = 'assistant' AND c.subject = 'law'
            ORDER BY f.updated_at DESC, f.assistant_message_id
            """,
            (min_rating,),
        ).fetchall()
    return [dict(row) for row in rows]
