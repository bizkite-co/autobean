"""Double-entry Beancount journaling and audit logging for invoices."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from src.books import ledger_dir

if TYPE_CHECKING:
    from src.invoice.models import Invoice


def _beancount_account_slug(name: str) -> str:
    """Format string into a valid Beancount account sub-segment."""
    cleaned = "".join(ch if ch.isalnum() else "" for ch in name.title())
    return cleaned or "General"


def cash_credits(
    invoice: Invoice,
    company_slug: str,
    *,
    income_account_prefix: str = "Income:Consulting",
    reimbursement_account_prefix: str = "Expenses:Reimbursable",
) -> tuple[tuple[str, Decimal], ...]:
    """Income and reimbursement credits for one invoice. Amounts are positive."""
    subsegment = _beancount_account_slug(company_slug)
    income_account = f"{income_account_prefix}:{subsegment}"
    reimb_account = f"{reimbursement_account_prefix}:{subsegment}"
    credits: list[tuple[str, Decimal]] = []
    for item in invoice.line_items:
        line_total = item.quantity * item.unit_price
        product = item.product.lower()
        account = reimb_account if "reimbursement" in product or "cyberpower" in product else income_account
        credits.append((account, line_total))
    return tuple(credits)


def format_invoice_issued_beancount(
    invoice: Invoice,
    company_slug: str,
    *,
    ar_account_prefix: str = "Assets:AccountsReceivable",
    income_account_prefix: str = "Income:Consulting",
    reimbursement_account_prefix: str = "Expenses:Reimbursable",
) -> str:
    """Format an accrual receivable. The books do not record this on send."""
    subsegment = _beancount_account_slug(company_slug)
    ar_account = f"{ar_account_prefix}:{subsegment}"

    issue_date_str = invoice.issue_date.isoformat()
    client_name = invoice.client_name or company_slug

    lines = [
        f'{issue_date_str} * "{client_name}" "Invoice {invoice.invoice_id}"',
        f'  invoice_id: "{invoice.invoice_id}"',
        '  source: "invoice"',
        f'  due_date: "{invoice.due_date.isoformat()}"',
    ]
    if invoice.pay_url:
        lines.append(f'  pay_url: "{invoice.pay_url}"')

    lines.append(f"  {ar_account}  {invoice.subtotal:,.2f} USD")
    for account, line_total in cash_credits(
        invoice,
        company_slug,
        income_account_prefix=income_account_prefix,
        reimbursement_account_prefix=reimbursement_account_prefix,
    ):
        lines.append(f"  {account}  -{line_total:,.2f} USD")

    return "\n".join(lines)


def format_invoice_paid_beancount(
    invoice_id: str,
    company_slug: str,
    amount: Decimal,
    paid_date: dt.date,
    *,
    bank_account: str = "Assets:Bank:Checking",
    income_account_prefix: str = "Income:Consulting",
    invoice: Invoice | None = None,
) -> str:
    """Format the cash entry recorded when an invoice is paid.

    The bank posting is the deposit. Income is credited on that same date.
    Sending the invoice does not produce a ledger entry.
    """
    subsegment = _beancount_account_slug(company_slug)
    if invoice is not None:
        credits = cash_credits(invoice, company_slug, income_account_prefix=income_account_prefix)
        bank = sum((credit for _, credit in credits), Decimal("0"))
    else:
        credits = ((f"{income_account_prefix}:{subsegment}", amount),)
        bank = amount

    lines = [
        f'{paid_date.isoformat()} * "{company_slug}" "Payment for Invoice {invoice_id}"',
        f'  invoice_id: "{invoice_id}"',
        '  source: "invoice"',
        '  basis: "cash"',
        f"  {bank_account}  {bank:,.2f} USD",
    ]
    for account, credit in credits:
        lines.append(f"  {account}  -{credit:,.2f} USD")
    return "\n".join(lines)


def append_to_journal(
    entry_text: str,
    ledger_path: Path | None = None,
) -> Path:
    """Append a Beancount transaction block to the ledger file."""
    path = ledger_path or (ledger_dir() / "invoices.beancount")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        if existing and not existing.endswith("\n\n"):
            if not existing.endswith("\n"):
                existing += "\n"
            existing += "\n"
        new_content = existing + entry_text.strip() + "\n\n"
        path.write_text(new_content, encoding="utf-8")
    except OSError:
        # Gracefully handle read-only filesystem environments (e.g. sandboxed runs)
        pass
    return path


def log_invoice_event(
    message: str,
    log_path: Path | None = None,
) -> Path:
    """Append a timestamped log line to the invoice execution journal."""
    path = log_path or (ledger_dir() / "invoice_activity.log")
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
    line = f"[{timestamp}] {message.strip()}\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        # Gracefully handle read-only filesystem environments (e.g. sandboxed runs)
        pass
    return path
