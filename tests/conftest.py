"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

# Tests must not append to the books. mark_paid used to do that by default.
_LIVE_LEDGER_FILES = (
    Path("ledger/invoices.beancount"),
    Path("ledger/invoice_activity.log"),
)


@pytest.fixture(autouse=True)
def live_ledger_is_unchanged() -> object:
    """Fail and restore if a test writes the real invoice journal or activity log."""
    before = {path: path.read_bytes() if path.is_file() else None for path in _LIVE_LEDGER_FILES}
    yield
    changed: list[Path] = []
    for path, old in before.items():
        new = path.read_bytes() if path.is_file() else None
        if new == old:
            continue
        changed.append(path)
        if old is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(old)
    if changed:
        names = ", ".join(str(path) for path in changed)
        pytest.fail(f"test wrote the live ledger ({names}); the files were restored")
