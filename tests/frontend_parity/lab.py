"""Isolated desktop verification. Serve the existing authenticated API on disposable data, mocked by default. LAD_LOCAL only sends fixture prompts to loopback Ollama."""
import asyncio
import io
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from pathlib import Path
from unittest.mock import patch

import uvicorn
from PIL import Image
from fastapi import Response
from baseline import ASSETS, DIST, ROOT, verify

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'app/backend/tests'))
from test_api_security import ApiTestBase, app, main_module, settings
from app.providers import Completion

KINDS = ("save_record", "list_records", "delete_record", "generate_text", "retrieve_knowledge", "export_text")


def imports(case, headers, raw):
    def send(op, **kwargs):
        res = case.client.post('/api/agents/import/' + op, headers=headers,
                               files={'file': ('lesson.zip', raw)}, **kwargs)
        res.raise_for_status()
        return res.json()
    info = send("preview")
    item = send("confirm", data={"ticket": info["ticket"]})
    return item['agent_id'], info['spec']


def archives():
    if os.environ.get("LAD_PORTABLE") == "1":
        from portable import archives as synthetic
        yield from synthetic()
        return
    for name, key in zip([n for n in ASSETS if n.endswith('.zip')], ['civil', 'quiz'], strict=True):
        verify(name)
        yield key, (DIST / name).read_bytes()


def fixtures(case):
    auth = {"Authorization": "Bearer " + case.register_and_login("workbench")}
    other = {"Authorization": "Bearer " + case.register_and_login("recipient")}
    pages = {}

    def add(key, aid):
        response = case.client.post('/api/conversations', headers=auth, json={'agent_id': aid})
        response.raise_for_status()
        data = response.json()
        pages[key] = {"id": data["conversation_id"], "page": data["agent_config"]["workspace"]}

    for key, raw in archives():
        aid, spec = imports(case, auth, raw)
        add(key, aid)
        if key == 'quiz':
            url = '/api/agents/' + aid
            rev = case.client.get(url, headers=auth).json()['revision']
            edited = json.loads(json.dumps(spec['workspace']))
            css = next(f for f in edited['files'] if f['path'] == 'styles.css')
            css['content'] += '\n#app { border-top: 4px solid #28725f }'
            res = case.client.patch(url, headers=auth, json=dict(name='青简 · 修订', workspace=edited,
                                     expected_revision=rev, publish=True))
            res.raise_for_status()
            version = case.client.get(url+'/share-preview', headers=auth).json()['version_id']
            exported = case.client.post(url+'/export', headers=auth, json={'version_id': version})
            exported.raise_for_status()
            _, received = imports(case, other, exported.content)
            assert received['workspace'] == edited
            pages['received'] = {'page': received['workspace']}
            if os.environ.get("LAD_PORTABLE") != "1":
                (DIST/'m1/roundtrip.zip').write_bytes(exported.content)
            add('edited', aid)

    image = io.BytesIO()
    Image.new("RGB", (8, 8), "#f6faf9").save(image, "PNG")
    uploaded = case.client.post("/api/images?purpose=agent", headers=auth,
                                files={"file": ("paper.png", image.getvalue(), "image/png")})
    uploaded.raise_for_status()
    background = uploaded.json()["image_id"]
    assert case.client.get(f"/api/agent-backgrounds/{background}", headers=other).status_code == 404
    workspace = dict(background_image_id=background, entry_html='<main><h2>合同行为分析</h2><input id="term" value="意思表示"><button id="go">运行六项操作</button><p id="out"></p></main>',
                     styles_css='main{padding:20px;color:#135f53} button,input{padding:10px} p{line-height:2}',
                     script_js=(HERE / 'actions.js').read_text(encoding="utf8"),
                     data_fields=[dict(key='title', label='概念')],
                     actions=[dict(id='op'+str(i), kind=k, label=k) for i,k in enumerate(KINDS)])
    res = case.client.post('/api/agents', headers=auth, json=dict(name='六项操作', workspace=workspace))
    res.raise_for_status()
    add('actions', res.json()['agent_id'])
    pages["stream"] = case.client.post('/api/conversations', headers=auth, json={}).json()['conversation_id']
    if os.environ.get("LAD_AUDIT") == "1":
        from app.agent_spec import WorkspacePage
        folder = "m13/model" if os.environ.get("LAD_REPLAY") == "1" else "m12/model"
        for item in sorted((DIST / folder).glob("*.json")):
            if not item.stem.replace('_','').isalnum():
                raise ValueError("Unexpected audit label")
            page = WorkspacePage.model_validate_json(item.read_text(encoding="utf8"))
            pages["audit_"+item.stem] = {"page":page.model_dump()}
        if not any(k.startswith("audit_") for k in pages):
            raise RuntimeError("No model outputs for audit")
    return pages


async def stream(**kwargs):
    for word in ['要约', '与承诺', '构成', '合同订立', '的常见过程。']:
        await asyncio.sleep(.25)
        await kwargs['on_delta'](word)
    return Completion('要约与承诺构成合同订立的常见过程。', 'fixture')


async def isolated_generate(**kwargs):
    if os.environ.get("LAD_LOCAL") != "1":
        return "本地验证响应", "fixture"
    # Only the fixed, checksum-verified prompt corpus may call this local provider.
    from app.providers import generate
    from copy import copy
    cfg = copy(kwargs['settings'])
    cfg.model_provider = 'ollama'
    cfg.ollama_base_url = 'http://127.0.0.1:11434'
    cfg.ollama_model = 'gemma4:12b'
    cfg.ollama_think = False
    cfg.ollama_num_ctx = 16384
    kwargs.update(settings=cfg)
    start = time.monotonic()
    answer, model = await generate(**kwargs)
    if not answer.strip() or model != cfg.ollama_model:
        raise ValueError("Local model did not return text")
    print(f"local model={model} chars={len(answer)} elapsed_s={time.monotonic()-start:.2f}",flush=True)
    return answer, model


def main():
    (DIST/'m1').mkdir(parents=True, exist_ok=True)
    if os.environ.get("LAD_LOCAL") == "1":
        if any(os.environ.get(k) == "1" for k in ("LAD_AUDIT","LAD_STRESS","LAD_PORTABLE")) or os.environ.get("LAD_AUTO") != "1":
            raise ValueError("Local inference is restricted to automated checks of pinned samples")
        os.environ["NO_PROXY"]="localhost,127.0.0.1"
    case = ApiTestBase()
    case.setUp()
    settings.image_dir = Path(case.temp_dir.name) / 'images'
    try:
        pages = fixtures(case)
        if len(sys.argv) == 1:
            print("PASS import, edit, publish, export, cross-account reimport, v2 and v3 snapshots")
            return
        with socket.socket() as sock, tempfile.TemporaryDirectory() as temp, \
                patch.object(main_module, 'stream_answer', stream), \
                patch.object(main_module, 'generate', isolated_generate):
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
            host = f'127.0.0.1:{port}'
            secret = secrets.token_urlsafe(40)

            from starlette.middleware.base import BaseHTTPMiddleware
            async def desktop(request, call_next):
                if (request.headers.get('host') != host or request.headers.get('origin') not in (None, 'http://'+host)
                    or not secrets.compare_digest(request.cookies.get('desktop_session',''), secret)):
                    return Response(status_code=403)
                return await call_next(request)

            config = Path(temp)/'session.json'
            config.write_text(json.dumps(dict(port=port, cookie=secret, pages=pages, local=os.environ.get("LAD_LOCAL")=="1")), encoding='utf8')
            server = uvicorn.Server(uvicorn.Config(BaseHTTPMiddleware(app, dispatch=desktop), log_level="error", ws='none', proxy_headers=False))
            thread = threading.Thread(target=server.run, kwargs={'sockets':[sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(200):
                    if server.started:
                        break
                    time.sleep(.05)
                if not server.started:
                    raise RuntimeError('Backend unavailable')
                subprocess.run(sys.argv[1:], cwd=ROOT, check=True, env=dict(os.environ, LAD_LAB=str(config)))
            finally:
                server.should_exit = True
                thread.join(5)
    finally:
        case.tearDown()


class LabConnection(sqlite3.Connection):
    """Release each fixture handle on its owning thread before Windows cleanup."""

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


if __name__ == '__main__':
    # All DB scopes here own one connection. SQLite's normal context manager
    # commits or rolls back but can keep Windows file handles alive until GC.
    with patch.object(sqlite3, 'connect', partial(sqlite3.connect, factory=LabConnection)):
        main()
