#!/usr/bin/env python3
"""Run the complete learning-agent app locally with one same-origin web server."""

from __future__ import annotations

import os
import secrets
import socket
import stat
import sys
import urllib.error
import urllib.request
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "app" / "backend"
FRONTEND_DIR = PROJECT_ROOT / "app" / "frontend"

if not (BACKEND_DIR / "app" / "main.py").is_file():
    raise SystemExit(f"Backend not found: {BACKEND_DIR}")
if not (FRONTEND_DIR / "index.html").is_file():
    raise SystemExit(f"Frontend not found: {FRONTEND_DIR}")

from dotenv import load_dotenv  # noqa: E402

def ensure_local_secret(env_file: Path, environ: dict[str, str] | None = None) -> str:
    target_env = os.environ if environ is None else environ
    secret = target_env.get("AUTH_SECRET_KEY", "").strip()
    weak_values = {
        "change-this-to-a-random-long-secret",
        "gemma4-learning-agent-local-secret-change-me",
    }
    if secret and secret not in weak_values:
        return secret

    if target_env.get("APP_ENV", "development").strip().lower() in {
        "prod",
        "production",
    }:
        return secret

    from dotenv import set_key

    secret = secrets.token_urlsafe(48)
    env_file.parent.mkdir(parents=True, exist_ok=True)
    if env_file.exists():
        set_key(str(env_file), "AUTH_SECRET_KEY", secret, quote_mode="always")
    else:
        descriptor = os.open(
            env_file,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            stat.S_IRUSR | stat.S_IWUSR,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(f'AUTH_SECRET_KEY="{secret}"\n')
    os.chmod(env_file, stat.S_IRUSR | stat.S_IWUSR)
    target_env["AUTH_SECRET_KEY"] = secret
    return secret


def check_ollama(base_url: str, model: str) -> None:
    """Fail early with an actionable message instead of starting a broken UI."""
    base_url = base_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base_url}/api/version", timeout=3) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status}")
    except (OSError, urllib.error.URLError, TimeoutError) as exc:
        raise SystemExit(
            f"无法连接 Ollama：{base_url}。请确认 Ollama 已运行；不要重复执行 `ollama serve`，"
            "已有服务时直接重启本平台即可。"
        ) from exc

    try:
        with urllib.request.urlopen(f"{base_url}/api/tags", timeout=5) as response:
            import json

            payload = json.load(response)
        names = {item.get("name") for item in payload.get("models", [])}
    except (OSError, ValueError, urllib.error.URLError, TimeoutError) as exc:
        raise SystemExit(f"Ollama 可达但无法读取模型列表：{base_url}/api/tags。") from exc
    if model not in names:
        available = ", ".join(sorted(name for name in names if name)) or "无"
        raise SystemExit(
            f"Ollama 未找到模型 {model}；当前模型：{available}。"
            f"请先执行 `ollama pull {model}`。"
        )


def main() -> None:
    backend_env = BACKEND_DIR / ".env"
    load_dotenv(backend_env)
    ensure_local_secret(backend_env)

    configured_host = os.environ.get("LOCAL_API_HOST", "").strip()
    host = configured_host or "127.0.0.1"
    port = int(os.environ.get("LOCAL_API_PORT", "8765"))
    os.environ["API_HOST"] = host
    os.environ["API_PORT"] = str(port)
    # This entry point is specifically the local Ollama launcher. Do not let a
    # stale server MODEL_PROVIDER silently send requests to an unavailable vLLM.
    os.environ["MODEL_PROVIDER"] = "ollama"
    os.environ["OLLAMA_BASE_URL"] = os.environ.get(
        "LOCAL_OLLAMA_BASE_URL", "http://127.0.0.1:11434"
    ).rstrip("/")
    # gemma4:e2b fits smaller machines but often omits requested page features
    # or leaves buttons unwired when building Agent workspaces.
    os.environ["OLLAMA_MODEL"] = os.environ.get("LOCAL_OLLAMA_MODEL", "gemma4:12b")
    os.environ.setdefault("OLLAMA_THINK", "false")
    check_ollama(os.environ["OLLAMA_BASE_URL"], os.environ["OLLAMA_MODEL"])

    sys.path.insert(0, str(BACKEND_DIR))
    from app.main import app  # noqa: E402
    from fastapi.staticfiles import StaticFiles  # noqa: E402
    import uvicorn  # noqa: E402

    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
    if configured_host:
        uvicorn.run(app, host=host, port=port)
        return

    # Keep local development reachable through both localhost resolutions:
    # macOS may prefer ::1 for localhost while the original server only
    # listened on 127.0.0.1. Both sockets stay bound to the loopback device.
    sockets = []
    for family, address in (
        (socket.AF_INET, ("127.0.0.1", port)),
        (socket.AF_INET6, ("::1", port)),
    ):
        server_socket = socket.socket(family, socket.SOCK_STREAM)
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            server_socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        server_socket.bind(address)
        server_socket.listen(2048)
        server_socket.setblocking(False)
        sockets.append(server_socket)

    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port))
    server.run(sockets=sockets)


if __name__ == "__main__":
    main()
