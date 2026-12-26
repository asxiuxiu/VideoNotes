import io
from pathlib import Path

from PIL import Image

from .config import load_config, load_state, save_state


def image_to_jpeg_bytes(img, quality=92):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def resolve_local_path(rel, vid_id=None):
    cfg = load_config()
    candidates = []
    if rel:
        rel_norm = rel.replace("\\", "/")
        root = (cfg.get("video_root") or "").strip()
        if root:
            candidates.append(Path(root) / rel_norm)
        p_abs = Path(rel)
        if p_abs.is_absolute() and p_abs.is_file():
            candidates.append(p_abs)
        for p in candidates:
            if p.is_file():
                return str(p.resolve())

        state = load_state()
        cached = state.get("local_paths", {}).get(vid_id) if vid_id else None
        if cached and Path(cached).is_file():
            return str(Path(cached))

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
