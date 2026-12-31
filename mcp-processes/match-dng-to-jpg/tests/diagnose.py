"""Temporary: can a second launch read the lock file on Windows?"""
import os, sys, tempfile
H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(H), os.path.join(os.path.dirname(H), "..", "common")]
from gui_base import WindowLock
d = tempfile.mkdtemp(); a = WindowLock(d); print("first", a.acquire()); b = WindowLock(d); print("second", b.acquire())
for how in (-1, 0):
    try:
        with open(a.path, "rb", buffering=how) as fh:
            print("buffering", how, len(fh.read(64)))
    except OSError as exc:
        print("buffering", how, repr(exc))
print("handed over:", b.hand_over({"x": 1}), a.messages.get(timeout=3) if not a.messages.empty() or True else "")
a.release()
