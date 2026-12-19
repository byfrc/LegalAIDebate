"""Private stdio controls a single desktop-owned loopback server."""
import argparse
import asyncio
import json
import os
import queue
from pathlib import Path
import secrets
import shutil
import signal
import socket
import sqlite3
import sys
import tempfile
import threading
import time

PROTOCOL = 1


def write_settings(path, settings):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(settings, out)
        pending = Path(out.name)
    os.replace(pending, path)


def backup_legacy(root, database):
    """Old versions do not know our lock. The host checks for a running legacy app."""
    from sqlite_backup import check_database

    backups = root / "backups"
    backups.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backups) as tmp:
        snapshot = Path(tmp) / "snapshot"
        snapshot.mkdir()
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(snapshot / database.name) as dst:
            src.backup(dst)
        check_database(snapshot / database.name)
        for name in ("images", "subjects", "agent_knowledge"):
            if (root / name).exists():
                shutil.copytree(root / name, snapshot / name)
        if (root / "settings.json").exists():
            shutil.copy2(root / "settings.json", snapshot / "settings.json")
        snapshot.rename(backups / ("before-desktop-window-" + str(time.time_ns())))


def initialize(root, receive, report, choose_model=False, skip_model=False):
    database = root / "learning_agent.db"
    path = root / "settings.json"
    settings = json.loads(path.read_text()) if path.exists() else {"username": "admin", "secret": secrets.token_urlsafe(48)}
    if not isinstance(settings.get("secret"), str) or len(settings["secret"]) < 32 or not settings.get("username"):
        raise ValueError("账号设置文件无效，请检查备份。")
    if database.is_file() and settings.get("desktop_protocol") != PROTOCOL:
        backup_legacy(root, database)

    law = root / "subjects" / "law"
    paths = {
        "CONVERSATION_DB_PATH": database, "SUBJECT_BASE_DIR": root / "subjects",
        "KNOWLEDGE_DIR": law / "knowledge", "RAG_INDEX_PATH": law / "hybrid_rag.joblib",
        "CHAT_LOG_PATH": law / "qa_history.jsonl", "FEEDBACK_LOG_PATH": law / "feedback.jsonl",
        "AGENT_KNOWLEDGE_DIR": root / "agent_knowledge", "IMAGE_DIR": root / "images",
    }
    os.environ.update({key: str(value) for key, value in paths.items()})
    os.environ.update(APP_ENV="production", MODEL_PROVIDER="ollama", API_HOST="127.0.0.1",
                      AUTH_USERNAME=settings["username"], AUTH_SECRET_KEY=settings["secret"],
                      AUTH_PASSWORD=secrets.token_urlsafe(32), BOOTSTRAP_ADMIN_ON_START="false",
                      CORS_ORIGINS="", AGENT_BUILD_DEBUG_DIR="")
    saved_model = settings.get("ollama_model")
    preferred = os.environ.get("LOCAL_OLLAMA_MODEL") or saved_model or "gemma4:12b"
    os.environ["OLLAMA_MODEL"] = preferred
    from model_setup import DEFAULT_URL, ModelSetup
    os.environ["OLLAMA_BASE_URL"] = os.environ.get("LOCAL_OLLAMA_BASE_URL") or DEFAULT_URL

    from app.auth import ensure_bootstrap_user
    from app.conversation_store import init_db
    init_db(database, settings["username"])
    with sqlite3.connect(database) as conn:
        empty = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
    if empty:
        report("setup", username=settings["username"])
        password = receive()["password"]
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError("管理员密码长度应为 12 至 256 个字符。")
        ensure_bootstrap_user(database, settings["username"], password)
    if settings.get("desktop_protocol") != PROTOCOL:
        settings["desktop_protocol"] = PROTOCOL
        write_settings(path, settings)

    from app.config import get_settings
    import httpx

    if skip_model:
        if settings.get("model_directory") or settings.get("pending_model"):
            # A skipped private service must not accidentally use the shared library.
            os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:1"
            get_settings().ollama_base_url = os.environ["OLLAMA_BASE_URL"]
        return

    with httpx.Client(base_url=os.environ["OLLAMA_BASE_URL"], trust_env=False) as client:
        from ollama_runtime import RELEASE, WINDOWS
        directory = settings.get("model_directory")
        pending = settings.get("pending_model") if WINDOWS else None
        if isinstance(pending, dict) and pending.get("model") and pending.get("directory"):
            preferred, directory = pending["model"], pending["directory"]

        def remember(tag, folder):
            settings["pending_model"] = {"model": tag, "directory": str(folder)}
            write_settings(path, settings)

        setup = ModelSetup(client, receive, report, root / "ollama-runtime" / RELEASE, directory,
                           remember=remember if WINDOWS else None)
        try:
            selected = setup.run(preferred, saved_model, force=choose_model)
            base = str(setup.client.base_url).rstrip("/")
            if selected:
                updated = dict(settings, ollama_model=selected)
                updated.pop("pending_model", None)
                if setup.directory:
                    updated["model_directory"] = str(setup.directory)
                else:
                    updated.pop("model_directory", None)
                if updated != settings:
                    write_settings(path, updated)
                os.environ["OLLAMA_MODEL"] = selected
                get_settings().ollama_model = selected
            elif settings.get("model_directory") or setup.directory:
                # Never send inference to the default service if the saved disk is unavailable.
                from ollama_runtime import owned
                previous = settings.get("model_directory")
                if not previous or owned.directory != Path(previous):
                    base = "http://127.0.0.1:1"
            os.environ["OLLAMA_BASE_URL"] = base
            get_settings().ollama_base_url = base
        finally:
            setup.close()


def enable_workspace_models(root, manager):
    """Keep the native wizard and the signed-in administrator's selection in sync."""
    import httpx
    from model_setup import DEFAULT_URL, ModelSetup
    from ollama_runtime import RELEASE

    path = root / "settings.json"
    def save_default(tag):
        current = json.loads(path.read_text())
        current["ollama_model"] = tag
        current.pop("pending_model", None)
        write_settings(path, current)

    def prepare(progress):
        # A user can defer setup until after login. Never fall back to the
        # shared library when a previously selected disk is disconnected.
        current = json.loads(path.read_text())
        directory = (current.get("pending_model") or {}).get("directory") or current.get("model_directory")
        with httpx.Client(base_url=DEFAULT_URL, trust_env=False) as client:
            setup = ModelSetup(client, None, lambda kind, **data: progress(data["message"]),
                               root / "ollama-runtime" / RELEASE, directory)
            try:
                setup.connect_private(setup.directory or setup.default_directory())
                with manager.lock:
                    current = json.loads(path.read_text())
                    current["model_directory"] = str(setup.directory)
                    current.pop("pending_model", None)
                    write_settings(path, current)
                return str(setup.client.base_url).rstrip("/")
            finally:
                setup.close()

    default_service = (os.environ.get("LOCAL_OLLAMA_BASE_URL") or DEFAULT_URL).rstrip("/") == DEFAULT_URL
    manager.enable(save_default=save_default, prepare=prepare if default_service else None)


def serve(root, frontend, receive, report, token, choose_model, skip_model=False):
    import uvicorn
    from fastapi.staticfiles import StaticFiles
    from starlette.requests import Request
    from starlette.responses import Response

    initialize(root, receive, report, choose_model, skip_model)
    # Import only after paths and account initialization are complete.
    if os.name == "nt":
        # The desktop's sparse TF-IDF operations don't need a native thread pool.
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
        print("Desktop: loading workspace backend", file=sys.stderr, flush=True)
        report("modelProgress", message="正在打开工作台…", completed=0, total=0)
    from app.main import app, local_models
    enable_workspace_models(root, local_models)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        host = f"127.0.0.1:{port}"

        @app.middleware("http")
        async def desktop_session(request: Request, call_next):
            if (request.headers.get("host") != host
                    or request.headers.get("origin") not in (None, "http://" + host)
                    or not secrets.compare_digest(request.cookies.get("desktop_session", "").encode(), token.encode())):
                return Response(status_code=403)
            return await call_next(request)

        app.mount("/", StaticFiles(directory=frontend, html=True), name="desktop")
        class DesktopServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    report("ready", port=port)

        server = DesktopServer(uvicorn.Config(app, loop="asyncio", http="h11", ws="none",
                                               access_log=False, proxy_headers=False, timeout_graceful_shutdown=4))

        asyncio.run(server.serve(sockets=[sock]))


def main():
    import fcntl
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("frontend", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    # Unwind TemporaryDirectory and network streams if the window closes mid-install.
    # Uvicorn takes over signal handling once its listener starts.
    def quit_setup(_signum, _frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, quit_setup)
    # Reserve the original stdout for framed control messages. Library prints go to the log.
    control = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    # One reader also detects host death while initializing or awaiting the first password.
    inbox = queue.Queue()
    def read_host():
        # A raw duplicate has no BufferedReader lock at interpreter shutdown
        # (a second instance can finish while the host still has stdin open).
        with os.fdopen(os.dup(0), "rb", buffering=0) as pipe:
            for line in pipe:
                inbox.put(json.loads(line))
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(6)
        os._exit(0)
    threading.Thread(target=read_host, daemon=True).start()
    hello = inbox.get()
    token = hello["token"]
    def report(kind, **fields):
        print(json.dumps(dict(event=kind, protocol=PROTOCOL, token=token, **fields)), file=control)
    try:
        root = args.data.resolve()
        root.mkdir(parents=True, exist_ok=True)
        with (root / ".desktop.lock").open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.seek(0)
                report("busy", pid=int(lock.read() or "0"))
                return
            lock.seek(0)
            lock.truncate()
            lock.write(str(os.getppid()))
            lock.flush()
            serve(root, args.frontend, inbox.get, report, token, hello.get("chooseModel") is True)
    except Exception as error:
        import traceback
        traceback.print_exc()
        report("error", message=str(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
