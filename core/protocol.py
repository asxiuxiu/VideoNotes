import sys
from pathlib import Path

from .autostart import get_pythonw

SCHEME = "potnote"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def register_potnote_protocol():
    if not sys.platform.startswith("win"):
        # Linux XDG handler registration
        if sys.platform.startswith("linux"):
            import os
            apps = Path(os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")) / "applications"
            apps.mkdir(parents=True, exist_ok=True)
            py = get_pythonw()
            run_py = str(PROJECT_ROOT / "run.py")
            f = apps / "videonotes-protocol.desktop"
            f.write_text(
                "[Desktop Entry]\nType=Application\nName=VideoNotes Protocol\nNoDisplay=true\n"
                f'Exec="{py}" "{run_py}" --protocol %u\n'
                "MimeType=x-scheme-handler/potnote;\n",
                encoding="utf-8",
            )
            return True
        # macOS URL scheme registration requires a signed app bundle Info.plist; use HTTP jump links instead.
        return False

    import winreg
    pythonw = get_pythonw()
    run_py = str(PROJECT_ROOT / "run.py")
    cmd = f'"{pythonw}" "{run_py}" --protocol "%1"'
    base = rf"Software\Classes\{SCHEME}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:VideoNotes Protocol")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
    return True


def unregister_potnote_protocol():
    if not sys.platform.startswith("win"):
        if sys.platform.startswith("linux"):
            import os
            apps = Path(os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")) / "applications"
            (apps / "videonotes-protocol.desktop").unlink(missing_ok=True)
        return True

    import winreg
    base = rf"Software\Classes\{SCHEME}"

    def delete_tree(subkey):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_ALL_ACCESS) as k:
                while True:
                    try:
                        child = winreg.EnumKey(k, 0)
                    except OSError:
                        break
                    delete_tree(subkey + "\\" + child)
        except OSError:
            pass
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
        except OSError:
            pass

    delete_tree(base)
    return True


def is_protocol_registered():
    if not sys.platform.startswith("win"):
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{SCHEME}\shell\open\command") as k:
            cmd, _ = winreg.QueryValueEx(k, None)
            return "run.py" in cmd
    except OSError:
        return False
