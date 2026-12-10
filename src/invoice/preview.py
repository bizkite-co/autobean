"""Plain-text view of an invoice file."""

from __future__ import annotations

import tomllib
from pathlib import Path

from src.invoice.clients import AddedWorkItem, PendingInvoiceMetadata
from src.invoice.email_renderer import format_date, format_money, render_plain_text
from src.invoice.registry import draft_invoice_document


def invoice_preview_text(
    company_id: str,
    document: Path,
    clients_root: Path | None = None,
) -> str:
    """Render the invoice the way the email body does.

    A file that is not billable yet still lists its header and added work.
    """
    try:
        return render_plain_text(draft_invoice_document(company_id, document, clients_root))
    except ValueError as exc:
        return _unbilled_preview(document, exc)


def _unbilled_preview(document: Path, exc: ValueError) -> str:
    try:
        raw = tomllib.loads(document.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return str(exc)
    invoice_raw = raw.get("invoice") if isinstance(raw.get("invoice"), dict) else {}
    try:
        meta = PendingInvoiceMetadata.model_validate(invoice_raw)
    except ValueError:
        meta = None
    added: list[AddedWorkItem] = []
    for item in raw.get("added", []):
        try:
            added.append(AddedWorkItem.model_validate(item))
        except ValueError:
            continue
    lines = [
        f"INVOICE {meta.id if meta and meta.id else document.stem}",
        "",
    ]
    if meta and meta.date:
        lines.append(f"Issue Date:  {format_date(meta.date)}")
    if meta and meta.due_date:
        lines.append(f"Due Date:    {format_date(meta.due_date)}")
    if meta and meta.service_period:
        lines.append(f"Coverage:    {meta.service_period}")
    lines.extend(["", f"Not sendable yet: {exc}", "", "ADDED WORK", "-" * 50])
    if not added:
        lines.append("No added work.")
    for item in added:
        disposition = item.disposition.value if item.disposition else "unclassified"
        hours = f"{item.hours} hours" if item.hours is not None else "no hours"
        lines.append(f"- {item.title} — {hours} — {disposition}")
        if item.description:
            lines.append(f"  {item.description}")
    lines.append("")
    return "\n".join(lines)
