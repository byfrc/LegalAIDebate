import json
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.agent_builder import (
    AgentBuildInvalidOutput, AgentPatchInvalidOutput, parse_build_output,
    parse_patch_output, unused_actions,
)
from app.agent_spec import WorkspacePage
from app.providers import Completion
from test_agent_builder_output import valid_output
from test_api_security import ApiTestBase


def debate(capabilities, action="judge"):
    output = valid_output()
    output["spec"].update(schema_version=3, workspace={
        "files": [
            {"path": "index.html", "content": "<main><textarea id='pro'></textarea><input id='topic'><textarea id='con'></textarea><button id='go'>评判</button><div id='result'></div></main>"},
            {"path": "styles.css", "content": "main{display:grid;grid-template-columns:1fr 1fr 1fr}"},
            {"path": "script.js", "content": f"""
                const byId = id => document.getElementById(id);
                byId('go').onclick = async () => {{
                    const context = ['pro','topic','con'].map(id => byId(id).value).join(' / ');
                    const answer = await window.agentAction('{action}', {{prompt:'判断哪方更有说服力并说明理由', context}});
                    window.agentMarkdown.render(byId('result'), answer.text);
                }};"""},
        ],
        "capabilities": capabilities,
    })
    return output


class GeneratedCapabilities(unittest.TestCase):
    def test_model_only_encodings(self):
        item = {"id": "judge", "label": "评判", "kind": "generate_text"}
        for raw in (item, [item], json.dumps([item]), {"judge": "generate_text"},
                    {"judge": {"kind": "generate_text"}}, {"generate_text": {"id": "judge"}}):
            with self.subTest(raw=raw):
                workspace = parse_build_output(json.dumps(debate(raw))).spec.workspace
                self.assertEqual(unused_actions(workspace), [])
                self.assertEqual(workspace.actions[0].id, "judge")
                self.assertEqual(workspace.capabilities[0].kind, "generate_text")
                self.assertEqual(WorkspacePage.model_validate(workspace.model_dump()), workspace)
        for raw in ("generate_text", ["generate_text"], {"generate_text": True, "delete_record": False}):
            workspace = parse_build_output(json.dumps(debate(raw, "generate_text"))).spec.workspace
            self.assertEqual([a.id for a in workspace.actions], ["generate_text"])
        with self.assertRaises(ValidationError):
            WorkspacePage.model_validate(debate(item)["spec"]["workspace"])

    def test_invalid_or_ambiguous_operations_still_rejected(self):
        for raw in ({"judge": "unknown"}, {"judge": {"kind": "generate_text", "id": "other"}},
                    {"generate_text": "delete_record"}, {"shell": True}, ["generate_text"] * 2,
                    {"judge": {"kind": "generate_text", "unexpected": "x"}},
                    '{"judge":"generate_text","judge":"save_record"}', True):
            with self.subTest(raw=raw), self.assertRaises(AgentBuildInvalidOutput):
                parse_build_output(json.dumps(debate(raw)))
        result = parse_build_output(json.dumps(debate({"other": "generate_text"})))
        with self.assertRaisesRegex(AgentBuildInvalidOutput, "未声明"):
            unused_actions(result.spec.workspace)

    def test_patch_uses_same_normalization(self):
        data = {"patch": {"changes": [], "capabilities": {"judge": "generate_text"}},
                "summary": "修改工作台", "assumptions": [], "limitations": []}
        self.assertEqual(parse_patch_output(json.dumps(data)).patch.capabilities[0].id, "judge")
        data["patch"]["capabilities"] = {"judge": "shell"}
        with self.assertRaises(AgentPatchInvalidOutput):
            parse_patch_output(json.dumps(data))


class DebatePreviewTest(ApiTestBase):
    def test_debate_preview_draft_publish_and_run(self):
        headers = {"Authorization": "Bearer " + self.register_and_login("debate-builder")}
        def post(path, **body):
            response = self.client.post("/api/" + path, headers=headers, json=body)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        output = debate({"judge": {"label": "评判双方", "kind": "generate_text"}})
        with patch("app.agent_builder.complete", new_callable=AsyncMock,
                   return_value=Completion(json.dumps(output), "fixture")) as model:
            preview = post("agents/build-preview", prompt="为我制作一个法学辩论赛的工作台，左侧是正方辩词，右侧是反方辩词，中间输入辩题，输出谁更有说服力并解释原因。将页面做得尽可能的好看")
            model.assert_awaited_once()
        saved = post("agents", **preview["spec"], publish=False)
        self.assertEqual(saved["workspace"]["capabilities"][0]["id"], "judge")
        post(f"agents/{saved['agent_id']}/publish", version_id=saved["current_draft_version_id"],
             expected_revision=saved["revision"])
        chat = post("conversations", agent_id=saved["agent_id"])
        with patch("app.main.generate", new_callable=AsyncMock, return_value=("正方的依据更充分", "fixture")):
            result = post(f"conversations/{chat['conversation_id']}/workspace/actions", action_id="judge",
                          payload={"prompt": "裁判", "context": "正方 / 辩题 / 反方", "use_rag": False})
            self.assertEqual(result["result"]["text"], "正方的依据更充分")
