"""System clipboard writes used by the TUI."""

import subprocess

from src.cli.clipboard import write_system_clipboard


def test_clipboard_uses_the_first_available_tool(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def which(name: str) -> str | None:
        return "/usr/bin/clip.exe" if name == "clip.exe" else None

    def run(
        command: tuple[str, ...],
        *,
        input: bytes,
        check: bool,
        timeout: float,
    ) -> subprocess.CompletedProcess[bytes]:
        seen["command"] = command
        seen["input"] = input
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("src.cli.clipboard.shutil.which", which)
    monkeypatch.setattr("src.cli.clipboard.subprocess.run", run)
    assert write_system_clipboard("Book sync failed")
    assert seen["command"] == ("clip.exe",)
    assert seen["input"] == b"Book sync failed"


def test_clipboard_reports_when_no_tool_exists(monkeypatch) -> None:
    monkeypatch.setattr("src.cli.clipboard.shutil.which", lambda name: None)
    assert write_system_clipboard("hello") is False
