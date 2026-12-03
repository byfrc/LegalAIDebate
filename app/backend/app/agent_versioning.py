"""Immutable configuration revisions with separate draft and publication heads."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from .agent_spec import AGENT_FIELDS, SPEC_FIELDS, AGENT_FIELD_LABELS, AgentSpec
from .auth import normalize_username
from .conversation_store import get_conn, now_iso


class AgentVersionConflict(ValueError):
    pass


def version_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    result = dict(row)
    result["spec"] = json.loads(result.pop("spec_json"))
    return result


def _owned_agent(conn, agent_id: str, username: str):
    return conn.execute(
        "SELECT * FROM agents WHERE agent_id = ? AND owner_username = ?",
        (agent_id, normalize_username(username)),
    ).fetchone()


def _check_revision(agent, expected_revision: int) -> None:
    if agent["revision"] != expected_revision:
        raise AgentVersionConflict("Agent 已在其他页面更新，请重新打开编辑后再保存。")


def _insert_version(conn, agent_id: str, username: str, spec: dict) -> str:
    version_id = str(uuid.uuid4())
    number = conn.execute(
        "SELECT COALESCE(MAX(version_number), 0) + 1 FROM agent_versions WHERE agent_id = ?",
        (agent_id,),
    ).fetchone()[0]
    conn.execute(
        """INSERT INTO agent_versions
           (version_id, agent_id, version_number, spec_json, status, created_by, created_at)
           VALUES (?, ?, ?, ?, 'draft', ?, ?)""",
        (version_id, agent_id, number, json.dumps(spec, ensure_ascii=False),
         normalize_username(username), now_iso()),
    )
    return version_id


def _publish(conn, agent, version_id: str) -> None:
    version = conn.execute(
        "SELECT * FROM agent_versions WHERE version_id = ? AND agent_id = ?",
        (version_id, agent["agent_id"]),
    ).fetchone()
    if not version or version["status"] != "draft" or agent["current_draft_version_id"] != version_id:
        raise AgentVersionConflict("只能发布当前已保存的草稿，请重新打开编辑。")
    fields = AgentSpec.model_validate_json(version["spec_json"]).model_dump()
    values = [fields[key] if key != "template" else (fields[key] or "tutor") for key in AGENT_FIELDS]
    values[-1] = int(values[-1])
    now = now_iso()
    conn.execute(
        "UPDATE agent_versions SET status = 'published', published_at = ? WHERE version_id = ?",
        (now, version_id),
    )
    conn.execute(
        """UPDATE agents SET name = ?, description = ?, template = ?, role = ?,
           instructions = ?, response_style = ?, use_public_knowledge_default = ?,
           published_version_id = ?, current_draft_version_id = NULL,
           revision = revision + 1, updated_at = ? WHERE agent_id = ?""",
        (*values, version_id, now, agent["agent_id"]),
    )


def initialize_version(conn, agent_id: str, username: str, fields: dict, *, publish: bool) -> None:
    spec = AgentSpec.model_validate(fields).model_dump()
    version_id = _insert_version(conn, agent_id, username, spec)
    conn.execute(
        "UPDATE agents SET current_draft_version_id = ? WHERE agent_id = ?",
        (version_id, agent_id),
    )
    if publish:
        _publish(conn, _owned_agent(conn, agent_id, username), version_id)


def save_draft(db_path: Path, agent_id: str, username: str, fields: dict,
               expected_revision: int, *, publish: bool = False) -> bool:
    spec = AgentSpec.model_validate(fields).model_dump()
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        agent = _owned_agent(conn, agent_id, username)
        if agent is None:
            return False
        _check_revision(agent, expected_revision)
        _save_new_version(conn, agent_id, username, spec, publish=publish)
    return True


def _save_new_version(conn, agent_id: str, username: str, spec: dict, *, publish: bool) -> None:
    version_id = _insert_version(conn, agent_id, username, spec)
    # Publishing advances the revision itself; saving a draft advances it here.
    conn.execute(
        """UPDATE agents SET current_draft_version_id = ?, revision = revision + ?,
           updated_at = ? WHERE agent_id = ?""",
        (version_id, 0 if publish else 1, now_iso(), agent_id),
    )
    if publish:
        _publish(conn, _owned_agent(conn, agent_id, username), version_id)


def restore_version(db_path: Path, agent_id: str, version_id: str, username: str,
                    expected_revision: int, *, publish: bool = False) -> bool:
    """Copy a saved configuration into a new revision without changing its source."""
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        agent = _owned_agent(conn, agent_id, username)
        if agent is None:
            return False
        source = conn.execute(
            "SELECT spec_json FROM agent_versions WHERE agent_id = ? AND version_id = ?",
            (agent_id, version_id),
        ).fetchone()
        if source is None:
            return False
        _check_revision(agent, expected_revision)
        spec = AgentSpec.model_validate_json(source["spec_json"]).model_dump()
        _save_new_version(conn, agent_id, username, spec, publish=publish)
    return True


def diff_versions(db_path: Path, agent_id: str, version_id: str,
                  against: str, username: str) -> dict | None:
    """Compare against (before) with the selected version (after), for one owner."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """SELECT v.* FROM agent_versions v JOIN agents a ON a.agent_id = v.agent_id
               WHERE a.agent_id = ? AND a.owner_username = ? AND v.version_id IN (?, ?)""",
            (agent_id, normalize_username(username), version_id, against),
        ).fetchall()
    versions = {row["version_id"]: version_dict(row) for row in rows}
    if version_id not in versions or against not in versions:
        return None
    before, after = versions[against], versions[version_id]
    changes = [
        {"field": field, "label": AGENT_FIELD_LABELS[field],
         "before": before["spec"].get(field, [] if field == "workflow" else None),
         "after": after["spec"].get(field, [] if field == "workflow" else None)}
        for field in SPEC_FIELDS if before["spec"].get(field, [] if field == "workflow" else None) != after["spec"].get(field, [] if field == "workflow" else None)
    ]
    return {
        "before_version_id": against, "before_version_number": before["version_number"],
        "after_version_id": version_id, "after_version_number": after["version_number"],
        "changed": bool(changes), "changes": changes,
    }


def publish_draft(db_path: Path, agent_id: str, username: str,
                  version_id: str, expected_revision: int) -> bool:
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        agent = _owned_agent(conn, agent_id, username)
        if agent is None:
            return False
        _check_revision(agent, expected_revision)
        _publish(conn, agent, version_id)
    return True


def list_versions(db_path: Path, agent_id: str, username: str) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """SELECT v.* FROM agent_versions v JOIN agents a ON a.agent_id = v.agent_id
               WHERE a.agent_id = ? AND a.owner_username = ? ORDER BY v.version_number DESC""",
            (agent_id, normalize_username(username)),
        ).fetchall()
    return [version_dict(row) for row in rows]


def get_version(db_path: Path, agent_id: str, version_id: str, username: str) -> dict | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            """SELECT v.* FROM agent_versions v JOIN agents a ON a.agent_id = v.agent_id
               WHERE a.agent_id = ? AND v.version_id = ? AND a.owner_username = ?""",
            (agent_id, version_id, normalize_username(username)),
        ).fetchone()
    return version_dict(row)


def get_published_version(db_path: Path, agent_id: str, username: str) -> dict | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            """SELECT v.* FROM agents a JOIN agent_versions v
               ON v.version_id = a.published_version_id AND v.agent_id = a.agent_id
               WHERE a.agent_id = ? AND a.owner_username = ? AND v.status = 'published'""",
            (agent_id, normalize_username(username)),
        ).fetchone()
    return version_dict(row)
