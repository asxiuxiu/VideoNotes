import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def create_shortcut(target, args, icon, description, lnk_paths):
    def q(s):
        return "'" + s.replace("'", "''") + "'"
    lines = ["$ws = New-Object -ComObject WScript.Shell"]
    for lnk in lnk_paths:
        Path(lnk).parent.mkdir(parents=True, exist_ok=True)
        lines += [
            f"$sc = $ws.CreateShortcut({q(str(lnk))})",
            f"$sc.TargetPath = {q(str(target))}",
            f"$sc.Arguments = {q(args)}",
            f"$sc.WorkingDirectory = {q(str(ROOT))}",
            f"$sc.IconLocation = {q(str(icon))}",
            f"$sc.Description = {q(description)}",
            "$sc.Save()",
        ]
    ps1 = Path(tempfile.gettempdir()) / "vn_desktop_shortcut.ps1"
    ps1.write_text("\n".join(lines), encoding="utf-8-sig")
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)], check=True)
    finally:
        ps1.unlink(missing_ok=True)


def main():
    exe = ROOT / "node_modules" / "electron" / "dist" / "electron.exe"
    if not exe.is_file():
        raise SystemExit("未找到 node_modules/electron/dist/electron.exe，请先运行 npm install（或参考 README 离线解压说明）。")
    icon = ROOT / "desktop" / "icon.png"
    args = f'"{ROOT}"'
    home = Path.home()
    appdata = os.environ.get("APPDATA", str(home))

    create_shortcut(
        exe, args, icon, "帧记 VideoNotes - 视频截图笔记与 AI 答疑",
        [
            home / "Desktop" / "帧记 VideoNotes.lnk",
            Path(appdata) / r"Microsoft\Windows\Start Menu\Programs\帧记 VideoNotes.lnk",
        ],
    )
    # Remove legacy tkinter panel shortcuts created by earlier builds to avoid confusion
    for old in (
        home / "Desktop" / "VideoNotes 视频笔记.lnk",
        Path(appdata) / r"Microsoft\Windows\Start Menu\Programs\VideoNotes 控制面板.lnk",
    ):
        old.unlink(missing_ok=True)
    print("Desktop & Start Menu shortcuts ready: 帧记 VideoNotes.lnk")


if __name__ == "__main__":
    main()
