"""Configured-account sync writes the book and the activity log."""

import logging
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.activity import LOGGER_NAME, read_activity
from src.bank.sync_service import sync_configured_accounts
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction
from src.orchestrator.sync import SyncResult

TOKEN = "access-sandbox-0000secretTOKEN"


def _isolate(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    logger = logging.getLogger(LOGGER_NAME)
    logger.handlers.clear()


def _txn() -> Transaction:
    return Transaction(
        date=date(2026, 12, 10),
        payee="ACME",
        postings=[
            Posting(
                account=AccountName.from_string("Assets:Bank:Checking"),
                units=Amount(number=Decimal("10.00"), currency="USD"),
            )
        ],
    )


class _Connection:
    def __init__(self, accounts: list[dict]) -> None:
        self._accounts = accounts

    def list_accounts(self) -> list[dict]:
        return self._accounts


class _Orchestrator:
    def __init__(self, result: SyncResult | None = None, error: Exception | None = None) -> None:
        self._result = result
        self._error = error

    def sync_all(self, accounts: list[dict]) -> list[SyncResult]:
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return [self._result]


def test_sync_writes_the_journal_and_leaves_the_token_out_of_the_log(tmp_path, monkeypatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr("src.activity._local_today", lambda: date(2026, 12, 10))
    result = SyncResult(access_token=TOKEN, new_transactions=[_txn()], modified_transactions=[])
    report = sync_configured_accounts(
        connection=_Connection(
            [
                {
                    "access_token": TOKEN,
                    "institution_name": "Chase",
                    "account_ids": {},
                }
            ]
        ),
        orchestrator=_Orchestrator(result),
    )

    assert report.status == "ok"
    assert report.outcomes[0].new_count == 1
    assert report.outcomes[0].token_hint == "access-sandbox-...OKEN"
    journal = Path(report.outcomes[0].path)
    assert journal.is_file()
    assert "ACME" in journal.read_text(encoding="utf-8")
    text = (tmp_path / "logs" / "2026" / "12" / "2026-12-10.jsonl").read_text(encoding="utf-8")
    assert TOKEN not in text
    messages = [row["message"] for row in read_activity()]
    assert "Synced Chase" in messages
    assert report.summary in messages


def test_login_required_is_logged_without_the_token(tmp_path, monkeypatch) -> None:
    _isolate(monkeypatch, tmp_path)
    report = sync_configured_accounts(
        connection=_Connection([{"access_token": TOKEN, "institution_name": "Chase", "account_ids": {}}]),
        orchestrator=_Orchestrator(error=RuntimeError("ITEM_LOGIN_REQUIRED")),
    )

    assert report.outcomes[0].login_required is True
    text = next(tmp_path.joinpath("logs").rglob("*.jsonl")).read_text(encoding="utf-8")
    assert TOKEN not in text
    assert read_activity()[0]["login_required"] is True


def test_posted_charge_replaces_its_pending_row(tmp_path, monkeypatch) -> None:
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr("src.activity._local_today", lambda: date(2026, 12, 10))
    pending = _txn()
    pending.metadata = {"source": "plaid", "plaid_id": "pending_1", "plaid_pending": "True"}
    pending.flag = "!"
    posted = _txn()
    posted.metadata = {
        "source": "plaid",
        "plaid_id": "posted_1",
        "plaid_pending": "False",
        "plaid_pending_id": "pending_1",
    }
    other = _txn()
    other.payee = "OTHER"
    other.metadata = {"source": "plaid", "plaid_id": "other_1", "plaid_pending": "False"}
    first = SyncResult(access_token=TOKEN, new_transactions=[pending, other])
    sync_configured_accounts(
        connection=_Connection([{"access_token": TOKEN, "institution_name": "Chase", "account_ids": {}}]),
        orchestrator=_Orchestrator(first),
    )
    second = SyncResult(
        access_token=TOKEN,
        new_transactions=[posted],
        removed_ids=["pending_1"],
    )
    report = sync_configured_accounts(
        connection=_Connection([{"access_token": TOKEN, "institution_name": "Chase", "account_ids": {}}]),
        orchestrator=_Orchestrator(second),
    )

    journal = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "ledger").rglob("*.beancount"))
    assert 'plaid_id: "pending_1"' not in journal
    assert journal.count('plaid_id: "posted_1"') == 1
    assert 'plaid_id: "other_1"' in journal
    assert report.outcomes[0].removed_count == 1


def test_same_day_charges_with_different_ids_both_stay(tmp_path, monkeypatch) -> None:
    _isolate(monkeypatch, tmp_path)
    first = _txn()
    first.metadata = {"source": "plaid", "plaid_id": "amazon_1", "plaid_pending": "False"}
    second = _txn()
    second.metadata = {"source": "plaid", "plaid_id": "amazon_2", "plaid_pending": "False"}
    sync_configured_accounts(
        connection=_Connection([{"access_token": TOKEN, "institution_name": "Chase", "account_ids": {}}]),
        orchestrator=_Orchestrator(SyncResult(access_token=TOKEN, new_transactions=[first, second])),
    )
    journal = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "ledger").rglob("*.beancount"))
    assert 'plaid_id: "amazon_1"' in journal
    assert 'plaid_id: "amazon_2"' in journal


def test_no_configured_accounts(tmp_path, monkeypatch) -> None:
    _isolate(monkeypatch, tmp_path)
    report = sync_configured_accounts(connection=_Connection([]), orchestrator=_Orchestrator())
    assert report.status == "unconfigured"
    assert read_activity()[0]["status"] == "unconfigured"
