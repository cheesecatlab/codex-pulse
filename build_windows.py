"""Build the per-user x64 MSI using CPython 3.12 and PyInstaller."""
import sys
import subprocess
import tempfile
from pathlib import Path
import msilib as m
from msilib import schema, sequence

ROOT = Path(__file__).resolve().parent
VERSION = "0.1.1"
PRODUCT = "{F6ECF149-2233-4677-B1E7-5C3C23B9C450}"
UPGRADE = "{788D721D-083C-4A7C-A5FB-41BD0E9115F5}"


def installer(exe, out):
    if not m.Win64 or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use 64-bit CPython 3.12 on Windows")
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"Codex-Pulse-{VERSION}-x64.msi"
    db = m.init_database(str(target), schema, "Codex Pulse", PRODUCT, VERSION, "cheesecatlab")
    # Standard per-user installation. No elevation, service or shell custom actions.
    m.add_data(db, "InstallExecuteSequence", sequence.InstallExecuteSequence)
    m.add_data(db, "InstallUISequence", [r for r in sequence.InstallUISequence if r[2] > 0])
    m.add_data(db, "Property", [
        ("UpgradeCode", UPGRADE), ("ARPNOMODIFY", "1"), ("INSTALLLEVEL", "1"),
        ("ARPURLINFOABOUT", "https://github.com/cheesecatlab/codex-pulse"),
        ("SecureCustomProperties", "PREVIOUS;NEWER")])
    m.add_data(db, "Upgrade", [
        (UPGRADE, None, VERSION, None, 0, None, "PREVIOUS"),
        (UPGRADE, VERSION, None, None, 2, None, "NEWER")])
    m.add_data(db, "LaunchCondition", [
        ("NOT NEWER OR Installed", "A newer Codex Pulse is already installed.")])
    m.add_data(db, "Directory", [
        ("TARGETDIR", None, "SourceDir"), ("LocalAppDataFolder", "TARGETDIR", "."),
        ("Programs", "LocalAppDataFolder", "Programs"),
        ("INSTALLDIR", "Programs", "PULSE|Codex Pulse"),
        ("DesktopFolder", "TARGETDIR", "."), ("ProgramMenuFolder", "TARGETDIR", "."),
        ("StartupFolder", "TARGETDIR", ".")])
    m.add_data(db, "Feature", [("Pulse", None, "Codex Pulse", None, 1, 1, "INSTALLDIR", 0)])
    m.add_data(db, "Component", [
        ("App", "{18B54BB2-907A-4071-93DF-1F381B62BC55}", "INSTALLDIR", 256, None, "PulseExe"),
        ("Links", "{2B766F22-7360-4770-94A9-36B93CF069AC}", "INSTALLDIR", 260,
         "NOT SKIPSHORTCUTS", "LinkMarker")])
    m.add_data(db, "Registry", [
        ("LinkMarker", 1, r"Software\cheesecatlab\CodexPulse", "Shortcuts", VERSION, "Links")])
    m.add_data(db, "FeatureComponents", [("Pulse", "App"), ("Pulse", "Links")])
    cab = m.CAB("pulse.cab")
    cab.append(str(exe), exe.name, "PulseExe")
    m.add_data(db, "File", [("PulseExe", "App", "PULSE.EXE|CodexPulse.exe",
                             exe.stat().st_size, None, None, 512, 1)])
    m.add_data(db, "Shortcut", [
        (folder+"Link", folder, "PULSE|Codex Pulse Desktop", "Links", "[#PulseExe]",
         None, "Codex Pulse", None, None, None, 1, "INSTALLDIR")
        for folder in ("DesktopFolder", "ProgramMenuFolder", "StartupFolder")])
    dialog = m.Dialog(db, "Finish", 50, 50, 278, 95, 3, "Codex Pulse", "OK", "OK", "OK")
    dialog.text("Message", 14, 16, 250, 40, 3, "Setup complete. Open Codex Pulse Desktop from your desktop or Start menu.")
    dialog.pushbutton("OK", 190, 62, 72, 20, 3, "OK", "OK").event("EndDialog", "Return")
    m.add_data(db, "InstallUISequence", [("Finish", "NOT REMOVE", -1)])
    cab.commit(db)
    db.Commit()
    print(target)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pulse-msi-") as tmp:
        subprocess.run([sys.executable, "-m", "PyInstaller", "--onefile", "--windowed",
                        "--name", "CodexPulse", "--workpath", tmp+"/work", "--distpath",
                        tmp+"/app", "--specpath", tmp, "--add-data", f"{ROOT}/config.example.yaml;.",
                        "--add-data", f"{ROOT}/web/index.html;web", "--add-data", f"{ROOT}/LICENSE;.",
                        "--collect-all", "apprise", "--collect-data", "tzdata", "--copy-metadata",
                        "apscheduler", "--hidden-import", "uvicorn.lifespan.on", "--hidden-import",
                        "uvicorn.protocols.http.h11_impl", "--hidden-import", "uvicorn.loops.asyncio",
                        "--exclude-module", "pytest", "--exclude-module", "msilib", "widget.py"],
                       cwd=ROOT, check=True)
        installer(Path(tmp)/"app/CodexPulse.exe", Path(sys.argv[1]).resolve())
