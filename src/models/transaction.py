from datetime import date

from pydantic import BaseModel

from src.models.account import AccountName
from src.models.amount import Amount


class Posting(BaseModel):
    account: AccountName
    units: Amount
    cost: Amount | None = None
    flag: str | None = None
    metadata: dict[str, str] = {}


class Transaction(BaseModel):
    date: date
    flag: str = "*"
    payee: str = ""
    narration: str = ""
    postings: list[Posting] = []
    metadata: dict[str, str] = {}
    tags: frozenset[str] = frozenset()
    links: frozenset[str] = frozenset()
