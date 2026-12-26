import ctypes
import ctypes.wintypes as w
import threading
import webbrowser
from pathlib import Path

from PIL import Image, ImageDraw

from .config import APPDATA_DIR, load_config

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32

WM_APP = 0x8000
WM_TRAYICON = WM_APP + 20
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_RBUTTONUP = 0x0205
WM_LBUTTONUP = 0x0202
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010

MENU_SETTINGS = 1001
MENU_SEARCH = 1002
MENU_AI_CURRENT = 1003
MENU_AI_ALL = 1004
MENU_OPEN_DIR = 1005
MENU_QUIT = 1006


class GUID(ctypes.Structure):
    _fields_ = [("Data1", w.DWORD), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_uint8 * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
        ("uCallbackMessage", w.UINT), ("hIcon", w.HANDLE), ("szTip", w.WCHAR * 128),
        ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
        ("uTimeoutOrVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", GUID), ("hBalloonIcon", w.HANDLE),
    ]


def make_icon_file():
    APPDATA_DIR.mkdir(parents=True, exist_ok=True)
    p = APPDATA_DIR / "icon.ico"
    if not p.exists():
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(47, 111, 237, 255))
        d.polygon([(24, 17), (24, 47), (49, 32)], fill=(255, 255, 255, 255))
        img.save(p, format="ICO", sizes=[(64, 64), (32, 32), (16, 16)])
    return str(p)


class TrayIcon:
    def __init__(self, callbacks):
        self.cb = callbacks
        self.hwnd = None
        self.hicon = None
        self.thread = None
        self.ready = threading.Event()

    def start(self):
        self.thread = threading.Thread(target=self._run, name="TrayThread", daemon=True)
        self.thread.start()
        self.ready.wait(timeout=5)

    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        user32.LoadImageW.argtypes = [w.HANDLE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
        user32.LoadImageW.restype = w.HANDLE
        shell32.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = w.BOOL

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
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
            if msg == WM_TRAYICON:
                ev = int(lparam) & 0xFFFF
                if ev == WM_RBUTTONUP or ev == WM_CONTEXTMENU:
                    self._popup_menu(hwnd)
                elif ev == WM_LBUTTONUP:
                    self._open_settings()
                return 0
            if msg == WM_COMMAND:
                cid = int(wparam) & 0xFFFF
                if cid == MENU_SETTINGS:
                    self._open_settings()
                elif cid == MENU_SEARCH:
                    self._open_search()
                elif cid == MENU_AI_CURRENT:
                    threading.Thread(target=self._safe_cb, args=("ai_current",), daemon=True).start()
                elif cid == MENU_AI_ALL:
                    threading.Thread(target=self._safe_cb, args=("ai_all",), daemon=True).start()
                elif cid == MENU_OPEN_DIR:
                    self._open_dir()
                elif cid == MENU_QUIT:
                    self._safe_cb("quit")
                    user32.PostQuitMessage(0)
                return 0
            if msg == WM_DESTROY:
                self._remove_icon()
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        # Fix TrackPopupMenu flags in closure (avoid TPM_NONOTIFY 0x80 blocking commands)
        self._show_menu_fn = lambda hwnd: self._popup_menu(hwnd)

        self._wnd_proc_ref = WNDPROC(wnd_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wnd_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = "VideoNotesTrayWindow"
        user32.RegisterClassW(ctypes.byref(wc))
        hwnd = user32.CreateWindowExW(0, "VideoNotesTrayWindow", "VideoNotes Tray", 0, 0, 0, 0, 0, None, None, hinst, None)
        self.hwnd = hwnd
        self._add_icon()
        self.ready.set()

        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), hwnd, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._remove_icon()

    def _popup_menu(self, hwnd):
        user32.CreatePopupMenu.restype = w.HANDLE
        user32.AppendMenuW.argtypes = [w.HANDLE, w.UINT, w.UINT_PTR, w.LPCWSTR]
        user32.TrackPopupMenu.argtypes = [w.HANDLE, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, ctypes.c_void_p]
        menu = user32.CreatePopupMenu()
        items = [
            (MENU_SETTINGS, "设置与快捷键…"),
            (MENU_SEARCH, "笔记搜索与速查…"),
            (None, None),
            (MENU_AI_CURRENT, "AI 解答当前视频的所有疑问"),
            (MENU_AI_ALL, "AI 解答全部未解决疑问"),
            (None, None),
            (MENU_OPEN_DIR, "打开笔记保存目录"),
            (MENU_QUIT, "退出 VideoNotes"),
        ]
        for mid, label in items:
            if mid is None:
                user32.AppendMenuW(menu, 0x00000800, 0, None)
            else:
                user32.AppendMenuW(menu, 0, mid, label)
        pt = w.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        user32.TrackPopupMenu(menu, 0x0002, pt.x, pt.y, 0, hwnd, None)
        user32.PostMessageW(hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)

    def _add_icon(self):
        self.hicon = user32.LoadImageW(None, make_icon_file(), IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self.hicon
        nid.szTip = "VideoNotes 视频笔记"
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

    def _remove_icon(self):
        if self.hwnd:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.hwnd
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    def _safe_cb(self, key):
        fn = self.cb.get(key)
        if fn:
            try:
                fn()
            except Exception as e:
                print("tray callback error:", e)

    def _open_settings(self):
        port = int(load_config().get("port", 8765))
        webbrowser.open(f"http://127.0.0.1:{port}/settings")

    def _open_search(self):
        port = int(load_config().get("port", 8765))
        webbrowser.open(f"http://127.0.0.1:{port}/settings#search")

    def _open_dir(self):
        nd = (load_config().get("notes_dir") or "").strip()
        if nd:
            Path(nd).mkdir(parents=True, exist_ok=True)
            import os
            os.startfile(nd)
