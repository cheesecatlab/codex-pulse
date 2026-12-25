"""Windows 双击入口。等待本机看板实际就绪，并避免重复启动。"""
import subprocess
import os
from threading import Thread
import sys
import time
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

port = int(os.environ.get("CODEX_PULSE_PORT", "8765"))
url = f"http://127.0.0.1:{port}/"
opener = build_opener(ProxyHandler({}))
server = None


def ready():
    try:
        with opener.open(url, timeout=1) as response:
            return b"<title>Codex Pulse" in response.read(1024)
    except OSError:
        return False


def ensure_service(*, embedded=False):
    global server
    if embedded or getattr(sys, "frozen", False):
        import uvicorn
        from main import app
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                log_config=None, access_log=False, loop="asyncio",
                                http="h11", ws="none", lifespan="on"))
        worker = Thread(target=server.run, daemon=True)
        worker.start()
        for _ in range(80):
            if server.started:
                return
            if not worker.is_alive():
                break
            time.sleep(.25)
        raise RuntimeError("Dashboard failed to start")
    if not ready():
        python = Path(sys.executable)
        venv_python = Path(__file__).resolve().parent / ".venv" / "Scripts" / "python.exe"
        if sys.platform == "win32" and venv_python.is_file():
            python = venv_python
        child = subprocess.Popen([python, "-B", "main.py"],
                                 cwd=Path(__file__).parent,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        for _ in range(80):
            if ready():
                break
            if child.poll() is not None:
                raise RuntimeError("Startup failed. Check config.yaml and port 8765.")
            time.sleep(.25)
        else:
            raise RuntimeError("Dashboard not ready. Run python main.py for details.")


def widget_shortcut(path):
    from win32com.client import Dispatch
    root = Path(__file__).resolve().parent
    gui = Path(sys._base_executable).with_name("pythonw.exe")
    if not gui.is_file():
        raise FileNotFoundError("Python for Windows with pythonw.exe is required")
    link = Dispatch("WScript.Shell").CreateShortcut(str(path))
    link.TargetPath = str(gui)
    link.Arguments = f'-B "{root / "widget.py"}"'
    link.WorkingDirectory = str(root)
    link.Description = "Codex Pulse 桌面浮窗"
    link.Save()


if __name__ == "__main__":
    if "--widget-shortcut" in sys.argv:
        widget_shortcut(Path(__file__).resolve().with_name("Codex Pulse.lnk"))
        sys.exit(0)
    ensure_service()
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
