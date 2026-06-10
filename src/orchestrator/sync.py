from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.adapters.beancount_target import format_transactions
from src.adapters.cursor_store import S3CursorStore
from src.adapters.dedup_store import S3DedupStore
from src.adapters.plaid_source import PlaidSyncAdapter
from src.models.account import AccountName


@dataclass
class SyncResult:
    access_token: str
    new_transactions: int = 0
    modified_transactions: int = 0
    removed_transactions: int = 0
    cursor: str | None = None


@dataclass
class AccountConfig:
    access_token: str
    account_ids: dict[str, str] = field(default_factory=dict)


class PlaidSyncOrchestrator:
    def __init__(
        self,
        plaid_client: Any,
        cursor_store: S3CursorStore,
        dedup_store: S3DedupStore,
        s3_client: Any,
        ledger_bucket: str,
    ) -> None:
        self._plaid_client = plaid_client
        self._cursor_store = cursor_store
        self._dedup_store = dedup_store
        self._s3 = s3_client
        self._ledger_bucket = ledger_bucket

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

        if new_added or modified:
            journal = format_transactions(new_added + modified)
            key = f"ledger/{datetime.now(timezone.utc).strftime('%Y/%m/%d')}/{access_token}.beancount"
            self._s3.put_object(
                Bucket=self._ledger_bucket,
                Key=key,
                Body=journal.encode(),
                ContentType="text/plain",
            )

        if all_new_ids:
            self._dedup_store.mark_processed(access_token, all_new_ids)

        if next_cursor:
            self._cursor_store.save_cursor(access_token, next_cursor)

        return SyncResult(
            access_token=access_token,
            new_transactions=len(new_added),
            modified_transactions=len(modified),
            removed_transactions=len(removed_ids),
            cursor=next_cursor,
        )
