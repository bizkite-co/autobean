"""Service protocol and implementation for invoice lifecycle operations.

Follows the stations pattern language:
  pending/  ->  sent/  ->  paid/
"""

from __future__ import annotations

import datetime as dt
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from src.invoice.client_store import TomlClientDirectory, default_clients_dir
from src.invoice.journal import (
    append_to_journal,
    format_invoice_issued_beancount,
    format_invoice_paid_beancount,
    log_invoice_event,
)
from src.invoice.registry import (
    InvoiceRegistryEntry,
    create_new_invoice,
    get_client_invoices,
    get_client_invoices_dir,
    get_next_invoice_id,
    update_invoice_entry,
)

if TYPE_CHECKING:
    from src.invoice.models import Invoice


@runtime_checkable
class InvoiceManager(Protocol):
    """Protocol defining invoice state transitions and queries."""

    def list_invoices(self, company_id: str | None = None) -> list[InvoiceRegistryEntry]:
        """List registered invoices for a company or across all clients."""
        ...

    def create_invoice(
        self,
        company_id: str,
        *,
        period: str | None = None,
        invoice_id: str | None = None,
        issue_date: dt.date | None = None,
        due_date: dt.date | None = None,
        service_period: str | None = None,
        service_start: dt.date | None = None,
        service_end: dt.date | None = None,
        payment_terms: str | None = None,
    ) -> tuple[Path, InvoiceRegistryEntry]:
        """Create a new pending invoice and register it."""
        ...

    def mark_sent(
        self,
        company_id: str,
        invoice_id: str,
        *,
        pdf_bytes: bytes | None = None,
        emit_journal: bool = True,
        invoice_obj: Invoice | None = None,
    ) -> Path:
        """Transition invoice from pending -> sent, storing descriptor and optional PDF."""
        ...

    def mark_paid(
        self,
        company_id: str,
        invoice_id: str,
        *,
        emit_journal: bool = True,
        paid_date: dt.date | None = None,
    ) -> Path:
        """Transition invoice from sent -> paid, moving descriptor & PDF to paid/."""
        ...

    def process_due_invoices(
        self,
        target_date: dt.date | None = None,
        *,
        dry_run: bool = False,
        with_stripe: bool = True,
        emit_journal: bool = True,
    ) -> list[tuple[InvoiceRegistryEntry, str]]:
        """Process and send all pending invoices where issue_date <= target_date."""
        ...


class DefaultInvoiceManager:
    """Default implementation of InvoiceManager backed by the filesystem stations layout."""

    def __init__(self, clients_root: Path | None = None) -> None:
        self.clients_root = clients_root or default_clients_dir()
        self.client_dir = TomlClientDirectory(self.clients_root)

    def list_invoices(self, company_id: str | None = None) -> list[InvoiceRegistryEntry]:
        if company_id:
            return get_client_invoices(company_id, self.clients_root)
        all_entries: list[InvoiceRegistryEntry] = []
        for cid in self.client_dir.list_ids():
            all_entries.extend(get_client_invoices(cid, self.clients_root))
        return all_entries

    def create_invoice(
        self,
        company_id: str,
        *,
        period: str | None = None,
        invoice_id: str | None = None,
        issue_date: dt.date | None = None,
        due_date: dt.date | None = None,
        service_period: str | None = None,
        service_start: dt.date | None = None,
        service_end: dt.date | None = None,
        payment_terms: str | None = None,
    ) -> tuple[Path, InvoiceRegistryEntry]:
        return create_new_invoice(
            company_id=company_id,
            period=period,
            invoice_id=invoice_id,
            issue_date=issue_date,
            due_date=due_date,
            service_period=service_period,
            service_start=service_start,
            service_end=service_end,
            payment_terms=payment_terms,
            clients_root=self.clients_root,
        )

    def mark_sent(
        self,
        company_id: str,
        invoice_id: str,
        *,
        pdf_bytes: bytes | None = None,
        emit_journal: bool = True,
        invoice_obj: Invoice | None = None,
    ) -> Path:
        """Move invoice from pending/ to sent/<year>/, archiving PDF if provided."""
        invoices_dir = get_client_invoices_dir(company_id, self.clients_root)
        pending_dir = invoices_dir / "pending"

        # Locate pending file
        matching_file: Path | None = None
        if pending_dir.is_dir():
            for p_file in pending_dir.glob("*.toml"):
                try:
                    data = tomllib.loads(p_file.read_text(encoding="utf-8"))
                    inv = data.get("invoice", {})
                    if str(inv.get("id")) == str(invoice_id):
                        matching_file = p_file
                        break
                except Exception:
                    continue

        if matching_file is None:
            raise FileNotFoundError(f"No pending invoice found with ID {invoice_id} for {company_id}")

        # Determine year
        year = str(dt.date.today().year)
        try:
            data = tomllib.loads(matching_file.read_text(encoding="utf-8"))
            inv = data.get("invoice", {})
            if "date" in inv:
                year = str(inv["date"])[:4]
        except Exception:
            pass

        sent_dir = invoices_dir / "sent" / year
        sent_dir.mkdir(parents=True, exist_ok=True)

        target_toml = sent_dir / f"{invoice_id}.toml"
        matching_file.rename(target_toml)

        # Archive PDF if provided
        if pdf_bytes is not None:
            target_pdf = sent_dir / f"{invoice_id}.pdf"
            target_pdf.write_bytes(pdf_bytes)
        else:
            # Check if pending had an associated PDF
            pending_pdf = matching_file.with_suffix(".pdf")
            if pending_pdf.is_file():
                pending_pdf.rename(sent_dir / f"{invoice_id}.pdf")

        rel_path = f"sent/{year}/{invoice_id}.toml"
        entry = update_invoice_entry(
            company_id=company_id,
            invoice_id=invoice_id,
            status="sent",
            file_path=rel_path,
            clients_root=self.clients_root,
        )

        log_invoice_event(f"Sent invoice #{invoice_id} for {company_id} (${entry.amount:,.2f}) -> {rel_path}")

        if emit_journal and invoice_obj is not None:
            bc_entry = format_invoice_issued_beancount(invoice_obj, company_id)
            append_to_journal(bc_entry)

        return target_toml

    def mark_paid(
        self,
        company_id: str,
        invoice_id: str,
        *,
        emit_journal: bool = True,
        paid_date: dt.date | None = None,
    ) -> Path:
        """Move invoice from sent/<year>/ to paid/<year>/, moving both TOML and PDF."""
        invoices_dir = get_client_invoices_dir(company_id, self.clients_root)
        sent_base = invoices_dir / "sent"

        # Search across years in sent/
        source_toml: Path | None = None
        for toml_path in sent_base.glob(f"**/{invoice_id}.toml"):
            source_toml = toml_path
            break
        if source_toml is None:
            for toml_path in sent_base.glob("**/*.toml"):
                try:
                    data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
                    if str(data.get("invoice", {}).get("id")) == str(invoice_id):
                        source_toml = toml_path
                        break
                except Exception:
                    continue

        if source_toml is None:
            raise FileNotFoundError(f"No sent invoice found with ID {invoice_id} for {company_id}")

        year = source_toml.parent.name
        paid_dir = invoices_dir / "paid" / year
        paid_dir.mkdir(parents=True, exist_ok=True)

        target_toml = paid_dir / f"{invoice_id}.toml"
        source_toml.rename(target_toml)

        # If PDF exists in sent/, move it to paid/
        source_pdf = source_toml.with_suffix(".pdf")
        if source_pdf.is_file():
            source_pdf.rename(paid_dir / f"{invoice_id}.pdf")

        rel_path = f"paid/{year}/{invoice_id}.toml"
        entry = update_invoice_entry(
            company_id=company_id,
            invoice_id=invoice_id,
            status="paid",
            file_path=rel_path,
            clients_root=self.clients_root,
        )

        p_date = paid_date or dt.date.today()
        log_invoice_event(f"Marked invoice #{invoice_id} for {company_id} as PAID (${entry.amount:,.2f}) on {p_date}")

        if emit_journal:
            bc_paid = format_invoice_paid_beancount(invoice_id, company_id, entry.amount, p_date)
            append_to_journal(bc_paid)

        return target_toml

    def process_due_invoices(
        self,
        target_date: dt.date | None = None,
        *,
        dry_run: bool = False,
        with_stripe: bool = True,
        emit_journal: bool = True,
    ) -> list[tuple[InvoiceRegistryEntry, str]]:
        """Process and dispatch all pending invoices where issue_date <= target_date."""
        from src.invoice.generator import generate_invoice_pdf
        from src.invoice.mail import client_test_invoice, send_invoice_email
        from src.invoice.settings import INVOICE_FROM_EMAIL

        today = target_date or dt.date.today()
        due_entries: list[tuple[str, InvoiceRegistryEntry]] = []

        for cid in self.client_dir.list_ids():
            for e in get_client_invoices(cid, self.clients_root):
                if e.status == "pending" and e.issue_date <= today:
                    due_entries.append((cid, e))

        results: list[tuple[InvoiceRegistryEntry, str]] = []

        for cid, entry in due_entries:
            if dry_run:
                msg = f"[DRY RUN] Would compile and dispatch invoice #{entry.invoice_id} ({cid}) for ${entry.amount:,.2f}"
                log_invoice_event(msg)
                results.append((entry, "dry-run"))
                continue

            invoice = client_test_invoice(cid, invoice_id=entry.invoice_id)
            if with_stripe:
                try:
                    from src.invoice.stripe_checkout import attach_checkout_session
                    invoice = attach_checkout_session(invoice)
                except Exception as exc:
                    log_invoice_event(f"Warning: could not attach Stripe session to #{entry.invoice_id}: {exc}")

            pdf_bytes = generate_invoice_pdf(invoice)
            target_email = invoice.client_email or "test@bizkite.net"
            message_id = send_invoice_email(invoice, to_email=target_email, from_email=INVOICE_FROM_EMAIL)

            self.mark_sent(cid, entry.invoice_id, pdf_bytes=pdf_bytes, emit_journal=emit_journal, invoice_obj=invoice)
            results.append((entry, message_id))

        return results
