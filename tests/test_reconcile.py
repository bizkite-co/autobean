from datetime import date
from decimal import Decimal
from pathlib import Path

from src.reconcile.cash import correct_texts
from src.reconcile.journal import complete_deposit, parse_transactions, replace_receivable, stamp_source
from src.reconcile.log import read_records, write_record
from src.reconcile.match import Deposit, OpenInvoice, match_deposits

PLAID = """2026-12-04 * "ACME VENDOR PMT" "ACME VENDOR PMT"
  plaid_id: "pay5300"
  plaid_account_id: "acct"
  plaid_pending: "False"
  plaid_payment_channel: "other"
  * Assets:Bank:Checking  5300.0 USD

2026-10-16 * "ACME VENDOR PMT" "ACME VENDOR PMT"
  plaid_id: "pay2000"
  plaid_pending: "False"
  * Assets:Bank:Checking  2000.0 USD
"""


def _invoice(invoice_id: str, issued: date, amount: str) -> OpenInvoice:
    return OpenInvoice(
        client_id="acme",
        invoice_id=invoice_id,
        issue_date=issued,
        amount=Decimal(amount),
        currency="USD",
        aliases=("ACME",),
        credits=(("Income:Consulting:Acme", Decimal(amount)),),
    )


def _deposit(plaid_id: str, posted: date, amount: str, payee: str = "ACME INS VENDOR PMT") -> Deposit:
    return Deposit(plaid_id, posted, Decimal(amount), "USD", payee, payee, False, "")


def test_unique_amount_links_and_allows_five_early_days() -> None:
    invoices = [_invoice("1063", date(2026, 11, 10), "5300.00"), _invoice("1064", date(2026, 12, 9), "15950.00")]
    early = _deposit("early", date(2026, 11, 5), "5300.00")
    too_early = _deposit("sooner", date(2026, 11, 4), "5300.00")
    decisions = match_deposits([early, too_early], invoices)
    by_id = {item.deposit.plaid_id: item for item in decisions}
    assert by_id["early"].invoice is not None
    assert by_id["early"].invoice.invoice_id == "1063"
    assert by_id["sooner"].invoice is None
    assert "5 days" in by_id["sooner"].reason


def test_two_invoices_and_a_near_amount_stay_unmatched() -> None:
    invoices = [
        _invoice("1063", date(2026, 11, 10), "5300.00"),
        _invoice("1063b", date(2026, 11, 1), "5300.00"),
    ]
    same = _deposit("same", date(2026, 12, 4), "5300.00")
    near = _deposit("near", date(2026, 12, 4), "5300.01")
    decisions = {item.deposit.plaid_id: item for item in match_deposits([same, near], invoices)}
    assert decisions["same"].invoice is None
    assert "more than one" in decisions["same"].reason
    assert decisions["near"].invoice is None
    assert "no open invoice" in decisions["near"].reason


def test_completion_credits_income_and_keeps_the_bank_line() -> None:
    credits = (
        ("Income:Consulting:Acme", Decimal("2000.00")),
        ("Income:Consulting:Acme", Decimal("1050.00")),
        ("Income:Consulting:Acme", Decimal("2250.00")),
    )
    updated, before, after = complete_deposit(
        PLAID,
        "pay5300",
        invoice_id="1063",
        reconciliation_id="link-pay5300",
        credits=credits,
    )
    assert before != after
    parsed = {txn.metadata["plaid_id"]: txn for txn in parse_transactions(updated)}
    linked = parsed["pay5300"]
    assert linked.metadata["invoice_id"] == "1063"
    assert linked.metadata["source"] == "plaid"
    assert linked.metadata["basis"] == "cash"
    accounts = [posting[0] for posting in linked.postings]
    assert accounts.count("Assets:Bank:Checking") == 1
    assert "Assets:AccountsReceivable:Acme" not in accounts
    amounts = [posting[1] for posting in linked.postings if posting[0] == "Income:Consulting:Acme"]
    assert amounts == [Decimal("-2000.00"), Decimal("-1050.00"), Decimal("-2250.00")]
    assert complete_deposit(
        updated,
        "pay5300",
        invoice_id="1063",
        reconciliation_id="link-pay5300",
        credits=credits,
    ) is None


def test_source_stamp_is_idempotent() -> None:
    stamped = stamp_source(PLAID, "plaid", when="plaid_id")
    assert stamped.count('source: "plaid"') == 2
    assert stamp_source(stamped, "plaid", when="plaid_id") == stamped


def test_cash_basis_keeps_the_deposit_and_drops_the_email_date() -> None:
    invoice_journal = """2026-10-26 * "Acme" "Invoice 1062"
  invoice_id: "1062"
  Assets:AccountsReceivable:Acme  2,258.55 USD
  Income:Consulting:Acme  -2,000.00 USD
  Expenses:Reimbursable:Acme  -258.55 USD

2026-10-29 * "acme" "Payment for Invoice 1062"
  invoice_id: "1062"
  Assets:Bank:Checking  2,258.55 USD
  Assets:AccountsReceivable:Acme  -2,258.55 USD

2026-11-10 * "Acme" "Invoice 1063"
  invoice_id: "1063"
  Assets:AccountsReceivable:Acme  5,300.00 USD
  Income:Consulting:Acme  -2,000.00 USD
  Income:Consulting:Acme  -1,050.00 USD
  Income:Consulting:Acme  -2,250.00 USD

2026-12-09 * "Acme" "Invoice 1064"
  invoice_id: "1064"
  Assets:AccountsReceivable:Acme  15,950.00 USD
  Income:Consulting:Acme  -15,950.00 USD
"""
    plaid = """2026-12-04 * "ACME INS" "ACME INS"
  plaid_id: "pay5300"
  plaid_pending: "False"
  invoice_id: "1063"
  Assets:AccountsReceivable:Acme  -5,300.00 USD
  * Assets:Bank:Checking  5300.0 USD

2026-10-29 * "ACME INS" "ACME INS"
  plaid_id: "pay2258"
  plaid_pending: "False"
  * Assets:Bank:Checking  2258.55 USD
"""
    new_invoice, new_plaid, changes = correct_texts(invoice_journal, {"plaid.beancount": plaid})
    assert "Invoice 1063" not in new_invoice
    assert "Invoice 1064" not in new_invoice
    assert "Payment for Invoice 1062" not in new_invoice
    deposit = {txn.metadata["plaid_id"]: txn for txn in parse_transactions(new_plaid["plaid.beancount"])}
    paid = deposit["pay5300"]
    assert paid.metadata["basis"] == "cash"
    assert [posting[1] for posting in paid.postings if posting[0].startswith("Income")] == [
        Decimal("-2000.00"),
        Decimal("-1050.00"),
        Decimal("-2250.00"),
    ]
    assert ("Assets:Bank:Checking", Decimal("5300.0"), "USD") in [
        (posting[0], posting[1], posting[2]) for posting in paid.postings
    ]
    attached = deposit["pay2258"]
    assert attached.metadata["invoice_id"] == "1062"
    assert "Assets:AccountsReceivable" not in new_plaid["plaid.beancount"]
    actions = {change.invoice_id: change.action for change in changes}
    assert actions == {"1062": "attach", "1063": "restate", "1064": "drop"}
    again_invoice, again_plaid, again = correct_texts(new_invoice, new_plaid)
    assert again_invoice == new_invoice
    assert again_plaid == new_plaid
    assert again == []
    assert replace_receivable(new_plaid["plaid.beancount"], "pay5300", ()) is None


def test_record_is_written_once(tmp_path: Path) -> None:
    record = {
        "id": "link-pay5300",
        "created_at": "2026-12-10T00:00:00+00:00",
        "outcome": "applied",
        "amount": "5300.00",
    }
    first = write_record(tmp_path, record)
    second = write_record(tmp_path, {**record, "created_at": "2026-12-11T00:00:00+00:00", "outcome": "changed"})
    assert first == second
    stored = read_records(tmp_path)
    assert stored[0]["outcome"] == "applied"
