"""Read and complete one Plaid transaction without rewriting the rest of the file."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

_START = re.compile(r"^(\d{4}-\d{2}-\d{2}) ([*!]) \"([^\"]*)\"(?: \"([^\"]*)\")?")
_META = re.compile(r"^\s+([a-z][a-z0-9_-]*):\s+(.*)$")
_POSTING = re.compile(r"^\s+\*?\s*([A-Z][A-Za-z0-9:-]*)\s+(-?[\d,]+(?:\.\d+)?)\s+([A-Z]{3})\s*$")


@dataclass(frozen=True)
class ParsedTxn:
    start: int
    end: int
    posted: date
    payee: str
    narration: str
    metadata: dict[str, str]
    postings: tuple[tuple[str, Decimal, str], ...]

    def block(self, lines: list[str]) -> str:
        return "".join(lines[self.start : self.end])


def parse_transactions(text: str) -> list[ParsedTxn]:
    lines = text.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if _START.match(line)]
    parsed: list[ParsedTxn] = []
    for offset, start in enumerate(starts):
        end = starts[offset + 1] if offset + 1 < len(starts) else len(lines)
        while end > start and lines[end - 1].strip() == "":
            end -= 1
        header = _START.match(lines[start])
        if header is None:
            continue
        metadata: dict[str, str] = {}
        postings: list[tuple[str, Decimal, str]] = []
        cursor = start + 1
        while cursor < end:
            meta = _read_metadata(lines, cursor)
            if meta is not None:
                key, value, cursor = meta
                metadata[key] = value
                continue
            posting = _POSTING.match(lines[cursor])
            if posting:
                postings.append((posting.group(1), Decimal(posting.group(2).replace(",", "")), posting.group(3)))
            cursor += 1
        parsed.append(
            ParsedTxn(
                start=start,
                end=end,
                posted=date.fromisoformat(header.group(1)),
                payee=header.group(3),
                narration=header.group(4) or "",
                metadata=metadata,
                postings=tuple(postings),
            )
        )
    return parsed


def _read_metadata(lines: list[str], index: int) -> tuple[str, str, int] | None:
    """One metadata field. A quoted value may continue on the following lines."""
    matched = _META.match(lines[index].rstrip("\n"))
    if matched is None:
        return None
    key, rest = matched.group(1), matched.group(2).strip()
    if not rest.startswith('"'):
        return key, rest.strip('"'), index + 1
    body = rest[1:]
    if body.endswith('"'):
        return key, body[:-1], index + 1
    parts = [body.strip()]
    cursor = index + 1
    while cursor < len(lines):
        chunk = lines[cursor].rstrip("\n").strip()
        cursor += 1
        if chunk.endswith('"'):
            parts.append(chunk[:-1].strip())
            break
        parts.append(chunk)
    return key, "\n".join(part for part in parts if part), cursor


def block_hash(block: str) -> str:
    return hashlib.sha256(block.encode("utf-8")).hexdigest()


def stamp_source(text: str, source: str, *, when: str) -> str:
    """Add ``source`` to transactions that already carry ``when`` and lack a source."""
    lines = text.splitlines(keepends=True)
    parsed = parse_transactions(text)
    for txn in reversed(parsed):
        if when not in txn.metadata or "source" in txn.metadata:
            continue
        insert_at = txn.start + 1
        lines.insert(insert_at, f'  source: "{source}"\n')
    return "".join(lines)


def complete_deposit(
    text: str,
    plaid_id: str,
    *,
    invoice_id: str,
    reconciliation_id: str,
    credits: tuple[tuple[str, Decimal], ...],
) -> tuple[str, str, str] | None:
    """Credit income on the Plaid deposit. The bank posting stays as it is.

    Returns the new text and the before and after hashes. ``None`` means the
    transaction is absent or already linked. ``credits`` are positive amounts.
    """
    lines = text.splitlines(keepends=True)
    parsed = parse_transactions(text)
    txn = next((item for item in parsed if item.metadata.get("plaid_id") == plaid_id), None)
    if txn is None or txn.metadata.get("invoice_id"):
        return None
    before = block_hash(txn.block(lines))
    posting_at = _first_posting(lines, txn)
    extra = []
    if "source" not in txn.metadata:
        extra.append('  source: "plaid"\n')
    extra.append(f'  invoice_id: "{invoice_id}"\n')
    extra.append(f'  reconciliation_id: "{reconciliation_id}"\n')
    if "basis" not in txn.metadata:
        extra.append('  basis: "cash"\n')
    for account, amount in credits:
        extra.append(f"  {account}  -{amount:,.2f} USD\n")
    for offset, line in enumerate(extra):
        lines.insert(posting_at + offset, line)
    return _hashed(lines, plaid_id, before)


def replace_receivable(
    text: str,
    plaid_id: str,
    credits: tuple[tuple[str, Decimal], ...],
) -> tuple[str, str, str] | None:
    """Replace a receivable posting on an already linked deposit with income credits.

    ``None`` means the deposit is missing, or it is already on a cash basis.
    """
    lines = text.splitlines(keepends=True)
    parsed = parse_transactions(text)
    txn = next((item for item in parsed if item.metadata.get("plaid_id") == plaid_id), None)
    if txn is None:
        return None
    ar_rows = [
        index
        for index in range(txn.start, txn.end)
        if (posting := _POSTING.match(lines[index])) and posting.group(1).startswith("Assets:AccountsReceivable")
    ]
    if not ar_rows and txn.metadata.get("basis") == "cash":
        return None
    before = block_hash(txn.block(lines))
    for index in reversed(ar_rows):
        del lines[index]
    updated = "".join(lines)
    lines = updated.splitlines(keepends=True)
    txn = next(item for item in parse_transactions(updated) if item.metadata.get("plaid_id") == plaid_id)
    posting_at = _first_posting(lines, txn)
    extra: list[str] = []
    if "basis" not in txn.metadata:
        extra.append('  basis: "cash"\n')
    have: Counter[tuple[str, Decimal]] = Counter((account, amount) for account, amount, _currency in txn.postings)
    need: Counter[tuple[str, Decimal]] = Counter((account, -amount) for account, amount in credits)
    for account, amount in (need - have).elements():
        extra.append(f"  {account}  {amount:,.2f} USD\n")
    for offset, line in enumerate(extra):
        lines.insert(posting_at + offset, line)
    return _hashed(lines, plaid_id, before)


def drop_invoice_entries(text: str, invoice_ids: set[str], *, payment_ids: set[str]) -> str:
    """Remove invoice-file transactions. Plaid rows are left in place.

    ``invoice_ids`` drops receivable entries that have no bank posting.
    ``payment_ids`` drops the matching bank entries in the invoice file.
    """
    lines = text.splitlines(keepends=True)
    spans: list[tuple[int, int]] = []
    for txn in parse_transactions(text):
        invoice_id = txn.metadata.get("invoice_id", "")
        if "plaid_id" in txn.metadata or not invoice_id:
            continue
        has_bank = any(account.startswith("Assets:Bank") for account, _amount, _currency in txn.postings)
        has_receivable = any(
            account.startswith("Assets:AccountsReceivable") for account, _amount, _currency in txn.postings
        )
        if has_bank and invoice_id not in payment_ids:
            continue
        if not has_bank and (invoice_id not in invoice_ids or not has_receivable):
            continue
        spans.append((txn.start, txn.end))
    for start, end in reversed(spans):
        while end < len(lines) and lines[end].strip() == "":
            end += 1
        del lines[start:end]
    return "".join(lines)


def _hashed(lines: list[str], plaid_id: str, before: str) -> tuple[str, str, str]:
    updated = "".join(lines)
    after_txn = next(item for item in parse_transactions(updated) if item.metadata.get("plaid_id") == plaid_id)
    after = block_hash(after_txn.block(updated.splitlines(keepends=True)))
    return updated, before, after


def _first_posting(lines: list[str], txn: ParsedTxn) -> int:
    for index in range(txn.start + 1, txn.end):
        if _POSTING.match(lines[index]):
            return index
    return txn.end
