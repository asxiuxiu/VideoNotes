"""Sync the bundled browser extension into a stable per-user folder so Chrome/Edge can load it unpacked."""
import os
import shutil
from pathlib import Path

from .config import APPDATA_DIR

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_MANAGED_FILES = ("manifest.json", "background.js", "content.js", "popup.html", "popup.js")


def extension_dest_dir() -> Path:
    custom = (os.environ.get("VIDEONOTES_EXTENSION_DIR") or "").strip()
    return Path(custom) if custom else (APPDATA_DIR / "extension")


def extension_source_dir() -> Path:
    for cand in (
        os.environ.get("VIDEONOTES_EXTENSION_SRC"),
        str(PROJECT_ROOT / "extension"),
    ):
        if cand and (Path(cand) / "manifest.json").is_file():
            return Path(cand)
    return PROJECT_ROOT / "extension"


def sync_extension_bundle(force: bool = False) -> Path:
    src = extension_source_dir()
    dst = extension_dest_dir()
    try:
        if not (src / "manifest.json").is_file():
            return src
        if src.resolve() == dst.resolve():
            return dst
        dst.mkdir(parents=True, exist_ok=True)
        for name in _MANAGED_FILES:
            s = src / name
            if not s.is_file():
                continue
            d = dst / name
            data = s.read_bytes()
            if force or not d.is_file() or d.read_bytes() != data:
                tmp = d.with_suffix(d.suffix + ".tmp")
                tmp.write_bytes(data)
                os.replace(tmp, d)
        return dst
    except Exception:
        return src if (src / "manifest.json").is_file() else dst
