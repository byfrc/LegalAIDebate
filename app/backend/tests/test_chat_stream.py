import asyncio
import json
from unittest.mock import patch

import httpx

from test_api_security import ApiTestBase, main_module, settings
from app.providers import writing_instruction


class ChatStreamTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.headers = {"Authorization": "Bearer " + self.register_and_login("stream-user")}
        self.chat_id = self.client.post("/api/conversations", headers=self.headers, json={}).json()["conversation_id"]
        self.question = "为我以分析指导案例2号为主题，写一篇5000字以上的论文"
        self.payload = {"conversation_id": self.chat_id, "use_rag": False, "max_tokens": 12288,
                        "messages": [{"role": "user", "content": self.question}]}

    def events(self):
        response = self.client.post("/api/chat?stream=true", headers=self.headers, json=self.payload)
        self.assertTrue(response.headers["content-type"].startswith("application/x-ndjson"))
        return [json.loads(s) for s in response.text.splitlines() if s.strip()]

    def history(self):
        return self.client.get("/api/conversations/" + self.chat_id, headers=self.headers).json()["messages"]

    def test_targets_and_outline_requests(self):
        for goal in ("五千字", "5千字", "5000字", "5,000字"):
            self.assertIn("5000个汉字", writing_instruction("写一篇" + goal + "的论文"))
        for query in ("民法典第5000条", "先写一份5000字论文的提纲", "为5000字论文只写提纲", "解释正当防卫的要件"):
            self.assertFalse(writing_instruction(query))
        self.assertNotIn("小节", writing_instruction("写5000字以内的论文"))

    def test_ollama_content_only_and_atomic_history(self):
        real_client = httpx.AsyncClient
        requests = []
        def serve(req):
            requests.append(json.loads(req.content))
            rows = [{"message": {"thinking": "hidden", "content": ""}},
                    {"message": {"content": "第一\n段"}},
                    {"message": {"content": "。"}, "done": True, "done_reason": "stop"}]
            return httpx.Response(200, text="\n".join(json.dumps(r) for r in rows))

        with patch.object(settings, "model_provider", "ollama"), \
                patch("app.providers.httpx.AsyncClient", return_value=real_client(transport=httpx.MockTransport(serve))):
            events = self.events()
        self.assertTrue(requests[0]["stream"])
        self.assertEqual(requests[0]["options"]["num_predict"], 12288)
        self.assertIn("成稿写作", requests[0]["messages"][0]["content"])
        self.assertEqual([e["type"] for e in events], ["thinking", "delta", "delta", "done"])
        self.assertNotIn("hidden", str(events))
        self.assertEqual(events[-1]["answer"], "第一\n段。")
        self.assertEqual([m["content"] for m in self.history()], [self.question, "第一\n段。"])

    def test_openai_stream_and_length_stop(self):
        real_client = httpx.AsyncClient
        def serve(req):
            rows = [{"choices": [{"delta": {"reasoning_content": "hidden"}}]},
                    {"choices": [{"delta": {"content": "可见"}}]},
                    {"choices": [{"delta": {}, "finish_reason": "length"}]}]
            return httpx.Response(200, text="".join("data: " + json.dumps(r) + "\n\n" for r in rows) + "data: [DONE]\n\n")
        with patch.object(settings, "model_provider", "openai_compatible"), \
                patch("app.providers.httpx.AsyncClient", return_value=real_client(transport=httpx.MockTransport(serve))):
            events = self.events()
        self.assertTrue(events[-1]["truncated"])
        self.assertEqual(events[-1]["answer"], "可见")
        self.assertNotIn("hidden", str(events))

    def test_unfinished_stream_cannot_be_saved_as_success(self):
        real_client = httpx.AsyncClient
        def serve(req):
            return httpx.Response(200, text='{"message":{"content":"partial"}}\n')
        with patch.object(settings, "model_provider", "ollama"), \
                patch("app.providers.httpx.AsyncClient", return_value=real_client(transport=httpx.MockTransport(serve))):
            events = self.events()
        self.assertEqual([e["type"] for e in events], ["thinking", "delta", "error"])
        self.assertEqual(self.history(), [])

    def test_first_text_arrives_before_generation_finishes_and_close_cancels(self):
        async def run():
            cancelled = asyncio.Event()
            async def generate(**kwargs):
                try:
                    await kwargs["on_delta"]("部分")
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            with patch.object(main_module, "stream_answer", generate):
                stream = main_module._chat_events(main_module.ChatRequest(**self.payload),
                                                  main_module.AuthSession("stream-user", "student", "law", 0))
                self.assertEqual(json.loads(await anext(stream))["type"], "thinking")
                self.assertEqual(json.loads(await asyncio.wait_for(anext(stream), 1))["text"], "部分")
                await stream.aclose()
                self.assertTrue(cancelled.is_set())
        asyncio.run(run())
        self.assertEqual(self.history(), [])
