"""Explicit per-request cloud routing. No keys in application files or SQLite."""
import asyncio
from copy import copy
import hashlib
import json
import secrets
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Request
import httpx

from .model_catalog import REGIONS, SERVICES, Endpoint, discover, endpoint, valid_model
from .providers import call_vllm
from .public_models import reference


class Connection(NamedTuple):
    username: str
    expires: int
    provider: str
    key: str
    target: Endpoint
    model: str
    stream: bool
    stored: bool = False


_sessions: dict[str, Connection] = {}


def vault():
    # Explicit native implementations only. Never use an untrusted fallback backend.
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    elif sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    else:
        raise RuntimeError()
    return Keyring()


def credential(settings, username, provider, action, key=None):
    namespace = hashlib.sha256(str(settings.conversation_db_path.resolve()).encode()).hexdigest()
    service = f"LegalAIDebate/{namespace}/{provider}/{username}"
    try:
        store = vault()
        if action == "save":
            store.set_password(service, username, key)
        elif action == "exists":
            return bool(store.get_password(service, username))
        elif action == "delete":
            if store.get_password(service, username) is not None:
                store.delete_password(service, username)
        else:
            return store.get_password(service, username)
    except Exception:
        raise HTTPException(503, "系统凭据库不可用，请检查权限或选择仅本次使用。") from None


def _profile_path(settings, username):
    identity = f"{settings.conversation_db_path.resolve()}\0{username}"
    return settings.conversation_db_path.parent / "models" / (hashlib.sha256(identity.encode()).hexdigest() + ".json")


def _destination(provider, data):
    # Only non-secret addressing information may enter the preference file.
    return {"provider": provider, "region": data.get("region") or ("cn-beijing" if provider == "qwen" else ""),
            "workspace": data.get("workspace", "")}


def _profiles(settings, username):
    """The first item is the last saved selection. Local mode keeps the list."""
    try:
        data = json.loads(_profile_path(settings, username).read_text(encoding="utf-8"))
        # A previous installation stored just one active model.
        if isinstance(data, dict) and "provider" in data:
            data = {"active": True, "models": [data]}
        if (not isinstance(data, dict) or not isinstance(data.get("active"), bool)
                or not isinstance(data.get("models"), list)):
            raise ValueError()
        models = []
        for row in data["models"]:
            if (not isinstance(row, dict) or not isinstance(row.get("provider"), str)
                    or row["provider"] not in SERVICES or not valid_model(row.get("model"))
                    or not isinstance(row.get("stream"), bool)):
                raise ValueError()
            endpoint(row["provider"], row)
            models.append({field: row[field] for field in ("provider", "region", "workspace", "model", "stream")})
        # Earlier versions only indexed destinations which already had a model.
        targets = {}
        if not isinstance(data.get("targets", []), list):
            raise ValueError()
        for item in models + data.get("targets", []):
            if (not isinstance(item, dict) or not isinstance(item.get("provider"), str)
                    or item["provider"] not in SERVICES):
                raise ValueError()
            target = endpoint(item["provider"], item)
            targets[target.scope] = _destination(item["provider"], item)
        return data["active"], models, list(targets.values())
    except FileNotFoundError:
        return False, [], []
    except (OSError, ValueError, KeyError, HTTPException):
        raise HTTPException(503, "无法读取个人模型设置，请重新选择模型。") from None


def _profile(settings, username):
    active, models, _ = _profiles(settings, username)
    return models[0] if active and models else None


def _write_profiles(settings, username, active, models, targets):
    path = _profile_path(settings, username)
    try:
        if not models and not targets:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            pending = Path(tmp) / "profile.json"
            pending.touch(mode=0o600)
            pending.write_text(json.dumps({"active": active, "models": models, "targets": targets}), encoding="utf-8")
            pending.replace(path)
    except OSError:
        raise HTTPException(503, "无法保存模型选择，请检查数据目录权限。") from None


def clear_profile(settings, username, *, forget=None):
    try:
        active, models, targets = _profiles(settings, username)
    except HTTPException:
        # Unreadable preferences must not prevent deletion or a return to local.
        _write_profiles(settings, username, False, [], [])
        return
    if forget is None:
        if active:
            _write_profiles(settings, username, False, models, targets)
        return
    remaining = [m for m in models if endpoint(m["provider"], m) != forget]
    kept = [item for item in targets if endpoint(item["provider"], item) != forget]
    if len(kept) != len(targets):
        # Never switch to a different provider implicitly when deleting the active key.
        _write_profiles(settings, username, bool(active and remaining and remaining[0] == models[0]), remaining, kept)


def _save_profile(settings, entry, data):
    # Never persist request bodies, keys or session handles.
    profile = dict(_destination(entry.provider, data), model=entry.model, stream=entry.stream)
    try:
        _, models, targets = _profiles(settings, entry.username)
    except HTTPException:
        models, targets = [], []
    recent = [profile]
    others = []
    for item in models:
        if endpoint(item["provider"], item) != entry.target:
            others.append(item)
        elif item["model"] != entry.model and len(recent) < 8:
            recent.append(item)
    _write_profiles(settings, entry.username, True, recent + others, targets)


def _saved_destinations(settings, username):
    # Include standard regions even when an older client did not record them.
    _, _, targets = _profiles(settings, username)
    candidates = [_destination("deepseek", {}), _destination("glm", {}),
                  _destination("glm", {"region": "international"})]
    candidates.extend(_destination("qwen", {"region": place}) for place in REGIONS)
    return [item for item in candidates + [t for t in targets if t["workspace"]]
            if credential(settings, username, endpoint(item["provider"], item).scope, "exists")]


def _update_stored_sessions(username, target, key):
    for handle, entry in list(_sessions.items()):
        if entry.username == username and entry.target == target and entry.stored:
            if key is None:
                _sessions.pop(handle, None)
            else:
                _sessions[handle] = entry._replace(key=key)


def _register(entry):
    handle = secrets.token_urlsafe(32)
    _sessions[handle] = entry
    asyncio.get_running_loop().call_later(max(0, entry.expires - time.time()), _sessions.pop, handle, None)
    return handle


def _activate(entry):
    return {"handle": _register(entry), "provider": entry.provider, "model": entry.model,
            "name": f"{entry.target.label} · {entry.model}", "stream": entry.stream}


def _validate_key(key, target, model=None):
    if not isinstance(key, str) or not 8 <= len(key) <= 512 or not key.isascii() or not key.isprintable() or " " in key:
        raise HTTPException(400, "请检查 API Key 格式。")
    if key in target.scope:
        raise HTTPException(400, "业务空间不可填写 API Key。")
    if model is not None and key in model:
        raise HTTPException(400, "模型 ID 不得包含密钥。")


def configured(base, entry):
    result = copy(base)
    result.personal_provider = entry.provider
    result.personal_stream = entry.stream
    result.agent_builder_pipeline = "legacy"
    result.agent_build_debug_dir = ""
    result.model_provider = "openai_compatible"
    result.vllm_base_url = entry.target.base
    result.vllm_model = entry.model
    result.vllm_api_key = entry.key
    return result


def resolve(local, user, cloud, images):
    if cloud is None:
        return local.for_user(user.username)
    if images and not cloud.images:
        raise HTTPException(422, "发送图片前请明确授权。")
    entry = _sessions.get(cloud.handle)
    if not entry or not entry.model or entry[:3] != (user.username, user.expires_at, cloud.provider) or entry[1] <= time.time():
        raise HTTPException(409, "个人 API 连接已失效。已记住的模型可刷新页面恢复，临时连接请重新启用。")
    return configured(local.settings, entry)


# Only show known explanations, never upstream messages, headers or credentials.
GLM_ERRORS = {
    "1113": "智谱报告账户欠费。请核对账户余额、欠费记录和所选模型的计费方式。",
    "1211": "找不到该模型，请核对模型 ID。",
    "1212": "模型不支持当前调用方式，请检查是否支持聊天接口。",
    "1220": "该密钥没有调用权限，请核对模型授权和密钥类型。",
    "1221": "该接口已下线，请在智谱控制台核对可用模型。",
    "1261": "输入过长，请减少历史、附件或检索内容。",
    "1302": "账号请求过快，请暂停其他并发请求，稍后再试。",
    "1305": "模型当前繁忙，请稍后再试。",
    "1308": "当前周期使用量已达上限，请在智谱控制台查看重置时间。",
    "1309": "编程套餐已到期。请检查是否使用了模型标准 API 密钥。",
    "1310": "已达到每周或每月用量上限，请在智谱控制台查看重置时间。",
    "1311": "当前套餐未包含该模型，请核对模型权限和密钥类型。",
    "1313": "账号受公平使用策略限制，请在智谱个人中心查看限制详情。",
    "1314": "企业套餐已失效，请联系企业管理员。",
    "1315": "该密钥仅供企业编程套餐使用，请改用模型标准 API 密钥。",
    "1316": "已达 5 小时限额，主账号余额不足，请等待额度重置。",
    "1317": "已达 7 天限额，主账号余额不足，请等待额度重置。",
    "1318": "已达 5 小时限额和子账号月消费上限，请联系管理员。",
    "1319": "已达 7 天限额和子账号月消费上限，请联系管理员。",
    "1320": "已达 5 小时限额和企业月消费上限，请联系管理员。",
    "1321": "已达 7 天限额和企业月消费上限，请联系管理员。",
}


def glm_detail(response):
    raw = response.extensions.get("provider_error_body")
    try:
        data = json.loads(raw) if raw is not None else response.json()
        error = data.get("error") or data
        code = str(error.get("code", ""))
    except (ValueError, AttributeError, httpx.ResponseNotRead, RecursionError):
        return None
    if code in GLM_ERRORS:
        return f"GLM {code} · {GLM_ERRORS[code]}"
    return None


def cloud_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        response = exc.response
        explanation = None
        if exc.request.url.host in {"open.bigmodel.cn", "api.z.ai"}:
            explanation = glm_detail(response)
        if code == 429:
            message = explanation or "服务商未说明具体原因。请稍后再试，或在控制台查看限流和账户额度。"
            delay = response.headers.get("retry-after", "").strip()
            if delay.isascii() and delay.isdigit() and len(delay) <= 7 and int(delay) > 0:
                message += f" 服务商建议等待 {int(delay)} 秒后再试。"
            return HTTPException(502, f"HTTP 429 · {message}")
        if explanation:
            return HTTPException(502, explanation)
        detail = {400: "模型拒绝了请求，请检查输入长度或模型能力。",
                  401: "API Key 无效或已过期。", 402: "服务商账户余额不足。",
                  403: "密钥无权访问该模型，请检查权限和地域。",
                  404: "服务商未提供该模型。"}
        return HTTPException(502, detail.get(code, f"服务商请求失败（HTTP {code}）。"))
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return HTTPException(504, "连接服务商超时，请稍后重试。")
    if isinstance(exc, httpx.RequestError):
        return HTTPException(502, "无法连接服务商，请检查网络。")
    return HTTPException(502, "服务商未返回有效的完整回答。")


def router(settings, auth):
    api = APIRouter(prefix="/api/personal")

    @api.get("/{provider}/reference")
    async def public_reference(provider: str, region: str = "", user=Depends(auth)):
        if provider not in SERVICES:
            raise HTTPException(404, "未知服务商。")
        endpoint(provider, {"region": region})
        try:
            return await reference(provider, region)
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, IndexError):
            raise HTTPException(502, "暂时无法更新公开价目表。") from None

    def require_local(request):
        loopback = {"127.0.0.1", "localhost", "::1"}
        if settings.app_environment == "test":
            loopback.update(("testclient", "testserver"))
        if (settings.api_host not in loopback or not request.client
                or request.client.host not in loopback or request.url.hostname not in loopback
                or len(settings.auth_secret_key) < 32
                or settings.auth_secret_key in {"gemma4-learning-agent-local-secret-change-me", "change-this-to-a-random-long-secret"}):
            raise HTTPException(403, "个人 API 仅限本机使用。")

    @api.get("/profiles")
    async def profiles(request: Request, user=Depends(auth)):
        require_local(request)
        _, models, targets = _profiles(settings, user.username)
        return {"models": [dict(m, label=endpoint(m["provider"], m).label) for m in models],
                "targets": [dict(t, label=endpoint(t["provider"], t).label) for t in targets]}

    @api.get("/keys")
    async def keys(request: Request, user=Depends(auth)):
        require_local(request)
        return {"saved": await asyncio.to_thread(_saved_destinations, settings, user.username)}

    @api.post("/restore")
    async def restore(request: Request, user=Depends(auth)):
        require_local(request)
        profile = _profile(settings, user.username)
        if not profile:
            return {"active": False}
        provider = profile["provider"]
        target = endpoint(provider, profile)
        key = await asyncio.to_thread(credential, settings, user.username, target.scope, "load")
        if not key:
            raise HTTPException(404, "找不到已保存的密钥，请重新启用个人 API。")
        _validate_key(key, target, profile["model"])
        if profile != _profile(settings, user.username):
            raise HTTPException(409, "模型设置已变更，请刷新页面。")
        entry = Connection(user.username, user.expires_at, provider, key, target, profile["model"], profile["stream"], True)
        return {**_activate(entry), "active": True, "region": profile["region"], "workspace": profile["workspace"]}

    @api.post("/local")
    async def local(request: Request, user=Depends(auth)):
        require_local(request)
        clear_profile(settings, user.username)
        return {"ok": True}

    @api.post("/{provider}/{action}")
    async def manage(provider: str, action: str, request: Request, user=Depends(auth)):
        require_local(request)
        if provider not in SERVICES or action not in ("connect", "activate", "temporary", "save", "forget", "disconnect", "models"):
            raise HTTPException(404, "未知服务或操作。")
        # Avoid request-validation responses that echo a malformed secret.
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(400, "请求格式错误。") from None
        if not isinstance(data, dict):
            raise HTTPException(400, "请求格式错误。")
        owner = (user.username, user.expires_at, provider)
        for handle, entry in list(_sessions.items()):
            if entry[1] <= time.time():
                _sessions.pop(handle, None)
        if action == "disconnect":
            handle = data.get("handle")
            if isinstance(handle, str) and _sessions.get(handle, ())[:3] == owner:
                _sessions.pop(handle, None)
            return {"ok": True}
        target = endpoint(provider, data)
        if action == "forget":
            await asyncio.to_thread(credential, settings, user.username, target.scope, "delete")
            _update_stored_sessions(user.username, target, None)
            clear_profile(settings, user.username, forget=target)
            return {"ok": True}
        key = data.get("key")
        if action == "temporary":
            # An unbound handle may fetch the catalog but cannot send chat messages.
            _validate_key(key, target)
            pending = Connection(*owner, key, target, "", True)
            return {"handle": _register(pending), "label": target.label}
        if action == "save":
            # Saving a key never selects a model, creates a session or probes the provider.
            _validate_key(key, target)
            exists = await asyncio.to_thread(credential, settings, user.username, target.scope, "exists")
            if exists != (data.get("replace") is True):
                raise HTTPException(409, "密钥状态已变化，请刷新密钥列表后重试。")
            item = _destination(provider, data)
            await asyncio.to_thread(credential, settings, user.username, target.scope, "save", key)
            _update_stored_sessions(user.username, target, key)
            try:
                active, models, targets = _profiles(settings, user.username)
                if item not in targets:
                    _write_profiles(settings, user.username, active, models, targets + [item])
            except HTTPException:
                raise HTTPException(503, "密钥已保存，但未能更新快捷列表。请检查数据目录权限。") from None
            return {"ok": True}
        stored = False
        remember = data.get("remember") is True
        if "handle" in data:
            token = data["handle"]
            current = _sessions.get(token) if isinstance(token, str) else None
            if not current or current[:3] != owner or current.target != target:
                raise HTTPException(409, "连接已失效或地域不同，请重新提供密钥。")
            key = current.key
            stored = current.stored
            if not current.model:
                remember = False
        elif data.get("saved") is True:
            stored = True
            key = await asyncio.to_thread(credential, settings, user.username, target.scope, "load")
            if not key:
                raise HTTPException(404, "此账号尚未保存该服务商的密钥。")
        _validate_key(key, target)
        if action == "models":
            try:
                async with asyncio.timeout(25):
                    return await discover(provider, target, key)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (401, 403, 429):
                    raise cloud_error(exc) from None
                raise HTTPException(502, "该入口未提供目录，请直接填写模型 ID。") from None
            except Exception:
                raise HTTPException(502, "目录暂不可用，请直接填写模型 ID。") from None
        model = data.get("model", SERVICES[provider][2])
        if not valid_model(model) or key in model:
            raise HTTPException(400, "请填写准确的模型 ID，不能包含网址、密钥或空格。")
        connection = Connection(*owner, key, target, model, data.get("stream") is not False, stored or remember)
        if action == "connect":
            try:
                async with asyncio.timeout(60):
                    test = await call_vllm(configured(settings, connection),
                                           [{"role": "user", "content": "请只回复 OK"}], 0.2, 512)
                    if not test.text:
                        raise ValueError()
            except Exception as exc:
                raise cloud_error(exc) from None
        if "handle" in data and _sessions.get(token) is not current:
            raise HTTPException(409, "原连接已变更，请重新启用。")
        if remember:
            if not stored:
                await asyncio.to_thread(credential, settings, user.username, target.scope, "save", key)
                _update_stored_sessions(user.username, target, key)
            _save_profile(settings, connection, data)
        else:
            clear_profile(settings, user.username)
        for handle, entry in list(_sessions.items()):
            if entry[:3] == owner:
                _sessions.pop(handle, None)
        return _activate(connection)

    return api
