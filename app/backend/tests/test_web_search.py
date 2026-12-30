import json
from unittest.mock import patch

import httpx

from test_api_security import ApiTestBase, main_module, settings
from app import web_search as web


def result(text):
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}}


SAMPLE = """Title: 示例来源
URL: https://www.example.org/report
Published: 2026-01-01
Highlights:
公开网页摘要

Title: 重复网址
URL: https://www.example.org/report#section
Text: 重复片段

Title: 无效地址
URL: https://127.0.0.1/private
Highlights: 不应引用

Title: 第二来源
URL: https://court.example.org/case
Text: 第二段网页摘录"""


class WebSearchTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.headers = {"Authorization": "Bearer " + self.register_and_login("search-test")}
        self.cid = self.client.post("/api/conversations", headers=self.headers, json={}).json()["conversation_id"]
        self.body = {"conversation_id": self.cid, "use_law_library": False,
                     "messages": [{"role": "user", "content": "第一轮历史信息"}]}
        generator = patch.object(main_module, "generate", return_value=("合成答复", "mock"))
        self.generate = generator.start()
        self.addCleanup(generator.stop)

    def chat(self, **opts):
        return self.client.post("/api/chat", json={**self.body, **opts}, headers=self.headers)

    def test_legacy_clients_and_disabled_permissions_do_not_search(self):
        with patch.object(web, "search") as search, patch.object(main_module.personal_api, "resolve", return_value=settings):
            self.assertEqual(self.chat().status_code, 200)
            for opts in ({"use_rag": False}, {"use_public_knowledge": False}, {"top_k": 0},
                         {"cloud": {"provider": "glm", "handle": "x"*32, "confirmed": True, "evidence": False}}):
                self.assertEqual(self.chat(use_web_search=True, **opts).status_code, 200)
            self.assertEqual(self.chat(use_web_search=False).status_code, 200)
            search.assert_not_called()

    def test_filter_and_limit_automatic_query(self):
        self.assertEqual(web.query_for("电话 13800000000 邮箱 a@example.org 正当防卫"), "电话 邮箱 正当防卫")
        self.assertEqual(web.query_for("https://example.org/secret?query=abc"), "")
        self.assertEqual(web.query_for("测" * 500), "测" * 240)
        self.assertEqual(web.query_for("密码：Private123"), "")

    def test_only_current_prompt_sent_and_citations_persist(self):
        self.chat()
        requests = []

        def respond(req):
            requests.append(req)
            return httpx.Response(200, text="event: message\ndata: " + json.dumps(result(SAMPLE)) + "\n\n")

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch.object(web.httpx, "AsyncClient", return_value=client):
            prompt = [{"role": "user", "content": "公开主题 13800000000"}]
            response = self.chat(use_web_search=True, messages=prompt, top_k=2)
        self.assertEqual(response.status_code, 200, response.text)
        req, = requests
        self.assertEqual(str(req.url), web.ENDPOINT)
        self.assertNotIn("authorization", req.headers)
        self.assertNotIn("cookie", req.headers)
        self.assertEqual(json.loads(req.content)["params"]["arguments"],
                         {"query": "公开主题", "numResults": 3, "objective": web.OBJECTIVE})
        rows = response.json()["evidence"]
        self.assertEqual([r["source"] for r in rows], ["https://www.example.org/report", "https://court.example.org/case"])
        self.assertTrue(all(r["knowledge_scope"] == "web" for r in rows))
        messages = self.generate.await_args.kwargs["messages"]
        self.assertIn("公开网页摘要", messages[0]["content"])
        self.assertIn("平台联网搜索已完成", messages[-1]["content"])
        saved = self.client.get("/api/conversations/" + self.cid, headers=self.headers).json()["messages"]
        self.assertEqual(saved[-1]["evidence"], rows)
        self.assertEqual(saved[-2]["content"], prompt[0]["content"])

    def test_unavailable_never_reports_success(self):
        for response, expected in [(httpx.Response(429), "额度"), (httpx.Response(200, json=result("")), "未返回"),
                                   (httpx.Response(200, text="invalid"), "异常"),
                                   (httpx.Response(200, content=b"x" * (web.MAX_BYTES + 1)), "异常"),
                                   (httpx.Response(302, headers={"location": "https://example.org"}), "失败")]:
            client = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: response))
            with patch.object(web.httpx, "AsyncClient", return_value=client):
                data = self.chat(use_web_search=True).json()
            self.assertEqual(data["evidence"], [])
            self.assertIn(expected, data["library_notice"])
            self.assertNotIn("搜索已完成", self.generate.await_args.kwargs["messages"][-1]["content"])

    def test_local_and_web_budget(self):
        rows = web._rows(result(SAMPLE)["result"]["content"], 3)
        local = web.RetrievedChunk("law", "law", "法律库", "原文", 1.)
        self.assertEqual(web.combine([local], rows, 1), rows[:1])
        self.assertEqual(web.combine([local], rows, 2), [rows[0], local])
        self.assertEqual(web.combine([local], [], 1), [local])
        local.knowledge_scope = "library"
        local.document_type = "case"
        self.assertEqual(web.combine([local], rows, 1), [local])
