from typing import Protocol

from src.models.transaction import Transaction


class TransactionSource(Protocol):
    def fetch_transactions(self) -> list[Transaction]:
        ...


class TransactionTarget(Protocol):
    def write_transactions(self, transactions: list[Transaction]) -> None:
        ...


class CursorStore(Protocol):
    def get_cursor(self, access_token: str) -> str | None:
        ...

    def save_cursor(self, access_token: str, cursor: str) -> None:
        ...


class DedupStore(Protocol):
    def get_processed_ids(self, access_token: str) -> set[str]:
        ...

    def mark_processed(self, access_token: str, ids: set[str]) -> None:
        ...

    def remove_ids(self, access_token: str, ids: set[str]) -> None:
        ...
