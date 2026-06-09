from beancount.core import data as beancount_data
from beancount.core.amount import Amount as BeancountAmount
from beancount.core.flags import FLAG_OKAY, FLAG_WARNING
from beancount.parser.printer import format_entry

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
