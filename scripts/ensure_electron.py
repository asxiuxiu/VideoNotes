"""Ensure node_modules/electron/dist exists (offline extract from cache or npmmirror download when postinstall failed)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ELECTRON_PKG = ROOT / "node_modules" / "electron"


def main():
    if not ELECTRON_PKG.is_dir():
        raise SystemExit("请先执行 npm install 安装 electron 包目录。")
    exe = ELECTRON_PKG / "dist" / "electron.exe" if os.name == "nt" else ELECTRON_PKG / "dist" / "electron"
    if exe.is_file() and (ELECTRON_PKG / "path.txt").is_file():
        print("Electron binary already ready:", exe)
        return

    pkg_ver = json.loads((ELECTRON_PKG / "package.json").read_text(encoding="utf-8"))["version"]
    plat = "win32" if os.name == "nt" else ("darwin" if sys.platform == "darwin" else "linux")
    machine = os.uname().machine if hasattr(os, "uname") else "x86_64"
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    zip_name = f"electron-v{pkg_ver}-{plat}-{arch}.zip"

    cache_root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "electron" / "Cache" if os.name == "nt" else Path.home() / ".cache" / "electron"
    found_zip = None
    if cache_root.is_dir():
        matches = list(cache_root.rglob(zip_name))
        if matches:
            found_zip = matches[0]

    tmp_dir = None
    if not found_zip:
        tmp_dir = Path(tempfile.mkdtemp(prefix="vn_electron_dl_"))
        found_zip = tmp_dir / zip_name
        mirror = os.environ.get("ELECTRON_MIRROR") or "https://npmmirror.com/mirrors/electron/"
        url = f"{mirror.rstrip('/')}/v{pkg_ver}/{zip_name}"
        print(f"Downloading Electron from {url} …")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=120) as r, open(found_zip, "wb") as f:
            shutil.copyfileobj(r, f)

    dist = ELECTRON_PKG / "dist"
    if dist.exists():
        shutil.rmtree(dist, ignore_errors=True)
    dist.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(found_zip) as zf:
        zf.extractall(dist)
    binary_name = "electron.exe" if os.name == "nt" else ("Electron.app/Contents/MacOS/Electron" if sys.platform == "darwin" else "electron")
    (ELECTRON_PKG / "path.txt").write_text(binary_name, encoding="utf-8")
    if tmp_dir:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    print("Electron binary ready at:", dist)


if __name__ == "__main__":
    main()
