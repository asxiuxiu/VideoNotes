import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.protocol import register_potnote_protocol

if __name__ == "__main__":
    register_potnote_protocol()
    print("potnote:// protocol registered (HKCU only, no admin required).")
