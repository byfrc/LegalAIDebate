"""Conversation-scoped data for generated Agent workspaces."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .auth import normalize_username
from .conversation_store import get_conn, now_iso


def list_records(db_path: Path, conversation_id: str, agent_id: str,
                 username: str, limit: int = 100) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """SELECT record_id, data_json, created_at, updated_at FROM workspace_records
               WHERE conversation_id = ? AND agent_id = ? AND owner_username = ?
               ORDER BY updated_at DESC LIMIT ?""",
            (conversation_id, agent_id, normalize_username(username), limit),
        ).fetchall()
    return [dict(record_id=row["record_id"], data=json.loads(row["data_json"]),
                 created_at=row["created_at"], updated_at=row["updated_at"]) for row in rows]


def save_record(db_path: Path, conversation_id: str, agent_id: str,
                username: str, data: dict[str, Any], record_id: str | None = None) -> dict[str, Any]:
    owner = normalize_username(username)
    timestamp = now_iso()
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if record_id:
            row = conn.execute(
                """SELECT created_at FROM workspace_records WHERE record_id = ?
                   AND conversation_id = ? AND agent_id = ? AND owner_username = ?""",
                (record_id, conversation_id, agent_id, owner),
            ).fetchone()
            if row is None:
                raise ValueError("工作台记录不存在。")
            conn.execute("UPDATE workspace_records SET data_json = ?, updated_at = ? WHERE record_id = ?",
                         (json.dumps(data, ensure_ascii=False), timestamp, record_id))
            created_at = row["created_at"]
        else:
            record_id = str(uuid.uuid4())
            created_at = timestamp
            conn.execute(
                """INSERT INTO workspace_records
                   (record_id, conversation_id, agent_id, owner_username, data_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (record_id, conversation_id, agent_id, owner,
                 json.dumps(data, ensure_ascii=False), timestamp, timestamp),
            )
    return dict(record_id=record_id, data=data, created_at=created_at, updated_at=timestamp)


def delete_record(db_path: Path, conversation_id: str, agent_id: str,
                  username: str, record_id: str) -> bool:
    with get_conn(db_path) as conn:
        result = conn.execute(
            """DELETE FROM workspace_records WHERE record_id = ? AND conversation_id = ?
               AND agent_id = ? AND owner_username = ?""",
            (record_id, conversation_id, agent_id, normalize_username(username)),
        )
    return result.rowcount > 0
