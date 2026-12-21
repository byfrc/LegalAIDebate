import io
import json
import stat
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image
from test_api_security import ApiTestBase, main_module, settings
from app import agent_package as pkg
from app.conversation_store import get_conn


class AgentShareTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        images = patch.multiple(settings, image_dir=Path(self.temp_dir.name) / "images",
                                app_environment="test", api_host="127.0.0.1",
                                auth_secret_key="isolated-agent-sharing-test-secret-32-bytes")
        images.start()
        self.addCleanup(images.stop)
        self.alice = {"Authorization": "Bearer " + self.register_and_login("share-alice")}
        self.bob = {"Authorization": "Bearer " + self.register_and_login("share-bob")}

    def post(self, path, headers=None, status=200, **kwargs):
        response = self.client.post("/api/agents" + path, headers=headers or self.alice, **kwargs)
        self.assertEqual(response.status_code, status, response.content[:400])
        return response

    def make(self, **fields):
        item = self.post("", json={"name": "模拟法庭", "instructions": "已发布指令", **fields}).json()
        self.path = "/" + item["agent_id"]
        return item

    def preview(self):
        r = self.client.get("/api/agents" + self.path + "/share-preview", headers=self.alice)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def export(self, **selection):
        return self.post(self.path + "/export", json={"version_id": self.preview()["version_id"],
                                                      **selection}).content

    def inspect(self, data, status=200):
        return self.post("/import/preview", self.bob, status, files={"file": ("a.zip", data)}).json()

    def confirm(self, data, ticket, status=200, headers=None):
        return self.post("/import/confirm", headers or self.bob, status,
                         files={"file": ("a.zip", data)}, data={"ticket": ticket}).json()

    def picture(self):
        stream = io.BytesIO()
        Image.new("RGB", (80, 80), "blue").save(stream, "PNG")
        return self.client.post("/api/images?purpose=agent", headers=self.alice,
                                files={"file": ("secret.png", stream.getvalue())}).json()["image_id"]

    def test_teaching_workspaces_are_portable_without_records(self):
        from app.teaching_builder import starter, normalize_plan, component_page
        for prompt in ("民法案例分析", "批改案例题", "多轮辩论工作台", "双栏观点对照"):
            with self.subTest(task=prompt):
                plan = normalize_plan(starter(), prompt + "，保存练习、检索资料和导出复盘")
                workspace = component_page(plan).model_dump()
                item = self.make(name=prompt, workspace=workspace, publish=True)
                def start(headers, agent_id):
                    chat = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent_id})
                    return "/api/conversations/" + chat.json()["conversation_id"] + "/workspace/actions"

                alice_path = start(self.alice, item["agent_id"])
                saved = self.client.post(alice_path, headers=self.alice, json={
                    "action_id": "save", "payload": {"data": {"exercise": "ALICE_PRIVATE", "review": "{}"}}})
                self.assertEqual(saved.status_code, 200, saved.text)
                archive = self.export()
                info = self.inspect(archive)
                self.assertNotIn("ALICE_PRIVATE", str(info))
                self.assertEqual(info["spec"]["workspace"], workspace)
                aid = self.confirm(archive, info["ticket"])["agent_id"]
                bob_path = start(self.bob, aid)
                records = self.client.post(bob_path, headers=self.bob, json={"action_id":"list","payload":{}})
                self.assertEqual(records.json()["result"]["records"], [])
                with patch.object(main_module, "generate", new_callable=AsyncMock,
                                  return_value=("仅乙的反馈", "mock")):
                    reply = self.client.post(bob_path, headers=self.bob, json={
                        "action_id":"coach","payload":{"prompt":"请反馈", "context":"乙的作答","use_rag":False}})
                self.assertEqual(reply.json()["result"]["text"], "仅乙的反馈")
                self.assertFalse(reply.json()["result"]["preview"])

    def test_cross_account_round_trip_and_snapshot(self):
        image = self.picture()
        item = self.make(workspace={"background_image_id": image, "files": [
            {"path": "index.html", "content": "<main>法律练习</main>"},
            {"path": "script.js", "content": "window.agentAction('find',{query:'合同'})"}],
            "capabilities": [{"id": "find", "kind": "retrieve_knowledge", "label": "找资料"}]})
        self.client.patch("/api/agents" + self.path, headers=self.alice, json={
            "name": "未发布草稿", "expected_revision": item["revision"]}).raise_for_status()
        for name in ("案例.txt", "私人.txt"):
            self.post(self.path + "/knowledge", files={"file": (name, (name + "合同条款违约责任").encode())})
        preview = self.preview()
        chosen = {r["name"]: r["sha256"] for r in preview["documents"] if r["name"] == "案例.txt"}
        data = self.export(documents=chosen, background=preview["background"]["sha256"])
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            raw = b"".join(z.read(n) for n in z.namelist())
            for secret in ("未发布草稿", "私人.txt", image, item["agent_id"], "share-alice", "secret.png"):
                self.assertNotIn(secret.encode(), raw)
        info = self.inspect(data)
        self.assertEqual(info["permissions"], ["检索资料"])
        self.assertEqual(self.client.get("/api/agents", headers=self.bob).json(), [])
        created = self.confirm(data, info["ticket"])
        aid = created["agent_id"]
        self.assertNotEqual(aid, item["agent_id"])
        again = self.confirm(data, info["ticket"])
        self.assertEqual(again, {"existing": True, "agent_id": aid})
        url = "/api/agents/" + aid
        imported = self.client.get(url, headers=self.bob).json()
        self.assertEqual(imported["file_count"], 1)
        self.assertEqual(imported["imported_version"], 1)
        self.assertNotEqual(imported["published_version_id"], item["published_version_id"])
        new_image = imported["workspace"]["background_image_id"]
        self.assertNotEqual(image, new_image)
        for who, expected in [(self.alice, 404), (self.bob, 200)]:
            self.assertEqual(self.client.get("/api/agent-backgrounds/" + new_image, headers=who).status_code, expected)
        chat = self.client.post("/api/conversations", headers=self.bob, json={"agent_id": aid}).json()
        self.assertEqual(chat["agent_config"]["imported_version"], 1)
        cid = chat["conversation_id"]
        action = self.client.post(f"/api/conversations/{cid}/workspace/actions", headers=self.bob,
                                  json={"action_id": "find", "payload": {"query": "合同条款"}})
        self.assertEqual(action.status_code, 200, action.text)
        self.assertIn("案例.txt", action.text)
        with patch.object(main_module, "generate", new_callable=AsyncMock,
                          return_value=("答复", "mock")) as generate:
            reply = self.client.post("/api/chat", headers=self.bob, json={
                "conversation_id": cid, "use_rag": False, "messages": [{"role": "user", "content": "你好"}]})
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertIn("已发布指令", generate.await_args.kwargs["messages"][0]["content"])
        self.client.patch(url, headers=self.bob, json={
            "name": "独立修改", "expected_revision": imported["revision"], "publish": True}).raise_for_status()
        self.assertEqual(self.preview()["spec"]["name"], "模拟法庭")
        history = self.client.get("/api/conversations/" + cid, headers=self.bob).json()
        self.assertEqual(history["agent_config"]["name"], "模拟法庭")
        self.assertEqual(self.confirm(data, info["ticket"])["agent_id"], aid)

    def test_legacy_without_attachments_and_reimport_after_delete(self):
        for fields in ({}, {"workspace": {"entry_html": "<div>hi</div>", "background_image_id": self.picture()}}):
            self.make(**fields)
            data = self.export()
            self.assertEqual(data, self.export())
            info = self.inspect(data)
            self.assertIsNone(info["background"])
            self.assertNotIn("background_image_id", info["spec"]["workspace"] or {})
            ticket = info["ticket"]
            self.confirm(data, ticket, 409, self.alice)
            self.confirm(data + b"x", ticket, 409)
            aid = self.confirm(data, ticket)["agent_id"]
            copy = self.post("/" + aid + "/copy", self.bob, json={"name": "副本"}).json()
            self.assertEqual(copy["imported_version"], 1)
            self.client.delete("/api/agents/" + aid, headers=self.bob).raise_for_status()
            self.assertNotEqual(self.confirm(data, ticket)["agent_id"], aid)

    def test_access_and_changed_files(self):
        self.make(publish=False)
        url = "/api/agents" + self.path + "/share-preview"
        for headers, status in [({}, 401), (self.bob, 404), (self.alice, 409)]:
            self.assertEqual(self.client.get(url, headers=headers).status_code, status)
        self.make()
        self.post(self.path + "/knowledge", files={"file": ("a.md", b"first text")})
        info = self.preview()
        self.post(self.path + "/knowledge", files={"file": ("a.md", b"new content")})
        self.post(self.path + "/export", status=409, json={"version_id": info["version_id"],
                  "documents": {"a.md": info["documents"][0]["sha256"]}})
        self.post(self.path + "/export", status=422, json={"version_id": info["version_id"],
                  "documents": {"../a.md": "invalid"}})
        self.assertEqual(self.inspect(self.export())["documents"], [])

    def test_reject_damaged_or_incompatible_packages(self):
        self.make()
        data = self.export()
        self.inspect(b"wrong", 422)
        with zipfile.ZipFile(io.BytesIO(data)) as source:
            original = {n: source.read(n) for n in source.namelist()}
        for path in ("../evil.txt", "assets/legalai/knowledge/CON.md", "assets/legalai/knowledge/abc.txt",
                     pkg.CONFIG, pkg.MANIFEST, "symlink"):
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as z:
                for name, content in original.items():
                    z.writestr(name, b"{}" if name == path else content)
                if path == "symlink":
                    link = zipfile.ZipInfo(pkg.DOCS + "link.txt")
                    link.external_attr = (stat.S_IFLNK | 0o777) << 16
                    z.writestr(link, b"abc")
                elif path not in original:
                    z.writestr(path, b"test")
            self.inspect(output.getvalue(), 422)
        spec = pkg.AgentSpec(name="测试")
        self.inspect(pkg.pack(spec, "other", 1, {}, None), 403)
        self.assertEqual(self.client.get("/api/agents", headers=self.bob).json(), [])

    def test_failed_write_rolls_back_and_allows_retry(self):
        self.make(workspace={"entry_html": "<main>练习</main>", "background_image_id": self.picture()})
        self.post(self.path + "/knowledge", files={"file": ("cases.md", b"exercise one")})
        info = self.preview()
        data = self.export(documents={"cases.md": info["documents"][0]["sha256"]},
                           background=info["background"]["sha256"])
        ticket = self.inspect(data)["ticket"]
        with patch("app.agent_store.initialize_version", side_effect=OSError("disk full")), \
                self.assertLogs("app.agent_share", "ERROR"):
            self.confirm(data, ticket, 500)
        with get_conn(settings.conversation_db_path) as conn:
            for table in ("agents", "agent_imports", "image_attachments"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table} WHERE owner_username='share-bob'").fetchone()[0], 0)
        self.assertEqual(len(list(settings.agent_knowledge_dir.rglob("cases.md"))), 1)
        self.assertFalse(self.confirm(data, ticket)["existing"])

    def test_index_failure_and_interrupted_retry(self):
        from app import agent_share
        from app.auth import AuthSession
        from app.agent_rag import AgentRAGManager

        self.make(workspace={"entry_html": "<div>练习</div>", "background_image_id": self.picture()})
        self.post(self.path + "/knowledge", files={"file": ("exercise.md", b"practice text")})
        info = self.preview()
        data = self.export(documents={"exercise.md": info["documents"][0]["sha256"]},
                           background=info["background"]["sha256"])
        ticket = self.inspect(data)["ticket"]
        with patch("app.rag.HybridRAGEngine.rebuild", side_effect=ValueError("invalid document")):
            self.confirm(data, ticket, 422)
        self.assertEqual(self.client.get("/api/agents", headers=self.bob).json(), [])
        # Simulate termination between staging the background and publishing the agent.
        user = AuthSession("share-bob", "student", "law", 0)
        with patch("app.agent_share.create_agent", side_effect=SystemExit), self.assertRaises(SystemExit):
            agent_share._import(settings, AgentRAGManager(settings), user, pkg.digest(data),
                                *agent_share._inspect(settings, user, data))
        with get_conn(settings.conversation_db_path) as conn:
            pending = conn.execute("SELECT * FROM agent_import_staging").fetchone()
        staged = settings.image_dir / (pending["image_id"] + ".jpg")
        self.assertTrue(staged.exists())
        self.assertFalse(self.confirm(data, ticket)["existing"])
        self.assertFalse(staged.exists())
        self.assertEqual(len(list(settings.agent_knowledge_dir.rglob("exercise.md"))), 2)
        with get_conn(settings.conversation_db_path) as conn:
            self.assertIsNone(conn.execute("SELECT * FROM agent_import_staging").fetchone())

    def test_personal_models_are_not_shared(self):
        import httpx
        from app import personal_api
        self.addCleanup(personal_api._sessions.clear)
        calls = []

        def respond(request):
            calls.append(request.headers["authorization"])
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        def connect(headers, key):
            r = self.client.post("/api/personal/deepseek/connect", headers=headers, json={"key": key, "stream": False})
            r.raise_for_status()
            return dict(provider="deepseek", confirmed=True, handle=r.json()["handle"])

        original = httpx.AsyncClient
        with patch("app.providers.httpx.AsyncClient",
                   side_effect=lambda **kw: original(transport=httpx.MockTransport(respond), **kw)):
            first = connect(self.alice, "sk-test-owner-only")
            self.make()
            data = self.export()
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                content = b"".join(z.read(n) for n in z.namelist())
            self.assertNotIn(first["handle"].encode(), content)
            self.assertNotIn(b"sk-test-owner-only", content)
            aid = self.confirm(data, self.inspect(data)["ticket"])["agent_id"]
            self.assertEqual(calls, ["Bearer sk-test-owner-only"])
            cid = self.client.post("/api/conversations", headers=self.bob,
                                   json={"agent_id": aid}).json()["conversation_id"]
            question = {"conversation_id": cid, "use_rag": False,
                        "messages": [{"role": "user", "content": "请回答"}]}
            refused = self.client.post("/api/chat", headers=self.bob, json=dict(question, cloud=first))
            self.assertEqual(refused.status_code, 409)
            second = connect(self.bob, "sk-test-recipient-only")
            self.client.post("/api/chat", headers=self.bob, json=dict(question, cloud=second)).raise_for_status()
            self.assertEqual(calls, ["Bearer sk-test-owner-only"] + ["Bearer sk-test-recipient-only"] * 2)

    def test_archive_limits_unknown_version_and_unsupported_action(self):
        self.make()
        with zipfile.ZipFile(io.BytesIO(self.export())) as z:
            parts = {n: z.read(n) for n in z.namelist()}

        def archive(files):
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as target:
                for name, content in files.items():
                    target.writestr(name, content)
            return output.getvalue()

        manifest = json.loads(parts[pkg.MANIFEST])
        self.inspect(archive({**parts, pkg.MANIFEST: json.dumps(dict(manifest, version=99))}), 422)
        self.inspect(archive({**parts, **{pkg.DOCS + str(i) + ".txt": b"x" for i in range(34)}}), 422)
        bad = json.dumps({"name": "test", "workspace": {"entry_html": "<main>test</main>",
                          "actions": [{"id": "x", "label": "调用", "kind": "unsupported"}]}}).encode()
        for item in manifest["resources"]:
            if item["path"] == pkg.CONFIG:
                item.update(size=len(bad), sha256=pkg.digest(bad))
        self.inspect(archive({**parts, pkg.CONFIG: bad, pkg.MANIFEST: json.dumps(manifest)}), 422)
