"""Resolve invoice secrets. `op://` values are read through Windows Hello."""

from __future__ import annotations

import os
import re
import subprocess

# Same bridge mutt and AWS use. A Linux `op` session does not raise Hello.
OP_READ_CMD = os.environ.get(
    "OP_READ_CMD",
    r"C:\Users\xgenx\.config\powershell\bin\op-read-paused.cmd",
)
_HELLO_TIMEOUT_SEC = int(os.environ.get("OP_HELLO_TIMEOUT", "120"))
_WIN32_CWD = os.environ.get("OP_HELLO_CWD", "/mnt/c/Windows")
_CACHE: dict[str, str] = {}


def resolve_secret(value: str) -> str:
    """Return a literal secret, or the value behind an `op://` reference."""
    text = value.strip()
    if text.startswith("op://"):
        return read_op(text)[0]
    return text


def read_op(*refs: str) -> list[str]:
    """Read one or two `op://` refs. A repeat read uses the value from the first Hello."""
    cleaned = [ref.strip() for ref in refs if ref and ref.strip()]
    if not cleaned or len(cleaned) > 2:
        raise ValueError("Windows Hello can read one or two 1Password references at a time")
    for ref in cleaned:
        if not ref.startswith("op://"):
            raise ValueError("1Password references must start with op://")

    missing = [ref for ref in cleaned if ref not in _CACHE]
    if missing:
        for ref, value in zip(missing, _read_op_uncached(*missing), strict=True):
            _CACHE[ref] = value
    return [_CACHE[ref] for ref in cleaned]


def _read_op_uncached(*refs: str) -> list[str]:
    try:
        proc = subprocess.run(
            ["cmd.exe", "/c", OP_READ_CMD, *refs],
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
        raise RuntimeError(_failure_message(detail))

    lines = [line for line in _strip_cmd_noise(proc.stdout).splitlines() if line]
    if len(lines) < len(refs):
        raise RuntimeError(f"1Password returned {len(lines)} value(s); expected {len(refs)}.")
    return lines[: len(refs)]


_OP_REF = re.compile(r"op://\S+")
_ERROR_PREFIX = re.compile(
    r"^\[ERROR\][^.]*could not read secret the 1Password item:\s*",
)


def _failure_message(detail: str) -> str:
    """Explain a failed 1Password read without blaming Windows Hello for a network failure."""
    summary = _failure_summary(detail)
    low = summary.lower()
    if any(token in low for token in ("requestdelegatedsession", "cannot setup session", "error initializing client")):
        hint = (
            "1Password could not open a session. Unlock the app if it is locked. "
            "If it is already unlocked, check the network; a router or DNS failure can cause this."
        )
    elif any(
        token in low
        for token in (
            "dial tcp",
            "no such host",
            "network is unreachable",
            "connection refused",
            "i/o timeout",
            "tls handshake",
            "temporary failure",
        )
    ):
        hint = "The machine could not reach 1Password. Check the network connection."
    elif any(token in low for token in ("not signed in", "not authenticated")):
        hint = "Unlock 1Password and approve the Windows Hello prompt."
    else:
        hint = "Unlock 1Password and approve the Windows Hello prompt if one is waiting."
    if summary:
        return f"{hint} ({summary})"
    return hint


def _failure_summary(detail: str) -> str:
    kept: list[str] = []
    for line in _strip_cmd_noise(detail).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("+") or stripped.startswith("At "):
            continue
        if stripped.startswith(("CategoryInfo", "FullyQualifiedErrorId", "op read failed")):
            continue
        kept.append(_OP_REF.sub("the 1Password item", stripped))
    text = re.sub(r"\s+", " ", " ".join(kept)).strip()
    return _ERROR_PREFIX.sub("", text).strip()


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
