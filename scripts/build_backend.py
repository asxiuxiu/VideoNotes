"""Build the standalone VideoNotes backend with PyInstaller (onedir layout) into dist/backend-bin/."""
import os
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIST_BACKEND = PROJECT_ROOT / "dist" / "backend-bin"
BUILD_TMP = PROJECT_ROOT / "build" / "pyinstaller"


def main():
    try:
        import PyInstaller.__main__
    except ImportError:
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
        import PyInstaller.__main__

    os.chdir(PROJECT_ROOT)
    if BUILD_TMP.exists():
        shutil.rmtree(BUILD_TMP)
    if (DIST_BACKEND / "VideoNotesServer").exists():
        shutil.rmtree(DIST_BACKEND / "VideoNotesServer")

    sep = os.pathsep
    args = [
        str(PROJECT_ROOT / "backend_entry.py"),
        "--name=VideoNotesServer",
        "--onedir",
        "--noconfirm",
        "--clean",
        f"--distpath={DIST_BACKEND}",
        f"--workpath={BUILD_TMP}",
        f"--specpath={BUILD_TMP}",
        f"--paths={PROJECT_ROOT}",
        f"--add-data={PROJECT_ROOT / 'ui'}{sep}ui",
        f"--add-data={PROJECT_ROOT / 'settings_ui'}{sep}settings_ui",
        "--hidden-import=PIL.Image",
        "--exclude-module=tkinter",
        "--exclude-module=pystray",
        "--exclude-module=pynput",
        "--exclude-module=numpy",
    ]
    print("Running PyInstaller:", " ".join(args), flush=True)
    PyInstaller.__main__.run(args)
    print("Backend build done:", DIST_BACKEND / "VideoNotesServer", flush=True)


if __name__ == "__main__":
    main()
