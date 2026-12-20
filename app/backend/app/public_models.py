"""Read public chat-model pricing tables with a separate, unauthenticated client."""
import asyncio
from datetime import date
import re

import httpx
from lxml import html

from .model_catalog import REGIONS, valid_model

SOURCES = {
    "glm": "https://docs.bigmodel.cn/cn/guide/start/pricing.md",
    "zai": "https://docs.z.ai/guides/overview/pricing.md",
    "deepseek": "https://api-docs.deepseek.com/quick_start/pricing/",
    "qwen": "https://help.aliyun.com/zh/model-studio/model-pricing",
}


def glm_prices(text):
    models = {}
    enabled = False
    for line in text.splitlines():
        line = line.lstrip("> ").strip()
        if line.startswith("#"):
            enabled = line.lstrip("# ").strip() in {
                "最新模型", "文本模型", "视觉理解", "Latest Models", "Text Models", "Vision Models"}
        if enabled and line.startswith("|"):
            fields = [c.strip() for c in line.strip("|").split("|")]
            model = fields[0].lower()
            if len(fields) < 5 or not model.startswith("glm-") or not valid_model(model):
                continue
            # Never confuse free cache storage with free input AND output.
            free = fields[2:4] == ["免费", "免费"] or (fields[1] == fields[-1] == "Free")
            models[model] = "free" if free and models.get(model) != "metered" else "metered"
    return models


def deepseek_prices(text):
    root = html.fromstring(text)
    for note in root.xpath("//sup"):
        note.drop_tree()
    for row in root.xpath("//table//tr"):
        if len(row) and row[0].text_content().strip().upper() == "MODEL":
            return {c.xpath("string(.)").strip(): "unknown" for c in row[1:]
                    if valid_model(c.xpath("string(.)").strip())}
    return {}


def qwen_prices(text, region):
    models = {}
    place = REGIONS[region][0].removeprefix("美国")
    enabled = False
    for node in html.fromstring(text).xpath("//h2|//table"):
        if node.tag == "h2":
            enabled = node.text_content().strip().startswith("文本生成")
            continue
        if not enabled:
            continue
        headings = node.xpath("preceding::h4[1]")
        if not headings or place not in headings[0].text_content():
            continue
        headers = [c.text_content().strip() for c in node.xpath(".//tr[1]/th")]
        if not headers or "模型" not in headers[0]:
            continue
        for row in node.xpath(".//tr[td]"):
            first = row[0].xpath(".//text()[normalize-space()]")
            if not first:
                continue
            model = first[0].strip()
            if not valid_model(model) or "-" not in model or "realtime" in model.lower():
                continue
            tier = "unknown"
            if len(headers) == len(row):
                values = [c.text_content().strip() for c in row]
                prices = [v for h, v in zip(headers, values) if h.startswith(("输入单价", "输出单价"))]
                if prices == ["免费", "免费"]:
                    tier = "free"
                elif any("免费额度" in h and re.search(r"[1-9]", v) for h, v in zip(headers, values)):
                    tier = "trial"
            models.setdefault(model, tier)
    return models


def parse(source, text, region=""):
    if source == "deepseek":
        models = deepseek_prices(text)
    elif source == "qwen":
        models = qwen_prices(text, region)
    else:
        models = glm_prices(text)
    if not models:
        raise ValueError("public model table missing")
    return {"models": models, "source": SOURCES[source], "date": date.today().isoformat()}


async def fetch(source):
    # No key, cookies, workspace, model ID or user input on documentation requests.
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        async with client.stream("GET", SOURCES[source]) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > 6_000_000:
                    raise ValueError("public catalog too large")
    return body.decode("utf-8")


async def reference(provider, region):
    source = "zai" if provider == "glm" and region == "international" else provider
    async with asyncio.timeout(10):
        text = await fetch(source)
        return await asyncio.to_thread(parse, source, text, region or "cn-beijing")
