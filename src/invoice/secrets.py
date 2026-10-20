"""Resolve invoice secrets. `op://` values are read through Windows Hello."""

from __future__ import annotations

import os
import subprocess

# Same bridge mutt and AWS use. A Linux `op` session does not raise Hello.
OP_READ_CMD = os.environ.get(
    "OP_READ_CMD",
    r"C:\Users\xgenx\.config\powershell\bin\op-read-paused.cmd",
)
_HELLO_TIMEOUT_SEC = int(os.environ.get("OP_HELLO_TIMEOUT", "120"))
_WIN32_CWD = os.environ.get("OP_HELLO_CWD", "/mnt/c/Windows")


def resolve_secret(value: str) -> str:
    """Return a literal secret, or the value behind an `op://` reference."""
    text = value.strip()
    if text.startswith("op://"):
        return read_op(text)[0]
    return text


def read_op(*refs: str) -> list[str]:
    """Read one or two `op://` refs. Two refs share one Windows Hello prompt."""
    cleaned = [ref.strip() for ref in refs if ref and ref.strip()]
    if not cleaned or len(cleaned) > 2:
        raise ValueError("Windows Hello can read one or two 1Password references at a time")
    for ref in cleaned:
        if not ref.startswith("op://"):
            raise ValueError("1Password references must start with op://")

    try:
        proc = subprocess.run(
            ["cmd.exe", "/c", OP_READ_CMD, *cleaned],
            capture_output=True,
            text=True,
            cwd=_WIN32_CWD if os.path.isdir(_WIN32_CWD) else None,
            timeout=_HELLO_TIMEOUT_SEC,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("1Password Windows Hello timed out. Approve the popup; this fails if you are away.") from exc

    if proc.returncode != 0:
        detail = _strip_cmd_noise(proc.stderr) or f"exit {proc.returncode}"
        raise RuntimeError(f"1Password Windows Hello read failed ({detail}). Unlock 1Password and approve the popup.")

    lines = [line for line in _strip_cmd_noise(proc.stdout).splitlines() if line]
    if len(lines) < len(cleaned):
        raise RuntimeError(f"1Password returned {len(lines)} value(s); expected {len(cleaned)}.")
    return lines[: len(cleaned)]


def _strip_cmd_noise(text: str) -> str:
    kept: list[str] = []
    for line in text.replace("\r", "").splitlines():
        if "UNC paths are not supported" in line:
            continue
        if "CMD.EXE was started with the above path" in line:
            continue
        if line.startswith("'\\\\") or line.startswith("'//wsl"):
            continue
        if line.strip() == "Defaulting to Windows directory.":
            continue
        kept.append(line.strip())
    return "\n".join(line for line in kept if line).strip()
