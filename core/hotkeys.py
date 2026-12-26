import ctypes
import ctypes.wintypes as w
import threading
from pathlib import Path

from .config import load_config

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.RegisterHotKey.argtypes = [w.HWND, ctypes.c_int, w.UINT, w.UINT]
user32.RegisterHotKey.restype = w.BOOL
user32.UnregisterHotKey.argtypes = [w.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = w.BOOL
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.PostMessageW.restype = w.BOOL
user32.GetMessageW.argtypes = [ctypes.c_void_p, w.HWND, w.UINT, w.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.DestroyWindow.argtypes = [w.HWND]
user32.GetForegroundWindow.restype = w.HWND

WM_HOTKEY = 0x0312
WM_DESTROY = 0x0002
WM_APP = 0x8000
WM_RELOAD_HOTKEYS = WM_APP + 1
PM_NOREMOVE = 0x0000

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_MAP = {
    "space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
}
for i in range(1, 25):
    VK_MAP[f"f{i}"] = 0x70 + (i - 1)

BROWSER_PROCESSES = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "360chrome.exe", "360se.exe",
    "qqbrowser.exe", "vivaldi.exe", "opera.exe", "chromium.exe", "arc.exe", "arcBrowser.exe".lower(),
}


def parse_hotkey(spec):
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = None
    for p in parts:
        if p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p == "alt":
            mods |= MOD_ALT
        elif p == "shift":
            mods |= MOD_SHIFT
        elif p in ("win", "meta", "super"):
            mods |= MOD_WIN
        elif len(p) == 1 and p.isalpha():
            vk = ord(p.upper())
        elif len(p) == 1 and p.isdigit():
            vk = ord(p)
        elif p in VK_MAP:
            vk = VK_MAP[p]
        else:
            raise ValueError(f"无法识别的按键：{p}")
    if vk is None:
        raise ValueError(f"缺少主按键：{spec}")
    return mods, vk


def get_foreground_process_name():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = w.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = w.DWORD(512)
        kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        kernel32.QueryFullProcessImageNameW.restype = w.BOOL
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name.lower()
    finally:
        kernel32.CloseHandle(hproc)
    return ""


class HotkeyManager:
    def __init__(self, on_trigger):
        self.on_trigger = on_trigger
        self.thread_id = None
        self.hwnd = None
        self.ready = threading.Event()
        self.thread = None
        self.registered = {}
        self.status = {}
        self._hotkey_actions = {}
        self._stop = False

    def start(self):
        self.thread = threading.Thread(target=self._run, name="HotkeyThread", daemon=True)
        self.thread.start()
        self.ready.wait(timeout=5)

    def _run(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        hinst = kernel32.GetModuleHandleW(None)

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.RegisterClassW.argtypes = [ctypes.c_void_p]
        user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, ctypes.c_void_p, w.HANDLE, ctypes.c_void_p]
        user32.CreateWindowExW.restype = w.HWND

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", w.HANDLE), ("hIcon", w.HANDLE),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR),
                ("lpszClassName", w.LPCWSTR),
            ]

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_HOTKEY:
                hid = int(wparam)
                action = self._hotkey_actions.get(hid)
                if action:
                    try:
                        self.on_trigger(action)
                    except Exception:
                        pass
                return 0
            if msg == WM_RELOAD_HOTKEYS:
                self._register_all()
                return 0
            if msg == WM_DESTROY:
                self._unregister_all()
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wnd_proc_ref = WNDPROC(wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wnd_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = "VideoNotesHotkeyWindow"
        user32.RegisterClassW(ctypes.byref(wc))
        hwnd = user32.CreateWindowExW(0, "VideoNotesHotkeyWindow", "VideoNotes Hotkeys", 0, 0, 0, 0, 0, None, None, hinst, None)
        self.hwnd = hwnd
        self._register_all()
        self.ready.set()

        msg = w.MSG()
        while not self._stop and user32.GetMessageW(ctypes.byref(msg), hwnd, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._unregister_all()

    def _unregister_all(self):
        for hid in list(self.registered.keys()):
            user32.UnregisterHotKey(self.hwnd, hid)
        self.registered = {}
        self._hotkey_actions = {}

    def _register_all(self):
        self._unregister_all()
        cfg = load_config().get("hotkeys", {})
        self.status = {}
        idx = 0
        for action, spec in cfg.items():
            if not spec:
                self.status[action] = {"spec": spec, "ok": False, "error": "已清空（未启用）"}
                continue
            try:
                mods, vk = parse_hotkey(spec)
            except ValueError as e:
                self.status[action] = {"spec": spec, "ok": False, "error": str(e)}
                continue
            hid = 100 + idx
            idx += 1
            ok = bool(user32.RegisterHotKey(self.hwnd, hid, mods, vk))
            self.status[action] = {
                "spec": spec, "ok": ok,
                "error": "" if ok else "系统注册失败：快捷键可能被其他软件占用，请换一组按键",
            }
            if ok:
                self.registered[hid] = action
                self._hotkey_actions[hid] = action

    def reload(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_RELOAD_HOTKEYS, 0, 0)

    def stop(self):
        self._stop = True
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
