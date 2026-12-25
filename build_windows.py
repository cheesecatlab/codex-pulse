"""Build the per-user x64 MSI using CPython 3.12 and PyInstaller."""
import win32com.client
import sys
import uuid
import subprocess
import tempfile
from pathlib import Path
import msilib as m
from msilib import schema, sequence

ROOT = Path(__file__).resolve().parent
VERSION = "0.1.14"
PRODUCT = "{98726FB0-B3CA-4153-9368-6F9513D22BDB}"
UPGRADE = "{788D721D-083C-4A7C-A5FB-41BD0E9115F5}"


def installer(exe, out):
    if not m.Win64 or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use 64-bit CPython 3.12 on Windows")
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"Codex-Pulse-{VERSION}-x64.msi"
    db = m.init_database(str(target), schema, "Codex Pulse", PRODUCT, VERSION, "cheesecatlab")
    # Set the MSI string pool to Simplified Chinese before adding localized controls.
    db.Commit()
    db.Close()
    with tempfile.TemporaryDirectory() as folder:
        table = Path(folder) / "codepage.idt"
        table.write_bytes(b"\r\n\r\n936\t_ForceCodepage\r\n")
        package = win32com.client.Dispatch("WindowsInstaller.Installer").OpenDatabase(str(target), 1)
        package.Import(folder, table.name)
        package.Commit()
        del package
    db = m.OpenDatabase(str(target), m.MSIDBOPEN_TRANSACT)
    # Standard per-user installation. No elevation, service or shell custom actions.
    # Install the versioned component first. Keep removal inside the rollback boundary.
    order = {"FindRelatedProducts": 50, "RemoveExistingProducts": 6550}
    m.add_data(db, "InstallExecuteSequence", [
        (a, c, order.get(a, n)) for a, c, n in sequence.InstallExecuteSequence
        if a != "InstallExecute"] + [("InstallExecute", None, 6500)])
    m.add_data(db, "InstallUISequence", [
        (a, c, order.get(a, n)) for a, c, n in sequence.InstallUISequence if n > 0])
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
        ("PulseRoot", "Programs", "PULSE|Codex Pulse"),
        ("INSTALLDIR", "PulseRoot", VERSION),
        ("DesktopFolder", "TARGETDIR", "."), ("ProgramMenuFolder", "TARGETDIR", "."),
        ("StartupFolder", "TARGETDIR", ".")])
    m.add_data(db, "Feature", [("Pulse", None, "Codex Pulse", None, 1, 1, "INSTALLDIR", 0)])
    # Each version has a distinct key path and therefore its own component ID.
    app_id = "{" + str(uuid.uuid5(uuid.UUID(UPGRADE), VERSION)).upper() + "}"
    file_id = "PulseExe_" + VERSION.replace(".", "_")
    m.add_data(db, "Component", [
        ("App", app_id, "INSTALLDIR", 256, None, file_id),
        ("Links", "{2B766F22-7360-4770-94A9-36B93CF069AC}", "INSTALLDIR", 260,
         "NOT SKIPSHORTCUTS", "LinkMarker")])
    m.add_data(db, "Registry", [
        ("LinkMarker", 1, r"Software\cheesecatlab\CodexPulse", "Shortcuts", VERSION, "Links")])
    m.add_data(db, "FeatureComponents", [("Pulse", "App"), ("Pulse", "Links")])
    cab = m.CAB(f"pulse-{VERSION}.cab")
    cab.append(str(exe), exe.name, file_id)
    m.add_data(db, "File", [(file_id, "App", "PULSE.EXE|CodexPulse.exe",
                             exe.stat().st_size, None, None, 512, 1)])
    # Native MSI hash for unversioned files, including repair installs.
    record = win32com.client.Dispatch("WindowsInstaller.Installer").FileHash(str(exe.resolve()), 0)
    parts = [int(record._oleobj_.Invoke(1, 0, 2, 1, n)) for n in range(1, 5)]
    m.add_data(db, "MsiFileHash", [(file_id, 0, *parts)])
    m.add_data(db, "Shortcut", [
        (folder+"Link", folder, "PULSE|Codex Pulse Desktop", "Links", f"[#{file_id}]",
         None, "Codex Pulse", None, None, None, 1, "INSTALLDIR")
        for folder in ("DesktopFolder", "ProgramMenuFolder", "StartupFolder")])
    # Type 18 runs the installed GUI directly. Async + Continue lets setup exit.
    m.add_data(db, "CustomAction", [("OpenWidget", 18 | 64 | 128, file_id, None)])
    dialog = m.Dialog(db, "Finish", 50, 50, 246, 82, 3, "Codex Pulse", "Open", "Open", "Later")
    dialog.text("Message", 14, 15, 218, 22, 3, "Codex Pulse 已安装完成。")
    launch = dialog.pushbutton("Open", 48, 46, 98, 22, 3, "立即打开浮窗", "Later")
    launch.event("DoAction", "OpenWidget", ordering=1)
    launch.event("EndDialog", "Return", ordering=2)
    dialog.pushbutton("Later", 152, 46, 80, 22, 3, "稍后打开", "Open").event("EndDialog", "Return")
    m.add_data(db, "InstallUISequence", [
        ("Finish", "UILevel = 5 AND NOT Installed AND NOT REMOVE AND NOT ACTION = \"ADMIN\"", -1)])
    cab.commit(db)
    db.Commit()
    print(target)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pulse-msi-") as tmp:
        subprocess.run([sys.executable, "-m", "PyInstaller", "--onefile", "--windowed",
                        "--name", "CodexPulse", "--workpath", tmp+"/work", "--distpath",
                        tmp+"/app", "--specpath", tmp, "--add-data", f"{ROOT}/config.example.yaml;.",
                        "--add-data", f"{ROOT}/web/default.jpg;web",
                        "--add-data", f"{ROOT}/web/index.html;web", "--add-data", f"{ROOT}/LICENSE;.",
                        "--collect-all", "apprise", "--collect-data", "tzdata", "--copy-metadata",
                        "apscheduler", "--hidden-import", "uvicorn.lifespan.on", "--hidden-import",
                        "uvicorn.protocols.http.h11_impl", "--hidden-import", "uvicorn.loops.asyncio",
                        "--exclude-module", "pytest", "--exclude-module", "msilib", "widget.py"],
                       cwd=ROOT, check=True)
        installer(Path(tmp)/"app/CodexPulse.exe", Path(sys.argv[1]).resolve())
