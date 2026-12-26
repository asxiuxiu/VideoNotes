import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.tray import make_icon_file


def main():
    icon_path = make_icon_file()
    pyw = Path(sys.executable)
    if pyw.name.lower() == "python.exe":
        cand = pyw.with_name("pythonw.exe")
        if cand.exists():
            pyw = cand
    desktop = Path.home() / "Desktop"
    start_menu = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs"
    start_menu.mkdir(parents=True, exist_ok=True)

    links = [
        str(desktop / "VideoNotes 视频笔记.lnk"),
        str(start_menu / "VideoNotes 控制面板.lnk"),
    ]

    def q(s):
        return "'" + s.replace("'", "''") + "'"

    lines = ["$ws = New-Object -ComObject WScript.Shell"]
    for lnk in links:
        arg_str = f'"{PROJECT_ROOT / "control_panel.py"}"'
        lines.append(f"$sc = $ws.CreateShortcut({q(lnk)})")
        lines.append(f"$sc.TargetPath = {q(str(pyw))}")
        lines.append(f"$sc.Arguments = {q(arg_str)}")
        lines.append(f"$sc.WorkingDirectory = {q(str(PROJECT_ROOT))}")
        lines.append(f"$sc.IconLocation = {q(icon_path)}")
        lines.append(f"$sc.Description = {q('启动/查看 VideoNotes 服务状态与控制面板')}")
        lines.append("$sc.Save()")

    ps1 = Path(tempfile.gettempdir()) / "create_videonotes_shortcuts.ps1"
    ps1.write_text("\n".join(lines), encoding="utf-8-sig")
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)], check=True)
    finally:
        ps1.unlink(missing_ok=True)
    for lnk in links:
        print("Created shortcut:", lnk)


if __name__ == "__main__":
    main()
