"""Cross-platform MPV player control via official JSON IPC (named pipe on Windows, Unix socket on macOS/Linux)."""
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image

from . import sysops
from .config import load_config


def find_mpv_exe():
    cfg = load_config()
    custom = (cfg.get("mpv_path") or "").strip()
    if custom and Path(custom).is_file():
        return custom
    w = shutil.which("mpv")
    if w:
        return w
    for p in (
        r"C:\Program Files\MPV Player\mpv.exe",
        r"C:\Program Files\mpv\mpv.exe",
        str(Path(os.environ.get("LOCALAPPDATA") or "") / "Programs" / "mpv" / "mpv.exe") if os.environ.get("LOCALAPPDATA") else "",
        r"D:\mpv\mpv.exe",
        "/usr/local/bin/mpv",
        "/opt/homebrew/bin/mpv",
        "/usr/bin/mpv",
    ):
        if p and Path(p).is_file():
            return p
    return ""


def _ipc_address():
    if sysops.IS_WIN:
        return r"\\.\pipe\mpv-videonotes-ipc"
    return str(Path(tempfile.gettempdir()) / "mpv-videonotes-ipc.sock")


def _open_transport(timeout=1.0):
    addr = _ipc_address()
    if sysops.IS_WIN:
        fd = os.open(addr, os.O_RDWR | os.O_BINARY)
        return _FdStream(fd)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(addr)
    return _SocketStream(s)


class _SocketStream:
    def __init__(self, s):
        self.s = s
        self.buf = b""

    def write(self, data):
        self.s.sendall(data)

    def readline(self):
        while b"\n" not in self.buf:
            chunk = self.s.recv(65536)
            if not chunk:
                break
            self.buf += chunk
        if b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            return line
        out = self.buf
        self.buf = b""
        return out

    def close(self):
        self.s.close()


class _FdStream:
    def __init__(self, fd):
        self.fd = fd
        self.buf = b""

    def write(self, data):
        os.write(self.fd, data)

    def readline(self):
        while b"\n" not in self.buf:
            chunk = os.read(self.fd, 65536)
            if not chunk:
                break
            self.buf += chunk
        if b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            return line
        out = self.buf
        self.buf = b""
        return out

    def close(self):
        os.close(self.fd)


def _call(commands, timeout=2.0):
    """Send one or more MPV commands. Returns list of response dicts in order."""
    stream = _open_transport(timeout)
    try:
        results = []
        for idx, cmd_args in enumerate(commands, start=1):
            req_id = int(time.time() * 1000) % 1000000 * 10 + idx
            payload = json.dumps({"command": cmd_args, "request_id": req_id}).encode("utf-8") + b"\n"
            stream.write(payload)
            deadline = time.time() + timeout
            while time.time() < deadline:
                line = stream.readline()
                if not line:
                    raise RuntimeError("MPV IPC 连接已关闭")
                try:
                    obj = json.loads(line.decode("utf-8"))
                except ValueError:
                    continue
                if obj.get("request_id") == req_id:
                    results.append(obj)
                    break
        return results
    finally:
        stream.close()


def _prop(name, default=None):
    try:
        r = _call([["get_property", name]], timeout=1.5)[0]
        if r.get("error") == "success":
            return r.get("data", default)
    except Exception:
        pass
    return default


_CHECK_CACHE = {"ts": 0.0, "val": False}


def is_running():
    now = time.time()
    if now - _CHECK_CACHE["ts"] < 2.0:
        return _CHECK_CACHE["val"]
    try:
        v = _prop("mpv-version", None)
        val = v is not None
    except Exception:
        val = False
    _CHECK_CACHE["ts"] = now
    _CHECK_CACHE["val"] = val
    return val


def mpv_config_file() -> Path:
    if sysops.IS_WIN:
        base = Path(os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
    return base / "mpv" / "mpv.conf"


def enable_ipc_in_mpv_conf():
    """Add input-ipc-server option to user's mpv.conf so manually opened MPV also accepts control."""
    conf = mpv_config_file()
    conf.parent.mkdir(parents=True, exist_ok=True)
    existing = conf.read_text(encoding="utf-8", errors="ignore") if conf.exists() else ""
    addr = _ipc_address()
    lines = existing.splitlines()
    replaced = False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("input-ipc-server=") and not s.startswith("#"):
            lines[i] = f"input-ipc-server={addr}"
            replaced = True
            break
    if not replaced:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("# Added by VideoNotes for pause/screenshot integration")
        lines.append(f"input-ipc-server={addr}")
    conf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(conf)


def launch_with_ipc(video_path=None):
    exe = find_mpv_exe()
    if not exe:
        raise RuntimeError("未找到 mpv 可执行文件，请先安装 MPV 或在设置里填写 MPV 路径。")
    if not sysops.IS_WIN:
        Path(_ipc_address()).unlink(missing_ok=True)
    cmd = [exe, f"--input-ipc-server={_ipc_address()}", "--force-window=yes"]
    if video_path:
        cmd.append(str(video_path))
    else:
        cmd.append("--idle=yes")
    sysops.spawn_background_process(cmd)
    for _ in range(30):
        time.sleep(0.2)
        _CHECK_CACHE["ts"] = 0.0
        if is_running():
            return True
    return False


def find_hwnd():
    # Facade compatibility: truthy indicator when MPV IPC is alive
    return "mpv-ipc" if is_running() else None


def get_path():
    p = _prop("path", None)
    return p if isinstance(p, str) and p else None


def get_time_sec():
    v = _prop("time-pos", 0.0)
    try:
        return max(0.0, float(v or 0.0))
    except Exception:
        return 0.0


def get_time_str():
    t = int(round(get_time_sec()))
    return f"{t // 60:02d}:{t % 60:02d}"


def is_playing(hwnd=None):
    paused = _prop("pause", True)
    return not bool(paused)


def toggle_play_pause(hwnd=None):
    try:
        _call([["cycle", "pause"]])
        return True
    except Exception:
        return False


def set_paused(hwnd=None, pause_target=True):
    try:
        _call([["set_property", "pause", bool(pause_target)]])
        return True
    except Exception:
        return False


def capture_frame_image(hwnd=None):
    tmp = Path(tempfile.gettempdir()) / f"vn_mpv_frame_{os.getpid()}_{int(time.time()*1000)}.png"
    try:
        # 'video' mode captures raw decoded frame without subtitles or OSD
        r = _call([["screenshot-to-file", str(tmp), "video"]], timeout=3.0)[0]
        if r.get("error") != "success":
            return None
        for _ in range(20):
            if tmp.is_file() and tmp.stat().st_size > 100:
                try:
                    img = Image.open(tmp).convert("RGB")
                    tmp.unlink(missing_ok=True)
                    return img
                except Exception:
                    pass
            time.sleep(0.05)
        return None
    except Exception:
        return None
    finally:
        tmp.unlink(missing_ok=True)


def snapshot_current(hwnd=None, pause=False):
    was_playing = is_playing()
    if pause and was_playing:
        set_paused(None, True)
        time.sleep(0.12)
    img = capture_frame_image()
    t_sec = get_time_sec()
    path = get_path()
    return {
        "hwnd": "mpv-ipc",
        "path": path,
        "time_str": get_time_str(),
        "time_sec": t_sec,
        "image": img,
        "was_playing": was_playing,
    }


def reseek_and_snapshot(t):
    seek_to(max(0.0, float(t)), pause_after=True)
    return snapshot_current(pause=False)


def seek_to(t, pause_after=False):
    _call([["seek", round(float(t), 3), "absolute+exact"]])
    set_paused(None, pause_after)
    time.sleep(0.15)


def jump_to_seconds(abs_video_path, t, pause_after=False):
    t = max(0.0, float(t or 0))
    if is_running():
        _call([
            ["loadfile", str(abs_video_path), "replace", {"start": f"{t:.3f}"}],
            ["set_property", "pause", bool(pause_after)],
        ], timeout=3.0)
        return True

    exe = find_mpv_exe()
    if not exe:
        raise RuntimeError("未找到 mpv 可执行文件：请安装 MPV，或在设置页填写 mpv_path。")
    # Clean stale socket on POSIX before launching
    if not sysops.IS_WIN:
        sock = Path(_ipc_address())
        sock.unlink(missing_ok=True)
    cmd = [
        exe, f"--input-ipc-server={_ipc_address()}", "--no-terminal",
        "--force-window=yes", "--autoplay=yes", f"--start={t:.3f}",
        str(abs_video_path),
    ]
    sysops.spawn_background_process(cmd)
    for _ in range(40):
        time.sleep(0.25)
        if is_running():
            time.sleep(0.4)
            set_paused(None, pause_after)
            return True
    raise RuntimeError("启动 MPV 后 IPC 未就绪")


# Shared helpers re-exported with exact names used via player facade
from .local_common import image_to_jpeg_bytes, resolve_local_path, cache_local_abs_path  # noqa: E402
