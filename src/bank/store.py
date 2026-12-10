"""Store for reading, updating, and saving bank account configurations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.books import accounts_path


class AccountsStore:
    def __init__(self, config_path: Path | str | None = None) -> None:
        self.config_path = Path(config_path) if config_path is not None else accounts_path()

    def load_accounts(self) -> list[dict[str, Any]]:
        if not self.config_path.exists():
            return []
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return list(data.get("accounts", []))
        except Exception:
            return []

    def save_accounts(self, accounts: list[dict[str, Any]]) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"accounts": accounts}
        self.config_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def add_or_update_account(
        self,
        access_token: str,
        account_ids: dict[str, str],
        item_id: str | None = None,
        institution_name: str | None = None,
        account_details: list[dict[str, Any]] | None = None,
        replace_all: bool = False,
    ) -> None:
        """Add a new account or update an existing one matching access_token or item_id."""
        accounts = self.load_accounts() if not replace_all else []
        found = False

        for acc in accounts:
            if acc.get("access_token") == access_token or (item_id and acc.get("item_id") == item_id):
                acc["access_token"] = access_token
                merged_mappings = dict(acc.get("account_ids", {}))
                merged_mappings.update(account_ids)
                acc["account_ids"] = merged_mappings
                if item_id:
                    acc["item_id"] = item_id
                if institution_name:
                    acc["institution_name"] = institution_name
                if account_details:
                    acc["account_details"] = account_details
                found = True
                break

        if not found:
            entry: dict[str, Any] = {
                "access_token": access_token,
                "account_ids": account_ids,
            }
            if item_id:
                entry["item_id"] = item_id
            if institution_name:
                entry["institution_name"] = institution_name
            if account_details:
                entry["account_details"] = account_details
            accounts.append(entry)

        self.save_accounts(accounts)

    def remove_account(self, access_token: str) -> bool:
        accounts = self.load_accounts()
        initial_len = len(accounts)
        accounts = [a for a in accounts if a.get("access_token") != access_token]
        if len(accounts) < initial_len:
            self.save_accounts(accounts)
            return True
        return False
