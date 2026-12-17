import asyncio
from unittest.mock import patch

from test_api_security import ApiTestBase, main_module
from app.providers import generation_timeout, provider_timeout


class LongChatTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.headers = {"Authorization": "Bearer " + self.register_and_login("long-chat-student")}
        self.chat_id = self.client.post("/api/conversations", headers=self.headers, json={}).json()["conversation_id"]
        self.request = {"conversation_id": self.chat_id, "use_rag": False,
                        "messages": [{"role": "user", "content": "写一篇完整的长文。"}]}

    def test_limits_and_wait_budget(self):
        with patch.object(main_module, "generate", return_value=("答案", "mock")) as model:
            for opts, expected in (({}, 8192), ({"max_tokens": 64}, 64), ({"max_tokens": 12288}, 12288)):
                resp = self.client.post("/api/chat", headers=self.headers, json={**self.request, **opts})
                self.assertEqual(resp.status_code, 200, resp.text)
                self.assertEqual(model.await_args.kwargs["max_tokens"], expected)
            for invalid in (63, 12289):
                resp = self.client.post("/api/chat", headers=self.headers,
                                        json={**self.request, "max_tokens": invalid})
                self.assertEqual(resp.status_code, 422)
            self.assertEqual(model.await_count, 3)
        self.assertEqual(generation_timeout(2048), 150)
        self.assertGreater(generation_timeout(8192), 300)
        self.assertGreaterEqual(provider_timeout(12288).read, generation_timeout(12288))

    def test_slow_long_answer_is_one_json_document_and_round_trips(self):
        text = "完整长文" * 1600 + "（完）"

        async def slow(**kwargs):
            await asyncio.sleep(.04)
            return text, "mock"

        with patch.object(main_module, "CHAT_HEARTBEAT_SECONDS", .005), patch.object(main_module, "generate", slow):
            response = self.client.post("/api/chat?keepalive=true", headers=self.headers, json=self.request)
        self.assertTrue(response.content.startswith(b"\n"))
        self.assertEqual(response.json()["answer"], text)
        detail = self.client.get("/api/conversations/" + self.chat_id, headers=self.headers).json()
        self.assertEqual(detail["messages"][-1]["content"], text)

    def test_late_failure_preserves_input_and_early_errors_retain_http_status(self):
        async def slow(**kwargs):
            await asyncio.sleep(.04)
            raise TimeoutError()

        url = "/api/chat?keepalive=true"
        with patch.object(main_module, "CHAT_HEARTBEAT_SECONDS", .005), patch.object(main_module, "generate", slow):
            response = self.client.post(url, headers=self.headers, json=self.request)
        self.assertEqual(response.json()["status"], 504)
        self.assertIn("超时", response.json()["detail"])
        detail = self.client.get("/api/conversations/" + self.chat_id, headers=self.headers).json()
        self.assertEqual(detail["messages"], [])
        invalid = self.client.post(url, headers=self.headers, json={**self.request, "messages": []})
        self.assertEqual(invalid.status_code, 422)
