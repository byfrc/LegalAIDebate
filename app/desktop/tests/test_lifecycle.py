"""Exercise the actual desktop handshake, lock, account reuse and upgrade snapshot."""
import json
import os
from pathlib import Path
import secrets
import selectors
import sqlite3
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
import urllib.error
import urllib.request

DESKTOP = Path(__file__).resolve().parents[1]
APP = DESKTOP.parent


class DesktopLifecycle(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.token = secrets.token_hex(32)

    def start(self, service="http://127.0.0.1:1"):
        proc = subprocess.Popen(
            [sys.executable, str(DESKTOP / "server.py"), str(self.data), str(APP / "frontend")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
            env={**os.environ, "PYTHONPATH": str(APP / "backend"), "LOCAL_OLLAMA_BASE_URL": service, "LOCAL_OLLAMA_MODEL": ""},
        )
        self.addCleanup(self.stop, proc)
        self.send(proc, {"token": self.token})
        return proc

    def stop(self, proc):
        if not proc.stdin.closed:
            proc.stdin.close()
        try:
            proc.wait(12)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            self.fail("Desktop backend outlived its control pipe")
        proc.stdout.close()

    def send(self, proc, payload):
        proc.stdin.write((json.dumps(payload) + "\n").encode())
        proc.stdin.flush()

    def event(self, proc, expected):
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(30), "Desktop startup timed out")
        event = json.loads(proc.stdout.readline())
        if event["event"] == "modelProgress":
            return self.event(proc, expected)
        if expected == "ready" and event["event"] == "modelError":
            self.send(proc, {"action": "skip"})
            return self.event(proc, expected)
        self.assertEqual((event["token"], event["protocol"], event["event"]), (self.token, 1, expected))
        return event

    def test_private_launch_lock_and_legacy_account(self):
        first = self.start()
        self.event(first, "setup")
        self.send(first, {"password": secrets.token_hex(20)})
        port = self.event(first, "ready")["port"]
        url = f"http://127.0.0.1:{port}/api/healthz"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with self.assertRaises(urllib.error.HTTPError) as denied:
            opener.open(url, timeout=5)
        self.assertEqual(denied.exception.code, 403)
        cookie = {"Cookie": "desktop_session=" + self.token}
        with opener.open(urllib.request.Request(url, headers=cookie), timeout=5) as response:
            self.assertEqual(json.load(response)["status"], "ok")

        second = self.start()
        self.event(second, "busy")
        # The duplicate must exit cleanly even if its parent keeps stdin open.
        self.assertEqual(second.wait(5), 0)
        self.stop(first)

        database = self.data / "learning_agent.db"
        config = self.data / "settings.json"
        legacy = json.loads(config.read_text())
        legacy.pop("desktop_protocol")
        config.write_text(json.dumps(legacy))
        with sqlite3.connect(database) as conn:
            conn.execute("UPDATE users SET role='student'")
            account = conn.execute("SELECT username, role, password_hash FROM users").fetchone()
        self.assertEqual(account[1], "student")
        for name in ("images", "subjects/law/knowledge", "agent_knowledge/alice/one/knowledge"):
            folder = self.data / name
            folder.mkdir(exist_ok=True, parents=True)
            (folder / "fixture").write_text(name)

        restarted = self.start()
        self.event(restarted, "ready")
        self.stop(restarted)
        snapshot, = (self.data / "backups").glob("before-desktop-window-*")
        for path in (database, snapshot / database.name):
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute("SELECT username, role, password_hash FROM users").fetchone(), account)
        self.assertEqual(json.loads((snapshot / "settings.json").read_text()), legacy)
        for path in self.data.glob("**/fixture"):
            if snapshot not in path.parents:
                self.assertEqual((snapshot / path.relative_to(self.data)).read_bytes(), path.read_bytes())

    def test_selected_model_is_used_by_api_and_reused_after_restart(self):
        chats = []
        tag = "qwen3.5:9b"

        class Fixture(BaseHTTPRequestHandler):
            def reply(self, data):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            def do_GET(self):
                if self.path == "/api/tags":
                    self.reply({"models": [{"name": tag}, {"name": "other:latest"}]})
                elif self.path == "/api/version":
                    self.reply({"version": "0.40.17"})
                else:
                    self.send_error(404)

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/show":
                    self.reply({"capabilities": ["completion"]})
                elif self.path == "/api/chat":
                    chats.append(payload["model"])
                    self.reply({"message": {"content": "OK"}, "done": True})
                else:
                    self.send_error(404)

            def log_message(self, *args):
                pass

        service = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        base = f"http://127.0.0.1:{service.server_port}"
        proc = self.start(base)
        self.event(proc, "setup")
        password = secrets.token_hex(20)
        self.send(proc, {"password": password})
        choice = self.event(proc, "modelChoose")
        self.assertTrue(next(o for o in choice["options"] if o["tag"] == tag)["installed"])
        self.send(proc, {"model": tag})
        self.event(proc, "ready")
        self.assertEqual(json.loads((self.data / "settings.json").read_text())["ollama_model"], tag)
        self.stop(proc)
        proc = self.start(base)
        url = "http://127.0.0.1:" + str(self.event(proc, "ready")["port"])
        self.assertEqual(chats, [tag])  # Reopen does not run another setup inference.
        import httpx
        with httpx.Client(base_url=url, cookies={"desktop_session": self.token}, trust_env=False) as client:
            login = client.post("/api/auth/login", json={"username": "admin", "password": password, "subject": "law"})
            client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["access_token"]
            self.assertEqual(client.get("/api/health").raise_for_status().json()["model"], tag)
            response = client.post("/api/chat", json={"messages": [{"role": "user", "content": "OK?"}], "use_rag": False})
            self.assertEqual(response.raise_for_status().json()["model_used"], tag)
            inventory = client.get("/api/models").raise_for_status().json()
            self.assertEqual(inventory["current"], tag)
            client.put("/api/models/current", json={"tag": "other:latest"}).raise_for_status()
            self.assertEqual(client.get("/api/health").json()["model"], "other:latest")
            response = client.post("/api/chat", json={"messages": [{"role": "user", "content": "OK?"}], "use_rag": False})
            self.assertEqual(response.raise_for_status().json()["model_used"], "other:latest")
        self.stop(proc)
        self.assertEqual(json.loads((self.data / "settings.json").read_text())["ollama_model"], "other:latest")
        proc = self.start(base)
        url = "http://127.0.0.1:" + str(self.event(proc, "ready")["port"])
        with httpx.Client(base_url=url, cookies={"desktop_session": self.token}, trust_env=False) as client:
            login = client.post("/api/auth/login", json={"username": "admin", "password": password, "subject": "law"})
            client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["access_token"]
            self.assertEqual(client.get("/api/models").json()["current"], "other:latest")
        self.assertEqual(chats, [tag, tag, "other:latest"])


if __name__ == "__main__":
    unittest.main()
