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


def format_invoice_issued_beancount(
    invoice: Invoice,
    company_slug: str,
    *,
    ar_account_prefix: str = "Assets:AccountsReceivable",
    income_account_prefix: str = "Income:Consulting",
    reimbursement_account_prefix: str = "Expenses:Reimbursable",
) -> str:
    """Format a Beancount transaction for an issued invoice (Accounts Receivable)."""
    subsegment = _beancount_account_slug(company_slug)
    ar_account = f"{ar_account_prefix}:{subsegment}"
    income_account = f"{income_account_prefix}:{subsegment}"
    reimb_account = f"{reimbursement_account_prefix}:{subsegment}"

    issue_date_str = invoice.issue_date.isoformat()
    client_name = invoice.client_name or company_slug

    lines = [
        f'{issue_date_str} * "{client_name}" "Invoice {invoice.invoice_id}"',
        f"  invoice_id: \"{invoice.invoice_id}\"",
        f"  due_date: \"{invoice.due_date.isoformat()}\"",
    ]
    if invoice.pay_url:
        lines.append(f'  pay_url: "{invoice.pay_url}"')

    # Debit Accounts Receivable with total amount
    lines.append(f"  {ar_account}  {invoice.subtotal:,.2f} USD")

    # Credit each line item
    for item in invoice.line_items:
        line_total = item.quantity * item.unit_price
        if "reimbursement" in item.product.lower() or "cyberpower" in item.product.lower():
            # Pass-through reimbursement credit
            lines.append(f"  {reimb_account}  -{line_total:,.2f} USD")
        else:
            # Service income credit
            lines.append(f"  {income_account}  -{line_total:,.2f} USD")

    return "\n".join(lines)


def format_invoice_paid_beancount(
    invoice_id: str,
    company_slug: str,
    amount: Decimal,
    paid_date: dt.date,
    *,
    bank_account: str = "Assets:Bank:Checking",
    ar_account_prefix: str = "Assets:AccountsReceivable",
) -> str:
    """Format a Beancount transaction for a cleared invoice payment."""
    subsegment = _beancount_account_slug(company_slug)
    ar_account = f"{ar_account_prefix}:{subsegment}"

    lines = [
        f'{paid_date.isoformat()} * "{company_slug}" "Payment for Invoice {invoice_id}"',
        f'  invoice_id: "{invoice_id}"',
        f"  {bank_account}  {amount:,.2f} USD",
        f"  {ar_account}  -{amount:,.2f} USD",
    ]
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
