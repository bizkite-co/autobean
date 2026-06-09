from typing import Protocol

from src.models.transaction import Transaction


class TransactionSource(Protocol):
    def fetch_transactions(self) -> list[Transaction]:
        ...


class TransactionTarget(Protocol):
    def write_transactions(self, transactions: list[Transaction]) -> None:
        ...
