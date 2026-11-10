"""Hard network block for every PoC in this folder: any TCP/UDP connect raises."""
import os
import socket
import sys

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
REPO = str(__import__("pathlib").Path(__file__).resolve().parents[4])  # repo root (path redacted)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex


def _blocked(self, address, *a, **k):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        raise ConnectionRefusedError(f"PoC network block: {address!r}")
    return _orig_connect(self, address, *a, **k)


def _blocked_ex(self, address, *a, **k):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        return 111
    return _orig_connect_ex(self, address, *a, **k)


socket.socket.connect = _blocked
socket.socket.connect_ex = _blocked_ex
