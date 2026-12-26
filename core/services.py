import threading
import time
import uuid
from collections import deque
from pathlib import Path

from . import player as potplayer
from .ai_client import ask_about_note
from .config import load_config
from .markdown_store import MarkdownStore, canonical_web_url, note_key_for
from .subtitles import local_subtitle_context


class EventBus:
    def __init__(self):
        self._q = deque()
        self._cond = threading.Condition()
        self.last_poll = 0.0
        self.active_polls = 0

    def push(self, action, extra=None):
        with self._cond:
            self._q.append({"id": uuid.uuid4().hex[:8], "action": action, "ts": time.time(), "extra": extra or {}})
            if len(self._q) > 50:
                self._q.popleft()
            self._cond.notify_all()

    def poll(self, timeout=25.0):
        with self._cond:
            self.last_poll = time.time()
            self.active_polls += 1
            try:
                if not self._q:
                    self._cond.wait(timeout=min(max(timeout, 0.5), 28.0))
                if self._q:
                    return self._q.popleft()
                return None
            finally:
                self.active_polls -= 1
                self.last_poll = time.time()

    def ext_connected(self):
        return self.active_polls > 0 or (time.time() - self.last_poll) < 12.0


class AITaskManager:
    def __init__(self, store):
        self.store = store
        self.tasks = {}
        self.lock = threading.Lock()

    def _set(self, tid, **kw):
        with self.lock:
            if tid in self.tasks:
                self.tasks[tid].update(kw)

    def get(self, tid):
        with self.lock:
            t = self.tasks.get(tid)
            return dict(t) if t else None

    def start_for_item(self, note_key, item_id):
        tid = uuid.uuid4().hex[:12]
        with self.lock:
            self.tasks[tid] = {"id": tid, "status": "running", "done": 0, "total": 1, "answer": "", "error": ""}

        def run():
            try:
                ctx = self.store.get_item_context(note_key, item_id)
                if not ctx:
                    raise RuntimeError("找不到对应笔记块（可能已被删除或锚点被改动）")
                it = ctx["item"]
                q = it["text"] or "老师此刻在做什么操作？请分析涉及的快捷键或功能参数。"
                img_bytes = Path(ctx["image_path"]).read_bytes() if ctx["image_path"] else None
                cfg = load_config()["ai"]
                ans, model = ask_about_note(
                    cfg, q, image_bytes_or_path=img_bytes,
                    subtitle_context=it.get("subtitle", ""), video_title=ctx["title"], time_str=it.get("time_label", ""),
                )
                self.store.write_ai_answer(note_key, item_id, ans, model)
                self._set(tid, status="done", done=1, answer=ans, model=model)
            except Exception as e:
                self._set(tid, status="error", error=str(e))

        threading.Thread(target=run, name=f"AI-{tid}", daemon=True).start()
        return tid

    def start_batch(self, note_key=None):
        questions = self.store.list_pending_questions(nk=note_key, only_without_ai=True)
        tid = uuid.uuid4().hex[:12]
        with self.lock:
            self.tasks[tid] = {
                "id": tid, "status": "running", "done": 0, "total": len(questions),
                "ok_count": 0, "errors": [], "answer": "",
            }

        def run():
            if not questions:
                self._set(tid, status="done", done=0)
                return
            ok_count = 0
            errors = []
            for i, q in enumerate(questions):
                try:
                    cfg = load_config()["ai"]
                    img_bytes = Path(q["image_path"]).read_bytes() if q["image_path"] else None
                    ans, model = ask_about_note(
                        cfg, q["question"], image_bytes_or_path=img_bytes,
                        subtitle_context=q.get("subtitle", ""), video_title=q["title"], time_str=q["time_label"],
                    )
                    self.store.write_ai_answer(q["note_key"], q["item_id"], ans, model)
                    ok_count += 1
                except Exception as e:
                    errors.append(f"{q['title']} [{q['time_label']}]: {e}")
                self._set(tid, done=i + 1, ok_count=ok_count, errors=errors)
                time.sleep(0.3)
            status = "done" if ok_count > 0 or not errors else "error"
            self._set(tid, status=status, error="\n".join(errors[:5]))

        threading.Thread(target=run, name=f"AIBatch-{tid}", daemon=True).start()
        return tid, len(questions)

    def start_topic_tagging(self, categories, only_untagged=True):
        from .ai_client import classify_topics_batch
        from .markdown_store import DEFAULT_TOPICS
        cats = categories or DEFAULT_TOPICS
        notes = self.store.list_notes_for_tagging(only_untagged=only_untagged)
        tid = uuid.uuid4().hex[:12]
        with self.lock:
            self.tasks[tid] = {
                "id": tid, "status": "running", "done": 0, "total": len(notes),
                "ok_count": 0, "errors": [], "answer": "", "tag_summary": {},
            }

        def run():
            ok_count = 0
            errors = []
            tag_summary = {}
            try:
                cfg_ai = load_config()["ai"]
                for b in range(0, len(notes), 20):
                    chunk = notes[b:b + 20]
                    if not chunk:
                        continue
                    try:
                        mapping = classify_topics_batch(cfg_ai, chunk, cats)
                        for idx_str, topic in mapping.items():
                            try:
                                idx = int(idx_str)
                                if 0 <= idx < len(chunk):
                                    n = chunk[idx]
                                    if self.store.add_topic_tag(n["path"], topic):
                                        ok_count += 1
                                        tag_summary[topic] = tag_summary.get(topic, 0) + 1
                            except Exception as e:
                                errors.append(str(e))
                    except Exception as e:
                        errors.append(str(e))
                    self._set(tid, done=min(len(notes), b + len(chunk)), ok_count=ok_count, errors=errors, tag_summary=tag_summary)
                self._set(tid, status="done" if not errors or ok_count > 0 else "error",
                          ok_count=ok_count, errors=errors, tag_summary=tag_summary,
                          error="\n".join(errors[:5]) if errors and not ok_count else "")
            except Exception as e:
                self._set(tid, status="error", error=str(e))

        threading.Thread(target=run, name=f"TopicTag-{tid}", daemon=True).start()
        return tid, len(notes)


class Services:
    def __init__(self):
        self.store = MarkdownStore()
        self.events = EventBus()
        self.ai = AITaskManager(self.store)
        self.hotkey_mgr = None
        self.on_config_saved = None
        self.popup_sessions = {}
        self._popup_lock = threading.Lock()
        self.server_only = False

    def rel_for_local_path(self, abs_path):
        cfg = load_config()
        root = (cfg.get("video_root") or "").strip()
        ap = Path(abs_path)
        rel = ap.name
        if root:
            try:
                rel = ap.resolve().relative_to(Path(root).resolve()).as_posix()
            except ValueError:
                pass
        return rel.replace("\\", "/")

    def capture_local_screenshot(self, snap):
        t = snap["time_sec"]
        path = snap["path"]
        if not path:
            raise RuntimeError("未能获取本地播放器当前视频路径")
        title = Path(path).stem
        rel = self.rel_for_local_path(path)
        sub = local_subtitle_context(path, t)
        img_bytes = potplayer.image_to_jpeg_bytes(snap["image"]) if snap["image"] else None
        res = self.store.append_item(
            "local", title, t, text="", image_bytes=img_bytes, is_question=False,
            rel=rel, subtitle_snippet=sub,
        )
        potplayer.cache_local_abs_path(res["note_key"], path)
        return res

    # ---------------- Desktop floating popup sessions (Electron / browser) ----------------

    def _session_public(self, sid, s):
        import base64
        img_url = None
        if s.get("image") is not None:
            raw = potplayer.image_to_jpeg_bytes(s["image"])
            img_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
        return {
            "ok": True, "session_id": sid, "title": s["title"], "source_type": s["source_type"],
            "is_question": s["is_question"], "time_sec": s["current_t"],
            "time_label": _fmt_popup_ts(s["current_t"]), "was_playing": s["was_playing"],
            "image_data_url": img_url, "saved": s.get("saved"),
        }

    def popup_begin(self, mode):
        is_q = (mode == "question")
        snap = potplayer.snapshot_current(pause=bool(load_config().get("pause_on_popup", True)))
        if not snap.get("path"):
            raise RuntimeError("未检测到本地播放器正在播放视频（或当前后端不是正在使用的播放器），请先打开视频再按快捷键")
        path = snap["path"]
        title = Path(path).stem
        sid = uuid.uuid4().hex[:12]
        with self._popup_lock:
            self.popup_sessions[sid] = {
                "path": path, "title": title, "is_question": is_q, "source_type": "local", "source_type": "local",
                "current_t": float(snap["time_sec"] or 0), "image": snap["image"],
                "was_playing": bool(snap.get("was_playing")), "saved": None,
            }
        return self._session_public(sid, self.popup_sessions[sid])

    def popup_get(self, sid):
        s = self.popup_sessions.get(sid)
        if not s:
            raise RuntimeError("浮框会话不存在或已关闭")
        return self._session_public(sid, s)

    def popup_reseek(self, sid, t=None):
        s = self.popup_sessions.get(sid)
        if not s:
            raise RuntimeError("浮框会话不存在或已关闭")
        target_t = max(0.0, float(t if t is not None else s["current_t"]))
        snap = potplayer.reseek_and_snapshot(target_t)
        with self._popup_lock:
            s["current_t"] = float(snap["time_sec"] or target_t)
            s["image"] = snap.get("image") or s["image"]
        return self._session_public(sid, s)

    def popup_save(self, sid, text="", is_question=None, use_image=True):
        s = self.popup_sessions.get(sid)
        if not s:
            raise RuntimeError("浮框会话不存在或已关闭")
        if s.get("saved") is not None and is_question is None:
            return {"ok": True, **s["saved"]}

        from .local_common import image_to_jpeg_bytes
        from .markdown_store import note_key_for
        from .subtitles import local_subtitle_context

        path = s["path"]
        rel = self.rel_for_local_path(path)
        t = float(s["current_t"])
        img_bytes = image_to_jpeg_bytes(s["image"]) if (use_image and s.get("image") is not None) else None
        sub_ctx = ""
        try:
            sub_ctx = local_subtitle_context(path, t)
        except Exception:
            sub_ctx = ""
        is_q = s["is_question"] if is_question is None else bool(is_question)
        res = self.store.append_item(
            "local", s["title"], t, text=text or "", image_bytes=img_bytes, is_question=is_q,
            rel=rel, subtitle_snippet=sub_ctx,
        )
        if s.get("saved") and s["saved"].get("item_id") != res["item_id"]:
            # Already saved earlier, avoid duplicates: return original
            return {"ok": True, **s["saved"]}
        potplayer.cache_local_abs_path(res["note_key"], path)
        with self._popup_lock:
            s["saved"] = res
            s["is_question"] = is_q
        return {"ok": True, **res}

    def popup_update_image(self, sid, data_url):
        import base64, io
        from PIL import Image
        s = self.popup_sessions.get(sid)
        if not s:
            raise RuntimeError("浮框会话不存在或已关闭")
        b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
        raw = base64.b64decode(b64)
        s["image"] = Image.open(io.BytesIO(raw)).convert("RGB")
        return self._session_public(sid, s)

    def popup_close(self, sid, resume=True):
        with self._popup_lock:
            s = self.popup_sessions.pop(sid, None)
        if s:
            cfg = load_config()
            if resume and cfg.get("resume_after_popup", True) and s.get("was_playing"):
                try:
                    potplayer.toggle_play_pause()
                except Exception:
                    pass
        return {"ok": True}


def _fmt_popup_ts(t):
    t = max(0.0, round(float(t), 1))
    m = int(t // 60)
    sec = t % 60
    h = int(m // 60)
    if h:
        return f"{h:02d}:{m % 60:02d}:{sec:04.1f}"
    return f"{m:02d}:{sec:04.1f}"
