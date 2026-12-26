"""Cross-platform hotkey manager factory and foreground process detection."""
import sys

from . import sysops
from .config import load_config

IS_WIN = sys.platform.startswith("win")
BROWSER_PROCESSES = sysops.BROWSER_IDENTIFIERS


def get_foreground_process_name():
    return sysops.get_foreground_process_name()


def _to_pynput_combo(spec):
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    out = []
    for p in parts:
        if p in ("ctrl", "control"):
            out.append("<ctrl>")
        elif p == "alt":
            out.append("<alt>")
        elif p == "shift":
            out.append("<shift>")
        elif p in ("win", "meta", "super", "cmd"):
            out.append("<cmd>")
        elif len(p) == 1:
            out.append(p)
        else:
            out.append(f"<{p}>")
    return "+".join(out)


class _PynputHotkeyManager:
    def __init__(self, on_trigger):
        self.on_trigger = on_trigger
        self.status = {}
        self._listener = None

    def start(self):
        self._start_listener()

    def _start_listener(self):
        self._stop_listener()
        try:
            from pynput import keyboard
        except ImportError:
            self.status = {
                k: {"spec": v, "ok": False, "error": "未安装 pynput：pip install pynput"}
                for k, v in load_config().get("hotkeys", {}).items()
            }
            return

        mapping = {}
        self.status = {}
        for action, spec in load_config().get("hotkeys", {}).items():
            if not spec:
                self.status[action] = {"spec": spec, "ok": False, "error": "未设置"}
                continue
            try:
                combo = _to_pynput_combo(spec)
                mapping[combo] = lambda a=action: self.on_trigger(a)
                self.status[action] = {"spec": spec, "ok": True, "error": ""}
            except Exception as e:
                self.status[action] = {"spec": spec, "ok": False, "error": str(e)}
        try:
            self._listener = keyboard.GlobalHotKeys(mapping)
            self._listener.daemon = True
            self._listener.start()
        except Exception as e:
            hint = "（macOS 需在 系统设置 > 隐私与安全性 > 辅助功能/输入监控 中授权终端或 Python）"
            for k in self.status:
                self.status[k]["ok"] = False
                self.status[k]["error"] = str(e) + hint

    def _stop_listener(self):
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def reload(self):
        self._start_listener()

    def stop(self):
        self._stop_listener()


def create_hotkey_manager(on_trigger):
    if IS_WIN:
        from .hotkeys import HotkeyManager
        return HotkeyManager(on_trigger)
    return _PynputHotkeyManager(on_trigger)
