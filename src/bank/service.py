"""Core service for managing Plaid bank connections, Link token generation, and account mappings."""

from __future__ import annotations

import os
from typing import Any, Protocol

from plaid.api.plaid_api import PlaidApi
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.country_code import CountryCode
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.products import Products
from plaid.model.sandbox_public_token_create_request import SandboxPublicTokenCreateRequest
from pydantic import BaseModel

from src.adapters.plaid_source import PlaidClientFactory
from src.bank.store import AccountsStore


class BankAccountInfo(BaseModel):
    account_id: str
    name: str
    mask: str | None = None
    type: str
    subtype: str | None = None
    suggested_beancount_account: str


def suggest_beancount_account(
    account_type: str,
    subtype: str | None = None,
    name: str | None = None,
    institution: str | None = None,
) -> str:
    """Infer a canonical Beancount account name from Plaid account classification."""
    t = (account_type or "").lower()
    st = (subtype or "").lower()

    if t == "depository":
        if st in ("savings", "money market", "cd"):
            return "Assets:Bank:Savings"
        return "Assets:Bank:Checking"
    elif t == "credit":
        inst = "".join(c for c in (institution or "Chase") if c.isalnum())
        return f"Assets:CreditCards:{inst}"
    elif t == "loan":
        return "Liabilities:Loans"
    elif t == "investment":
        return "Assets:Investments"
    return "Assets:Bank:Checking"


class BankConnectionManager(Protocol):
    def create_link_token(
        self,
        client_user_id: str = "autobean-user",
        update_access_token: str | None = None,
    ) -> str:
        """Create a Link token for the browser flow, optionally in update mode."""
        ...

    def exchange_public_token(self, public_token: str) -> tuple[str, str]:
        """Exchange public token for permanent (access_token, item_id)."""
        ...

    def get_item_accounts(
        self,
        access_token: str,
        institution_name: str | None = None,
    ) -> list[BankAccountInfo]:
        """Fetch all accounts under the item and compute suggested Beancount accounts."""
        ...

    def create_sandbox_item(
        self,
        institution_id: str = "ins_109508",
    ) -> tuple[str, str, list[BankAccountInfo]]:
        """Programmatically create a working sandbox item without a browser."""
        ...

    def register_connected_account(
        self,
        access_token: str,
        item_id: str,
        accounts: list[BankAccountInfo],
        institution: str | None = None,
        replace_all: bool = False,
    ) -> dict[str, str]:
        """Persist item and account mappings to accounts.json."""
        ...

    def list_accounts(self) -> list[dict[str, Any]]:
        """List all accounts currently configured in storage."""
        ...

    def remove_account(self, access_token: str) -> bool:
        """Remove a configured bank item."""
        ...


class DefaultBankConnectionService:
    def __init__(
        self,
        client: PlaidApi | None = None,
        store: AccountsStore | None = None,
    ) -> None:
        self.store = store or AccountsStore()
        if client is not None:
            self._client = client
        else:
            client_id = os.environ.get("PLAID_CLIENT_ID", "")
            secret = os.environ.get("PLAID_SECRET", "")
            environment = os.environ.get("PLAID_ENVIRONMENT", "sandbox")
            if not client_id or not secret:
                raise ValueError("Missing PLAID_CLIENT_ID or PLAID_SECRET in environment")
            self._client = PlaidClientFactory.create_client(
                client_id=client_id,
                secret=secret,
                environment=environment,
            )

    def create_link_token(
        self,
        client_user_id: str = "autobean-user",
        update_access_token: str | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {
            "client_name": "Autobean",
            "country_codes": [CountryCode("US")],
            "language": "en",
            "user": LinkTokenCreateRequestUser(client_user_id=client_user_id),
        }
        if update_access_token:
            kwargs["access_token"] = update_access_token
        else:
            kwargs["products"] = [Products("transactions")]

        request = LinkTokenCreateRequest(**kwargs)
        response = self._client.link_token_create(request)
        return str(response.link_token)

    def exchange_public_token(self, public_token: str) -> tuple[str, str]:
        request = ItemPublicTokenExchangeRequest(public_token=public_token)
        response = self._client.item_public_token_exchange(request)
        return str(response.access_token), str(response.item_id)

    def get_item_accounts(
        self,
        access_token: str,
        institution_name: str | None = None,
    ) -> list[BankAccountInfo]:
        request = AccountsGetRequest(access_token=access_token)
        response = self._client.accounts_get(request)

        result: list[BankAccountInfo] = []
        for acc in response.accounts:
            acc_type = str(acc.type) if acc.type else "depository"
            acc_subtype = str(acc.subtype) if acc.subtype else None
            suggested = suggest_beancount_account(
                account_type=acc_type,
                subtype=acc_subtype,
                name=acc.name,
                institution=institution_name,
            )
            result.append(
                BankAccountInfo(
                    account_id=acc.account_id,
                    name=acc.name,
                    mask=acc.mask,
                    type=acc_type,
                    subtype=acc_subtype,
                    suggested_beancount_account=suggested,
                )
            )
        return result

    def create_sandbox_item(
        self,
        institution_id: str = "ins_109508",
    ) -> tuple[str, str, list[BankAccountInfo]]:
        req = SandboxPublicTokenCreateRequest(
            institution_id=institution_id,
            initial_products=[Products("transactions")],
        )
        resp = self._client.sandbox_public_token_create(req)
        access_token, item_id = self.exchange_public_token(resp.public_token)
        accounts = self.get_item_accounts(access_token, institution_name="Sandbox Bank")
        return access_token, item_id, accounts

    def register_connected_account(
        self,
        access_token: str,
        item_id: str,
        accounts: list[BankAccountInfo],
        institution: str | None = None,
        replace_all: bool = False,
    ) -> dict[str, str]:
        account_ids: dict[str, str] = {
            acc.account_id: acc.suggested_beancount_account for acc in accounts
        }
        details = [acc.model_dump() for acc in accounts]
        self.store.add_or_update_account(
            access_token=access_token,
            account_ids=account_ids,
            item_id=item_id,
            institution_name=institution,
            account_details=details,
            replace_all=replace_all,
        )
        return account_ids

    def list_accounts(self) -> list[dict[str, Any]]:
        return self.store.load_accounts()

    def remove_account(self, access_token: str) -> bool:
        return self.store.remove_account(access_token)
