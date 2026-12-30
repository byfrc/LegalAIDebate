"""Explicitly saved creator checkpoints. Never part of an agent or share package."""
import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .conversation_store import get_conn, now_iso
from .image_attachments import validate_agent_image
from .schemas import StudioPatchPreview
from .teaching_builder import TeachingPlan


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: str = Field(max_length=4000)
    result: StudioPatchPreview
    plan: TeachingPlan | None = None


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entries: list[Snapshot] = Field(min_length=1, max_length=20)
    cursor: int = Field(ge=0)

    @model_validator(mode="after")
    def valid_cursor(self):
        if self.cursor >= len(self.entries):
            raise ValueError("无效的制作记录位置")
        return self


def imported_source(db, user, key):
    row = db.execute("""SELECT i.source_version FROM studio_progress p
                        LEFT JOIN studio_imports i ON i.progress_id=p.id
                        WHERE p.id=? AND p.owner=? AND p.subject=?""",
                     (key, user.username, user.subject)).fetchone()
    if not row:
        raise HTTPException(409, "制作记录不存在或已删除，请重新打开。")
    return row["source_version"]


def router(settings, require_auth):
    api = APIRouter(prefix="/api/agents/teaching/progress")

    @api.get("")
    def listing(user=Depends(require_auth)):
        with get_conn(settings.conversation_db_path) as db:
            return [dict(row) for row in db.execute(
                """SELECT id,title,revision,updated_at FROM studio_progress
                   WHERE owner=? AND subject=? ORDER BY updated_at DESC""", (user.username, user.subject))]

    @api.post("")
    def save(progress: Progress, id: str | None = None, revision: int = 0,
             source_agent: str | None = None, source_progress: str | None = None, user=Depends(require_auth)):
        body = progress.model_dump_json()
        if len(body.encode()) > 5_000_000:
            raise HTTPException(422, "制作记录过大，请清理历史后再保存。")
        title = progress.entries[progress.cursor].result.spec.name
        images = {entry.result.spec.workspace.background_image_id for entry in progress.entries
                  if entry.result.spec.workspace and entry.result.spec.workspace.background_image_id}
        key = id or uuid4().hex
        now = now_iso()
        with get_conn(settings.conversation_db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            source = imported_source(db, user, source_progress) if source_progress else None
            if source_agent:
                row = db.execute("""SELECT source_version FROM agent_imports
                                    WHERE agent_id=? AND owner_username=? AND subject=?""",
                                 (source_agent, user.username, user.subject)).fetchone()
                if not row:
                    raise HTTPException(409, "导入来源已变化，请重新打开助教。")
                source = row["source_version"]
            for image in images:
                try:
                    validate_agent_image(settings.conversation_db_path, settings.image_dir, user.username, image)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from None
            args = (title, now, body, json.dumps(sorted(images)), key, user.username, user.subject)
            if id:
                row = db.execute("""UPDATE studio_progress SET title=?,updated_at=?,snapshots=?,backgrounds=?,
                                  revision=revision+1 WHERE id=? AND owner=? AND subject=? AND revision=?""",
                                 (*args, revision))
                if not row.rowcount:
                    raise HTTPException(409, "制作记录已更新或已删除，可以另存一份。")
            else:
                db.execute("""INSERT INTO studio_progress
                              (title,updated_at,snapshots,backgrounds,id,owner,subject,revision)
                              VALUES(?,?,?,?,?,?,?,1)""", args)
            if source is not None:
                db.execute("INSERT OR IGNORE INTO studio_imports(progress_id,source_version) VALUES(?,?)",
                           (key, source))
        return {"id": key, "revision": revision + 1 if id else 1, "updated_at": now, "title": title}

    @api.get("/{key}")
    def read(key: str, user=Depends(require_auth)):
        with get_conn(settings.conversation_db_path) as db:
            source = None
            row = db.execute("""SELECT revision,snapshots FROM studio_progress
                               WHERE id=? AND owner=? AND subject=?""", (key, user.username, user.subject)).fetchone()
            if row:
                source = imported_source(db, user, key)
        if not row:
            raise HTTPException(404, "未找到制作记录。")
        progress = Progress.model_validate_json(row["snapshots"])
        missing = False
        for entry in progress.entries:
            page = entry.result.spec.workspace
            if page and page.background_image_id:
                try:
                    validate_agent_image(settings.conversation_db_path, settings.image_dir, user.username, page.background_image_id)
                except ValueError:
                    page.background_image_id = None
                    missing = True
        return {**progress.model_dump(), "revision": row["revision"], "missing_background": missing,
                **({"imported_version": source} if source is not None else {})}

    @api.delete("/{key}")
    def remove(key: str, revision: int, user=Depends(require_auth)):
        with get_conn(settings.conversation_db_path) as db:
            row = db.execute("""DELETE FROM studio_progress WHERE id=? AND owner=? AND subject=? AND revision=?""",
                             (key, user.username, user.subject, revision))
            if not row.rowcount:
                raise HTTPException(409, "制作记录已变化，请刷新列表。")
        return {"deleted": True}

    return api
