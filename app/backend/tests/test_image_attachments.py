from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image
from sqlite_backup import backup_bundle, restore_bundle, backup_database
from app.providers import _provider_messages
from app.agent_spec import AgentSpec
from app.schemas import AgentBuildPreview
from app.image_attachments import cleanup_images

from test_api_security import ApiTestBase, main_module, settings


def picture() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (80, 50), "white").save(output, format="PNG")
    return output.getvalue()


class ImageAttachmentTests(ApiTestBase):
    def setUp(self):
        super().setUp()
        settings.image_dir = settings.conversation_db_path.parent / "images"

    def test_upload_permissions_chat_and_history(self):
        alice = {"Authorization": f"Bearer {self.register_and_login('image-alice')}"}
        bob = {"Authorization": f"Bearer {self.register_and_login('image-bob')}"}
        response = self.client.post("/api/images", headers=alice, files={"file": ("sample.png", picture(), "image/png")})
        self.assertEqual(response.status_code, 200, response.text)
        image_id = response.json()["image_id"]
        self.assertEqual(self.client.get(f"/api/images/{image_id}", headers=bob).status_code, 404)
        self.assertEqual(self.client.get(f"/api/images/{image_id}", headers=alice).headers["content-type"], "image/jpeg")
        conversation = self.client.post("/api/conversations", headers=alice,
                                        json={"title": "图片测试", "subject": "law", "agent_mode": "qa"}).json()
        request = {"conversation_id": conversation["conversation_id"],
                   "messages": [{"role": "user", "content": "", "image_ids": [image_id]}], "use_rag": False}
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("看到图片", "visual-test")) as model:
            answer = self.client.post("/api/chat", headers=alice, json=request)
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertTrue(model.await_args.kwargs["messages"][-1]["_images"])
        detail = self.client.get(f"/api/conversations/{conversation['conversation_id']}", headers=alice).json()
        self.assertEqual(detail["messages"][0]["images"][0]["image_id"], image_id)
        self.assertEqual(self.client.get(f"/api/conversations/{conversation['conversation_id']}/images/{image_id}", headers=alice).status_code, 200)
        self.assertEqual(self.client.get(f"/api/images/{image_id}", headers=alice).status_code, 404)
        self.assertEqual(self.client.post("/api/chat", headers=alice, json=request).status_code, 404)
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("继续讨论", "visual-test")) as followup:
            second = self.client.post("/api/chat", headers=alice,
                                      json={"conversation_id": conversation["conversation_id"],
                                            "messages": [{"role": "user", "content": "继续", "image_ids": []}], "use_rag": False})
        self.assertEqual(second.status_code, 200, second.text)
        self.assertTrue(any(item.get("_images") for item in followup.await_args.kwargs["messages"][:-1]))
        backup = settings.conversation_db_path.parent / "bundle.zip"
        with self.assertRaises(RuntimeError):
            backup_database(settings.conversation_db_path, settings.conversation_db_path.parent / "db-only.sqlite3")
        backup_bundle(settings.conversation_db_path, settings.image_dir, backup)
        restored_db = settings.conversation_db_path.parent / "restored.sqlite3"
        restored_images = settings.conversation_db_path.parent / "restored-images"
        restore_bundle(backup, restored_db, restored_images)
        self.assertTrue((restored_images / (image_id + ".jpg")).is_file())

    def test_rejects_fake_image_and_preserves_on_model_failure(self):
        headers = {"Authorization": f"Bearer {self.register_and_login('image-failure')}"}
        fake = self.client.post("/api/images", headers=headers, files={"file": ("fake.png", b"not an image", "image/png")})
        self.assertEqual(fake.status_code, 422)
        image_id = self.client.post("/api/images", headers=headers,
                                    files={"file": ("sample.png", picture(), "image/png")}).json()["image_id"]
        conversation = self.client.post("/api/conversations", headers=headers,
                                        json={"title": "失败测试", "subject": "law", "agent_mode": "qa"}).json()
        request = {"conversation_id": conversation["conversation_id"],
                   "messages": [{"role": "user", "content": "描述图片", "image_ids": [image_id]}], "use_rag": False}
        with patch.object(main_module, "generate", new_callable=AsyncMock, side_effect=RuntimeError("model down")):
            self.assertEqual(self.client.post("/api/chat", headers=headers, json=request).status_code, 502)
        self.assertEqual(len(self.client.get(f"/api/conversations/{conversation['conversation_id']}", headers=headers).json()["messages"]), 0)
        self.assertEqual(self.client.get(f"/api/images/{image_id}", headers=headers).status_code, 200)

    def test_delete_conversation_removes_file(self):
        headers = {"Authorization": f"Bearer {self.register_and_login('image-delete')}"}
        image_id = self.client.post("/api/images", headers=headers,
                                    files={"file": ("sample.png", picture(), "image/png")}).json()["image_id"]
        conversation = self.client.post("/api/conversations", headers=headers,
                                        json={"title": "删除测试", "subject": "law", "agent_mode": "qa"}).json()
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("描述", "visual-test")):
            self.client.post("/api/chat", headers=headers, json={"conversation_id": conversation["conversation_id"],
                             "messages": [{"role": "user", "content": "图", "image_ids": [image_id]}], "use_rag": False})
        path = settings.image_dir / (image_id + ".jpg")
        self.assertTrue(path.exists())
        self.assertEqual(self.client.delete(f"/api/conversations/{conversation['conversation_id']}", headers=headers).status_code, 200)
        self.assertFalse(path.exists())

    def test_provider_payload_formats_and_agent_preview_reference(self):
        images = [({"mime": "image/jpeg"}, b"test-image")]
        message = [{"role": "user", "content": "", "_images": images}]
        self.assertEqual(_provider_messages(message, "ollama")[0]["images"], ["dGVzdC1pbWFnZQ=="])
        self.assertEqual(_provider_messages(message, "vllm")[0]["content"][1]["type"], "image_url")
        headers = {"Authorization": f"Bearer {self.register_and_login('image-builder')}"}
        image_id = self.client.post("/api/images?purpose=agent", headers=headers,
                                    files={"file": ("reference.png", picture(), "image/png")}).json()["image_id"]
        with patch.object(main_module, "build_agent_preview", new_callable=AsyncMock) as builder:
            builder.return_value = {"spec": {"schema_version": 1, "name": "参考", "role": "教练", "description": "",
                                             "instructions": "帮助用户", "response_style": "简洁", "use_public_knowledge_default": False,
                                             "workflow": [], "workspace": None}, "summary": "参考图片", "assumptions": [], "limitations": [],
                                    "model_used": "test"}
            response = self.client.post("/api/agents/build-preview", headers=headers,
                                        json={"prompt": "", "image_ids": [image_id]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(builder.await_args.kwargs["images"][0][1][:2], b"\xff\xd8")

    def test_workspace_generate_text_accepts_host_owned_image(self):
        headers = {"Authorization": f"Bearer {self.register_and_login('image-workspace')}"}
        example = json.loads((Path(__file__).resolve().parents[2] / "frontend" / "examples" / "debate-compare.json").read_text())
        agent = self.client.post("/api/agents", headers=headers, json=example).json()
        conversation = self.client.post("/api/conversations", headers=headers, json={"agent_id": agent["agent_id"]}).json()
        image_id = self.client.post("/api/images", headers=headers,
                                    files={"file": ("sample.png", picture(), "image/png")}).json()["image_id"]
        endpoint = f"/api/conversations/{conversation['conversation_id']}/workspace/actions"
        with patch.object(main_module, "generate", new_callable=AsyncMock, return_value=("图片分析", "visual-test")) as model:
            response = self.client.post(endpoint, headers=headers, json={"action_id": "analyze",
                                        "payload": {"prompt": "", "use_rag": False}, "image_ids": [image_id]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(model.await_args.kwargs["messages"][-1]["_images"])
        self.assertEqual(self.client.post(endpoint, headers=headers,
                                          json={"action_id": "search", "payload": {"query": "法律"},
                                                "image_ids": [image_id]}).status_code, 422)

    def test_unsaved_studio_background_is_bound_locally_and_kept_by_next_edit(self):
        from app.providers import Completion
        alice = {"Authorization": "Bearer " + self.register_and_login("background-owner")}
        bob = {"Authorization": "Bearer " + self.register_and_login("background-other")}
        upload = self.client.post("/api/images?purpose=agent", headers=alice,
                                  files={"file": ("sample.png", picture(), "image/png")})
        image_id = upload.json()["image_id"]
        url = "/api/agents/teaching/patch"
        body = {"spec": {"name": "工作台", "workspace": {"entry_html": "<main>内容</main>"}},
                "prompt": "把图片作为背景", "image_ids": [image_id]}
        self.assertEqual(self.client.post(url, headers=bob, json=body).status_code, 404)
        for restriction in ({"scope":"rules"}, {"protected_files":["styles.css"]}):
            self.assertEqual(self.client.post(url, headers=alice, json={**body, **restriction}).status_code, 422)
        response = self.client.post(url, headers=alice, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        spec = response.json()["spec"]
        self.assertEqual(spec["workspace"]["background_image_id"], image_id)
        self.assertEqual(response.json()["model_used"], "platform")
        update = {"spec": spec, "prompt": "修改字号"}
        reply = Completion(json.dumps({"rules": [{"selector": "main", "property": "font-size", "value": "17px"}],
                                       "summary": "修改字号"}), "model")
        with patch.object(settings, "model_provider", "ollama"), patch(
                "app.teaching_builder.complete", new_callable=AsyncMock, return_value=reply) as call:
            self.assertEqual(self.client.post(url, headers=bob, json=update).status_code, 422)
            call.assert_not_awaited()
            result = self.client.post(url, headers=alice, json=update)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["spec"]["workspace"]["background_image_id"], image_id)
            self.assertNotIn(image_id, str(call.await_args.args[1]))
        progress = {"entries":[{"request":"背景", "result":response.json()}], "cursor":0}
        path = "/api/agents/teaching/progress"
        self.assertEqual(self.client.post(path, headers=bob, json=progress).status_code, 422)
        key = self.client.post(path, headers=alice, json=progress).json()["id"]
        self.assertEqual(cleanup_images(settings.conversation_db_path, settings.image_dir, days=-1), 0)
        self.assertEqual(self.client.delete(path+"/"+key+"?revision=1",headers=alice).status_code, 200)
        self.assertEqual(cleanup_images(settings.conversation_db_path, settings.image_dir, days=-1), 1)

    def test_uploaded_background_survives_version_and_is_owner_scoped(self):
        alice = {"Authorization": f"Bearer {self.register_and_login('background-alice')}"}
        bob = {"Authorization": f"Bearer {self.register_and_login('background-bob')}"}
        image_buffer = io.BytesIO()
        Image.new("RGB", (740, 500), "#436982").save(image_buffer, format="WEBP")
        sample = image_buffer.getvalue()
        upload = self.client.post("/api/images?purpose=agent", headers=alice,
                                  files={"file": ("测试图片.webp", sample, "image/webp")})
        self.assertEqual(upload.status_code, 200, upload.text)
        image_id = upload.json()["image_id"]
        spec = AgentSpec.model_validate({"schema_version": 3, "name": "图片工作台", "role": "教练",
            "workspace": {"files": [{"path": "index.html", "content": "<main>内容</main>"},
                                     {"path": "styles.css", "content": ""}, {"path": "script.js", "content": ""}],
                          "capabilities": [], "data_fields": [], "required_capabilities": []}})
        with patch.object(main_module, "build_agent_preview", new_callable=AsyncMock,
                          return_value=AgentBuildPreview(spec=spec, summary="预览", assumptions=[],
                            limitations=[], model_used="test")):
            response = self.client.post("/api/agents/build-preview", headers=alice,
                json={"prompt": "将这张图片作为背景", "image_ids": [image_id]})
        self.assertEqual(response.status_code, 200, response.text)
        preview_spec = response.json()["spec"]
        self.assertEqual(preview_spec["workspace"]["background_image_id"], image_id)
        created = self.client.post("/api/agents", headers=alice,
            json={**preview_spec, "subject": "law", "publish": True})
        self.assertEqual(created.status_code, 200, created.text)
        agent_id = created.json()["agent_id"]
        conversation = self.client.post("/api/conversations", headers=alice,
            json={"agent_id": agent_id}).json()
        self.assertEqual(conversation["agent_config"]["workspace"]["background_image_id"], image_id)
        self.assertEqual(self.client.get(f"/api/agent-backgrounds/{image_id}", headers=alice).status_code, 200)
        self.assertEqual(self.client.get(f"/api/agent-backgrounds/{image_id}", headers=bob).status_code, 404)
        self.assertNotEqual(self.client.delete(f"/api/images/{image_id}", headers=alice).status_code, 200)
        self.assertEqual(cleanup_images(settings.conversation_db_path, settings.image_dir, days=-1), 0)
        self.assertEqual(self.client.get(f"/api/agents/{agent_id}/versions", headers=alice).json()[0]
                         ["spec"]["workspace"]["background_image_id"], image_id)

    def test_existing_agent_background_only_patch_can_be_previewed_and_published(self):
        alice = {"Authorization": f"Bearer {self.register_and_login('background-patch-alice')}"}
        bob = {"Authorization": f"Bearer {self.register_and_login('background-patch-bob')}"}
        example = json.loads((Path(__file__).resolve().parents[2] / "frontend" / "examples" / "debate-compare.json").read_text())
        created = self.client.post("/api/agents", headers=alice, json=example)
        self.assertEqual(created.status_code, 200, created.text)
        agent = created.json()
        original = self.client.get(f"/api/agents/{agent['agent_id']}/versions", headers=alice).json()[0]
        image_buffer = io.BytesIO()
        Image.new("RGB", (740, 500), "#436982").save(image_buffer, format="WEBP")
        uploaded = self.client.post("/api/images?purpose=agent", headers=alice,
            files={"file": ("测试图片.webp", image_buffer.getvalue(), "image/webp")})
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        image_id = uploaded.json()["image_id"]
        for prompt in ("使用参考图片作为背景", "使用该参考图片作为背景", "将这张图片作为背景",
                       "用这个图片作为背景图", "请把上传的图片设置为背景"):
            with self.subTest(prompt=prompt), patch.object(main_module, "build_agent_patch_preview", new_callable=AsyncMock) as builder:
                preview = self.client.post(f"/api/agents/{agent['agent_id']}/patch-preview", headers=alice,
                    json={"prompt": prompt, "image_ids": [image_id],
                          "base_version_id": original["version_id"], "expected_revision": agent["revision"]})
                builder.assert_not_awaited()
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(preview.json()["spec"]["workspace"]["background_image_id"], image_id)
        result = preview.json()
        self.assertEqual(result["spec"]["workspace"]["background_image_id"], image_id)
        self.assertEqual([item["field"] for item in result["changes"]], ["workspace"])
        self.assertEqual(result["file_changes"], [])
        self.assertEqual(self.client.get(f"/api/agent-backgrounds/{image_id}", headers=alice).status_code, 200)
        self.assertEqual(self.client.get(f"/api/agent-backgrounds/{image_id}", headers=bob).status_code, 404)
        updated = self.client.patch(f"/api/agents/{agent['agent_id']}", headers=alice,
            json={**result["spec"], "expected_revision": agent["revision"], "publish": True})
        self.assertEqual(updated.status_code, 200, updated.text)
        versions = self.client.get(f"/api/agents/{agent['agent_id']}/versions", headers=alice).json()
        self.assertEqual(versions[0]["spec"]["workspace"]["background_image_id"], image_id)
        self.assertIsNone(versions[1]["spec"]["workspace"].get("background_image_id"))
        conversation = self.client.post("/api/conversations", headers=alice,
            json={"agent_id": agent["agent_id"]})
        self.assertEqual(conversation.status_code, 200, conversation.text)
        self.assertEqual(conversation.json()["agent_config"]["workspace"]["background_image_id"], image_id)
        self.assertNotEqual(self.client.delete(f"/api/images/{image_id}", headers=alice).status_code, 200)
