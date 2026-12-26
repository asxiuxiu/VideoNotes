import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

if getattr(sys, "frozen", False):
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    RESOURCE_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(RESOURCE_DIR))
os.environ["VIDEONOTES_RESOURCE_DIR"] = str(RESOURCE_DIR)

from core.config import load_config, update_config, APPDATA_DIR
from core.services import Services
from server import start_http_server


def main():
    parser = argparse.ArgumentParser(description="VideoNotes standalone local backend")
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    services = Services()
    services.server_only = True
    cfg = load_config()
    preferred = int(args.port or cfg.get("port", 8765))
    httpd, port = start_http_server(services, preferred_port=preferred)
    if port != int(cfg.get("port", 8765)):
        update_config({"port": port})

    try:
        (APPDATA_DIR / "runtime.json").write_text(
            json.dumps({"port": port, "pid": os.getpid(), "time": time.time()}),
            encoding="utf-8",
        )
    except Exception:
        pass

    def _shutdown():
        os._exit(0)

    services.on_shutdown = lambda: threading.Timer(0.3, _shutdown).start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        _shutdown()


if __name__ == "__main__":
    main()
