"""Asking the person at the computer, not the language model."""
import ctypes
import os


def ask_person(text, title, seconds):
    """A real Yes/No window, so the language model can't grant permission itself. No answer in time means no."""
    if os.name != "nt":
        return False
    MB_YESNO, ICONQUESTION, DEFBUTTON2, TOPMOST, FOREGROUND = 4, 0x20, 0x100, 0x40000, 0x10000
    r = ctypes.windll.user32.MessageBoxTimeoutW(None, text, title, MB_YESNO | ICONQUESTION | DEFBUTTON2 | TOPMOST | FOREGROUND,
                                                0, int(seconds * 1000))
    return r == 6
