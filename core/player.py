"""Unified local player facade. Default on Windows: PotPlayer; on macOS/Linux: MPV."""
import sys

from .config import load_config

IS_WIN = sys.platform.startswith("win")


def backend_name(cfg=None):
    cfg = cfg or load_config()
    b = (cfg.get("local_player") or "auto").strip().lower()
    if b == "potplayer":
        return "potplayer" if IS_WIN else "mpv"
    if b == "mpv":
        return "mpv"

    # auto: prefer whichever supported player is currently running/controllable
    if IS_WIN:
        try:
            from . import potplayer
            if potplayer.find_hwnd():
                return "potplayer"
        except Exception:
            pass
    try:
        from . import mpv_player
        if mpv_player.is_running():
            return "mpv"
    except Exception:
        pass
    if IS_WIN:
        if find_potplayer_exe_installed(cfg):
            return "potplayer"
        from .mpv_player import find_mpv_exe
        if find_mpv_exe():
            return "mpv"
    return "potplayer" if IS_WIN else "mpv"


def find_potplayer_exe_installed(cfg=None):
    from .config import find_potplayer_exe
    return bool(find_potplayer_exe(cfg))


def backend_label(cfg=None):
    return "PotPlayer" if backend_name(cfg) == "potplayer" else "MPV"


def player_process_names():
    return ("potplayermini64.exe", "potplayer.exe") if backend_name() == "potplayer" else ("mpv.exe", "mpv")


def player_exe_path():
    if backend_name() == "potplayer":
        from .config import find_potplayer_exe
        return find_potplayer_exe()
    from .mpv_player import find_mpv_exe
    return find_mpv_exe()


def _mod():
    if backend_name() == "mpv":
        from . import mpv_player
        return mpv_player
    from . import potplayer
    return potplayer


def find_hwnd():
    m = _mod()
    return m.find_hwnd()


def is_running():
    m = _mod()
    return m.is_running()


def get_path():
    return _mod().get_path()


def get_time_str():
    return _mod().get_time_str()


def get_time_sec():
    return _mod().get_time_sec()


def is_playing(hwnd=None):
    return _mod().is_playing(hwnd)


def toggle_play_pause(hwnd=None):
    return _mod().toggle_play_pause(hwnd)


def capture_frame_image(hwnd=None):
    return _mod().capture_frame_image(hwnd)


def snapshot_current(hwnd=None, pause=False):
    return _mod().snapshot_current(hwnd, pause=pause)


def reseek_and_snapshot(t):
    return _mod().reseek_and_snapshot(t)


def jump_to_seconds(abs_video_path, t, pause_after=False):
    return _mod().jump_to_seconds(abs_video_path, t, pause_after=pause_after)


from .local_common import image_to_jpeg_bytes, resolve_local_path, cache_local_abs_path  # noqa: E402
