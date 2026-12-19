import json
import tempfile
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.ollama_local import CATALOG, DEFAULT_URL, download_failure
from model_setup import ModelSetup, install_runtime


class Onboarding(unittest.TestCase):
    def setUp(self):
        self.online = True
        self.tags = {"embed", "remote:cloud"}
        self.events = []
        self.requests = []
        self.version = "0.40.17"
        self.pull_error = None
        self.chat_error = None
        self.client = httpx.Client(base_url=DEFAULT_URL, transport=httpx.MockTransport(self.ollama))
        self.addCleanup(self.client.close)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "模型 data"
        self.folder.mkdir()
        self.enterContext(patch("model_setup.ModelSetup.default_directory", return_value=self.folder))
        self.owned = self.enterContext(patch("model_setup.owned"))
        self.owned.process.poll.return_value = None
        self.owned.start.side_effect = lambda binary, path: self.start_private(path)
        self.enterContext(patch("model_setup.httpx.Client", return_value=self.client))
        self.enterContext(patch("model_setup.find_runtime", return_value=Path("/fixture/ollama")))

    def start_private(self, path):
        self.assertEqual(path, self.folder)
        self.online = True
        return "http://127.0.0.1:45455"

    def ollama(self, request):
        data = json.loads(request.content or b"{}")
        path = request.url.path
        self.requests.append((path, data.get("model")))
        if not self.online:
            raise httpx.ConnectError("offline", request=request)
        if path == "/api/version":
            return httpx.Response(200, json={"version": self.version})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": tag} for tag in self.tags]})
        if path == "/api/show":
            tag = data["model"]
            self.assertIn(tag, self.tags)
            return httpx.Response(200, json={"capabilities": ["embedding" if tag == "embed" else "completion"]})
        if path == "/api/pull":
            self.assertIn(data["model"], CATALOG)
            if self.pull_error:
                error = self.pull_error.pop(0) if isinstance(self.pull_error, list) else self.pull_error
                return httpx.Response(200, text=json.dumps({"error": error}))
            self.tags.add(data["model"])
            return httpx.Response(200, text='{"total":100,"completed":50}\n{"status":"success"}\n')
        if path == "/api/chat":
            if self.chat_error:
                return httpx.Response(500, json={"error": self.chat_error})
            return httpx.Response(200, json={"message": {"content": "OK"}})
        self.fail(path)

    def run_setup(self, *answers, saved=None, force=False):
        answers = iter(answers)
        return ModelSetup(self.client, lambda: next(answers),
                          lambda kind, **data: self.events.append((kind, data))).run(
                              saved or "gemma4:12b", saved, force=force)

    def test_fresh_install_and_chosen_model_only(self):
        self.online = False
        bundle = Path("/example/Ollama.app/Contents/Resources/ollama")
        with patch("model_setup.find_runtime", return_value=None), patch("model_setup.install_runtime", return_value=bundle) as install:
            self.assertEqual(self.run_setup({"model": "mimo-v2.6:9b"}, {"action": "download"}), "mimo-v2.6:9b")
            install.assert_called_once()
            self.owned.start.assert_called_once_with(bundle, self.folder)
        confirmation, = [event for kind, event in self.events if kind == "modelDownload"]
        self.assertEqual(confirmation["directory"], str(self.folder))
        self.assertGreater(confirmation["freeGB"], 0)
        choice, = [event for kind, event in self.events if kind == "modelChoose"]
        self.assertTrue(choice["install"])
        self.assertEqual([opt["tag"] for opt in choice["options"]], list(CATALOG))
        self.assertEqual([tag for action, tag in self.requests if action == "/api/pull"], ["mimo-v2.6:9b"])
        self.assertIn(("/api/chat", "mimo-v2.6:9b"), self.requests)

    def test_stopped_installation_and_saved_model_reused(self):
        self.online = False
        self.tags.add("qwen3.5:9b")
        with patch("model_setup.find_runtime", return_value=Path("/some/Ollama.app")), \
             patch("model_setup.start_runtime", side_effect=lambda _: setattr(self, "online", True)), \
             patch("model_setup.install_runtime") as install:
            self.assertEqual(self.run_setup(saved="qwen3.5:9b"), "qwen3.5:9b")
            install.assert_not_called()
        self.assertNotIn("modelChoose", [kind for kind, _ in self.events])
        self.assertNotIn("/api/pull", [path for path, _ in self.requests])

    def test_embedding_cloud_filtered_and_local_alias_reused(self):
        self.tags.add("my-local:latest")
        self.assertEqual(self.run_setup({"model": "my-local:latest"}), "my-local:latest")
        choice, = [event for kind, event in self.events if kind == "modelChoose"]
        offered = {opt["tag"] for opt in choice["options"]}
        self.assertNotIn("embed", offered)
        self.assertNotIn("remote:cloud", offered)
        self.assertIn("my-local:latest", offered)
        self.assertNotIn("/api/pull", [path for path, _ in self.requests])

    def test_download_failure_can_switch_directory(self):
        self.pull_error = "磁盘空间不足"
        self.tags.add("gemma4:12b")
        result = self.run_setup({"model": "qwen3.6:27b"}, {"action": "download"},
                                {"action": "folder", "directory": str(self.folder)}, {"model": "gemma4:12b"}, force=True)
        self.assertEqual(result, "gemma4:12b")
        errors = [e["message"] for k,e in self.events if k == "modelError"]
        self.assertEqual(len(errors), 1)
        self.assertIn("磁盘空间不足", errors[0])

    def test_signed_url_cannot_hide_transport_reason_or_leak_to_dialog(self):
        prefix = 'Get "https://storage.example/blob?X-Amz-Credential=example&X-Amz-Signature=' + "a"*640 + '": '
        for suffix, expected, retryable in [
            ("dial tcp: i/o timeout", "超时", True), ("lookup storage: no such host", "域名", True),
            ("Request has expired", "已过期", True), ("403 Forbidden", "403", False),
            ("x509: certificate verify failed", "证书", False), ("new service error", "new service error", False),
        ]:
            with self.subTest(suffix=suffix):
                error = download_failure(prefix + suffix)
                self.assertIn(expected, str(error))
                self.assertNotIn("example", str(error))
                self.assertNotIn("X-Amz", str(error))
                self.assertEqual(error.retryable, retryable)
        self.assertNotIn("secret", str(download_failure("Credential=secret%2Fscope&X-Amz-Date=example")))

    def test_transient_failure_retries_same_model_and_keeps_directory(self):
        self.pull_error = ["unexpected EOF"]
        with patch("model_setup.time.sleep") as sleep:
            result = self.run_setup({"model": "qwen3.5:9b"}, {"action": "download"})
        self.assertEqual(result, "qwen3.5:9b")
        sleep.assert_called_once_with(1)
        self.assertEqual([t for p,t in self.requests if p == "/api/pull"], [result, result])
        self.assertFalse(any(k == "modelError" for k,_ in self.events))
        self.owned.start.assert_called_once()

    def test_automatic_retries_are_bounded_and_manual_retry_keeps_selection(self):
        self.pull_error = ["i/o timeout"] * 3
        with patch("model_setup.time.sleep") as sleep:
            result = self.run_setup({"model": "qwen3.5:9b"}, {"action": "download"}, {"action": "retry"})
        self.assertEqual(result, "qwen3.5:9b")
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual([t for p,t in self.requests if p == "/api/pull"], [result]*4)
        for event in ("modelDownload", "modelChoose", "modelError"):
            self.assertEqual(sum(k == event for k,_ in self.events), 1)
        self.owned.start.assert_called_once()

    def test_inference_failure_does_not_select_model(self):
        self.chat_error = "cannot load model"
        self.assertIsNone(self.run_setup({"model": "qwen3.6:27b"}, {"action": "download"}, {"action": "skip"}))
        self.assertIn(("modelError", {"message": self.chat_error,"local": True}), self.events)

    def test_windows_first_launch_and_restart_do_not_load_weights(self):
        with patch("model_setup.WINDOWS", True):
            self.chat_error = "inference must not run at startup"
            tag = "qwen3.5:9b"
            self.assertEqual(self.run_setup({"model": tag}, {"action": "download"}), tag)
            self.assertEqual(self.run_setup(saved=tag), tag)
        self.assertNotIn("/api/chat", [path for path, _ in self.requests])
        self.assertEqual(sum(path == "/api/pull" for path, _ in self.requests), 1)
        self.assertTrue(any(k == "modelProgress" and v.get("canSkip") for k,v in self.events))

    def test_windows_refuses_installed_model_without_chat_capability(self):
        tag = "gemma4:12b"
        self.tags.add(tag)
        with patch("model_setup.WINDOWS", True), patch.object(ModelSetup, "inspect", return_value={"capabilities":["embedding"]}):
            self.assertIsNone(self.run_setup({"model":tag}, {"action":"skip"}, force=True))
        self.assertTrue(any(k == "modelError" and "文字对话" in v["message"] for k,v in self.events))
        self.assertNotIn("/api/chat", [path for path,_ in self.requests])

    def test_wait_ready_uses_one_deadline_and_detects_process_exit(self):
        setup = ModelSetup(self.client, lambda: None, lambda *args, **kw: None)
        self.online = False
        started = time.monotonic()
        with patch("model_setup.STARTUP_WAIT_SECONDS", 0.08), self.assertRaisesRegex(ValueError, "启动超时"):
            setup.wait_ready()
        self.assertLess(time.monotonic() - started, 1)
        self.owned.process.poll.return_value = 3
        self.owned.process.returncode = 3
        with self.assertRaisesRegex(ValueError, "退出码 3"):
            setup.wait_ready(self.owned.process)

    def test_old_runtime_warns_before_downloading_mimo(self):
        self.version = "0.34.4"
        self.assertIsNone(self.run_setup({"model": "mimo-v2.6:9b"}, {"action": "download"}, {"action": "skip"}, {"action":"skip"}))
        error, = [e["message"] for k, e in self.events if k == "modelUpgrade"]
        self.assertIn("0.40.15", error)
        self.assertNotIn("/api/pull", [p for p, _ in self.requests])

    def test_skip_missing_runtime_without_installing(self):
        self.online = False
        with patch("model_setup.find_runtime", return_value=None), patch("model_setup.install_runtime") as install:
            self.assertIsNone(self.run_setup({"action": "skip"}))
            install.assert_not_called()

    def test_changed_directory_requires_confirmation_before_pull(self):
        answers = ({"model":"qwen3.5:9b"}, {"action":"folder","directory":str(self.folder)},
                   {"model":"qwen3.5:9b"}, {"action":"skip"})
        self.assertIsNone(self.run_setup(*answers))
        self.assertEqual(sum(k=="modelDownload" for k,_ in self.events), 2)
        self.assertNotIn("/api/pull", [path for path,_ in self.requests])

    def test_missing_disk_cannot_fall_back_to_default_directory(self):
        self.assertIsNone(self.run_setup({"action":"folder","directory":str(self.folder/"absent")}, {"action":"skip"}))
        self.assertTrue(any(k=="modelError" for k,_ in self.events))
        self.assertFalse((self.folder/"absent").exists())
        self.assertNotIn("/api/pull", [path for path,_ in self.requests])

    def test_unsupported_system_reported_before_runtime_download(self):
        with patch("ollama_runtime.platform.mac_ver", return_value=("13.7", (), "")), patch("model_setup.httpx.stream") as download:
            with self.assertRaisesRegex(ValueError, "macOS 14.0"):
                install_runtime(Path("/unused"), lambda *args: None)
            download.assert_not_called()
