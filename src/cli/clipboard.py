"""Put text on the system clipboard.

Textual also writes an OSC 52 sequence. Windows Terminal often leaves that
sequence off the Windows clipboard, so a paste still has the previous copy.
``clip.exe`` writes the Windows clipboard from WSL. Wayland and X11 use their
own tools.
"""

from __future__ import annotations

import shutil
import subprocess

_COMMANDS = (
    ("clip.exe",),
    ("wl-copy",),
    ("xclip", "-selection", "clipboard"),
    ("xsel", "--clipboard", "--input"),
)


def write_system_clipboard(text: str) -> bool:
    """Write ``text`` to the system clipboard. Return whether a tool accepted it."""
    payload = text.encode("utf-8")
    for command in _COMMANDS:
        if shutil.which(command[0]) is None:
            continue
        try:
            subprocess.run(command, input=payload, check=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            continue
        return True
    return False
