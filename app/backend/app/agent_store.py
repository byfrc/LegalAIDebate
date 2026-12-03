from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .auth import normalize_username
from .conversation_store import get_conn, now_iso
from .subjects import normalize_subject
from .agent_spec import AGENT_FIELDS, AgentSpec
from .agent_versioning import initialize_version, save_draft


def _row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["use_public_knowledge_default"] = bool(
        item["use_public_knowledge_default"]
    )
    return item


def list_agents(
    db_path: Path,
    username: str,
    subject: str | None = None,
) -> list[dict[str, Any]]:
    owner = normalize_username(username)
    conditions = ["owner_username = ?"]
    params: list[Any] = [owner]
    if subject is not None:
        conditions.append("subject = ?")
        params.append(normalize_subject(subject))
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM agents WHERE {' AND '.join(conditions)} "
            "ORDER BY updated_at DESC, name COLLATE NOCASE",
            tuple(params),
        ).fetchall()
    return [_row_dict(row) for row in rows if row is not None]


def get_agent(
    db_path: Path,
    agent_id: str,
    username: str,
) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM agents WHERE agent_id = ? AND owner_username = ?",
            (agent_id, normalize_username(username)),
        ).fetchone()
    return _row_dict(row)


def create_agent(
    db_path: Path,
    username: str,
    subject: str,
    fields: dict[str, Any],
    *,
    publish: bool = True,
) -> dict[str, Any]:
    fields = AgentSpec.model_validate(fields).model_dump()
    agent_id = str(uuid.uuid4())
    now = now_iso()
    values = [fields.get(key) if key != "template" else (fields.get(key) or "tutor") for key in AGENT_FIELDS]
    values[-1] = int(bool(values[-1]))
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO agents (
                agent_id, owner_username, subject, name, description, template,
                role, instructions, response_style, use_public_knowledge_default,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent_id,
                normalize_username(username),
                normalize_subject(subject),
                *values,
                now,
                now,
            ),
        )
        initialize_version(conn, agent_id, username, fields, publish=publish)
    return get_agent(db_path, agent_id, username)  # type: ignore[return-value]


def update_agent(
    db_path: Path,
    agent_id: str,
    username: str,
    fields: dict[str, Any],
    *,
    expected_revision: int,
    publish: bool = False,
) -> dict[str, Any] | None:
    if not save_draft(db_path, agent_id, username, fields, expected_revision, publish=publish):
        return None
    return get_agent(db_path, agent_id, username)


def delete_agent(db_path: Path, agent_id: str, username: str) -> bool:
    with get_conn(db_path) as conn:
        result = conn.execute(
            "DELETE FROM agents WHERE agent_id = ? AND owner_username = ?",
            (agent_id, normalize_username(username)),
        )
    return result.rowcount > 0


def snapshot_agent(agent: dict[str, Any], version: dict[str, Any]) -> dict[str, Any]:
    return {
        **version["spec"],
        "agent_id": agent["agent_id"],
        "agent_version_id": version["version_id"],
        "version_number": version["version_number"],
    }
