"""Start the official, browser-based Codex login. Never handle passwords or OAuth callbacks."""
import hashlib
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from threading import Lock, Thread

import httpx

from core.config import DATA

# Pinned official GitHub release assets. Verify the compressed bytes before opening.
VERSION = "0.180.0"
ASSETS = {
    ("win32", "amd64"): ("x86_64-pc-windows-msvc.exe", "8ca51234e167abcb26fcb94dddfef4d5a6f643d5c532aef8e395b72031f6a91e"),
    ("darwin", "arm64"): ("aarch64-apple-darwin", "831d567bcae971710c6f8ea876dc25c386d25b1f4c9149fad421e506ab5ade8a"),
    ("darwin", "x86_64"): ("x86_64-apple-darwin", "5254d568880ea6a8d255db68bd43d8e31e92a99e8b48514e23c5f3229a8beb9b"),
}
asset = ASSETS.get((sys.platform, platform.machine().lower()))
folder = DATA / ".pulse-login"
binary = folder / ("codex-" + VERSION + (".exe" if os.name == "nt" else ""))
lock = Lock()
message = ""


def executable():
    # Ignore relative PATH components, including a downloaded file in the current folder.
    paths = [p for p in os.get_exec_path() if Path(p).is_absolute()]
    if sys.platform == "darwin":
        paths.extend(["/opt/homebrew/bin", "/usr/local/bin"])
    name = "codex.exe" if os.name == "nt" else "codex"
    for path in paths:
        candidate = Path(path) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return binary if binary.is_file() else None


def install():
    stem, checksum = asset
    name = "codex-" + stem
    url = f"https://github.com/openai/codex/releases/download/rust-v{VERSION}/{name}.tar.gz"
    folder.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp) / "release.tar.gz"
        digest = hashlib.sha256()
        with httpx.stream("GET", url, follow_redirects=True, timeout=30) as response, archive.open("wb") as f:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                if f.tell() + len(chunk) > 160_000_000:
                    raise ValueError
                digest.update(chunk)
                f.write(chunk)
        if digest.hexdigest() != checksum:
            raise ValueError
        target = Path(tmp) / name
        with tarfile.open(archive, "r:gz") as bundle:
            member = bundle.getmember(name)
            if not member.isfile():
                raise ValueError
            with bundle.extractfile(member) as source, target.open("wb") as dest:
                shutil.copyfileobj(source, dest)
        target.chmod(0o700)
        target.replace(binary)
    return binary


def start(on_success, allow_download=False):
    global message
    if not lock.acquire(blocking=False):
        return
    try:
        cli = executable()
        if not cli and not (asset and allow_download):
            raise ValueError("请确认下载官方组件，或先安装 Codex CLI")
        message = "正在打开官方登录页" if cli else "正在下载并校验官方组件"
        Thread(target=_run, args=(cli, on_success), daemon=True).start()
    except Exception:
        lock.release()
        raise


def _run(cli, on_success):
    global message
    try:
        if not cli:
            cli = install()
        message = "请在浏览器中完成官方登录"
        # No shell, no caller-supplied arguments, no capture of authorization URLs.
        result = subprocess.run([str(cli), "login"], cwd=cli.parent, timeout=300,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            message = "登录未完成，请重试"
        else:
            message = "正在同步套餐和额度"
            message = on_success()
    except subprocess.TimeoutExpired:
        message = "登录超时，请重试"
    except (OSError, ValueError, KeyError, tarfile.TarError, httpx.HTTPError, EOFError):
        message = "启动失败，请重试" if cli else "组件下载或校验失败，请重试"
    finally:
        lock.release()
