"""Financial reporting and analytics for invoices.

Calculates:
- Outstanding Accounts Receivable (AR)
- Pending / unbilled revenue
- Overdue sends and payments
- Trailing 12-month and YTD totals
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from src.invoice.client_store import TomlClientDirectory, default_clients_dir
from src.invoice.registry import InvoiceRegistryEntry, get_client_invoices


class InvoiceSummary(BaseModel):
    """Aggregate financial summary for client invoices."""

    as_of: date = Field(default_factory=date.today)
    company_id: str | None = None

    # Counts
    pending_count: int = 0
    outstanding_count: int = 0  # Sent and awaiting payment
    paid_count: int = 0
    overdue_send_count: int = 0  # Pending where issue_date <= as_of
    overdue_payment_count: int = 0  # Sent where due_date < as_of

    # Totals
    total_pending: Decimal = Decimal("0.00")
    total_outstanding: Decimal = Decimal("0.00")
    total_paid_ytd: Decimal = Decimal("0.00")
    total_paid_trailing_12m: Decimal = Decimal("0.00")
    total_overdue_payment: Decimal = Decimal("0.00")

    # Grouped entries
    pending_invoices: list[InvoiceRegistryEntry] = Field(default_factory=list)
    outstanding_invoices: list[InvoiceRegistryEntry] = Field(default_factory=list)
    paid_invoices: list[InvoiceRegistryEntry] = Field(default_factory=list)
    overdue_sends: list[InvoiceRegistryEntry] = Field(default_factory=list)
    overdue_payments: list[InvoiceRegistryEntry] = Field(default_factory=list)


def generate_invoice_summary(
    company_id: str | None = None,
    as_of: date | None = None,
    clients_root: Path | None = None,
) -> InvoiceSummary:
    """Generate a comprehensive accounting and status summary of invoices."""
    root = clients_root or default_clients_dir()
    directory = TomlClientDirectory(root)
    today = as_of or date.today()
    trailing_cutoff = today - timedelta(days=365)
    current_year = today.year

    company_ids = _summary_companies(root, directory, company_id)
    all_entries: list[InvoiceRegistryEntry] = []

    for cid in sorted(company_ids):
        all_entries.extend(get_client_invoices(cid, root))

    summary = InvoiceSummary(as_of=today, company_id=company_id)

    for entry in all_entries:
        if entry.status == "pending":
            summary.pending_count += 1
            summary.total_pending += entry.amount
            summary.pending_invoices.append(entry)
            if entry.issue_date <= today:
                summary.overdue_send_count += 1
                summary.overdue_sends.append(entry)

        elif entry.status == "sent":
            summary.outstanding_count += 1
            summary.total_outstanding += entry.amount
            summary.outstanding_invoices.append(entry)
            if entry.due_date < today:
                summary.overdue_payment_count += 1
                summary.total_overdue_payment += entry.amount
                summary.overdue_payments.append(entry)

        elif entry.status == "issued":
            continue
        elif entry.status == "paid":
            summary.paid_count += 1
            summary.paid_invoices.append(entry)
            if entry.issue_date.year == current_year:
                summary.total_paid_ytd += entry.amount
            if entry.issue_date >= trailing_cutoff:
                summary.total_paid_trailing_12m += entry.amount

    # Sort grouped entries
    summary.pending_invoices.sort(key=lambda e: e.issue_date)
    summary.outstanding_invoices.sort(key=lambda e: e.due_date)
    summary.paid_invoices.sort(key=lambda e: e.issue_date, reverse=True)
    summary.overdue_sends.sort(key=lambda e: e.issue_date)
    summary.overdue_payments.sort(key=lambda e: e.due_date)

    return summary


def _summary_companies(root: Path, directory: TomlClientDirectory, company_id: str | None) -> list[str]:
    """Clients with a descriptor, plus any directory that already has a registry."""
    if company_id:
        return [company_id]
    found = set(directory.list_ids())
    if root.is_dir():
        for child in root.iterdir():
            if child.is_dir() and (child / "invoices" / "invoices.usv").is_file():
                found.add(child.name)
    return sorted(found)
