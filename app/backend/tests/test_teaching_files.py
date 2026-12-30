"""Freeform generation, local file repair, and untrusted model boundaries."""
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

from test_api_security import ApiTestBase, settings
from app import teaching_builder as tb, teaching_files as tf, workspace_contract_check as wc
from app.providers import Completion

FIXTURES = Path(__file__).parent / "fixtures" / "teaching"
TIMELINE = (FIXTURES / "timeline.txt").read_text()
CIVIL = (FIXTURES / "civil.txt").read_text()


def block(path, text):
    return f"<<<FILE {path}>>>\n{text}\n<<<END>>>\n"


def sources(result):
    return {f["path"]: f["content"] for f in result.json()["spec"]["workspace"]["files"]}


class FileTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.headers = {"Authorization": "Bearer " + self.register_and_login("file-owner")}
        self.enterContext(patch.multiple(settings, model_provider="openai_compatible"))
        self.complete = self.enterContext(patch.object(tb, "complete", new_callable=AsyncMock))
        plan = tb.starter()
        plan.mode = "custom"
        self.body = dict(prompt="自定义案件时间轴", plan=plan.model_dump())
        self.addCleanup(tf._cache.clear)

    def build(self, text, **kw):
        self.complete.return_value = text if isinstance(text, Completion) else Completion(text, "sample")
        return self.client.post("/api/agents/teaching/page", headers=self.headers, json={**self.body, **kw})

    def test_raw_files_and_read_only_tests(self):
        literal = r"""const path = "C:\\课件\\'例子'"; const a = '\n';""" + '\nconst b = `中文\n${path}`;'
        self.body["plan"]["requirements"] = [dict(request="按日期排序", priority="must", origin="explicit",
                                                 expected="日期升序", check="先录入晚日期")]
        with patch.dict(os.environ, PATH=""):
            for raw in [CIVIL, TIMELINE]:
                response = self.build(raw.replace("<<<FILE script.js>>>", "<<<FILE script.js>>>\n" + literal))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(sources(response)[tf.JS].startswith(literal))
                self.assertEqual(set(sources(response)), {tf.HTML, tf.CSS, tf.JS})
                self.assertEqual(response.json()["spec"]["schema_version"], 3)
                self.assertEqual(response.json()["requirement_checks"][0]["request"], "按日期排序")
                self.assertIsNone(self.complete.await_args.args[4])
                self.assertIn("tests.json", self.complete.await_args.args[1][1]["content"])
        self.assertEqual(self.complete.await_count, 2)

    def test_one_local_script_repair_never_rewrites_siblings(self):
        first = sources(self.build(TIMELINE))
        self.complete.reset_mock()
        with patch.multiple(settings, model_provider="ollama", ollama_num_ctx=16384):
            self.complete.side_effect = [Completion(TIMELINE.replace("function render()", "function render("), "m"),
                                         Completion(block(tf.JS, first[tf.JS]), "m")]
            repaired = self.build("")
        self.assertEqual(repaired.status_code, 200, repaired.text)
        self.assertEqual(sources(repaired), first)
        self.assertEqual(self.complete.await_count, 2)
        system, context = self.complete.await_args.args[1]
        self.assertNotIn("<<<FILE index.html>>>", system["content"])
        self.assertIn("script.syntax_error", context["content"])

    def test_no_node_compile_only_and_unicode_columns(self):
        with patch.dict(os.environ, PATH=""):
            self.assertIsNone(wc.script_syntax_error("throw new Error('must never run');"))
            code = "const msg = '民法😀';"
            self.assertEqual(wc.script_syntax_error("\n" + code + " const x = ;"), (2, len(code + " const x = ")))
            self.assertEqual(wc.fix_script_newlines(code + r"\nlet n = 0;"), code + "\nlet n = 0;")

    def test_parser_missing_blocks_candidate_and_recheck_is_free(self):
        with patch.object(wc, "quickjs", None), patch.object(settings, "model_provider", "ollama"):
            error = self.build(TIMELINE).json()["detail"]
        self.assertEqual(error["code"], "script.parser_unavailable")
        self.assertEqual(error["recovery"]["targets"], [])
        self.assertEqual(self.build("", resume=error["recovery"]["token"]).status_code, 200)
        self.assertEqual(self.complete.await_count, 1)

    def test_syntax_error_private_resume_is_scoped_and_bounded(self):
        broken = CIVIL.replace("button.onclick", "const privateSource = ;\nbutton.onclick")
        with self.assertLogs("app.teaching_builder", "INFO") as logs:
            r = self.build(broken)
        self.assertEqual(self.complete.await_count, 1)
        d = r.json()["detail"]
        self.assertEqual((d["file"], d["phase"], d["line"], d["column"]), (tf.JS, "static", 3, 23))
        self.assertNotIn("privateSource", r.text + str(logs.output))
        self.assertNotIn(self.body["prompt"], str(logs.output))
        token = d["recovery"]["token"]
        self.assertEqual(self.build("", prompt="changed", resume=token).status_code, 409)
        other = {"Authorization": "Bearer " + self.register_and_login("file-other")}
        self.assertEqual(self.client.post("/api/agents/teaching/page", headers=other,
                                         json={**self.body, "resume": token}).status_code, 409)
        self.assertEqual(self.complete.await_count, 1)
        invalid = self.build(block(tf.CSS,"*{display:none}") + block(tf.JS,"let a;"), resume=token)
        self.assertEqual(invalid.json()["detail"]["code"], "file.scope")
        original = sources(self.build(CIVIL))
        fixed = self.build(block(tf.JS, original[tf.JS]), resume=token)
        self.assertEqual(sources(fixed), original)
        with patch.object(tf.time, "monotonic", return_value=1e12):
            self.assertEqual(self.build("", resume=token).status_code, 409)

    def test_truncated_and_missing_preserve_completed_files(self):
        base = sources(self.build(TIMELINE))
        cut = TIMELINE.split("<<<FILE script.js>>>")[0]
        for response, code in [(Completion(cut+"<<<FILE script.js>>>\nconst incomplete", "m", "length"), "truncated"),
                               (cut, "file.missing"), (TIMELINE + block(tf.JS, "1"), "file.duplicate")]:
            error = self.build(response).json()["detail"]
            self.assertEqual((error["code"], error["file"]), (code, tf.JS))
            self.assertEqual(error["recovery"]["targets"], [tf.JS])
            self.assertEqual(sources(self.build(block(tf.JS, base[tf.JS]), resume=error["recovery"]["token"])), base)

    def test_repair_markup_style_or_manifest_and_reject_extra_files(self):
        base = sources(self.build(TIMELINE))
        for name, before, after in [(tf.HTML, "<main>", '<main onload="bad()">'),
                                    (tf.CSS, "gap: 10px; }", "gap: 10px;"),
                                    (tf.MANIFEST, '"capabilities":[]', '"capabilities":')]:
            error = self.build(TIMELINE.replace(before, after)).json()["detail"]
            self.assertEqual(error["file"], name)
            target = base.get(name, '{"capabilities":[],"summary":"案件"}')
            self.assertEqual(sources(self.build(block(name,target), resume=error["recovery"]["token"])), base)
        self.assertEqual(self.build(TIMELINE + block("tests.json", "[]")).json()["detail"]["code"], "file.scope")

    def test_prompt_examples_are_local_and_do_not_override_ids(self):
        demo = tf.output_rules([tf.MANIFEST], "使用 save_record 和 list_records，不要 delete_record")
        self.assertIn('"kind":"save_record"', demo)
        self.assertIn('"kind":"list_records"', demo)
        self.assertNotIn('"kind":"delete_record"', demo)
        self.assertEqual(tf.requested_operations("用 generate_text 避免重复提交"), ["generate_text"])
        self.assertEqual(tf.requested_operations("用 save_record，但不再使用 save_record"), [])
        self.assertIn("result.records", demo)
        self.assertIn("禁止自行禁用按钮", demo)
        self.assertIn('"capabilities":[]', tf.output_rules([tf.MANIFEST], "本地交互"))
        self.assertEqual(self.build(TIMELINE, prompt="纯本地，不调用 generate_text").status_code, 200)

    def test_manifest_retry_respects_request_and_preserves_source(self):
        declaration = '{"id":"explain","kind":"generate_text","label":"讲解"}'
        raw = CIVIL.replace("agentAction(", "agentSDK.generate_text(")
        missing = raw.replace(declaration, "")
        self.assertEqual(self.build(missing).json()["detail"]["file"], tf.JS)
        self.body["prompt"] = "民法概念讲解，调用 generate_text"
        error = self.build(missing).json()["detail"]
        self.assertEqual(error["reason"], "missing_generate_text_capability")
        self.assertEqual(error["recovery"]["targets"], [tf.MANIFEST])
        token = error["recovery"]["token"]
        extra = ',{"id":"del","kind":"delete_record","label":"删除"}'
        for content in ["{", '{"capabilities":[' + declaration + extra + '],"summary":"测试"}']:
            denied = self.build(block(tf.MANIFEST, content), resume=token).json()["detail"]
            self.assertEqual(denied["code"], "file.scope")
            token = denied["recovery"]["token"]
        fixed = self.build(block(tf.MANIFEST, '{"capabilities":[' + declaration + '],"summary":"测试"}'), resume=token)
        self.assertEqual(sources(fixed), sources(self.build(raw)))
        self.assertEqual(fixed.json()["spec"]["workspace"]["capabilities"][0]["id"], "explain")

    def test_bridge_failure_and_sandbox_retry(self):
        error = self.build(CIVIL.replace('agentAction("explain"', 'agentAction("missing"')).json()["detail"]
        self.assertEqual((error["phase"], error["reason"]), ("bridge","undeclared_capability_call"))
        page = self.build(TIMELINE)
        workspace = page.json()["spec"]["workspace"]
        retry = self.build(block(tf.JS, sources(page)[tf.JS]), probe={"workspace":workspace,"issue":"script","line":2,"column":8})
        self.assertEqual(sources(retry), sources(page))
        self.assertIn("runtime.script", self.complete.await_args.args[1][1]["content"])

    def test_timeout_during_automatic_repair_keeps_all_other_files(self):
        with patch.object(settings, "model_provider", "ollama"):
            broken = CIVIL.replace("button.onclick", "const wrong = ;\nbutton.onclick")
            self.complete.side_effect = [Completion(broken, "m"), TimeoutError()]
            failed = self.build("")
            self.assertEqual(self.complete.await_count, 2)
            error = failed.json()["detail"]
            self.assertEqual(error["code"], "script.syntax_error")
            self.assertEqual(error["recovery"]["targets"], [tf.JS])
            self.complete.side_effect = None
            retried = self.build(block(tf.JS, "const wrong = ;"), resume=error["recovery"]["token"])
            self.assertEqual(retried.status_code, 502)
            self.assertEqual(self.complete.await_count, 3)

    def test_manifest_capability_normalization_and_sandbox_modals(self):
        raw = CIVIL.replace('{"id":"explain","kind":"generate_text","label":"讲解"}', '"generate_text"')
        raw = raw.replace('agentAction("explain"', 'agentAction("generate_text"')
        result = self.build(raw)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["spec"]["workspace"]["capabilities"][0]["id"], "generate_text")
        error = self.build(TIMELINE.replace("let editing = null;", "let editing = prompt('编辑');")).json()["detail"]
        self.assertEqual((error["reason"], error["file"]), ("script.modal", tf.JS))
        self.assertEqual(error["recovery"]["targets"], [tf.JS])

    def test_locations_and_literals_in_comments_or_quoted_text(self):
        css = r"""/* { */ a::before{content:'}\n'}"""
        self.assertEqual(wc.css_issues(css), {})
        self.assertIsNone(wc.modal_offset("const s='prompt()'; // alert('x')"))
        self.assertEqual(wc.modal_offset("const ok = 1; window.prompt('test');"), 14)
        bad = self.build(TIMELINE.replace("li {", "li }}")).json()["detail"]
        self.assertEqual((bad["file"],bad["line"],bad["column"]), (tf.CSS,3,4))

    def test_patch_has_the_same_diagnostic_and_leaves_input_untouched(self):
        import json
        spec = self.build(TIMELINE).json()["spec"]
        patch_reply = dict(patch=dict(changes=[dict(file=tf.JS, operation="replace_file",
                                                     content="const bad = ;")]),
                           summary="调整交互", assumptions=[], limitations=[])
        with patch("app.agent_builder.complete", return_value=Completion(json.dumps(patch_reply), "test")) as call:
            response = self.client.post("/api/agents/teaching/patch", headers=self.headers,
                                        json=dict(spec=spec, scope="interaction", prompt="调整操作"))
        self.assertEqual(response.status_code, 502, response.text)
        d = response.json()["detail"]
        self.assertEqual((d["stage"], d["code"], d["file"], d["line"], d["column"]),
                         ("patch", "script.syntax_error", tf.JS, 1, 13))
        self.assertEqual(call.await_count, 1)
        self.assertNotIn("const bad", response.text)
        self.assertNotIn("const bad", str(spec))

    def test_empty_file_does_not_discard_valid_later_blocks(self):
        raw = TIMELINE.split("<<<FILE styles.css>>>")[0] + block(tf.CSS, "") + "<<<FILE script.js>>>" + TIMELINE.split("<<<FILE script.js>>>")[1]
        d = self.build(raw).json()["detail"]
        self.assertEqual(d["recovery"]["targets"], [tf.CSS])
        result = self.build(block(tf.CSS, "main{display:grid}"), resume=d["recovery"]["token"])
        self.assertEqual(sources(result)[tf.JS], sources(self.build(TIMELINE))[tf.JS])

    def test_sdk_contract_checks_custom_ids_and_kinds(self):
        sdk = CIVIL.replace("window.agentAction", "window.agentSDK.generate_text")
        self.assertEqual(self.build(sdk).status_code, 200)
        for text, reason in [
            (sdk.replace("agentSDK.generate_text", "agentSDK.save_record"), "bridge.kind_mismatch"),
            (sdk.replace("{prompt:", "{other:"), "generate_text.missing_prompt"),
            (sdk.replace('generate_text("explain"', 'action("unknown"'), "undeclared_capability_call"),
        ]:
            detail = self.build(text).json()["detail"]
            self.assertEqual(detail["reason"], reason)

    def test_managed_round_does_not_nest_local_repairs(self):
        with patch.object(settings, "model_provider", "ollama"):
            raw = CIVIL.replace("button.onclick", "const broken=;button.onclick")
            failed = self.build(raw, repair_round=0)
            self.assertEqual(self.complete.await_count, 1)
            token = failed.json()["detail"]["recovery"]["token"]
            for n in [1,2,3]:
                failed = self.build(block(tf.JS, "const error=;"), resume=token, repair_round=n)
                token = failed.json()["detail"]["recovery"]["token"]
                self.assertEqual(self.complete.await_count, n+1)
            self.assertEqual(self.build("", resume=token, repair_round=4).status_code,422)
            self.assertEqual(self.complete.await_count, 4)
