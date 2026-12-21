"""Private, bounded image uploads referenced by authenticated model requests."""
from __future__ import annotations

import io
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .auth import normalize_username
from .conversation_store import get_conn

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES_PER_REQUEST = 4
MAX_DIMENSION = 2048
MAX_PIXELS = 12_000_000
ALLOWED_FORMATS = {"JPEG": ("image/jpeg", ".jpg"), "PNG": ("image/png", ".png"),
                   "WEBP": ("image/webp", ".webp")}
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def init_attachments(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS image_attachments (
            image_id TEXT PRIMARY KEY, owner_username TEXT NOT NULL, original_name TEXT NOT NULL,
            mime TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
            byte_size INTEGER NOT NULL, file_name TEXT NOT NULL, purpose TEXT NOT NULL,
            message_id TEXT, created_at TEXT NOT NULL,
            FOREIGN KEY(message_id) REFERENCES messages(message_id) ON DELETE CASCADE
        )""")
    conn.execute("CREATE INDEX IF NOT EXISTS image_attachments_owner ON image_attachments(owner_username, image_id)")


def _metadata(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in ("image_id", "original_name", "mime", "width", "height", "byte_size", "purpose", "created_at")}


def save_image(db_path: Path, image_dir: Path, owner: str, original_name: str,
               content: bytes, purpose: str = "chat", *, reserved_id: uuid.UUID | None = None) -> dict:
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise ValueError("图片大小需在 1 字节至 8 MB 之间。")
    if purpose not in {"chat", "agent", "workspace"}:
        raise ValueError("图片用途无效。")
    if not Path(original_name).name:
        original_name = "image"
    try:
        with Image.open(io.BytesIO(content)) as source:
            if source.format not in ALLOWED_FORMATS:
                raise ValueError("仅支持 JPEG、PNG、WebP 图片。")
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("图片像素过多。")
            source.load()
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
            image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("图片文件损坏或格式不受支持。") from exc
    image_id = (reserved_id or uuid.uuid4()).hex
    filename = image_id + ".jpg"
    image_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(image_dir, 0o700)
    path = image_dir / filename
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(output.getvalue())
    created = datetime.now(timezone.utc).isoformat()
    try:
        with get_conn(db_path) as conn:
            conn.execute("""INSERT INTO image_attachments
                (image_id, owner_username, original_name, mime, width, height, byte_size,
                 file_name, purpose, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (image_id, normalize_username(owner), Path(original_name).name[:200], "image/jpeg",
                 image.width, image.height, len(output.getvalue()), filename, purpose, created))
            row = conn.execute("SELECT * FROM image_attachments WHERE image_id = ?", (image_id,)).fetchone()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return _metadata(row)


def get_owned_image(db_path: Path, image_dir: Path, image_id: str, owner: str) -> tuple[dict, bytes] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM image_attachments WHERE image_id = ? AND owner_username = ?",
                           (image_id, normalize_username(owner))).fetchone()
    if row is None:
        return None
    try:
        content = (image_dir / Path(row["file_name"]).name).read_bytes()
    except FileNotFoundError:
        return None
    return _metadata(row), content


def get_chat_image(db_path: Path, image_dir: Path, image_id: str, owner: str,
                   conversation_id: str) -> tuple[dict, bytes] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("""SELECT a.* FROM image_attachments a
            JOIN messages m ON m.message_id = a.message_id
            WHERE a.image_id = ? AND a.owner_username = ? AND m.conversation_id = ?""",
            (image_id, normalize_username(owner), conversation_id)).fetchone()
    if row is None:
        return None
    try:
        return _metadata(row), (image_dir / Path(row["file_name"]).name).read_bytes()
    except FileNotFoundError:
        return None


def delete_image(db_path: Path, image_dir: Path, image_id: str, owner: str) -> bool:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT file_name, message_id FROM image_attachments WHERE image_id = ? AND owner_username = ?",
                           (image_id, normalize_username(owner))).fetchone()
        if row is None or row["message_id"] is not None or image_is_referenced(conn, image_id):
            return False
        conn.execute("DELETE FROM image_attachments WHERE image_id = ?", (image_id,))
    (image_dir / Path(row["file_name"]).name).unlink(missing_ok=True)
    return True


def image_is_referenced(conn: sqlite3.Connection, image_id: str) -> bool:
    """Saved versions and conversation snapshots can outlive an Agent."""
    if conn.execute("""SELECT 1 FROM studio_progress, json_each(studio_progress.backgrounds)
                       WHERE json_each.value = ? LIMIT 1""", (image_id,)).fetchone():
        return True
    for table, column in (("agent_versions", "spec_json"), ("conversations", "agent_config_json")):
        if conn.execute(
            f"SELECT 1 FROM {table} WHERE json_extract({column}, '$.workspace.background_image_id') = ? LIMIT 1",
            (image_id,),
        ).fetchone():
            return True
    return False


def validate_agent_image(db_path: Path, image_dir: Path, owner: str, image_id: str) -> None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT file_name FROM image_attachments WHERE image_id = ? AND owner_username = ? "
            "AND purpose = 'agent' AND message_id IS NULL",
            (image_id, normalize_username(owner)),
        ).fetchone()
    if row is None or not (image_dir / Path(row["file_name"]).name).is_file():
        raise ValueError("背景图片不存在或无权访问，请重新上传。")


def resolve_images(db_path: Path, image_dir: Path, owner: str, ids: list[str]) -> list[tuple[dict, bytes]]:
    if len(ids) > MAX_IMAGES_PER_REQUEST or len(ids) != len(set(ids)):
        raise ValueError("每轮最多附加 4 张不同图片。")
    resolved = []
    for image_id in ids:
        with get_conn(db_path) as conn:
            row = conn.execute("SELECT message_id FROM image_attachments WHERE image_id = ? AND owner_username = ?",
                               (image_id, normalize_username(owner))).fetchone()
        if row is None or row["message_id"] is not None:
            raise ValueError("图片已被使用或无权访问。")
        found = get_owned_image(db_path, image_dir, image_id, owner)
        if found is None:
            raise ValueError("图片不存在或无权访问。")
        resolved.append(found)
    return resolved


def bind_images(conn: sqlite3.Connection, image_ids: list[str], owner: str, message_id: str) -> None:
    for image_id in image_ids:
        cursor = conn.execute("""UPDATE image_attachments SET message_id = ?
            WHERE image_id = ? AND owner_username = ? AND message_id IS NULL""",
            (message_id, image_id, normalize_username(owner)))
        if cursor.rowcount != 1:
            raise ValueError("图片已被使用或无权访问。")


def image_ids_for_message(db_path: Path, message_id: str) -> list[str]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT image_id FROM image_attachments WHERE message_id = ? ORDER BY created_at",
                            (message_id,)).fetchall()
    return [row["image_id"] for row in rows]


def list_message_images(db_path: Path, message_id: str) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM image_attachments WHERE message_id = ? ORDER BY created_at", (message_id,)).fetchall()
    return [_metadata(row) for row in rows]


def list_history_images(db_path: Path, image_dir: Path, message_id: str, owner: str) -> list[tuple[dict, bytes]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("""SELECT a.* FROM image_attachments a
            WHERE a.message_id = ? AND a.owner_username = ? ORDER BY a.created_at""",
            (message_id, normalize_username(owner))).fetchall()
    result = []
    for row in rows:
        try:
            result.append((_metadata(row), (image_dir / Path(row["file_name"]).name).read_bytes()))
        except FileNotFoundError:
            raise ValueError("历史图片文件缺失。")
    return result


def list_conversation_files(db_path: Path, conversation_id: str) -> list[str]:
    with get_conn(db_path) as conn:
        rows = conn.execute("""SELECT a.file_name FROM image_attachments a
            JOIN messages m ON m.message_id = a.message_id WHERE m.conversation_id = ?""",
            (conversation_id,)).fetchall()
    return [row["file_name"] for row in rows]


def cleanup_images(db_path: Path, image_dir: Path, *, days: int = 2) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with get_conn(db_path) as conn:
        rows = [row for row in conn.execute(
            "SELECT image_id, file_name FROM image_attachments WHERE message_id IS NULL AND created_at < ?",
            (cutoff,),
        ).fetchall() if not image_is_referenced(conn, row["image_id"])]
        for row in rows:
            conn.execute("DELETE FROM image_attachments WHERE image_id = ?", (row["image_id"],))
    for row in rows:
        (image_dir / Path(row["file_name"]).name).unlink(missing_ok=True)
    return len(rows)


