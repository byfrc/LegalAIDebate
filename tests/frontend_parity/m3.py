"""Run a client against its own loopback backend and a deterministic Ollama stand-in."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({
            "/api/tags": {"models": [{"name": "gemma4:12b"}, {"name": "fixture:1b"}]},
            "/api/version": {"version": "0.50.0"},
        }.get(self.path, {})).encode())

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()
        if self.path == "/api/show":
            self.wfile.write(b'{"capabilities":["completion","vision"]}')
            return
        if self.path != "/api/chat":
            return
        parts = [
            "**合同**", "成立，", r"公式 $x^2$。",
            "\n\n本例中，双方在2026年签订合同，出于**“真实意思表示”",
            "**的考虑，确认了**“标的物（教材）”**。\n\n### 1. 合同中的“数量”与计价方式\n\n- **数量约定**：双方约定交付**“教材225册”**，并在附件中列明每册教材的版本、单价以及交付时间，以便双方在收货时逐项核对。"
        ] if payload.get("stream") else ["OK"]
        if payload.get("stream") and "M3_LONG_REPLY" in json.dumps(payload.get("messages")):
            parts = [f"**合成章节 {i}**\n\n" + "用于确认长回答保留阅读位置。" * 14 + "\n\n"
                     for i in range(1, 21)]
        if (os.environ.get("M4_STUDIO_EXERCISE") == "1" or os.environ.get("M45_EXERCISE") == "1") and not payload.get("stream"):
            from studio_fixture import fixture_reply
            parts = [fixture_reply(payload, self.server) or "OK"]
        for i, text in enumerate(parts):
            try:
                self.wfile.write((json.dumps({"message":{"role":"assistant","content":text},
                                               "done":i==len(parts)-1},ensure_ascii=False)+"\n").encode())
                self.wfile.flush()
                time.sleep(.12)
            except OSError:
                break


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server, tempfile.TemporaryDirectory() as data:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(os.environ, LAD_ROOT=str(root), LAD_TEST_DATA=data,
                   LOCAL_OLLAMA_BASE_URL=f"http://127.0.0.1:{server.server_port}",
                   LOCAL_OLLAMA_MODEL="gemma4:12b", PYTHONUTF8="1", NO_PROXY="localhost,127.0.0.1")
        try:
            subprocess.run(sys.argv[1:],cwd=root,env=env,check=True,timeout=150)
        finally:
            server.shutdown()
