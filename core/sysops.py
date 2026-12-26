"""Cross-platform OS primitives: config dir, open path, process spawning, single instance, autostart."""
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def appdata_dir() -> Path:
    if IS_WIN:
        base = os.environ.get("APPDATA") or str(Path.home())
        p = Path(base) / "VideoNotes"
    elif IS_MAC:
        p = Path.home() / "Library" / "Application Support" / "VideoNotes"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        p = Path(base) / "VideoNotes"
    p.mkdir(parents=True, exist_ok=True)
    return p


def open_path(path):
    p = str(path)
    if IS_WIN:
        os.startfile(p)
    elif IS_MAC:
        subprocess.Popen(["open", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def get_python_gui_exe() -> str:
    exe = Path(sys.executable)
    if IS_WIN and exe.name.lower() == "python.exe":
        w = exe.with_name("pythonw.exe")
        if w.exists():
            return str(w)
    return str(exe)


def spawn_background_process(args, cwd=None):
    kwargs = {
        "cwd": str(cwd) if cwd else None,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if IS_WIN:
        kwargs["creationflags"] = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen([str(a) for a in args], **kwargs)


def acquire_single_instance():
    lock_name = "Local\\VideoNotesAppMutex_9F4A2" if IS_WIN else "videonotes"
    if IS_WIN:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        h = kernel32.CreateMutexW(None, True, lock_name)
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return h
    else:
        import fcntl
        lock_path = appdata_dir() / "instance.lock"
        fh = open(lock_path, "w")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            fh.close()
            return None


PLIST_NAME = "com.videonotes.app.plist"
AUTOSTART_DESKTOP = "videonotes.desktop"


def _launch_cmd(project_root):
    py = get_python_gui_exe()
    return [py, str(Path(project_root) / "run.py"), "--minimized"]


def is_autostart_enabled():
    if IS_WIN:
        import winreg
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run")
            winreg.QueryValueEx(k, "VideoNotes")
            winreg.CloseKey(k)
            return True
        except OSError:
            return False
    if IS_MAC:
        return (Path.home() / "Library" / "LaunchAgents" / PLIST_NAME).exists()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return (Path(base) / "autostart" / AUTOSTART_DESKTOP).exists()


def set_autostart(enabled, project_root):
    if IS_WIN:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Run"
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, key)
        try:
            if enabled:
                cmd = f'"{get_python_gui_exe()}" "{Path(project_root) / "run.py"}" --minimized'
                winreg.SetValueEx(k, "VideoNotes", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "VideoNotes")
                except OSError:
                    pass
        finally:
            winreg.CloseKey(k)
        return
    if IS_MAC:
        p = Path.home() / "Library" / "LaunchAgents" / PLIST_NAME
        if enabled:
            p.parent.mkdir(parents=True, exist_ok=True)
            plist = {
                "Label": "com.videonotes.app",
                "ProgramArguments": _launch_cmd(project_root),
                "RunAtLoad": True,
            }
            p.write_bytes(plistlib.dumps(plist))
        else:
            p.unlink(missing_ok=True)
        return
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    p = Path(base) / "autostart" / AUTOSTART_DESKTOP
    if enabled:
        p.parent.mkdir(parents=True, exist_ok=True)
        cmd_args = " ".join(f'"{a}"' for a in _launch_cmd(project_root))
        p.write_text(
            "[Desktop Entry]\nType=Application\nName=VideoNotes\n"
            f"Exec={cmd_args}\nX-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
    else:
        p.unlink(missing_ok=True)


def get_foreground_process_name():
    if IS_WIN:
        return _win_fg_process_name()
    if IS_MAC:
        try:
            r = subprocess.run(
                ["osascript", "-e", 'tell application "System Events" to get bundle identifier of first application process whose frontmost is true'],
                capture_output=True, text=True, timeout=2,
            )
            return (r.stdout or "").strip().lower()
        except Exception:
            return ""
    # Linux X11 via xdotool if installed
    if shutil.which("xdotool"):
        try:
            r = subprocess.run(["xdotool", "getactivewindow", "getwindowpid"], capture_output=True, text=True, timeout=1.5)
            pid = int((r.stdout or "0").strip() or "0")
            if pid:
                return Path(f"/proc/{pid}/comm").read_text().strip().lower()
        except Exception:
            pass
    return ""


def _win_fg_process_name():
    import ctypes
    import ctypes.wintypes as w
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = w.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    hproc = kernel32.OpenProcess(0x1000, False, pid.value)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = w.DWORD(512)
        kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size))
        return Path(buf.value).name.lower()
    finally:
        kernel32.CloseHandle(hproc)


BROWSER_IDENTIFIERS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "360chrome.exe", "360se.exe",
    "qqbrowser.exe", "vivaldi.exe", "opera.exe", "chromium.exe",
    "com.google.chrome", "com.microsoft.edgemac", "org.mozilla.firefox", "com.brave.browser",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "firefox", "brave", "microsoft-edge",
}


def open_extensions_page(settings_url=None):
    import webbrowser
    if IS_WIN:
        for exe in ("chrome.exe", "msedge.exe"):
            w = shutil.which(exe)
            if w:
                try:
                    subprocess.Popen([w, "chrome://extensions"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except Exception:
                    pass
        # Fallback via cmd start
        try:
            subprocess.Popen(["cmd", "/c", "start", "chrome", "chrome://extensions"])
            return True
        except Exception:
            pass
    elif IS_MAC:
        for app in ("Google Chrome", "Microsoft Edge"):
            try:
                subprocess.Popen(["open", "-a", app, "chrome://extensions"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except Exception:
                pass
    else:
        for cmd in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            w = shutil.which(cmd)
            if w:
                try:
                    subprocess.Popen([w, "chrome://extensions"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except Exception:
                    pass
    if settings_url:
        webbrowser.open(settings_url)
        return False
    return False
