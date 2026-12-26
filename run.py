import argparse
import ctypes
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlparse, parse_qs

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from core import player as potplayer
from core import sysops
from core.config import load_config, update_config, APPDATA_DIR
from core.hotkeys_factory import create_hotkey_manager, get_foreground_process_name, BROWSER_PROCESSES
from core.popup_ui import PopupManager
from core.protocol import register_potnote_protocol, unregister_potnote_protocol
from core.services import Services
from core.tray_factory import create_tray
from server import start_http_server

SINGLE_MUTEX_NAME = r"Local\VideoNotesAppMutex_9F4A2"
ERROR_ALREADY_EXISTS = 183


def acquire_single_instance_mutex():
    return sysops.acquire_single_instance()


DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def handle_protocol_url(url_str):
    u = urlparse(url_str)
    qs = parse_qs(u.query)
    port = int(load_config().get("port", 8765))
    # Prefer routing through running local service
    from urllib.parse import quote
    params = "&".join(f"{quote(k, safe='')}={quote(v[0], safe='')}" for k, v in qs.items())
    try:
        req = DIRECT_OPENER.open(f"http://127.0.0.1:{port}/jump?{params}", timeout=3)
        req.read()
        return 0
    except Exception:
        # Fallback: perform PotPlayer jump directly
        if u.path.strip("/") in ("jump", "") or u.netloc == "jump":
            rel = qs.get("rel", [""])[0]
            vid_id = qs.get("id", [""])[0]
            t = float(qs.get("t", ["0"])[0] or 0)
            abs_path = potplayer.resolve_local_path(rel, vid_id)
            if abs_path:
                potplayer.jump_to_seconds(abs_path, t)
    return 0


class VideoNotesApp:
    def __init__(self):
        self.services = Services()
        self.popup_mgr = PopupManager()
        self.hotkey_mgr = create_hotkey_manager(self.on_hotkey)
        self.services.hotkey_mgr = self.hotkey_mgr
        self.services.on_config_saved = self.on_config_saved
        self.services.on_shutdown = self.quit
        self.tray = create_tray({
            "ai_current": self.tray_ai_current,
            "ai_all": self.tray_ai_all,
            "quit": self.quit,
        })
        self.httpd = None
        self.port = 8765
        self.quitting = False

    def start(self):
        cfg = load_config()
        self.httpd, self.port = start_http_server(self.services, preferred_port=int(cfg.get("port", 8765)))
        if self.port != int(cfg.get("port", 8765)):
            update_config({"port": self.port})
            cfg = load_config()
        print(f"[VideoNotes] 本地服务已启动：http://127.0.0.1:{self.port}")

        self.hotkey_mgr.start()
        self.tray.start()

        if not (cfg.get("notes_dir") or "").strip():
            webbrowser.open(f"http://127.0.0.1:{self.port}/settings")

    def on_config_saved(self):
        self.hotkey_mgr.reload()

    def on_hotkey(self, action):
        if self.quitting:
            return
        if self.popup_mgr.is_popup_open():
            return
        cfg = load_config()
        fg = get_foreground_process_name()

        # Route to browser extension if browser is in foreground
        if fg in BROWSER_PROCESSES:
            if self.services.events.ext_connected():
                self.services.events.push(action)
            else:
                self.popup_mgr.show_toast("浏览器扩展未连接：请先加载扩展并刷新视频页面", ok=False)
            return

        # Route to PotPlayer if PotPlayer running and foreground (or hwnd foreground is PotPlayer64)
        hwnd = potplayer.find_hwnd()
        if not hwnd:
            return
        if fg in potplayer.player_process_names():
            if action == "screenshot":
                threading.Thread(target=self._do_potplayer_screenshot, daemon=True).start()
            elif action in ("note", "question"):
                threading.Thread(target=self._do_potplayer_popup, args=(action == "question",), daemon=True).start()
            elif action == "panel":
                webbrowser.open(f"http://127.0.0.1:{self.port}/settings#search")

    def _do_potplayer_screenshot(self):
        try:
            snap = potplayer.snapshot_current(pause=False)
            self.services.capture_local_screenshot(snap)
            from core.popup_ui import fmt_clock
            self.popup_mgr.show_toast(f"已存截图 {fmt_clock(snap['time_sec'])}")
        except Exception as e:
            print("screenshot error:", e)
            self.popup_mgr.show_toast(f"截图失败：{str(e)[:40]}", ok=False)

    def _do_potplayer_popup(self, is_question):
        try:
            cfg = load_config()
            snap = potplayer.snapshot_current(pause=bool(cfg.get("pause_on_popup", True)))
            if not snap.get("path"):
                self.popup_mgr.show_toast("PotPlayer 未打开视频或无法读取路径", ok=False)
                return
            self.popup_mgr.show_potplayer_note_popup(snap, is_question=is_question)
        except Exception as e:
            print("popup error:", e)
            self.popup_mgr.show_toast(f"打开浮框失败：{str(e)[:40]}", ok=False)

    def tray_ai_current(self):
        path = potplayer.get_path() if potplayer.is_running() else None
        nk = None
        if path:
            rel = self.services.rel_for_local_path(path)
            from core.markdown_store import note_key_for
            nk = note_key_for("local", rel)
        tid, total = self.services.ai.start_batch(nk)
        self.popup_mgr.show_toast(f"已开始批量 AI 解答（{total} 个疑问）", ok=True)
        if total == 0:
            self.popup_mgr.show_toast("当前视频没有待解答的疑问", ok=True)

    def tray_ai_all(self):
        tid, total = self.services.ai.start_batch(None)
        self.popup_mgr.show_toast(f"已开始批量 AI 解答（共 {total} 个疑问）", ok=True)

    def quit(self):
        if self.quitting:
            return
        self.quitting = True

        def _shutdown():
            time.sleep(0.2)
            try:
                self.hotkey_mgr.stop()
            except Exception:
                pass
            try:
                self.popup_mgr.stop()
            except Exception:
                pass
            try:
                if self.httpd:
                    self.httpd.shutdown()
            except Exception:
                pass
            time.sleep(0.5)
            os._exit(0)

        threading.Thread(target=_shutdown, daemon=True).start()


def setup_runtime_logging():
    import io
    APPDATA_DIR.mkdir(parents=True, exist_ok=True)
    is_pythonw = "pythonw" in Path(sys.executable).name.lower()
    if is_pythonw or sys.stdout is None or not getattr(sys.stdout, "writable", lambda: True)():
        log_path = APPDATA_DIR / "video_notes.log"
        f = open(log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = f
        sys.stderr = f
    import traceback
    def _excepthook(exc_type, exc, tb):
        try:
            sys.stderr.write("\nUNCAUGHT: " + "".join(traceback.format_exception(exc_type, exc, tb)) + "\n")
        except Exception:
            pass
    sys.excepthook = _excepthook
    threading.excepthook_orig = threading.excepthook

    def _thook(args):
        try:
            sys.stderr.write(f"\nTHREAD {args.thread.name} ERROR: {args.exc_type.__name__}: {args.exc_value}\n")
            sys.stderr.write("".join(traceback.format_tb(args.exc_traceback)) + "\n")
        except Exception:
            pass
    threading.excepthook = _thook



def run_server_only(port_override=None):
    import json
    services = Services()
    services.server_only = True
    cfg = load_config()
    preferred = int(port_override or cfg.get("port", 8765))
    httpd, port = start_http_server(services, preferred_port=preferred)
    if port != int(cfg.get("port", 8765)):
        update_config({"port": port})
    try:
        (APPDATA_DIR / "runtime.json").write_text(
            json.dumps({"port": port, "pid": os.getpid(), "time": time.time()}),
            encoding="utf-8",
        )
    except Exception:
        pass

    def _shutdown():
        os._exit(0)

    services.on_shutdown = lambda: threading.Timer(0.3, _shutdown).start()
    print(f"[VideoNotes] server-only backend listening on 127.0.0.1:{port}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        _shutdown()


def main():
    setup_runtime_logging()
    parser = argparse.ArgumentParser(description="VideoNotes 本地视频笔记工具")
    parser.add_argument("--protocol", help="处理 potnote:// 协议链接")
    parser.add_argument("--minimized", action="store_true", help="后台静默启动（托盘模式）")
    parser.add_argument("--server-only", action="store_true", help="无界面服务模式（由 Electron 托管）")
    parser.add_argument("--port", type=int, default=None, help="指定本地服务监听端口（默认读配置）")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if args.protocol:
        sys.exit(handle_protocol_url(args.protocol))

    mutex = acquire_single_instance_mutex()
    if not mutex:
        # Already running: just open settings page
        port = int(load_config().get("port", 8765))
        try:
            DIRECT_OPENER.open(f"http://127.0.0.1:{port}/api/health", timeout=2).read()
            webbrowser.open(f"http://127.0.0.1:{port}/settings")
        except Exception:
            pass
        sys.exit(0)

    if args.server_only:
        run_server_only(args.port)
        return

    app = VideoNotesApp()
    app.start()
    try:
        app.popup_mgr.run()
    except KeyboardInterrupt:
        app.quit()
        time.sleep(1)


if __name__ == "__main__":
    main()
