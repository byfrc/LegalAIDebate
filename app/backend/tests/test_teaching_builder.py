"""Teaching preview boundaries. No real provider, credentials or user data."""
import json
import unittest
from unittest.mock import AsyncMock, patch

from test_api_security import ApiTestBase, settings
from app import teaching_builder as tb
from app.providers import Completion


class TeachingPreviewTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.headers = {"Authorization": "Bearer " + self.register_and_login("plan-owner")}
        config = patch.multiple(settings, model_provider="ollama", ollama_num_ctx=16384)
        config.start()
        self.addCleanup(config.stop)
        mock = patch.object(tb, "complete", new_callable=AsyncMock)
        self.complete = mock.start()
        self.addCleanup(mock.stop)
        self.complete.return_value = Completion(tb.starter().model_dump_json(), "example")

    def post(self, stage, **body):
        return self.client.post("/api/agents/teaching/" + stage, headers=self.headers, json=body)

    def plan(self, prompt, **params):
        response = self.post("plan", prompt=prompt, **params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["plan"]

    def test_chat_refine_rejects_workspace_and_empty_input_before_model(self):
        body = dict(prompt="案例题批改", plan=self.plan("帮我做个案例题批改助教"))
        page = self.post("page", **body).json()["spec"]
        chat = self.post("base", **body).json()["spec"]
        with patch("app.main.build_agent_preview", new_callable=AsyncMock) as model:
            self.assertEqual(self.post("refine", prompt="修改页面", spec=page).status_code, 422)
            self.assertEqual(self.post("refine", prompt="  ", spec=chat).status_code, 422)
            model.assert_not_awaited()

    def test_grading_instructions_and_workspace_follow_the_same_edit(self):
        plan = self.plan("帮我做个案例题批改助教")
        self.assertEqual(plan["mode"], "grading")
        self.assertEqual(len(plan["questions"]), 2)
        plan["feedback"] = "逐项核对案情，测试 </textarea><script>oops</script>"
        body = dict(prompt="案例题批改", plan=plan)
        base = self.post("base", **body).json()["spec"]
        self.assertIsNone(base["workspace"])
        result = self.post("page", **body)
        self.assertEqual(result.status_code, 200, result.text)
        spec = result.json()["spec"]
        self.assertEqual(spec["schema_version"], 3)
        self.assertEqual(spec["instructions"], base["instructions"])
        self.assertIn(plan["feedback"], spec["instructions"])
        files = {f["path"]: f["content"] for f in spec["workspace"]["files"]}
        self.assertNotIn("<script>", files["index.html"])
        self.assertIn("逐项核对案情", files["index.html"])
        self.assertEqual(self.complete.await_count, 1)
        self.assertEqual(self.client.get("/api/agents", headers=self.headers).json(), [])
        published = self.client.post("/api/agents", headers=self.headers,
            json={**{k: spec[k] for k in ("name", "instructions", "workspace")}, "publish": True})
        self.assertEqual(published.status_code, 200, published.text)

    def test_explicit_chat_skips_page_and_never_enables_retrieval_by_inference(self):
        answer = tb.starter()
        answer.mode = "grading"
        answer.public_knowledge = True
        self.complete.return_value = Completion(answer.model_dump_json(), "model")
        prompt = "仅用对话批改案例题，给本科生练习，每次先让学生提交作答，然后按标准反馈。"
        plan = self.plan(prompt)
        self.assertEqual(plan["mode"], "chat")
        self.assertFalse(plan["public_knowledge"])
        self.assertEqual(plan["questions"], [])
        self.assertEqual(self.post("base", plan=plan, prompt=prompt).json()["spec"]["schema_version"], 1)
        self.assertEqual(self.post("page", plan=plan, prompt=prompt).status_code, 422)
        self.assertEqual(self.complete.await_count, 1)

    def test_incremental_plan_retains_original_requirements_and_flags_limits(self):
        first = self.plan("工作台左右输入双方辩词，中央设置辩题和轮数，二辩和三辩能多轮输入。")
        self.assertEqual(first["mode"], "debate")
        self.assertEqual(first["questions"], [])
        next_plan = self.plan("从外部网站抓取资料", previous=first)
        self.assertEqual(next_plan["requirements"][:-1], first["requirements"])
        self.assertEqual(next_plan["requirements"][-1]["origin"], "unsupported")
        self.assertIn("中央设置辩题", self.complete.await_args.args[1][1]["content"])

    def test_local_manual_fallback_and_typed_errors_do_not_leak_inputs(self):
        for completion, code in ((Completion("malformed", "m"), "format"),
                                 (Completion("{", "m", finish_reason="length"), "truncated")):
            self.complete.return_value = completion
            with self.assertLogs("app.teaching_builder", "INFO") as logs:
                response = self.post("plan", prompt="PRIVATE_MARKER")
            self.assertEqual(response.status_code, 502)
            self.assertEqual(response.json()["detail"]["code"], code)
            self.assertNotIn("PRIVATE_MARKER", response.text + str(logs.output))
        self.assertTrue(self.plan("", manual=True)["steps"])
        self.assertEqual(self.complete.await_count, 2)

    def test_failed_page_can_be_retried_without_replanning(self):
        plan = self.plan("制作一个页面让我填写辩题")
        body = dict(plan=plan, prompt="制作页面")
        saved = self.post("base", **body).json()["spec"]
        self.complete.side_effect = TimeoutError()
        failed = self.post("page", **body)
        self.assertEqual(failed.status_code, 504)
        self.assertEqual(failed.json()["detail"]["stage"], "page")
        self.complete.side_effect = None
        self.complete.return_value = Completion(tb.TeachingPage(
            entry_html='<main><input id="topic"></main>', styles_css='main{padding:8px}',
            script_js="document.getElementById('topic').focus()", capabilities=[],
            summary="重试工作台").model_dump_json(), "m")
        retried = self.post("page", **body)
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["spec"]["instructions"], saved["instructions"])
        self.assertEqual(self.complete.await_count, 3)

    def test_invalid_bridge_and_controls_are_reported(self):
        plan = self.plan("制作工作台")
        for script, code in [("window.agentAction('missing', {})", "binding"),
                             ("document.getElementById('missing').focus()", "interaction")]:
            page = tb.TeachingPage(entry_html="<main>作答</main>", script_js=script,
                                   styles_css="main{color:navy}", capabilities=[], summary="测试")
            self.complete.return_value = Completion(page.model_dump_json(), "m")
            response = self.post("page", prompt="制作工作台", plan=plan)
            self.assertEqual(response.json()["detail"]["code"], code)

    def test_bad_inputs_block_provider_before_it_can_run(self):
        for stage in ["plan", "base", "page"]:
            response = self.client.post("/api/agents/teaching/" + stage, json={"prompt": "abc"})
            self.assertEqual(response.status_code, 401)
        self.assertEqual(self.post("plan", prompt="太" * 4001).status_code, 422)
        self.assertEqual(self.post("plan", prompt="题", image_ids=["a" * 32]).status_code, 404)
        plan = tb.starter().model_dump()
        self.assertEqual(self.post("base", prompt="题", plan={**plan, "title": " "}).status_code, 422)
        self.assertEqual(self.post("page", prompt="题", plan={**plan, "script_js": "?"}).status_code, 422)
        with patch.object(settings, "ollama_num_ctx", 2048):
            response = self.post("plan", prompt="内容" * 1100)
        self.assertEqual(response.json()["detail"]["code"], "context")
        self.complete.assert_not_awaited()

    def test_bound_local_script_repair_preserves_html_and_does_not_use_cloud(self):
        plan = self.plan("制作教学工作台")
        bad = tb.TeachingPage(entry_html='<main id="result">示例</main>',
            script_js="document.getElementById('missing').focus()", styles_css="main{color:navy}",
            capabilities=[], summary="示例")
        fixed = tb.ScriptRepair(script_js="document.getElementById('result').focus()")
        self.complete.reset_mock()
        self.complete.side_effect = [Completion(bad.model_dump_json(), "m"), Completion(fixed.model_dump_json(), "m")]
        response = self.post("page", prompt="制作教学工作台", plan=plan)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.complete.await_count, 2)
        files = {f["path"]: f["content"] for f in response.json()["spec"]["workspace"]["files"]}
        self.assertEqual(files["index.html"], bad.entry_html)
        self.assertEqual(files["script.js"], fixed.script_js)
        self.complete.reset_mock()
        self.complete.side_effect = [Completion(bad.model_dump_json(), "m")]
        with patch.object(settings, "model_provider", "openai_compatible"):
            self.assertEqual(self.post("page", prompt="制作教学工作台", plan=plan).status_code, 502)
        self.assertEqual(self.complete.await_count, 1)

    def test_freeform_render_uses_text_and_preserves_js_escapes(self):
        page = tb.TeachingPage(
            entry_html='<div id="out"></div>', styles_css=r"div{color:red}\np{color:blue}",
            script_js=r"const sep='\n'; out.innerHTML=r.text;", capabilities=[], summary="测试")
        workspace = page.workspace()
        self.assertIn("}\np", workspace.styles_css)
        self.assertIn(r"sep='\n'", workspace.script_js)
        self.assertIn("out.textContent = r.text;", workspace.script_js)

    def test_component_modes_never_need_page_code_from_provider(self):
        prompts = {
            "case": "帮我学会分析民法案例",
            "grading": "按给定评分标准逐项批改法考题",
            "debate": "制作辩论对练工作台，左右输入双方辩词，中央设置辩题和轮数，二辩三辩可多轮输入，最后逐轮反馈。",
            "compare": "用双栏对照两份法律意见",
            "explain": "工作台左侧输入概念，右侧显示解释",
        }
        for kind, prompt in prompts.items():
            with self.subTest(kind=kind):
                self.complete.reset_mock()
                plan = self.plan(prompt)
                self.assertEqual(plan["mode"], kind)
                response = self.post("page", prompt=prompt, plan=plan)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(self.complete.await_count, 1)
                self.assertNotIn("unmet", [c["status"] for c in response.json()["requirement_checks"]])
                spec = response.json()["spec"]
                page = tb.WorkspacePage.model_validate(spec["workspace"])
                self.assertFalse(tb.page_issues(page, prompt))
                self.assertEqual([c.kind for c in page.capabilities], ["generate_text"])
                self.assertNotIn("@@", page.entry_html + page.script_js)
                self.assertNotIn("components", spec)
                self.assertLessEqual(len(page.script_js), 16000)
                self.assertIn(f'data-kind="{kind}"', page.entry_html)

    def test_repair_targets_only_syntax_errors_and_keeps_valid_js_escapes(self):
        code = r"const text = 'a\nb';\nconst next = text.trim();"
        expected = r"const text = 'a\nb';" + "\nconst next = text.trim();"
        self.assertEqual(tb.fix_script_newlines(code), expected)
        self.assertEqual(tb.fix_script_newlines(expected), expected)
        self.assertEqual(tb.fix_script_newlines(code + " }"), code + " }")
        literal = "const t = `a\nb`;"
        self.assertEqual(tb.fix_script_newlines(literal), literal)

    def test_explain_mode_respects_explicit_custom_and_tools(self):
        request = "左侧输入概念，右侧展示讲解"
        self.assertEqual(self.plan(request + "，使用自定义页面")["mode"], "custom")
        self.assertEqual(self.plan(request + "，加倒计时")["mode"], "custom")
        plan = self.plan(request + "，增加提示、资料检索、保存练习、导出文本")
        self.assertEqual(plan["mode"], "explain")
        plan["result"] = "要点</textarea><script>bad()</script>"
        response = self.post("page", prompt=request, plan=plan)
        self.assertEqual(response.status_code, 200, response.text)
        page = tb.WorkspacePage.model_validate(response.json()["spec"]["workspace"])
        self.assertNotIn("<script>", page.entry_html)
        self.assertIn('id="hint"', page.entry_html)
        self.assertEqual({c.kind for c in page.capabilities},
                         {"generate_text", "retrieve_knowledge", "save_record", "list_records", "export_text"})

    def test_tool_selection_is_explicit_and_config_is_constrained(self):
        suggestion = tb.starter()
        suggestion.components = tb.Components(records=True, search=True, export=True)
        self.complete.return_value = Completion(suggestion.model_dump_json(), "m")
        plan = self.plan("练习三轮辩论，不要提示，不需要导出")
        self.assertEqual(plan["components"], {"rounds": 3, "hints": False, "search": False,
                                              "records": False, "export": False})
        more = self.plan("改成五轮，增加资料检索、保存练习和导出文本", previous=plan)
        self.assertEqual(more["mode"], "debate")
        self.assertEqual(more["components"]["rounds"], 5)
        self.assertFalse(more["components"]["hints"])
        page = self.post("page", plan=more, prompt="辩论").json()["spec"]["workspace"]
        self.assertEqual({c["kind"] for c in page["capabilities"]},
                         {"generate_text", "retrieve_knowledge", "save_record", "list_records", "export_text"})
        self.assertNotIn('id="hint"', page["files"][0]["content"])
        for extra in [{"rounds": 9}, {"rounds": 0}, {"records": "true"}, {"run": "script"}]:
            more["components"] = extra
            self.assertEqual(self.post("page", plan=more, prompt="辩论").status_code, 422)

    def test_round_references_and_negated_tool_lists_preserve_the_confirmed_scope(self):
        first = self.plan("五轮辩论对练，保存练习、检索资料和导出文本")
        self.assertEqual(first["components"]["rounds"], 5)
        revised = self.plan("第一轮先立论，不需要资料检索、保存练习和导出文本", previous=first)
        self.assertEqual(revised["components"], dict(rounds=5, hints=True, search=False,
                                                   records=False, export=False))
        self.assertEqual(revised["mode"], "debate")
        self.assertIn("1 至 8 轮", self.plan("设置十二轮辩论对练")["limitations"][0])

    def test_unsupported_layout_can_be_reviewed_before_page_call(self):
        plan = self.plan("生成带倒计时的多轮辩论工作台")
        self.assertEqual(plan["mode"], "custom")
        self.assertIn("倒计时", plan["limitations"][0])
        self.assertEqual(self.complete.await_count, 1)
        self.assertEqual(self.plan("只用对话练多轮辩论，不要工作台")["mode"], "chat")

    def test_guided_debate_uses_the_last_question_and_combines_multiple_turns(self):
        def turn(text, previous=None, turns=0):
            result = self.post("plan", prompt=text, guided=True, turns=turns, previous=previous)
            self.assertEqual(result.status_code, 200, result.text)
            return result.json()
        first = turn("我是学生，在准备一场辩论赛，想做个助手")
        self.assertTrue(first["guidance"]["ask"])
        self.assertEqual(first["plan"]["questions"], [first["guidance"]["message"]])
        second = turn("我想把平时训练的辩词输入进去让它分析", first["plan"], 1)
        self.assertIn(first["guidance"]["message"], self.complete.await_args.args[1][1]["content"])
        self.assertIn("多轮", second["guidance"]["choices"][1])
        self.assertEqual(second["plan"]["mode"], "compare")
        final = turn("有多轮，尤其是二辩和三辩，左右输入双方辩词", second["plan"], 2)
        self.assertFalse(final["guidance"]["ask"])
        self.assertEqual(final["plan"]["mode"], "debate")
        self.assertEqual(final["plan"]["questions"], [])
        self.assertIn("我是学生", [r["request"] for r in final["plan"]["requirements"]])
        self.assertEqual(self.complete.await_count, 3)
        self.assertEqual(turn("多轮", second["plan"], 2)["plan"]["mode"], "debate")
        self.assertEqual(turn("只对照一轮双方辩词", second["plan"], 2)["plan"]["mode"], "compare")

    def test_guidance_uses_topic_choices_and_respects_direct_build_and_chat(self):
        result = tb.starter().model_dump()
        result.update(questions=["复习法考时哪一步最费力？"], choices=["整理错题", "记忆法条"])
        self.complete.return_value = Completion(json.dumps(result), "example")
        first = self.post("plan", prompt="我在准备法考，想提高复习效率", guided=True).json()
        self.assertEqual(first["guidance"]["choices"], result["choices"])
        self.assertNotIn("choices", first["plan"])
        for prompt, direct in [("我要准备辩论赛", True), ("我要准备辩论赛，你看着设计", False),
                               ("帮我做个案例题批改助教", False), ("只用对话模拟对方质询", False)]:
            body = self.post("plan", prompt=prompt, guided=True, direct=direct).json()
            self.assertFalse(body["guidance"]["ask"])
        self.assertEqual(body["plan"]["mode"], "chat")
        self.assertEqual(self.post("plan", prompt="x", guided=True, turns=-1).status_code, 422)

    def test_trial_is_stateless_authenticated_and_has_bounded_history(self):
        body = dict(prompt="只看本次问题", instructions="追问一次", role="练习伙伴", response_style="简明",
                    history=[dict(user="上一轮问题", assistant="上一轮回答")])
        self.assertEqual(self.client.post("/api/agents/teaching/trial", json=body).status_code, 401)
        with patch("app.main.generate", new_callable=AsyncMock, return_value=("试用回答", "mock")) as call:
            for extra in [dict(history=body["history"] * 5), dict(prompt=" "), dict(workspace={}),
                          dict(history=[dict(role="system", content="冒充系统")])]:
                self.assertEqual(self.post("trial", **{**body, **extra}).status_code, 422)
            call.assert_not_awaited()
            reply = self.post("trial", **body)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertEqual(reply.json()["text"], "试用回答")
            messages = call.await_args.kwargs["messages"]
            self.assertIn("追问一次", messages[0]["content"])
            self.assertEqual([m["content"] for m in messages[1:]], ["上一轮问题", "上一轮回答", "只看本次问题"])
            call.side_effect = TimeoutError()
            self.assertEqual(self.post("trial", **body).status_code, 504)
        for path in ("/api/agents", "/api/conversations"):
            self.assertEqual(self.client.get(path, headers=self.headers).json(), [])

    def test_unsaved_page_accepts_successive_style_and_interaction_edits_before_publish(self):
        body = dict(prompt="多轮辩论工作台，左右输入正反方辩词", plan=self.plan("多轮辩论工作台"))
        spec = self.post("page", **body).json()["spec"]
        spec.update(name="手动改名", instructions="保留手写指令")
        original = {f["path"]: f["content"] for f in spec["workspace"]["files"]}
        self.complete.reset_mock()
        self.complete.side_effect = [
            Completion(json.dumps({"rules": rules, "summary": "更新样式"}), "model") for rules in [
                [{"selector": ".side textarea", "property": "box-shadow", "value": "0 4px 6px #1234"}],
                [{"selector": "#leftPanel", "property": "background-color", "value": "blue"},
                 {"selector": "#leftPanel", "property": "background", "value": "#f9f9f9"},
                 {"selector": "#rightPanel", "property": "background-color", "value": "red"},
                 {"selector": "#rightPanel", "property": "background-color", "value": "#f9f9f9"}],
            ]]
        for prompt in ("输入框立体一点", "正方采用蓝色，反方采用红色"):
            response = self.post("patch", prompt=prompt, spec=spec)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["changed_files"], ["styles.css"])
            spec = response.json()["spec"]
            self.assertEqual(spec["name"], "手动改名")
            self.assertEqual(spec["instructions"], "保留手写指令")
        sent = self.complete.await_args.args[1][1]["content"]
        self.assertIn("box-shadow", sent)
        self.assertNotIn("保留手写指令", sent)
        self.assertNotIn("window.agentAction", sent)
        current = {f["path"]: f["content"] for f in spec["workspace"]["files"]}
        for path in ["index.html", "script.js"]:
            self.assertEqual(current[path], original[path])
        for rule in ["box-shadow", "#leftPanel{background-color:blue;}", "#rightPanel{background-color:red;}"]:
            self.assertIn(rule, current["styles.css"])
        self.complete.side_effect = None
        self.complete.return_value = Completion(json.dumps({
            "html": '<button id="tick">计数</button>', "css": "#tick{padding:4px}",
            "js": "document.getElementById('tick').onclick = e => { e.target.textContent='1'; };",
            "summary": "添加计数器"}), "model")
        response = self.post("patch", prompt="加一个计数器", spec=spec)
        self.assertEqual(response.status_code, 200, response.text)
        sent = self.complete.await_args.args[1][1]["content"]
        self.assertIn("leftPanel", sent)
        self.assertNotIn("<button", sent)
        self.assertEqual(response.json()["changed_files"], ["index.html", "script.js", "styles.css"])
        final = response.json()["spec"]
        files = {f["path"]: f["content"] for f in final["workspace"]["files"]}
        self.assertTrue(files["styles.css"].startswith(current["styles.css"]))
        self.assertTrue(files["script.js"].startswith(original["script.js"]))
        self.assertIn('id="tick"', files["index.html"])
        self.assertEqual(final["workspace"]["capabilities"], spec["workspace"]["capabilities"])
        self.assertEqual(self.client.get("/api/agents", headers=self.headers).json(), [])
        saved = self.client.post("/api/agents", headers=self.headers, json={
            "name": final["name"], "instructions": final["instructions"], "workspace": final["workspace"], "publish": True})
        self.assertEqual(saved.status_code, 200, saved.text)
        versions = self.client.get("/api/agents/" + saved.json()["agent_id"] + "/versions", headers=self.headers).json()
        self.assertEqual(len(versions), 1)
        self.assertEqual(versions[0]["spec"]["workspace"], final["workspace"])

    def test_delivery_patch_rechecks_only_current_page_and_keeps_criteria_local(self):
        spec = {"name": "示例", "workspace": {"entry_html": '<main>旧标题</main>'}}
        req = dict(request="辩论主题", expected="独立输入", check="核对私有要求", origin="explicit", priority="must")
        with patch("app.agent_builder.complete", new_callable=AsyncMock) as call:
            call.return_value = Completion(json.dumps(dict(patch={"changes":[dict(
                file="index.html", operation="insert_before", anchor="</main>", content='<input id="topic">')]},
                summary="编辑", assumptions=[], limitations=[])), "model")
            result = self.post("patch", spec=spec, scope="page", prompt="补充主题框", requirements=[req])
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["requirement_checks"][0]["status"], "pending")
            self.assertNotIn(req["check"], str(call.await_args))
        unchanged = self.post("patch", spec=spec, scope="content", prompt="将“旧标题”改为“新标题”", requirements=[req])
        self.assertEqual(unchanged.json()["requirement_checks"][0]["status"], "unmet")
        self.assertEqual(self.post("patch", spec=spec, prompt="修改", requirements=[req]*25).status_code, 422)

    def test_studio_full_patch_uses_the_supplied_legacy_page_and_rejects_invalid_edits(self):
        spec = {"name": "示例", "workspace": {"entry_html": '<main id="page">当前内容</main>'}}
        def reply(changes):
            return Completion(json.dumps(dict(patch={"changes": changes}, summary="编辑",
                                               assumptions=[], limitations=[])), "model")
        with patch("app.agent_builder.complete", new_callable=AsyncMock) as call:
            call.return_value = reply([dict(file="index.html", operation="insert_before", anchor="</main>",
                                            content="<p>补充说明</p>")])
            r = self.post("patch", spec=spec, prompt="给页面补充说明")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["spec"]["schema_version"], 3)
            self.assertEqual(r.json()["changed_files"], ["index.html"])
            spec = r.json()["spec"]
            for changes in [
                [dict(file="index.html", operation="insert_after", anchor="missing", content="x")],
                [dict(file="index.html", operation="append", content="   ")],
                [dict(file="index.html", operation="append", content='<div id="page"></div>')],
                [dict(file="index.html", operation="append", content="<button>没有操作</button>")],
                [dict(file="invisible.js", operation="add_file", content="1")],
                [dict(file="script.js", operation="append", content="document.getElementById('absent').click()")],
                [dict(file="script.js", operation="append", content="window.agentAction('hidden', {})")],
            ]:
                with self.subTest(changes=changes):
                    call.return_value = reply(changes)
                    result = self.post("patch", spec=spec, prompt="更新原页面")
                    self.assertEqual(result.status_code, 502, result.text)
                    self.assertIn("补充说明", call.await_args.kwargs["messages"][1]["content"])
                    self.assertNotIn("当前内容", result.text)
                    self.assertEqual(result.json()["detail"]["stage"], "patch")
        self.complete.assert_not_awaited()

    def test_rename_preserves_control_binding_and_rejects_model_removing_used_id(self):
        spec = {"name": "按钮", "workspace": {"entry_html": '<button id="sample">填入模拟题</button>',
            "script_js": 'const el=id=>document.getElementById(id);el("sample").onclick=()=>{};'}}
        with patch("app.agent_builder.complete", new_callable=AsyncMock) as call:
            result = self.post("patch", spec=spec, prompt="把页面顶部的“填入模拟题”改为“示例 <1>”，其余不变")
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["changed_files"], ["index.html"])
            self.assertIn('<button id="sample">示例 &lt;1&gt;</button>',
                          result.json()["spec"]["workspace"]["files"][0]["content"])
            call.assert_not_awaited()
            change = dict(file="index.html", operation="replace_file", content='<button id="other">使用示例</button>')
            call.return_value = Completion(json.dumps(dict(patch={"changes": [change]}, summary="改名",
                                                         assumptions=[], limitations=[])), "model")
            invalid = self.post("patch", spec=spec, prompt="改一下按钮文案")
            self.assertEqual(invalid.status_code, 502, invalid.text)
            self.assertEqual(invalid.json()["detail"]["code"], "binding")

    def test_patch_checks_auth_input_and_background_owner_before_generation(self):
        spec = {"name": "自制页面", "workspace": {"entry_html": "<main>我的练习</main>"}}
        body = dict(spec=spec, prompt="美化页面")
        self.assertEqual(self.client.post("/api/agents/teaching/patch", json=body).status_code, 401)
        for bad in [dict(spec={"name": "对话助手"}), dict(prompt=" "), dict(prompt="x" * 4001),
                    dict(spec={**spec, "workspace": {**spec["workspace"], "background_image_id": "1"*32}})]:
            self.assertEqual(self.post("patch", **{**body, **bad}).status_code, 422)
        self.assertEqual(self.post("patch", **body, image_ids=["2"*32]).status_code, 404)
        with patch.object(settings, "model_provider", "mock"):
            self.assertEqual(self.post("patch", **body).status_code, 422)
        self.complete.assert_not_awaited()

    def test_style_edits_cannot_replace_scripts_or_resubmit_identical_rules(self):
        spec = {"name": "自制页面", "workspace": {"files": [{"path": "index.html", "content": "<p>练习</p>"}]}}
        answer = dict(rules=[dict(selector="p", property="color", value="red")], summary="改颜色")
        self.complete.return_value = Completion(json.dumps(answer), "model")
        r = self.post("patch", spec=spec, prompt="改为红色")
        self.assertEqual(r.status_code, 200, r.text)
        current = r.json()["spec"]
        for bad in [answer, {**answer, "js": "not allowed"}, {**answer, "rules": []},
                    dict(rules=[dict(selector="p", property="color", value="bad}")], summary="无效")]:
            self.complete.return_value = Completion(json.dumps(bad), "model")
            result = self.post("patch", spec=current, prompt="改为红色")
            self.assertEqual(result.status_code, 502, result.text)
            self.assertNotIn("spec", result.json())

    def test_scope_selection_and_rule_changes_do_not_send_or_change_workspace(self):
        for prompt, expected in [
            ("保留原有倒计时，只改背景颜色", "style"), ("把输入区改成上下排列", "layout"),
            ("修改按钮文字", "content"), ("改一下点击逻辑", "interaction"),
            ("改助教的回答风格", "rules"), ("添加一个按钮并修改背景色", "page"),
            ("增加一个倒计时，默认60秒", "page"),
        ]:
            self.assertEqual(tb.choose_scope(prompt), expected)
        spec = dict(name="手工命名", instructions="已有指令", workspace={"entry_html": "<main>私有页面</main>"})
        self.complete.return_value = Completion(json.dumps(dict(
            instructions="先请学生作答", response_style="简洁", summary="讲解前先提问")), "m")
        result = self.post("patch", spec=spec, prompt="讲解前先提问", scope="rules")
        self.assertEqual(result.status_code, 200, result.text)
        body = result.json()
        self.assertEqual(body["scope"], "rules")
        self.assertEqual(body["changed_files"], [])
        self.assertEqual(body["spec"]["name"], "手工命名")
        self.assertEqual(body["spec"]["instructions"], "先请学生作答")
        self.assertEqual(body["spec"]["workspace"], tb.AgentSpec.model_validate(spec).workspace.model_dump())
        sent = str(self.complete.await_args.args[1])
        self.assertIn("已有指令", sent)
        self.assertNotIn("私有页面", sent)

    def test_changed_files_and_page_structure_are_enforced_after_model_reply(self):
        spec = dict(name="示例", workspace={"entry_html": '<main><p id="goal">学习目标</p></main>',
                                             "script_js": "const old=1;", "styles_css": "p{color:red}"})
        for options in [dict(scope="bad"), dict(scope="style", protected_files=["styles.css"]),
                        dict(scope="page", protected_files=["bad"]), dict(repair_issue="arbitrary")]:
            self.assertEqual(self.post("patch", spec=spec, prompt="改颜色", **options).status_code, 422)
        self.complete.assert_not_awaited()
        with patch("app.agent_builder.complete", new_callable=AsyncMock) as model:
            for scope, file, content, locked in [
                    ("interaction", "styles.css", "p{color:blue}", []),
                    ("layout", "index.html", "<main>丢失原文</main>", []),
                    ("content", "index.html", "<main><h1>新内容</h1></main>", []),
                    ("page", "script.js", "const x=0", ["script.js"]),
                    ("page", "index.html", '<main onclick="oops()">测试</main>', []),
            ]:
                change = dict(file=file, operation="replace_file", content=content)
                model.reset_mock()
                model.return_value = Completion(json.dumps(dict(patch={"changes":[change]},summary="修改",
                                                                 assumptions=[],limitations=[])), "m")
                failed = self.post("patch", spec=spec, prompt="改一下", scope=scope, protected_files=locked)
                self.assertEqual(failed.status_code, 502, failed.text)
                self.assertNotIn("spec", failed.json())
                self.assertEqual(model.await_count, 2)
                if locked:
                    self.assertNotIn("const old", str(model.await_args.kwargs["messages"]))

    def test_one_targeted_local_repair_uses_the_original_only(self):
        spec = dict(name="示例", workspace={"entry_html": '<main id="lesson">旧内容</main>'})
        def reply(markup):
            return Completion(json.dumps(dict(html=markup, css="", js="", summary="增加一行")), "m")
        self.complete.side_effect = [reply('<p id="lesson">错误版本</p>'), reply('<p id="tip">提示</p>')]
        r = self.post("patch", spec=spec, prompt="添加一个独立的提示区")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["repaired"])
        self.assertEqual(self.complete.await_count, 2)
        self.assertIn("重复控件", self.complete.await_args.args[1][1]["content"])
        html = tb.AgentSpec.model_validate(r.json()["spec"]).workspace.entry_html
        self.assertIn("旧内容", html)
        self.assertNotIn("错误版本", html)
        self.complete.reset_mock()
        self.complete.side_effect = [reply('<button>失败</button>')]
        r = self.post("patch", spec=spec, prompt="添加一个独立的提示区", repair_issue="control")
        self.assertEqual(r.status_code, 502, r.text)
        self.assertEqual(self.complete.await_count, 1)

    def test_studio_progress_is_private_bounded_and_revision_checked(self):
        url = "/api/agents/teaching/progress"
        other = {"Authorization":"Bearer " + self.register_and_login("progress-other")}
        plan = self.plan("模拟辩论工作台")
        page = self.post("page", prompt="辩论", plan=plan).json()
        entry = dict(request="辩论", plan=plan, result={**page, "changed_files":[]})
        data = dict(entries=[entry,entry], cursor=0)
        self.assertEqual(self.client.get(url).status_code, 401)
        for extra in [dict(cursor=2), dict(entries=[entry]*21), dict(history=["试用内容"])]:
            self.assertEqual(self.post("progress", **{**data,**extra}).status_code, 422)
        saved = self.post("progress", **data)
        self.assertEqual(saved.status_code, 200, saved.text)
        key = saved.json()["id"]
        self.assertEqual(self.client.get(url,headers=other).json(), [])
        self.assertEqual(self.client.get(url+"/"+key,headers=other).status_code, 404)
        self.assertEqual(self.client.delete(url+"/"+key+"?revision=1",headers=other).status_code, 409)
        self.assertEqual(self.client.post(url+"?id="+key+"&revision=1",headers=other,json=data).status_code,409)
        result = self.post("progress?id="+key+"&revision=1", entries=data["entries"], cursor=1)
        self.assertEqual(result.json()["revision"], 2)
        self.assertEqual(self.post("progress?id="+key+"&revision=1", **data).status_code,409)
        from app.conversation_store import init_db
        init_db(settings.conversation_db_path)
        restored = self.client.get(url+"/"+key,headers=self.headers).json()
        self.assertEqual(restored["cursor"],1)
        self.assertEqual(restored["entries"][1]["result"]["spec"], page["spec"])
        self.assertEqual(self.client.get("/api/agents",headers=self.headers).json(),[])
        self.assertEqual(self.client.get("/api/conversations",headers=self.headers).json(),[])
        self.assertEqual(self.client.delete(url+"/"+key+"?revision=2",headers=self.headers).status_code,200)
        self.assertEqual(self.client.get(url,headers=self.headers).json(),[])
