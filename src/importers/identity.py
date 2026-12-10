"""External ids shared by importers. A later Plaid row can match an Intuit row."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.models.transaction import Transaction


def normalize_text(value: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in value)
    return " ".join(cleaned.split())


def dedup_fingerprint(date_iso: str, amount: Decimal, account_key: str, description: str) -> str:
    """One match token: day, cents, account mask or id, and the bank description."""
    cents = int((amount.quantize(Decimal("0.01")) * 100).to_integral_value())
    return "|".join((date_iso, str(cents), account_key, normalize_text(description)))


_PRIMARY_FIELDS = ("intuit-id", "plaid_id")
_SECONDARY_FIELDS = ("fi-server-transaction-id", "fi-transaction-id", "reference-transaction-id")


def _scoped_id(txn: Transaction, field: str) -> str:
    value = txn.metadata.get(field, "").strip()
    if not value:
        return ""
    if field in {"fi-transaction-id", "reference-transaction-id"}:
        account = (
            txn.metadata.get("account-mask")
            or txn.metadata.get("intuit-account-ref")
            or txn.metadata.get("plaid_account_id")
            or ""
        ).strip()
        return f"{account}:{value}"
    return value


def _unique_ids(txns: list[Transaction], field: str) -> set[str]:
    grouped: dict[str, int] = {}
    for txn in txns:
        key = _scoped_id(txn, field)
        if key:
            grouped[key] = grouped.get(key, 0) + 1
    return {key for key, count in grouped.items() if count == 1}


def external_keys(txn: Transaction) -> set[str]:
    """Every stored id for this row, including ids that repeat on other rows."""
    keys: set[str] = set()
    for field in (*_PRIMARY_FIELDS, "intuit-transaction-id", *_SECONDARY_FIELDS):
        value = _scoped_id(txn, field)
        if value:
            keys.add(f"{field}:{value}")
    return keys


def without_existing(incoming: list[Transaction], existing: list[Transaction]) -> list[Transaction]:
    """Drop rows that are already in the ledger.

    The Intuit id and the Plaid id are the idempotency keys. A bank reference
    or server id skips a row only when that id belongs to exactly one incoming
    row and exactly one existing row. A fingerprint match against another
    source is used once, so two identical charges on the same day both stay
    unless a non-Intuit row accounts for one of them.
    """
    seen = {
        (field, txn.metadata.get(field, "").strip())
        for txn in existing
        for field in _PRIMARY_FIELDS
        if txn.metadata.get(field, "").strip()
    }
    existing_secondary = {field: _unique_ids(existing, field) for field in _SECONDARY_FIELDS}
    incoming_secondary = {field: _unique_ids(incoming, field) for field in _SECONDARY_FIELDS}
    fingerprints: dict[str, int] = {}
    for txn in existing:
        if txn.metadata.get("source") == "intuit":
            continue
        fingerprint = txn.metadata.get("dedup-fingerprint", "").strip()
        if fingerprint:
            fingerprints[fingerprint] = fingerprints.get(fingerprint, 0) + 1

    kept: list[Transaction] = []
    for txn in incoming:
        intuit_id = txn.metadata.get("intuit-id", "").strip()
        plaid_id = txn.metadata.get("plaid_id", "").strip()
        if (intuit_id and ("intuit-id", intuit_id) in seen) or (plaid_id and ("plaid_id", plaid_id) in seen):
            continue
        if any(
            (key := _scoped_id(txn, field)) and key in incoming_secondary[field] and key in existing_secondary[field]
            for field in _SECONDARY_FIELDS
        ):
            continue
        fingerprint = txn.metadata.get("dedup-fingerprint", "").strip()
        if fingerprint and fingerprints.get(fingerprint, 0) > 0:
            fingerprints[fingerprint] -= 1
            continue
        kept.append(txn)
        if intuit_id:
            seen.add(("intuit-id", intuit_id))
        if plaid_id:
            seen.add(("plaid_id", plaid_id))
    return kept


_ACCOUNT_RE = re.compile(r"^[A-Z][A-Za-z0-9\-]+(?::[A-Z][A-Za-z0-9\-]+)+$")


def account_component(value: str) -> str:
    """Turn a bank name into one Beancount account component."""
    parts = ["".join(ch for ch in word if ch.isalnum()) for word in value.replace("&", " And ").split()]
    text = "".join(part[:1].upper() + part[1:] for part in parts if part)
    if not text or not text[0].isalpha():
        text = f"X{text}"
    return text


def valid_account(name: str) -> bool:
    return _ACCOUNT_RE.match(name) is not None
