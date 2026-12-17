from pathlib import Path

import pytest

from src.books import (
    autobean_context,
    autobean_home,
    book_bucket_name,
    book_environment,
    book_label,
    clients_dir,
    ensure_book_environment,
    inbox_dir,
    ledger_dir,
    prepare_account_dirs,
    vendors_dir,
)


@pytest.fixture(autouse=True)
def _no_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)


def test_home_defaults_to_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_HOME", raising=False)
    assert autobean_home() == Path.home() / ".local" / "share" / "abean"


def test_account_directories_follow_the_book_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    assert clients_dir() == tmp_path / "clients"
    assert ledger_dir() == tmp_path / "ledger"
    assert vendors_dir() == tmp_path / "vendors"
    assert inbox_dir() == tmp_path / "inbox"
    assert not (tmp_path / "clients").exists()
    prepare_account_dirs()
    assert (tmp_path / "clients" / "client.schema.json").is_file()
    assert (tmp_path / "clients" / "invoice.schema.json").is_file()
    assert (tmp_path / "vendors" / "vendor.schema.json").is_file()
    assert (tmp_path / "ledger").is_dir()
    assert (tmp_path / "inbox").is_dir()


def test_home_follows_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    assert autobean_home() == tmp_path


def test_context_selects_the_book_and_ignores_the_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    monkeypatch.setenv("PLAID_ENVIRONMENT", "sandbox")
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    assert autobean_context() == "production"
    assert autobean_home() == Path.home() / ".local" / "share" / "abean"
    assert book_environment() == "production"
    assert book_label() == "PRODUCTION"


def test_context_uat_spelling_is_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "uat")
    monkeypatch.setenv("PLAID_ENVIRONMENT", "production")
    assert autobean_home() == Path.home() / ".local" / "share" / "abean-uat"
    assert book_environment() == "sandbox"
    assert book_label() == "SANDBOX"


def test_context_rejects_an_unknown_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "staging")
    with pytest.raises(RuntimeError, match="production or sandbox"):
        autobean_context()


def test_unset_environment_is_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLAID_ENVIRONMENT", raising=False)
    assert book_environment() == "production"


def test_bucket_uses_the_account_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_ACCOUNT", "bizkite")
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    assert book_bucket_name() == "bizkite-abean-books-prod"
    assert book_bucket_name("227046208770") == "bizkite-abean-books-prod"
    monkeypatch.setenv("AUTOBEAN_ACCOUNT", "Acme")
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "sandbox")
    assert book_bucket_name("143544032553") == "acme-abean-books-uat"


def test_bucket_requires_an_account_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOBEAN_ACCOUNT", raising=False)
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    with pytest.raises(ValueError, match="bizkite"):
        book_bucket_name()


def test_bucket_rejects_an_unknown_aws_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_ACCOUNT", "bizkite")
    with pytest.raises(RuntimeError, match="999"):
        book_bucket_name("999")


def test_book_rejects_the_other_host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    monkeypatch.setenv("PLAID_ENVIRONMENT", "sandbox")
    ensure_book_environment()
    monkeypatch.setenv("PLAID_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="sandbox book"):
        ensure_book_environment()
