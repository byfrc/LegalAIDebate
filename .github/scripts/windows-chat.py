"""Run the installed desktop backend with a loopback model and disposable data."""
import http.server
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import tempfile
import threading
import urllib.request


first_received = threading.Event()
completed = threading.Event()


class Model(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/api/chat" or not body.get("stream"):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for text, done in [("第一段", False), ("，第二段。", True)]:
            event = {"message": {"role": "assistant", "content": text}, "done": done}
            self.wfile.write((json.dumps(event) + "\n").encode())
            self.wfile.flush()
            if not done and not first_received.wait(20):
                return
        completed.set()


def check(root, data, model_url):
    token, password = secrets.token_hex(32), secrets.token_urlsafe(24)
    process = subprocess.Popen(
        [root / "runtime/python.exe", "-B", "-X", "utf8", root / "service/win_server.py",
         data, root / "app/frontend" if (root / "app/frontend").is_dir() else root / "frontend"], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        env=dict(os.environ, LOCAL_OLLAMA_BASE_URL=model_url),
    )

    def send(value):
        process.stdin.write((json.dumps(value) + "\n").encode())
        process.stdin.flush()

    try:
        send({"token": token, "skipModel": True})
        for line in process.stdout:
            event = json.loads(line)
            assert event["token"] == token
            if event["event"] == "setup":
                send({"password": password})
            elif event["event"] == "ready":
                break
            elif event["event"] != "modelProgress":
                raise RuntimeError(event["event"])
        else:
            raise RuntimeError("Backend exited before reporting ready")

        base = "http://127.0.0.1:" + str(event["port"])
        headers = {"Cookie": "desktop_session=" + token, "Content-Type": "application/json"}
        client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def request(path, payload=None):
            body = json.dumps(payload).encode() if payload is not None else None
            return client.open(urllib.request.Request(base + path, body, headers), timeout=35)

        assert "v" + json.load(request("/openapi.json"))["info"]["version"] == os.environ["RELEASE_TAG"]
        login = json.load(request("/api/auth/login", {"username": "admin", "password": password, "subject": "law"}))
        headers["Authorization"] = "Bearer " + login["access_token"]
        chat = json.load(request("/api/conversations", {}))["conversation_id"]
        question = {"role": "user", "content": "请分两段回答"}
        payload = {"messages": [question], "use_web_search": False, "use_rag": False, "conversation_id": chat}
        with request("/api/chat?stream=true", payload) as response:
            events = (json.loads(line) for line in response if line.strip())
            assert next(events)["type"] == "thinking"
            assert next(events)["text"] == "第一段"
            first_received.set()
            assert next(events)["text"] == "，第二段。"
            final = next(events)
            assert final["type"] == "done" and final["answer"] == "第一段，第二段。"
            assert completed.wait(2)
        history = json.load(request("/api/conversations/" + chat))["messages"]
        assert [row["content"] for row in history] == [question["content"], final["answer"]]
        with sqlite3.connect(data / "learning_agent.db") as db:
            assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        db.close()
        print("PASS: setup, login, streaming before completion, persisted history, SQLite")
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp, http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            check(Path(os.environ["LOCALAPPDATA"]) / "Programs/LegalAIDebate",
                  Path(temp), f"http://127.0.0.1:{server.server_port}")
        finally:
            server.shutdown()
