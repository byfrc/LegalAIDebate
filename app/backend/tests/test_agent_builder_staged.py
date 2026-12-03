from __future__ import annotations

import json
import unittest
from unittest.mock import AsyncMock, patch

from app.agent_builder import AgentBuildInvalidOutput, AgentBuildTruncated, build_agent_preview
from app.agent_builder_staged import _html_binding_issues, _requirement_checks, RequirementContract
from app.providers import Completion
from app.agent_spec import WorkspacePage
from app.workspace_contract_check import workspace_contract_issues, workspace_layout_issues, workspace_source_issues


def settings():
    return type("SettingsStub", (), {"model_provider": "ollama", "agent_builder_pipeline": "staged"})()


def completion(data, *, truncated=False):
    return Completion(json.dumps(data, ensure_ascii=False), "test-model", finish_reason="length" if truncated else "stop",
                      output_tokens=100)


def requirements(page=True):
    return {"requirements": [{"request": "输入辩题", "priority": "must", "origin": "explicit",
                              "expected": "辩题输入框", "check": "可以输入并保留文字"}],
            "needs_page": page, "assumptions": [], "limitations": []}


def base():
    return {"name": "辩题助手", "description": "研究辩题", "role": "法学教练",
            "instructions": "等待用户输入辩题。", "response_style": "简洁",
            "use_public_knowledge_default": False, "summary": "提供辩题训练。"}


def page(script=""):
    return {"workspace": {"files": [
        {"path": "index.html", "content": "<main><input aria-label='辩题'></main>"},
        {"path": "styles.css", "content": "main{max-width:60rem;margin:auto}"},
        {"path": "script.js", "content": script},
    ], "capabilities": [], "data_fields": [], "required_capabilities": []},
            "summary": "可在页面输入辩题。"}


def action_page(script):
    result = page(script)
    result["workspace"]["capabilities"] = [
        {"id": "generate_text", "label": "生成辩词", "kind": "generate_text", "input_schema": {}},
        {"id": "retrieve_knowledge", "label": "检索资料", "kind": "retrieve_knowledge", "input_schema": {}},
    ]
    return result


class StagedBuilderTests(unittest.IsolatedAsyncioTestCase):
    async def test_text_agent_skips_page_call_and_contract_is_transient(self):
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements(False)), completion(base())]) as generate:
            preview = await build_agent_preview(settings(), "只用对话，不要页面")
        self.assertEqual(generate.await_count, 2)
        self.assertIsNone(preview.spec.workspace)
        self.assertEqual(preview.spec.schema_version, 1)
        self.assertNotIn("requirements", preview.model_dump_json())
        self.assertEqual(preview.model_used, "test-model")

    async def test_mock_provider_can_use_staged_protocol(self):
        stub = settings()
        stub.model_provider = "mock"
        preview = await build_agent_preview(stub, "只用对话")
        self.assertIsNone(preview.spec.workspace)
        self.assertEqual(preview.model_used, "mock")

    async def test_local_page_needs_no_platform_capability(self):
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), completion(page())]) as generate:
            preview = await build_agent_preview(settings(), "做一个可输入辩题的本地页面")
        self.assertEqual(generate.await_count, 3)
        self.assertEqual(preview.spec.schema_version, 3)
        self.assertEqual(preview.spec.workspace.capabilities, [])
        self.assertEqual(preview.spec.workspace.files[0].path, "index.html")
        self.assertIn("不要套固定辩论模板", generate.await_args.args[1][0]["content"])

    async def test_undeclared_action_has_validation_stage_diagnostic(self):
        invalid_page = page("window.agentAction('analyze', {prompt:'x'})")
        failed_fix = {"patch": {"changes": [{"file": "script.js", "operation": "replace_file",
                                               "content": "window.agentAction('analyze', {prompt:'x'})"}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), completion(invalid_page), completion(failed_fix)]):
            with self.assertRaisesRegex(AgentBuildInvalidOutput, "页面修复阶段.*诊断编号"):
                await build_agent_preview(settings(), "页面分析")

    async def test_bad_requirements_do_not_advance_or_log_private_text(self):
        private = "PRIVATE_USER_TEXT_MARKER"
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   return_value=Completion('{"requirements": ["' + private, "test-model", output_tokens=20)) as generate, \
             self.assertLogs("app.agent_builder_staged", "WARNING") as logs:
            with self.assertRaisesRegex(AgentBuildInvalidOutput, "需求抽取阶段.*诊断编号"):
                await build_agent_preview(settings(), private)
        self.assertEqual(generate.await_count, 1)
        self.assertNotIn(private, "\n".join(logs.output))

    async def test_truncated_page_is_not_retried(self):
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), Completion('{', "test-model", finish_reason="length")]) as generate:
            with self.assertRaisesRegex(AgentBuildTruncated, "页面生成阶段.*诊断编号"):
                await build_agent_preview(settings(), "做页面")
        self.assertEqual(generate.await_count, 3)

    def test_contract_check_catches_sample_protocol_error(self):
        broken = WorkspacePage.model_validate(action_page(
            "const a = await window.agentAction('generate_text', {topic: topic,role: role,phase: phase});"
            "editor.value = a.content;"
            "await window.agentAction('retrieve_knowledge', {keywords: keywords});"
        )["workspace"])
        self.assertEqual(workspace_contract_issues(broken), [
            "generate_text.missing_prompt", "retrieve_knowledge.missing_query",
            "generate_text.missing_text_read", "generate_text.preview_marker_unused",
        ])

    def test_contract_check_rejects_unformatted_evidence_array(self):
        candidate = WorkspacePage.model_validate(action_page(
            "const a=await window.agentAction('generate_text',{prompt:'x'});editor.value=a.text;"
            "const result=await window.agentAction('retrieve_knowledge',{query:'x'});"
            "resultBox.innerText=result.evidence;"
        )["workspace"])
        self.assertEqual(workspace_contract_issues(candidate), ["retrieve_knowledge.unformatted_evidence",
                                                              "generate_text.preview_marker_unused"])

    def test_contract_check_rejects_object_context_and_missing_html_id(self):
        candidate = WorkspacePage.model_validate(action_page(
            "const button=document.getElementById('missing');"
            "const a=await window.agentAction('generate_text',{prompt:'x',context:{topic:'x'}});editor.value=a.text;"
            "await window.agentAction('retrieve_knowledge',{query:'x'});"
        )["workspace"])
        self.assertIn("generate_text.context_not_string", workspace_contract_issues(candidate))
        self.assertEqual(_html_binding_issues(candidate), ["script.missing_html_element"])

    def test_mobile_fixed_minimum_width_requires_css_fix(self):
        candidate = WorkspacePage.model_validate(page()["workspace"])
        candidate.files[1].content = ".left{min-width:400px}@media(max-width:768px){.left{width:100%}}"
        candidate.styles_css = candidate.files[1].content
        self.assertEqual(workspace_layout_issues(candidate, "手机端单列"), ["layout.mobile_min_width"])
        candidate.styles_css += "@media(max-width:768px){.left{min-width:0}}"
        self.assertEqual(workspace_layout_issues(candidate, "手机端单列"), [])

    def test_source_checks_find_bad_css_and_bridge_override(self):
        candidate = WorkspacePage.model_validate(page("window.agentAction = () => Promise.resolve({});")["workspace"])
        candidate.styles_css = ".button{\\n color:blue;}"
        candidate.files[1].content = candidate.styles_css
        self.assertIn("css.literal_newline_escape", workspace_source_issues(candidate, "蓝色样式"))
        self.assertIn("script.overrides_platform_bridge", workspace_source_issues(candidate, "蓝色样式"))

    def test_preview_marker_cannot_be_overwritten_after_success(self):
        candidate = WorkspacePage.model_validate(action_page(
            "const a=await window.agentAction('generate_text',{prompt:'x'});"
            "editor.value=a.text;"
            "if(a.preview){status.textContent='预览模拟';}"
            "status.textContent='生成成功';"
        )["workspace"])
        self.assertIn("generate_text.preview_marker_cleared", workspace_contract_issues(candidate))

    def test_preview_marker_may_persist_after_success(self):
        candidate = WorkspacePage.model_validate(action_page(
            "const a=await window.agentAction('generate_text',{prompt:'x'});"
            "editor.value=a.text;"
            "status.textContent=a.preview?'预览模拟':'生成成功';"
        )["workspace"])
        self.assertNotIn("generate_text.preview_marker_cleared", workspace_contract_issues(candidate))

    def test_complex_requirements_report_missing_inputs(self):
        contract = RequirementContract.model_validate({"requirements": [
            {"request": "分别输入正反方辩词", "priority": "must", "origin": "explicit",
             "expected": "正反方输入", "check": "分别输入"},
            {"request": "二辩和三辩多轮输入", "priority": "must", "origin": "explicit",
             "expected": "可新增并编辑", "check": "多轮保留"},
        ], "needs_page": True})
        candidate = WorkspacePage.model_validate(page()["workspace"])
        checks = _requirement_checks(contract, candidate)
        self.assertEqual([item["status"] for item in checks], ["unmet", "unmet"])

    async def test_missing_requirement_reaches_targeted_repair_and_is_rechecked(self):
        contract = {"requirements": [{"request": "分别输入正反方辩词", "priority": "must",
                                      "origin": "explicit", "expected": "正反方输入", "check": "分别输入"}],
                    "needs_page": True}
        candidate = page()
        candidate["workspace"]["files"][0]["content"] = "<main><input id='topic'></main>"
        fixed_html = "<main><label>正方<input id='pro'></label><label>反方<input id='con'></label></main>"
        fix = {"patch": {"changes": [{"file": "index.html", "operation": "replace_file",
                                       "content": fixed_html}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(contract), completion(base()), completion(candidate), completion(fix)]) as generate:
            result = await build_agent_preview(settings(), "分别输入正反方辩词")
        self.assertEqual(generate.await_count, 4)
        self.assertIn("【未满足的需求】", generate.await_args.args[1][1]["content"])
        self.assertIn(fixed_html, result.spec.workspace.entry_html)
        self.assertEqual(result.requirement_checks[0].status, "pending")

    async def test_repair_that_leaves_requirement_unmet_fails(self):
        contract = {"requirements": [{"request": "分别输入正反方辩词", "priority": "must",
                                      "origin": "explicit", "expected": "正反方输入", "check": "分别输入"}],
                    "needs_page": True}
        candidate = page()
        fix = {"patch": {"changes": [{"file": "index.html", "operation": "replace_file",
                                       "content": "<main><input aria-label='辩题'></main>"}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(contract), completion(base()), completion(candidate), completion(fix)]):
            with self.assertRaisesRegex(AgentBuildInvalidOutput, "页面修复阶段.*诊断编号"):
                await build_agent_preview(settings(), "分别输入正反方辩词")

    async def test_repairs_only_script_and_rechecks_protocol(self):
        broken = action_page(
            "const a=await window.agentAction('generate_text',{topic:topic});editor.value=a.content;"
            "await window.agentAction('retrieve_knowledge',{keywords:keywords});"
        )
        repaired = (
            "const a=await window.agentAction('generate_text',{prompt:'生成辩词',context:topic});"
            "editor.value=a.text;status.textContent=a.preview?'预览模拟':'完成';"
            "await window.agentAction('retrieve_knowledge',{query:keywords});"
        )
        fix = {"patch": {"changes": [{"file": "script.js", "operation": "replace_file", "content": repaired}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), completion(broken), completion(fix)]) as generate:
            with self.assertRaisesRegex(AgentBuildInvalidOutput, "页面修复阶段"):
                await build_agent_preview(settings(), "做页面")
        self.assertEqual(generate.await_count, 4)

    async def test_failed_repair_does_not_return_broken_preview(self):
        broken = action_page(
            "const a=await window.agentAction('generate_text',{topic:topic});editor.value=a.content;"
            "await window.agentAction('retrieve_knowledge',{keywords:keywords});"
        )
        fix = {"patch": {"changes": [{"file": "script.js", "operation": "replace_file", "content": broken["workspace"]["files"][2]["content"]}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), completion(broken), completion(fix)]) as generate:
            with self.assertRaisesRegex(AgentBuildInvalidOutput, "页面修复阶段.*诊断编号"):
                await build_agent_preview(settings(), "做页面")
        self.assertEqual(generate.await_count, 4)

    async def test_missing_script_and_required_capability_must_not_pass(self):
        incomplete = page()
        incomplete["workspace"]["files"] = incomplete["workspace"]["files"][:2]
        incomplete["workspace"]["files"][0]["content"] = "<button id='generate'>生成辩词</button>"
        repair = {"patch": {"changes": [{"file": "script.js", "operation": "add_file",
                                          "content": "window.agentAction('generate_text',{prompt:'x'}).then(x=>{out.value=x.text;status.textContent=x.preview?'预览模拟':'完成'})"}],
                            "capabilities": [{"id": "generate_text", "label": "生成辩词",
                                              "kind": "generate_text", "input_schema": {}}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), completion(incomplete), completion(repair)]) as generate:
            with self.assertRaisesRegex(AgentBuildInvalidOutput, "页面修复阶段"):
                await build_agent_preview(settings(), "点击生成辩词，调用 generate_text")
        self.assertEqual(generate.await_count, 4)

    async def test_mobile_width_issue_can_repair_css(self):
        candidate = page()
        candidate["workspace"]["files"][1]["content"] = ".panel{min-width:400px}@media(max-width:768px){.panel{width:100%}}"
        fix = {"patch": {"changes": [{"file": "styles.css", "operation": "replace_file",
                                      "content": ".panel{min-width:400px}@media(max-width:768px){.panel{min-width:0;width:100%}}"}]}}
        with patch("app.agent_builder_staged.complete", new_callable=AsyncMock,
                   side_effect=[completion(requirements()), completion(base()), completion(candidate), completion(fix)]) as generate:
            result = await build_agent_preview(settings(), "做一个手机端单列页面")
        self.assertEqual(generate.await_count, 4)
        self.assertIn("min-width:0", result.spec.workspace.styles_css)


if __name__ == "__main__":
    unittest.main()
