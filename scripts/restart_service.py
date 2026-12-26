import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main():
    time.sleep(2.0)
    import sys as _sys
    _sys.path.insert(0, str(PROJECT_ROOT))
    from core import sysops
    sysops.spawn_background_process([sysops.get_python_gui_exe(), str(PROJECT_ROOT / "run.py"), "--minimized"], cwd=PROJECT_ROOT)


if __name__ == "__main__":
    main()
