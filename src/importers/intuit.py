"""QuickBooks Self-Employed transactions from an Intuit data download.

The download is a zip, or a directory, of ``transactions_realms_*.txt`` and
``accounts_realms_*.txt`` JSON files. Re-running the import appends only rows
whose external ids are not already in the ledger.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

from src.adapters.beancount_target import format_transactions
from src.importers.identity import account_component, dedup_fingerprint, valid_account, without_existing
from src.ledger.service import DefaultLedgerService
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction

_TRANSFER_CATEGORIES = frozenset(
    {
        "Transfer",
        "Credit Card Payment",
        "Loan Payment",
        "Check",
        "Cash & ATM",
        "Investments",
        "Buy",
        "Sell",
        "Loans",
    }
)

_CATEGORY_ACCOUNTS = {
    "Groceries": "Expenses:Food:Groceries",
    "Restaurants": "Expenses:Food:Dining",
    "Fast Food": "Expenses:Food:Dining",
    "Coffee Shops": "Expenses:Food:Dining",
    "Food & Dining": "Expenses:Food:Dining",
    "Alcohol & Bars": "Expenses:Food:Dining",
    "Shopping": "Expenses:Shopping",
    "Clothing": "Expenses:Shopping",
    "Electronics & Software": "Expenses:Subscriptions",
    "Books": "Expenses:Shopping",
    "Movies & DVDs": "Expenses:Entertainment",
    "Music": "Expenses:Entertainment",
    "Entertainment": "Expenses:Entertainment",
    "Amusement": "Expenses:Entertainment",
    "Games": "Expenses:Entertainment",
    "Gas & Fuel": "Expenses:Transport:Gas",
    "Auto & Transport": "Expenses:Transport",
    "Rental Car & Taxi": "Expenses:Transport",
    "Parking": "Expenses:Transport",
    "Air Travel": "Expenses:Transport",
    "Service & Parts": "Expenses:Transport",
    "Hotel": "Expenses:Travel:Lodging",
    "Travel": "Expenses:Travel",
    "Mortgage & Rent": "Expenses:Housing:Rent",
    "Home": "Expenses:Housing",
    "Home Services": "Expenses:Housing",
    "Home Improvement": "Expenses:Housing",
    "Furnishings": "Expenses:Housing",
    "Utilities": "Expenses:Housing:Utilities",
    "Bills & Utilities": "Expenses:Housing:Utilities",
    "Internet": "Expenses:Housing:Utilities",
    "Home Phone": "Expenses:Housing:Utilities",
    "Television": "Expenses:Housing:Utilities",
    "Auto Insurance": "Expenses:Insurance",
    "Pharmacy": "Expenses:Healthcare",
    "Doctor": "Expenses:Healthcare",
    "Dentist": "Expenses:Healthcare",
    "Hair": "Expenses:Healthcare",
    "Gym": "Expenses:Healthcare",
    "Bank Fee": "Expenses:Fees:Bank",
    "Fees & Charges": "Expenses:Fees",
    "Finance Charge": "Expenses:Fees:Interest",
    "Late Fee": "Expenses:Fees",
    "Service Fee": "Expenses:Fees",
    "Trade Commissions": "Expenses:Fees",
    "Charity": "Expenses:Charity",
    "Gift": "Expenses:Charity",
    "Taxes": "Expenses:Taxes",
    "State Tax": "Expenses:Taxes",
    "Education": "Expenses:Education",
    "Tuition": "Expenses:Education",
    "Kids": "Expenses:Family",
    "Kids Activities": "Expenses:Family",
    "Pet Food & Supplies": "Expenses:Family",
    "Advertising": "Expenses:Business:Advertising",
    "Business Services": "Expenses:Business:Services",
    "Legal": "Expenses:Business:Legal",
    "Printing": "Expenses:Business:Office",
    "Shipping": "Expenses:Business:Shipping",
    "Financial": "Expenses:Business:Financial",
    "Income": "Income:Business",
    "Paycheck": "Income:Salary",
    "Interest Income": "Income:Interest",
    "Dividend & Cap Gains": "Income:Investments",
    "Reimbursement": "Income:Reimbursement",
}


@dataclass(frozen=True)
class IntuitAccount:
    urn: str
    category: str
    account_type: str
    mask: str
    institution: str
    name: str


@dataclass(frozen=True)
class IntuitImportResult:
    read: int
    duplicates_in_source: int
    undated: int
    already_imported: int
    written: int
    path: str


def import_intuit(source: Path, ledger_dir: Path) -> IntuitImportResult:
    """Import an Intuit download. A second run writes nothing new."""
    parsed, duplicates, undated = load_intuit_transactions(source)
    existing = DefaultLedgerService(ledger_dir).load_all_transactions() if ledger_dir.exists() else []
    fresh = without_existing(parsed, existing)
    path = ledger_dir / "intuit" / "qbse.beancount"
    if fresh:
        append_transactions(path, fresh)
    return IntuitImportResult(
        read=len(parsed) + duplicates + undated,
        duplicates_in_source=duplicates,
        undated=undated,
        already_imported=len(parsed) - len(fresh),
        written=len(fresh),
        path=str(path),
    )


def load_intuit_transactions(source: Path) -> tuple[list[Transaction], int, int]:
    """Return kept transactions, in-file duplicates, and rows with no date."""
    accounts = _load_accounts(source)
    raw_rows = _load_transaction_rows(source)
    best: dict[str, tuple[str, Transaction]] = {}
    undated = 0
    order: list[str] = []
    for row in raw_rows:
        txn = _to_transaction(row, accounts)
        if txn is None:
            undated += 1
            continue
        key = txn.metadata["intuit-id"]
        modified = str(row.get("lastModifiedTimestamp") or row.get("createdTimestamp") or "")
        if key not in best:
            order.append(key)
            best[key] = (modified, txn)
            continue
        if modified >= best[key][0]:
            best[key] = (modified, txn)
    kept = [best[key][1] for key in order]
    duplicates = len(raw_rows) - undated - len(kept)
    kept.sort(key=lambda txn: (txn.date, txn.metadata["intuit-id"]))
    return kept, duplicates, undated


def append_transactions(path: Path, transactions: list[Transaction]) -> None:
    """Append transactions and any account opens the file does not already have."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    accounts: set[str] = set()
    for txn in transactions:
        for posting in txn.postings:
            accounts.add(posting.account.to_string())
    missing = sorted(name for name in accounts if f"open {name} " not in existing and valid_account(name))
    body = format_transactions(transactions).rstrip() + "\n"
    opens = "".join(f"1900-01-01 open {name} USD\n" for name in missing)
    if not existing:
        path.write_text(opens + ("\n" if opens else "") + body, encoding="utf-8")
        return
    prefix = opens if opens else ""
    path.write_text(prefix + existing.rstrip() + "\n\n" + body, encoding="utf-8")


def _load_accounts(source: Path) -> dict[str, IntuitAccount]:
    accounts: dict[str, IntuitAccount] = {}
    for _name, payload in _iter_payloads(source):
        if "accounts_realms_" not in _name or "credentials" in _name:
            continue
        for row in _json_rows(payload):
            account = _account_from_row(row)
            if account is None:
                continue
            accounts[account.urn] = account
            provider = str(row.get("providerAccountId") or "")
            if provider.isdigit():
                accounts.setdefault(provider, account)
    return accounts


def _load_transaction_rows(source: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, payload in _iter_payloads(source):
        if "transactions_realms_" not in name:
            continue
        rows.extend(_json_rows(payload))
    return rows


def _iter_payloads(source: Path) -> list[tuple[str, bytes]]:
    if source.is_dir():
        return [
            (str(path.relative_to(source)), path.read_bytes())
            for path in sorted(source.rglob("*"))
            if path.is_file()
        ]
    if source.suffix.lower() == ".zip" or zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            return [
                (info.filename, archive.read(info))
                for info in archive.infolist()
                if not info.is_dir() and _is_book_file(info.filename)
            ]
    raise ValueError(f"Intuit import expects a zip or a directory: {source}")


def _is_book_file(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    if "credential" in base.lower():
        return False
    return base.startswith(("transactions_realms_", "accounts_realms_"))


def _json_rows(payload: bytes) -> list[dict[str, Any]]:
    text = payload.decode("utf-8").strip()
    if not text:
        return []
    data = json.loads(text, parse_float=Decimal)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("transactions", "accounts", "data"):
            value = data.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        return [data]
    return []


def _account_from_row(row: dict[str, Any]) -> IntuitAccount | None:
    urn = str(row.get("accountId") or row.get("id") or "")
    if not urn.startswith("urn:"):
        return None
    mask = _mask(str(row.get("accountNumberMasked") or ""))
    institution = str(row.get("providerName") or row.get("nickName") or "Unknown")
    name = str(row.get("nickName") or row.get("displayName") or row.get("description") or "")
    return IntuitAccount(
        urn=urn,
        category=str(row.get("accountCategory") or ""),
        account_type=str(row.get("accountType") or row.get("normalizedAccountType") or ""),
        mask=mask,
        institution=institution,
        name=name,
    )


def _to_transaction(row: dict[str, Any], accounts: dict[str, IntuitAccount]) -> Transaction | None:
    when, date_source = _row_date(row)
    if when is None:
        return None
    amount = _decimal(row.get("amount"))
    currency = str(row.get("currencyCode") or row.get("currency") or "USD").upper()
    account = _match_account(row, accounts)
    account_name = _beancount_account(account, str(row.get("transactionAccountId") or ""))
    category = str(row.get("categoryName") or "Uncategorized").strip() or "Uncategorized"
    counter = _counter_account(category, amount)
    description = str(row.get("description") or "").strip()
    provider = str(row.get("L10_provider_description") or "").strip()
    merchant = str(row.get("merchant") or "").strip()
    payee = merchant or description or provider
    narration = description if description and description != payee else provider
    if narration == payee:
        narration = ""
    memo = str(row.get("memo") or "").strip()
    if memo and memo not in {payee, narration}:
        narration = f"{narration} {memo}".strip()

    uncategorized = category.lower() == "uncategorized"
    account_key = account.mask if account and account.mask else str(row.get("transactionAccountId") or "")
    fingerprint_source = provider or description or merchant
    fingerprint = dedup_fingerprint(when.isoformat(), amount, account_key, fingerprint_source)
    metadata = _metadata(row, account, category, fingerprint, date_source)
    return Transaction(
        date=when,
        flag="!" if uncategorized else "*",
        payee=payee,
        narration=narration,
        postings=[
            Posting(account=AccountName.from_string(account_name), units=Amount(number=amount, currency=currency)),
            Posting(
                account=AccountName.from_string(counter),
                units=Amount(number=-amount, currency=currency),
            ),
        ],
        metadata=metadata,
    )


def _metadata(
    row: dict[str, Any],
    account: IntuitAccount | None,
    category: str,
    fingerprint: str,
    date_source: str,
) -> dict[str, str]:
    intuit_id = _identity(row)
    values = {
        "source": "intuit",
        "intuit-id": intuit_id,
        "intuit-transaction-id": _text(row.get("transactionId")),
        "fi-transaction-id": _text(row.get("financialInstitutionTransactionId")),
        "fi-server-transaction-id": _text(row.get("financialInstitutionServerTransactionId")),
        "reference-transaction-id": _text(row.get("referenceTransactionId")),
        "intuit-account-id": account.urn if account else _association_urn(row),
        "intuit-account-ref": _text(row.get("transactionAccountId")),
        "account-mask": account.mask if account else "",
        "institution": account.institution if account else "",
        "account-name": account.name if account else "",
        "account-category": _text(row.get("transactionAccountCategory")) or (account.category if account else ""),
        "qb-category": category,
        "qb-category-id": _text(row.get("categoryId")),
        "schedule-c": _text(row.get("scheduleC")),
        "schedule-c-id": _text(row.get("scheduleCId")),
        "qb-domain": _text(row.get("contextDomain")),
        "qb-type": _text(row.get("transactionType")),
        "qb-status": _text(row.get("status")),
        "merchant-id": _text(row.get("merchantId")),
        "mcc": _text(row.get("merchantCategoryCode")),
        "sic": _text(row.get("standardIndustrialClassificationCode")),
        "check-number": _text(row.get("checkNumber")),
        "card-mask": _text(row.get("cardNumber")),
        "provider-description": _text(row.get("L10_provider_description")),
        "dedup-fingerprint": fingerprint,
        "date-source": date_source if date_source != "posted" else "",
    }
    if values["intuit-transaction-id"] == values["intuit-id"]:
        values["intuit-transaction-id"] = ""
    return {key: value for key, value in values.items() if value}


def _identity(row: dict[str, Any]) -> str:
    urn = _text(row.get("id"))
    if urn:
        return urn
    transaction_id = _text(row.get("transactionId"))
    if transaction_id:
        return transaction_id
    server_id = _text(row.get("financialInstitutionServerTransactionId"))
    if server_id:
        return f"fi-server:{server_id}"
    fi_id = _text(row.get("financialInstitutionTransactionId"))
    account_ref = _text(row.get("transactionAccountId"))
    if fi_id:
        return f"fi:{account_ref}:{fi_id}"
    reference = _text(row.get("referenceTransactionId"))
    amount = _decimal(row.get("amount"))
    when, _source = _row_date(row)
    stamp = when.isoformat() if when else _text(row.get("createdTimestamp"))
    if reference:
        return f"ref:{account_ref}:{reference}:{amount}:{stamp}"
    description = _text(row.get("description"))
    return f"synth:{account_ref}:{amount}:{stamp}:{description}"


def _match_account(row: dict[str, Any], accounts: dict[str, IntuitAccount]) -> IntuitAccount | None:
    urn = _association_urn(row)
    if urn and urn in accounts:
        return accounts[urn]
    ref = _text(row.get("transactionAccountId"))
    return accounts.get(ref)


def _association_urn(row: dict[str, Any]) -> str:
    for value in row.get("associations") or []:
        text = str(value)
        if text.startswith("urn:account:"):
            return text
    return ""


def _beancount_account(account: IntuitAccount | None, fallback_ref: str) -> str:
    if account is None:
        suffix = account_component(fallback_ref or "Unknown")
        return f"Assets:Unknown:{suffix}"
    institution = account_component(account.institution)
    mask = f"X{account.mask}" if account.mask else account_component(fallback_ref or "Account")
    category = account.category.upper()
    kind = account.account_type.upper()
    if category == "LINEOFCREDIT" or "CREDIT" in kind:
        name = f"Assets:CreditCards:{institution}:{mask}"
    elif category == "LOAN" or "LOAN" in kind:
        name = f"Assets:Loans:{institution}:{mask}"
    elif category == "INVESTMENT":
        name = f"Assets:Investments:{institution}:{mask}"
    elif "SAVING" in kind:
        name = f"Assets:Bank:{institution}:Savings:{mask}"
    else:
        name = f"Assets:Bank:{institution}:Checking:{mask}"
    if not valid_account(name):
        return f"Assets:Unknown:{account_component(fallback_ref or institution)}"
    return name


def _counter_account(category: str, amount: Decimal) -> str:
    if category in _TRANSFER_CATEGORIES:
        return "Equity:Transfers"
    if category.lower() == "uncategorized":
        return "Income:Uncategorized" if amount > 0 else "Expenses:Uncategorized"
    mapped = _CATEGORY_ACCOUNTS.get(category)
    if mapped:
        return mapped
    kind = "Income" if amount > 0 else "Expenses"
    return f"{kind}:Qb:{account_component(category)}"


def _row_date(row: dict[str, Any]) -> tuple[date | None, str]:
    for key, source in (
        ("postedDate", "posted"),
        ("transactionDate", "transaction"),
        ("createdTimestamp", "created"),
    ):
        parsed = _parse_date(row.get(key))
        if parsed is not None:
            return parsed, source
    return None, ""


def _parse_date(value: object) -> date | None:
    text = _text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, dict):
        return _decimal(value.get("amount") or value.get("value") or 0)
    text = _text(value) or "0"
    return Decimal(text)


def _mask(value: str) -> str:
    digits = "".join(ch for ch in value if ch.isdigit())
    return digits[-4:] if digits else ""


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()
