from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import AsyncMock, patch

from test_api_security import ApiTestBase, main_module, settings

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "law_knowledge"


class StageFiveApiTests(ApiTestBase):
    def test_health_identifies_mock_as_mock(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('health-model-user')}"}
        with patch.object(settings, "model_provider", "mock"):
            response = self.client.get("/api/health", headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["provider"], "mock")
        self.assertEqual(response.json()["model"], "mock")

    def test_oversized_upload_is_rejected_before_saving(self) -> None:
        original_limit = settings.max_upload_mb
        settings.max_upload_mb = 1
        try:
            response = self.client.post(
                "/api/auth/login",
                json={"username": settings.auth_username, "password": settings.auth_password, "subject": "law"},
            )
            self.assertEqual(response.status_code, 200, response.text)
            headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
            uploaded = self.client.post(
                "/api/knowledge/upload",
                headers=headers,
                files={"file": ("large.txt", b"A" * (1024 * 1024 + 1), "text/plain")},
            )
            self.assertEqual(uploaded.status_code, 400, uploaded.text)
            self.assertFalse((settings.knowledge_dir / "large.txt").exists())
        finally:
            settings.max_upload_mb = original_limit

    def test_fixed_evidence_is_persisted_and_exported_with_source(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('law-evidence-user')}"}
        settings.knowledge_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES / "01_proportionality.md", settings.knowledge_dir / "01_proportionality.md")
        shutil.copy2(FIXTURES / "catalog.json", settings.knowledge_dir / "catalog.json")
        main_module.rag_manager.rebuild("law")
        chat = self.client.post("/api/conversations", headers=headers, json={}).json()
        question = "讨论限制措施的适当性、必要性和狭义比例"
        with patch.object(main_module, "generate", new_callable=AsyncMock,
                          return_value=("根据当前知识库资料，可以逐项追问；具体法律结论待核实。", "test-model")) as generated:
            response = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": chat["conversation_id"],
                "messages": [{"role": "user", "content": question}],
                "use_rag": True, "top_k": 1,
            })
        self.assertEqual(response.status_code, 200, response.text)
        evidence = response.json()["evidence"]
        self.assertEqual(evidence[0]["source_file"], "01_proportionality.md")
        self.assertEqual(evidence[0]["jurisdiction"], "中华人民共和国")
        self.assertIn("来源机构", generated.await_args.kwargs["messages"][0]["content"])
        detail = self.client.get(f"/api/conversations/{chat['conversation_id']}", headers=headers).json()
        self.assertEqual(detail["messages"][-1]["evidence"], evidence)
        markdown = self.client.get(f"/api/conversations/{chat['conversation_id']}/export?format=markdown", headers=headers)
        self.assertIn("**来源机构**", markdown.text)
        self.assertIn("项目教学测试资料（自编）", markdown.text)

    def test_empty_evidence_is_explicit_in_model_context(self) -> None:
        headers = {"Authorization": f"Bearer {self.register_and_login('no-evidence-user')}"}
        settings.knowledge_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES / "02_evidence.md", settings.knowledge_dir / "02_evidence.md")
        main_module.rag_manager.rebuild("law")
        chat = self.client.post("/api/conversations", headers=headers, json={}).json()
        with patch.object(main_module, "generate", new_callable=AsyncMock,
                          return_value=("当前知识库中没有足够的直接依据。", "test-model")) as generated:
            response = self.client.post("/api/chat", headers=headers, json={
                "conversation_id": chat["conversation_id"],
                "messages": [{"role": "user", "content": "案例编号 银河航海引擎 ZX-999"}],
                "use_rag": True, "top_k": 1,
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["evidence"], [])
        self.assertIn("无可用的本地知识库证据", generated.await_args.kwargs["messages"][0]["content"])
