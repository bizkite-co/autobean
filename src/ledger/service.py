"""Core service for reading, aggregating, and filtering Beancount ledger transactions."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from beancount.core.data import filter_txns
from beancount.loader import load_file
from pydantic import BaseModel, Field

from src.adapters.beancount_target import beancount_to_transaction
from src.books import ledger_dir as default_ledger_dir
from src.models.amount import Amount
from src.models.transaction import Transaction


class LedgerFilter(BaseModel):
    query: str | None = None
    account_prefix: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    limit: int | None = None


class LedgerService(Protocol):
    def get_transactions(self, filter_spec: LedgerFilter | None = None) -> list[Transaction]:
        """Fetch transactions across all journal files, reverse-chronological."""
        ...

    def get_account_balances(self) -> dict[str, Amount]:
        """Compute current balance for each account across the ledger."""
        ...


class DefaultLedgerService:
    """Standard filesystem-backed LedgerService reading from the ledger directory."""

    def __init__(self, ledger_dir: Path | str | None = None) -> None:
        self.ledger_dir = Path(ledger_dir) if ledger_dir is not None else default_ledger_dir()

    def _collect_beancount_files(self) -> list[Path]:
        if not self.ledger_dir.exists():
            return []
        if self.ledger_dir.is_file():
            return [self.ledger_dir]
        return sorted(self.ledger_dir.rglob("*.beancount"))

    def load_all_transactions(self) -> list[Transaction]:
        """Load and parse transactions from all .beancount files in the ledger path."""
        files = self._collect_beancount_files()
        seen_entries: set[tuple[str, int]] = set()
        transactions: list[Transaction] = []

        for file_path in files:
            try:
                entries, _, _ = load_file(str(file_path))
            except Exception:
                continue

            for entry in filter_txns(entries):
                filename = entry.meta.get("filename", str(file_path)) if entry.meta else str(file_path)
                lineno = entry.meta.get("lineno", 0) if entry.meta else 0
                key = (filename, lineno)
                if key in seen_entries:
                    continue
                seen_entries.add(key)

                try:
                    txn = beancount_to_transaction(entry)
                    transactions.append(txn)
                except Exception:
                    continue

        # Sort reverse-chronologically (newest first)
        transactions.sort(key=lambda t: t.date, reverse=True)
        return transactions

    def get_transactions(self, filter_spec: LedgerFilter | None = None) -> list[Transaction]:
        all_txns = self.load_all_transactions()
        if not filter_spec:
            return all_txns

        filtered = all_txns

        if filter_spec.start_date:
            filtered = [t for t in filtered if t.date >= filter_spec.start_date]

        if filter_spec.end_date:
            filtered = [t for t in filtered if t.date <= filter_spec.end_date]

        if filter_spec.account_prefix:
            prefix = filter_spec.account_prefix
            filtered = [
                t
                for t in filtered
                if any(p.account.to_string().startswith(prefix) for p in t.postings)
            ]

        if filter_spec.query:
            q = filter_spec.query.strip().lower()
            filtered = [
                t
                for t in filtered
                if (
                    q in t.payee.lower()
                    or q in t.narration.lower()
                    or any(q in p.account.to_string().lower() for p in t.postings)
                    or any(q in tag.lower() for tag in t.tags)
                    or any(q in v.lower() for v in t.metadata.values())
                )
            ]

        if filter_spec.limit is not None and filter_spec.limit > 0:
            filtered = filtered[: filter_spec.limit]

        return filtered

    def get_account_balances(self) -> dict[str, Amount]:
        """Aggregate totals per account across all loaded transactions."""
        txns = self.load_all_transactions()
        balances: dict[str, Decimal] = defaultdict(Decimal)
        currencies: dict[str, str] = {}

        for txn in txns:
            for posting in txn.postings:
                acct = posting.account.to_string()
                balances[acct] += posting.units.number
                currencies[acct] = posting.units.currency

        return {
            acct: Amount(number=bal, currency=currencies.get(acct, "USD"))
            for acct, bal in sorted(balances.items())
        }
