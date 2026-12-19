"""Local model catalog and Ollama protocol shared by onboarding and the workspace."""
import json
import re
import time

import httpx

# The byte estimates are the sums of the layers in the official registry manifests.
CATALOG = {
    "gemma4:12b": ("Gemma 4 12B", 8.0, "0.30.9"),
    "qwen3.6:27b": ("Qwen3.6 27B", 17.8, "0.30.0"),
    "qwen3.5:9b": ("Qwen3.5 9B", 6.6, "0.30.0"),
    "mimo-v2.6:9b": ("小米 MiMo-V2.6 9B", 6.6, "0.40.15"),
}
DEFAULT_URL = "http://127.0.0.1:11434"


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


class LocalOllama:
    def __init__(self, client, progress):
        self.client = client
        self.progress = progress

    def models(self, timeout=4):
        data = api_result(self.client.get("/api/tags", timeout=timeout))
        return {item["name"] for item in data["models"] if item.get("name")}

    def inspect(self, tag):
        return api_result(self.client.post("/api/show", json={"model": tag}, timeout=self.inspect_timeout))

    inspect_timeout = 6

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
