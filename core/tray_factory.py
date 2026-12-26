"""Cross-platform tray factory: native Win32 tray on Windows, pystray on macOS/Linux."""
import os
import sys
import threading
import webbrowser
from pathlib import Path

from .config import load_config
from .icon_util import make_icon_image


def create_tray(callbacks):
    if sys.platform.startswith("win"):
        from .tray import TrayIcon
        return TrayIcon(callbacks)
    return _PystrayTray(callbacks)


class _PystrayTray:
    def __init__(self, callbacks):
        self.cb = callbacks
        self.icon = None
        self.thread = None

    def start(self):
        try:
            import pystray
        except ImportError:
            raise RuntimeError("macOS/Linux 托盘需要 pystray：请执行 pip install pystray pynput")

        def open_settings(icon=None, item=None):
            port = int(load_config().get("port", 8765))
            webbrowser.open(f"http://127.0.0.1:{port}/settings")

        def open_search(icon=None, item=None):
            port = int(load_config().get("port", 8765))
            webbrowser.open(f"http://127.0.0.1:{port}/settings#search")

        def open_dir(icon=None, item=None):
            from . import sysops
            nd = (load_config().get("notes_dir") or "").strip()
            if nd:
                Path(nd).mkdir(parents=True, exist_ok=True)
                sysops.open_path(nd)

        def ai_cur(icon=None, item=None):
            self.cb.get("ai_current", lambda: None)()

        def ai_all(icon=None, item=None):
            self.cb.get("ai_all", lambda: None)()

        def quit_app(icon=None, item=None):
            try:
                icon.stop()
            except Exception:
                pass
            self.cb.get("quit", lambda: None)()

        menu = pystray.Menu(
            pystray.MenuItem("设置与快捷键…", open_settings),
            pystray.MenuItem("笔记搜索与速查…", open_search),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("AI 解答当前视频的所有疑问", ai_cur),
            pystray.MenuItem("AI 解答全部未解决疑问", ai_all),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开笔记保存目录", open_dir),
            pystray.MenuItem("退出 VideoNotes", quit_app),
        )
        self.icon = pystray.Icon("VideoNotes", make_icon_image(), "VideoNotes 视频笔记", menu)
        self.thread = threading.Thread(target=self.icon.run, name="PystrayThread", daemon=True)
        self.thread.start()
