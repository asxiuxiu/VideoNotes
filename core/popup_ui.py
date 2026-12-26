import io
import math
import queue
import threading
import tkinter as tk
from tkinter import simpledialog
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageTk

from .config import load_config, load_state, save_state
from .markdown_store import MarkdownStore, note_key_for, safe_filename
from . import player as potplayer
from .subtitles import local_subtitle_context
from .ai_client import ask_about_note

BG = "#1d212e"
BG_CARD = "#282d3d"
BG_INPUT = "#131620"
FG = "#e8ecf5"
MUTED = "#9aa4bf"
ACCENT = "#3d74ff"
GREEN = "#2ea043"
FONT_NAME = "Microsoft YaHei UI"


def fmt_clock(t):
    t = max(0.0, round(float(t), 1))
    m = int(t // 60)
    s = t % 60
    return f"{m:02d}:{s:04.1f}"


def parse_clock(s, fallback=0.0):
    try:
        parts = str(s).strip().split(":")
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        return float(parts[0])
    except Exception:
        return fallback


def _load_font(size):
    for candidate in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                pass
    return ImageFont.load_default()


def annotate_image(img, parent=None):
    """Full-resolution annotation editor. Returns annotated PIL.Image or None if cancelled."""
    result = {"img": None}
    top = tk.Toplevel(parent) if parent else tk.Tk()
    top.title("截图标注 - 画笔/箭头/方框/文字")
    top.configure(bg=BG)
    top.attributes("-topmost", True)

    base = img.convert("RGB").copy()
    w, h = base.size
    scale = min(1040 / w, 640 / h, 1.0)
    disp_w, disp_h = max(1, int(w * scale)), max(1, int(h * scale))

    state = {"tool": "pen", "color": "#ff3b30", "drawing": False, "start": None, "last": None}
    history = []

    work = base.copy()
    tk_img = ImageTk.PhotoImage(work.resize((disp_w, disp_h)))

    bar = tk.Frame(top, bg=BG)
    bar.pack(pady=8)

    tool_btns = {}

    def set_tool(t):
        state["tool"] = t
        for k, b in tool_btns.items():
            b.configure(bg=ACCENT if k == t else BG_CARD)

    for key, label in (("pen", "画笔(1)"), ("arrow", "箭头(2)"), ("rect", "方框(3)"), ("text", "文字(4)")):
        b = tk.Button(bar, text=label, command=lambda k=key: set_tool(k), bg=BG_CARD, fg=FG,
                      relief="flat", padx=10, pady=4, font=(FONT_NAME, 10))
        b.pack(side="left", padx=3)
        tool_btns[key] = b

    def set_color(c):
        state["color"] = c

    for c in ("#ff3b30", "#ffcc00", "#34c759", "#0a84ff", "#ffffff"):
        b = tk.Button(bar, bg=c, width=2, command=lambda cc=c: set_color(cc))
        b.pack(side="left", padx=4)

    def redraw():
        disp = work.resize((disp_w, disp_h))
        nonlocal tk_img
        tk_img = ImageTk.PhotoImage(disp)
        canvas.itemconfigure(canvas_img, image=tk_img)

    def push_history():
        history.append(work.copy())
        if len(history) > 10:
            history.pop(0)

    def undo():
        if len(history) > 1:
            history.pop()
            nonlocal_work_assign(history[-1].copy())
            redraw()

    def nonlocal_work_assign(new_img):
        nonlocal work
        work = new_img

    def clear_all():
        nonlocal work
        work = base.copy()
        push_history()
        redraw()

    def to_orig(e):
        return int(e.x / scale), int(e.y / scale)

    cwidget = tk.Canvas(top, width=disp_w, height=disp_h, bg="#000000", highlightthickness=0, cursor="crosshair")
    cwidget.pack(padx=10, pady=4)
    canvas_img = cwidget.create_image(0, 0, anchor="nw", image=tk_img)
    canvas = cwidget

    def draw_arrow(draw, x1, y1, x2, y2, fill, width):
        draw.line([(x1, y1), (x2, y2)], fill=fill, width=width)
        ang = math.atan2(y2 - y1, x2 - x1)
        head = max(16, int(math.hypot(x2 - x1, y2 - y1) * 0.2) + 14)
        p1 = (x2 - head * math.cos(ang - 0.45), y2 - head * math.sin(ang - 0.45))
        p2 = (x2 - head * math.cos(ang + 0.45), y2 - head * math.sin(ang + 0.45))
        draw.polygon([(x2, y2), p1, p2], fill=fill)

    def on_down(e):
        if state["tool"] == "text":
            txt = simpledialog.askstring("文字标注", "输入标注文字：", parent=top)
            if txt:
                d = ImageDraw.Draw(work)
                ox, oy = to_orig(e)
                fnt = _load_font(max(24, int(w / 32)))
                d.text((ox, oy), txt, font=fnt, fill=state["color"], stroke_width=3, stroke_fill="#000000")
                push_history()
                redraw()
            return
        state["drawing"] = True
        ox, oy = to_orig(e)
        state["start"] = (ox, oy)
        state["last"] = (ox, oy)
        state["snapshot"] = work.copy()

    def on_move(e):
        if not state["drawing"]:
            return
        ox, oy = to_orig(e)
        d = ImageDraw.Draw(work)
        lw = max(4, w // 350)
        if state["tool"] == "pen":
            d.line([state["last"], (ox, oy)], fill=state["color"], width=lw)
            state["last"] = (ox, oy)
        else:
            nonlocal_work_assign(state["snapshot"].copy())
            d = ImageDraw.Draw(work)
            x1, y1 = state["start"]
            if state["tool"] == "rect":
                d.rectangle([x1, y1, ox, oy], outline=state["color"], width=lw)
            elif state["tool"] == "arrow":
                draw_arrow(d, x1, y1, ox, oy, state["color"], lw)
        redraw()

    def on_up(e):
        if state["drawing"]:
            state["drawing"] = False
            push_history()

    def finish():
        result["img"] = work
        top.destroy()

    def cancel():
        top.destroy()

    cwidget.bind("<ButtonPress-1>", on_down)
    cwidget.bind("<B1-Motion>", on_move)
    cwidget.bind("<ButtonRelease-1>", on_up)

    tk.Button(bar, text="撤销", command=undo, bg=BG_CARD, fg=FG, relief="flat", padx=10).pack(side="left", padx=6)
    tk.Button(bar, text="清空", command=clear_all, bg=BG_CARD, fg=FG, relief="flat", padx=10).pack(side="left", padx=3)
    tk.Button(bar, text="完成 (Enter)", command=finish, bg=ACCENT, fg=FG, relief="flat", padx=14).pack(side="right", padx=8)
    tk.Button(bar, text="取消 (Esc)", command=cancel, bg=BG_CARD, fg=FG, relief="flat", padx=10).pack(side="right", padx=4)

    top.bind("<Return>", lambda e: finish())
    top.bind("<Escape>", lambda e: cancel())
    top.protocol("WM_DELETE_WINDOW", cancel)
    push_history()
    set_tool("pen")
    top.grab_set()
    top.focus_force()
    parent.wait_window(top) if parent else top.mainloop()
    return result["img"]


class PopupManager:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.queue = queue.Queue()
        self.current_popup = None
        self.store = MarkdownStore()
        self.root.after(80, self._drain)

    def post(self, fn):
        self.queue.put(fn)

    def _drain(self):
        try:
            for _ in range(20):
                fn = self.queue.get_nowait()
                try:
                    fn()
                except Exception as e:
                    print("UI task error:", e)
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(80, self._drain)

    def is_popup_open(self):
        return self.current_popup is not None and bool(self.current_popup.winfo_exists())

    def show_toast(self, text, ok=True):
        def _show():
            t = tk.Toplevel(self.root)
            t.overrideredirect(True)
            t.attributes("-topmost", True)
            t.configure(bg="#202634")
            lbl = tk.Label(t, text=text, bg="#202634", fg="#6ee7a0" if ok else "#ff7b72",
                           font=(FONT_NAME, 10), padx=14, pady=8)
            lbl.pack()
            t.update_idletasks()
            sw = t.winfo_screenwidth()
            sh = t.winfo_screenheight()
            t.geometry(f"+{sw - t.winfo_width() - 28}+{sh - t.winfo_height() - 60}")
            t.after(1300, lambda: t.destroy() if t.winfo_exists() else None)
        self.post(_show)

    def show_potplayer_note_popup(self, snap, is_question=False):
        def _open():
            if self.is_popup_open():
                return
            self.current_popup = NotePopupWindow(
                self, self.root, self.store,
                source_type="local",
                title=Path(snap["path"]).stem if snap.get("path") else "本地视频",
                abs_path=snap.get("path"),
                canonical_url=None,
                time_sec=snap["time_sec"],
                pil_image=snap["image"],
                was_playing=snap["was_playing"],
                is_question=is_question,
                recapture_cb=self._potplayer_reseek,
            )
        self.post(_open)

    def _potplayer_reseek(self, new_t):
        s = potplayer.reseek_and_snapshot(new_t)
        return s["time_sec"], s["image"]

    def run(self):
        self.root.mainloop()

    def stop(self):
        try:
            self.root.after(0, self.root.destroy)
        except Exception:
            pass


class NotePopupWindow:
    def __init__(self, manager, root, store, source_type, title, abs_path, canonical_url,
                 time_sec, pil_image, was_playing, is_question, recapture_cb=None):
        self.manager = manager
        self.store = store
        self.source_type = source_type
        self.title = title
        self.abs_path = abs_path
        self.canonical_url = canonical_url
        self.current_t = float(time_sec)
        self.pil_image = pil_image
        self.has_image = pil_image is not None
        self.was_playing = was_playing
        self.is_question = is_question
        self.recapture_cb = recapture_cb
        self.saved_info = None
        self.ai_answer = None
        self.ai_model = ""
        self.closed = False

        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.configure(bg=BG, highlightbackground="#3a4260", highlightthickness=1)

        header = tk.Frame(self.top, bg=BG_CARD, padx=10, pady=6)
        header.pack(fill="x")
        hdr_lbl = tk.Label(header, text=("❓ 记录疑问" if is_question else "📝 记一笔") + f" - {title[:28]}",
                           bg=BG_CARD, fg=FG, font=(FONT_NAME, 10, "bold"), anchor="w")
        hdr_lbl.pack(side="left")
        close_b = tk.Button(header, text="×", command=self.cancel, bg=BG_CARD, fg=MUTED, bd=0,
                            relief="flat", font=(FONT_NAME, 12), padx=4)
        close_b.pack(side="right")
        header.bind("<ButtonPress-1>", self._drag_start)
        header.bind("<B1-Motion>", self._drag_move)
        hdr_lbl.bind("<ButtonPress-1>", self._drag_start)
        hdr_lbl.bind("<B1-Motion>", self._drag_move)

        # Time row
        trow = tk.Frame(self.top, bg=BG, padx=12, pady=6)
        trow.pack(fill="x")
        self.time_var = tk.StringVar(value=fmt_clock(self.current_t))
        tk.Label(trow, text="时间", bg=BG, fg=MUTED, font=(FONT_NAME, 9)).pack(side="left")
        self.time_entry = tk.Entry(trow, textvariable=self.time_var, width=9, bg=BG_INPUT, fg=FG,
                                   insertbackground=FG, relief="flat", font=(FONT_NAME, 10))
        self.time_entry.pack(side="left", padx=6)
        for lbl, delta in (("-2s", -2), ("-1s", -1), ("+1s", 1)):
            tk.Button(trow, text=lbl, command=lambda d=delta: self.adjust_time(d),
                      bg=BG_CARD, fg=FG, relief="flat", padx=6, pady=2).pack(side="left", padx=2)
        self.status_lbl = tk.Label(trow, text="", bg=BG, fg=MUTED, font=(FONT_NAME, 9))
        self.status_lbl.pack(side="right")

        # Thumbnail
        self.img_frame = tk.Frame(self.top, bg=BG, padx=12)
        self.img_frame.pack(fill="x")
        self.thumb_lbl = tk.Label(self.img_frame, bg="#000000", cursor="hand2")
        self.thumb_lbl.pack()
        self.thumb_lbl.bind("<Button-1>", lambda e: self.preview_big())
        self._tk_thumb = None

        b1 = tk.Frame(self.top, bg=BG, padx=12, pady=4)
        b1.pack(fill="x")
        self.btn_img_toggle = tk.Button(b1, text="去掉图" if self.has_image else "加回图", command=self.toggle_image,
                                        bg=BG_CARD, fg=FG, relief="flat", padx=8)
        self.btn_img_toggle.pack(side="left", padx=2)
        self.btn_recap = tk.Button(b1, text="重截当前画面", command=self.recapture_current,
                                   bg=BG_CARD, fg=FG, relief="flat", padx=8)
        self.btn_recap.pack(side="left", padx=2)
        self.btn_ann = tk.Button(b1, text="画箭头标注", command=self.open_annotator,
                                 bg=BG_CARD, fg=FG, relief="flat", padx=8)
        self.btn_ann.pack(side="left", padx=2)

        # Text input
        tframe = tk.Frame(self.top, bg=BG, padx=12)
        tframe.pack(fill="x")
        self.text = tk.Text(tframe, height=3, wrap="word", bg=BG_INPUT, fg=FG, insertbackground=FG,
                            relief="flat", font=(FONT_NAME, 10), padx=6, pady=6)
        self.text.pack(fill="x")

        # AI output area
        self.ai_frame = tk.Frame(self.top, bg=BG, padx=12, pady=4)
        self.ai_text = tk.Text(self.ai_frame, height=10, wrap="word", bg="#141b2b", fg="#cde0ff",
                               relief="flat", font=(FONT_NAME, 10), padx=8, pady=6)

        # Bottom buttons
        brow = tk.Frame(self.top, bg=BG, padx=12, pady=10)
        brow.pack(fill="x")
        self.btn_save = tk.Button(brow, text="保存 (Enter)", command=self.save_and_close,
                                  bg=ACCENT, fg="white", relief="flat", padx=10, pady=4)
        self.btn_save.pack(side="left", padx=2)
        self.btn_q = tk.Button(brow, text="存为疑问", command=lambda: self.save_and_close(force_q=True),
                               bg=BG_CARD, fg=FG, relief="flat", padx=8, pady=4)
        self.btn_q.pack(side="left", padx=2)
        self.btn_ai = tk.Button(brow, text="当场问 AI", command=self.ask_ai_now,
                                bg="#6d4aff", fg="white", relief="flat", padx=10, pady=4)
        self.btn_ai.pack(side="left", padx=2)
        tk.Button(brow, text="取消 (Esc)", command=self.cancel,
                  bg=BG_CARD, fg=MUTED, relief="flat", padx=8, pady=4).pack(side="right")

        hint = tk.Label(self.top, text="Enter 保存并关闭 · Shift+Enter 换行 · Esc 取消（Esc 也关闭已答完的AI结果）",
                        bg=BG, fg=MUTED, font=(FONT_NAME, 8), pady=4)
        hint.pack()

        self.top.bind("<Return>", lambda e: (self.save_and_close(), "break")[1])
        self.top.bind("<Escape>", lambda e: (self.cancel(), "break")[1])
        self.top.bind("<Shift-KeyPress-Return>", lambda e: None)
        self.text.bind("<Return>", lambda e: (self.save_and_close(), "break")[1])
        self.text.bind("<Shift-Return>", lambda e: self.text.insert("insert", "\n"))
        self.time_entry.bind("<Return>", lambda e: (self.apply_time_text(), "break")[1])
        self.top.protocol("WM_DELETE_WINDOW", self.cancel)

        self.refresh_thumb()
        self._place()
        self.text.focus_set()
        self.top.grab_set()

    def _place(self):
        self.top.update_idletasks()
        st = load_state()
        pos = st.get("popup_pos")
        if pos:
            x, y = pos
        else:
            self.top.update_idletasks()
            w = self.top.winfo_width()
            sw = self.top.winfo_screenwidth()
            x = max(20, sw - w - 48)
            y = 80
        self.top.geometry(f"+{int(x)}+{int(y)}")

    def _drag_start(self, e):
        self._dx = e.x_root - self.top.winfo_x()
        self._dy = e.y_root - self.top.winfo_y()

    def _drag_move(self, e):
        x = max(0, e.x_root - self._dx)
        y = max(0, e.y_root - self._dy)
        self.top.geometry(f"+{x}+{y}")

    def refresh_thumb(self):
        if self.pil_image and self.has_image:
            im = self.pil_image.copy()
            im.thumbnail((340, 190))
            self._tk_thumb = ImageTk.PhotoImage(im)
            self.thumb_lbl.configure(image=self._tk_thumb)
            self.thumb_lbl.pack()
        else:
            self.thumb_lbl.pack_forget()
        self.btn_img_toggle.configure(text="去掉图" if self.has_image else "加回图")

    def toggle_image(self):
        self.has_image = not self.has_image
        self.refresh_thumb()

    def preview_big(self):
        if not self.pil_image:
            return
        top = tk.Toplevel(self.top)
        top.title("原图预览")
        top.attributes("-topmost", True)
        im = self.pil_image.copy()
        im.thumbnail((1400, 900))
        photo = ImageTk.PhotoImage(im)
        lbl = tk.Label(top, image=photo, bg="#000")
        lbl.image = photo
        lbl.pack()

    def _set_busy(self, busy, msg=""):
        st = "disabled" if busy else "normal"
        for b in (self.btn_save, self.btn_q, self.btn_ai, self.btn_ann, self.btn_recap):
            b.configure(state=st)
        self.status_lbl.configure(text=msg)

    def apply_time_text(self):
        self.current_t = parse_clock(self.time_var.get(), self.current_t)
        self.time_var.set(fmt_clock(self.current_t))

    def adjust_time(self, delta):
        new_t = max(0.0, self.current_t + delta)
        self._do_reseek(new_t)

    def recapture_current(self):
        self._do_reseek(self.current_t)

    def _do_reseek(self, new_t):
        if not self.recapture_cb:
            return
        self._set_busy(True, "定位并重截中…")
        def work():
            try:
                t2, img2 = self.recapture_cb(new_t)
                self.manager.post(lambda: self._apply_reseek_ok(t2, img2))
            except Exception as e:
                self.manager.post(lambda: self._set_busy(False, f"重截失败: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _apply_reseek_ok(self, t2, img2):
        self.current_t = t2
        self.time_var.set(fmt_clock(t2))
        self.pil_image = img2
        self.has_image = True
        self.refresh_thumb()
        self._set_busy(False, "已更新画面")

    def open_annotator(self):
        if not self.pil_image:
            return
        im = annotate_image(self.pil_image, parent=self.top)
        if im is not None:
            self.pil_image = im
            self.has_image = True
            self.refresh_thumb()

    def _do_save(self, force_q=None, ai_answer=None, ai_model=""):
        if self.saved_info is not None:
            if ai_answer and self.store:
                self.store.write_ai_answer(self.saved_info["note_key"], self.saved_info["item_id"], ai_answer, ai_model)
            return self.saved_info

        self.apply_time_text()
        is_q = self.is_question if force_q is None else force_q
        text = self.text.get("1.0", "end").strip()
        img_bytes = None
        if self.pil_image and self.has_image:
            img_bytes = potplayer.image_to_jpeg_bytes(self.pil_image)

        rel = None
        if self.source_type == "local" and self.abs_path:
            cfg = load_config()
            root = (cfg.get("video_root") or "").strip()
            ap = Path(self.abs_path)
            rel = ap.name
            if root:
                try:
                    rel = ap.resolve().relative_to(Path(root).resolve()).as_posix()
                except ValueError:
                    rel = ap.name
            rel = rel.replace("\\", "/")

        sub_ctx = ""
        if self.source_type == "local" and self.abs_path:
            try:
                sub_ctx = local_subtitle_context(self.abs_path, self.current_t)
            except Exception:
                sub_ctx = ""

        self.saved_info = self.store.append_item(
            self.source_type, self.title, self.current_t, text=text, image_bytes=img_bytes,
            is_question=is_q, rel=rel, canonical_url=self.canonical_url,
            subtitle_snippet=sub_ctx, ai_answer=ai_answer, ai_model=ai_model,
        )
        if self.source_type == "local":
            nk = self.saved_info["note_key"]
            if self.abs_path:
                potplayer.cache_local_abs_path(nk, self.abs_path)
        return self.saved_info

    def save_and_close(self, force_q=None):
        try:
            self._do_save(force_q=force_q)
            self.close_popup(resume=True)
        except Exception as e:
            self._set_busy(False, f"保存失败: {str(e)[:40]}")

    def ask_ai_now(self):
        cfg = load_config()
        text = self.text.get("1.0", "end").strip()
        question = text or "老师此刻在做什么操作？请分析涉及的快捷键或功能参数。"
        sub_ctx = ""
        if self.source_type == "local" and self.abs_path:
            try:
                sub_ctx = local_subtitle_context(self.abs_path, self.current_t)
            except Exception:
                pass
        img_bytes = potplayer.image_to_jpeg_bytes(self.pil_image) if (self.pil_image and self.has_image) else None

        try:
            info = self._do_save(force_q=True)
        except Exception as e:
            self._set_busy(False, f"先保存笔记失败: {str(e)[:40]}")
            return

        self._set_busy(True, "AI 思考中…")
        self.ai_frame.pack(fill="x")
        self.ai_text.pack(fill="x")
        self.ai_text.configure(state="normal")
        self.ai_text.delete("1.0", "end")
        self.ai_text.insert("end", "正在让 AI 看截图和字幕分析…")

        def work():
            try:
                ans, model = ask_about_note(
                    cfg["ai"], question, image_bytes_or_path=img_bytes,
                    subtitle_context=sub_ctx, video_title=self.title, time_str=fmt_clock(self.current_t),
                )
                self.manager.post(lambda: self._on_ai_done(ans, model))
            except Exception as e:
                self.manager.post(lambda: self._on_ai_err(str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _on_ai_done(self, ans, model):
        self.ai_answer, self.ai_model = ans, model
        self.store.write_ai_answer(self.saved_info["note_key"], self.saved_info["item_id"], ans, model)
        self.ai_text.configure(state="normal")
        self.ai_text.delete("1.0", "end")
        self.ai_text.insert("end", ans)
        self.ai_text.configure(state="disabled")
        self.btn_save.configure(text="看完关闭并继续 (Esc/Enter)")
        self._set_busy(False, "AI 解答已写入笔记")

    def _on_ai_err(self, err):
        self.ai_text.configure(state="normal")
        self.ai_text.delete("1.0", "end")
        self.ai_text.insert("end", "AI 请求失败：" + err)
        self.ai_text.configure(state="disabled")
        self._set_busy(False, "AI 请求失败")

    def cancel(self):
        # If AI answer arrived or note already saved, just close & resume without deleting saved content
        self.close_popup(resume=True)

    def close_popup(self, resume=True):
        if self.closed:
            return
        self.closed = True
        try:
            pos = (self.top.winfo_x(), self.top.winfo_y())
            st = load_state()
            st["popup_pos"] = pos
            save_state(st)
        except Exception:
            pass
        try:
            self.top.grab_release()
            self.top.destroy()
        except Exception:
            pass
        self.manager.current_popup = None
        cfg = load_config()
        if resume and cfg.get("resume_after_popup", True) and self.was_playing:
            try:
                potplayer.toggle_play_pause()
            except Exception:
                pass
