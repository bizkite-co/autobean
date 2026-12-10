import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from beancount.loader import load_file

from src.importers.intuit import import_intuit, load_intuit_transactions
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction


def _write_export(root: Path, transactions: list[dict]) -> None:
    (root / "accounts_realms_1.txt").write_text(
        json.dumps(
            [
                {
                    "accountId": "urn:account:fdp::accountid:abc",
                    "accountCategory": "DEPOSIT",
                    "accountType": "CHECKING",
                    "accountNumberMasked": "xxxx1966",
                    "providerName": "Chase",
                    "nickName": "BUS COMPLETE CHK",
                }
            ]
        ),
        encoding="utf-8",
    )
    (root / "transactions_realms_0.txt").write_text(json.dumps(transactions), encoding="utf-8")


def _row(**overrides: object) -> dict:
    row = {
        "id": "urn:transaction:fdp::transactionid:one",
        "transactionId": "urn:transaction:fdp::transactionid:one",
        "amount": -12.34,
        "postedDate": "2024-02-01T12:00:00Z",
        "description": "STORE",
        "L10_provider_description": "STORE 123",
        "merchant": "Store",
        "categoryName": "Uncategorized",
        "categoryId": "0",
        "scheduleC": "Advertising",
        "scheduleCId": "10001",
        "financialInstitutionTransactionId": "999",
        "financialInstitutionServerTransactionId": "SERVER1",
        "referenceTransactionId": "054905",
        "associations": ["urn:account:fdp::accountid:abc", "urn:profile:ius::realmid:1"],
        "transactionAccountId": "55",
        "transactionAccountCategory": "DEPOSIT",
        "currencyCode": "USD",
        "transactionType": "POSDEBIT",
        "status": "POSTED",
        "merchantId": "42",
        "merchantCategoryCode": "5999",
        "contextDomain": "BUSINESS",
        "lastModifiedTimestamp": "2024-02-02T00:00:00Z",
    }
    row.update(overrides)
    return row


def test_import_keeps_external_ids_and_is_idempotent(tmp_path: Path) -> None:
    export = tmp_path / "export"
    export.mkdir()
    older = _row(description="OLD", lastModifiedTimestamp="2024-02-01T00:00:00Z")
    newer = _row()
    twin = _row(
        id="urn:transaction:fdp::transactionid:two",
        transactionId="urn:transaction:fdp::transactionid:two",
        financialInstitutionTransactionId="1000",
        financialInstitutionServerTransactionId="SERVER2",
        referenceTransactionId="054906",
        amount=-12.34,
        description="STORE",
        L10_provider_description="STORE 123",
    )
    payment = _row(
        id="urn:transaction:fdp::transactionid:pay",
        transactionId="urn:transaction:fdp::transactionid:pay",
        financialInstitutionTransactionId="1002",
        financialInstitutionServerTransactionId="SERVER3",
        referenceTransactionId="pay-1",
        categoryName="Credit Card Payment",
        scheduleC="Credit Card Payment",
        amount=-50,
        description="Payment",
        L10_provider_description="PAYMENT",
        merchant="",
    )
    _write_export(export, [older, newer, twin, payment])

    ledger = tmp_path / "ledger"
    first = import_intuit(export, ledger)
    assert first.written == 3
    assert first.duplicates_in_source == 1
    assert first.undated == 0

    text = (ledger / "intuit" / "qbse.beancount").read_text(encoding="utf-8")
    assert "urn:transaction:fdp::transactionid:one" in text
    assert "SERVER1" in text
    assert "fi-transaction-id:" in text
    assert "schedule-c:" in text
    assert "qb-category:" in text
    assert "OLD" not in text
    assert "Expenses:Uncategorized" in text
    assert "Equity:Transfers" in text
    entries, errors, _ = load_file(str(ledger / "intuit" / "qbse.beancount"))
    assert errors == []
    txns = [entry for entry in entries if entry.__class__.__name__ == "Transaction"]
    assert len(txns) == 3
    flags = {entry.flag for entry in txns}
    assert "!" in flags
    assert "*" in flags

    second = import_intuit(export, ledger)
    assert second.written == 0
    assert second.already_imported == 3


def test_same_day_twins_both_import_and_one_plaid_match_is_consumed(tmp_path: Path) -> None:
    export = tmp_path / "export"
    export.mkdir()
    _write_export(
        export,
        [
            _row(
                id="urn:transaction:one",
                transactionId="urn:transaction:one",
                financialInstitutionServerTransactionId="A",
            ),
            _row(
                id="urn:transaction:two",
                transactionId="urn:transaction:two",
                financialInstitutionServerTransactionId="B",
                financialInstitutionTransactionId="1001",
            ),
        ],
    )
    parsed, duplicates, undated = load_intuit_transactions(export)
    assert duplicates == 0
    assert undated == 0
    assert len(parsed) == 2

    plaid = Transaction(
        date=date(2024, 2, 1),
        payee="Store",
        postings=[
            Posting(
                account=AccountName.from_string("Assets:Bank:Checking"),
                units=Amount(number=Decimal("-12.34")),
            )
        ],
        metadata={
            "source": "plaid",
            "plaid_id": "plaid-1",
            "dedup-fingerprint": parsed[0].metadata["dedup-fingerprint"],
        },
    )
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    from src.importers.intuit import append_transactions

    append_transactions(ledger / "other.beancount", [plaid])
    result = import_intuit(export, ledger)
    assert result.written == 1
    assert result.already_imported == 1


def test_repeated_bank_reference_keeps_both_rows(tmp_path: Path) -> None:
    export = tmp_path / "export"
    export.mkdir()
    _write_export(
        export,
        [
            _row(
                id="urn:transaction:a",
                transactionId="urn:transaction:a",
                financialInstitutionServerTransactionId="S",
            ),
            _row(
                id="urn:transaction:b",
                transactionId="urn:transaction:b",
                financialInstitutionServerTransactionId="S",
                financialInstitutionTransactionId="999",
                referenceTransactionId="054905",
                description="OTHER",
                L10_provider_description="OTHER",
                amount=-4,
            ),
        ],
    )
    ledger = tmp_path / "ledger"
    result = import_intuit(export, ledger)
    assert result.written == 2


def test_row_without_an_intuit_urn_uses_the_reference_id(tmp_path: Path) -> None:
    export = tmp_path / "export"
    export.mkdir()
    _write_export(
        export,
        [
            _row(
                id=None,
                transactionId=None,
                postedDate=None,
                transactionDate="2023-05-01T12:00:00Z",
                financialInstitutionTransactionId=None,
                financialInstitutionServerTransactionId=None,
                referenceTransactionId="3147605537TC",
                description="Capital One",
                merchant="",
                L10_provider_description="",
            )
        ],
    )
    parsed, _duplicates, undated = load_intuit_transactions(export)
    assert undated == 0
    assert parsed[0].metadata["intuit-id"].startswith("ref:55:3147605537TC:")
    assert parsed[0].metadata["date-source"] == "transaction"
    assert parsed[0].date == date(2023, 5, 1)
