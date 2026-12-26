from pathlib import Path

from . import sysops

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_pythonw():
    return sysops.get_python_gui_exe()


def is_autostart_enabled():
    return sysops.is_autostart_enabled()


def set_autostart(enabled):
    sysops.set_autostart(bool(enabled), str(PROJECT_ROOT))
