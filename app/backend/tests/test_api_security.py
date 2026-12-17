from __future__ import annotations

import os
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch


TEST_DATA = tempfile.TemporaryDirectory(prefix="gemma4-api-security-")
TEST_DATA_PATH = Path(TEST_DATA.name)
BACKEND_PATH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_PATH))

for name, value in {
    "APP_ENV": "test",
    "AUTH_USERNAME": "test-admin",
    "AUTH_PASSWORD": "test-admin-password",
    "AUTH_SECRET_KEY": "api-security-test-secret-key-32-bytes-minimum",
    "MODEL_PROVIDER": "mock",
    "CONVERSATION_DB_PATH": str(TEST_DATA_PATH / "bootstrap.db"),
    "KNOWLEDGE_DIR": str(TEST_DATA_PATH / "knowledge"),
    "RAG_INDEX_PATH": str(TEST_DATA_PATH / "hybrid_rag.joblib"),
    "CHAT_LOG_PATH": str(TEST_DATA_PATH / "chat.jsonl"),
    "FEEDBACK_LOG_PATH": str(TEST_DATA_PATH / "feedback.jsonl"),
    "SUBJECT_BASE_DIR": str(TEST_DATA_PATH / "subjects"),
}.items():
    os.environ[name] = value

from app.auth import LoginRateLimiter, ensure_bootstrap_user  # noqa: E402
from app.agent_rag import AgentRAGManager  # noqa: E402
from app.conversation_store import (  # noqa: E402
    add_chat_exchange,
    add_message,
    init_db,
    save_message_feedback,
)
from app.main import app, settings  # noqa: E402
from app.providers import Completion  # noqa: E402
import app.main as main_module  # noqa: E402
from app.subject_rag import SubjectRAGManager  # noqa: E402


class ApiTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(prefix="test-db-")
        settings.conversation_db_path = Path(self.temp_dir.name) / "learning_agent.db"
        settings.knowledge_dir = Path(self.temp_dir.name) / "knowledge"
        settings.rag_index_path = Path(self.temp_dir.name) / "public.joblib"
        settings.subject_base_dir = Path(self.temp_dir.name) / "subjects"
        settings.chat_log_path = Path(self.temp_dir.name) / "chat.jsonl"
        settings.feedback_log_path = Path(self.temp_dir.name) / "feedback.jsonl"
        settings.agent_knowledge_dir = Path(self.temp_dir.name) / "agent-knowledge"
        self.original_timezone = settings.app_timezone
        main_module.rag_manager = SubjectRAGManager(settings)
        main_module.agent_rag_manager = AgentRAGManager(settings)
        init_db(settings.conversation_db_path, settings.auth_username)
        ensure_bootstrap_user(
            settings.conversation_db_path,
            settings.auth_username,
            settings.auth_password,
        )
        main_module.login_rate_limiter = LoginRateLimiter()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        settings.app_timezone = self.original_timezone
        self.client.close()
        self.temp_dir.cleanup()

    def register_and_login(self, username: str) -> str:
        password = "student-password"
        response = self.client.post(
            "/api/auth/register",
            json={
                "username": username,
                "password": password,
                "password_confirm": password,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": password, "subject": "law"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]


class ApiSecurityTests(ApiTestBase):
    def test_agent_can_be_created_without_template_and_legacy_column_is_internal(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('no-template-owner')}"}
        created = self.client.post("/api/agents", headers=headers, json={
            "name": "自由辩论伙伴", "role": "反方", "instructions": "先询问辩题。",
        })
        self.assertEqual(created.status_code, 200, created.text)
        agent = created.json()
        self.assertIsNone(agent["template"])
        with sqlite3.connect(settings.conversation_db_path) as conn:
            stored = conn.execute("SELECT template FROM agents WHERE agent_id = ?", (agent["agent_id"],)).fetchone()
        self.assertEqual(stored[0], "tutor")
        version = self.client.get(f"/api/agents/{agent['agent_id']}/versions", headers=headers).json()[0]
        self.assertIsNone(version["spec"]["template"])

    def test_workspace_capability_catalog_requires_auth_and_is_host_owned(self) -> None:
        self.assertEqual(self.client.get("/api/workspace/capabilities").status_code, 401)
        token = self.register_and_login("catalog-user")
        response = self.client.get(
            "/api/workspace/capabilities",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        catalog = response.json()
        self.assertEqual({item["kind"] for item in catalog}, {
            "save_record", "list_records", "delete_record", "retrieve_knowledge",
            "generate_text", "export_text",
        })
        self.assertTrue(all("execute" not in item and "permission_check" not in item for item in catalog))

    def test_conversation_and_feedback_are_isolated_by_owner(self) -> None:
        alice_token = self.register_and_login("alice")
        bob_token = self.register_and_login("bob")
        alice_headers = {"Authorization": f"Bearer {alice_token}"}
        bob_headers = {"Authorization": f"Bearer {bob_token}"}

        response = self.client.post(
            "/api/conversations",
            headers=alice_headers,
            json={"title": "Alice 的课程", "subject": "law"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        conversation_id = response.json()["conversation_id"]
        user_message = add_message(
            settings.conversation_db_path,
            conversation_id,
            "user",
            "什么是 RAG？",
            username="alice",
        )
        assistant_message = add_message(
            settings.conversation_db_path,
            conversation_id,
            "assistant",
            "RAG 是检索增强生成。",
            username="alice",
        )
        self.assertIsNotNone(user_message)
        save_message_feedback(
            settings.conversation_db_path,
            assistant_message["message_id"],
            rating=5,
        )

        self.assertEqual(
            self.client.get("/api/conversations", headers=bob_headers).json(),
            [],
        )
        for method, path, kwargs in (
            ("get", f"/api/conversations/{conversation_id}", {}),
            ("get", f"/api/conversations/{conversation_id}/export", {}),
            (
                "patch",
                f"/api/conversations/{conversation_id}",
                {"json": {"title": "越权修改"}},
            ),
            ("delete", f"/api/conversations/{conversation_id}", {}),
            (
                "get",
                f"/api/messages/{assistant_message['message_id']}/feedback",
                {},
            ),
            (
                "post",
                f"/api/messages/{assistant_message['message_id']}/feedback",
                {"json": {"rating": 1, "feedback": "越权修改"}},
            ),
        ):
            response = getattr(self.client, method)(path, headers=bob_headers, **kwargs)
            self.assertEqual(response.status_code, 404, f"{method.upper()} {path}: {response.text}")

        alice_detail = self.client.get(
            f"/api/conversations/{conversation_id}",
            headers=alice_headers,
        )
        self.assertEqual(alice_detail.status_code, 200)
        self.assertEqual(len(alice_detail.json()["messages"]), 2)

    def test_subject_scope_and_authentication_are_enforced(self) -> None:
        response = self.client.get("/api/conversations")
        self.assertEqual(response.status_code, 401)

        token = self.register_and_login("subject-user")
        response = self.client.get(
            "/api/knowledge/status?subject=java",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 403)

    def test_law_is_the_only_subject_and_debate_modes_use_legal_prompts(self) -> None:
        subjects = self.client.get("/api/subjects").json()
        self.assertEqual([item["subject"] for item in subjects], ["law"])
        self.assertEqual(subjects[0]["label_zh"], "法学学习")
        headers = {"Authorization": f"Bearer {self.register_and_login('debater')}"}
        for subject in ("ai", "java"):
            self.assertEqual(self.client.post(
                "/api/conversations", headers=headers, json={"subject": subject}
            ).status_code, 422)
            self.assertEqual(self.client.post(
                "/api/auth/login", json={"username": "debater", "password": "student-password", "subject": subject}
            ).status_code, 422)
        self.assertEqual(self.client.post("/api/java/run", headers=headers, json={"code": ""}).status_code, 410)
        for mode, title in {
            "qa": "法学辩题研究", "learning_path": "辩论备赛方案",
            "quiz": "法学辩论质询", "coach": "模拟辩论对手",
        }.items():
            with self.subTest(mode=mode):
                with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("测试辩论回答", "test-model")) as generate:
                    response = self.client.post("/api/chat", headers=headers, json={
                        "agent_mode": mode, "subject": "law", "use_rag": False,
                        "messages": [{"role": "user", "content": "围绕比例原则进行正反方论证。"}],
                    })
                self.assertEqual(response.status_code, 200, response.text)
                prompt = generate.await_args.kwargs["messages"][0]["content"]
                self.assertIn(f"当前模式：{title}", prompt)
                self.assertIn("不得编造法条编号", prompt)
                self.assertEqual(response.json()["subject"], "law")

    def test_study_mode_defaults_and_debate_history(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('law-study')}"}
        path = "/api/conversations"
        fresh = self.client.post(path, headers=headers, json={}).json()
        self.assertEqual(fresh["agent_mode"], "study")
        initial = self.client.post(path, headers=headers, json={"agent_mode": "quiz", "title": "旧辩题"}).json()
        detail = f"{path}/{initial['conversation_id']}"
        question = {"messages": [{"role": "user", "content": "如何区分法律规则和法律原则？"}], "use_rag": False}

        def ask(chat=None, **options):
            body = {**question, **options}
            if chat:
                body["conversation_id"] = chat["conversation_id"]
            with patch.object(main_module, "generate", new_callable=AsyncMock,
                              return_value=("练习回答", "test-model")) as generated:
                response = self.client.post("/api/chat", headers=headers, json=body)
                self.assertEqual(response.status_code, 200, response.text)
                return generated.await_args.kwargs["messages"]

        for messages in (ask(), ask(fresh)):
            system = messages[0]["content"]
            self.assertIn("当前模式：法学学习", system)
            self.assertIn("教学假设", system)
            self.assertIn("不得编造法条编号", system)
            for label in ("必须明确当前立场", "辩题", "备赛", "正方", "反方", "攻防"):
                self.assertNotIn(label, system)
        self.assertIn("当前模式：法学辩论质询", ask(initial)[0]["content"])
        switched = self.client.patch(detail, headers=headers, json={"agent_mode": "study"})
        self.assertEqual(switched.status_code, 200, switched.text)
        self.assertEqual(switched.json()["title"], "旧辩题")
        following = ask(initial)
        self.assertIn("当前模式：法学学习", following[0]["content"])
        self.assertEqual(following[-2]["content"], "练习回答")
        markdown = self.client.get(detail + "/export?format=markdown", headers=headers).text
        self.assertIn("法学学习助手", markdown)
        self.assertIn("`study`", markdown)
        self.assertIn("当前模式：模拟辩论对手", ask(initial, agent_mode="coach")[0]["content"])
        self.assertEqual(self.client.get(detail, headers=headers).json()["agent_mode"], "coach")
        self.assertEqual(self.client.post(path, headers=headers, json={}).json()["agent_mode"], "study")
        self.assertEqual(self.client.patch(detail, headers=headers, json={"agent_mode": "custom"}).status_code, 409)
        self.assertEqual(self.client.post("/api/chat", headers=headers, json={**question, "agent_mode": "custom"}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=headers, json={"agent_mode": "unknown"}).status_code, 422)

    def test_legacy_modes_resume_without_resending_a_mode(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('returning-user')}"}
        for mode in ("qa", "learning_path", "quiz", "coach"):
            with self.subTest(mode=mode):
                chat = self.client.post("/api/conversations", headers=headers, json={"agent_mode": mode}).json()
                path = "/api/conversations/" + chat["conversation_id"]
                self.assertEqual(self.client.patch(path, headers=headers, json={"title": "继续学习"}).status_code, 200)
                with patch.object(main_module, "generate", new_callable=AsyncMock,
                                  return_value=("继续训练", "test-model")) as generate:
                    reply = self.client.post("/api/chat", headers=headers, json={
                        "conversation_id": chat["conversation_id"],
                        "messages": [{"role": "user", "content": "继续"}], "use_rag": False,
                    })
                self.assertEqual(reply.status_code, 200, reply.text)
                self.assertNotIn("当前模式：法学学习", generate.await_args.kwargs["messages"][0]["content"])
                self.assertEqual(self.client.get(path, headers=headers).json()["agent_mode"], mode)

    def test_removed_plan_endpoints_are_unavailable(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('no-plan-management')}"}
        paths = [
            ("GET", "/api/learning-plans"),
            ("GET", "/api/learning-plans/today"),
            ("GET", "/api/learning-plans/old-plan"),
            ("POST", "/api/learning-plans"),
            ("PATCH", "/api/learning-plans/old-plan"),
            ("DELETE", "/api/learning-plans/old-plan"),
            ("POST", "/api/learning-plans/old-plan/tasks"),
            ("PATCH", "/api/learning-tasks/old-task"),
            ("DELETE", "/api/learning-tasks/old-task"),
            ("POST", "/api/learning-plans/generate/preview"),
            ("POST", "/api/learning-plans/from-conversation/preview"),
            ("POST", "/api/learning-plans/upload/preview"),
            ("POST", "/api/learning-plans/upload/confirm"),
        ]
        for method, path in paths:
            with self.subTest(method=method, path=path):
                response = self.client.request(method, path, headers=headers)
                self.assertEqual(response.status_code, 404, response.text)
        self.assertFalse(any(
            "learning-plans" in path or "learning-tasks" in path
            for path in self.client.get("/openapi.json").json()["paths"]
        ))

    def test_current_role_and_account_existence_override_token_claims(self) -> None:
        response = self.client.post(
            "/api/auth/login",
            json={
                "username": settings.auth_username,
                "password": settings.auth_password,
                "subject": "law",
            },
        )
        self.assertEqual(response.status_code, 200)
        token = response.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        with sqlite3.connect(settings.conversation_db_path) as conn:
            conn.execute(
                "UPDATE users SET role = 'student' WHERE username = ?",
                (settings.auth_username,),
            )
        current_user = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(current_user.status_code, 200)
        self.assertEqual(current_user.json()["role"], "student")
        upload = self.client.post(
            "/api/knowledge/upload",
            headers=headers,
            files={"file": ("notes.txt", b"sample notes", "text/plain")},
        )
        self.assertEqual(upload.status_code, 403)

        with sqlite3.connect(settings.conversation_db_path) as conn:
            conn.execute("DELETE FROM users WHERE username = ?", (settings.auth_username,))
        invalidated = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(invalidated.status_code, 401)

    def test_login_attempts_are_temporarily_limited(self) -> None:
        password = "student-password"
        self.client.post(
            "/api/auth/register",
            json={
                "username": "login-guard",
                "password": password,
                "password_confirm": password,
            },
        )
        payload = {
            "username": "login-guard",
            "password": "incorrect-password",
            "subject": "law",
        }
        for attempt in range(5):
            response = self.client.post("/api/auth/login", json=payload)
            self.assertEqual(response.status_code, 401, f"attempt {attempt + 1}")

        blocked = self.client.post(
            "/api/auth/login",
            json={**payload, "password": password},
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Retry-After", blocked.headers)

    def test_agent_knowledge_is_isolated_and_public_sources_are_optional(self) -> None:
        alice_token = self.register_and_login("agent-alice")
        bob_token = self.register_and_login("agent-bob")
        alice_headers = {"Authorization": f"Bearer {alice_token}"}
        bob_headers = {"Authorization": f"Bearer {bob_token}"}

        def create_agent(headers: dict, name: str) -> str:
            response = self.client.post(
                "/api/agents",
                headers=headers,
                json={
                    "name": name,
                    "description": "测试专属助教",
                    "template": "tutor",
                    "role": "数学课程助教",
                    "instructions": "按步骤解释课程概念。",
                    "response_style": "循序渐进",
                    "use_public_knowledge_default": False,
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["agent_id"]

        first_agent = create_agent(alice_headers, "Alice 数学助教")
        second_agent = create_agent(alice_headers, "Alice 物理助教")
        private_response = self.client.post(
            f"/api/agents/{first_agent}/knowledge",
            headers=alice_headers,
            files={
                "file": (
                    "alice-course.txt",
                    "Alice private source: Zorblax calculus constant equals 731.",
                    "text/plain",
                )
            },
        )
        self.assertEqual(private_response.status_code, 200, private_response.text)
        self.assertEqual(private_response.json()["file_count"], 1)

        own_status = self.client.get(
            f"/api/agents/{first_agent}/knowledge", headers=alice_headers
        )
        other_agent_status = self.client.get(
            f"/api/agents/{second_agent}/knowledge", headers=alice_headers
        )
        cross_account_status = self.client.get(
            f"/api/agents/{first_agent}/knowledge", headers=bob_headers
        )
        self.assertEqual(own_status.json()["sources"], ["alice-course.txt"])
        self.assertEqual(other_agent_status.json()["sources"], [])
        self.assertEqual(cross_account_status.status_code, 404)

        copied_response = self.client.post(
            f"/api/agents/{first_agent}/copy",
            headers=alice_headers,
            json={"name": "Alice 数学助教副本"},
        )
        self.assertEqual(copied_response.status_code, 200, copied_response.text)
        copied_agent_id = copied_response.json()["agent_id"]
        self.assertEqual(copied_response.json()["file_count"], 1)
        copied_status = self.client.get(
            f"/api/agents/{copied_agent_id}/knowledge", headers=alice_headers
        )
        self.assertEqual(copied_status.json()["sources"], ["alice-course.txt"])

        settings.knowledge_dir.mkdir(parents=True, exist_ok=True)
        (settings.knowledge_dir / "public-course.txt").write_text(
            "Public source: Zorblax general reference constant equals 732.",
            encoding="utf-8",
        )
        main_module.rag_manager.rebuild("law")
        conversation_response = self.client.post(
            "/api/conversations",
            headers=alice_headers,
            json={"agent_id": first_agent, "subject": "law", "title": "新对话"},
        )
        self.assertEqual(conversation_response.status_code, 200, conversation_response.text)
        conversation_id = conversation_response.json()["conversation_id"]
        self.assertEqual(conversation_response.json()["agent_config"]["name"], "Alice 数学助教")
        captured: list[list[dict]] = []

        async def fake_generate(*, settings, messages, temperature, max_tokens):
            captured.append(messages)
            return "测试回答", "mock-model"

        payload = {
            "conversation_id": conversation_id,
            "agent_id": first_agent,
            "messages": [{"role": "user", "content": "Zorblax calculus constant"}],
            "use_rag": True,
            "top_k": 6,
            "use_public_knowledge": False,
        }
        with patch.object(main_module, "generate", side_effect=fake_generate):
            private_only = self.client.post(
                "/api/chat", headers=alice_headers, json=payload
            )
            self.assertEqual(private_only.status_code, 200, private_only.text)
            self.assertTrue(private_only.json()["evidence"])
            self.assertEqual(
                {item["knowledge_scope"] for item in private_only.json()["evidence"]},
                {"agent"},
            )

            combined = self.client.post(
                "/api/chat",
                headers=alice_headers,
                json={**payload, "use_public_knowledge": True},
            )
            self.assertEqual(combined.status_code, 200, combined.text)
            scopes = {item["knowledge_scope"] for item in combined.json()["evidence"]}
            self.assertEqual(scopes, {"agent", "public"})
        self.assertIn("自定义助教指令", captured[-1][0]["content"])
        self.assertNotIn("当前模式：法学学习", captured[-1][0]["content"])
        self.assertNotIn("必须明确当前立场", captured[-1][0]["content"])

        deleted = self.client.delete(
            f"/api/agents/{copied_agent_id}", headers=alice_headers
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(
            self.client.get(
                f"/api/agents/{copied_agent_id}/knowledge", headers=alice_headers
            ).status_code,
            404,
        )

    def test_agent_versions_preserve_published_sessions_and_require_explicit_publish(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('versioned-agent')}"}
        created = self.client.post(
            "/api/agents",
            headers=headers,
            json={
                "name": "质询教练",
                "template": "coach",
                "role": "反方教练",
                "instructions": "每轮只问一个问题。",
                "publish": True,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        agent = created.json()
        self.assertEqual(agent["published_version_number"], 1)
        self.assertEqual(agent["current_draft_version_id"], None)

        versions = self.client.get(f"/api/agents/{agent['agent_id']}/versions", headers=headers)
        self.assertEqual(versions.status_code, 200)
        self.assertEqual([(v["version_number"], v["status"]) for v in versions.json()], [(1, "published")])
        first_version = versions.json()[0]["version_id"]

        first_chat = self.client.post(
            "/api/conversations", headers=headers,
            json={"agent_id": agent["agent_id"], "subject": "law", "title": "v1 会话"},
        )
        self.assertEqual(first_chat.status_code, 200, first_chat.text)
        self.assertEqual(first_chat.json()["agent_version_id"], first_version)

        draft = self.client.patch(
            f"/api/agents/{agent['agent_id']}", headers=headers,
            json={
                "name": "质询教练升级版",
                "template": "coach",
                "role": "反方教练",
                "instructions": "先给证据，再问一个问题。",
                "expected_revision": agent["revision"],
                "publish": False,
            },
        )
        self.assertEqual(draft.status_code, 200, draft.text)
        draft_agent = draft.json()
        self.assertEqual(draft_agent["published_version_number"], 1)
        self.assertIsNotNone(draft_agent["current_draft_version_id"])

        second_chat = self.client.post(
            "/api/conversations", headers=headers,
            json={"agent_id": agent["agent_id"], "subject": "law", "title": "仍用 v1"},
        )
        self.assertEqual(second_chat.status_code, 200, second_chat.text)
        self.assertEqual(second_chat.json()["agent_version_id"], first_version)

        published = self.client.post(
            f"/api/agents/{agent['agent_id']}/publish", headers=headers,
            json={"version_id": draft_agent["current_draft_version_id"], "expected_revision": draft_agent["revision"]},
        )
        self.assertEqual(published.status_code, 200, published.text)
        self.assertEqual(published.json()["published_version_number"], 2)

        third_chat = self.client.post(
            "/api/conversations", headers=headers,
            json={"agent_id": agent["agent_id"], "subject": "law", "title": "使用 v2"},
        )
        self.assertEqual(third_chat.status_code, 200, third_chat.text)
        self.assertNotEqual(third_chat.json()["agent_version_id"], first_version)
        old_chat = self.client.get(
            f"/api/conversations/{first_chat.json()['conversation_id']}", headers=headers,
        ).json()
        self.assertEqual(old_chat["agent_version_id"], first_version)
        self.assertEqual(old_chat["agent_config"]["instructions"], "每轮只问一个问题。")
        # Exercise the actual prompt path, not just the saved metadata.
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("测试回答", "test-model")) as generate:
            response = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": old_chat["conversation_id"], "agent_id": agent["agent_id"],
                "messages": [{"role": "user", "content": "请开始质询。"}], "use_rag": False,
            })
        self.assertEqual(response.status_code, 200, response.text)
        prompt = generate.await_args.kwargs["messages"][0]["content"]
        self.assertIn("每轮只问一个问题。", prompt)
        self.assertNotIn("先给证据，再问一个问题。", prompt)

        current = published.json()
        direct = self.client.patch(f"/api/agents/{agent['agent_id']}", headers=headers, json={
            "name": "第三版", "instructions": "先明确法域。", "expected_revision": current["revision"], "publish": True,
        })
        self.assertEqual(direct.status_code, 200, direct.text)
        self.assertEqual(direct.json()["published_version_number"], 3)
        history = self.client.get(f"/api/agents/{agent['agent_id']}/versions", headers=headers).json()
        self.assertEqual([v["version_number"] for v in history], [3, 2, 1])
        self.assertEqual(history[-1]["spec"]["instructions"], "每轮只问一个问题。")
        # Database guards prevent published configuration from being overwritten.
        with sqlite3.connect(settings.conversation_db_path) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE agent_versions SET spec_json = '{}' WHERE version_id = ?", (first_version,))
        # Deleting an Agent cascades versions but retains conversation snapshots.
        deleted = self.client.delete(f"/api/agents/{agent['agent_id']}", headers=headers)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        retained = self.client.get(f"/api/conversations/{old_chat['conversation_id']}", headers=headers).json()
        self.assertIsNone(retained["agent_version_id"])
        self.assertEqual(retained["agent_config"]["version_number"], 1)

    def test_agent_version_diff_reports_field_values_and_direction(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('diff-owner')}"}
        fields = {
            "name": "初版", "description": "原简介", "template": "tutor", "role": "正方",
            "instructions": "原指令\n第二行", "response_style": "克制", "use_public_knowledge_default": False,
        }
        agent = self.client.post("/api/agents", headers=headers, json=fields).json()
        path = f"/api/agents/{agent['agent_id']}"
        first = agent["published_version_id"]
        new_fields = {
            "name": "新版", "description": "", "template": "coach", "role": "反方",
            "instructions": "新指令\n<反驳>", "response_style": "严谨", "use_public_knowledge_default": True,
        }
        updated = self.client.patch(path, headers=headers, json={
            **new_fields, "expected_revision": agent["revision"],
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        second = updated.json()["current_draft_version_id"]
        history = self.client.get(f"{path}/versions", headers=headers).json()
        response = self.client.get(f"{path}/versions/{second}/diff", headers=headers, params={"against": first})
        self.assertEqual(response.status_code, 200, response.text)
        difference = response.json()
        self.assertTrue(difference["changed"])
        self.assertEqual(difference["before_version_number"], 1)
        self.assertEqual(difference["after_version_number"], 2)
        self.assertEqual({item["field"] for item in difference["changes"]}, set(fields) - {"template"})
        for item in difference["changes"]:
            self.assertEqual(item["before"], fields[item["field"]])
            self.assertEqual(item["after"], new_fields[item["field"]])
            self.assertTrue(item["label"])
        self.assertIs(difference["changes"][-1]["before"], False)
        self.assertIs(difference["changes"][-1]["after"], True)
        reverse = self.client.get(f"{path}/versions/{first}/diff", headers=headers, params={"against": second}).json()
        self.assertEqual(reverse["changes"], [
            {**item, "before": item["after"], "after": item["before"]} for item in difference["changes"]
        ])
        same = self.client.get(f"{path}/versions/{first}/diff", headers=headers, params={"against": first}).json()
        self.assertFalse(same["changed"])
        self.assertEqual(same["changes"], [])
        self.assertEqual(self.client.get(f"{path}/versions", headers=headers).json(), history)

    def test_natural_language_builder_previews_without_persisting_then_saves_draft(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('builder-owner')}"}
        spec = {
            "schema_version": 1, "name": "民法反方质询官", "description": "围绕合同效力辩题训练反方质询。",
            "template": "quiz", "role": "民法辩论反方",
            "instructions": "每轮只提出一个与合同效力有关的质询。等待回应后指出论证漏洞。",
            "response_style": "简洁克制", "use_public_knowledge_default": False,
            "workflow": [],
        }
        output = {"spec": spec, "summary": "针对民法合同效力辩题的反方质询训练。",
                  "assumptions": ["未指定法域，先询问用户。"], "limitations": []}
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model"),
        ) as generated:
            response = self.client.post("/api/agents/build-preview", headers=headers, json={
                "prompt": "  帮我制作一个民法反方质询官，每轮只问一个问题。  "
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {**output, "spec": {**spec, "workspace": None}, "model_used": "test-model",
                                           "warnings": []})
        self.assertEqual(generated.await_args.kwargs["messages"][-1]["content"],
                         "帮我制作一个民法反方质询官，每轮只问一个问题。")
        self.assertIsNotNone(generated.await_args.kwargs["response_schema"])
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])
        saved = self.client.post("/api/agents", headers=headers, json={**spec, "publish": False})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertIsNone(saved.json()["published_version_id"])
        self.assertIsNotNone(saved.json()["current_draft_version_id"])
        version = self.client.get(
            f"/api/agents/{saved.json()['agent_id']}/versions/{saved.json()['current_draft_version_id']}",
            headers=headers,
        ).json()
        self.assertEqual(version["spec"], {**spec, "workspace": None})

    def test_builder_retries_invalid_model_output_and_rejects_extra_or_incomplete_configuration(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('builder-validation')}"}
        valid = {
            "spec": {"schema_version": 1, "name": "辩题研究助手", "description": "研究辩题", "template": "tutor",
                     "role": "资料研究员", "instructions": "区分事实与观点。", "response_style": "严谨",
                     "use_public_knowledge_default": False, "workflow": []},
            "summary": "辅助辩题研究。", "assumptions": [], "limitations": [],
        }
        incomplete = {**valid, "spec": {"name": "缺字段"}}
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   side_effect=[Completion(json.dumps(incomplete), "test-model"),
                                Completion(json.dumps(valid, ensure_ascii=False), "test-model")]) as generated:
            response = self.client.post("/api/agents/build-preview", headers=headers, json={"prompt": "研究法学辩题"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(generated.await_count, 2)
        self.assertEqual(response.json()["spec"]["name"], "辩题研究助手")
        invalid = {**valid, "spec": {**valid["spec"], "unsupported_tool": "send_email"}}
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   return_value=Completion(json.dumps(invalid), "test-model")) as generated:
            response = self.client.post("/api/agents/build-preview", headers=headers, json={"prompt": "研究法学辩题"})
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(generated.await_count, 3)
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])

    def test_refine_preview_reports_truncation_without_retrying(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('refine-truncated')}"}
        agent = self.client.post("/api/agents", headers=headers, json={"name": "辩词对比分析工作台"}).json()
        path = f"/api/agents/{agent['agent_id']}"
        versions = self.client.get(f"{path}/versions", headers=headers).json()
        cut = Completion('{"spec": {"name": "辩词对比分析工作台", "instructions": "用户将', "test-model",
                         finish_reason="length", prompt_tokens=3922, output_tokens=174, context_limit=4096)
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock, return_value=cut,
        ) as generated:
            response = self.client.post(f"{path}/refine-preview", headers=headers, json={
                "prompt": "继续增加一个“输入辩题”的功能", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"],
            })
        self.assertEqual(response.status_code, 502, response.text)
        detail = response.json()["detail"]
        self.assertTrue(detail.startswith("模型输出被截断"), detail)
        self.assertIn("OLLAMA_NUM_CTX=4096", detail)
        self.assertEqual(generated.await_count, 1)
        self.assertEqual(self.client.get(f"{path}/versions", headers=headers).json(), versions)

    def test_builder_requires_auth_and_valid_prompt_and_marks_mock_output(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('builder-auth')}"}
        self.assertEqual(self.client.post("/api/agents/build-preview", json={"prompt": "质询教练"}).status_code, 401)
        for prompt in ("", "  ", "x" * 4001):
            self.assertEqual(self.client.post("/api/agents/build-preview", headers=headers,
                                              json={"prompt": prompt}).status_code, 422)
        with patch.object(settings, "model_provider", "mock"):
            response = self.client.post("/api/agents/build-preview", headers=headers, json={"prompt": "质询教练"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["model_used"], "mock")
        self.assertIn("固定测试示例", response.json()["assumptions"][0])
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])

    def test_refine_preview_uses_selected_version_and_saves_new_draft(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('refine-owner')}"}
        agent = self.client.post("/api/agents", headers=headers, json={
            "name": "民法质询官", "template": "quiz", "role": "反方",
            "instructions": "只提出一个质询。", "response_style": "克制",
        }).json()
        path = f"/api/agents/{agent['agent_id']}"
        first = agent["published_version_id"]
        current = self.client.patch(path, headers=headers, json={
            "name": "民法质询官", "template": "quiz", "role": "反方",
            "instructions": "只提出一个质询。", "response_style": "克制并点评",
            "expected_revision": agent["revision"],
        }).json()
        draft = current["current_draft_version_id"]
        original = self.client.get(f"{path}/versions/{first}", headers=headers).json()
        next_spec = {**original["spec"], "instructions": "只提出一个质询，等待回答后指出论证漏洞。"}
        output = {"spec": next_spec, "summary": "增加回答后的点评步骤。",
                  "assumptions": [], "limitations": []}
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model"),
        ) as generated:
            response = self.client.post(f"{path}/refine-preview", headers=headers, json={
                "prompt": "等我回答后指出漏洞", "base_version_id": first,
                "expected_revision": current["revision"],
            })
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertEqual(preview["base_version_id"], first)
        self.assertEqual(preview["base_version_number"], 1)
        self.assertEqual(preview["agent_revision"], current["revision"])
        self.assertEqual(preview["changes"], [{
            "field": "instructions", "label": "专属指令",
            "before": original["spec"]["instructions"], "after": next_spec["instructions"],
        }])
        prompt = generated.await_args.kwargs["messages"][-1]["content"]
        self.assertIn("只提出一个质询。", prompt)
        self.assertIn("等我回答后指出漏洞", prompt)
        self.assertNotIn("克制并点评", prompt)
        self.assertEqual(self.client.get(path, headers=headers).json(), current)
        self.assertEqual(len(self.client.get(f"{path}/versions", headers=headers).json()), 2)
        saved = self.client.patch(path, headers=headers, json={
            **{field: next_spec[field] for field in (
                "name", "description", "template", "role", "instructions", "response_style",
                "use_public_knowledge_default",
            )},
            "expected_revision": current["revision"], "publish": False,
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotEqual(saved.json()["current_draft_version_id"], draft)
        self.assertEqual(saved.json()["published_version_id"], first)
        self.assertEqual(self.client.get(f"{path}/versions/{first}", headers=headers).json(), original)

    def test_refine_preview_rejects_foreign_versions_and_stale_revision(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('refine-user')}"}
        outsider = {"Authorization": f"Bearer {self.register_and_login('refine-outsider')}"}
        agent = self.client.post("/api/agents", headers=headers, json={"name": "本人 Agent"}).json()
        other = self.client.post("/api/agents", headers=headers, json={"name": "另一个 Agent"}).json()
        path = f"/api/agents/{agent['agent_id']}/refine-preview"
        body = {"prompt": "调整质询节奏", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"]}
        self.assertEqual(self.client.post(path, json=body).status_code, 401)
        self.assertEqual(self.client.post(path, headers=outsider, json=body).status_code, 404)
        self.assertEqual(self.client.post(path, headers=headers, json={**body, "prompt": " "}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=headers, json={
            **body, "base_version_id": other["published_version_id"],
        }).status_code, 404)
        self.assertEqual(self.client.post(path, headers=headers, json={
            **body, "expected_revision": agent["revision"] + 1,
        }).status_code, 409)
        self.assertEqual(self.client.get(f"/api/agents/{agent['agent_id']}", headers=headers).json(), agent)

    def test_refine_preview_detects_change_during_generation(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('refine-race')}"}
        agent = self.client.post("/api/agents", headers=headers, json={"name": "原版"}).json()
        path = f"/api/agents/{agent['agent_id']}"
        spec = {"schema_version": 1, "name": "修改版", "description": "", "template": "tutor",
                "role": "法学辩论教练", "instructions": "先问法域。", "response_style": "",
                "use_public_knowledge_default": False, "workflow": []}
        output = {"spec": spec, "summary": "调整了指令。", "assumptions": [], "limitations": []}

        async def generate_and_update(**kwargs):
            result = self.client.patch(path, headers=headers, json={
                "name": "并发编辑", "expected_revision": agent["revision"],
            })
            self.assertEqual(result.status_code, 200, result.text)
            return Completion(json.dumps(output, ensure_ascii=False), "test-model")

        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            side_effect=generate_and_update,
        ):
            response = self.client.post(f"{path}/refine-preview", headers=headers, json={
                "prompt": "先问法域", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"],
            })
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(len(self.client.get(f"{path}/versions", headers=headers).json()), 2)

    def test_refine_mock_preview_keeps_base_and_is_labeled(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('refine-mock')}"}
        agent = self.client.post("/api/agents", headers=headers, json={
            "name": "基础 Agent", "instructions": "保持原指令。",
        }).json()
        with patch.object(settings, "model_provider", "mock"):
            response = self.client.post(f"/api/agents/{agent['agent_id']}/refine-preview", headers=headers, json={
                "prompt": "增加反馈", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"],
            })
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertEqual(preview["model_used"], "mock")
        self.assertEqual(preview["spec"]["name"], "基础 Agent")
        self.assertIn("保持原指令。", preview["spec"]["instructions"])
        self.assertEqual(len(preview["changes"]), 1)
        self.assertEqual(self.client.get(f"/api/agents/{agent['agent_id']}", headers=headers).json(), agent)

    def test_legacy_workflow_is_versioned_but_does_not_guide_prompt(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('stage-owner')}"}
        other = {"Authorization": f"Bearer {self.register_and_login('stage-other')}"}
        stages = [
            {"title": "辩题澄清", "objective": "确认法域与争议焦点", "guidance": "先询问辩题，再等待回答。"},
            {"title": "质询", "objective": "检验对方论证链", "guidance": "每轮只问一个关键问题。"},
        ]
        agent = self.client.post("/api/agents", headers=headers, json={
            "name": "阶段辩体", "workflow": stages,
        }).json()
        path = f"/api/agents/{agent['agent_id']}"
        first = agent["published_version_id"]
        chat = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        cid = chat["conversation_id"]
        self.assertEqual(chat["agent_config"]["workflow"], stages)
        self.assertEqual(chat["current_stage_index"], 0)
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("好的", "test-model")) as generated:
            response = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": cid, "agent_id": agent["agent_id"], "use_rag": False,
                "messages": [{"role": "user", "content": "开始训练"}],
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("当前阶段：第 1 阶段「辩题澄清」", generated.await_args.kwargs["messages"][0]["content"])
        self.assertEqual(self.client.patch(f"/api/conversations/{cid}/stage", headers=other,
                                          json={"stage_index": 1}).status_code, 404)
        self.assertEqual(self.client.patch(f"/api/conversations/{cid}/stage", headers=headers,
                                          json={"stage_index": 2}).status_code, 422)
        switched = self.client.patch(f"/api/conversations/{cid}/stage", headers=headers,
                                     json={"stage_index": 1})
        self.assertEqual(switched.status_code, 200, switched.text)
        self.assertEqual(switched.json()["current_stage_index"], 1)
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("请回答", "test-model")) as generated:
            response = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": cid, "agent_id": agent["agent_id"], "use_rag": False,
                "messages": [{"role": "user", "content": "继续"}],
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("当前阶段：第 2 阶段「质询」", generated.await_args.kwargs["messages"][0]["content"])
        updated = self.client.patch(path, headers=headers, json={
            "name": "阶段辩体", "workflow": stages[:1],
            "expected_revision": agent["revision"], "publish": True,
        }).json()
        self.assertEqual(self.client.get(f"/api/conversations/{cid}", headers=headers).json()["agent_config"]["workflow"], stages)
        diff = self.client.get(f"{path}/versions/{updated['published_version_id']}/diff", headers=headers,
                               params={"against": first}).json()
        self.assertEqual(diff["changes"][0]["field"], "workflow")
        new_chat = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        self.assertEqual(new_chat["agent_config"]["workflow"], stages[:1])
        self.assertEqual(self.client.patch(f"/api/conversations/{new_chat['conversation_id']}/stage", headers=headers,
                                          json={"stage_index": 1}).status_code, 422)

    def test_agent_without_workflow_stays_editable(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('no-stage-owner')}"}
        created = self.client.post("/api/agents", headers=headers, json={"name": "自由工作台"})
        self.assertEqual(created.status_code, 200, created.text)
        agent = created.json()
        self.assertEqual(agent["workflow"], [])
        updated = self.client.patch(f"/api/agents/{agent['agent_id']}", headers=headers, json={
            "name": "自由工作台新版", "expected_revision": agent["revision"], "publish": True,
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["workflow"], [])
        conversation = self.client.post("/api/conversations", headers=headers,
                                        json={"agent_id": agent["agent_id"]})
        self.assertEqual(conversation.status_code, 200, conversation.text)
        self.assertEqual(conversation.json()["agent_config"]["workflow"], [])

    def test_workflow_validation_rejects_invalid_stage(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('stage-validation')}"}
        for workflow in ([{"title": "空目标", "objective": " ", "guidance": "提问"}],
                         [{"title": str(i), "objective": "目标", "guidance": "引导"} for i in range(7)]):
            response = self.client.post("/api/agents", headers=headers,
                                        json={"name": "无效", "workflow": workflow})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])

    def test_generated_workspace_preview_can_be_saved_versioned_and_restored(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('workspace-owner')}"}
        page = {
            "entry_html": "<main><h1>论证关系图</h1><button id='add'>添加节点</button></main>",
            "styles_css": "main{color:#123}",
            "script_js": "document.querySelector('#add').onclick=()=>document.body.append('示例节点')",
            "data_fields": [{"key": "debate_topic", "label": "辩题", "kind": "text"}],
            "required_capabilities": ["保存关系图"],
            "actions": [],
        }
        spec = {
            "schema_version": 2, "name": "关系图辩体", "description": "梳理论证结构",
            "template": "tutor", "role": "辩论教练", "instructions": "区分事实与主张。",
            "response_style": "简洁", "use_public_knowledge_default": False,
            "workflow": [], "workspace": page,
        }
        output = {"spec": spec, "summary": "可试用论证关系图页面。", "assumptions": [],
                  "limitations": ["保存关系图尚未接入，当前页面只用于隔离预览。"]}
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model"),
        ):
            preview = self.client.post("/api/agents/build-preview", headers=headers,
                                       json={"prompt": "做一个论证关系图页面"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["spec"], spec)
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])
        saved = self.client.post("/api/agents", headers=headers, json={**spec, "publish": False})
        self.assertEqual(saved.status_code, 200, saved.text)
        agent = saved.json()
        path = f"/api/agents/{agent['agent_id']}"
        self.assertEqual(agent["workspace"], page)
        self.assertEqual(self.client.post("/api/conversations", headers=headers,
                                          json={"agent_id": agent["agent_id"]}).status_code, 409)
        published = self.client.post(f"{path}/publish", headers=headers, json={
            "version_id": agent["current_draft_version_id"], "expected_revision": agent["revision"],
        }).json()
        first = published["published_version_id"]
        old_chat = self.client.post("/api/conversations", headers=headers,
                                    json={"agent_id": agent["agent_id"]}).json()
        self.assertEqual(old_chat["agent_config"]["workspace"], page)
        newer_page = {**page, "entry_html": "<main><h1>新版关系图</h1></main>"}
        updated = self.client.patch(path, headers=headers, json={
            **spec, "workspace": newer_page, "expected_revision": published["revision"], "publish": True,
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        second = updated.json()["published_version_id"]
        difference = self.client.get(f"{path}/versions/{second}/diff", headers=headers,
                                     params={"against": first}).json()
        self.assertEqual([change["field"] for change in difference["changes"]], ["workspace"])
        self.assertEqual(self.client.get(f"/api/conversations/{old_chat['conversation_id']}",
                                         headers=headers).json()["agent_config"]["workspace"], page)
        new_chat = self.client.post("/api/conversations", headers=headers,
                                    json={"agent_id": agent["agent_id"]}).json()
        self.assertEqual(new_chat["agent_config"]["workspace"], newer_page)
        restored = self.client.post(f"{path}/versions/{first}/restore", headers=headers, json={
            "expected_revision": updated.json()["revision"], "publish": True,
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["workspace"], page)
        self.assertEqual(self.client.get(f"{path}/versions/{second}", headers=headers).json()["spec"]["workspace"], newer_page)

    def test_workspace_contract_rejects_invalid_and_oversized_pages(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('workspace-validation')}"}
        base = {"entry_html": "<h1>预览</h1>", "styles_css": "", "script_js": "",
                "data_fields": [], "required_capabilities": []}
        for page in (
            {**base, "entry_html": " "},
            {**base, "entry_html": "x" * 24001},
            {**base, "data_fields": [{"key": "bad key", "label": "名称", "kind": "text"}]},
            {**base, "data_fields": [{"key": "same", "label": "甲", "kind": "text"},
                                      {"key": "same", "label": "乙", "kind": "text"}]},
            {**base, "required_capabilities": ["保存", "保存"]},
        ):
            response = self.client.post("/api/agents", headers=headers,
                                        json={"name": "无效页面", "workspace": page})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])

    def test_workspace_actions_save_generate_retrieve_and_enforce_scope(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('workspace-runner')}"}
        outsider = {"Authorization": f"Bearer {self.register_and_login('workspace-stranger')}"}
        page = {
            "entry_html": "<button id='save'>保存</button>",
            "data_fields": [{"key": "title", "label": "标题", "kind": "text"}],
            "actions": [
                {"id": "save", "label": "保存", "kind": "save_record"},
                {"id": "list", "label": "列表", "kind": "list_records"},
                {"id": "delete", "label": "删除", "kind": "delete_record"},
                {"id": "search", "label": "检索", "kind": "retrieve_knowledge"},
                {"id": "write", "label": "生成", "kind": "generate_text"},
                {"id": "export", "label": "导出", "kind": "export_text"},
            ],
        }
        agent = self.client.post("/api/agents", headers=headers,
                                 json={"name": "工具辩体", "workspace": page}).json()
        first = self.client.post("/api/conversations", headers=headers,
                                 json={"agent_id": agent["agent_id"]}).json()
        second = self.client.post("/api/conversations", headers=headers,
                                  json={"agent_id": agent["agent_id"]}).json()
        endpoint = f"/api/conversations/{first['conversation_id']}/workspace/actions"
        other_endpoint = f"/api/conversations/{second['conversation_id']}/workspace/actions"
        def run(action_id, payload=None, url=endpoint, auth=headers):
            return self.client.post(url, headers=auth,
                                    json={"action_id": action_id, "payload": payload or {}})
        self.assertEqual(run("save", {"data": {"unknown": "x"}}).status_code, 422)
        self.assertEqual(run("save", {"data": {"title": "x" * 12001}}).status_code, 422)
        saved = run("save", {"data": {"title": "初稿"}})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["result"]["preview"], False)
        self.assertEqual(saved.json()["result"]["mode"], "live")
        record_id = saved.json()["result"]["record"]["record_id"]
        self.assertEqual(len(run("list").json()["result"]["records"]), 1)
        self.assertEqual(run("list", url=other_endpoint).json()["result"]["records"], [])
        self.assertEqual(run("list", auth=outsider).status_code, 404)
        self.assertEqual(run("hidden").status_code, 403)
        self.assertEqual(run("save", {"record_id": record_id, "data": {"title": "修改稿"}}).json()["result"]["record"]["data"]["title"], "修改稿")
        self.assertEqual(run("search", {"query": "不存在的专属案例"}).json()["result"]["evidence"], [])
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("生成的辩论稿", "test-model")) as generated:
            response = run("write", {"prompt": "写立论稿", "context": "正方", "use_rag": False})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["result"]["text"], "生成的辩论稿")
        self.assertEqual(response.json()["result"]["preview"], False)
        self.assertIn("正方", generated.await_args.kwargs["messages"][-1]["content"])
        with patch.object(main_module, "generate", new_callable=AsyncMock, side_effect=ValueError("upstream failure")):
            unavailable = run("write", {"prompt": "写立论稿", "use_rag": False})
        self.assertEqual(unavailable.status_code, 502)
        self.assertNotIn("upstream failure", unavailable.text)
        self.assertEqual(run("export", {"filename": "draft.md", "content": "内容"}).json()["result"]["filename"], "draft.md")
        self.assertEqual(run("delete", {"record_id": record_id}).status_code, 200)
        self.assertEqual(run("list").json()["result"]["records"], [])

    def test_workspace_live_results_are_labeled_and_chat_errors_are_safe(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('stage4-live-results')}"}
        page = {
            "entry_html": "<main>工作台</main>",
            "data_fields": [{"key": "title", "label": "标题", "kind": "text"}],
            "actions": [{"id": "save", "label": "保存", "kind": "save_record"}],
        }
        agent = self.client.post("/api/agents", headers=headers, json={"name": "状态工作台", "workspace": page}).json()
        chat = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        result = self.client.post(f"/api/conversations/{chat['conversation_id']}/workspace/actions", headers=headers,
                                  json={"action_id": "save", "payload": {"data": {"title": "测试"}}})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["result"]["preview"], False)
        self.assertEqual(result.json()["result"]["mode"], "live")

        with patch.object(main_module, "generate", new_callable=AsyncMock, side_effect=ValueError("private upstream detail")):
            failed = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": chat["conversation_id"], "agent_id": agent["agent_id"],
                "messages": [{"role": "user", "content": "请生成对比分析"}], "use_rag": False,
            })
        self.assertEqual(failed.status_code, 502, failed.text)
        self.assertIn("稍后重试", failed.json()["detail"])
        self.assertNotIn("private upstream detail", failed.text)
        self.assertEqual(self.client.get(f"/api/conversations/{chat['conversation_id']}",
                                         headers=headers).json()["messages"], [])
        with patch.object(main_module, "generate", new_callable=AsyncMock,
                          return_value=("分析完成", "test-model")) as generated:
            retried = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": chat["conversation_id"], "agent_id": agent["agent_id"],
                "messages": [{"role": "user", "content": "请生成对比分析"}], "use_rag": False,
            })
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(len(self.client.get(f"/api/conversations/{chat['conversation_id']}",
                                             headers=headers).json()["messages"]), 2)
        self.assertEqual(sum(message["role"] == "user" for message in generated.await_args.kwargs["messages"]), 1)

    def test_debate_compare_example_actions_keep_conversation_scope(self) -> None:
        example_path = BACKEND_PATH.parent / "frontend" / "examples" / "debate-compare.json"
        example = json.loads(example_path.read_text(encoding="utf-8"))
        owner = {"Authorization": f"Bearer {self.register_and_login('debate-example-owner')}"}
        outsider = {"Authorization": f"Bearer {self.register_and_login('debate-example-outsider')}"}
        agent_response = self.client.post("/api/agents", headers=owner, json=example)
        self.assertEqual(agent_response.status_code, 200, agent_response.text)
        agent_id = agent_response.json()["agent_id"]
        first = self.client.post("/api/conversations", headers=owner, json={"agent_id": agent_id}).json()
        second = self.client.post("/api/conversations", headers=owner, json={"agent_id": agent_id}).json()
        path = f"/api/conversations/{first['conversation_id']}/workspace/actions"
        second_path = f"/api/conversations/{second['conversation_id']}/workspace/actions"

        def run(action_id, payload=None, url=path, auth=owner):
            return self.client.post(url, headers=auth,
                                    json={"action_id": action_id, "payload": payload or {}})

        with patch.object(main_module, "generate", new_callable=AsyncMock,
                          return_value=("双方主张、依据、漏洞、追问和待核实事项", "test-model")) as generated:
            analyzed = run("analyze", {"prompt": "分析双方", "context": "辩题：样例；正方：甲；反方：乙", "use_rag": False})
        self.assertEqual(analyzed.status_code, 200, analyzed.text)
        self.assertFalse(analyzed.json()["result"]["preview"])
        self.assertIn("正方：甲；反方：乙", generated.await_args.kwargs["messages"][-1]["content"])
        self.assertEqual(run("search", {"query": "样例", "top_k": 3}).status_code, 200)
        draft = {"topic": "样例", "pro": "甲", "con": "乙", "analysis": "人工修订稿"}
        saved = run("save", {"data": draft})
        self.assertEqual(saved.status_code, 200, saved.text)
        record_id = saved.json()["result"]["record"]["record_id"]
        self.assertEqual(run("list").json()["result"]["records"][0]["data"], draft)
        self.assertEqual(run("list", url=second_path).json()["result"]["records"], [])
        self.assertEqual(run("save", {"record_id": record_id, "data": draft}, url=second_path).status_code, 404)
        self.assertEqual(run("list", auth=outsider).status_code, 404)
        self.assertEqual(run("search", {"query": "样例"}, auth=outsider).status_code, 404)
        self.assertEqual(run("analyze", {"prompt": "样例"}, auth=outsider).status_code, 404)
        self.assertEqual(run("export", {"content": "# 样例\n人工修订稿", "filename": "样例.md"}).json()["result"]["content"], "# 样例\n人工修订稿")
        self.assertEqual(run("export", {"content": "secret"}, auth=outsider).status_code, 404)

    def test_completed_chat_exchange_is_atomic(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('chat-atomic-owner')}"}
        chat = self.client.post("/api/conversations", headers=headers, json={}).json()
        conversation_id = chat["conversation_id"]
        with self.assertRaises(ValueError):
            add_chat_exchange(settings.conversation_db_path, conversation_id, "different-owner",
                              "提问", "回答", [], "test-model")
        self.assertEqual(self.client.get(f"/api/conversations/{conversation_id}",
                                         headers=headers).json()["messages"], [])
        with self.assertRaises(TypeError):
            add_chat_exchange(settings.conversation_db_path, conversation_id, "chat-atomic-owner",
                              "提问", "回答", {"not": {1, 2}}, "test-model")
        self.assertEqual(self.client.get(f"/api/conversations/{conversation_id}",
                                         headers=headers).json()["messages"], [])

    def test_builder_generates_and_refines_workspace_actions_without_saving_preview(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('workspace-builder')}"}
        page = {
            "entry_html": "<button id='save'>保存</button>", "styles_css": "", "script_js": "document.querySelector('#save').onclick=async()=>await window.agentAction('save',{data:{title:'草稿'}})",
            "data_fields": [{"key": "title", "label": "标题", "kind": "text"}],
            "required_capabilities": [],
            "actions": [{"id": "save", "label": "保存", "kind": "save_record"}],
        }
        spec = {"schema_version": 2, "name": "立论稿助手", "description": "", "template": "tutor",
                "role": "教练", "instructions": "", "response_style": "", "use_public_knowledge_default": False,
                "workflow": [], "workspace": page}
        output = {"spec": spec, "summary": "可保存立论稿", "assumptions": [], "limitations": []}
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model"),
        ):
            preview = self.client.post("/api/agents/build-preview", headers=headers,
                                       json={"prompt": "做一个能保存立论稿的页面"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["spec"]["workspace"]["actions"], page["actions"])
        self.assertEqual(self.client.get("/api/agents", headers=headers).json(), [])
        # Older responses may omit actions for pages with only local interactions.
        local_page = {**{key: value for key, value in page.items() if key != "actions"},
                      "script_js": "document.querySelector('#save').onclick=()=>alert('仅本地')"}
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps({**output, "spec": {**spec, "workspace": local_page}}), "test-model"),
        ) as generated:
            missing_actions = self.client.post("/api/agents/build-preview", headers=headers,
                                               json={"prompt": "做一个能保存立论稿的页面"})
        self.assertEqual(missing_actions.status_code, 200)
        self.assertEqual(missing_actions.json()["spec"]["workspace"]["actions"], [])
        self.assertEqual(generated.await_count, 1)
        # A script calling an action it never declared would fail at run time.
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps({**output, "spec": {**spec, "workspace": {key: value for key, value in page.items() if key != "actions"}}}), "test-model"),
        ) as generated:
            undeclared = self.client.post("/api/agents/build-preview", headers=headers,
                                          json={"prompt": "做一个能保存立论稿的页面"})
        self.assertEqual(undeclared.status_code, 502)
        self.assertIn("未声明的操作：save", undeclared.json()["detail"])
        self.assertEqual(generated.await_count, 3)
        agent = self.client.post("/api/agents", headers=headers, json=spec).json()
        refined = {**spec, "workspace": {**page, "actions": [*page["actions"],
                   {"id": "list", "label": "查看", "kind": "list_records"}]}}
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps({**output, "spec": refined}), "test-model"),
        ):
            response = self.client.post(f"/api/agents/{agent['agent_id']}/refine-preview", headers=headers,
                                        json={"prompt": "增加查看记录", "base_version_id": agent["published_version_id"],
                                              "expected_revision": agent["revision"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["changes"][0]["field"], "workspace")
        warnings = response.json()["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("（list）", warnings[0])
        self.assertEqual(self.client.get(f"/api/agents/{agent['agent_id']}", headers=headers).json(), agent)

    def test_patch_preview_applies_file_change_without_persisting(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('patch-owner')}"}
        page = {
            "files": [
                {"path": "index.html", "content": "<main><h1>辩词</h1></main>"},
                {"path": "styles.css", "content": "main{color:red}"},
                {"path": "script.js", "content": ""},
            ],
            "data_fields": [], "required_capabilities": [], "capabilities": [],
        }
        agent = self.client.post("/api/agents", headers=headers,
                                 json={"name": "Patch 辩体", "workspace": page}).json()
        output = {
            "patch": {"changes": [{
                "file": "index.html", "operation": "insert_after", "anchor": "<h1>辩词</h1>",
                "content": "<input id='topic' placeholder='输入辩题'>",
            }]},
            "summary": "增加辩题输入框", "assumptions": [], "limitations": [],
        }
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model"),
        ):
            response = self.client.post(
                f"/api/agents/{agent['agent_id']}/patch-preview", headers=headers,
                json={"prompt": "增加输入辩题", "base_version_id": agent["published_version_id"],
                      "expected_revision": agent["revision"]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("输入辩题", body["spec"]["workspace"]["files"][0]["content"])
        self.assertEqual(body["file_changes"][0]["operation"], "insert_after")
        self.assertEqual(self.client.get(f"/api/agents/{agent['agent_id']}", headers=headers).json(), agent)

    def test_patch_preview_mock_is_explicitly_unavailable(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('patch-legacy')}"}
        agent = self.client.post("/api/agents", headers=headers,
                                 json={"name": "旧页面", "workspace": {"entry_html": "<h1>旧</h1>"}}).json()
        with patch.object(settings, "model_provider", "mock"):
            response = self.client.post(
                f"/api/agents/{agent['agent_id']}/patch-preview", headers=headers,
                json={"prompt": "修改", "base_version_id": agent["published_version_id"],
                      "expected_revision": agent["revision"]},
            )
        self.assertEqual(response.status_code, 502, response.text)
        self.assertIn("Mock 模式", response.json()["detail"])

    def test_patch_preview_enforces_owner_version_and_revision(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('patch-boundary-owner')}"}
        outsider = {"Authorization": f"Bearer {self.register_and_login('patch-boundary-outsider')}"}
        agent = self.client.post("/api/agents", headers=headers, json={
            "name": "Patch 边界", "workspace": {"entry_html": "<main>页面</main>"},
        }).json()
        other = self.client.post("/api/agents", headers=headers, json={"name": "另一个 Agent"}).json()
        body = {"prompt": "增加标题", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"]}
        path = f"/api/agents/{agent['agent_id']}/patch-preview"
        self.assertEqual(self.client.post(path, json=body).status_code, 401)
        self.assertEqual(self.client.post(path, headers=outsider, json=body).status_code, 404)
        self.assertEqual(self.client.post(path, headers=headers, json={**body, "prompt": " "}).status_code, 422)
        self.assertEqual(self.client.post(path, headers=headers, json={
            **body, "base_version_id": other["published_version_id"],
        }).status_code, 404)
        self.assertEqual(self.client.post(path, headers=headers, json={
            **body, "expected_revision": agent["revision"] + 1,
        }).status_code, 409)

    def test_patch_preview_detects_change_during_generation(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('patch-race')}"}
        agent = self.client.post("/api/agents", headers=headers, json={
            "name": "Patch 并发", "workspace": {"entry_html": "<main>页面</main>"},
        }).json()
        path = f"/api/agents/{agent['agent_id']}"
        output = {"patch": {"changes": [{"file": "index.html", "operation": "append", "content": "<p>新</p>"}]},
                  "summary": "增加内容", "assumptions": [], "limitations": []}

        async def generate_and_update(**kwargs):
            result = self.client.patch(path, headers=headers, json={
                "name": "Patch 并发后", "expected_revision": agent["revision"],
            })
            self.assertEqual(result.status_code, 200, result.text)
            return Completion(json.dumps(output, ensure_ascii=False), "test-model")

        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock, side_effect=generate_and_update,
        ):
            response = self.client.post(f"{path}/patch-preview", headers=headers, json={
                "prompt": "增加内容", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"],
            })
        self.assertEqual(response.status_code, 409, response.text)

    def test_patch_preview_can_be_saved_published_and_used_by_new_sessions(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('patch-version-owner')}"}
        page = {
            "files": [
                {"path": "index.html", "content": "<main><h1>正反方辩词</h1><textarea id='pro'></textarea><textarea id='con'></textarea></main>"},
                {"path": "styles.css", "content": "main{display:grid;grid-template-columns:1fr 1fr}"},
                {"path": "script.js", "content": ""},
            ],
            "data_fields": [], "required_capabilities": [], "capabilities": [],
        }
        agent = self.client.post("/api/agents", headers=headers,
                                 json={"name": "双栏辩词", "workspace": page}).json()
        path = f"/api/agents/{agent['agent_id']}"
        old_chat = self.client.post("/api/conversations", headers=headers,
                                    json={"agent_id": agent["agent_id"]}).json()
        output = {
            "patch": {"changes": [{
                "file": "index.html", "operation": "insert_after", "anchor": "<h1>正反方辩词</h1>",
                "content": "<input id='topic' placeholder='输入辩题'>",
            }]},
            "summary": "增加辩题输入框", "assumptions": [], "limitations": [],
        }
        with patch.object(settings, "model_provider", "ollama"), patch(
            "app.agent_builder.complete", new_callable=AsyncMock,
            return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model"),
        ):
            preview = self.client.post(f"{path}/patch-preview", headers=headers, json={
                "prompt": "增加输入辩题", "base_version_id": agent["published_version_id"],
                "expected_revision": agent["revision"],
            })
        self.assertEqual(preview.status_code, 200, preview.text)
        preview_spec = preview.json()["spec"]
        self.assertIn("输入辩题", preview_spec["workspace"]["files"][0]["content"])
        self.assertEqual(self.client.get(f"{path}/versions", headers=headers).json()[0]["version_number"], 1)

        save_payload = {key: preview_spec[key] for key in (
            "name", "description", "template", "role", "instructions", "response_style",
            "use_public_knowledge_default", "workflow", "workspace",
        )}
        draft = self.client.patch(path, headers=headers, json={
            **save_payload, "expected_revision": agent["revision"], "publish": False,
        })
        self.assertEqual(draft.status_code, 200, draft.text)
        draft_agent = draft.json()
        self.assertEqual(self.client.get(f"{path}/versions", headers=headers).json()[0]["version_number"], 2)
        self.assertEqual(self.client.get(f"/api/conversations/{old_chat['conversation_id']}", headers=headers).json()["agent_config"]["workspace"], page)

        published = self.client.post(f"{path}/publish", headers=headers, json={
            "version_id": draft_agent["current_draft_version_id"],
            "expected_revision": draft_agent["revision"],
        })
        self.assertEqual(published.status_code, 200, published.text)
        current = published.json()
        self.assertEqual(current["published_version_number"], 2)
        new_chat = self.client.post("/api/conversations", headers=headers,
                                    json={"agent_id": agent["agent_id"]})
        self.assertEqual(new_chat.status_code, 200, new_chat.text)
        self.assertIn("输入辩题", new_chat.json()["agent_config"]["workspace"]["files"][0]["content"])
        self.assertEqual(self.client.get(f"/api/conversations/{old_chat['conversation_id']}", headers=headers).json()["agent_version_id"], agent["published_version_id"])
        diff = self.client.get(f"{path}/versions/{current['published_version_id']}/diff", headers=headers,
                               params={"against": agent["published_version_id"]})
        self.assertEqual(diff.status_code, 200, diff.text)
        self.assertEqual([item["field"] for item in diff.json()["changes"]], ["workspace"])

    def test_restore_preserves_history_and_old_conversation_prompts(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('restore-owner')}"}
        fields = {"name": "初版辩体", "role": "正方", "instructions": "只讨论合同效力。"}
        agent = self.client.post("/api/agents", headers=headers, json=fields).json()
        path = f"/api/agents/{agent['agent_id']}"
        first = agent["published_version_id"]
        chat1 = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        updated = self.client.patch(path, headers=headers, json={
            **fields, "instructions": "只讨论侵权责任。", "expected_revision": agent["revision"], "publish": True,
        }).json()
        second = updated["published_version_id"]
        chat2 = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        current = self.client.patch(path, headers=headers, json={
            **fields, "instructions": "只讨论举证责任。", "expected_revision": updated["revision"],
        }).json()
        third = current["current_draft_version_id"]
        original_history = self.client.get(f"{path}/versions", headers=headers).json()

        restored = self.client.post(f"{path}/versions/{first}/restore", headers=headers, json={
            "expected_revision": current["revision"],
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        draft = restored.json()
        self.assertEqual(draft["revision"], current["revision"] + 1)
        self.assertEqual(draft["published_version_id"], second)
        self.assertNotEqual(draft["current_draft_version_id"], first)
        draft_version = self.client.get(f"{path}/versions/{draft['current_draft_version_id']}", headers=headers).json()
        self.assertEqual(draft_version["version_number"], 4)
        self.assertEqual(draft_version["spec"], original_history[-1]["spec"])
        self.assertEqual(draft_version["status"], "draft")
        same = self.client.get(f"{path}/versions/{draft_version['version_id']}/diff", headers=headers, params={"against": first}).json()
        self.assertFalse(same["changed"])
        interim_chat = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        self.assertEqual(interim_chat["agent_version_id"], second)

        # A superseded draft can also be copied and published as a new version.
        restored = self.client.post(f"{path}/versions/{third}/restore", headers=headers, json={
            "expected_revision": draft["revision"], "publish": True,
        })
        self.assertEqual(restored.status_code, 200, restored.text)
        published = restored.json()
        self.assertEqual(published["revision"], draft["revision"] + 1)
        self.assertEqual(published["published_version_number"], 5)
        self.assertIsNone(published["current_draft_version_id"])
        self.assertNotEqual(published["published_version_id"], third)
        history = self.client.get(f"{path}/versions", headers=headers).json()
        self.assertEqual(history[2:], original_history)
        self.assertEqual(history[1], draft_version)
        self.assertEqual(history[0]["spec"], original_history[0]["spec"])
        new_chat = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        self.assertEqual(new_chat["agent_version_id"], published["published_version_id"])
        self.assertEqual(new_chat["agent_config"]["instructions"], "只讨论举证责任。")
        for chat in (chat1, chat2):
            retained = self.client.get(f"/api/conversations/{chat['conversation_id']}", headers=headers).json()
            self.assertEqual(retained["agent_version_id"], chat["agent_version_id"])
            self.assertEqual(retained["agent_config"], chat["agent_config"])
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("测试回答", "test-model")) as generate:
            response = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": chat2["conversation_id"], "agent_id": agent["agent_id"],
                "messages": [{"role": "user", "content": "继续辩论。"}], "use_rag": False,
            })
        self.assertEqual(response.status_code, 200, response.text)
        prompt = generate.await_args.kwargs["messages"][0]["content"]
        self.assertIn("只讨论侵权责任。", prompt)
        self.assertNotIn("只讨论举证责任。", prompt)

    def test_version_operations_reject_foreign_missing_and_stale_versions(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('version-owner')}"}
        other = {"Authorization": f"Bearer {self.register_and_login('version-outsider')}"}
        agent = self.client.post("/api/agents", headers=headers, json={"name": "本人的辩体"}).json()
        sibling = self.client.post("/api/agents", headers=headers, json={"name": "另一个辩体"}).json()
        foreign = self.client.post("/api/agents", headers=other, json={"name": "他人的辩体"}).json()
        path = f"/api/agents/{agent['agent_id']}"
        first = agent["published_version_id"]
        body = {"expected_revision": agent["revision"]}
        history = self.client.get(f"{path}/versions", headers=headers).json()
        for version_id in (sibling["published_version_id"], foreign["published_version_id"], "missing-version"):
            for after, before in ((first, version_id), (version_id, first)):
                response = self.client.get(f"{path}/versions/{after}/diff", headers=headers, params={"against": before})
                self.assertEqual(response.status_code, 404, response.text)
            response = self.client.post(f"{path}/versions/{version_id}/restore", headers=headers, json=body)
            self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(self.client.get(f"{path}/versions/{first}/diff", headers=other, params={"against": first}).status_code, 404)
        self.assertEqual(self.client.post(f"{path}/versions/{first}/restore", headers=other, json=body).status_code, 404)
        self.assertEqual(self.client.get(f"{path}/versions/{first}/diff", params={"against": first}).status_code, 401)
        self.assertEqual(self.client.post(f"{path}/versions/{first}/restore", json=body).status_code, 401)
        self.assertEqual(self.client.post(f"{path}/versions/{first}/restore", headers=headers, json={}).status_code, 422)
        self.assertEqual(self.client.get(f"{path}/versions", headers=headers).json(), history)
        self.assertEqual(self.client.get(path, headers=headers).json(), agent)

        # A successful restore invalidates older editor revisions; failed retries do not append versions.
        restored = self.client.post(f"{path}/versions/{first}/restore", headers=headers, json=body)
        self.assertEqual(restored.status_code, 200, restored.text)
        for publish in (False, True):
            stale = self.client.post(f"{path}/versions/{first}/restore", headers=headers, json={**body, "publish": publish})
            self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(len(self.client.get(f"{path}/versions", headers=headers).json()), 2)
        self.assertEqual(self.client.get(path, headers=headers).json(), restored.json())

    def test_edit_from_history_appends_configuration_without_changing_source(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('historical-editor')}"}
        agent = self.client.post("/api/agents", headers=headers, json={
            "name": "原始版", "instructions": "按法条逐一提问。", "publish": False,
        }).json()
        path = f"/api/agents/{agent['agent_id']}"
        first = agent["current_draft_version_id"]
        current = self.client.patch(path, headers=headers, json={
            "name": "新草稿", "instructions": "自由质询。", "expected_revision": agent["revision"],
        }).json()
        source = self.client.get(f"{path}/versions/{first}", headers=headers).json()
        # Loading a historical version for editing must not change the draft head.
        self.assertEqual(self.client.get(path, headers=headers).json(), current)
        fields = {key: value for key, value in source["spec"].items() if key != "schema_version"}
        edited = self.client.patch(path, headers=headers, json={
            **fields, "name": "基于原版改进", "expected_revision": current["revision"], "publish": True,
        })
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["published_version_number"], 3)
        self.assertEqual(edited.json()["instructions"], "按法条逐一提问。")
        self.assertEqual(self.client.get(f"{path}/versions/{first}", headers=headers).json(), source)
        self.assertEqual(len(self.client.get(f"{path}/versions", headers=headers).json()), 3)

    def test_concurrent_restores_only_create_one_new_version(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        headers = {"Authorization": f"Bearer {self.register_and_login('concurrent-restorer')}"}
        agent = self.client.post("/api/agents", headers=headers, json={"name": "并发恢复"}).json()
        path = f"/api/agents/{agent['agent_id']}"

        def restore(publish):
            return self.client.post(f"{path}/versions/{agent['published_version_id']}/restore", headers=headers, json={
                "expected_revision": agent["revision"], "publish": publish,
            }).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(restore, (False, True)))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(len(self.client.get(f"{path}/versions", headers=headers).json()), 2)

    def test_agent_drafts_reject_stale_edits_and_cross_account_access(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('draft-owner')}"}
        other = {"Authorization": f"Bearer {self.register_and_login('draft-other')}"}
        fields = {"name": "草稿辩手", "role": "反方", "instructions": "只质询一次。"}
        response = self.client.post("/api/agents", headers=headers, json={**fields, "publish": False})
        self.assertEqual(response.status_code, 200, response.text)
        agent = response.json()
        agent_id = agent["agent_id"]
        first_draft = agent["current_draft_version_id"]
        self.assertIsNone(agent["published_version_id"])
        self.assertEqual(self.client.post("/api/conversations", headers=headers, json={"agent_id": agent_id}).status_code, 409)
        # Copies of an unpublished Agent must also remain unpublished.
        copied = self.client.post(f"/api/agents/{agent_id}/copy", headers=headers, json={"name": "草稿副本"})
        self.assertEqual(copied.status_code, 200, copied.text)
        self.assertIsNone(copied.json()["published_version_id"])

        changed = self.client.patch(f"/api/agents/{agent_id}", headers=headers, json={
            **fields, "instructions": "每次先引用资料。", "expected_revision": agent["revision"],
        })
        self.assertEqual(changed.status_code, 200, changed.text)
        current = changed.json()
        stale = self.client.patch(f"/api/agents/{agent_id}", headers=headers, json={
            **fields, "expected_revision": agent["revision"], "publish": True,
        })
        self.assertEqual(stale.status_code, 409, stale.text)
        old_publish = self.client.post(f"/api/agents/{agent_id}/publish", headers=headers, json={
            "version_id": first_draft, "expected_revision": current["revision"],
        })
        self.assertEqual(old_publish.status_code, 409)
        publish_body = {"version_id": current["current_draft_version_id"], "expected_revision": current["revision"]}
        for method, path, kwargs in (
            ("get", f"/api/agents/{agent_id}/versions", {}),
            ("get", f"/api/agents/{agent_id}/versions/{first_draft}", {}),
            ("post", f"/api/agents/{agent_id}/publish", {"json": publish_body}),
            ("patch", f"/api/agents/{agent_id}", {"json": {**fields, "expected_revision": current["revision"]}}),
        ):
            self.assertEqual(getattr(self.client, method)(path, headers=other, **kwargs).status_code, 404)
        history = self.client.get(f"/api/agents/{agent_id}/versions", headers=headers).json()
        self.assertEqual(len(history), 2)  # Conflicts created no stray revisions.
        self.assertEqual(history[-1]["spec"]["instructions"], "只质询一次。")
        published = self.client.post(f"/api/agents/{agent_id}/publish", headers=headers, json=publish_body)
        self.assertEqual(published.status_code, 200, published.text)
        self.assertEqual(published.json()["published_version_number"], 2)
        invalid = self.client.patch(f"/api/agents/{agent_id}", headers=headers, json={
            **fields, "name": "   ", "expected_revision": published.json()["revision"],
        })
        self.assertEqual(invalid.status_code, 422)


if __name__ == "__main__":
    unittest.main()
