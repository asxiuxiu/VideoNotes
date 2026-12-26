import ctypes
import ctypes.wintypes as w
import io
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageGrab

from .config import find_potplayer_exe, load_config, load_state, save_state

WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
SMTO_ABORTIFHUNG = 0x0002

CMD_PLAY_PAUSE = 10014
CMD_NEXT_FRAME = 10241
CMD_PREV_FRAME = 10242
CMD_COPY_SOURCE_FRAME = 10223
CMD_COPY_CUR_TIME = 10924
CMD_COPY_TOTAL_TIME = 10925
CMD_COPY_NAME = 10926
CMD_COPY_PATH = 10928

CF_UNICODETEXT = 13

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.OpenClipboard.argtypes = [w.HWND]
user32.OpenClipboard.restype = w.BOOL
user32.CloseClipboard.argtypes = []
user32.EmptyClipboard.argtypes = []
user32.GetClipboardData.argtypes = [w.UINT]
user32.GetClipboardData.restype = w.HANDLE
user32.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
user32.IsWindow.argtypes = [w.HWND]
user32.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
user32.FindWindowW.restype = w.HWND
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.PostMessageW.restype = w.BOOL
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.GetForegroundWindow.restype = w.HWND
kernel32.GlobalLock.argtypes = [w.HANDLE]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [w.HANDLE]
kernel32.GlobalUnlock.restype = w.BOOL


def _open_clipboard():
    for _ in range(15):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def clear_clipboard():
    if _open_clipboard():
        user32.EmptyClipboard()
        user32.CloseClipboard()


def read_clipboard_text():
    if not _open_clipboard():
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def find_hwnd():
    hwnd = user32.FindWindowW("PotPlayer64", None)
    if hwnd and user32.IsWindow(hwnd):
        return hwnd
    hwnd = user32.FindWindowW("PotPlayer", None)
    if hwnd and user32.IsWindow(hwnd):
        return hwnd
    return None


def is_running():
    return find_hwnd() is not None


def send_cmd(hwnd, cmd, timeout_ms=2000):
    res = ctypes.c_size_t(0)
    ok = user32.SendMessageTimeoutW(hwnd, WM_COMMAND, cmd, 0, SMTO_ABORTIFHUNG, timeout_ms, ctypes.byref(res))
    return bool(ok)


def get_path(hwnd=None):
    hwnd = hwnd or find_hwnd()
    if not hwnd:
        return None
    clear_clipboard()
    send_cmd(hwnd, CMD_COPY_PATH)
    for _ in range(15):
        time.sleep(0.05)
        txt = read_clipboard_text()
        if txt and txt.strip():
            return txt.strip()
    return None


def get_time_str(hwnd=None):
    hwnd = hwnd or find_hwnd()
    if not hwnd:
        return None
    clear_clipboard()
    send_cmd(hwnd, CMD_COPY_CUR_TIME)
    for _ in range(15):
        time.sleep(0.05)
        txt = read_clipboard_text()
        if txt and txt.strip():
            return txt.strip()
    return None


def parse_time_sec(s):
    if not s:
        return 0.0
    s = s.strip().split()[0]
    frac = 0.0
    for sep in (".", ","):
        if sep in s:
            s, f = s.split(sep, 1)
            frac = float("0." + f)
            break
    parts = s.split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return 0.0
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2] + frac
    if len(nums) == 2:
        return nums[0] * 60 + nums[1] + frac
    return float(nums[0]) + frac


def get_time_sec(hwnd=None):
    return parse_time_sec(get_time_str(hwnd))


def capture_frame_image(hwnd=None):
    hwnd = hwnd or find_hwnd()
    if not hwnd:
        return None
    clear_clipboard()
    send_cmd(hwnd, CMD_COPY_SOURCE_FRAME)
    for _ in range(10):
        time.sleep(0.07)
        try:
            img = ImageGrab.grabclipboard()
        except Exception:
            img = None
        if isinstance(img, Image.Image):
            return img.convert("RGB")
    return None


def image_to_jpeg_bytes(img, quality=92):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def is_playing(hwnd=None, frame_a=None):
    hwnd = hwnd or find_hwnd()
    if not hwnd:
        return False
    a = frame_a or capture_frame_image(hwnd)
    if a is None:
        return False
    time.sleep(0.16)
    b = capture_frame_image(hwnd)
    if b is None:
        return False
    sa = a.convert("L").resize((160, 90)).tobytes()
    sb = b.convert("L").resize((160, 90)).tobytes()
    return sa != sb


def toggle_play_pause(hwnd=None):
    hwnd = hwnd or find_hwnd()
    if hwnd:
        return send_cmd(hwnd, CMD_PLAY_PAUSE)
    return False


def set_paused(hwnd, pause_target=True):
    if not hwnd:
        return False
    cur_playing = is_playing(hwnd)
    if cur_playing == pause_target:
        time.sleep(0.12)
        return True
    return toggle_play_pause(hwnd)


def jump_to_seconds(abs_video_path, t, pause_after=False):
    cfg = load_config()
    exe = find_potplayer_exe(cfg)
    if not exe:
        raise RuntimeError("未找到 PotPlayerMini64.exe，请在设置页填写 PotPlayer 路径。")
    t = max(0.0, float(t or 0))
    hwnd = find_hwnd()
    if hwnd:
        cmd = [exe, str(abs_video_path), "/current", f"/seek={t:.3f}"]
    else:
        cmd = [exe, str(abs_video_path), f"/seek={t:.3f}"]
    subprocess.Popen(cmd, creationflags=0x00000008)
    # Ensure deterministic play/pause state after seek regardless of last remembered state
    deadline = time.time() + 8.0
    while time.time() < deadline:
        time.sleep(0.4)
        h = find_hwnd()
        if h:
            time.sleep(0.6)
            set_paused(h, pause_after)
            return True
    return False


def snapshot_current(hwnd=None, pause=False):
    hwnd = hwnd or find_hwnd()
    if not hwnd:
        raise RuntimeError("PotPlayer 当前没有在运行")
    was_playing = False
    if pause:
        was_playing = is_playing(hwnd)
        if was_playing:
            toggle_play_pause(hwnd)
            time.sleep(0.2)
    img = capture_frame_image(hwnd)
    t_str = get_time_str(hwnd)
    t_sec = parse_time_sec(t_str)
    path = get_path(hwnd)
    return {
        "hwnd": hwnd, "path": path, "time_str": t_str, "time_sec": t_sec,
        "image": img, "was_playing": was_playing,
    }


def reseek_and_snapshot(t):
    hwnd = find_hwnd()
    if not hwnd:
        raise RuntimeError("PotPlayer 未在运行")
    path = get_path(hwnd)
    if not path:
        raise RuntimeError("无法读取当前视频路径")
    exe = find_potplayer_exe()
    subprocess.Popen([exe, path, "/current", f"/seek={max(0.0, float(t)):.3f}"], creationflags=0x00000008)
    time.sleep(0.8)
    h = find_hwnd() or hwnd
    set_paused(h, True)
    time.sleep(0.15)
    return snapshot_current(h, pause=False)


def resolve_local_path(rel, vid_id=None):
    cfg = load_config()
    candidates = []
    if rel:
        rel_norm = rel.replace("\\", "/")
        root = (cfg.get("video_root") or "").strip()
        if root:
            p1 = Path(root) / rel_norm
            candidates.append(p1)
            # If rel was stored as absolute-like or nested
        p_abs = Path(rel)
        if p_abs.is_absolute() and p_abs.is_file():
            candidates.append(p_abs)
        for p in candidates:
            if p.is_file():
                return str(p.resolve())

        # Fallback: check local cache on this machine
        state = load_state()
        cached = state.get("local_paths", {}).get(vid_id) if vid_id else None
        if cached and Path(cached).is_file():
            return str(Path(cached))

        # Fallback: search by basename inside video_root
        root = (cfg.get("video_root") or "").strip()
        base = Path(rel).name
        if root and base and Path(root).is_dir():
            found = []
            try:
                for i, p in enumerate(Path(root).rglob(base)):
                    if p.is_file():
                        found.append(p)
                    if i > 5000:
                        break
            except OSError:
                pass
            if len(found) == 1:
                resolved = str(found[0].resolve())
                if vid_id:
                    state.setdefault("local_paths", {})[vid_id] = resolved
                    save_state(state)
                return resolved
    return None


def cache_local_abs_path(vid_id, abs_path):
    state = load_state()
    state.setdefault("local_paths", {})[vid_id] = str(abs_path)
    save_state(state)
