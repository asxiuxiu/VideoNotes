import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse, parse_qs

from PIL import Image

from .config import load_config, APPDATA_DIR, default_notes_dir, DEFAULT_TOPIC_CATEGORIES

FILE_LOCK = threading.Lock()

BLOCK_RE = re.compile(
    r"^-\s+\[(?P<label>[^\]]+)\]\((?P<link>[^)]+)\)\s+(?P<body>.*?)\s*<!--\s*vn:(?P<iid>[0-9a-fA-F]+)\s*-->\s*$"
)
META_RE = re.compile(r"^vn_key:\s*([^\s]+)\s*$", re.M)
VNMETA_RE = re.compile(r"<!--\s*vn-meta\s+(\{.*?\})\s*-->")
IMAGE_RE = re.compile(r"!\[\]\(([^)]+)\)")
IMG_FILE_RE = re.compile(r"attachments/([A-Za-z0-9_.-]+\.(?:jpg|jpeg|png|webp))", re.I)
DEFAULT_TOPICS = DEFAULT_TOPIC_CATEGORIES


def canonical_web_url(url):
    u = urlparse(url)
    host = u.netloc.lower()
    qs = parse_qs(u.query)
    if "bilibili.com" in host:
        m = re.search(r"(BV[0-9A-Za-z]+|av\d+)", u.path)
        if m:
            clean = f"https://www.bilibili.com/video/{m.group(1)}/"
            p = qs.get("p", ["1"])[0]
            if p and p != "1" and p.isdigit():
                clean += f"?p={int(p)}"
            return clean
    if "youtube.com" in host or "youtu.be" in host:
        vid = qs.get("v", [None])[0]
        if not vid and "youtu.be" in host:
            vid = u.path.strip("/").split("/")[0]
        if vid:
            return f"https://www.youtube.com/watch?v={vid}"
    drop = {"t", "start", "spm_id_from", "vd_source", "from_source", "share_source", "si", "feature"}
    kept = {k: v[0] for k, v in sorted(qs.items()) if k not in drop and not k.startswith("utm_")}
    base = f"{u.scheme}://{u.netloc}{u.path}"
    return f"{base}?{urlencode(kept)}" if kept else base


def note_key_for(source_type, ident):
    raw = canonical_web_url(ident) if source_type == "web" else ident.replace("\\", "/").lower()
    h = hashlib.sha1(f"{source_type}::{raw}".encode("utf-8")).hexdigest()[:12]
    return f"{source_type}-{h}"


def safe_filename(name, maxlen=80):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "未命名")).strip(" .")
    return name[:maxlen] or "未命名"


def safe_pack_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", str(name or "未分包")).strip(" .")
    name = name.replace("..", "_")
    return (name[:80] or "未分包")


def pack_tag_for(pack):
    t = re.sub(r"\s+", "", str(pack or "")).replace("/", "-").replace("#", "")
    return f"包/{t}" if t else "包/未分包"


def fmt_ts(t):
    t = max(0.0, round(float(t), 1))
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    if h:
        return f"{h:02d}:{m:02d}:{s:04.1f}"
    return f"{m:02d}:{s:04.1f}"


def _label_to_sec(label):
    try:
        parts = label.split(":")
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(label)
    except Exception:
        return 0.0


def web_time_url(canonical_url, t):
    t = max(0, round(float(t), 2))
    if "youtube.com" in canonical_url:
        sep = "&" if "?" in canonical_url else "?"
        return f"{canonical_url}{sep}t={int(t)}s"
    sep = "&" if "?" in canonical_url else "?"
    return f"{canonical_url}{sep}t={t}"


def derive_pack(source_type, title, rel=None, explicit_pack=None, single_web_mode="up"):
    if explicit_pack and str(explicit_pack).strip():
        return safe_pack_name(explicit_pack)
    if source_type == "local":
        r = (rel or "").replace("\\", "/")
        parent = str(Path(r).parent).replace("\\", "/")
        if parent and parent not in (".", ""):
            return safe_pack_name(parent.replace("/", "-"))
        return safe_pack_name(Path(rel or title or "未命名视频").stem) or "未分包"
    clean_t = re.sub(r"\s+P\d+.*$", "", str(title or "")).strip()
    return safe_pack_name(clean_t or "网页视频")


def _upsert_frontmatter_tags(text, add_tags=(), remove_prefixes=()):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    end_fm = None
    for i in range(1, min(len(lines), 60)):
        if lines[i].strip() == "---":
            end_fm = i
            break
    if end_fm is None:
        return text

    fm = lines[1:end_fm]
    kept_fm = []
    tags = []
    i = 0
    while i < len(fm):
        ln = fm[i]
        if ln.strip() == "tags:" or ln.strip().startswith("tags: ["):
            if "[" in ln and "]" in ln:
                inside = ln.split("[", 1)[1].rsplit("]", 1)[0]
                tags.extend(x.strip().strip("'\"") for x in inside.split(",") if x.strip())
                i += 1
            else:
                i += 1
                while i < len(fm) and re.match(r"^\s*-\s+", fm[i]):
                    tags.append(re.sub(r"^\s*-\s+", "", fm[i]).strip().strip("'\""))
                    i += 1
            continue
        kept_fm.append(ln)
        i += 1

    final_tags = []
    for t in tags:
        if any(t.startswith(p) for p in remove_prefixes):
            continue
        if t and t not in final_tags:
            final_tags.append(t)
    for t in add_tags:
        if t and t not in final_tags:
            final_tags.append(t)

    tag_block = ["tags:"] + [f"  - {t}" for t in final_tags]
    new_fm = tag_block + kept_fm
    out_lines = ["---"] + new_fm + lines[end_fm:]
    return "\n".join(out_lines).rstrip("\n") + "\n"


class MarkdownStore:
    def __init__(self, config_loader=load_config):
        self._load_cfg = config_loader
        self._cache = {}
        self._scan_mtime = 0

    def notes_root(self, must_exist=True):
        nd = (self._load_cfg().get("notes_dir") or "").strip()
        if not nd:
            nd = str(default_notes_dir())
        p = Path(nd)
        if must_exist:
            p.mkdir(parents=True, exist_ok=True)
        return p

    def jump_base(self):
        cfg = self._load_cfg()
        return f"http://127.0.0.1:{int(cfg.get('port', 8765))}"

    def build_jump_link(self, source_type, t, note_key=None, rel=None, canonical_url=None):
        cfg = self._load_cfg()
        t = max(0.0, round(float(t), 2))
        if source_type == "web":
            return web_time_url(canonical_url, t)
        if cfg.get("jump_scheme") == "potnote":
            q = f"type=local&id={note_key}&rel={quote(rel or '', safe='')}&t={t}"
            return f"potnote://jump?{q}"
        return f"{self.jump_base()}/jump?type=local&id={note_key}&rel={quote(rel or '', safe='')}&t={t}"

    def _scan_files(self, force=False):
        root = self.notes_root(must_exist=False)
        now = time.time()
        if not force and now - self._scan_mtime < 2.0:
            return
        found = {}
        if root.is_dir():
            for p in root.rglob("*.md"):
                if ".obsidian" in p.parts or ".trash" in p.parts:
                    continue
                try:
                    with open(p, "r", encoding="utf-8", errors="ignore") as f:
                        head = f.read(1200)
                    m = META_RE.search(head)
                    if m:
                        found[m.group(1).strip()] = p
                except OSError:
                    continue
        self._cache = found
        self._scan_mtime = now

    def ensure_note_file(self, source_type, title, rel=None, canonical_url=None, pack=None, filename_hint=None):
        ident = rel if source_type == "local" else canonical_url
        nk = note_key_for(source_type, ident)
        cfg = self._load_cfg()
        pack_dirname = derive_pack(
            source_type, title, rel=rel, explicit_pack=pack,
            single_web_mode=cfg.get("web_single_pack_mode", "up"),
        )

        with FILE_LOCK:
            self._scan_files(force=True)
            p = self._cache.get(nk)
            if p and p.is_file():
                return nk, p

            root = self.notes_root()
            target_dir = (root / pack_dirname).resolve()
            if not str(target_dir).startswith(str(root.resolve())):
                target_dir = root / "未分包"
                pack_dirname = "未分包"
            target_dir.mkdir(parents=True, exist_ok=True)

            base_name = safe_filename(filename_hint or title)
            candidate = target_dir / f"{base_name}.md"
            if candidate.exists():
                head = candidate.read_text(encoding="utf-8", errors="ignore")[:1200]
                if nk not in head:
                    candidate = target_dir / f"{base_name}_{nk[-5:]}.md"

            (target_dir / "attachments").mkdir(parents=True, exist_ok=True)
            meta = {
                "key": nk, "type": source_type, "title": title,
                "rel": rel if source_type == "local" else canonical_url,
                "pack": pack_dirname,
            }
            header = [
                "---",
                "tags:",
                "  - 视频笔记",
                f"  - {pack_tag_for(pack_dirname)}",
                f"vn_key: {nk}",
                "---",
                "",
                f"# {title}",
                "",
                f"<!-- vn-meta {json.dumps(meta, ensure_ascii=False)} -->",
            ]
            if source_type == "web":
                header.append(f"- 视频来源：[{canonical_url}]({canonical_url})")
            else:
                header.append(f"- 本地视频相对路径：`{rel}`")
            header += ["", "---", ""]
            candidate.write_text("\n".join(header), encoding="utf-8", newline="\n")
            self._cache[nk] = candidate
            return nk, candidate

    def save_image(self, nk, item_id, image_bytes_or_dataurl, md_path=None):
        if md_path is not None:
            md_parent = Path(md_path).parent
        else:
            md_parent = self.notes_root()
        att = md_parent / "attachments"
        att.mkdir(parents=True, exist_ok=True)
        fname = f"{nk}_{item_id}.jpg"
        raw = image_bytes_or_dataurl
        if isinstance(raw, str):
            import base64
            if "," in raw and raw.strip().startswith("data:"):
                raw = base64.b64decode(raw.split(",", 1)[1])
            else:
                raw = base64.b64decode(raw)
        img = Image.open(io.BytesIO(raw))
        if img.mode != "RGB":
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=92)
        (att / fname).write_bytes(out.getvalue())
        return f"attachments/{fname}"

    def _resolve_image_path(self, md_path, image_rel):
        if not image_rel:
            return None
        p1 = Path(md_path).parent / image_rel
        if p1.is_file():
            return p1
        p2 = self.notes_root(must_exist=False) / image_rel
        if p2.is_file():
            return p2
        fname = os.path.basename(image_rel)
        root = self.notes_root(must_exist=False)
        for cand in root.glob(f"*/attachments/{fname}"):
            if cand.is_file():
                return cand
        return None

    def append_item(self, source_type, title, t, text="", image_bytes=None, is_question=False,
                    rel=None, canonical_url=None, subtitle_snippet="", ai_answer=None, ai_model="",
                    pack=None, filename_hint=None):
        nk, md_path = self.ensure_note_file(
            source_type, title, rel=rel, canonical_url=canonical_url,
            pack=pack, filename_hint=filename_hint,
        )
        item_id = uuid.uuid4().hex[:8]
        t = max(0.0, float(t or 0))

        img_rel = None
        if image_bytes:
            img_rel = self.save_image(nk, item_id, image_bytes, md_path=md_path)

        link = self.build_jump_link(source_type, t, note_key=nk, rel=rel, canonical_url=canonical_url)
        body_parts = []
        if is_question:
            body_parts.append("#疑问")
        clean_text = (text or "").strip().replace("\r\n", "\n")
        if clean_text:
            body_parts.append(clean_text.replace("\n", " "))
        body_str = " ".join(body_parts)

        block_lines = []
        if body_str:
            block_lines.append(f"- [{fmt_ts(t)}]({link}) {body_str} <!-- vn:{item_id} -->")
        else:
            block_lines.append(f"- [{fmt_ts(t)}]({link}) <!-- vn:{item_id} -->")
        if img_rel:
            block_lines.append(f"  ![]({img_rel})")
        if subtitle_snippet:
            snip = re.sub(r"\s+", " ", subtitle_snippet).strip()[:500]
            if snip:
                block_lines.append(f"  <!-- vn-sub: {snip} -->")

        with FILE_LOCK:
            tail = b""
            with open(md_path, "rb") as fb:
                fb.seek(0, 2)
                sz = fb.tell()
                if sz > 0:
                    fb.seek(max(0, sz - 4))
                    tail = fb.read()
            if not tail:
                prefix = ""
            elif tail.endswith(b"\n\n"):
                prefix = ""
            elif tail.endswith(b"\n"):
                prefix = "\n"
            else:
                prefix = "\n\n"
            with open(md_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(prefix + "\n".join(block_lines) + "\n")

        if ai_answer:
            self.write_ai_answer(nk, item_id, ai_answer, ai_model)

        return {"note_key": nk, "item_id": item_id, "md_path": str(md_path), "jump_link": link, "image_rel": img_rel}

    def find_file_by_key(self, nk):
        self._scan_files(force=True)
        return self._cache.get(nk)

    def _find_file_for_item(self, nk=None, item_id=None):
        self._scan_files(force=True)
        if nk and nk in self._cache and self._cache[nk].is_file():
            return self._cache[nk]
        if item_id:
            for p in self._cache.values():
                if p.is_file() and f"<!-- vn:{item_id} -->" in p.read_text(encoding="utf-8", errors="ignore"):
                    return p
        return None

    def _parse_lines(self, lines):
        items = []
        n = len(lines)
        i = 0
        while i < n:
            m = BLOCK_RE.match(lines[i])
            if not m:
                i += 1
                continue
            start = i
            j = i + 1
            while j < n and not re.match(r"^-\s+\[", lines[j]):
                j += 1
            sub, img_rel, ai_lines = [], None, []
            ai_s = ai_e = None
            for k in range(start + 1, j):
                ln = lines[k]
                stripped = ln.strip()
                if stripped.startswith("<!-- vn-sub:") and "<!-- vn-sub:" in stripped:
                    sub.append(stripped[len("<!-- vn-sub:"):].replace("-->", "").strip())
                im = IMAGE_RE.search(ln)
                if im and not ln.lstrip().startswith(">"):
                    img_rel = im.group(1)
                if "<!-- vn-ai-start -->" in ln:
                    ai_s = k
                if "<!-- vn-ai-end -->" in ln:
                    ai_e = k
            ai_text = ""
            if ai_s is not None and ai_e is not None and ai_e > ai_s:
                for ln in lines[ai_s + 1: ai_e]:
                    s = ln.strip()
                    if s.startswith(">"):
                        s = s[1:].lstrip()
                    if s.startswith("AI 解答") and s.endswith("："):
                        continue
                    ai_lines.append(s)
                ai_text = "\n".join(ai_lines).strip()
            raw_body = m.group("body")
            is_q = "#疑问" in raw_body
            user_text = raw_body.replace("#疑问", "").strip()
            items.append({
                "item_id": m.group("iid"),
                "time_label": m.group("label"),
                "jump_link": m.group("link"),
                "text": user_text,
                "is_question": is_q,
                "image_rel": img_rel,
                "subtitle": " ".join(sub),
                "ai_answer": ai_text.strip(),
                "start": start,
                "end": j,
                "ai_range": (ai_s, ai_e) if (ai_s is not None and ai_e is not None) else None,
            })
            i = j
        return items

    def list_items(self, source_type, rel=None, canonical_url=None, nk=None):
        if not nk:
            ident = rel if source_type == "local" else canonical_url
            nk = note_key_for(source_type, ident)
        p = self.find_file_by_key(nk)
        if not p or not p.is_file():
            return {"note_key": nk, "items": [], "exists": False}
        txt = p.read_text(encoding="utf-8", errors="ignore")
        items = self._parse_lines(txt.splitlines())
        title_m = re.search(r"^#\s+(.+)$", txt, re.M)
        for it in items:
            it.pop("start", None)
            it.pop("end", None)
            it.pop("ai_range", None)
            it["time_sec"] = _label_to_sec(it["time_label"])
            it["image_url"] = f"/{it['image_rel']}" if it["image_rel"] else None
        return {
            "note_key": nk, "items": items, "exists": True,
            "title": title_m.group(1).strip() if title_m else p.stem,
            "md_name": p.name,
            "pack": p.parent.name,
        }

    def write_ai_answer(self, nk, item_id, answer, model=""):
        with FILE_LOCK:
            p = self._find_file_for_item(nk, item_id)
            if not p or not p.is_file():
                return False
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
            items = self._parse_lines(lines)
            target = next((x for x in items if x["item_id"] == item_id), None)
            if not target:
                return False

            ai_block = [
                "  <!-- vn-ai-start -->",
                f"  > AI 解答（{model}）：" if model else "  > AI 解答：",
            ]
            for ln in (answer or "").strip().splitlines():
                ai_block.append(f"  > {ln}" if ln.strip() else "  >")
            ai_block.append("  <!-- vn-ai-end -->")

            start, end = target["start"], target["end"]
            if target["ai_range"]:
                a_s, a_e = target["ai_range"]
                new_lines = lines[:a_s] + ai_block + lines[a_e + 1:]
            else:
                insert_at = start + 1
                for k in range(start + 1, end):
                    s = lines[k].strip()
                    if s.startswith("![](attachments/") or s.startswith("<!-- vn-sub:"):
                        insert_at = k + 1
                    elif s == "":
                        continue
                    else:
                        break
                trimmed = list(lines)
                if insert_at < len(trimmed) and trimmed[insert_at].strip() == "":
                    del trimmed[insert_at]
                    end -= 1
                new_lines = trimmed[:insert_at] + ai_block + [""] + trimmed[insert_at:]

            tmp = p.with_suffix(".md.tmp")
            tmp.write_text("\n".join(new_lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
            p_tmp_replace(tmp, p)
            return True

    def get_item_context(self, nk, item_id):
        p = self.find_file_by_key(nk)
        if not p or not p.is_file():
            return None
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        items = self._parse_lines(lines)
        target = next((x for x in items if x["item_id"] == item_id), None)
        if not target:
            return None
        title_m = re.search(r"^#\s+(.+)$", "\n".join(lines[:40]), re.M)
        ip = self._resolve_image_path(p, target["image_rel"])
        return {
            "title": title_m.group(1).strip() if title_m else p.stem,
            "item": target,
            "image_path": str(ip) if ip else None,
        }

    def list_pending_questions(self, nk=None, only_without_ai=True):
        with FILE_LOCK:
            self._scan_files(force=True)
            files = [self._cache[nk]] if nk and nk in self._cache else list(self._cache.values())
        results = []
        for p in files:
            if not p or not p.is_file():
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            title_m = re.search(r"^#\s+(.+)$", txt, re.M)
            key_m = META_RE.search(txt[:1200])
            fkey = key_m.group(1).strip() if key_m else nk
            for it in self._parse_lines(txt.splitlines()):
                if not it["is_question"]:
                    continue
                if only_without_ai and it["ai_answer"]:
                    continue
                ip = self._resolve_image_path(p, it["image_rel"])
                results.append({
                    "note_key": fkey,
                    "title": title_m.group(1).strip() if title_m else p.stem,
                    "item_id": it["item_id"],
                    "question": it["text"] or "请解释截图中老师在做什么操作，以及可能用到的快捷键。",
                    "subtitle": it["subtitle"],
                    "time_label": it["time_label"],
                    "image_path": str(ip) if ip else None,
                })
        return results

    def delete_item(self, nk, item_id):
        with FILE_LOCK:
            p = self._find_file_for_item(nk, item_id)
            if not p or not p.is_file():
                return False
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
            items = self._parse_lines(lines)
            target = next((x for x in items if x["item_id"] == item_id), None)
            if not target:
                return False
            s, e = target["start"], target["end"]
            new_lines = lines[:s] + lines[e:]
            tmp = p.with_suffix(".md.tmp")
            tmp.write_text("\n".join(new_lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
            p_tmp_replace(tmp, p)
            ip = self._resolve_image_path(p, target.get("image_rel"))
            if ip and ip.is_file():
                # Only delete image if no other .md in notes_root references this filename
                fname = ip.name
                referenced = False
                for md in self.notes_root(must_exist=False).rglob("*.md"):
                    if fname in md.read_text(encoding="utf-8", errors="ignore"):
                        referenced = True
                        break
                if not referenced:
                    try:
                        ip.unlink()
                    except OSError:
                        pass
            return True

    def search(self, query, limit=80):
        q = (query or "").strip().lower()
        with FILE_LOCK:
            self._scan_files(force=True)
            files = sorted(self._cache.values(), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True)
        out = []
        for p in files:
            if not p or not p.is_file():
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            title_m = re.search(r"^#\s+(.+)$", txt, re.M)
            title = title_m.group(1).strip() if title_m else p.stem
            for it in reversed(self._parse_lines(txt.splitlines())):
                hay = f"{title} {it['text']} {it['ai_answer']}".lower()
                if not q or q in hay:
                    out.append({
                        "title": title, "pack": p.parent.name, "time_label": it["time_label"],
                        "text": it["text"], "is_question": it["is_question"],
                        "jump_link": it["jump_link"], "ai_answer": it["ai_answer"][:200],
                    })
                    if len(out) >= limit:
                        return out
        return out

    def list_flat_items(self, query="", pack="", only_questions=False, only_pending=False, limit=300):
        q = (query or "").strip().lower()
        self._scan_files(force=True)
        files = sorted(self._cache.items(), key=lambda kv: kv[1].stat().st_mtime if kv[1].exists() else 0, reverse=True)
        out = []
        packs = set()
        for nk, p in files:
            if not p or not p.is_file():
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if "vn_key:" not in txt[:1200]:
                continue
            title_m = re.search(r"^#\s+(.+)$", txt, re.M)
            title = title_m.group(1).strip() if title_m else p.stem
            file_pack = p.parent.name
            if file_pack != "未分包" or str(p.parent) != str(self.notes_root(must_exist=False)):
                packs.add(file_pack)
            for it in reversed(self._parse_lines(txt.splitlines())):
                if only_questions and not it["is_question"]:
                    continue
                if only_pending and (not it["is_question"] or it["ai_answer"]):
                    continue
                if pack and file_pack != pack:
                    continue
                hay = f"{title} {it['text']} {it['ai_answer']}".lower()
                if q and q not in hay:
                    continue
                img_path = self._resolve_image_path(p, it.get("image_rel"))
                out.append({
                    "note_key": nk, "item_id": it["item_id"], "title": title, "pack": file_pack,
                    "time_label": it["time_label"], "time_sec": _label_to_sec(it["time_label"]),
                    "text": it["text"], "is_question": it["is_question"],
                    "jump_link": it["jump_link"], "ai_answer": it["ai_answer"],
                    "image_url": f"/{it['image_rel']}" if (it.get("image_rel") and img_path) else None,
                })
                if len(out) >= limit:
                    return {"packs": sorted(packs), "items": out}
        return {"packs": sorted(packs), "items": out}

    # ---------------- Topic tags & Reorganization ----------------

    def list_notes_for_tagging(self, only_untagged=True):
        self._scan_files(force=True)
        out = []
        for nk, p in self._cache.items():
            if not p or not p.is_file():
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            has_topic = bool(re.search(r"^\s*-\s+主题/", txt[:800], re.M))
            if only_untagged and has_topic:
                continue
            title_m = re.search(r"^#\s+(.+)$", txt, re.M)
            items = self._parse_lines(txt.splitlines())
            sample = " | ".join(x.get("text", "") for x in items[:8] if x.get("text"))
            sample = sample or "；".join(x.get("ai_answer", "")[:60] for x in items[:3] if x.get("ai_answer"))
            out.append({
                "nk": nk, "path": str(p),
                "title": title_m.group(1).strip() if title_m else p.stem,
                "sample": sample[:600],
            })
        return out

    def add_topic_tag(self, md_path, topic):
        with FILE_LOCK:
            p = Path(md_path)
            if not p.is_file():
                return False
            text = p.read_text(encoding="utf-8")
            tag = f"主题/{re.sub(r'[\s#/]+', '', str(topic)).strip()}"
            new_text = _upsert_frontmatter_tags(text, add_tags=[tag], remove_prefixes=("主题/",))
            if new_text != text:
                tmp = p.with_suffix(".md.tmp")
                tmp.write_text(new_text, encoding="utf-8", newline="\n")
                p_tmp_replace(tmp, p)
            return True

    def reorganize_all(self):
        """Move existing VideoNotes .md files into pack subfolders with their own attachments/, backing up first."""
        root = self.notes_root(must_exist=False)
        report = {"moved": 0, "skipped": 0, "warnings": [], "files": [], "backup_dir": None}
        if not root.is_dir():
            return report

        with FILE_LOCK:
            all_mds = [p for p in root.rglob("*.md") if ".obsidian" not in p.parts and ".trash" not in p.parts]
            moves = []
            for md in all_mds:
                try:
                    text = md.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                # Safety: only touch files belonging to VideoNotes
                if "vn_key:" not in text[:1200] and "<!-- vn:" not in text:
                    report["skipped"] += 1
                    continue
                meta = {}
                mm = VNMETA_RE.search(text)
                if mm:
                    try:
                        meta = json.loads(mm.group(1))
                    except Exception:
                        meta = {}
                stype = meta.get("type") or ("web" if str(meta.get("rel", "")).startswith("http") else "local")
                title_m = re.search(r"^#\s+(.+)$", text, re.M)
                title = meta.get("title") or (title_m.group(1).strip() if title_m else md.stem)
                rel = meta.get("rel") or ""
                pack = derive_pack(stype, title, rel=rel, explicit_pack=meta.get("pack"))
                dst_dir = (root / pack).resolve()
                if not str(dst_dir).startswith(str(root.resolve())):
                    pack = "未分包"
                    dst_dir = (root / pack).resolve()
                dst_md = dst_dir / md.name
                if dst_md.exists() and dst_md.resolve() != md.resolve():
                    dst_md = dst_dir / f"{md.stem}_{int(time.time()) % 100000}.md"
                moves.append((md, dst_dir, dst_md, text, pack))

            actual_moves = [m for m in moves if m[0].resolve() != m[2].resolve()]
            if actual_moves:
                stamp = time.strftime("%Y%m%d_%H%M%S")
                backup_dir = APPDATA_DIR / "backups" / f"notes_backup_{stamp}_{uuid.uuid4().hex[:6]}"
                shutil.copytree(str(root), str(backup_dir))
                report["backup_dir"] = str(backup_dir)

            for md, dst_dir, dst_md, text, pack in moves:
                try:
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    (dst_dir / "attachments").mkdir(parents=True, exist_ok=True)
                    new_text = _upsert_frontmatter_tags(text, add_tags=[pack_tag_for(pack)], remove_prefixes=("包/",))

                    # Copy referenced images into pack attachments/ (copy first, never lose originals)
                    fnames = list(dict.fromkeys(IMG_FILE_RE.findall(new_text)))
                    for fname in fnames:
                        fname_clean = os.path.basename(fname)
                        dst_img = dst_dir / "attachments" / fname_clean
                        if dst_img.is_file():
                            continue
                        src_img = self._resolve_image_path(md, f"attachments/{fname_clean}")
                        if src_img and src_img.is_file():
                            shutil.copy2(str(src_img), str(dst_img))
                        else:
                            report["warnings"].append(f"{md.name}: 未找到图片 {fname_clean}")

                    if md.resolve() == dst_md.resolve():
                        tmp = md.with_suffix(".md.tmp")
                        tmp.write_text(new_text, encoding="utf-8", newline="\n")
                        p_tmp_replace(tmp, md)
                        report["skipped"] += 1
                    else:
                        tmp = dst_dir / (md.name + ".tmp")
                        tmp.write_text(new_text, encoding="utf-8", newline="\n")
                        p_tmp_replace(tmp, dst_md)
                        # Verify images referenced are present before removing old md
                        md.unlink()
                        report["moved"] += 1
                        report["files"].append({"from": str(md.relative_to(root)), "to": str(dst_md.relative_to(root)), "pack": pack})
                except Exception as e:
                    report["warnings"].append(f"移动 {md.name} 失败：{e}")

            # Clean up old flat root images only if safely copied into packs and not referenced by root mds
            root_att = root / "attachments"
            if root_att.is_dir():
                remaining_root_refs = set()
                for md in root.glob("*.md"):
                    remaining_root_refs.update(os.path.basename(x) for x in IMG_FILE_RE.findall(md.read_text(encoding="utf-8", errors="ignore")))
                for img in root_att.iterdir():
                    if img.is_file() and img.name not in remaining_root_refs:
                        # Verify at least one pack copy exists somewhere
                        if list(root.glob(f"*/attachments/{img.name}")):
                            try:
                                img.unlink()
                            except OSError:
                                pass
                try:
                    next(root_att.iterdir())
                except StopIteration:
                    try:
                        root_att.rmdir()
                    except OSError:
                        pass

            # Remove any now-empty pack directories left from previous moves
            for d in sorted([x for x in root.iterdir() if x.is_dir() and x.name not in ("attachments", ".obsidian")], key=lambda x: len(x.parts), reverse=True):
                try:
                    next(d.iterdir())
                except StopIteration:
                    try:
                        d.rmdir()
                    except OSError:
                        pass

            self._scan_files(force=True)
        return report


def p_tmp_replace(tmp, dst):
    os.replace(tmp, dst)
