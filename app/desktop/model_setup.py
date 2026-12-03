"""Prepare the selected Ollama model before the desktop API starts serving."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

import httpx
from ollama_runtime import RELEASE, WINDOWS, owned, find_runtime, install_runtime, start_runtime

# The byte estimates are the sums of the layers in the official registry manifests.
CATALOG = {
    "gemma4:12b": ("Gemma 4 12B", 8.0, "0.30.9"),
    "qwen3.6:27b": ("Qwen3.6 27B", 17.8, "0.30.0"),
    "qwen3.5:9b": ("Qwen3.5 9B", 6.6, "0.30.0"),
    "mimo-v2.6:9b": ("小米 MiMo-V2.6 9B", 6.6, "0.40.15"),
}
DEFAULT_URL = "http://127.0.0.1:11434"
STARTUP_WAIT_SECONDS = 15


def version_tuple(value):
    parts = value.lstrip("v").split("-")[0].split("+")[0].split(".")
    return tuple((list(map(int, parts)) + [0, 0, 0])[:3])


def api_result(response):
    if response.is_error:
        try:
            detail = response.json().get("error")
        except (ValueError, AttributeError):
            detail = None
        raise ValueError(detail or f"Ollama 请求失败（HTTP {response.status_code}）。")
    obj = response.json()
    if obj.get("error"):
        raise ValueError(str(obj["error"]))
    return obj


def local_chat_model(info):
    return ("completion" in info.get("capabilities", []) and not info.get("remote_model")
            and not info.get("remote_host"))


class DownloadFailure(ValueError):
    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def download_failure(detail, status=None):
    # Go errors put the signed object URL before the transport error. Remove it
    # before inspecting or shortening the message, including nested quoted URLs.
    text = re.sub(r"""(?i)https?://[^\s"'<>]+""", "[下载地址]", str(detail))
    text = re.sub(r"(?i)(?:X-Amz-[\w-]+|AWSAccessKeyId|Credential|Signature|Security-Token)=[^\s\"'<>]+",
                  "[签名参数]", text)
    reason = " ".join(text.split())
    if re.search(r"requestexpired|request (?:has )?expired|expiredtoken", reason, re.I):
        return DownloadFailure("临时下载链接已过期，需要重新向模型仓库请求。", True)
    if re.search(r"no space left|disk (?:is )?full|not enough space|磁盘空间不足", reason, re.I):
        return DownloadFailure("模型目录所在磁盘空间不足。请释放空间，或选择其他文件夹。")
    if re.search(r"no such host|name resolution|dns lookup|getaddrinfo", reason, re.I):
        return DownloadFailure("无法解析模型下载服务器的域名。请检查这台电脑的网络或 DNS 后重试。", True)
    if re.search(r"x509:|certificate verify|certificate signed by unknown|tls: failed to verify", reason, re.I):
        return DownloadFailure("无法验证下载服务器的证书。请检查系统时间和网络代理的证书设置。")
    if re.search(r"timed?\s*out|timeout|deadline exceeded", reason, re.I):
        return DownloadFailure("连接模型下载服务器超时。请确认网络可用后重试。", True)
    if re.search(r"\bEOF\b|connection (?:reset|aborted)|forcibly closed|wsarecv|stream.*closed", reason, re.I):
        return DownloadFailure("模型文件传输中断，请重试。", True)
    match = re.search(r"(?i)\b(?:HTTP(?:/[\d.]+)?|status(?: code)?|response)\s*[:=]?\s*([45]\d\d)\b|\b(403) forbidden\b", reason)
    if match:
        status = int(match.group(1) or match.group(2))
    if status in (401, 403):
        return DownloadFailure(f"下载请求被拒绝（HTTP {status}）。请重试以重新请求下载地址。")
    if status in (408, 429, 502, 503, 504):
        return DownloadFailure(f"模型下载暂时无法完成（HTTP {status}）。请稍后重试。", True)
    if not reason or reason in ("[签名参数]", "[下载地址]"):
        reason = "下载服务未返回具体原因。"
    elif len(reason) > 240:
        reason = reason[:75] + " … " + reason[-150:]
    code = f"（HTTP {status}）" if status else ""
    return DownloadFailure(f"模型下载失败{code}。{reason}")


class ModelSetup:
    def __init__(self, client, receive, report, private=None, saved_directory=None, remember=None):
        self.client = client
        self.shared = client
        self.private = private or Path.home() / ".legal-ai-debate" / RELEASE
        self.directory = Path(saved_directory) if saved_directory else None
        self.local = urlsplit(str(client.base_url)).hostname in {"127.0.0.1", "localhost", "::1"} and client.base_url.port == 11434
        self.receive = receive
        self.report = report
        self.remember = remember
        self.last_status = None
        self.last_update = 0

    def progress(self, message, completed=0, total=0, *, can_skip=False):
        now = time.monotonic()
        if message != self.last_status or now - self.last_update >= 0.4:
            self.report("modelProgress", message=message, completed=completed, total=total, canSkip=can_skip)
            self.last_status, self.last_update = message, now

    def models(self, timeout=4):
        data = api_result(self.client.get("/api/tags", timeout=timeout))
        return {item["name"] for item in data["models"] if item.get("name")}

    def inspect(self, tag):
        return api_result(self.client.post("/api/show", json={"model": tag}, timeout=6 if WINDOWS else 15))

    def choices(self, tags, preferred):
        # Installed variants and user-defined aliases can be reused. Local embedding
        # and cloud-backed models cannot serve as the offline chat model.
        choices = {}
        for tag in sorted(tags):
            if tag.lower().endswith((":cloud", "-cloud")):
                continue
            if WINDOWS and tag in CATALOG:
                # Inspect the selected catalog model once before using it.
                choices[tag] = True
                continue
            self.progress("正在读取本机模型 · " + tag, can_skip=True)
            try:
                info = self.inspect(tag)
            except ValueError:
                # A missing/corrupt manifest for one installed tag must not hide the others.
                continue
            if local_chat_model(info):
                choices[tag] = True
        for tag in CATALOG:
            choices.setdefault(tag, False)
        order = list(dict.fromkeys([preferred, *CATALOG, *sorted(choices)]))
        return [dict(tag=tag, installed=choices[tag], label=CATALOG.get(tag, (tag, 0))[0],
                     gb=CATALOG.get(tag, (tag, 0))[1]) for tag in order if tag in choices]

    def check_runtime_version(self, tag):
        if tag not in CATALOG:
            return
        required = CATALOG[tag][2]
        current = api_result(self.client.get("/api/version", timeout=5))["version"]
        if version_tuple(current) >= version_tuple(required):
            return
        if not self.local:
            raise ValueError(f"该模型需要 Ollama {required} 或更高版本，请更新配置的服务。")
        self.report("modelUpgrade", message=f"此模型需要 Ollama {required} 或更高版本。当前是 {current}。是否使用随包的 {RELEASE}？")
        if self.receive().get("action") != "upgrade":
            raise ValueError("已取消升级，可重试并选择其他模型。")
        binary = install_runtime(self.private, self.progress)
        directory = self.directory or self.default_directory()
        self.validate_directory(directory)
        owned.stop()
        self.connect_private(directory, binary)
        updated = api_result(self.client.get("/api/version", timeout=5))["version"]
        if version_tuple(updated) < version_tuple(required):
            raise ValueError(f"Ollama {updated} 仍低于此模型要求的 {required}。")

    def default_directory(self):
        return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama/models").expanduser().absolute()

    def validate_directory(self, directory):
        if not directory.is_absolute():
            raise ValueError("请选择完整的模型文件夹路径。")
        if not directory.is_dir():
            if directory == Path.home() / ".ollama/models":
                directory.mkdir(parents=True, exist_ok=True)
            else:
                raise ValueError(f"模型文件夹不可用，请连接磁盘或重新选择：{directory}")
        try:
            with tempfile.TemporaryFile(dir=directory):
                pass
        except OSError as exc:
            raise ValueError(f"无法写入模型目录，请检查权限或选择其他磁盘：{directory}") from exc

    def connect_private(self, directory, binary=None, provision=True):
        self.validate_directory(directory)
        binary = binary or find_runtime(self.private)
        if binary is None:
            if not provision:
                self.directory = directory
                return False
            binary = install_runtime(self.private, self.progress)
        url = owned.start(binary, directory)
        if self.client is not self.shared:
            self.client.close()
        self.client = httpx.Client(base_url=url, trust_env=False)
        self.directory = directory
        self.wait_ready(owned.process)
        if owned.process.poll() is not None:
            raise ValueError("模型服务启动失败，请重试。")
        return True

    def close(self):
        if self.client is not self.shared:
            self.client.close()

    def pull(self, tag):
        for attempt in range(3):
            try:
                return self.pull_once(tag)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                failure = DownloadFailure("与 Ollama 的下载连接中断，请重试。", True)
            except DownloadFailure as exc:
                failure = exc
            if not failure.retryable or attempt == 2:
                raise failure
            self.progress(f"下载中断，正在重试同一模型（{attempt + 1}/2）")
            time.sleep(2 ** attempt)

    def pull_once(self, tag):
        self.progress("正在下载模型")
        with self.client.stream("POST", "/api/pull", json={"model": tag, "stream": True},
                                timeout=httpx.Timeout(180, connect=8)) as response:
            if response.is_error:
                response.read()
                try:
                    detail = response.json()["error"]
                except (KeyError, TypeError, ValueError):
                    detail = response.reason_phrase
                raise download_failure(detail, response.status_code)
            finished = False
            for line in response.iter_lines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    raise DownloadFailure("Ollama 返回的下载进度不完整，请重试。", True) from None
                if event.get("error"):
                    raise download_failure(event["error"])
                status = event.get("status", "")
                finished = status == "success"
                if event.get("total"):
                    # Ollama's byte counters refer to the current layer.
                    self.progress("正在下载模型分层", event.get("completed", 0), event["total"])
                elif status:
                    self.progress("正在准备模型 · " + status)
        if not finished:
            raise DownloadFailure("Ollama 在完成前结束了下载，请重试。", True)

    def verify(self, tag, info=None):
        if WINDOWS:
            self.progress("正在确认模型支持文字对话 · " + tag, can_skip=True)
            info = info if info is not None else self.inspect(tag)
            if not local_chat_model(info):
                raise ValueError("该模型无法用于本地文字对话。")
            # Loading weights and generating the first token belong to the first chat.
            return
        self.progress("正在验证本机模型的文字回复")
        info = info if info is not None else self.inspect(tag)
        if not local_chat_model(info):
            raise ValueError("该模型无法用于本地文字对话。")
        payload = {"model": tag, "stream": False, "messages": [{"role": "user", "content": "Reply OK."}],
                   "options": {"num_predict": 32}}
        if "thinking" in info.get("capabilities", []):
            payload["think"] = False
        result = api_result(self.client.post("/api/chat", json=payload, timeout=180))
        if not result.get("message", {}).get("content", "").strip():
            raise ValueError("模型没有返回文字，可重试或选择其他模型。")

    def run(self, preferred, saved, force=False):
        problem = ""
        pending = self.directory
        while True:
            self.progress("正在检测 Ollama 与本机模型", can_skip=True)
            try:
                directory_online = True
                if pending is not None:
                    if not pending.is_dir():
                        raise ValueError(f"上次选择的模型文件夹不可用，请连接磁盘或重新选择：{pending}")
                    directory_online = self.connect_private(pending, provision=False)
                    pending = None
                online = True
                try:
                    if directory_online:
                        tags = self.models()
                    else:
                        tags, online = set(), False
                except httpx.ConnectError:
                    if not self.local or self.directory:
                        raise ValueError("无法连接配置的模型服务，请检查后重试。")
                    runtime = find_runtime(self.private)
                    if runtime:
                        self.progress("正在启动已有的 Ollama", can_skip=True)
                        start_runtime(runtime)
                        tags = self.wait_ready()
                    else:
                        tags, online = set(), False
                info = self.inspect(preferred) if preferred in tags and not force else None
                if info is not None and local_chat_model(info):
                    before = self.client
                    self.check_runtime_version(preferred)
                    if self.client is not before:
                        tags = self.models()
                        info = None
                    if preferred in tags:
                        if preferred != saved or info is None:
                            self.verify(preferred, info)
                        return preferred
                options = self.choices(tags, preferred)
                self.report("modelChoose", options=options, install=not online, message=problem,
                            directory=str(self.directory or self.default_directory()), local=self.local)
                answer = self.receive()
                if answer.get("action") == "skip":
                    return None
                if answer.get("action") == "folder" and self.local:
                    pending = Path(answer["directory"])
                    self.validate_directory(pending)
                    force = True
                    continue
                selected = answer.get("model")
                if selected not in {o["tag"] for o in options}:
                    raise ValueError("请选择列表中的模型。")
                if self.local and selected in tags:
                    self.check_runtime_version(selected)
                    tags = self.models()
                if selected not in tags and self.local:
                    directory = self.directory or self.default_directory()
                    self.validate_directory(directory)
                    free = shutil.disk_usage(directory).free
                    if selected not in CATALOG:
                        raise ValueError("当前目录没有这个本地模型，请选择包含该模型的目录。")
                    gb = CATALOG[selected][1]
                    self.report("modelDownload", label=CATALOG[selected][0], directory=str(directory),
                                gb=gb, freeGB=round(free / 1e9, 1), install=not online)
                    response = self.receive()
                    if response.get("action") == "folder":
                        pending = Path(response["directory"])
                        self.validate_directory(pending)
                        preferred, force = selected, True
                        continue
                    if response.get("action") != "download":
                        return None
                    if free < gb * 1e9:
                        raise ValueError("该磁盘剩余空间不足，请选择其他模型目录。")
                    if self.remember:
                        self.remember(selected, directory)
                    self.connect_private(directory)
                self.check_runtime_version(selected)
                if selected not in self.models():
                    while True:
                        try:
                            self.pull(selected)
                            break
                        except DownloadFailure as exc:
                            self.report("modelError", message=f"{selected} · {exc}", local=self.local)
                            action = self.receive()
                            if action.get("action") == "retry":
                                continue
                            if action.get("action") == "folder" and self.local:
                                pending = Path(action["directory"])
                                preferred, force = selected, True
                                break
                            return None
                    if pending is not None:
                        continue
                self.verify(selected)
                return selected
            except httpx.TimeoutException:
                problem = "Ollama 未及时响应模型检测。可以重试，或先进入工作台，再从「应用 → 选择本机模型」设置。"
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError, subprocess.SubprocessError) as exc:
                problem = str(exc)[:400] or "Ollama 准备失败。"
            self.report("modelError", message=problem, local=self.local)
            answer = self.receive()
            if self.local and answer.get("action") == "folder":
                pending = Path(answer["directory"])
            elif answer.get("action") != "retry":
                return None
            force = True

    def wait_ready(self, process=None):
        deadline = time.monotonic() + STARTUP_WAIT_SECONDS
        while (remaining := deadline - time.monotonic()) > 0:
            if process is not None and process.poll() is not None:
                raise ValueError(f"Ollama 服务已退出（退出码 {process.returncode}），可重试或先进入工作台。")
            self.progress(f"正在等待 Ollama 启动（剩余 {max(1, int(remaining))} 秒）", can_skip=True)
            try:
                return self.models(timeout=min(2, remaining))
            except (httpx.ConnectError, httpx.TimeoutException):
                time.sleep(min(0.4, max(0, deadline - time.monotonic())))
        raise ValueError("Ollama 服务启动超时。可重试或先进入工作台；已下载的模型会保留。")
