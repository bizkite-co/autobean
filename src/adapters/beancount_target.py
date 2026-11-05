from decimal import Decimal

from beancount.core import data as beancount_data
from beancount.core.amount import Amount as BeancountAmount
from beancount.core.flags import FLAG_OKAY, FLAG_WARNING
from beancount.parser.printer import format_entry

from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction

_FLAG_MAP = {
    "*": FLAG_OKAY,
    "!": FLAG_WARNING,
}


def _to_beancount_amount(amount: Amount) -> BeancountAmount:
    return BeancountAmount(number=amount.number, currency=amount.currency)


def _to_beancount_flag(flag: str | None) -> str:
    if flag is None:
        return FLAG_OKAY
    return _FLAG_MAP.get(flag, flag)


def _posting_to_beancount(posting: Posting) -> beancount_data.Posting:
    units = _to_beancount_amount(posting.units)

    return beancount_data.Posting(
        account=posting.account.to_string(),
        units=units,
        cost=None,
        price=None,
        flag=_to_beancount_flag(posting.flag),
        meta=dict(posting.metadata) if posting.metadata else None,
    )


def transaction_to_beancount(txn: Transaction) -> beancount_data.Transaction:
    postings = [_posting_to_beancount(p) for p in txn.postings]
    meta = beancount_data.new_metadata("autobean/generated", 0)
    meta.update(txn.metadata)

    return beancount_data.Transaction(
        meta=meta,
        date=txn.date,
        flag=_to_beancount_flag(txn.flag),
        payee=txn.payee or None,
        narration=txn.narration,
        tags=txn.tags,
        links=txn.links,
        postings=postings,
    )


def format_transactions(transactions: list[Transaction]) -> str:
    entries = [transaction_to_beancount(t) for t in transactions]
    return "\n".join(format_entry(e) for e in entries)


def beancount_to_transaction(entry: beancount_data.Transaction) -> Transaction:
    """Convert a Beancount AST Transaction into our domain model."""
    postings: list[Posting] = []
    for p in entry.postings:
        unit_number = p.units.number if (p.units is not None and p.units.number is not None) else Decimal("0")
        unit_currency = p.units.currency if (p.units is not None and p.units.currency is not None) else "USD"
        units = Amount(number=unit_number, currency=unit_currency)

        cost = None
        if p.cost is not None:
            cost_number = getattr(p.cost, "number", None)
            cost_currency = getattr(p.cost, "currency", None) or "USD"
            if cost_number is not None and isinstance(cost_number, Decimal):
                cost = Amount(number=cost_number, currency=str(cost_currency))

        meta = {
            str(k): str(v)
            for k, v in (p.meta or {}).items()
            if not str(k).startswith("__") and k not in {"filename", "lineno"}
        }
        postings.append(
            Posting(
                account=AccountName.from_string(p.account),
                units=units,
                cost=cost,
                flag=p.flag,
                metadata=meta,
            )
        )

    meta = {
        str(k): str(v)
        for k, v in (entry.meta or {}).items()
        if not str(k).startswith("__") and k not in {"filename", "lineno"}
    }

    return Transaction(
        date=entry.date,
        flag=entry.flag or "*",
        payee=entry.payee or "",
        narration=entry.narration or "",
        postings=postings,
        metadata=meta,
        tags=frozenset(entry.tags) if entry.tags else frozenset(),
        links=frozenset(entry.links) if entry.links else frozenset(),
    )

