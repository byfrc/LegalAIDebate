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
        # Exercise the legacy on-demand path with isolated download fixtures.
        self.enterContext(patch("app.case_index.INDEX", Path(self.temp_dir.name) / "absent.sqlite"))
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

    def test_topic_cases_and_explicit_references(self):
        for manual in (True, False):
            self.assertEqual(set(lib.select("请找一个正当防卫案例并讲解", manual)),
                             {"guiding-cases/guiding-144", "guiding-cases/guiding-225"})
            self.assertEqual(lib.select("找一个离婚案例", manual), ["guiding-cases/guiding-66"])
            self.assertTrue(lib.select("侵犯著作权公报案例", manual)[0].startswith("gazette-"))
            self.assertEqual(lib.select("张那木拉正当防卫案", manual), ["guiding-cases/guiding-144"])
            self.assertEqual(lib.select("刑法第二十条", manual), ["laws/criminal-law"])
            self.assertEqual(lib.select("正当防卫只要法条，不要案例", manual), ["laws/criminal-law"])
            self.assertEqual(lib.select("指导案例225号", manual), ["guiding-cases/guiding-225"])
            self.assertEqual(lib.select("指导案例144号", manual), ["guiding-cases/guiding-144"])

    @staticmethod
    def fixture(key):
        if key == "laws/criminal-law":
            doc = statute("criminal-law", "第二十条")
            doc["articles"][0]["text"] = "正当防卫的测试条文"
            return doc
        return {"id": key.split("/")[1], "title": lib.catalog()[key][0],
                "gist": ["测试要点甲" + key, "测试要点乙"], "facts": ["测试案情"], "reasoning": [], "result": []}

    def test_case_chat_followup_and_history(self):
        def new():
            return self.client.post("/api/conversations", headers=self.headers, json={}).json()["conversation_id"]

        def ask(cid, q, **opts):
            response = self.client.post("/api/chat", headers=self.headers, json={
                "conversation_id": cid, "top_k": 1, "messages": [{"role": "user", "content": q}], **opts})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        cid = new()
        with patch.object(main_module, "generate", return_value=("模拟回答", "mock")) as generate, \
                patch.object(lib, "download", side_effect=self.fixture) as download:
            ids = []
            for question in ("请找一个正当防卫案例并讲解", "直接为我联网查找", "再找一个案例"):
                result = ask(cid, question)
                row, = result["evidence"]
                self.assertEqual(row["document_type"], "case")
                ids.append(row["doc_id"])
                self.assertIn("正当防卫案", row["source_file"])
                self.assertIn("测试要点", generate.await_args.kwargs["messages"][0]["content"])
                stored = self.client.get("/api/conversations/" + cid, headers=self.headers).json()
                self.assertEqual(stored["messages"][-1]["evidence"], [row])
                self.assertEqual(stored["messages"][-2]["content"], question)
            self.assertEqual(ids[0], ids[1])
            self.assertNotEqual(ids[1], ids[2])
            self.assertEqual({call.args[0] for call in download.await_args_list},
                             {"guiding-cases/guiding-144", "guiding-cases/guiding-225"})
            self.assertIn("主题", ask(new(), "直接为我联网查找")["library_notice"])
            ask(cid, "写一首春天的诗")
            self.assertIn("主题", ask(cid, "直接为我联网查找")["library_notice"])
            mixed = "结合刑法第二十条和正当防卫案例讲解"
            self.assertEqual(ask(cid, mixed)["evidence"][0]["document_type"], "case")
            self.assertEqual([r["document_type"] for r in ask(cid, mixed, top_k=2)["evidence"]], ["case", "law"])
            self.assertIn("关闭", ask(cid, "找正当防卫案例", use_rag=False)["library_notice"])

    def test_missing_cases_and_offline(self):
        with patch.object(lib, "download", return_value=None) as download:
            self.assertIn("未匹配", self.search("找火星移民案例")["notice"])
            download.assert_not_called()
            self.assertIn("下载失败", self.search("找正当防卫案例")["notice"])
            self.cache.set_online(False)
            self.assertIn("离线", self.search("找正当防卫案例")["notice"])

    def test_mixed_sources_and_missing_case(self):
        case = lib.RetrievedChunk("a", "case", "案", "案情", .5, document_type="case", knowledge_scope="library")
        law = lib.RetrievedChunk("b", "law", "法", "条文", .6, document_type="law", knowledge_scope="library")
        public = lib.RetrievedChunk("c", "pub", "资料", "  案情  ", 1.)
        own = lib.RetrievedChunk("d", "own", "笔记", "笔记", 1., knowledge_scope="agent")
        for k in range(1, 5):
            self.assertEqual(lib.merge_evidence([law, case], [public, own], k), [case, law, own][:k])
        with patch.object(lib, "download", side_effect=lambda k: self.fixture(k) if k.startswith("laws/") else None):
            result = self.search("正当防卫案例和刑法第二十条")
            self.assertIn("仅检索到法条", result["notice"])
            self.assertEqual(result["evidence"][0]["location"], "第二十条")

    def test_agent_and_workspace_case_permissions(self):
        def post(path, **body):
            response = self.client.post("/api/" + path, headers=self.headers, json=body)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        page = {"entry_html": "<p>检索案例</p>", "actions": [
            {"id": "search", "label": "检索", "kind": "retrieve_knowledge"},
            {"id": "write", "label": "生成", "kind": "generate_text"}]}
        agent = post("agents", name="案例助教", workspace=page)
        question = "请找一个正当防卫案例并讲解"
        with patch.object(main_module, "generate", return_value=("模拟回答", "mock")) as generate, \
                patch.object(lib, "download", side_effect=self.fixture) as download:
            for public in (False, True):
                cid = post("conversations", agent_id=agent["agent_id"], use_public_knowledge=public)["conversation_id"]
                path = f"conversations/{cid}/workspace/actions"
                chat = post("chat", conversation_id=cid, top_k=1, messages=[{"role": "user", "content": question}])
                self.assertEqual(len(chat["evidence"]), int(public))
                for action, field in (("search", "query"), ("write", "prompt")):
                    for opts in ({"use_law_library": False}, {"use_rag": False}, {"top_k": 0}):
                        result = post(path, action_id=action, payload={field: question}, **opts)["result"]
                        self.assertEqual(result["evidence"], [])
                    result = post(path, action_id=action, payload={field: question}, top_k=1)["result"]
                    self.assertEqual(len(result["evidence"]), int(public))
                    if public:
                        row, = result["evidence"]
                        self.assertEqual(row["doc_id"], chat["evidence"][0]["doc_id"])
                        self.assertIn("裁判要点 · 第1段", row["location"])
                    else:
                        download.assert_not_called()
                if public:
                    self.assertIn("测试要点甲", generate.await_args.kwargs["messages"][0]["content"])
                    cloud = dict(provider="glm", confirmed=True, handle="x"*32, history=True, evidence=False)
                    with patch.object(main_module.personal_api, "resolve", return_value=settings), \
                            patch.object(lib.LawLibrary, "search") as lookup:
                        result = post(path, action_id="write", payload={"prompt": question}, cloud=cloud)
                        self.assertEqual(result["result"]["evidence"], [])
                        result = post("chat", conversation_id=cid, cloud=cloud,
                                      messages=[{"role": "user", "content": "直接为我联网查找"}])
                        self.assertEqual(result["evidence"], [])
                        lookup.assert_not_called()
