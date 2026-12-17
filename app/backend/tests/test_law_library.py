from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

from test_api_security import ApiTestBase, main_module, settings
from app import law_library as lib


def statute(slug="civil-code", label="第五百七十七条"):
    return {"id": slug, "title": lib.catalog()["laws/" + slug][0], "status": "effective",
            "effectiveDate": "2021-01-01", "articles": [
                {"displayNumber": label, "id": slug + "-test", "text": "合同违约责任的测试条文。"}
            ]}


class LibraryTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.headers = {"Authorization": "Bearer " + self.register_and_login("library-student")}
        self.cache = lib.LawLibrary(settings.conversation_db_path.parent, "library-student")
        self.path = "/api/knowledge/library"

    def search(self, q, headers=None):
        response = self.client.post(self.path + "/search", headers=headers or self.headers, json={"query": q})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_title_index_and_article_variants(self):
        self.assertGreater(len(lib.catalog()), 2000)
        self.assertEqual(lib.select("正当防卫的条件", False), ["laws/criminal-law"])
        self.assertEqual(lib.select("合同违约责任", False), ["laws/civil-code"])
        self.assertEqual(lib.select("指导性案例第一号", False), ["guiding-cases/guiding-1"])
        self.assertTrue(lib.select("(2002)民四终字第27号", True)[0].startswith("gazette-cases/"))
        self.assertEqual(lib.select("../../not-a-document", True), [])
        with patch.object(lib, "download", return_value=statute("criminal-law", "第十七条之一")):
            self.assertEqual(self.search("刑法第17条之一")["evidence"][0]["location"], "第十七条之一")
            self.assertEqual(self.search("刑法第17条")["evidence"], [])

    def test_online_cache_offline_and_account_isolation(self):
        with patch.object(lib, "download", return_value=statute()) as download:
            result = self.search("私人案情无需上传，民法典第577条")
            download.assert_awaited_once_with("laws/civil-code")
            self.assertEqual(result["library"]["count"], 1)
            self.assertEqual(result["evidence"][0]["location"], "第五百七十七条")
            self.client.put(self.path, headers=self.headers, json={"online": False}).raise_for_status()
            self.assertIn("缓存", self.search("民法典第577条")["evidence"][0]["source"])
            self.assertEqual(self.search("劳动法第1条")["evidence"], [])
            download.assert_awaited_once()
        bob = {"Authorization": "Bearer " + self.register_and_login("library-second")}
        state = self.client.get("/api/knowledge/status", headers=bob).json()["library"]
        self.assertTrue(state["online"])
        self.assertEqual(state["count"], 0)
        self.client.delete(self.path + "/cache", headers=bob).raise_for_status()
        self.assertEqual(self.cache.status()["count"], 1)
        self.client.delete(self.path + "/cache", headers=self.headers).raise_for_status()
        self.assertEqual(self.cache.status()["count"], 0)
        self.assertFalse(self.cache.status()["online"])
        self.assertIn("未获取正文", self.search("民法典第577条")["notice"])

    def test_stale_cache_network_failure_replacement_and_size(self):
        self.cache.save(self.cache.root / "civil-code.json", statute())
        os.utime(self.cache.root / "civil-code.json", (1, 1))
        with patch.object(lib, "download", side_effect=OSError("offline")):
            self.assertIn("旧缓存", self.search("民法典第577条")["evidence"][0]["source"])
        with patch.object(lib, "download", return_value=dict(statute(), status="pending")):
            self.assertEqual(self.search("民法典第577条")["evidence"], [])
        with patch.object(lib, "CACHE_LIMIT", 400):
            self.cache.save(self.cache.root / "criminal-law.json", statute("criminal-law", "第二十条"))
            self.assertLessEqual(self.cache.status()["bytes"], 400)
            self.assertFalse((self.cache.root / "civil-code.json").exists())

    def test_chat_evidence_and_opt_out(self):
        chat = self.client.post("/api/conversations", headers=self.headers, json={}).json()
        payload = {"conversation_id": chat["conversation_id"], "top_k": 1,
                   "messages": [{"role": "user", "content": "解释民法典第577条"}]}
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("测试", "mock")) as generate, \
                patch.object(lib, "download", return_value=statute()) as download:
            for opts in ({"use_rag": False}, {"top_k": 0}, {"use_law_library": False}, {"use_public_knowledge": False}):
                result = self.client.post("/api/chat", headers=self.headers, json={**payload, **opts})
                self.assertEqual(result.json()["evidence"], [])
            download.assert_not_called()
            result = self.client.post("/api/chat", headers=self.headers, json=payload)
            row = result.json()["evidence"][0]
            self.assertEqual(row["knowledge_scope"], "library")
            self.assertIn("第五百七十七条", generate.await_args.kwargs["messages"][0]["content"])
            stored = self.client.get("/api/conversations/" + chat["conversation_id"], headers=self.headers).json()
            self.assertEqual(stored["messages"][-1]["evidence"], [row])

    def test_mirrors_validate_content_and_do_not_send_question(self):
        real_client = lib.httpx.AsyncClient
        urls = []

        def request(req):
            urls.append(str(req.url))
            body = statute("criminal-law") if len(urls) == 1 else statute()
            return lib.httpx.Response(200, content=json.dumps(body))

        with patch.object(lib.httpx, "AsyncClient", return_value=real_client(transport=lib.httpx.MockTransport(request))):
            result = self.search("王某合同纠纷，民法典第577条")
            self.assertEqual(len(result["evidence"]), 1)
            self.assertEqual(urls, [base + "/laws/civil-code.json" for base in lib.BASES])

    def test_guiding_case_and_missing_auth(self):
        self.assertEqual(self.client.delete(self.path + "/cache").status_code, 401)
        case = {"id": "guiding-1", "title": lib.catalog()["guiding-cases/guiding-1"][0],
                "gist": ["案例测试要点"], "facts": [], "reasoning": [], "result": []}
        with patch.object(lib, "download", return_value=case):
            self.assertEqual(self.search("指导案例1号")["evidence"][0]["text"], "案例测试要点")
