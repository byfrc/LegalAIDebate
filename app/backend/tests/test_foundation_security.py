from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "deploy"))

from app.auth import (
    LoginRateLimiter,
    ROLE_ADMIN,
    ROLE_STUDENT,
    create_access_token,
    ensure_bootstrap_user,
    register_user,
    verify_access_token,
)
from app.conversation_store import (
    _migrate_to_v1,
    _migrate_to_v2,
    _migrate_to_v3,
    _migrate_to_v4,
    _migrate_to_v5,
    add_message,
    create_conversation,
    get_conversation,
    init_db,
)
from reset_law_workspace import reset_legacy_workspace
from app.agent_store import create_agent
from start_local import check_ollama, ensure_local_secret


class FoundationSecurityTests(unittest.TestCase):
    def test_v6_migration_preserves_v5_snapshots_and_assigns_only_matching_versions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "v5.db"
            with sqlite3.connect(db_path) as conn:
                conn.row_factory = sqlite3.Row
                _migrate_to_v1(conn, "admin")
                _migrate_to_v2(conn)
                _migrate_to_v3(conn)
                _migrate_to_v4(conn)
                _migrate_to_v5(conn)
                conn.execute("PRAGMA user_version = 5")
            ensure_bootstrap_user(db_path, "admin", "admin123")
            fields = {
                "name": "既有辩手", "description": "法学质询", "template": "coach",
                "role": "反方", "instructions": "每轮一个问题", "response_style": "严谨",
                "use_public_knowledge_default": False,
            }
            matching = {"agent_id": "existing-agent", **fields}
            older = {**matching, "instructions": "旧指令不应被覆盖"}
            with sqlite3.connect(db_path) as conn:
                conn.execute("INSERT INTO agents VALUES ('existing-agent','admin','law',?,?,?,?,?,?,0,'t','t')",
                             tuple(fields[key] for key in ("name", "description", "template", "role", "instructions", "response_style")))
                for conversation_id, snapshot in (("same", matching), ("older", older)):
                    conn.execute("""INSERT INTO conversations VALUES (?, 'admin', 'law', '保留会话',
                                 'custom', 't', 't', 'existing-agent', ?, 0)""",
                                 (conversation_id, json.dumps(snapshot, ensure_ascii=False)))
                conn.execute("INSERT INTO messages VALUES ('m1','older','assistant','保留回答','[]','model','t')")
                conn.execute("INSERT INTO message_feedback VALUES ('m1','older',5,'保留反馈',1,'t','t')")
                before_account = conn.execute("SELECT * FROM users").fetchall()
            init_db(db_path)
            same = get_conversation(db_path, "same", "admin")
            older_chat = get_conversation(db_path, "older", "admin")
            self.assertIsNotNone(same["agent_version_id"])
            self.assertEqual(same["agent_config"]["version_number"], 1)
            self.assertIsNone(older_chat["agent_version_id"])
            self.assertEqual(older_chat["agent_config"], older)
            with sqlite3.connect(db_path) as conn:
                version = conn.execute("SELECT version_number, spec_json, status FROM agent_versions").fetchone()
                self.assertEqual((version[0], version[2]), (1, "published"))
                self.assertEqual(json.loads(version[1]), {"schema_version": 1, **fields})
                self.assertEqual(conn.execute("SELECT * FROM users").fetchall(), before_account)
                self.assertEqual(conn.execute("SELECT content FROM messages").fetchone()[0], "保留回答")
                self.assertEqual(conn.execute("SELECT feedback FROM message_feedback").fetchone()[0], "保留反馈")
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            backups = list((db_path.parent / "backups").glob("*.pre-v8.*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with sqlite3.connect(backups[0]) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 5)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0], 1)
            init_db(db_path)
            with sqlite3.connect(db_path) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_versions").fetchone()[0], 1)
            self.assertEqual(len(list((db_path.parent / "backups").glob("*.pre-v8.*.sqlite3"))), 1)

    def test_law_migration_preserves_children_and_reset_preserves_accounts_and_law_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "v3.db"
            # Build an actual v3 schema with its old subject constraints.
            with sqlite3.connect(db_path) as conn:
                conn.row_factory = sqlite3.Row
                _migrate_to_v1(conn, "admin")
                _migrate_to_v2(conn)
                _migrate_to_v3(conn)
                conn.execute("PRAGMA user_version = 3")
            ensure_bootstrap_user(db_path, "admin", "admin123")
            with sqlite3.connect(db_path) as conn:
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute("INSERT INTO agents VALUES ('a1','admin','java','旧 Agent','','tutor','旧角色','','',0,'t','t')")
                conn.execute("INSERT INTO conversations VALUES ('c1','admin','ai','旧会话','qa','t','t','a1','{}',1)")
                conn.execute("INSERT INTO messages VALUES ('m1','c1','assistant','保留回答','[]','model','t')")
                conn.execute("INSERT INTO message_feedback VALUES ('m1','c1',5,'反馈',1,'t','t')")
                conn.execute("INSERT INTO learning_plans VALUES ('p1','admin','java','旧计划','','manual',NULL,NULL,'2026-10-25',NULL,'active','t','t')")
                conn.execute("INSERT INTO learning_tasks VALUES ('t1','p1','旧任务','',NULL,30,'todo',NULL,0,'t','t')")
                account_before = conn.execute("SELECT * FROM users").fetchall()
            init_db(db_path)
            with sqlite3.connect(db_path) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 8)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                for table in ("conversations", "agents", "messages", "message_feedback"):
                    self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_versions").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_versions WHERE status = 'published'").fetchone()[0], 1)
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                self.assertNotIn("learning_plans", tables)
                self.assertNotIn("learning_tasks", tables)
            create_agent(db_path, "admin", "law", {"name": "法学辩手", "template": "coach", "role": "反方"})
            migration_backups = list((db_path.parent / "backups").glob("*.pre-v8.*.sqlite3"))
            self.assertEqual(len(migration_backups), 1)
            with sqlite3.connect(migration_backups[0]) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM learning_plans").fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM learning_tasks").fetchone()[0], 1)
            create_conversation(db_path, subject="law", username="admin", title="法学会话")
            result = reset_legacy_workspace(db_path)
            self.assertTrue(Path(result["backup"]).is_file())
            self.assertEqual(result["remaining"], {
                "users": 1, "conversations": 1, "messages": 0, "message_feedback": 0,
                "agents": 1,
            })
            with sqlite3.connect(db_path) as conn:
                self.assertEqual(conn.execute("SELECT * FROM users").fetchall(), account_before)
            with sqlite3.connect(result["backup"]) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)
            again = reset_legacy_workspace(db_path)
            self.assertEqual(again["removed"], {"conversations": 0, "agents": 0})

    def test_local_signing_secret_is_random_private_and_stable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / "backend.env"
            environment: dict[str, str] = {}
            first = ensure_local_secret(env_path, environment)
            second = ensure_local_secret(env_path, environment)
            self.assertEqual(first, second)
            self.assertGreaterEqual(len(first), 32)
            self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)
            self.assertIn(first, env_path.read_text(encoding="utf-8"))

    def test_local_secret_does_not_weaken_production_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            environment = {"APP_ENV": "production"}
            secret = ensure_local_secret(Path(directory) / "backend.env", environment)
            self.assertEqual(secret, "")
            self.assertFalse((Path(directory) / "backend.env").exists())

    def test_local_launcher_checks_ollama_version_and_model(self) -> None:
        class FakeResponse:
            def __init__(self, payload=None):
                self.status = 200
                self._payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def read(self):
                return json.dumps(self._payload).encode("utf-8")

        with patch("start_local.urllib.request.urlopen") as open_url:
            open_url.side_effect = [
                FakeResponse(),
                FakeResponse({"models": [{"name": "gemma4:12b"}]}),
            ]
            check_ollama("http://127.0.0.1:11434", "gemma4:12b")
            self.assertEqual(
                [call.args[0] for call in open_url.call_args_list],
                [
                    "http://127.0.0.1:11434/api/version",
                    "http://127.0.0.1:11434/api/tags",
                ],
            )

    def test_login_rate_limiter_locks_and_resets(self) -> None:
        limiter = LoginRateLimiter(max_failures=2, lockout_seconds=30)
        self.assertEqual(limiter.record_failure("ip:127.0.0.1", now=100), 0)
        self.assertGreater(limiter.record_failure("ip:127.0.0.1", now=101), 0)
        self.assertGreater(limiter.retry_after("ip:127.0.0.1", now=102), 0)
        limiter.reset("ip:127.0.0.1")
        self.assertEqual(limiter.retry_after("ip:127.0.0.1", now=103), 0)

    def test_schema_migration_is_versioned_and_owner_scoped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "learning_agent.db"
            self.assertFalse(init_db(db_path, "admin"))

            with sqlite3.connect(db_path) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 8)
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
            self.assertTrue({"users", "conversations", "messages", "agents"}.issubset(tables))

            first = create_conversation(db_path, username="alice")
            self.assertIsNotNone(get_conversation(db_path, first["conversation_id"], "alice"))
            self.assertIsNone(get_conversation(db_path, first["conversation_id"], "bob"))
            add_message(
                db_path,
                first["conversation_id"],
                role="user",
                content="属于 Alice 的消息",
                username="alice",
            )
            with self.assertRaises(ValueError):
                add_message(
                    db_path,
                    first["conversation_id"],
                    role="user",
                    content="Bob 不应写入 Alice 的会话",
                    username="bob",
                )

    def test_legacy_owner_is_adopted_without_data_loss(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "legacy.db"
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE conversations (
                        conversation_id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        agent_mode TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO conversations VALUES ('legacy-1', '旧会话', 'qa', 'a', 'b')"
                )
                conn.execute(
                    """
                    CREATE TABLE messages (
                        message_id TEXT PRIMARY KEY,
                        conversation_id TEXT NOT NULL,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO messages VALUES ('message-1', 'legacy-1', 'user', '保留消息', 'c')"
                )
            self.assertTrue(init_db(db_path, "configured-admin"))
            migrated = get_conversation(db_path, "legacy-1", "configured-admin")
            self.assertIsNotNone(migrated)
            self.assertEqual(migrated["title"], "旧会话")
            with sqlite3.connect(db_path) as conn:
                preserved_message = conn.execute(
                    "SELECT content FROM messages WHERE message_id = 'message-1'"
                ).fetchone()[0]
                message_columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(messages)")
                }
            self.assertEqual(preserved_message, "保留消息")
            self.assertTrue({"evidence_json", "model_used"}.issubset(message_columns))
            backups = list((db_path.parent / "backups").glob("*.sqlite3"))
            self.assertEqual(len(backups), 1)
            with sqlite3.connect(backups[0]) as conn:
                old_title = conn.execute(
                    "SELECT title FROM conversations WHERE conversation_id = ?",
                    ("legacy-1",),
                ).fetchone()[0]
            self.assertEqual(old_title, "旧会话")

    def test_unknown_future_schema_version_is_rejected_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "future.db"
            with sqlite3.connect(db_path) as conn:
                conn.execute("CREATE TABLE sentinel (value TEXT NOT NULL)")
                conn.execute("INSERT INTO sentinel VALUES ('preserve')")
                conn.execute("PRAGMA user_version = 99")
            with self.assertRaises(RuntimeError):
                init_db(db_path)
            with sqlite3.connect(db_path) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 99)
                self.assertEqual(conn.execute("SELECT value FROM sentinel").fetchone()[0], "preserve")

    def test_token_uses_current_user_and_role(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "auth.db"
            init_db(db_path, "admin")
            ensure_bootstrap_user(db_path, "admin", "admin123")
            register_user(db_path, "student", "student123")
            settings = SimpleNamespace(
                auth_secret_key="test-secret",
                session_ttl_hours=1,
                conversation_db_path=db_path,
            )
            token, _ = create_access_token(
                settings,
                "student",
                "law",
                role=ROLE_STUDENT,
            )
            session = verify_access_token(settings, token)
            self.assertIsNotNone(session)
            self.assertEqual(session.role, ROLE_STUDENT)

            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "UPDATE users SET role = ? WHERE username = ?",
                    (ROLE_ADMIN, "student"),
                )
            self.assertEqual(verify_access_token(settings, token).role, ROLE_ADMIN)

            with sqlite3.connect(db_path) as conn:
                conn.execute("DELETE FROM users WHERE username = ?", ("student",))
            self.assertIsNone(verify_access_token(settings, token))


if __name__ == "__main__":
    unittest.main()
