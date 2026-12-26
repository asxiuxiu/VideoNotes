import json
import mimetypes
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote, urlencode

from core import player as potplayer
from core import sysops
from core.ai_client import test_connection
from core.autostart import set_autostart, is_autostart_enabled
from core.config import load_config, update_config, find_potplayer_exe
from core.extension_bundle import sync_extension_bundle
from core.mpv_player import find_mpv_exe, launch_with_ipc, enable_ipc_in_mpv_conf
from core.markdown_store import canonical_web_url, note_key_for
from core.protocol import register_potnote_protocol, unregister_potnote_protocol, is_protocol_registered
from core.services import Services

PROJECT_ROOT = Path(os.environ.get("VIDEONOTES_RESOURCE_DIR") or Path(__file__).resolve().parent)
SETTINGS_DIR = PROJECT_ROOT / "settings_ui"
UI_DIR = PROJECT_ROOT / "ui"


def make_handler(services):
    class Handler(BaseHTTPRequestHandler):
        server_version = "VideoNotes/1.0"

        def log_message(self, fmt, *args):
            pass

        def _allowed_origin(self):
            origin = (self.headers.get("Origin") or "").strip()
            if not origin:
                return None
            if origin.startswith(("chrome-extension://", "moz-extension://", "safari-web-extension://")):
                return origin
            port = self.server.server_address[1]
            if origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                return origin
            return ""

        def _origin_allowed(self):
            origin_header = self.headers.get("Origin")
            if origin_header is not None and self._allowed_origin() == "":
                return False
            if self.command == "POST":
                sfs = self.headers.get("Sec-Fetch-Site", "")
                sfm = self.headers.get("Sec-Fetch-Mode", "")
                if sfs == "cross-site" and sfm != "navigate":
                    return False
            return True

        def _cors(self):
            allowed = self._allowed_origin()
            if allowed:
                self.send_header("Access-Control-Allow-Origin", allowed)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def send_json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def send_html(self, html_text, status=200):
            body = html_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        def send_file(self, fpath, download=False):
            try:
                data = fpath.read_bytes()
            except OSError:
                self.send_json({"error": "file not found"}, status=404)
                return
            ctype = mimetypes.guess_type(str(fpath))[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/javascript":
                ctype += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self._cors()
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header("Access-Control-Max-Age", "86400")
            self.end_headers()

        def read_body(self):
            length = int(self.headers.get("Content-Length", 0) or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            if not self._origin_allowed():
                return self.send_json({"error": "禁止跨站读取本地服务接口"}, status=403)
            u = urlparse(self.path)
            path = unquote(u.path)
            qs = parse_qs(u.query)
            try:
                if path == "/api/health":
                    hk_status = services.hotkey_mgr.status if services.hotkey_mgr else {}
                    cfg_now = load_config()
                    ai_cfg = cfg_now.get("ai") or {}
                    return self.send_json({
                        "ok": True, "name": "VideoNotes",
                        "port": self.server.server_address[1],
                        "platform": sys.platform,
                        "notes_dir": cfg_now.get("notes_dir") or "",
                        "notes_dir_configured": bool((cfg_now.get("notes_dir") or "").strip()),
                        "ext_connected": services.events.ext_connected(),
                        "hotkeys": hk_status,
                        "potplayer_running": potplayer.is_running(),
                        "player_running": potplayer.is_running(),
                        "potplayer_path": potplayer.player_exe_path(),
                        "player_path": potplayer.player_exe_path(),
                        "player_backend": potplayer.backend_label(),
                        "ai_model": ai_cfg.get("model") or "",
                        "ai_configured": bool(ai_cfg.get("api_key") and ai_cfg.get("base_url") and ai_cfg.get("model")),
                    })
                if path == "/api/config":
                    cfg = load_config()
                    ext_dir = sync_extension_bundle()
                    return self.send_json({
                        "config": cfg,
                        "meta": {
                            "autostart": is_autostart_enabled(),
                            "protocol_registered": is_protocol_registered(),
                            "platform": sys.platform,
                            "potplayer_detected": find_potplayer_exe(cfg),
                            "mpv_detected": find_mpv_exe(),
                            "player_path": potplayer.player_exe_path(),
                            "player_backend": potplayer.backend_label(),
                            "potplayer_running": potplayer.is_running(),
                            "project_root": str(PROJECT_ROOT),
                            "extension_dir": str(ext_dir),
                            "hotkey_status": services.hotkey_mgr.status if services.hotkey_mgr else {},
                        },
                    })
                if path == "/api/hotkeys":
                    cfg = load_config()
                    return self.send_json({"hotkeys": cfg.get("hotkeys") or {}, "web_single_pack_mode": cfg.get("web_single_pack_mode", "up")})
                if path == "/api/web_notes":
                    url = qs.get("url", [""])[0]
                    canon = canonical_web_url(url) if url else ""
                    nk = qs.get("note_key", [""])[0] or None
                    return self.send_json(services.store.list_items("web", canonical_url=canon, nk=nk))
                if path == "/api/notes_list":
                    q = qs.get("q", [""])[0]
                    pack = qs.get("pack", [""])[0]
                    oq = qs.get("only_questions", ["false"])[0] in ("1", "true", "True")
                    op = qs.get("only_pending", ["false"])[0] in ("1", "true", "True")
                    lim = int(qs.get("limit", ["300"])[0] or 300)
                    return self.send_json(services.store.list_flat_items(q, pack, oq, op, lim))
                if path == "/api/context":
                    fg = sysops.get_foreground_process_name()
                    h_cfg = load_config()
                    return self.send_json({
                        "fg": fg, "is_browser": fg in sysops.BROWSER_IDENTIFIERS,
                        "player_running": potplayer.is_running(),
                        "player_backend": potplayer.backend_label(),
                        "player_path": potplayer.player_exe_path(),
                        "ext_connected": services.events.ext_connected(),
                        "ai_configured": bool((h_cfg.get("ai") or {}).get("api_key") and (h_cfg.get("ai") or {}).get("model")),
                        "ai_model": (h_cfg.get("ai") or {}).get("model") or "",
                    })
                if path == "/api/popup/state":
                    sid = qs.get("id", [""])[0]
                    return self.send_json(services.popup_get(sid))
                if path == "/api/search":
                    q = qs.get("q", [""])[0]
                    limit = int(qs.get("limit", ["80"])[0] or 80)
                    return self.send_json({"results": services.store.search(q, limit=limit)})
                if path == "/api/ai_task":
                    tid = qs.get("id", [""])[0]
                    t = services.ai.get(tid)
                    if not t:
                        return self.send_json({"error": "task not found"}, status=404)
                    return self.send_json(t)
                if path == "/api/events":
                    timeout = float(qs.get("timeout", ["25"])[0] or 25)
                    ev = services.events.poll(timeout=timeout)
                    return self.send_json({"event": ev})
                if path == "/jump":
                    return self.handle_jump(qs)
                if path == "/legacy-settings":
                    return self.send_file(SETTINGS_DIR / "index.html")
                if path in ("/", "/app", "/settings", "/index.html"):
                    ui_index = UI_DIR / "index.html"
                    return self.send_file(ui_index if ui_index.is_file() else SETTINGS_DIR / "index.html")
                if path == "/popup":
                    return self.send_file(UI_DIR / "popup.html")
                if path.startswith("/attachments/"):
                    fname = os.path.basename(path)
                    root = services.store.notes_root(must_exist=False)
                    if not root.is_dir():
                        return self.send_json({"error": "notes_dir not set"}, status=404)
                    fpath = root / "attachments" / fname
                    if not fpath.is_file():
                        for cand in root.glob(f"*/attachments/{fname}"):
                            if cand.is_file():
                                fpath = cand
                                break
                    return self.send_file(fpath)
                rel = path.lstrip("/")
                for base_dir in (UI_DIR, SETTINGS_DIR):
                    fpath = (base_dir / rel).resolve()
                    if str(fpath).startswith(str(base_dir.resolve())) and fpath.is_file():
                        return self.send_file(fpath)
                return self.send_json({"error": "Not found"}, status=404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except Exception as e:
                try:
                    self.send_json({"error": str(e)}, status=500)
                except Exception:
                    pass

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            if not self._origin_allowed():
                return self.send_json({"error": "禁止跨站调用本地服务接口"}, status=403)
            u = urlparse(self.path)
            path = u.path
            try:
                body = self.read_body()
            except Exception as e:
                return self.send_json({"error": f"请求体解析失败: {e}"}, status=400)
            try:
                if path == "/api/config":
                    partial = body if isinstance(body, dict) else {}
                    new_cfg = update_config(partial)
                    if "autostart" in partial and not getattr(services, "server_only", False):
                        try:
                            set_autostart(bool(new_cfg["autostart"]))
                        except Exception as e:
                            print("autostart error:", e)
                    if services.on_config_saved:
                        services.on_config_saved()
                    hk_status = services.hotkey_mgr.status if services.hotkey_mgr else {}
                    return self.send_json({"ok": True, "config": new_cfg, "hotkey_status": hk_status})
                if path == "/api/restart":
                    if getattr(services, "server_only", False):
                        return self.send_json({"ok": False, "need_electron_restart": True, "message": "当前由桌面 App 托管后台，请通过桌面 App 重启"}, status=200)
                    restart_script = PROJECT_ROOT / "scripts" / "restart_service.py"
                    subprocess.Popen(
                        [os.sys.executable, str(restart_script)],
                        cwd=str(PROJECT_ROOT),
                        creationflags=0x00000008,
                        close_fds=True,
                    )
                    threading.Timer(0.5, self._call_shutdown).start()
                    return self.send_json({"ok": True, "message": "正在重启服务…"})
                if path == "/api/shutdown":
                    threading.Timer(0.5, self._call_shutdown).start()
                    return self.send_json({"ok": True, "message": "正在停止服务…"})
                if path == "/api/test_ai":
                    return self.send_json(test_connection(body.get("ai")))
                if path == "/api/open_folder":
                    if body.get("what") == "logs":
                        from core.config import APPDATA_DIR
                        p = APPDATA_DIR
                    else:
                        p = Path(body.get("path") or (load_config().get("notes_dir") or str(PROJECT_ROOT)))
                    if not p.exists():
                        p.mkdir(parents=True, exist_ok=True)
                    sysops.open_path(p)
                    return self.send_json({"ok": True})
                if path == "/api/protocol":
                    if body.get("action") == "register":
                        register_potnote_protocol()
                    elif body.get("action") == "unregister":
                        unregister_potnote_protocol()
                    return self.send_json({"ok": True, "registered": is_protocol_registered()})
                if path == "/api/extension/sync":
                    return self.send_json({"ok": True, "extension_dir": str(sync_extension_bundle(force=True))})
                if path == "/api/player/launch_mpv_ipc":
                    launch_with_ipc(body.get("path") or None)
                    return self.send_json({"ok": True})
                if path == "/api/player/enable_mpv_ipc_conf":
                    conf = enable_ipc_in_mpv_conf()
                    return self.send_json({"ok": True, "config_file": conf})
                if path == "/api/web_capture":
                    return self.handle_web_capture(body)
                if path == "/api/local_capture":
                    mode = body.get("mode", "screenshot")
                    snap = potplayer.snapshot_current(pause=(mode in ("note", "question")))
                    res = services.capture_local_screenshot(snap)
                    return self.send_json({"ok": True, **res})
                if path == "/api/push_event":
                    services.events.push(body.get("action", "note"))
                    return self.send_json({"ok": True})
                if path == "/api/check_path":
                    p = Path(body.get("path") or "").expanduser()
                    info = {"path": str(p), "exists": p.exists(), "is_dir": p.is_dir(), "is_obsidian": False, "md_count": 0}
                    cur = p
                    for _ in range(5):
                        if (cur / ".obsidian").is_dir():
                            info["is_obsidian"] = True
                            break
                        if cur.parent == cur:
                            break
                        cur = cur.parent
                    if p.is_dir():
                        try:
                            info["md_count"] = sum(1 for _ in p.rglob("*.md"))
                        except OSError:
                            pass
                    return self.send_json(info)
                if path == "/api/popup/begin":
                    return self.send_json(services.popup_begin(body.get("mode", "note")))
                if path == "/api/popup/reseek":
                    return self.send_json(services.popup_reseek(body.get("session_id", ""), body.get("t")))
                if path == "/api/popup/save":
                    iq = body["is_question"] if "is_question" in body else None
                    return self.send_json(services.popup_save(
                        body.get("session_id", ""), text=body.get("text", ""),
                        is_question=iq, use_image=body.get("use_image", True),
                    ))
                if path == "/api/popup/update_image":
                    return self.send_json(services.popup_update_image(body.get("session_id", ""), body.get("image_base64", "")))
                if path == "/api/popup/close":
                    return self.send_json(services.popup_close(body.get("session_id", ""), resume=body.get("resume", True)))
                if path == "/api/organize":
                    rep = services.store.reorganize_all()
                    return self.send_json({"ok": True, "report": rep})
                if path == "/api/organize_tags":
                    cats = body.get("categories") or (load_config().get("topic_categories") or None)
                    tid, total = services.ai.start_topic_tagging(cats, only_untagged=not bool(body.get('reclassify')))
                    return self.send_json({"ok": True, "task_id": tid, "total": total})
                if path == "/api/delete_item":
                    ok = services.store.delete_item(body.get("note_key", ""), body.get("item_id", ""))
                    return self.send_json({"ok": ok})
                if path == "/api/ask_ai":
                    if body.get("batch"):
                        nk = body.get("note_key") or None
                        tid, total = services.ai.start_batch(nk)
                        return self.send_json({"ok": True, "task_id": tid, "total": total})
                    nk = body.get("note_key", "")
                    iid = body.get("item_id", "")
                    tid = services.ai.start_for_item(nk, iid)
                    return self.send_json({"ok": True, "task_id": tid})
                return self.send_json({"error": "Not found"}, status=404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except Exception as e:
                try:
                    self.send_json({"error": str(e)}, status=500)
                except Exception:
                    pass

        def handle_web_capture(self, body):
            url = body.get("url", "")
            canon = body.get("canonical_url") or canonical_web_url(url)
            title = body.get("title") or urlparse(canon).netloc or "网页视频"
            t = float(body.get("time") or 0)
            res = services.store.append_item(
                "web", title, t,
                text=body.get("text", ""),
                image_bytes=body.get("image_base64") if body.get("image_base64") else None,
                is_question=bool(body.get("is_question", False)),
                canonical_url=canon,
                subtitle_snippet=body.get("subtitle_context", ""),
                pack=body.get("pack") or None,
                filename_hint=body.get("filename_hint") or None,
            )
            return self.send_json({"ok": True, **res})

        def _call_shutdown(self):
            fn = getattr(services, "on_shutdown", None)
            if fn:
                fn()

        def handle_jump(self, qs):
            stype = qs.get("type", ["local"])[0]
            t = float(qs.get("t", ["0"])[0] or 0)
            if stype == "web":
                url = qs.get("url", [""])[0]
                if not url:
                    return self.send_json({"error": "missing url"}, status=400)
                self.send_response(302)
                self.send_header("Location", url)
                self.end_headers()
                return
            rel = qs.get("rel", [""])[0]
            vid_id = qs.get("id", [""])[0]
            abs_path = potplayer.resolve_local_path(rel, vid_id)
            if not abs_path:
                return self.send_html(
                    "<html><body style='font-family:sans-serif;padding:40px;background:#1d212e;color:#eee'>"
                    "<h2>本机暂时找不到该视频文件</h2>"
                    "<p>请打开帧记设置页，检查「本地视频根目录 (video_root)」是否指向本机的视频文件夹，或视频文件是否已同步到本机。</p>"
                    "<p><a style='color:#7aa5ff' href='/settings'>打开设置页</a></p></body></html>",
                    status=404,
                )

            label = potplayer.backend_label()

            def do_j():
                try:
                    potplayer.jump_to_seconds(abs_path, t, pause_after=False)
                except Exception as e:
                    print("jump error:", e)

            threading.Thread(target=do_j, daemon=True).start()
            return self.send_html(
                "<html><body style='font-family:sans-serif;padding:40px;background:#1d212e;color:#eee'>"
                f"<h3>已发送跳转指令到 {label}（{t:.1f} 秒）</h3>"
                "<p style='color:#999'>播放器正在定位播放。本页若未自动关闭，可直接关掉此标签页。</p>"
                "<script>setTimeout(()=>{try{window.close()}catch(e){}}, 900);</script>"
                "</body></html>"
            )

    return Handler


class VideoNotesHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_http_server(services, host="127.0.0.1", preferred_port=8765):
    handler = make_handler(services)
    last_err = None
    for port in range(preferred_port, preferred_port + 10):
        try:
            httpd = VideoNotesHTTPServer((host, port), handler)
            t = threading.Thread(target=httpd.serve_forever, name="HTTPServer", daemon=True)
            t.start()
            return httpd, port
        except OSError as e:
            last_err = e
            continue
    raise RuntimeError(f"本地端口 {preferred_port}~{preferred_port + 9} 均被占用：{last_err}")
