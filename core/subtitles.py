import re
from pathlib import Path

TIME_RE = re.compile(r"(\d{1,3}):(\d{2})(?:[,.](\d{1,3}))?")


def to_seconds(hms):
    parts = [int(p) for p in hms.strip().split(":")]
    if len(parts) == 3:
        h, m, s = parts
        return h * 3600 + m * 60 + s
    if len(parts) == 2:
        m, s = parts
        return m * 60 + s
    return float(parts[0])


def parse_srt(text):
    text = text.lstrip("\ufeff")
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    entries = []
    for b in blocks:
        lines = b.strip().splitlines()
        if len(lines) < 2:
            continue
        time_idx = 0 if "-->" in lines[0] else 1
        if time_idx >= len(lines) or "-->" not in lines[time_idx]:
            continue
        parts = lines[time_idx].split("-->")
        m1, m2 = TIME_RE.search(parts[0]), TIME_RE.search(parts[1])
        if not m1 or not m2:
            continue
        def conv(m):
            ms = int((m.group(3) or "0").ljust(3, "0")[:3])
            mm = int(m.group(1))
            ss = int(m.group(2))
            # handle 00:01:23 vs 01:23 by checking if colons >= 2
            nums = parts[0].strip().split(",")[0].split(".")[0].split(":")
            if len(nums) == 3:
                return int(nums[0]) * 3600 + int(nums[1]) * 60 + int(nums[2]) + ms / 1000.0
            return mm * 60 + ss + ms / 1000.0
        start, end = conv(m1), conv(m2)
        content = []
        for ln in lines[time_idx + 1:]:
            ln = re.sub(r"<[^>]+>", "", ln).strip()
            if ln:
                content.append(ln)
        if content:
            entries.append((start, end, " ".join(content)))
    return entries


def fmt_mmss(sec):
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def context_from_entries(entries, t, window=30.0, max_chars=1200):
    lo, hi = t - window, t + window
    lines = []
    prev = None
    for start, end, txt in entries:
        if end < lo or start > hi:
            continue
        if txt == prev:
            continue
        lines.append(f"[{fmt_mmss(start)}] {txt}")
        prev = txt
    out = "\n".join(lines)
    return out[:max_chars]


def find_srt_file(video_path):
    vp = Path(video_path)
    parent = vp.parent
    if not parent.is_dir():
        return None
    stem = vp.stem.lower()
    exact = vp.with_suffix(".srt")
    if exact.is_file():
        return exact
    candidates = []
    try:
        for f in parent.glob("*.srt"):
            name = f.stem.lower()
            if name.startswith(stem) or stem.startswith(name[: max(4, len(name) - 4)]):
                candidates.append(f)
    except OSError:
        return None
    if candidates:
        candidates.sort(key=lambda f: len(f.name))
        return candidates[0]
    return None


def local_subtitle_context(video_path, t, window=30.0):
    srt = find_srt_file(video_path)
    if not srt:
        return ""
    raw = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            raw = srt.read_text(encoding=enc)
            break
        except UnicodeDecodeError:
            continue
    if raw is None:
        return ""
    entries = parse_srt(raw)
    return context_from_entries(entries, t, window)
