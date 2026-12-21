"""Optional Chrome regression. Run from app/backend with Playwright available to Node."""
import json
from pathlib import Path
import socket
import subprocess
from threading import Thread
import time
from unittest.mock import patch

from fastapi.staticfiles import StaticFiles
import uvicorn

from test_api_security import ApiTestBase, app, settings
from test_teaching_files import CIVIL, TIMELINE, block, tb, tf, Completion

HERE = Path(__file__).resolve().parent


async def fixture_completion(settings, messages, temperature, limit, schema):
    if schema:
        plan = tb.starter().model_dump()
        plan.update(mode="custom", choices=[])
        return Completion(json.dumps(plan, ensure_ascii=False), "test")
    prompt = messages[1]["content"]
    if "多轮验证" in prompt:
        script = CIVIL.split("<<<FILE script.js>>>\n")[1].split("\n<<<END>>>")[0]
        if "仅修复 " not in prompt:
            return Completion(CIVIL.replace("button.onclick", "const broken = ;button.onclick"), "test")
        if "script.syntax_error" in prompt or "重复失败" in prompt:
            script = "throw new Error('intentional');\n" + script
        elif "runtime.script" in prompt:
            script = script.replace("if (!term || button.disabled)", "if (button.disabled)")
        return Completion(block(tf.JS, script), "test")
    sample = CIVIL if "民法" in prompt else TIMELINE
    if "仅修复 " in prompt:
        script = sample.split("<<<FILE script.js>>>\n")[1].split("\n<<<END>>>")[0]
        sample = block(tf.JS, script)
    elif "民法" in prompt:
        sample = sample.replace("button.onclick", "throw new Error('intentional');\nbutton.onclick")
    else:
        sample = sample.replace("<<<FILE script.js>>>", "<<<FILE script.js>>>\nconst bad = ;")
    return Completion(sample, "test")


def main():
    data = ApiTestBase()
    data.setUp()
    try:
        settings.model_provider = "openai_compatible"
        data.register_and_login("workbench")
        app.mount("/", StaticFiles(directory=HERE.parents[1] / "frontend", html=True))
        with socket.socket() as sock, patch.object(tb, "complete", fixture_completion), patch("app.main.generate", return_value=("生成内容","test")):
            sock.bind(("127.0.0.1", 0))
            server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
            thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.05)
                if not server.started:
                    raise RuntimeError("Test server did not start")
                subprocess.run(["node", HERE / "teaching_browser.cjs", str(sock.getsockname()[1])],
                               check=True, timeout=60)
            finally:
                server.should_exit = True
                thread.join(5)
    finally:
        data.tearDown()


if __name__ == "__main__":
    main()
