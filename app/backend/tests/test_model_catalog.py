import unittest
from unittest.mock import patch

import httpx

from app.model_catalog import discover, endpoint
from app.public_models import parse, reference


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def query(self, provider, handler):
        original = httpx.AsyncClient
        with patch("httpx.AsyncClient", lambda **opts: original(transport=httpx.MockTransport(handler), **opts)):
            return await discover(provider, endpoint(provider, {}), "fake-test-secret")

    async def test_cursor_and_page_with_total(self):
        for provider in ["deepseek", "glm"]:
            def directory(req):
                if req.url.params.get("cursor") == "next":
                    return httpx.Response(200, json={"data": [{"id": "other"}], "has_more": False})
                return httpx.Response(200, json={"data": [{"id": "first"}], "next_cursor": "next"})
            result = await self.query(provider, directory)
            self.assertEqual(result["models"], ["first", "other"])
            self.assertEqual(result["pages"], 2)
            self.assertFalse(result["partial"])

    async def test_qwen_missing_total_and_duplicates(self):
        def directory(req):
            page = int(req.url.params["page_no"])
            rows = {1: ["model1"], 2: ["model1", "model2"]}.get(page, [])
            return httpx.Response(200, json={"output": {"models": rows}})
        result = await self.query("qwen", directory)
        self.assertEqual(result["models"], ["model1", "model2"])
        self.assertEqual(result["received"], 3)
        self.assertFalse(result["partial"])

    async def test_partial_and_exclusions(self):
        for status in (200, 429):
            def directory(req):
                if req.url.params.get("page") == "2" and status == 429:
                    return httpx.Response(429)
                return httpx.Response(200, json={"total": 9, "data": [{"id": "visual", "output_modalities": ["Text", "Image"]},
                    {"id": "gen", "output_modalities": ["image"]}, {"id": "sk-secret"}]})
            result = await self.query("glm", directory)
            self.assertEqual(result["models"], ["visual"])
            self.assertEqual(result["excluded"], 2)
            self.assertTrue(result["partial"])

    def test_free_requires_both_input_and_output(self):
        text = """### 文本模型
> | GLM-9 | 10K | 5 | 6 | 限时免费 | 0 |
### 视觉理解
> | GLM-9V-New | 128K | 免费 | 免费 | 限时免费 | 0 |
### 多模态生成
| GLM-Image | 10K | 免费 | 免费 | 免费 |
"""
        self.assertEqual(parse("glm", text)["models"], {"glm-9": "metered", "glm-9v-new": "free"})

    def test_regional_trials(self):
        text = """<h2>文本生成-千问</h2><h4>华北2（北京）</h4>
<table><tr><th>模型 ID</th><th>输入单价</th><th>输出单价</th><th>免费额度</th></tr>
<tr><td>qwen-future</td><td>1元</td><td>3元</td><td>100万</td></tr></table>
<h4>新加坡</h4><table><tr><th>模型 ID</th></tr><tr><td>qwen-regional</td></tr></table>"""
        self.assertEqual(parse("qwen", text, "cn-beijing")["models"], {"qwen-future": "trial"})
        self.assertEqual(parse("qwen", text, "ap-southeast-1")["models"], {"qwen-regional": "unknown"})

    async def test_public_source_never_gets_auth(self):
        def handler(req):
            self.assertNotIn("authorization", req.headers)
            self.assertNotIn("cookie", req.headers)
            self.assertFalse(req.url.query)
            self.assertEqual(req.url.host, "api-docs.deepseek.com")
            return httpx.Response(200, text="<table><tr><td>MODEL</td><td>deepseek-new<sup>1</sup></td></tr></table>")
        original = httpx.AsyncClient
        with patch("httpx.AsyncClient", lambda **opts: original(transport=httpx.MockTransport(handler), **opts)):
            self.assertEqual((await reference("deepseek", ""))["models"], {"deepseek-new": "unknown"})
