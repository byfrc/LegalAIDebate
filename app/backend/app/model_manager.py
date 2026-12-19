"""Local-only workspace model controls. One download per desktop/launcher process."""
from __future__ import annotations

from copy import copy
import hashlib
import os
from pathlib import Path
import tempfile
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from .ollama_local import CATALOG, DownloadFailure, LocalOllama, api_result, local_chat_model, version_tuple

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class Cancelled(Exception):
    pass


class ModelManager:
    def __init__(self, settings):
        self.settings = settings
        self.enabled = False
        self.save_default = None
        self.desktop_selection = None
        self.prepare = None
        self.lock = Lock()
        self.cancel = Event()
        self.job = None
        self.owner = None

    def enable(self, *, save_default=None, prepare=None):
        # Only the single-process local launchers opt in. Never expose pulls on
        # shared deployments, OpenAI endpoints or a remote Ollama instance.
        self.enabled = (self.settings.model_provider == "ollama"
                        and self.settings.api_host in LOOPBACK
                        and urlsplit(self.settings.ollama_base_url).hostname in LOOPBACK)
        self.save_default = save_default
        self.prepare = prepare

    def _preference(self, username):
        key = hashlib.sha256(username.encode()).hexdigest()
        return self.settings.conversation_db_path.parent / "models" / (key + ".txt")

    def for_user(self, username):
        if not self.enabled:
            return self.settings
        # Snapshot the tag for the entire request, including multi-step Agent builds.
        result = copy(self.settings)
        if self.save_default and username == self.settings.auth_username:
            result.ollama_model = self.desktop_selection or result.ollama_model
        else:
            try:
                result.ollama_model = self._preference(username).read_text("utf-8").strip() or result.ollama_model
            except (OSError, UnicodeError):
                pass
        return result

    def _save(self, username, tag):
        if self.save_default and username == self.settings.auth_username:
            self.save_default(tag)
            self.desktop_selection = tag
            return
        path = self._preference(username)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
            f.write(tag)
        try:
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def _require_local(self):
        if not self.enabled:
            raise HTTPException(403, "仅本机 Ollama 工作台支持模型管理。")

    def _client(self):
        return httpx.Client(base_url=self.settings.ollama_base_url, trust_env=False, timeout=6)

    @staticmethod
    def _check_version(client, tag):
        if tag in CATALOG:
            required = CATALOG[tag][2]
            version = api_result(client.get("/api/version"))["version"]
            if version_tuple(version) < version_tuple(required):
                raise DownloadFailure(f"此模型需要 Ollama {required} 或更高版本，请先更新 Ollama。")

    def inventory(self, username):
        if not self.enabled:
            return {"enabled": False}
        current = self.for_user(username).ollama_model
        installed = {}
        notice = ""
        available = True
        try:
            with self._client() as client:
                api = LocalOllama(client, self._progress)
                for tag in sorted(api.models()):
                    if tag.lower().endswith((":cloud", "-cloud")):
                        continue
                    try:
                        if local_chat_model(api.inspect(tag)):
                            installed[tag] = True
                    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                        notice = "部分模型信息读取失败，请刷新重试。"
        except (httpx.ConnectError, httpx.TimeoutException):
            available = False
            notice = ("Ollama 未运行。点击下载会先启动本机服务，必要时安装随包提供的 Ollama。" if self.prepare else
                      "未连接到 Ollama，请启动本机服务后刷新。")
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            available = False
            notice = "无法读取模型列表，请检查 Ollama 后刷新。"
        rows = []
        for tag in dict.fromkeys([*CATALOG, *installed]):
            label, gb, _ = CATALOG.get(tag, (tag, None, None))
            rows.append(dict(tag=tag, label=label, gb=gb, installed=tag in installed))
        return dict(enabled=True, models=rows, current=current if current in installed else None,
                    notice=notice, can_download=available or bool(self.prepare), job=self.status(username))

    def select(self, username, tag):
        self._require_local()
        try:
            with self._client() as client:
                api = LocalOllama(client, self._progress)
                if (tag.lower().endswith((":cloud", "-cloud")) or tag not in api.models()
                        or not local_chat_model(api.inspect(tag))):
                    raise HTTPException(400, "请选择已安装且支持本地文字对话的模型。")
                self._check_version(client, tag)
        except DownloadFailure as exc:
            raise HTTPException(409, str(exc)) from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(503, "无法验证本机模型，请检查 Ollama 后重试。") from exc
        try:
            with self.lock:
                self._save(username, tag)
        except (OSError, ValueError) as exc:
            raise HTTPException(500, "无法保存模型选择，请检查数据目录权限。") from exc
        return {"current": tag}

    def status(self, username):
        self._require_local()
        with self.lock:
            if self.job and (self.job["running"] or username == self.owner):
                return dict(self.job, can_cancel=self.job["running"] and username == self.owner and not self.cancel.is_set())
            return None

    def start(self, username, tag):
        self._require_local()
        if tag not in CATALOG:
            raise HTTPException(400, "只能下载预设模型。")
        with self.lock:
            if self.job and self.job["running"]:
                raise HTTPException(409, "已有模型正在下载，请稍后再试。")
            self.cancel.clear()
            self.owner = username
            self.job = dict(tag=tag, running=True, message="正在检查模型…", completed=0, total=0)
            Thread(target=self._download, args=(tag,), daemon=True, name="ollama-pull").start()
            return dict(self.job, can_cancel=True)

    def stop(self, username, tag):
        self._require_local()
        with self.lock:
            if not self.job or not self.job["running"] or self.owner != username or self.job["tag"] != tag:
                raise HTTPException(409, "没有可取消的下载。")
            self.cancel.set()
            self.job.update(cancelling=True, message="正在取消…")

    def _progress(self, message, completed=0, total=0, **_):
        with self.lock:
            if self.cancel.is_set():
                raise Cancelled
            self.job.update(message=message, completed=completed, total=total)

    def _download(self, tag):
        error = None
        try:
            try:
                self._pull_and_verify(tag)
            except httpx.ConnectError:
                if not self.prepare:
                    raise
                self._progress("正在准备本机 Ollama…")
                self.settings.ollama_base_url = self.prepare(self._progress)
                self._pull_and_verify(tag)
        except Cancelled:
            error = "下载已取消。"
        except DownloadFailure as exc:
            error = str(exc)
        except httpx.HTTPError:
            error = "无法连接本机 Ollama，请检查服务后重试。"
        except Exception:
            # Never expose local paths, credentials, or signed URLs from a runtime error.
            error = "模型准备失败，请检查 Ollama、模型目录和磁盘空间后重试。"
        with self.lock:
            self.job.update(running=False, error=error, message=error or "下载完成")

    def _pull_and_verify(self, tag):
        with self._client() as client:
            api = LocalOllama(client, self._progress)
            self._check_version(client, tag)
            if tag not in api.models():
                api.pull(tag)
            self._progress("正在验证模型…")
            if tag not in api.models() or not local_chat_model(api.inspect(tag)):
                raise DownloadFailure("下载后未找到可用于本地文字对话的模型，请刷新重试。")
