@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\pythonw.exe" goto launch
where uv >nul 2>nul
if not errorlevel 1 (
  uv venv --python 3.12 || goto failed
  uv pip install -r requirements.txt || goto failed
) else (
  python -m venv .venv || goto failed
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)
:launch
".venv\Scripts\python.exe" -B -c "import tkinter,win32gui,fastapi,apprise,feedparser,httpx,apscheduler,yaml" || goto failed
".venv\Scripts\python.exe" -B launch.py --widget-shortcut || goto failed
start "" "Codex Pulse.lnk"
exit /b 0
:failed
echo Setup failed. Check Python and follow README.md.
pause
exit /b 1
