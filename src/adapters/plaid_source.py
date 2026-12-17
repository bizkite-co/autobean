from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from plaid.api.plaid_api import PlaidApi
from plaid.api_client import ApiClient
from plaid.configuration import Configuration
from plaid.model.transaction import Transaction as PlaidTransaction
from plaid.model.transactions_sync_request import TransactionsSyncRequest

if TYPE_CHECKING:
    from plaid.model.transactions_sync_response import TransactionsSyncResponse

from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction

PLAID_ENVIRONMENTS = {
    "sandbox": "https://sandbox.plaid.com",
    "development": "https://development.plaid.com",
    "production": "https://production.plaid.com",
}


class PlaidClientFactory:
    @staticmethod
    def create_client(
        client_id: str,
        secret: str,
        environment: str = "sandbox",
    ) -> PlaidApi:
        host = PLAID_ENVIRONMENTS.get(environment)
        if not host:
            raise ValueError(f"Unknown Plaid environment: {environment!r}")
        configuration = Configuration(host=host)
        configuration.api_key = {
            "clientId": client_id,
            "secret": secret,
        }
        api_client = ApiClient(configuration)
        return PlaidApi(api_client)


def _map_plaid_transaction(
    plaid_txn: PlaidTransaction,
    account_id_to_name: dict[str, AccountName],
) -> Transaction:
    amount = Decimal(str(abs(plaid_txn.amount)))
    currency = plaid_txn.iso_currency_code or plaid_txn.unofficial_currency_code or "USD"
    sign = -1 if plaid_txn.amount > 0 else 1

    payee = plaid_txn.merchant_name or plaid_txn.name or ""
    account = account_id_to_name.get(
        plaid_txn.account_id,
        AccountName(root="Assets", parts=("Plaid", plaid_txn.account_id)),
    )

    metadata = {
        "source": "plaid",
        "plaid_id": plaid_txn.transaction_id,
        "plaid_account_id": plaid_txn.account_id,
        "plaid_pending": str(plaid_txn.pending),
        "plaid_payment_channel": _text(getattr(plaid_txn, "payment_channel", "")),
    }
    pending_id = _text(getattr(plaid_txn, "pending_transaction_id", ""))
    if pending_id:
        metadata["plaid_pending_id"] = pending_id

    return Transaction(
        date=plaid_txn.date,
        flag="*" if not plaid_txn.pending else "!",
        payee=payee,
        narration=plaid_txn.name or "",
        postings=[
            Posting(
                account=account,
                units=Amount(number=amount * sign, currency=currency),
            ),
        ],
        metadata=metadata,
    )


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


class PlaidSyncAdapter:
    def __init__(self, client: PlaidApi, account_id_to_name: dict[str, AccountName]) -> None:
        self._client = client
        self._account_id_to_name = account_id_to_name

    def fetch_transactions(
        self,
        access_token: str,
        cursor: str | None = None,
    ) -> tuple[list[Transaction], list[Transaction], list[str], str | None]:
        added: list[Transaction] = []
        modified: list[Transaction] = []
        removed_ids: list[str] = []

        while True:
            kwargs: dict[str, object] = {"access_token": access_token}
            if cursor is not None:
                kwargs["cursor"] = cursor
            request = TransactionsSyncRequest(**kwargs)
            response: TransactionsSyncResponse = self._client.transactions_sync(request)

            added.extend(
                _map_plaid_transaction(t, self._account_id_to_name)
                for t in response.added
            )
            modified.extend(
                _map_plaid_transaction(t, self._account_id_to_name)
                for t in response.modified
            )
            removed_ids.extend(t.transaction_id for t in response.removed)

            cursor = response.next_cursor

            if not response.has_more:
                break

        return added, modified, removed_ids, cursor
