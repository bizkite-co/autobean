"""Sync every saved Plaid item and append new transactions to the book.

The CLI and the TUI both call this. It writes the activity log. It does not print.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from src.activity import record
from src.adapters.beancount_target import format_transactions
from src.adapters.plaid_source import PlaidClientFactory
from src.bank.credentials import plaid_credentials
from src.bank.service import DefaultBankConnectionService
from src.books import ensure_book_environment, ledger_dir, state_dir
from src.orchestrator.sync import PlaidSyncOrchestrator, SyncResult


@dataclass
class ItemSyncOutcome:
    """One configured item. ``access_token`` is for the terminal hint only."""

    institution: str
    token_hint: str
    access_token: str = ""
    new_count: int = 0
    modified_count: int = 0
    removed_count: int = 0
    path: str = ""
    error: str = ""
    login_required: bool = False


@dataclass
class SyncReport:
    """Result of syncing the items saved in this book."""

    status: str
    detail: str = ""
    outcomes: list[ItemSyncOutcome] = field(default_factory=list)

    @property
    def summary(self) -> str:
        if self.status == "missing_credentials":
            return "Plaid credentials are not set."
        if self.status == "client_error":
            return f"Plaid client failed to start. {self.detail}"
        if self.status == "unconfigured":
            return "No accounts configured."
        new = sum(item.new_count for item in self.outcomes)
        modified = sum(item.modified_count for item in self.outcomes)
        removed = sum(item.removed_count for item in self.outcomes)
        failed = sum(1 for item in self.outcomes if item.error or item.login_required)
        return (
            f"Plaid sync finished. {new} new, {modified} modified, "
            f"{removed} removed, {failed} failed."
        )


def token_hint(token: str) -> str:
    """A short label for a token. The secret itself stays out of the log."""
    if len(token) > 20:
        return f"{token[:15]}...{token[-4:]}"
    if len(token) > 8:
        return f"{token[:4]}...{token[-2:]}"
    return "(hidden)"


def _write_ledger(result: SyncResult) -> tuple[str, int]:
    from src.bank.journal import drop_plaid_ids, superseded_ids

    removed = drop_plaid_ids(ledger_dir(), superseded_ids(result))
    entries = result.new_transactions + result.modified_transactions
    if not entries:
        return "", removed
    journal = format_transactions(entries)
    if not journal.endswith("\n"):
        journal += "\n"
    date_str = dt.datetime.now(dt.UTC).strftime("%Y/%m/%d")
    path = ledger_dir() / date_str / "plaid.beancount"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with path.open("a", encoding="utf-8") as handle:
            if path.stat().st_size and not journal.startswith("\n"):
                handle.write("\n")
            handle.write(journal)
    else:
        path.write_text(journal, encoding="utf-8")
    return str(path), removed


def _log_outcome(item: ItemSyncOutcome) -> None:
    """Write the item result. The access token is not a log field."""
    if item.login_required:
        record(
            f"Login required for {item.institution}",
            level="error",
            event="plaid.sync.item",
            institution=item.institution,
            token_hint=item.token_hint,
            login_required=True,
        )
        return
    if item.error:
        record(
            f"Sync error for {item.institution}: {item.error}",
            level="error",
            event="plaid.sync.item",
            institution=item.institution,
            token_hint=item.token_hint,
            error=item.error,
        )
        return
    if item.new_count or item.modified_count:
        record(
            f"Synced {item.institution}",
            event="plaid.sync.item",
            institution=item.institution,
            token_hint=item.token_hint,
            new_count=item.new_count,
            modified_count=item.modified_count,
            removed_count=item.removed_count,
            path=item.path,
        )
        return
    record(
        f"No new transactions for {item.institution}",
        event="plaid.sync.item",
        institution=item.institution,
        token_hint=item.token_hint,
        new_count=0,
        modified_count=0,
    )


def sync_configured_accounts(
    *,
    connection: Any | None = None,
    orchestrator: PlaidSyncOrchestrator | None = None,
) -> SyncReport:
    """Pull the latest transactions for every item saved in this book."""
    ensure_book_environment()
    if connection is None or orchestrator is None:
        client_id, secret, environment = plaid_credentials()
        if not client_id or not secret:
            record(
                "Plaid credentials are not set",
                level="warning",
                event="plaid.sync",
                status="missing_credentials",
            )
            return SyncReport(status="missing_credentials")
        try:
            client = PlaidClientFactory.create_client(
                client_id=client_id,
                secret=secret,
                environment=environment,
            )
        except Exception as exc:
            record(
                "Plaid client failed to start",
                level="error",
                event="plaid.sync",
                status="client_error",
                error=str(exc),
            )
            return SyncReport(status="client_error", detail=str(exc))
        if orchestrator is None:
            from src.cli.stores import LocalCursorStore, LocalDedupStore

            orchestrator = PlaidSyncOrchestrator(
                plaid_client=client,
                cursor_store=LocalCursorStore(data_dir=str(state_dir())),
                dedup_store=LocalDedupStore(data_dir=str(state_dir())),
            )
        if connection is None:
            connection = DefaultBankConnectionService(client=client)

    accounts = connection.list_accounts()
    if not accounts:
        record("No accounts configured", event="plaid.sync", status="unconfigured")
        return SyncReport(status="unconfigured")

    outcomes: list[ItemSyncOutcome] = []
    for account in accounts:
        token = str(account.get("access_token", ""))
        institution = str(account.get("institution_name") or "Bank Feed")
        hint = token_hint(token)
        outcome = ItemSyncOutcome(institution=institution, token_hint=hint, access_token=token)
        try:
            results = orchestrator.sync_all(
                [{"access_token": token, "account_ids": account.get("account_ids", {})}]
            )
            result = results[0]
            outcome.new_count = len(result.new_transactions)
            outcome.modified_count = len(result.modified_transactions)
            outcome.path, outcome.removed_count = _write_ledger(result)
        except Exception as exc:
            message = str(exc)
            if "ITEM_LOGIN_REQUIRED" in message:
                outcome.login_required = True
            else:
                outcome.error = message
        _log_outcome(outcome)
        outcomes.append(outcome)

    report = SyncReport(status="ok", outcomes=outcomes)
    record(
        report.summary,
        event="plaid.sync",
        status="ok",
        items=len(outcomes),
        new_count=sum(item.new_count for item in outcomes),
        modified_count=sum(item.modified_count for item in outcomes),
    )
    return report
