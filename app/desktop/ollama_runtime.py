"""Platform provisioning and lifetime of an Ollama server for one model directory."""
import atexit
import hashlib
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading

RELEASE = "v0.40.17"
MAC_SHA = "86756dc45f30e1447fc9626f828ab6098c26d8c5cc3620bab689f4cbb5411469"
WIN_SHA = "2eeb9ff7ef83902b5d48562dbaf0af5489829c3d52435fb8067ddad23cb33c65"
SIGNER = 'anchor apple generic and certificate leaf[subject.OU] = "3MU9H2V9Y9" and identifier "com.electron.ollama"'
WINDOWS = os.name == "nt"


def check_asset(path, expected):
    if not path.is_file():
        raise ValueError("未找到随包提供的 Ollama，请重新安装本应用。")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("随包 Ollama 校验失败，请重新安装本应用。")


def find_runtime(private=None):
    if WINDOWS:
        choices = [Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe",
                   Path(os.environ["ProgramFiles"]) / "Ollama/ollama.exe"]
        standard_cli = next((path for path in choices if path.is_file()), None)
        if standard_cli:
            return standard_cli
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall", 0, winreg.KEY_READ | view) as entries:
                        for i in range(winreg.QueryInfoKey(entries)[0]):
                            try:
                                with winreg.OpenKey(entries, winreg.EnumKey(entries, i)) as entry:
                                    if winreg.QueryValueEx(entry, "DisplayName")[0].lower().startswith("ollama"):
                                        choices.append(Path(winreg.QueryValueEx(entry, "InstallLocation")[0]) / "ollama.exe")
                            except OSError:
                                continue
                except OSError:
                    continue
    else:
        apps = [Path("/Applications"), Path.home() / "Applications"]
        if private:
            apps.insert(0, private)
        choices = [p / "Ollama.app/Contents/Resources/ollama" for p in apps]
        choices += [Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama")]
    cli = shutil.which("ollama")
    if cli:
        choices.append(Path(cli))
    return next((path for path in choices if path.is_absolute() and path.is_file() and os.access(path, os.X_OK)), None)


def install_runtime(private, progress):
    # The source-built Flutter client uses the same verified release archives.
    assets = os.environ.get("LAD_ASSETS") if not getattr(sys, "frozen", False) else None
    if WINDOWS:
        installer = Path(sys.executable).resolve().parent.parent / "OllamaSetup.exe"
        if assets:
            installer = Path(assets) / installer.name
        progress("正在校验随包提供的 Ollama")
        check_asset(installer, WIN_SHA)
        progress("正在从安装包安装 Ollama")
        subprocess.run([str(installer), "/SILENT", "/NORESTART"], check=True)
        cli = find_runtime()
        if not cli:
            raise ValueError("未找到已安装的 Ollama。")
        return cli

    from plistlib import load
    if tuple(map(int, platform.mac_ver()[0].split(".")[:2])) < (14, 0):
        raise ValueError("随包 Ollama 需要 macOS 14.0 或更高版本。")
    archive = Path(sys.executable).resolve().parents[1] / "Resources/Ollama-darwin.zip"
    if assets:
        archive = Path(assets) / archive.name
    progress("正在校验随包提供的 Ollama")
    check_asset(archive, MAC_SHA)
    private.mkdir(parents=True, exist_ok=True)
    target = private / "Ollama.app"
    cli = target / "Contents/Resources/ollama"
    if cli.is_file():
        return cli
    progress("正在从安装包准备 Ollama")
    with tempfile.TemporaryDirectory(dir=private) as stage:
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, stage], check=True, timeout=240)
        bundle = Path(stage) / "Ollama.app"
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "-R=" + SIGNER, bundle], check=True)
        with (bundle / "Contents/Info.plist").open("rb") as handle:
            minimum = load(handle).get("LSMinimumSystemVersion", "14.0")
        if tuple(map(int, platform.mac_ver()[0].split(".")[:2])) < tuple(map(int, minimum.split(".")[:2])):
            raise ValueError(f"随包 Ollama 需要 macOS {minimum} 或更高版本。")
        bundle.rename(target)
    return cli


def spawn_server(cli, address, directory=None):
    env = {k: v for k, v in os.environ.items() if k not in {"AUTH_SECRET_KEY", "AUTH_PASSWORD", "AUTH_USERNAME"}}
    env["OLLAMA_HOST"] = address
    if directory:
        env["OLLAMA_MODELS"] = str(directory)
    return subprocess.Popen([str(cli), "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env, close_fds=True, start_new_session=not WINDOWS,
                            creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)


def start_runtime(cli):
    # Existing default service is shared with other applications.
    spawn_server(cli, "127.0.0.1:11434")


class PrivateServer:
    def __init__(self):
        self.process = None
        self.directory = None
        self.url = None
        self.lock = threading.RLock()
        self.closed = False
        atexit.register(self.shutdown)

    def start(self, cli, directory):
        with self.lock:
            if self.closed:
                raise RuntimeError("应用已关闭。")
            if self.process and self.process.poll() is None and self.directory == directory:
                return self.url
            self.stop()
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            address = f"127.0.0.1:{port}"
            self.process = spawn_server(cli, address, directory)
            self.directory, self.url = directory, "http://" + address
            return self.url

    def stop(self):
        with self.lock:
            p = self.process
            if not p:
                return
            if p.poll() is None:
                if WINDOWS:
                    try:
                        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=4)
                    except (OSError, subprocess.TimeoutExpired):
                        if p.poll() is None:
                            p.kill()
                else:
                    try:
                        os.killpg(p.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            self.process = self.directory = self.url = None

    def shutdown(self):
        with self.lock:
            self.closed = True
            self.stop()


owned = PrivateServer()
