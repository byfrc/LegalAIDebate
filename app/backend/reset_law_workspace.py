"""Back up and remove retired AI/Java workspace data, keeping accounts and law data."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.conversation_store import get_conn, init_db


def reset_legacy_workspace(db_path: Path) -> dict:
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在：{db_path}")
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"{db_path.stem}.before-law-reset.{timestamp}.sqlite3"
    backup_path.touch(mode=0o600, exist_ok=False)
    os.chmod(backup_path, 0o600)
    with get_conn(db_path) as source, sqlite3.connect(backup_path) as destination:
        source.backup(destination)

    init_db(db_path)
    removed = {}
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        accounts = [tuple(row) for row in conn.execute("SELECT * FROM users ORDER BY username")]
        for table in ("conversations", "agents"):
            # Child messages and feedback are removed by their foreign keys.
            removed[table] = conn.execute(
                f"DELETE FROM {table} WHERE subject <> ?", ("law",)
            ).rowcount
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("清理后的外键检查失败，清理已回滚。")
        if accounts != [tuple(row) for row in conn.execute("SELECT * FROM users ORDER BY username")]:
            raise RuntimeError("账号校验失败，清理已回滚。")
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("users", "conversations", "messages", "message_feedback", "agents")
        }
    return {"backup": str(backup_path), "removed": removed, "remaining": counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, help="默认使用后端配置的 SQLite 路径")
    parser.add_argument("--apply", action="store_true", help="备份后清理旧学科业务数据；保留账号及法学数据")
    args = parser.parse_args()
    db_path = args.database or get_settings().conversation_db_path
    if not args.apply:
        parser.exit(message=f"目标数据库：{db_path}\n添加 --apply 执行备份与旧学科清理。\n")
    print(json.dumps(reset_legacy_workspace(db_path), ensure_ascii=False, indent=2))
