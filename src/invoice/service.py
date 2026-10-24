"""Service protocol and implementation for invoice lifecycle operations.

Follows the stations pattern language:
  pending/  ->  sent/  ->  paid/
"""

from __future__ import annotations

import tomllib
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Protocol, runtime_checkable

from src.invoice.client_store import TomlClientDirectory, default_clients_dir
from src.invoice.registry import (
    InvoiceRegistryEntry,
    create_new_invoice,
    get_client_invoices,
    get_client_invoices_dir,
    get_next_invoice_id,
    update_invoice_entry,
)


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
        issue_date: date | None = None,
        due_date: date | None = None,
    ) -> tuple[Path, InvoiceRegistryEntry]:
        """Create a new pending invoice and register it."""
        ...

    def mark_sent(
        self,
        company_id: str,
        invoice_id: str,
        *,
        pdf_bytes: bytes | None = None,
    ) -> Path:
        """Transition invoice from pending -> sent, storing descriptor and optional PDF."""
        ...

    def mark_paid(
        self,
        company_id: str,
        invoice_id: str,
    ) -> Path:
        """Transition invoice from sent -> paid, moving descriptor & PDF to paid/."""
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
        issue_date: date | None = None,
        due_date: date | None = None,
    ) -> tuple[Path, InvoiceRegistryEntry]:
        return create_new_invoice(
            company_id=company_id,
            period=period,
            invoice_id=invoice_id,
            issue_date=issue_date,
            due_date=due_date,
            clients_root=self.clients_root,
        )

    def mark_sent(
        self,
        company_id: str,
        invoice_id: str,
        *,
        pdf_bytes: bytes | None = None,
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
        year = str(date.today().year)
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
        update_invoice_entry(
            company_id=company_id,
            invoice_id=invoice_id,
            status="sent",
            file_path=rel_path,
            clients_root=self.clients_root,
        )
        return target_toml

    def mark_paid(
        self,
        company_id: str,
        invoice_id: str,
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
            # Also try matching prefix or anywhere in sent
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
        update_invoice_entry(
            company_id=company_id,
            invoice_id=invoice_id,
            status="paid",
            file_path=rel_path,
            clients_root=self.clients_root,
        )
        return target_toml
