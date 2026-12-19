"""Authenticated model management using an isolated Ollama registry."""
import json
import threading
import time
from unittest.mock import patch

import httpx

from app.model_manager import ModelManager
from app.ollama_local import CATALOG
from test_api_security import ApiTestBase, main_module, settings


class LocalModelTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.multiple(settings, model_provider="ollama", api_host="127.0.0.1",
                                         ollama_model="gemma4:12b", ollama_base_url="http://127.0.0.1:11434"))
        self.manager = ModelManager(settings)
        self.manager.enable()
        self.enterContext(patch.object(main_module, "local_models", self.manager))
        self.headers = {"Authorization": "Bearer " + self.register_and_login("model-user")}
        self.tags = {"gemma4:12b", "custom:latest", "remote", "only:cloud", "embed"}
        self.version = "0.40.17"
        self.pulls = []
        self.fail_pull = False
        self.block = threading.Event()
        self.block.set()
        self.addCleanup(self.block.set)
        self.enterContext(patch.object(self.manager, "_client", side_effect=lambda: httpx.Client(
            base_url=settings.ollama_base_url, transport=httpx.MockTransport(self.fixture))))

    def fixture(self, req):
        path = req.url.path
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": t} for t in self.tags]})
        if path == "/api/version":
            return httpx.Response(200, json={"version": self.version})
        tag = json.loads(req.content)["model"]
        if path == "/api/show":
            caps = ["embedding"] if tag == "embed" else ["completion"]
            return httpx.Response(200, json={"capabilities": caps, "remote_model": tag == "remote"})
        if path == "/api/pull":
            self.pulls.append(tag)
            if self.fail_pull:
                return httpx.Response(200, text='{"error":"disk full https://example.org/private"}\n')

            def stream():
                yield b'{"completed":23,"total":100}\n'
                self.block.wait(5)
                yield b'{"completed":60,"total":100}\n'
                self.tags.add(tag)
                yield b'{"status":"success"}\n'
            return httpx.Response(200, content=stream())
        self.fail(path)

    def wait_job(self, condition):
        for _ in range(200):
            job = self.client.get("/api/models/download", headers=self.headers).json()
            if condition(job):
                return job
            time.sleep(.01)
        raise AssertionError(job)

    def download(self, tag="qwen3.5:9b"):
        return self.client.post("/api/models/download", headers=self.headers, json={"tag": tag})

    def select(self, tag):
        return self.client.put("/api/models/current", headers=self.headers, json={"tag": tag})

    def test_authenticated_local_only(self):
        self.assertEqual(self.client.get("/api/models").status_code, 401)
        self.assertEqual(self.client.post("/api/models/download", json={"tag": "qwen3.5:9b"}).status_code, 401)
        for field, value in (("api_host", "0.0.0.0"), ("model_provider", "openai_compatible"),
                             ("ollama_base_url", "https://example.com")):
            with patch.object(settings, field, value):
                self.manager.enable()
                self.assertEqual(self.client.get("/api/models", headers=self.headers).json(), {"enabled": False})
                self.assertEqual(self.download().status_code, 403)
                self.assertEqual(self.select("custom:latest").status_code, 403)
        self.assertFalse(self.pulls)

    def test_presets_and_installed_local_chat_only(self):
        inventory = self.client.get("/api/models", headers=self.headers).json()
        self.assertEqual([m["tag"] for m in inventory["models"]], [*CATALOG, "custom:latest"])
        self.assertEqual(inventory["current"], "gemma4:12b")
        for tag in ("remote", "only:cloud", "embed", "qwen3.5:9b", "not-installed"):
            self.assertEqual(self.select(tag).status_code, 400)
        self.assertEqual(self.download("not-preset").status_code, 400)
        self.assertFalse(self.pulls)

    def test_switch_persists_per_account_and_reaches_chat(self):
        old = self.manager.for_user("model-user")
        self.assertEqual(self.select("custom:latest").status_code, 200)
        self.assertEqual(old.ollama_model, "gemma4:12b")
        reopened = ModelManager(settings)
        reopened.enable()
        self.assertEqual(reopened.for_user("model-user").ollama_model, "custom:latest")
        self.assertEqual(reopened.for_user("another-user").ollama_model, "gemma4:12b")
        self.assertEqual(self.client.get("/api/health", headers=self.headers).json()["model"], "custom:latest")
        with patch.object(main_module, "generate", return_value=("hello", "custom:latest")) as call:
            answer = self.client.post("/api/chat", headers=self.headers, json={
                "messages": [{"role": "user", "content": "hello"}], "use_rag": False})
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertEqual(call.call_args.kwargs["settings"].ollama_model, "custom:latest")

    def test_cancel_ownership_one_job_and_retry(self):
        other = {"Authorization": "Bearer " + self.register_and_login("other-user")}
        self.block.clear()
        self.assertEqual(self.download().status_code, 202)
        job = self.wait_job(lambda j: j["completed"] == 23)
        self.assertEqual(job["total"], 100)
        self.assertEqual(self.download("mimo-v2.6:9b").status_code, 409)
        for headers, status in ((other, 409), (self.headers, 200)):
            response = self.client.post("/api/models/cancel", headers=headers, json={"tag": job["tag"]})
            self.assertEqual(response.status_code, status)
        self.block.set()
        self.assertIn("取消", self.wait_job(lambda j: not j["running"])["error"])
        self.assertNotIn(job["tag"], self.tags)
        self.assertEqual(self.download().status_code, 202)
        self.assertIsNone(self.wait_job(lambda j: not j["running"])["error"])
        self.assertIn(job["tag"], self.tags)
        self.assertEqual(self.manager.inventory("model-user")["current"], "gemma4:12b")
        self.assertEqual(self.select(job["tag"]).status_code, 200)
        self.assertEqual(self.download().status_code, 202)
        self.wait_job(lambda j: not j["running"])
        self.assertEqual(len(self.pulls), 2)

    def test_version_and_download_errors_leave_active_model_unchanged(self):
        self.version = "0.30.9"
        self.download("mimo-v2.6:9b")
        self.assertIn("0.40.15", self.wait_job(lambda j: not j["running"])["error"])
        self.assertFalse(self.pulls)
        self.fail_pull = True
        self.download()
        error = self.wait_job(lambda j: not j["running"])["error"]
        self.assertIn("空间不足", error)
        self.assertNotIn("private", error)
        self.assertEqual(self.manager.inventory("model-user")["current"], "gemma4:12b")
