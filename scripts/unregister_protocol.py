import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.protocol import unregister_potnote_protocol

if __name__ == "__main__":
    unregister_potnote_protocol()
    print("potnote:// protocol removed.")
