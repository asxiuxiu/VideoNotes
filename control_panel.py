"""VideoNotes desktop control panel: shows service status and start/stop/restart even when service is down."""
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.config import APPDATA_DIR, load_config
from core import sysops

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

BG = "#171b26"
CARD = "#222839"
FG = "#e8ecf5"
MUTED = "#98a3bf"
GREEN = "#34c759"
RED = "#ff4d4f"
ORANGE = "#ff9f0a"
BLUE = "#3d74ff"
FONT = "Microsoft YaHei UI"


def get_pythonw():
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        w = exe.with_name("pythonw.exe")
        if w.exists():
            return str(w)
    return str(exe)


def fetch_health(timeout=1.5):
    cfg = load_config()
    port = int(cfg.get("port", 8765))
    try:
        with OPENER.open(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def api_post(path, body=None, timeout=5):
    cfg = load_config()
    port = int(cfg.get("port", 8765))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body or {}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class ControlPanel:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("VideoNotes 控制面板")
        self.root.configure(bg=BG)
        self.root.geometry("560x640")
        self.root.minsize(520, 600)

        try:
            from core.icon_util import make_icon_file
            self.root.iconbitmap(make_icon_file())
        except Exception:
            pass

        self.busy = False
        self._build()
        self.root.after(200, self.refresh_status)

    def _build(self):
        hdr = tk.Frame(self.root, bg=BG, padx=18, pady=14)
        hdr.pack(fill="x")
        tk.Label(hdr, text="VideoNotes 控制面板", bg=BG, fg=FG, font=(FONT, 16, "bold")).pack(side="left")

        self.banner = tk.Label(self.root, text="正在检测服务状态…", bg=CARD, fg=FG,
                               font=(FONT, 13, "bold"), pady=14)
        self.banner.pack(fill="x", padx=18, pady=(0, 10))

        btns = tk.Frame(self.root, bg=BG, padx=18)
        btns.pack(fill="x", pady=(0, 10))
        self.btn_start = tk.Button(btns, text="▶ 启动服务", command=self.start_service, bg=GREEN, fg="white",
                                   relief="flat", font=(FONT, 11, "bold"), padx=16, pady=8)
        self.btn_start.pack(side="left", padx=(0, 8))
        self.btn_restart = tk.Button(btns, text="↻ 重启服务", command=self.restart_service, bg=BLUE, fg="white",
                                     relief="flat", font=(FONT, 11, "bold"), padx=16, pady=8)
        self.btn_restart.pack(side="left", padx=8)
        self.btn_stop = tk.Button(btns, text="■ 停止服务", command=self.stop_service, bg="#c93c3c", fg="white",
                                  relief="flat", font=(FONT, 11, "bold"), padx=16, pady=8)
        self.btn_stop.pack(side="left", padx=8)

        info_card = tk.LabelFrame(self.root, text=" 组件实时状态（每 2 秒自动刷新） ", bg=CARD, fg=MUTED,
                                  font=(FONT, 10), bd=1, relief="solid", padx=12, pady=10)
        info_card.pack(fill="x", padx=18, pady=4)

        self.labels = {}
        for key in ("ext", "hotkeys", "potplayer", "notes_dir", "ai"):
            lbl = tk.Label(info_card, text="", bg=CARD, fg=FG, font=(FONT, 10), anchor="w", justify="left", wraplength=490)
            lbl.pack(fill="x", pady=4)
            self.labels[key] = lbl

        open_bar = tk.Frame(self.root, bg=BG, padx=18)
        open_bar.pack(fill="x", pady=10)
        entries = [
            ("设置网页（AI/快捷键/目录）", self.open_settings),
            ("打开笔记目录", self.open_notes_dir),
            ("扩展文件夹", self.open_ext_dir),
            ("Chrome 扩展页", self.open_chrome_ext),
        ]
        for text, cmd in entries:
            tk.Button(open_bar, text=text, command=cmd, bg="#2c3550", fg=FG, relief="flat",
                      font=(FONT, 9), padx=8, pady=6, wraplength=110, height=2).pack(side="left", expand=True, fill="x", padx=3)

        log_card = tk.LabelFrame(self.root, text=" 最近运行日志 ", bg=CARD, fg=MUTED, font=(FONT, 10),
                                 bd=1, relief="solid", padx=10, pady=6)
        log_card.pack(fill="both", expand=True, padx=18, pady=(6, 10))
        self.log_text = tk.Text(log_card, height=6, bg="#0f131d", fg="#9fb0d4", relief="flat",
                                font=("Consolas", 9), wrap="word")
        self.log_text.pack(fill="both", expand=True)

        tk.Label(self.root, text="提示：关闭本面板不会停止后台服务；后台服务靠托盘图标或「停止服务」按钮关闭。",
                 bg=BG, fg=MUTED, font=(FONT, 9), pady=6).pack()

    def refresh_status(self):
        h = fetch_health(timeout=1.2)
        cfg = load_config()
        if h and h.get("ok"):
            self.banner.configure(text=f"● 后台服务运行中   (端口 {h['port']} · 进程独立驻留)", fg=GREEN)
            ext_ok = h.get("ext_connected")
            self.labels["ext"].configure(
                text=("浏览器扩展：已连接并就绪" if ext_ok else "浏览器扩展：未连接（需在 chrome://extensions 加载 extension 文件夹，并刷新视频页 F5）"),
                fg=GREEN if ext_ok else ORANGE,
            )
            hks = h.get("hotkeys") or {}
            ok_cnt = sum(1 for v in hks.values() if v.get("ok"))
            bad = [f"{k}: {v.get('error','')}" for k, v in hks.items() if not v.get("ok")]
            hk_text = f"全局快捷键：{ok_cnt}/{len(hks)} 正常" + (f"  | 异常：{'；'.join(bad)}" if bad else "")
            self.labels["hotkeys"].configure(text=hk_text, fg=GREEN if ok_cnt == len(hks) and hks else ORANGE)
            self.labels["potplayer"].configure(
                text=f"本地播放器({h.get('player_backend', 'MPV')})：{'正在运行（可直接用快捷键截图）' if h.get('potplayer_running') else '未运行（打开视频即可联动）'}",
                fg=FG,
            )
        else:
            self.banner.configure(text="● 后台服务未运行   —   点上方「启动服务」即可开启", fg=RED)
            self.labels["ext"].configure(text="浏览器扩展：服务未启动（先启动服务）", fg=MUTED)
            self.labels["hotkeys"].configure(text="全局快捷键：服务未启动，快捷键暂不生效", fg=MUTED)
            self.labels["potplayer"].configure(text="PotPlayer：服务未启动", fg=MUTED)

        nd = cfg.get("notes_dir") or "（尚未配置笔记目录）"
        self.labels["notes_dir"].configure(text=f"笔记目录：{nd}", fg=FG)
        ai_cfg = cfg.get("ai") or {}
        ai_ok = bool(ai_cfg.get("api_key") and ai_cfg.get("base_url") and ai_cfg.get("model"))
        self.labels["ai"].configure(
            text=f"AI 模型：{('已配置 ' + ai_cfg.get('model')) if ai_ok else '未配置 API（可在设置网页里填 Key）'}",
            fg=GREEN if ai_ok else ORANGE,
        )

        log_file = APPDATA_DIR / "video_notes.log"
        if log_file.exists():
            try:
                txt = log_file.read_text(encoding="utf-8", errors="ignore")[-1500:]
                self.log_text.configure(state="normal")
                self.log_text.delete("1.0", "end")
                self.log_text.insert("end", txt.strip() or "（日志为空，运行正常）")
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
            except Exception:
                pass
        else:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.insert("end", "（服务正在运行，暂无异常日志）")
            self.log_text.configure(state="disabled")

        self.root.after(2000, self.refresh_status)

    def start_service(self):
        if fetch_health(timeout=1):
            self.banner.configure(text="服务已经在运行中，无需重复启动", fg=GREEN)
            return
        try:
            sysops.spawn_background_process([sysops.get_python_gui_exe(), str(PROJECT_ROOT / "run.py"), "--minimized"], cwd=PROJECT_ROOT)
            self.banner.configure(text="正在启动服务，请稍候…", fg=ORANGE)
        except Exception as e:
            self.banner.configure(text=f"启动失败：{e}", fg=RED)

    def stop_service(self):
        try:
            api_post("/api/shutdown")
            self.banner.configure(text="正在停止服务…", fg=ORANGE)
        except Exception as e:
            self.banner.configure(text=f"停止失败（服务可能未在运行）：{e}", fg=RED)

    def restart_service(self):
        try:
            api_post("/api/restart", timeout=5)
            self.banner.configure(text="正在重启服务（约 4 秒后恢复）…", fg=ORANGE)
        except Exception:
            self.start_service()

    def open_settings(self):
        cfg = load_config()
        webbrowser.open(f"http://127.0.0.1:{int(cfg.get('port', 8765))}/settings")

    def open_notes_dir(self):
        nd = (load_config().get("notes_dir") or "").strip()
        if nd:
            Path(nd).mkdir(parents=True, exist_ok=True)
            sysops.open_path(nd)
        else:
            self.open_settings()

    def open_ext_dir(self):
        p = PROJECT_ROOT / "extension"
        sysops.open_path(p)

    def open_chrome_ext(self):
        cfg = load_config()
        sysops.open_extensions_page(f"http://127.0.0.1:{int(cfg.get('port', 8765))}/settings#help")

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ControlPanel().run()
