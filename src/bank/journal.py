"""Plaid rows in the Beancount journal.

A posted Plaid transaction has a new ``plaid_id``. Its ``plaid_pending_id`` is
the pending row it replaces. Plaid also lists that pending id as removed.
"""

from __future__ import annotations

import re
from pathlib import Path

from src.models.transaction import Transaction
from src.orchestrator.sync import SyncResult

_PLAID_ID = re.compile(r'^\s*plaid_id:\s*"([^"]+)"\s*$', re.MULTILINE)


def superseded_ids(result: SyncResult) -> set[str]:
    """Ids whose journal rows the incoming sync replaces."""
    ids = {item.strip() for item in result.removed_ids if item and item.strip()}
    for txn in (*result.new_transactions, *result.modified_transactions):
        ids.update(_row_ids(txn))
    ids.discard("")
    return ids


def _row_ids(txn: Transaction) -> set[str]:
    own = txn.metadata.get("plaid_id", "").strip()
    pending = txn.metadata.get("plaid_pending_id", "").strip()
    return {item for item in (own, pending) if item}


def drop_plaid_ids(ledger: Path, ids: set[str]) -> int:
    """Remove transactions whose ``plaid_id`` is in ``ids``. Other rows stay."""
    if not ids or not ledger.is_dir():
        return 0
    removed = 0
    for path in sorted(ledger.rglob("*.beancount")):
        blocks = _blocks(path.read_text(encoding="utf-8"))
        kept: list[str] = []
        changed = False
        for block in blocks:
            match = _PLAID_ID.search(block)
            if match is not None and match.group(1) in ids:
                removed += 1
                changed = True
                continue
            kept.append(block)
        if not changed:
            continue
        if not kept:
            path.unlink()
            continue
        path.write_text("\n\n".join(kept) + "\n", encoding="utf-8")
    return removed


def _blocks(text: str) -> list[str]:
    return [block.strip("\n") for block in re.split(r"\n[ \t]*\n", text) if block.strip()]
