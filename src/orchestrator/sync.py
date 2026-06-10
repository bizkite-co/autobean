from dataclasses import dataclass, field
from typing import Any

from src.adapters.plaid_source import PlaidSyncAdapter
from src.adapters.protocols import CursorStore, DedupStore
from src.models.account import AccountName
from src.models.transaction import Transaction


@dataclass
class SyncResult:
    access_token: str
    new_transactions: list[Transaction] = field(default_factory=list)
    modified_transactions: list[Transaction] = field(default_factory=list)
    removed_ids: list[str] = field(default_factory=list)
    cursor: str | None = None


@dataclass
class AccountConfig:
    access_token: str
    account_ids: dict[str, str] = field(default_factory=dict)


class PlaidSyncOrchestrator:
    def __init__(
        self,
        plaid_client: Any,
        cursor_store: CursorStore,
        dedup_store: DedupStore,
    ) -> None:
        self._plaid_client = plaid_client
        self._cursor_store = cursor_store
        self._dedup_store = dedup_store

    def sync_all(self, accounts: list[dict]) -> list[SyncResult]:
        return [self._sync_one(account) for account in accounts]

    def _sync_one(self, account_config: dict) -> SyncResult:
        access_token = account_config["access_token"]

        account_id_to_name = {
            pid: AccountName.from_string(name)
            for pid, name in account_config.get("account_ids", {}).items()
        }

        adapter = PlaidSyncAdapter(self._plaid_client, account_id_to_name)
        cursor = self._cursor_store.get_cursor(access_token)

        added, modified, removed_ids, next_cursor = adapter.fetch_transactions(
            access_token=access_token,
            cursor=cursor,
        )

        processed_ids = self._dedup_store.get_processed_ids(access_token)
        new_added = [t for t in added if t.metadata.get("plaid_id", "") not in processed_ids]
        new_ids = {t.metadata.get("plaid_id", "") for t in new_added}
        modified_ids = {t.metadata.get("plaid_id", "") for t in modified}
        all_new_ids = new_ids | modified_ids
        all_new_ids.discard("")

        if removed_ids:
            self._dedup_store.remove_ids(access_token, set(removed_ids))

        if all_new_ids:
            self._dedup_store.mark_processed(access_token, all_new_ids)

        if next_cursor:
            self._cursor_store.save_cursor(access_token, next_cursor)

        return SyncResult(
            access_token=access_token,
            new_transactions=new_added,
            modified_transactions=modified,
            removed_ids=removed_ids,
            cursor=next_cursor,
        )
