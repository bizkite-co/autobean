from pathlib import Path

import pytest

from src.books import autobean_home, book_environment, ensure_book_environment


def test_home_defaults_to_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_HOME", raising=False)
    assert autobean_home() == Path.home() / ".local" / "share" / "abean"


def test_home_follows_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    assert autobean_home() == tmp_path


def test_unset_environment_is_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLAID_ENVIRONMENT", raising=False)
    assert book_environment() == "production"


def test_book_rejects_the_other_host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    monkeypatch.setenv("PLAID_ENVIRONMENT", "sandbox")
    ensure_book_environment()
    monkeypatch.setenv("PLAID_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="sandbox book"):
        ensure_book_environment()
