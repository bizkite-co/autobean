"""QuickBooks customer invoices.

The bank download stores each outbound invoice as ``Invoice-<id>.pdf``.
Intuit also emails that same PDF as "New payment request from <company> -
invoice <id>". The audit log records the invoice number, and the PDF holds
the lines. This module copies that document into the book. It does not post
the cash again.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

_INVOICE_PDF = re.compile(r"Invoice-(\d+)\.pdf$", re.IGNORECASE)
_MONEY = re.compile(r"[−-]\$[\d,]+\.\d{2}|\$[\d,]+\.\d{2}")
_ITEM = re.compile(r"(?m)^(?=\s*\d+\.\s)")


@dataclass(frozen=True)
class InvoiceLine:
    title: str
    amount: Decimal
    description: str = ""
    quantity: str = ""
    rate: Decimal | None = None


@dataclass(frozen=True)
class QuickbooksInvoice:
    invoice_id: str
    issued: date
    due: date | None
    bill_to: str
    lines: tuple[InvoiceLine, ...]
    total: Decimal
    note: str = ""

    @property
    def client_slug(self) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", self.bill_to.lower()).strip("-")
        return slug or "customer"


def parse_invoice_text(text: str) -> QuickbooksInvoice:
    """Read one ``pdftotext -layout`` invoice. The lines are the billed lines."""
    invoice_id = _required(r"Invoice no\.:\s*(\d+)", text, "invoice number")
    issued = _parse_date(_required(r"Invoice date:\s*([0-9/]+)", text, "invoice date"))
    due_raw = re.search(r"Due date:\s*([0-9/]+)", text)
    due = _parse_date(due_raw.group(1)) if due_raw else None
    bill_to = _bill_to(text)
    total = _money(_required(r"Total\s+(\$?[−-]?\$?[\d,]+\.\d{2})", text, "total"))
    lines = _lines(text)
    note = _note(text)
    return QuickbooksInvoice(
        invoice_id=invoice_id,
        issued=issued,
        due=due,
        bill_to=bill_to,
        lines=lines,
        total=total,
        note=note,
    )


def render_invoice_toml(document: QuickbooksInvoice) -> str:
    """Invoice descriptor for ``invoices/issued/<year>/<id>/``.

    A retainer is added work at the retainer disposition. Every billed amount,
    including a credit, stays on ``[[line]]`` so the document total is the sum
    of those amounts. A credit is not a reimbursement: a reimbursement is a
    charge the customer pays.
    """
    lines = [
        "#:schema ../../../../../invoice.schema.json",
        f"# QuickBooks invoice {document.invoice_id}. The PDF beside this file is the customer copy.",
        "",
        "[invoice]",
        f'id = "{document.invoice_id}"',
        f"date = {document.issued.isoformat()}",
    ]
    if document.due is not None:
        lines.append(f"due_date = {document.due.isoformat()}")
    lines.append(f'period = "{document.issued.strftime("%Y-%m")}"')
    if document.note:
        lines.append(f"notes = {_toml(document.note)}")
    used: set[str] = set()
    for item in document.lines:
        if "retainer" not in item.title.casefold():
            continue
        slug = _slug(item.title)
        number = 2
        candidate = slug
        while candidate in used:
            candidate = f"{slug}-{number}"
            number += 1
        used.add(candidate)
        lines.extend(
            [
                "",
                "[[added]]",
                f"id = {_toml(candidate)}",
                'disposition = "retainer"',
                f"title = {_toml(item.title)}",
            ]
        )
        if item.description:
            lines.append(f"description = {_toml(item.description)}")
    for item in document.lines:
        lines.extend(["", "[[line]]", f"title = {_toml(item.title)}"])
        if item.description:
            lines.append(f"description = {_toml(item.description)}")
        if item.quantity:
            lines.append(f"quantity = {_toml(item.quantity)}")
        if item.rate is not None:
            lines.append(f"rate = {_toml(_decimal(item.rate))}")
        lines.append(f"amount = {_toml(_decimal(item.amount))}")
    lines.append("")
    return "\n".join(lines)


@dataclass(frozen=True)
class ImportResult:
    written: tuple[str, ...]
    skipped: tuple[str, ...]
    mismatched: tuple[str, ...]


def import_quickbooks_invoices(source: Path, clients_root: Path) -> ImportResult:
    """Write one folder per customer invoice PDF under ``clients_root``.

    An invoice id that already has a descriptor anywhere under that root is
    left alone. ``1061`` through ``1064`` stay the Autobean copies.
    """
    written: list[str] = []
    skipped: list[str] = []
    mismatched: list[str] = []
    existing = _existing_ids(clients_root)
    for invoice_id, pdf in _customer_pdfs(source):
        if invoice_id in existing:
            skipped.append(invoice_id)
            continue
        document = parse_invoice_text(_pdf_text(pdf))
        if sum((line.amount for line in document.lines), Decimal("0")) != document.total:
            mismatched.append(invoice_id)
        dest = (
            clients_root
            / document.client_slug
            / "invoices"
            / "quickbooks"
            / f"{document.issued.year}"
            / invoice_id
        )
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"{invoice_id}.toml").write_text(render_invoice_toml(document), encoding="utf-8")
        (dest / f"Invoice-{invoice_id}.pdf").write_bytes(pdf)
        written.append(invoice_id)
        existing.add(invoice_id)
    return ImportResult(written=tuple(written), skipped=tuple(skipped), mismatched=tuple(mismatched))


def adopt_quickbooks_invoices(clients_root: Path) -> ImportResult:
    """Move PDF copies into ``issued/`` and register them.

    Status ``issued`` means the customer was billed. It is not outstanding
    and it is not paid. An id already in that client's registry is left
    alone, so 1061 through 1064 stay as they are.
    """
    from src.invoice.registry import InvoiceRegistryEntry, read_registry, record_invoice_in_registry

    written: list[str] = []
    skipped: list[str] = []
    mismatched: list[str] = []
    folders = [path for path in clients_root.glob("*/invoices/quickbooks/*/*") if path.is_dir()]
    for folder in sorted(folders):
        pdfs = list(folder.glob("Invoice-*.pdf"))
        if len(pdfs) != 1:
            continue
        match = _INVOICE_PDF.search(pdfs[0].name)
        if match is None:
            continue
        document = parse_invoice_text(_pdf_text(pdfs[0].read_bytes()))
        invoice_id = document.invoice_id
        invoices_dir = clients_root / document.client_slug / "invoices"
        present = {entry.invoice_id for entry in read_registry(invoices_dir / "invoices.usv")}
        if invoice_id in present:
            skipped.append(invoice_id)
            continue
        if sum((line.amount for line in document.lines), Decimal("0")) != document.total:
            mismatched.append(invoice_id)
        dest = invoices_dir / "issued" / str(document.issued.year) / invoice_id
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"{invoice_id}.toml").write_text(render_invoice_toml(document), encoding="utf-8")
        (dest / pdfs[0].name).write_bytes(pdfs[0].read_bytes())
        record_invoice_in_registry(
            document.client_slug,
            InvoiceRegistryEntry(
                invoice_id=invoice_id,
                period=document.issued.strftime("%Y-%m"),
                issue_date=document.issued,
                due_date=document.due or document.issued,
                amount=document.total,
                status="issued",
                file_path=f"issued/{document.issued.year}/{invoice_id}/{invoice_id}.toml",
            ),
            clients_root,
        )
        shutil.rmtree(folder)
        written.append(invoice_id)
    for year_dir in clients_root.glob("*/invoices/quickbooks/*"):
        if year_dir.is_dir() and not any(year_dir.iterdir()):
            year_dir.rmdir()
    for quickbooks in clients_root.glob("*/invoices/quickbooks"):
        if quickbooks.is_dir() and not any(quickbooks.iterdir()):
            quickbooks.rmdir()
    return ImportResult(written=tuple(written), skipped=tuple(skipped), mismatched=tuple(mismatched))


def _customer_pdfs(source: Path) -> list[tuple[str, bytes]]:
    if source.is_dir():
        found = []
        for path in sorted(source.rglob("Invoice-*.pdf")):
            match = _INVOICE_PDF.search(path.name)
            if match:
                found.append((match.group(1), path.read_bytes()))
        return found
    if not zipfile.is_zipfile(source):
        raise ValueError(f"{source} is not a QuickBooks download.")
    extracted: list[tuple[str, bytes]] = []
    with zipfile.ZipFile(source) as archive:
        for name in archive.namelist():
            match = _INVOICE_PDF.search(name.rsplit("/", 1)[-1])
            if match:
                extracted.append((match.group(1), archive.read(name)))
    return sorted(extracted, key=lambda item: int(item[0]))


def _pdf_text(pdf: bytes) -> str:
    try:
        completed = subprocess.run(
            ["pdftotext", "-layout", "-", "-"],
            input=pdf,
            capture_output=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("pdftotext is required to read QuickBooks invoice PDFs.") from exc
    return completed.stdout.decode("utf-8", errors="replace")


def _existing_ids(clients_root: Path) -> set[str]:
    found: set[str] = set()
    if not clients_root.is_dir():
        return found
    for path in clients_root.glob("*/invoices/**/*.toml"):
        if path.stem.isdigit():
            found.add(path.stem)
    return found


def _bill_to(text: str) -> str:
    match = re.search(r"Bill to[^\n]*\n\s*([^\n]+)", text)
    if match is None:
        raise ValueError("Invoice PDF has no Bill to line.")
    name = match.group(1).split("Invoice", 1)[0].strip()
    if not name:
        raise ValueError("Invoice PDF has an empty Bill to line.")
    return name


def _lines(text: str) -> tuple[InvoiceLine, ...]:
    if "Product or service" not in text:
        return ()
    region = text.split("Product or service", 1)[1]
    region = region.split("\n", 1)[1] if "\n" in region else ""
    region = re.split(r"\n\s*Total\b", region, maxsplit=1)[0]
    items: list[InvoiceLine] = []
    for part in _ITEM.split(region):
        if not re.match(r"\s*\d+\.\s", part):
            continue
        line = _line(part)
        if line is not None:
            items.append(line)
    return tuple(items)


def _line(part: str) -> InvoiceLine | None:
    moneys = list(_MONEY.finditer(part))
    if not moneys:
        return None
    amount = _money(moneys[-1].group(0))
    rate = _money(moneys[-2].group(0)) if len(moneys) >= 2 else None
    body = part
    for found in reversed(moneys):
        body = body[: found.start()] + " " + body[found.end() :]
    body = re.sub(r"^\s*\d+\.\s*", "", body)
    quantity = ""
    units = re.search(r"(\d+(?:\.\d+)?)\s+units\b", body, re.IGNORECASE)
    if units:
        quantity = units.group(1)
        body = body[: units.start()] + " " + body[units.end() :]
    columns: list[str] = []
    description_lines: list[str] = []
    for raw in body.splitlines():
        cols = [col.strip(" -") for col in re.split(r"\s{2,}", raw.strip()) if col.strip(" -")]
        cols = [col for col in cols if col not in {"#", "SKU"}]
        if not cols:
            continue
        if not columns:
            columns = cols
        else:
            description_lines.extend(cols)
    if quantity == "" and rate is not None:
        kept: list[str] = []
        for col in columns:
            if quantity == "" and re.fullmatch(r"\d+(?:\.\d+)?", col):
                quantity = col
                continue
            kept.append(col)
        columns = kept
    if not columns:
        return None
    title = columns[0]
    description = _description([*columns[1:], *description_lines])
    if not title:
        return None
    return InvoiceLine(title=title, amount=amount, description=description, quantity=quantity, rate=rate)


def _description(parts: list[str]) -> str:
    """Join wrapped PDF lines. A bullet stays on its own line."""
    blocks: list[str] = []
    prose: list[str] = []
    for part in parts:
        text = part.strip()
        if not text:
            continue
        if text.startswith(("*", "-", "#")):
            if prose:
                blocks.append(" ".join(prose))
                prose = []
            blocks.append(text)
        elif blocks and not prose and blocks[-1].startswith(("*", "-", "#")):
            blocks[-1] = f"{blocks[-1]} {text}"
        else:
            prose.append(text)
    if prose:
        blocks.append(" ".join(prose))
    return "\n".join(blocks)


def _note(text: str) -> str:
    match = re.search(r"Note to customer\s*\n(.*?)(?:\n\s*View and pay|\Z)", text, re.S)
    if match is None:
        return ""
    return " ".join(match.group(1).split())


def _required(pattern: str, text: str, label: str) -> str:
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"Invoice PDF has no {label}.")
    return match.group(1)


def _parse_date(raw: str) -> date:
    month, day, year = (int(part) for part in raw.split("/"))
    if year < 100:
        year += 2000
    return date(year, month, day)


def _money(raw: str) -> Decimal:
    cleaned = raw.replace("$", "").replace(",", "").replace("−", "-").replace(" ", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Could not read amount {raw!r}.") from exc


def _slug(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
    return slug or "line"


def _decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." not in text:
        return text
    return text.rstrip("0").rstrip(".") or "0"


def _toml(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
