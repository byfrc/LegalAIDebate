from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.conversation_store import create_conversation, get_conversation, init_db
from sqlite_backup import backup_database, check_database, restore_database
from app.storage import append_jsonl


class StageSixBackupTests(unittest.TestCase):
    def test_new_jsonl_log_is_private(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "feedback.jsonl"
            append_jsonl(path, {"feedback": "教学复核"})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_backup_restore_and_versioned_migration_in_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "live.sqlite3"
            init_db(db)
            chat = create_conversation(db, username="owner", subject="law", title="恢复验收")
            backup = root / "private" / "snapshot.sqlite3"
            self.assertEqual(backup_database(db, backup), (8, 1))
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(backup.parent.stat().st_mode & 0o777, 0o700)
            restored = root / "restored.sqlite3"
            self.assertEqual(restore_database(backup, restored), (8, 1))
            self.assertEqual(get_conversation(restored, chat["conversation_id"], "owner")["title"], "恢复验收")
            init_db(restored)
            self.assertEqual(check_database(restored), (8, 1))
            with self.assertRaises(FileExistsError):
                restore_database(backup, restored)
            missing = root / "missing.sqlite3"
            with self.assertRaises(FileNotFoundError):
                check_database(missing)
            self.assertFalse(missing.exists())
