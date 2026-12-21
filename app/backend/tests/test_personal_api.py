import json
from unittest.mock import patch, MagicMock

import httpx

from test_api_security import ApiTestBase, settings
from app import personal_api


class PersonalAPITests(ApiTestBase):
    def setUp(self):
        super().setUp()
        config = patch.multiple(settings, app_environment="test", api_host="127.0.0.1",
                                auth_secret_key="isolated-test-signing-secret-32-bytes")
        config.start()
        self.addCleanup(config.stop)
        self.headers = {"Authorization": "Bearer " + self.register_and_login("cloud-user")}
        self.key = "sk-example-test-only"
        self.calls = []
        self.status = 200
        self.cid = self.post("/conversations", {}).json()["conversation_id"]
        self.payload = {"conversation_id": self.cid, "messages": [{"role": "user", "content": "私密问题"}]}
        original = httpx.AsyncClient
        def create(**kwargs):
            return original(transport=httpx.MockTransport(self.respond), **kwargs)
        mock = patch("app.providers.httpx.AsyncClient", side_effect=create)
        mock.start()
        self.addCleanup(mock.stop)
        self.addCleanup(personal_api._sessions.clear)

    def post(self, path, body, headers=None):
        return self.client.post("/api" + path, json=body, headers=headers or self.headers)

    def respond(self, request):
        if request.method == "GET":
            self.calls.append((request, None))
            if self.status != 200:
                return httpx.Response(self.status, text=self.key)
            if "page_no" in request.url.params:
                page = request.url.params["page_no"]
                return httpx.Response(200, json={"output": {
                    "page_size": 1, "total": 2, "models": [{"model": "qwen-" + page}]}})
            return httpx.Response(200, json={"data": [
                {"id": "New-model:1"}, {"id": "New-model:1"}, {"id": "https://bad"},
                {"id": self.key}, {"id": "image-gen", "output_modalities": ["image"]}]})
        body = json.loads(request.content)
        self.calls.append((request, body))
        if self.status != 200:
            return httpx.Response(self.status, text=self.key)
        if body.get("stream"):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"回答"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    def test_studio_trial_forwards_history_only_if_authorized(self):
        cloud = self.connect()
        body = dict(cloud=cloud, prompt="试用提问", role="教师", instructions="引用我的答案", response_style="简洁",
                    history=[dict(user="历史问题", assistant="历史回答")])
        before = len(self.calls)
        for history in (False, True):
            cloud["history"] = history
            result = self.post("/agents/teaching/trial", body)
            self.assertEqual(result.status_code, 200, result.text)
            sent = str(self.calls[-1][1]["messages"])
            self.assertEqual("历史问题" in sent, history)
            self.assertEqual("历史回答" in sent, history)
            self.assertIn("试用提问", sent)
        self.status = 429
        result = self.post("/agents/teaching/trial", body)
        self.assertNotIn(self.key, result.text)
        self.assertEqual(len(self.calls), before + 3)

    def test_teaching_plan_and_page_never_retry_a_billable_completion(self):
        from app.teaching_builder import starter
        cloud = self.connect()
        plan = starter()
        plan.mode = "custom"
        body = {"prompt": "创建教学页面", "cloud": cloud}
        before = len(self.calls)
        response = self.post("/agents/teaching/plan", body)
        self.assertEqual(response.json()["detail"]["code"], "format")
        self.assertEqual(len(self.calls), before + 1)
        body["plan"] = plan.model_dump()
        self.assertEqual(self.post("/agents/teaching/base", body).status_code, 200)
        self.assertEqual(len(self.calls), before + 1)
        self.status = 429
        failure = self.post("/agents/teaching/page", body)
        self.assertEqual(failure.json()["detail"]["code"], "provider")
        self.assertNotIn(self.key, failure.text)
        self.assertEqual(len(self.calls), before + 2)

    def test_glm_explanation_build_and_local_recovery(self):
        from app.teaching_builder import starter, TeachingPage
        cloud = self.connect("glm")
        original = self.respond
        plan = starter()
        plan.mode = "custom"
        plan.title = "民法概念讲解助教"
        answer = plan.model_dump_json()

        def serve(request):
            original(request)
            if self.calls[-1][1].get("stream"):
                data = json.dumps({"choices": [{"delta": {"content": answer}}]})
                return httpx.Response(200, text=f"data: {data}\n\ndata: [DONE]\n\n")
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        self.respond = serve
        before = len(self.calls)
        body = {"prompt": "我需要制作一个能够讲解民法概念的助教。工作台左侧输入民法概念，右侧输出该概念出自的法条与详细讲解",
                "cloud": cloud}
        response = self.post("/agents/teaching/plan", dict(body, guided=True))
        self.assertEqual(response.status_code, 200, response.text)
        body["plan"] = response.json()["plan"]
        self.assertEqual(body["plan"]["mode"], "explain")
        self.assertFalse(response.json()["guidance"]["ask"])
        for stage in ("base", "page"):
            result = self.post("/agents/teaching/" + stage, body)
            self.assertEqual(result.status_code, 200, result.text)
        markup = result.json()["spec"]["workspace"]["files"][0]["content"]
        self.assertIn("民法概念", markup)
        self.assertIn("相关法条与详细讲解", markup)
        self.assertEqual(len(self.calls), before + 1)
        body["plan"]["mode"] = "custom"
        page = TeachingPage(entry_html="<main>测试</main>", styles_css="main{margin:0}",
                            script_js="const privateSource = ;", capabilities=[], summary="测试")
        answer = page.model_dump_json()
        with self.assertLogs("app.teaching_builder", level="WARNING") as messages:
            failure = self.post("/agents/teaching/page", body)
        self.assertEqual(failure.json()["detail"]["code"], "script.syntax_error")
        self.assertIn(failure.json()["detail"]["diagnostic"], str(messages.output))
        self.assertNotIn("privateSource", failure.text + str(messages.output))
        self.assertNotIn(self.key, str(messages.output))
        self.assertEqual(len(self.calls), before + 2)
        body["plan"]["mode"] = "explain"
        self.assertEqual(self.post("/agents/teaching/page", body).status_code, 200)
        self.assertEqual(len(self.calls), before + 2)
        body["plan"]["mode"] = "custom"
        page.script_js = "const label = '法条\n讲解';"
        answer = page.model_dump_json()
        result = self.post("/agents/teaching/page", body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(self.calls), before + 3)
        self.assertIn(r"法条\n讲解", result.json()["spec"]["workspace"]["files"][2]["content"])

    def test_glm_file_retry_is_explicit_and_only_requests_the_broken_file(self):
        from app.teaching_builder import starter
        from test_teaching_files import CIVIL, block
        cloud = self.connect("glm")
        original = self.respond
        answer = CIVIL.replace("button.onclick", "const broken = ;\nbutton.onclick")

        def serve(request):
            original(request)
            if self.calls[-1][1].get("stream"):
                chunk = json.dumps({"choices": [{"delta": {"content": answer}}]})
                return httpx.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

        self.respond = serve
        before = len(self.calls)
        body = dict(plan={**starter().model_dump(), "mode": "custom"}, prompt="自定义民法讲解", cloud=cloud)
        error = self.post("/agents/teaching/page", body).json()["detail"]
        self.assertEqual(error["recovery"]["targets"], ["script.js"])
        self.assertEqual(len(self.calls), before + 1)
        self.assertNotIn("response_format", self.calls[-1][1])
        body["resume"] = error["recovery"]["token"]
        answer = block("script.js", CIVIL.split("<<<FILE script.js>>>\n")[1].split("\n<<<END>>>")[0])
        result = self.post("/agents/teaching/page", body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(self.calls), before + 2)
        system, user = self.calls[-1][1]["messages"]
        self.assertIn("<<<FILE script.js>>>", system["content"])
        self.assertNotIn("<<<FILE index.html>>>", system["content"])
        self.assertNotIn("grid-template-columns", str(user))
        self.assertNotIn(body["resume"], str(user))
        self.assertNotIn(self.key, result.text + str(user))

    def test_studio_edits_only_send_page_context_and_never_retry_personal_api(self):
        cloud = self.connect()
        spec = dict(name="工作台", instructions="隐藏的助手指令",
                    workspace={"entry_html": "<main>测试页面</main>", "script_js": "const existing = 1;"})
        for prompt in ["修改背景色", "改写原有标题", "修改点击逻辑"]:
            before = len(self.calls)
            result = self.post("/agents/teaching/patch", dict(prompt=prompt, spec=spec, cloud=cloud))
            self.assertEqual(result.status_code, 502, result.text)
            self.assertEqual(len(self.calls), before + 1)
            sent = str(self.calls[-1][1]["messages"])
            self.assertIn("测试页面", sent)
            self.assertNotIn("隐藏的助手指令", sent)
            self.assertEqual("const existing" in sent, prompt == "修改点击逻辑")
            self.assertNotIn(self.key, result.text)
            self.assertNotIn("测试页面", result.text)
        before = len(self.calls)
        failure = self.post("/agents/teaching/patch", dict(prompt="改助教指令", spec=spec, cloud=cloud))
        self.assertEqual(failure.status_code, 502)
        self.assertIn("隐藏的助手指令", str(self.calls[-1][1]["messages"]))
        self.assertNotIn("测试页面", str(self.calls[-1][1]["messages"]))
        denied = self.post("/agents/teaching/patch", dict(prompt="改标题", spec=spec, cloud=cloud, repair_issue="style"))
        self.assertEqual(denied.status_code, 422)
        self.assertEqual(len(self.calls), before + 1)

    def connect(self, provider="deepseek", **opts):
        response = self.post(f"/personal/{provider}/connect", {"key": self.key, **opts})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(self.key, response.text)
        self.assertEqual(self.calls[-1][1]["messages"], [{"role": "user", "content": "请只回复 OK"}])
        return {"confirmed": True, "provider": provider, "handle": response.json()["handle"]}

    def test_providers_and_history(self):
        for provider, (_, base, model) in personal_api.SERVICES.items():
            cloud = self.connect(provider)
            r = self.post("/chat?stream=true", dict(self.payload, cloud=cloud))
            events = [json.loads(line) for line in r.text.splitlines() if line]
            self.assertEqual(events[-1]["type"], "done", events)
            self.assertEqual(events[-1]["model_used"], provider + "/" + model)
            req, body = self.calls[-1]
            self.assertEqual(str(req.url), base + "/chat/completions")
            self.assertEqual(req.headers["authorization"], "Bearer " + self.key)
            self.assertEqual(body["model"], model)
            self.assertEqual(len(body["messages"]), 2)
            self.assertEqual(events[-1]["evidence"], [])
        self.assertNotIn(self.key.encode(), settings.conversation_db_path.read_bytes())
        self.post("/chat", dict(self.payload, cloud=dict(cloud, history=True)))
        self.assertGreater(len(self.calls[-1][1]["messages"]), 2)
        self.assertEqual(len(self.calls), 7)

    def test_invalid_isolation_disconnect_and_images(self):
        cloud = self.connect()
        other = {"Authorization": "Bearer " + self.register_and_login("cloud-other")}
        for choice, headers in [(cloud, other), (dict(cloud, provider="glm"), self.headers),
                                (dict(cloud, confirmed=False), self.headers)]:
            self.assertGreaterEqual(self.post("/chat", dict(self.payload, cloud=choice), headers).status_code, 400)
        body = dict(self.payload, cloud=cloud, messages=[{"role":"user","content":"a","image_ids":["x"]}])
        self.assertEqual(self.post("/chat", body).status_code, 422)
        self.post("/personal/deepseek/disconnect", cloud)
        self.assertEqual(self.post("/chat", dict(self.payload, cloud=cloud)).status_code, 409)
        self.assertEqual(len(self.calls), 1)

    def test_no_retry_no_echo(self):
        cloud = self.connect()
        for status in (401, 402, 403, 429, 500):
            self.status = status
            r = self.post("/chat", dict(self.payload, cloud=cloud))
            self.assertEqual(r.status_code, 502)
            self.assertNotIn(self.key, r.text)
        self.assertEqual(len(self.calls), 6)
        r = self.post("/personal/glm/connect", {"key": self.key})
        self.assertNotIn(self.key, r.text)
        self.assertEqual(r.status_code, 502)

    def test_vault(self):
        store = MagicMock()
        with patch.object(personal_api, "vault", return_value=store):
            first = self.connect(remember=True)
            store.set_password.assert_called_once()
            store.get_password.return_value = self.key
            cloud = self.connect(saved=True)
            self.assertNotEqual(first, cloud)
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=first)).status_code, 409)
            self.post("/personal/deepseek/forget", {})
            store.delete_password.assert_called_once()
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=cloud)).status_code, 409)
        with patch.object(personal_api, "vault", side_effect=RuntimeError(self.key)):
            r = self.post("/personal/glm/connect", {"key": self.key, "remember": True})
            self.assertEqual(r.status_code, 503)
            self.assertNotIn(self.key, r.text)

    def test_temporary_key_needs_model_selection_and_cannot_overwrite_vault(self):
        with patch.object(personal_api, "vault") as vault:
            original = self.connect("glm", remember=True)
            vault.reset_mock()
            temporary_key = self.key + "-temporary"
            result = self.post("/personal/glm/temporary", {"key": temporary_key})
            self.assertEqual(result.status_code, 200)
            self.assertNotIn(self.key, result.text)
            pending = dict(original, handle=result.json()["handle"])
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=pending)).status_code, 409)
            self.assertEqual(self.post("/personal/qwen/models", pending).status_code, 409)
            self.assertEqual(self.post("/personal/glm/models", pending).status_code, 200)
            self.assertEqual(self.calls[-1][0].headers["authorization"], "Bearer " + temporary_key)
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=original)).status_code, 200)
            self.assertEqual(self.calls[-1][0].headers["authorization"], "Bearer " + self.key)
            activated = self.post("/personal/glm/activate", dict(pending, model="glm-test", remember=True))
            self.assertEqual(activated.status_code, 200)
            cloud = dict(original, handle=activated.json()["handle"])
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=cloud)).status_code, 200)
            self.assertEqual(self.calls[-1][0].headers["authorization"], "Bearer " + temporary_key)
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            self.assertNotIn(temporary_key, personal_api._profile_path(settings, "cloud-user").read_text())
            vault.assert_not_called()

    def test_cancel_temporary_key_invalidates_pending_handle(self):
        result = self.post("/personal/deepseek/temporary", {"key": self.key}).json()
        self.post("/personal/deepseek/disconnect", result)
        self.assertEqual(self.post("/personal/deepseek/activate", result).status_code, 409)
        self.assertFalse(self.calls)

    def test_manage_keys_independently_across_regions_and_accounts(self):
        passwords = {}
        store = MagicMock()
        store.set_password.side_effect = lambda service, user, key: passwords.update({(service, user): key})
        store.get_password.side_effect = lambda service, user: passwords.get((service, user))
        store.delete_password.side_effect = lambda service, user: passwords.pop((service, user))
        other = {"Authorization": "Bearer " + self.register_and_login("keys-other")}

        def listed(headers=None):
            result = self.client.get("/api/personal/keys", headers=headers or self.headers)
            self.assertEqual(result.status_code, 200)
            self.assertNotIn(self.key, result.text)
            self.assertNotIn("model", result.text)
            return result.json()["saved"]

        with patch.object(personal_api, "vault", return_value=store):
            self.assertEqual(listed(), [])
            areas = [("deepseek", "", ""), ("glm", "", ""), ("glm", "international", ""),
                     ("qwen", "cn-beijing", ""), ("qwen", "us-east-1", "example-team")]
            for provider, region, workspace in areas:
                body = dict(region=region, workspace=workspace, key=self.key + str(len(passwords)))
                result = self.post(f"/personal/{provider}/save", body)
                self.assertEqual(result.json(), {"ok": True})
                self.assertEqual(self.post(f"/personal/{provider}/save", body).status_code, 409)
            self.assertCountEqual(listed(), [dict(provider=p, region=r, workspace=w) for p, r, w in areas])
            self.assertEqual(listed(other), [])
            self.assertEqual(self.calls, [])
            self.assertNotIn(self.key, personal_api._profile_path(settings, "cloud-user").read_text())
            shortcuts = self.client.get("/api/personal/profiles", headers=self.headers).json()
            self.assertEqual(shortcuts["models"], [])
            self.assertEqual(len(shortcuts["targets"]), len(areas))
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            result = self.post("/personal/glm/activate", dict(saved=True, remember=True, model="glm-4.7-flash"))
            cloud = dict(provider="glm", confirmed=True, handle=result.json()["handle"])
            self.post("/personal/glm/save", dict(key=self.key + "-new", replace=True))
            self.post("/personal/glm/forget", {"region": "international"})
            self.assertEqual(len(listed()), 4)
            self.assertEqual(self.post("/personal/restore", {}).json()["model"], "glm-4.7-flash")
            self.assertEqual(self.calls, [])
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=cloud)).status_code, 200)
            self.assertEqual(self.calls[-1][0].headers["authorization"], "Bearer " + self.key + "-new")
            self.post("/personal/glm/forget", {})
            self.assertEqual(self.post("/chat", dict(self.payload, cloud=cloud)).status_code, 409)
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            self.assertEqual(len(listed()), 3)

    def test_keys_require_local_auth_and_never_echo_secrets(self):
        path = "/api/personal/keys"
        with patch.object(personal_api, "vault", side_effect=RuntimeError(self.key)) as vault:
            self.assertEqual(self.client.get(path).status_code, 401)
            with patch.object(settings, "api_host", "0.0.0.0"):
                self.assertEqual(self.client.get(path, headers=self.headers).status_code, 403)
                self.assertEqual(self.post("/personal/glm/save", {"key": self.key}).status_code, 403)
            for invalid in [{"key": [self.key]}, {"key": self.key, "workspace": self.key}, {"saved": True}]:
                self.assertEqual(self.post("/personal/qwen/save", invalid).status_code, 400)
            vault.assert_not_called()
            for response in (self.client.get(path, headers=self.headers),
                             self.post("/personal/glm/save", {"key": self.key})):
                self.assertEqual(response.status_code, 503)
                self.assertNotIn(self.key, response.text)
            self.assertEqual(self.calls, [])

    def test_three_saved_providers_switch_without_probes_and_route_with_their_own_key(self):
        secrets = {}
        store = MagicMock()
        store.set_password.side_effect = lambda service, user, key: secrets.update({(service, user): key})
        store.get_password.side_effect = lambda service, user: secrets.get((service, user))
        store.delete_password.side_effect = lambda service, user: secrets.pop((service, user))

        def profiles(headers=None):
            r = self.client.get("/api/personal/profiles", headers=headers or self.headers)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(self.key, r.text)
            self.assertNotIn("handle", r.text)
            return r.json()["models"]

        other = {"Authorization": "Bearer " + self.register_and_login("multi-other")}
        targets = {"deepseek": {}, "qwen": {"region": "us-east-1", "workspace": "my-space"},
                   "glm": {"region": "international"}}
        with patch.object(personal_api, "vault", return_value=store):
            for id, target in targets.items():
                r = self.post(f"/personal/{id}/activate", dict(target, key=self.key + id, remember=True, model=id + "-1"))
                self.assertEqual(r.status_code, 200)
                self.assertNotIn(self.key, r.text)
            self.assertEqual(len(secrets), 3)
            self.assertNotIn(self.key, personal_api._profile_path(settings, "cloud-user").read_text())
            self.assertEqual(profiles(other), [])
            self.assertEqual(self.post("/personal/glm/activate", dict(targets["glm"], saved=True), other).status_code, 404)
            personal_api._sessions.clear()
            self.assertEqual(self.post("/personal/restore", {}).json()["model"], "glm-1")
            self.assertEqual(self.calls, [])
            self.assertEqual(len(profiles()), 3)
            for row in profiles()[::-1]:
                id = row["provider"]
                n = len(self.calls)
                r = self.post(f"/personal/{id}/activate", dict(row, saved=True, remember=True))
                self.assertEqual(len(self.calls), n)
                cloud = {"confirmed": True, "provider": id, "handle": r.json()["handle"]}
                answer = self.post("/chat", dict(self.payload, cloud=cloud))
                self.assertEqual(answer.json()["model_used"], id + "/" + row["model"])
                self.assertEqual(self.calls[-1][0].headers["authorization"], "Bearer " + self.key + id)
            self.assertEqual(len(profiles()), 3)
            self.assertEqual(self.post("/personal/glm/activate", dict(saved=True, remember=True)).status_code, 404)
            self.assertEqual(self.post("/personal/restore", {}).json()["model"], "glm-1")
            self.post("/personal/glm/activate", dict(targets["glm"], saved=True, model="glm-2", remember=True))
            self.assertEqual(len(profiles()), 4)
            self.post("/personal/local", {})
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            self.assertEqual(len(profiles()), 4)
            self.post("/personal/glm/activate", dict(targets["glm"], saved=True, model="glm-2", remember=True))
            self.post("/personal/glm/forget", targets["glm"])
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            self.assertEqual({row["provider"] for row in profiles()}, {"deepseek", "qwen"})
            self.assertEqual(len(secrets), 2)
            self.assertEqual(len(self.calls), 3)

    def test_legacy_profile_upgrade_and_shortcut_access(self):
        path = personal_api._profile_path(settings, "cloud-user")
        path.parent.mkdir(exist_ok=True)
        legacy = dict(provider="glm", region="", workspace="", model="glm-4.6v-flash", stream=False)
        path.write_text(json.dumps(legacy))
        with patch.object(personal_api, "vault") as vault:
            vault.return_value.get_password.return_value = self.key
            self.assertEqual(self.post("/personal/restore", {}).json()["model"], legacy["model"])
            self.assertEqual(self.post("/personal/qwen/activate", {"key": self.key, "remember": True}).status_code, 200)
            self.assertEqual(personal_api._profiles(settings, "cloud-user")[1][1], legacy)
            self.assertEqual(self.client.get("/api/personal/profiles").status_code, 401)
            with patch.object(settings, "api_host", "0.0.0.0"):
                self.assertEqual(self.client.get("/api/personal/profiles", headers=self.headers).status_code, 403)
                self.assertEqual(self.post("/personal/glm/activate", {"saved": True}).status_code, 403)
            for bad in ({"model": self.key}, {"region": "invalid"}, {"model": "https://elsewhere"}):
                result = self.post("/personal/glm/activate", dict(bad, saved=True, remember=True))
                self.assertEqual(result.status_code, 400)
                self.assertNotIn(self.key, result.text)
            self.assertEqual(self.calls, [])

    def test_restore_after_restart_without_billable_probe(self):
        store = MagicMock()
        store.get_password.return_value = self.key
        other = {"Authorization": "Bearer " + self.register_and_login("another-user")}
        with patch.object(personal_api, "vault", return_value=store):
            for provider, region, workspace in (("qwen", "us-east-1", "example-space"),
                                                ("glm", "international", ""), ("glm", "", ""), ("deepseek", "", "")):
                opts = dict(model="My-model.v2", region=region, workspace=workspace, stream=False)
                original = self.connect(provider, remember=True, **opts)
                profile = personal_api._profile(settings, "cloud-user")
                self.assertEqual(profile, dict(opts, provider=provider))
                self.assertNotIn(self.key, json.dumps(profile))
                personal_api._sessions.clear()
                count = len(self.calls)
                self.assertFalse(self.post("/personal/restore", {}, other).json()["active"])
                restored = self.post("/personal/restore", {})
                self.assertNotIn(self.key, restored.text)
                self.assertEqual(len(self.calls), count)
                data = restored.json()
                self.assertTrue(data["active"])
                self.assertNotEqual(data["handle"], original["handle"])
                for name, value in profile.items():
                    self.assertEqual(data[name], value)
                self.assertEqual(store.get_password.call_args.args, store.set_password.call_args.args[:2])
                cloud = dict(original, handle=data["handle"])
                result = self.post("/chat", dict(self.payload, cloud=cloud))
                self.assertEqual(result.json()["model_used"], provider + "/My-model.v2")
                self.assertNotIn("stream", self.calls[-1][1])
                self.assertEqual(self.calls[-1][0].url, self.calls[-2][0].url)
                self.post(f"/personal/{provider}/disconnect", cloud)
                self.assertTrue(self.post("/personal/restore", {}).json()["active"])

    def test_persistent_switch_failure_temporary_local_and_forget(self):
        store = MagicMock()
        store.get_password.return_value = self.key
        with patch.object(personal_api, "vault", return_value=store):
            cloud = self.connect("glm", remember=True)
            result = self.post("/personal/glm/connect", dict(cloud, model="glm-4.6v-flash", remember=True))
            self.assertEqual(result.status_code, 200)
            store.set_password.assert_called_once()
            self.status = 403
            self.assertEqual(self.post("/personal/qwen/connect", {"key": self.key, "remember": True}).status_code, 502)
            self.assertEqual(self.post("/personal/restore", {}).json()["model"], "glm-4.6v-flash")
            self.status = 200
            self.post("/personal/glm/forget", {"region": "international"})
            self.assertTrue(self.post("/personal/restore", {}).json()["active"])
            self.assertTrue(self.post("/personal/local", {}).json()["ok"])
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            self.connect("glm", saved=True, remember=True)
            store.set_password.assert_called_once()
            self.connect("qwen", remember=False)
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            self.connect("glm", saved=True, remember=True)
            self.post("/personal/glm/forget", {})
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])

    def test_selecting_installed_local_model_disables_restore(self):
        with patch.object(personal_api, "vault") as vault:
            self.connect("glm", remember=True)
            with patch("app.main.local_models.select", return_value={"current": "gemma4:12b"}):
                result = self.client.put("/api/models/current", headers=self.headers, json={"tag": "gemma4:12b"})
                self.assertEqual(result.status_code, 200)
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            vault.return_value.delete_password.assert_not_called()

    def test_restore_requires_local_login_and_available_vault(self):
        with patch.object(personal_api, "vault") as vault:
            self.assertFalse(self.post("/personal/restore", {}).json()["active"])
            vault.assert_not_called()
            self.connect("glm", remember=True)
            for path in ("/personal/local", "/personal/restore"):
                self.assertEqual(self.post(path, {}, {"X-Test": "1"}).status_code, 401)
                with patch.object(settings, "api_host", "0.0.0.0"):
                    self.assertEqual(self.post(path, {}).status_code, 403)
            vault.return_value.get_password.return_value = None
            self.assertEqual(self.post("/personal/restore", {}).status_code, 404)
            vault.side_effect = RuntimeError(self.key)
            result = self.post("/personal/restore", {})
            self.assertEqual(result.status_code, 503)
            self.assertNotIn(self.key, result.text)
            self.assertEqual(len(self.calls), 1)

    def test_workspace_and_structured_requests_do_not_retry(self):
        cloud = self.connect("glm")
        page = {"entry_html": "<button>生成</button>",
                "actions": [{"id": "write", "label": "生成", "kind": "generate_text"}]}
        agent = self.post("/agents", {"name": "模拟助教", "workspace": page}).json()
        cid = self.post("/conversations", {"agent_id": agent["agent_id"]}).json()["conversation_id"]
        result = self.post(f"/conversations/{cid}/workspace/actions", {
            "cloud": cloud, "action_id": "write", "payload": {"prompt": "分析", "context": "页面内容"}})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["result"]["model_used"], "glm/glm-4.7-flash")
        self.assertIn("页面内容", self.calls[-1][1]["messages"][-1]["content"])
        self.assertEqual(len(self.calls), 2)
        for status in (200, 400):
            self.status = status
            count = len(self.calls)
            r = self.post("/agents/build-preview", {"prompt": "创建助教", "cloud": cloud})
            self.assertEqual(r.status_code, 502, r.text)
            self.assertEqual(self.calls[-1][1]["response_format"], {"type": "json_object"})
            self.assertEqual(len(self.calls), count + 1)

    def test_unauthenticated_remote_and_invalid_data(self):
        path = "/personal/qwen/connect"
        self.assertEqual(self.post(path, {"key": self.key}, {"X-Test": "1"}).status_code, 401)
        with patch.object(settings, "api_host", "0.0.0.0"):
            self.assertEqual(self.post(path, {"key": self.key}).status_code, 403)
        r = self.post(path, {"key": [self.key]})
        self.assertEqual(r.status_code, 400)
        self.assertNotIn(self.key, r.text)
        self.assertEqual(self.calls, [])

    def test_catalogs_and_regions(self):
        for provider, location, host in [
            ("deepseek", {}, "api.deepseek.com"),
            ("glm", {}, "open.bigmodel.cn"),
            ("glm", {"region": "international"}, "api.z.ai"),
            ("qwen", {}, "dashscope.aliyuncs.com"),
            ("qwen", {"region": "ap-southeast-1"}, "dashscope-intl.aliyuncs.com"),
            ("qwen", {"region": "cn-hongkong"}, "cn-hongkong.dashscope.aliyuncs.com"),
            ("qwen", {"region": "us-east-1", "workspace": "ws-123"}, "ws-123.us-east-1.maas.aliyuncs.com"),
        ]:
            result = self.post(f"/personal/{provider}/models", dict(location, key=self.key))
            expected = ["qwen-1", "qwen-2"] if provider == "qwen" else ["New-model:1"]
            self.assertEqual(result.json()["models"], expected)
            self.assertFalse(result.json()["partial"])
            request = self.calls[-1][0]
            self.assertEqual(request.url.host, host)
            self.assertEqual(request.headers["authorization"], "Bearer " + self.key)
            self.assertEqual(request.content, b"")
            self.assertNotIn(self.key, str(request.url))
            if provider == "qwen":
                self.assertEqual(request.url.path, "/api/v1/models")
            self.connect(provider, model="custom:my/model-v5", **location)
            self.assertEqual(self.calls[-1][0].url.host, host)
            self.assertEqual(self.calls[-1][1]["model"], "custom:my/model-v5")

    def test_no_arbitrary_hosts_or_secret_as_model(self):
        for invalid in [{"model": self.key}, {"model": ""}, {"model": ["x"]},
                        {"model": "https://example.org"}, {"workspace": "x.invalid/"},
                        {"region": "https://example.org"}, {"model": "a\nb"}]:
            result = self.post("/personal/qwen/connect", dict(invalid, key=self.key))
            self.assertEqual(result.status_code, 400)
            self.assertNotIn(self.key, result.text)
        self.assertFalse(self.calls)

    def test_switch_without_reentering_key_and_keep_previous_on_failure(self):
        first = self.connect("qwen", model="qwen-a")
        self.assertEqual(self.post("/personal/qwen/models", dict(first, region="us-east-1")).status_code, 409)
        self.assertEqual(self.post("/personal/glm/connect", first).status_code, 409)
        self.status = 403
        self.assertEqual(self.post("/personal/qwen/connect", dict(first, model="qwen-b")).status_code, 502)
        self.status = 200
        old = self.post("/chat", dict(self.payload, cloud=first))
        self.assertEqual(old.json()["model_used"], "qwen/qwen-a")
        switch = self.post("/personal/qwen/connect", dict(first, model="QwQ-Generator:2", stream=False))
        self.assertEqual(switch.status_code, 200)
        second = dict(first, handle=switch.json()["handle"])
        self.assertEqual(self.post("/chat", dict(self.payload, cloud=first)).status_code, 409)
        answer = self.post("/chat?stream=true", dict(self.payload, cloud=second))
        self.assertIn("qwen/QwQ-Generator:2", answer.text)
        request, body = self.calls[-1]
        self.assertEqual(body["model"], "QwQ-Generator:2")
        self.assertEqual(request.headers["authorization"], "Bearer " + self.key)
        for param in ("stream", "enable_thinking", "thinking", "temperature"):
            self.assertNotIn(param, body)

    def test_manual_id_and_image_consent_without_catalog(self):
        from test_image_attachments import picture
        self.status = 404
        directory = self.post("/personal/glm/models", {"key": self.key})
        self.assertEqual(directory.status_code, 502)
        self.assertNotIn(self.key, directory.text)
        self.status = 200
        cloud = self.connect("glm", model="glm-new-vision")
        with patch.object(settings, "image_dir", settings.conversation_db_path.parent / "images"):
            upload = self.client.post("/api/images", headers=self.headers, files={"file": ("sample.png", picture(), "image/png")})
            message = {"role": "user", "content": "描述", "image_ids": [upload.json()["image_id"]]}
            payload = dict(self.payload, messages=[message], cloud=cloud)
            self.assertEqual(self.post("/chat", payload).status_code, 422)
            self.assertEqual(len(self.calls), 2)
            cloud["images"] = True
            response = self.post("/chat", payload)
            self.assertEqual(response.status_code, 200, response.text)
            content = self.calls[-1][1]["messages"][-1]["content"]
            self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            self.post("/chat", dict(self.payload, cloud=dict(cloud, history=True, images=False)))
            self.assertTrue(all(isinstance(m["content"], str) for m in self.calls[-1][1]["messages"]))

    def test_glm_limit_details_without_raw_body_or_retries(self):
        class ErrorStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield json.dumps({"error": {"code": code, "message": "sk-private-never-show"}}).encode()

        def fail(request):
            self.calls.append(request)
            return httpx.Response(429, stream=ErrorStream(), headers={"Retry-After": "45"})

        self.respond = fail
        for code, text in [(1113, "欠费"), ("1302", "请求过快"), (1305, "繁忙"),
                           ("1308", "周期"), (1311, "套餐"), (9999, "未说明")]:
            for stream in (True, False):
                before = len(self.calls)
                r = self.post("/personal/glm/connect", {"key": self.key, "stream": stream, "model": "glm-4.7"})
                self.assertEqual(len(self.calls), before + 1)
                self.assertEqual(r.status_code, 502)
                self.assertIn(text, r.text)
                self.assertIn("45 秒", r.text)
                self.assertNotIn("sk-private", r.text)
        code = 1113
        r = self.post("/personal/deepseek/connect", {"key": self.key})
        self.assertNotIn("欠费", r.text)
        self.assertIn("HTTP 429", r.text)
