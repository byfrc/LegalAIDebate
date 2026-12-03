from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app.agent_builder import (
    AgentBuildInvalidOutput, AgentBuildTruncated, AgentPatchInvalidOutput,
    build_agent_patch_preview, build_agent_preview, parse_build_output, parse_patch_output, unused_actions,
)
from app.agent_spec import AgentSpec, WorkspacePage, WorkspacePatch, upgrade_workspace, workspace_capabilities, workspace_files
from app.workspace_capabilities import CAPABILITY_REGISTRY
from app.workspace_patching import WorkspacePatchError, apply_workspace_patch
from app.providers import Completion, call_ollama, call_vllm
from app.providers import build_messages


def builder_settings(debug_dir: str = "") -> object:
    return type("SettingsStub", (), {"model_provider": "ollama", "agent_build_debug_dir": debug_dir})()


def page_output(script: str) -> dict:
    output = valid_output()
    output["spec"]["workspace"]["script_js"] = script
    output["spec"]["workspace"]["actions"] = [{"id": "analyze", "label": "对比分析", "kind": "generate_text"}]
    return output


def page(script: str) -> WorkspacePage:
    return WorkspacePage.model_validate(page_output(script)["spec"]["workspace"])


def valid_output() -> dict:
    return {
        "spec": {
            "schema_version": 2,
            "name": "正反方对比工作台",
            "description": "对比双方辩词",
            "template": "tutor",
            "role": "法学辩论教练",
            "instructions": "分析双方论点与证据。",
            "response_style": "简洁",
            "use_public_knowledge_default": False,
            "workflow": [],
            "workspace": {
                "entry_html": "<main><textarea id='pro'></textarea><textarea id='con'></textarea><button>分析</button></main>",
                "styles_css": "main{display:grid;grid-template-columns:1fr 1fr}",
                "script_js": "",
                "data_fields": [],
                "required_capabilities": [],
                "actions": [],
            },
        },
        "summary": "可对比正反方辩词。",
        "assumptions": [],
        "limitations": [],
    }


class AgentBuilderOutputTests(unittest.IsolatedAsyncioTestCase):
    def test_generated_spec_and_prompt_need_no_debate_template(self) -> None:
        output = valid_output()
        output["spec"].pop("template")
        parsed = parse_build_output(json.dumps(output, ensure_ascii=False))
        self.assertIsNone(parsed.spec.template)

    async def test_builder_schema_does_not_request_debate_template(self) -> None:
        output = valid_output()
        output["spec"].pop("template")
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   return_value=Completion(json.dumps(output, ensure_ascii=False), "test-model")) as generated:
            preview = await build_agent_preview(builder_settings(), "制作自由工作台")
        self.assertIsNone(preview.spec.template)
        schema = generated.await_args.kwargs["response_schema"]["$defs"]["AgentSpec"]
        self.assertNotIn("template", schema["properties"])
        self.assertNotIn("template", schema["required"])

    def test_custom_agent_prompt_ignores_legacy_template(self) -> None:
        common = {"role": "反方", "instructions": "每轮只问一个问题。", "response_style": "克制"}
        history = [{"role": "user", "content": "开始"}]
        tutor = build_messages(history, "", "custom", custom_agent=common | {"template": "tutor"})
        coach = build_messages(history, "", "custom", custom_agent=common | {"template": "coach"})
        self.assertEqual(tutor, coach)
        self.assertNotIn("当前模式：", tutor[0]["content"])

    def test_workspace_patch_applies_unique_anchor_and_preserves_other_files(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        base["workspace"] = {
            "files": [
                {"path": "index.html", "content": "<main><h1>标题</h1></main>"},
                {"path": "styles.css", "content": "main{color:red}"},
                {"path": "script.js", "content": "const title='old';"},
            ],
            "data_fields": [], "required_capabilities": [], "capabilities": [],
        }
        patch = WorkspacePatch.model_validate({"changes": [{
            "file": "index.html", "operation": "insert_after", "anchor": "<h1>标题</h1>",
            "content": "<input id='topic' placeholder='输入辩题'>",
        }]})
        result, applied = apply_workspace_patch(base, patch)
        self.assertIn("输入辩题", result.workspace.entry_html)
        self.assertEqual(result.workspace.files[1].content, "main{color:red}")
        self.assertTrue(applied[0].changed)

    def test_workspace_patch_rejects_ambiguous_anchor_and_unsafe_delete(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        base["workspace"] = {"files": [
            {"path": "index.html", "content": "<p>x</p><p>x</p>"},
            {"path": "script.js", "content": ""},
        ], "data_fields": [], "required_capabilities": [], "capabilities": []}
        patch = WorkspacePatch.model_validate({"changes": [{
            "file": "index.html", "operation": "insert_after", "anchor": "<p>x</p>", "content": "!",
        }]})
        with self.assertRaisesRegex(WorkspacePatchError, "出现 2 次"):
            apply_workspace_patch(base, patch)
        delete = WorkspacePatch.model_validate({"changes": [{"file": "index.html", "operation": "delete_file"}]})
        with self.assertRaisesRegex(WorkspacePatchError, "不能删除"):
            apply_workspace_patch(base, delete)

    def test_workspace_patch_supports_file_lifecycle_ranges_and_metadata(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        base["workspace"] = {
            "files": [
                {"path": "index.html", "content": "<main><h1>标题</h1><p>旧内容</p></main>"},
                {"path": "script.js", "content": "const old = true;"},
            ],
            "data_fields": [], "required_capabilities": [], "capabilities": [],
        }
        patch = WorkspacePatch.model_validate({
            "changes": [
                {"file": "notes.txt", "operation": "add_file", "content": "说明"},
                {"file": "script.js", "operation": "replace_file", "content": "const next = true;"},
                {"file": "index.html", "operation": "replace_between", "anchor": "<h1>标题</h1>",
                 "end_anchor": "</p>", "content": "<input id='topic'>"},
                {"file": "index.html", "operation": "append", "content": "<!-- done -->"},
                {"file": "notes.txt", "operation": "delete_file"},
            ],
            "capabilities": [{"id": "analyze", "label": "分析", "kind": "generate_text",
                              "input_schema": {"type": "object"}}],
            "data_fields": [{"key": "topic", "label": "辩题", "kind": "text"}],
        })
        result, applied = apply_workspace_patch(base, patch)
        self.assertEqual([item.operation for item in applied], [
            "add_file", "replace_file", "replace_between", "append", "delete_file",
        ])
        self.assertIn("<input id='topic'></p></main><!-- done -->", result.workspace.entry_html)
        self.assertEqual(result.workspace.script_js, "const next = true;")
        self.assertEqual(result.workspace.capabilities[0].id, "analyze")
        self.assertEqual(result.workspace.data_fields[0].key, "topic")
        self.assertNotIn("notes.txt", [item.path for item in result.workspace.files])

    def test_patch_parser_accepts_small_json_and_rejects_unknown_operation(self) -> None:
        raw = json.dumps({"patch": {"changes": [{"file": "index.html", "operation": "append", "content": "<!--x-->"}]}, "summary": "追加标记", "assumptions": [], "limitations": []}, ensure_ascii=False)
        self.assertEqual(parse_patch_output(raw).patch.changes[0].operation, "append")
        with self.assertRaises(AgentPatchInvalidOutput):
            parse_patch_output(raw.replace('"append"', '"run_code"'))

    def test_patch_parser_distinguishes_truncation_and_unknown_fields(self) -> None:
        valid = {"patch": {"changes": [{"file": "index.html", "operation": "append", "content": "x"}]},
                 "summary": "追加内容", "assumptions": [], "limitations": []}
        with self.assertRaisesRegex(AgentPatchInvalidOutput, "JSON 不完整"):
            parse_patch_output(json.dumps(valid, ensure_ascii=False)[:-1])
        invalid = {**valid, "unexpected": True}
        with self.assertRaisesRegex(AgentPatchInvalidOutput, "不支持的字段"):
            parse_patch_output(json.dumps(invalid, ensure_ascii=False))
    def test_legacy_workspace_has_a_canonical_file_and_capability_view(self) -> None:
        workspace = WorkspacePage.model_validate(valid_output()["spec"]["workspace"])
        self.assertEqual([item.path for item in workspace_files(workspace)], ["index.html", "styles.css", "script.js"])
        self.assertEqual(workspace_capabilities(workspace), [])
        upgraded = upgrade_workspace(workspace)
        self.assertEqual([item["path"] for item in upgraded["files"]], ["index.html", "styles.css", "script.js"])
        self.assertEqual(upgraded["capabilities"], [])

    def test_v3_workspace_uses_files_and_capabilities_without_duplicate_sources(self) -> None:
        spec = valid_output()["spec"] | {"schema_version": 3}
        spec["workspace"] = {
            "files": [
                {"path": "index.html", "content": "<main>自由页面</main>"},
                {"path": "styles.css", "content": "main{color:red}"},
                {"path": "script.js", "content": ""},
            ],
            "data_fields": [], "required_capabilities": [],
            "capabilities": [{"id": "analyze", "label": "分析", "kind": "generate_text"}],
        }
        parsed = AgentSpec.model_validate(spec)
        self.assertEqual(parsed.workspace.entry_html, "<main>自由页面</main>")
        self.assertEqual(parsed.workspace.actions[0].id, "analyze")
        serialized = parsed.model_dump()
        self.assertIn("files", serialized["workspace"])
        self.assertNotIn("entry_html", serialized["workspace"])
        self.assertNotIn("actions", serialized["workspace"])

    def test_workspace_rejects_unsafe_paths_unknown_capabilities_and_oversize(self) -> None:
        base = valid_output()["spec"]["workspace"] | {
            "files": [{"path": "index.html", "content": "<main>x</main>"}],
            "capabilities": [],
        }
        with self.assertRaisesRegex(ValueError, "路径无效"):
            WorkspacePage.model_validate(base | {"files": [{"path": "../secret", "content": "x"}]})
        with self.assertRaisesRegex(ValueError, "不支持的工作台能力"):
            WorkspacePage.model_validate(base | {"capabilities": [{"id": "bad", "label": "坏", "kind": "shell"}]})
        with self.assertRaisesRegex(ValueError, "总大小"):
            WorkspacePage.model_validate(base | {"files": [{"path": "index.html", "content": "x" * 24000}, {"path": "extra.txt", "content": "x" * 24000}, {"path": "more.txt", "content": "x" * 15000}]})

    def test_capability_registry_is_host_owned(self) -> None:
        self.assertEqual(set(CAPABILITY_REGISTRY), {
            "save_record", "list_records", "delete_record", "retrieve_knowledge",
            "generate_text", "export_text",
        })
    def test_extracts_fenced_json_with_explanation(self) -> None:
        raw = "配置如下：\n```json\n" + json.dumps(valid_output(), ensure_ascii=False) + "\n```\n完成。"
        result = parse_build_output(raw)
        self.assertEqual(result.spec.workspace.entry_html, valid_output()["spec"]["workspace"]["entry_html"])

    def test_builder_retains_legacy_shape_without_generating_stages(self) -> None:
        output = valid_output()
        output["spec"].pop("workflow")
        self.assertEqual(parse_build_output(json.dumps(output, ensure_ascii=False)).spec.workflow, [])
        output["spec"]["workflow"] = [{
            "title": "立论", "objective": "形成观点", "guidance": "先提问",
        }]
        self.assertEqual(parse_build_output(json.dumps(output, ensure_ascii=False)).spec.workflow, [])

    def test_reports_field_and_keeps_invalid_actions_rejected(self) -> None:
        output = valid_output()
        output["spec"]["workspace"]["actions"] = [
            {"id": "compare", "label": "对比", "kind": "unknown_tool"}
        ]
        with self.assertRaisesRegex(AgentBuildInvalidOutput, "spec.workspace.actions.0.kind"):
            parse_build_output(json.dumps(output, ensure_ascii=False))

    def test_v3_model_output_with_legacy_workspace_fields_is_normalized(self) -> None:
        output = valid_output()
        output["spec"]["schema_version"] = 3
        workspace = output["spec"]["workspace"]
        workspace.pop("actions", None)
        parsed = parse_build_output(json.dumps(output, ensure_ascii=False))
        self.assertEqual([item.path for item in parsed.spec.workspace.files], [
            "index.html", "styles.css", "script.js",
        ])
        self.assertEqual(parsed.spec.workspace.capabilities, [])

    def test_v3_model_output_with_null_file_views_is_normalized(self) -> None:
        output = valid_output()
        output["spec"]["schema_version"] = 3
        output["spec"]["workspace"]["files"] = None
        output["spec"]["workspace"]["capabilities"] = None
        parsed = parse_build_output(json.dumps(output, ensure_ascii=False))
        self.assertEqual(parsed.spec.workspace.files[0].path, "index.html")
        self.assertEqual(parsed.spec.workspace.capabilities, [])

    def test_reports_truncated_json(self) -> None:
        raw = json.dumps(valid_output(), ensure_ascii=False)[:-1]
        with self.assertRaisesRegex(AgentBuildInvalidOutput, "JSON 不完整"):
            parse_build_output(raw)

    async def test_retry_uses_validation_reason_without_replaying_page(self) -> None:
        output = valid_output()
        invalid = json.dumps(output, ensure_ascii=False)[:-1] + "UNIQUE_FAILED_PAGE_MARKER"
        settings = builder_settings()
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   side_effect=[Completion(invalid, "model"), Completion(json.dumps(output, ensure_ascii=False), "model")]) as generate:
            result = await build_agent_preview(settings, "制作正反方对比工作台")
        self.assertEqual(result.spec.name, "正反方对比工作台")
        self.assertEqual(generate.await_count, 2)
        retry_messages = generate.await_args.kwargs["messages"]
        self.assertEqual(len(retry_messages), 2)
        self.assertIn("上次生成失败", retry_messages[-1]["content"])
        self.assertNotIn("UNIQUE_FAILED_PAGE_MARKER", retry_messages[-1]["content"])

    async def test_vllm_prefers_json_schema_and_falls_back_for_older_servers(self) -> None:
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            requests.append(payload)
            if len(requests) == 1:
                return httpx.Response(400, json={"error": "json_schema unsupported"})
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient

        def client(*args, **kwargs):
            return real_client(transport=transport, **kwargs)

        settings = type("SettingsStub", (), {
            "vllm_api_key": "EMPTY", "vllm_model": "model", "vllm_base_url": "http://test/v1",
        })()
        with patch("app.providers.httpx.AsyncClient", side_effect=client):
            answer = await call_vllm(settings, [], 0.2, 12000, {"type": "object"})
        self.assertEqual(answer.text, "{}")
        self.assertEqual(requests[0]["response_format"]["type"], "json_schema")
        self.assertEqual(requests[1]["response_format"], {"type": "json_object"})

    def test_unterminated_string_far_from_end_is_reported_as_truncation(self) -> None:
        # Observed with Ollama's 4096 default window: the decoder reports the
        # position where the cut string began, well before the end of text.
        output = valid_output()
        output["spec"]["instructions"] = "分析双方论点与证据。" * 20
        raw = json.dumps(output, ensure_ascii=False)
        raw = raw[:raw.index("分析双方论点与证据。") + 120]
        with self.assertRaisesRegex(AgentBuildInvalidOutput, "JSON 不完整"):
            parse_build_output(raw)

    async def test_length_stop_is_not_retried_and_names_the_context_window(self) -> None:
        cut = json.dumps(valid_output(), ensure_ascii=False)[:300]
        truncated = Completion(cut, "gemma4:e2b", finish_reason="length",
                               prompt_tokens=3922, output_tokens=174, context_limit=4096)
        with patch("app.agent_builder.complete", new_callable=AsyncMock, return_value=truncated) as generate:
            with self.assertRaisesRegex(AgentBuildTruncated, r"上下文窗口已用尽.*3922.*174.*OLLAMA_NUM_CTX=4096.*诊断编号"):
                await build_agent_preview(builder_settings(), "制作正反方对比工作台", valid_output()["spec"])
        self.assertEqual(generate.await_count, 1)

    async def test_patch_length_stop_is_not_retried(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        base["workspace"] = {
            "files": [{"path": "index.html", "content": "<main>页面</main>"}],
            "data_fields": [], "required_capabilities": [], "capabilities": [],
        }
        truncated = Completion('{"patch":{"changes":[{"file":"index.html","operation":"append","content":"',
                               "gemma4:12b", finish_reason="length", prompt_tokens=1600,
                               output_tokens=120, context_limit=16384)
        with patch("app.agent_builder.complete", new_callable=AsyncMock, return_value=truncated) as generate:
            with self.assertRaisesRegex(AgentPatchInvalidOutput, "输出被截断"):
                await build_agent_patch_preview(builder_settings(), "增加内容", base)
        self.assertEqual(generate.await_count, 1)

    async def test_duplicate_css_anchor_retries_with_full_file_replacement(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        css = ".settings{background:white}.settings{border:3px solid #333}"
        base["workspace"] = {"files": [{"path": "index.html", "content": "<main class='settings'>页面</main>"},
                                       {"path": "styles.css", "content": css}],
                             "data_fields": [], "required_capabilities": [], "capabilities": []}
        ambiguous = {"patch": {"changes": [{"file": "styles.css", "operation": "insert_after",
                                             "anchor": ".settings", "content": "background:#eee;"}]},
                     "summary": "浅灰底色", "assumptions": [], "limitations": []}
        fixed_css = ".settings{background:#eee;border:3px solid #333}.settings{border:3px solid #333}"
        fixed = {"patch": {"changes": [{"file": "styles.css", "operation": "replace_file",
                                         "content": fixed_css}]},
                 "summary": "浅灰底色", "assumptions": [], "limitations": []}
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   side_effect=[Completion(json.dumps(ambiguous), "model"), Completion(json.dumps(fixed), "model")]) as generate:
            preview = await build_agent_patch_preview(builder_settings(), "将边框内部空间用一层浅灰色覆盖", base)
        self.assertEqual(generate.await_count, 2)
        self.assertIn("使用 replace_file", generate.await_args.kwargs["messages"][-1]["content"])
        self.assertEqual(preview.spec.workspace.styles_css, fixed_css)

    async def test_oversized_css_insert_is_rejected_and_retried(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        css = "body{color:#333}.settings{background:white;border:3px solid #333}"
        base["workspace"] = {"files": [{"path": "index.html", "content": "<main class='settings'>页面</main>"},
                                       {"path": "styles.css", "content": css}],
                             "data_fields": [], "required_capabilities": [], "capabilities": []}
        bad = {"patch": {"changes": [{"file": "styles.css", "operation": "insert_after",
                                       "anchor": "body{", "content": "body{background:#eee}" * 30}]},
               "summary": "浅灰底色", "assumptions": [], "limitations": []}
        good_css = "body{color:#333}.settings{background:#eee;border:3px solid #333}"
        good = {"patch": {"changes": [{"file": "styles.css", "operation": "replace_file",
                                        "content": good_css}]},
                "summary": "浅灰底色", "assumptions": [], "limitations": []}
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   side_effect=[Completion(json.dumps(bad), "model"), Completion(json.dumps(good), "model")]) as generate:
            preview = await build_agent_patch_preview(builder_settings(), "将边框内部空间用一层浅灰色覆盖", base)
        self.assertEqual(generate.await_count, 2)
        self.assertIn("CSS 片段过大", generate.await_args.kwargs["messages"][-1]["content"])
        self.assertEqual(preview.spec.workspace.styles_css, good_css)

    async def test_border_fill_requires_existing_panels_to_be_light_gray(self) -> None:
        base = valid_output()["spec"] | {"schema_version": 3}
        base["workspace"] = {"files": [{"path": "index.html", "content": "<main><section class='settings'></section><section class='results'></section></main>"},
                                       {"path": "styles.css", "content": ".settings,.results{background:white;border:3px solid #333}"}],
                             "data_fields": [], "required_capabilities": [], "capabilities": []}
        bad_css = ".settings,.results{background:white;border:3px solid #333}.settings,.results::before{background:#eee}"
        good_css = ".settings,.results{background:#eee;border:3px solid #333}"
        def output(css):
            return {"patch": {"changes": [{"file": "styles.css", "operation": "replace_file", "content": css}]},
                    "summary": "浅灰底色", "assumptions": [], "limitations": []}
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   side_effect=[Completion(json.dumps(output(bad_css)), "model"),
                                Completion(json.dumps(output(good_css)), "model")]) as generate:
            preview = await build_agent_patch_preview(builder_settings(), "将边框内部空间用一层浅灰色覆盖", base)
        self.assertEqual(generate.await_count, 2)
        self.assertIn("边框内仍非浅灰", generate.await_args.kwargs["messages"][-1]["content"])
        self.assertEqual(preview.spec.workspace.styles_css, good_css)

    async def test_complete_json_is_accepted_even_when_stopped_at_length(self) -> None:
        complete_output = Completion(json.dumps(valid_output(), ensure_ascii=False), "model", finish_reason="length")
        with patch("app.agent_builder.complete", new_callable=AsyncMock, return_value=complete_output):
            result = await build_agent_preview(builder_settings(), "制作正反方对比工作台")
        self.assertEqual(result.spec.name, "正反方对比工作台")

    async def test_failures_log_metadata_and_save_output_only_when_enabled(self) -> None:
        invalid = Completion('{"spec": {"name": "UNIQUE_PRIVATE_MARKER"}} trailing', "model",
                             finish_reason="stop", prompt_tokens=100, output_tokens=20)
        for debug_dir in ("", tempfile.mkdtemp()):
            with patch("app.agent_builder.complete", new_callable=AsyncMock, return_value=invalid), \
                    self.assertLogs("app.agent_builder", "WARNING") as logs, \
                    self.assertRaises(AgentBuildInvalidOutput) as raised:
                await build_agent_preview(builder_settings(debug_dir), "制作正反方对比工作台")
            request_id = str(raised.exception).rsplit("诊断编号 ", 1)[1]
            self.assertEqual(len(logs.records), 3)
            self.assertIn(request_id, logs.output[0])
            self.assertIn("finish=stop prompt_tokens=100 output_tokens=20", logs.output[0])
            self.assertNotIn("UNIQUE_PRIVATE_MARKER", "\n".join(logs.output))
            if debug_dir:
                saved = sorted(os.listdir(debug_dir))
                self.assertEqual(saved, [f"{request_id}-{attempt}.txt" for attempt in (1, 2, 3)])
                path = os.path.join(debug_dir, saved[0])
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                with open(path, encoding="utf-8") as handle:
                    self.assertIn("UNIQUE_PRIVATE_MARKER", handle.read())

    def test_unused_actions_matches_literal_calls_outside_comments(self) -> None:
        self.assertEqual(unused_actions(page("const {text} = await window.agentAction('analyze', {prompt: 'x'});")), [])
        self.assertEqual(unused_actions(page('agentAction ( "analyze" )')), [])
        commented = page("// await window.agentAction('analyze', {})\n/* agentAction('analyze') */ out.textContent = '固定模板';")
        self.assertEqual([action.id for action in unused_actions(commented)], ["analyze"])
        # A computed id cannot be matched statically, so usage is unknown.
        self.assertEqual(unused_actions(page("const id = 'analyze'; await window.agentAction(id, {});")), [])
        self.assertEqual(unused_actions(None), [])
        with self.assertRaisesRegex(AgentBuildInvalidOutput, "未声明的操作：save_draft"):
            unused_actions(page("await window.agentAction('analyze', {}); await window.agentAction('save_draft', {});"))

    async def test_unused_action_gets_one_retry_with_hint(self) -> None:
        fake = Completion(json.dumps(page_output("out.textContent = '固定模板';"), ensure_ascii=False), "model")
        wired = Completion(json.dumps(page_output("out.textContent = (await window.agentAction('analyze', {prompt: 'x'})).text;"),
                                      ensure_ascii=False), "model")
        with patch("app.agent_builder.complete", new_callable=AsyncMock, side_effect=[fake, wired]) as generate:
            result = await build_agent_preview(builder_settings(), "制作正反方对比工作台")
        self.assertEqual(result.warnings, [])
        self.assertIn("window.agentAction", result.spec.workspace.script_js)
        hint = generate.await_args.kwargs["messages"][-1]["content"]
        self.assertIn("window.agentAction('analyze', {prompt: 任务说明, context: 页面输入})", hint)
        self.assertIn("不是类型 generate_text", hint)
        self.assertNotIn("固定模板", hint)

        with patch("app.agent_builder.complete", new_callable=AsyncMock, return_value=fake) as generate:
            result = await build_agent_preview(builder_settings(), "制作正反方对比工作台")
        self.assertEqual(generate.await_count, 2)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("「对比分析」（analyze）已声明为调用模型生成文字", result.warnings[0])

    async def test_failed_action_retry_returns_first_preview(self) -> None:
        fake = Completion(json.dumps(page_output("out.textContent = '固定模板';"), ensure_ascii=False), "model")
        for failed in (Completion("{not json", "model"), Completion('{"spec": {', "model", finish_reason="length")):
            with patch("app.agent_builder.complete", new_callable=AsyncMock, side_effect=[fake, failed]):
                result = await build_agent_preview(builder_settings(), "制作正反方对比工作台")
            self.assertEqual(result.spec.workspace.script_js, "out.textContent = '固定模板';")
            self.assertEqual(len(result.warnings), 1)

    async def test_slow_generation_skips_action_retry(self) -> None:
        slow = Completion(json.dumps(page_output("out.textContent = '固定模板';"), ensure_ascii=False), "model",
                          elapsed_ms=61_000)
        with patch("app.agent_builder.complete", new_callable=AsyncMock, return_value=slow) as generate:
            result = await build_agent_preview(builder_settings(), "制作正反方对比工作台")
        self.assertEqual(generate.await_count, 1)
        self.assertEqual(len(result.warnings), 1)

    async def test_ollama_sets_context_window_and_returns_stop_metadata(self) -> None:
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={"message": {"content": "{}"}, "done_reason": "length",
                                             "prompt_eval_count": 3922, "eval_count": 170})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient

        def client(*args, **kwargs):
            return real_client(transport=transport, **kwargs)

        def settings(num_ctx: int) -> object:
            return type("SettingsStub", (), {
                "ollama_model": "gemma4:e2b", "ollama_base_url": "http://test", "ollama_think": False,
                "ollama_num_ctx": num_ctx,
            })()

        with patch("app.providers.httpx.AsyncClient", side_effect=client):
            completion = await call_ollama(settings(4096), [], 0.2, 12000, {"type": "object"})
            await call_ollama(settings(0), [], 0.2, 12000)
        self.assertEqual(requests[0]["options"], {"temperature": 0.2, "num_predict": 12000, "num_ctx": 4096})
        self.assertNotIn("num_ctx", requests[1]["options"])
        self.assertTrue(completion.truncated)
        self.assertTrue(completion.context_exhausted)
        self.assertEqual((completion.prompt_tokens, completion.output_tokens, completion.context_limit),
                         (3922, 170, 4096))


if __name__ == "__main__":
    unittest.main()
