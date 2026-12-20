"""Model discovery on provider-owned hosts. Directory entries are suggestions, not grants."""
import re
from typing import NamedTuple

import httpx
from fastapi import HTTPException

SERVICES = {
    "deepseek": ("DeepSeek", "https://api.deepseek.com", "deepseek-flash"),
    "qwen": ("千问 · 北京", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "glm": ("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4.7-flash"),
}
REGIONS = {
    "cn-beijing": ("北京", "dashscope.aliyuncs.com"),
    "cn-hongkong": ("中国香港", "cn-hongkong.dashscope.aliyuncs.com"),
    "ap-southeast-1": ("新加坡", "dashscope-intl.aliyuncs.com"),
    "us-east-1": ("美国弗吉尼亚", "dashscope-us.aliyuncs.com"),
}


class Endpoint(NamedTuple):
    label: str
    base: str
    scope: str


def endpoint(provider, data):
    label, base, _ = SERVICES[provider]
    region = data.get("region", "")
    workspace = data.get("workspace", "")
    if not isinstance(region, str) or not isinstance(workspace, str):
        raise HTTPException(400, "地域或业务空间格式错误。")
    if provider == "qwen":
        region = region or "cn-beijing"
        if region not in REGIONS:
            raise HTTPException(400, "请选择百炼地域。")
        place, host = REGIONS[region]
        if workspace:
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", workspace) or workspace.startswith("sk-"):
                raise HTTPException(400, "请填写百炼业务空间 ID，不要填写网址或密钥。")
            host = f"{workspace}.{region}.maas.aliyuncs.com"
        scope = "qwen" if region == "cn-beijing" and not workspace else f"qwen/{host}"
        return Endpoint(f"千问 · {place}" + (f" · {workspace}" if workspace else ""),
                        f"https://{host}/compatible-mode/v1", scope)
    if provider == "glm" and region == "international" and not workspace:
        return Endpoint("GLM · Z.ai 国际", "https://api.z.ai/api/paas/v4", "glm/international")
    if workspace or region:
        raise HTTPException(400, "该服务商不支持所选地域。")
    return Endpoint(label, base, provider)


def valid_model(value):
    return (isinstance(value, str) and not value.lower().startswith(("sk-", "http:", "https:"))
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._:/@+~-]{0,254}", value) is not None
            and "//" not in value and ".." not in value)


def _number(value):
    return int(value) if str(value).isascii() and str(value).isdigit() and len(str(value)) < 10 else 0


def _next_query(meta, native, page, rows, count):
    # Only use pagination values; never forward the API key to a returned URL.
    if meta.get("has_more") is False:
        return None
    for field, param in (("next_cursor", "cursor"), ("next_page_token", "page_token")):
        if meta.get(field):
            return {param: str(meta[field])}
    total = _number(meta.get("total") or meta.get("total_count"))
    pages = _number(meta.get("total_pages"))
    size = _number(meta.get("page_size") or meta.get("limit")) or (50 if native else 0)
    more = (meta.get("has_more") or meta.get("next_page") or count < total or page < pages
            or (not total and not pages and (native or (size and len(rows) >= size))))
    if not more:
        return None
    if meta.get("last_id"):
        return {"after": meta["last_id"]}
    if "offset" in meta:
        return {"offset": count, "limit": size or len(rows)}
    index = "page_no" if native or "page_no" in meta else "page"
    return {index: _number(meta.get("next_page")) or page + 1, "page_size": size or len(rows)}


async def discover(provider, target, key):
    native = provider == "qwen"
    url = target.base.removesuffix("/compatible-mode/v1") + ("/api/v1/models" if native else "/models")
    params = {"page_no": 1, "page_size": 50} if native else {}
    ids, seen = set(), set()
    received = excluded = pages = 0
    partial = False
    async with httpx.AsyncClient(trust_env=False, timeout=12) as client:
        for page in range(1, 51):
            try:
                response = await client.get(url, params=params, headers={"Authorization": f"Bearer {key}"})
                response.raise_for_status()
                body = response.json()
                output = body.get("output") or {}
                data = body.get("data")
                container = data if isinstance(data, dict) else {}
                rows = output.get("models", container.get("models", body.get("models", data)))
                if not isinstance(rows, list):
                    raise ValueError("unknown catalog structure")
                meta = {**body, **output, **container}
                meta.update(meta.get("pagination") or {})
            except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                if not pages:
                    raise
                partial = True
                break
            if not rows:
                partial = received < _number(meta.get("total") or meta.get("total_count"))
                break
            fingerprint = tuple(str(row.get("id") or row.get("model")) if isinstance(row, dict)
                                else str(row) for row in rows)
            if fingerprint in seen:
                partial = True
                break
            seen.add(fingerprint)
            pages += 1
            received += len(rows)
            for row in rows:
                if isinstance(row, dict):
                    modes = row.get("output_modalities")
                    if not modes and isinstance(row.get("modalities"), dict):
                        modes = row["modalities"].get("response_modality")
                    if isinstance(modes, list) and modes and all(
                            str(m).lower() in {"audio", "image", "video", "embedding"} for m in modes):
                        excluded += 1
                        continue
                    fields = ("model", "id", "model_id") if native else ("id", "model", "model_id")
                    value = next((row.get(f) for f in fields if valid_model(row.get(f))), None)
                else:
                    value = row
                if valid_model(value) and key not in value:
                    ids.add(value)
                else:
                    excluded += 1
            params = _next_query(meta, native, page, rows, received)
            if not params:
                break
        else:
            partial = True
    return {"models": sorted(ids, key=str.casefold), "pages": pages, "received": received,
            "excluded": excluded, "partial": partial}
