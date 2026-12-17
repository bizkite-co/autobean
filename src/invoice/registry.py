"""Invoice registry and station index.

Maintains invoices.usv (Unicode Unit Separator delimited) conforming to the
stations pattern language, accompanied by Frictionless datapackage.json.
"""

from __future__ import annotations

import calendar
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from src.invoice.client_store import default_clients_dir

USV_DELIMITER = "\x1f"
RECORD_DELIMITER = "\n"

DATAPACKAGE_SPEC: dict[str, Any] = {
    "name": "invoice-registry",
    "resources": [
        {
            "name": "invoices",
            "path": "invoices.usv",
            "format": "csv",
            "delimiter": "\u001f",
            "schema": {
                "fields": [
                    {"name": "invoice_id", "type": "string"},
                    {"name": "period", "type": "string"},
                    {"name": "issue_date", "type": "date"},
                    {"name": "due_date", "type": "date"},
                    {"name": "amount", "type": "number"},
                    {"name": "status", "type": "string"},
                    {"name": "file_path", "type": "string"},
                ]
            },
        }
    ],
}


class InvoiceRegistryEntry(BaseModel):
    """One invoice row in invoices.usv."""

    invoice_id: str
    period: str
    issue_date: date
    due_date: date
    amount: Decimal = Field(default=Decimal("0.00"))
    status: str = "pending"  # "pending", "issued", "sent", "paid"
    file_path: str = ""

    def to_usv_row(self) -> str:
        fields = [
            self.invoice_id.strip(),
            self.period.strip(),
            self.issue_date.isoformat(),
            self.due_date.isoformat(),
            format(self.amount, ".2f"),
            self.status.strip(),
            self.file_path.strip(),
        ]
        for f in fields:
            if USV_DELIMITER in f or "\n" in f or "\r" in f:
                raise ValueError(f"Value contains delimiter: {f!r}")
        return USV_DELIMITER.join(fields)

    @classmethod
    def from_usv_row(cls, row: str) -> InvoiceRegistryEntry:
        cleaned = row.strip("\r\n")
        if not cleaned:
            raise ValueError("Empty row")
        parts = cleaned.split(USV_DELIMITER)
        if len(parts) < 7:
            raise ValueError(f"Invalid USV row, expected 7 fields: {row!r}")
        return cls(
            invoice_id=parts[0].strip(),
            period=parts[1].strip(),
            issue_date=date.fromisoformat(parts[2].strip()),
            due_date=date.fromisoformat(parts[3].strip()),
            amount=Decimal(parts[4].strip()),
            status=parts[5].strip(),
            file_path=parts[6].strip(),
        )


def ensure_datapackage(invoices_dir: Path, name: str | None = None) -> Path:
    """Ensure datapackage.json exists in invoices_dir."""
    invoices_dir.mkdir(parents=True, exist_ok=True)
    dp_path = invoices_dir / "datapackage.json"
    if not dp_path.is_file():
        spec = dict(DATAPACKAGE_SPEC)
        if name:
            spec["name"] = name
        dp_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    return dp_path


def read_registry(usv_path: Path) -> list[InvoiceRegistryEntry]:
    """Read all entries from an invoices.usv file."""
    if not usv_path.is_file():
        return []
    entries: list[InvoiceRegistryEntry] = []
    text = usv_path.read_text(encoding="utf-8")
    for line in text.split("\n"):
        line = line.strip("\r")
        if not line:
            continue
        try:
            entries.append(InvoiceRegistryEntry.from_usv_row(line))
        except ValueError:
            continue
    return entries


def registry_sort_key(entry: InvoiceRegistryEntry) -> tuple[int, int | str]:
    """Order the index by invoice number, then by any non-numeric id."""
    invoice_id = entry.invoice_id.strip()
    if invoice_id.isdigit():
        return (0, int(invoice_id))
    return (1, invoice_id)


def write_registry(usv_path: Path, entries: list[InvoiceRegistryEntry]) -> None:
    """Write entries to invoices.usv, sorted by the invoice id column."""
    usv_path.parent.mkdir(parents=True, exist_ok=True)
    rows = [entry.to_usv_row() for entry in sorted(entries, key=registry_sort_key)]
    content = "\n".join(rows)
    if content:
        content += "\n"
    usv_path.write_text(content, encoding="utf-8")


def get_client_invoices_dir(company_id: str, clients_root: Path | None = None) -> Path:
    root = clients_root or default_clients_dir()
    return root / company_id.strip() / "invoices"


def draft_invoice_document(
    company_id: str,
    document: Path,
    clients_root: Path | None = None,
) -> Any:
    """Draft one invoice file against the client's standing agreement.

    Raises ValueError when the file is missing, invalid, or not billable yet.
    """
    import tomllib

    from src.invoice.client_store import TomlClientDirectory, parse_client_toml
    from src.invoice.clients import (
        AddedWorkItem,
        PendingInvoiceMetadata,
        Reimbursement,
        draft_client_invoice,
    )
    from src.invoice.models import Invoice

    root = clients_root or default_clients_dir()
    config_path = TomlClientDirectory(root).root / company_id.strip() / "config.toml"
    if not config_path.is_file():
        raise ValueError(f"no client descriptor for {company_id}")
    if not document.is_file():
        raise ValueError(f"invoice file is missing: {document}")
    try:
        standing = parse_client_toml(config_path.read_text(encoding="utf-8"), source=str(config_path))
        raw = tomllib.loads(document.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{document}: {exc}") from exc
    invoice_raw = raw.get("invoice")
    if not isinstance(invoice_raw, dict):
        raise ValueError(f"{document}: missing [invoice]")
    inv_data = dict(invoice_raw)
    if "id" in inv_data:
        inv_data["id"] = str(inv_data["id"])
    meta = PendingInvoiceMetadata.model_validate(inv_data)
    if meta.id is None or meta.date is None or meta.due_date is None:
        raise ValueError(f"{document}: invoice needs an id, date, and due date")
    added = [AddedWorkItem.model_validate(item) for item in raw.get("added", [])]
    reimbursements = [Reimbursement.model_validate(item) for item in raw.get("reimbursement", [])]
    drafted: Invoice = draft_client_invoice(
        standing.model_copy(update={"added": added, "reimbursements": reimbursements, "invoice": meta}),
        invoice_id=meta.id,
        issue_date=meta.date,
        due_date=meta.due_date,
    )
    return drafted


def billed_total_for_document(
    company_id: str,
    document: Path,
    clients_root: Path | None = None,
) -> Decimal | None:
    """Return the invoice total.

    A QuickBooks copy stores each billed amount on ``[[line]]``. That sum is
    the total. Drafting it against the current agreement would replace the
    historical figure. Other invoices draft as before. Unclassified work is
    not a total yet, so this returns None and the stored amount stays.
    """
    recorded = _recorded_line_total(document)
    if recorded is not None:
        return recorded
    try:
        return draft_invoice_document(company_id, document, clients_root).subtotal
    except (OSError, ValueError):
        return None


def _recorded_line_total(document: Path) -> Decimal | None:
    import tomllib

    if not document.is_file():
        return None
    try:
        raw = tomllib.loads(document.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    rows = raw.get("line")
    if not isinstance(rows, list) or not rows:
        return None
    total = Decimal("0")
    for item in rows:
        if not isinstance(item, dict) or "amount" not in item:
            return None
        total += Decimal(str(item["amount"]))
    return total


def get_client_invoices(company_id: str, clients_root: Path | None = None) -> list[InvoiceRegistryEntry]:
    """Return all invoice records in a client's invoices.usv.

    Amounts are taken from the invoice file when that file can be drafted.
    A row that still shows the original retainer fee is rewritten.
    """
    invoices_dir = get_client_invoices_dir(company_id, clients_root)
    usv_path = invoices_dir / "invoices.usv"
    entries = read_registry(usv_path)
    refreshed: list[InvoiceRegistryEntry] = []
    changed = False
    for entry in entries:
        document = invoices_dir / entry.file_path
        total = billed_total_for_document(company_id, document, clients_root)
        if total is not None and total != entry.amount:
            entry = entry.model_copy(update={"amount": total})
            changed = True
        refreshed.append(entry)
    if changed:
        write_registry(usv_path, refreshed)
    return refreshed


def record_invoice_in_registry(
    company_id: str,
    entry: InvoiceRegistryEntry,
    clients_root: Path | None = None,
) -> None:
    """Insert or update an invoice entry in a client's invoices.usv index."""
    invoices_dir = get_client_invoices_dir(company_id, clients_root)
    ensure_datapackage(invoices_dir, name=f"{company_id}-invoices")
    usv_path = invoices_dir / "invoices.usv"
    entries = read_registry(usv_path)
    
    updated = False
    new_entries: list[InvoiceRegistryEntry] = []
    for existing in entries:
        if existing.invoice_id == entry.invoice_id:
            new_entries.append(entry)
            updated = True
        else:
            new_entries.append(existing)
    if not updated:
        new_entries.append(entry)
    
    write_registry(usv_path, new_entries)


def update_invoice_entry(
    company_id: str,
    invoice_id: str,
    *,
    status: str | None = None,
    file_path: str | None = None,
    amount: Decimal | None = None,
    issue_date: date | None = None,
    due_date: date | None = None,
    clients_root: Path | None = None,
) -> InvoiceRegistryEntry:
    """Update specific fields of an invoice in the client's invoices.usv registry."""
    invoices_dir = get_client_invoices_dir(company_id, clients_root)
    usv_path = invoices_dir / "invoices.usv"
    entries = read_registry(usv_path)
    found_entry: InvoiceRegistryEntry | None = None
    new_entries: list[InvoiceRegistryEntry] = []

    for entry in entries:
        if entry.invoice_id == invoice_id:
            updates: dict[str, Any] = {}
            if status is not None:
                updates["status"] = status
            if file_path is not None:
                updates["file_path"] = file_path
            if amount is not None:
                updates["amount"] = amount
            if issue_date is not None:
                updates["issue_date"] = issue_date
            if due_date is not None:
                updates["due_date"] = due_date
            entry = entry.model_copy(update=updates)
            found_entry = entry
        new_entries.append(entry)

    if found_entry is None:
        raise KeyError(f"Invoice {invoice_id} not found in registry for {company_id}")

    write_registry(usv_path, new_entries)
    return found_entry


def get_next_invoice_id(clients_root: Path | None = None) -> str:
    """Find the highest existing invoice ID across all clients and return the next sequential ID."""
    import tomllib

    root = clients_root or default_clients_dir()
    highest = 0

    # 1. Check all invoices.usv files
    for usv_file in root.glob("**/invoices.usv"):
        for entry in read_registry(usv_file):
            if entry.invoice_id.isdigit():
                highest = max(highest, int(entry.invoice_id))

    # 2. Check any pending or sent toml files
    for toml_file in root.glob("**/*.toml"):
        if toml_file.name == "config.toml":
            continue
        try:
            content = toml_file.read_text(encoding="utf-8")
            data = tomllib.loads(content)
            inv = data.get("invoice", {})
            if isinstance(inv, dict) and "id" in inv and str(inv["id"]).isdigit():
                highest = max(highest, int(inv["id"]))
        except Exception:
            pass

    if highest == 0:
        return "1001"
    return str(highest + 1)


def create_new_invoice(
    company_id: str,
    *,
    period: str | None = None,
    invoice_id: str | None = None,
    issue_date: date | None = None,
    due_date: date | None = None,
    service_period: str | None = None,
    service_start: date | None = None,
    service_end: date | None = None,
    payment_terms: str | None = None,
    clients_root: Path | None = None,
) -> tuple[Path, InvoiceRegistryEntry]:
    """Create a new pending invoice file and record it in the client's USV registry."""
    from src.invoice.client_store import TomlClientDirectory

    root = clients_root or default_clients_dir()
    directory = TomlClientDirectory(root)
    record = directory.load(company_id)

    today = issue_date or date.today()
    invoices_dir = get_client_invoices_dir(company_id, root)
    pending_dir = invoices_dir / "pending"
    pending_dir.mkdir(parents=True, exist_ok=True)
    ensure_datapackage(invoices_dir, name=f"{company_id}-invoices")

    # Determine period: check existing entries in registry & pending dir
    chosen_period = period
    if not chosen_period:
        existing_entries = get_client_invoices(company_id, root)
        existing_periods: list[str] = [e.period for e in existing_entries if e.period]
        if pending_dir.is_dir():
            for p_file in pending_dir.glob("*.toml"):
                if p_file.stem not in existing_periods:
                    existing_periods.append(p_file.stem)

        sorted_periods = sorted(p for p in existing_periods if re.match(r"^\d{4}-\d{2}$", p))
        if sorted_periods:
            latest = sorted_periods[-1]
            y, m = int(latest[:4]), int(latest[5:7])
            next_m = 1 if m == 12 else m + 1
            next_y = y + 1 if m == 12 else y
            chosen_period = f"{next_y:04d}-{next_m:02d}"
        else:
            chosen_period = today.strftime("%Y-%m")

    pending_file = pending_dir / f"{chosen_period}.toml"
    if pending_file.is_file():
        raise FileExistsError(f"Pending invoice file already exists: {pending_file}")

    # Determine invoice ID
    chosen_id = invoice_id or get_next_invoice_id(root)

    # Determine date (issue_date): use agreement.send_day if configured
    send_day = getattr(record.agreement, "send_day", None)
    if issue_date:
        chosen_date = issue_date
    elif send_day and re.match(r"^\d{4}-\d{2}$", chosen_period):
        p_year, p_month = int(chosen_period[:4]), int(chosen_period[5:7])
        chosen_date = date(p_year, p_month, send_day)
    else:
        chosen_date = date.today()

    # Determine due date: use agreement.due_day (1st of next month) or net_days
    due_day = getattr(record.agreement, "due_day", None)
    if due_date:
        chosen_due_date = due_date
    elif due_day and re.match(r"^\d{4}-\d{2}$", chosen_period):
        p_year, p_month = int(chosen_period[:4]), int(chosen_period[5:7])
        due_m = 1 if p_month == 12 else p_month + 1
        due_y = p_year + 1 if p_month == 12 else p_year
        chosen_due_date = date(due_y, due_m, due_day)
    else:
        net_days = getattr(record.agreement, "net_days", 0) or 0
        chosen_due_date = chosen_date + timedelta(days=net_days)

    # Determine terms and coverage / service period
    chosen_terms = payment_terms or getattr(record.agreement, "payment_terms", "Due on date specified")
    chosen_service_period = service_period
    chosen_service_start = service_start
    chosen_service_end = service_end

    if not chosen_service_period:
        # Check previous invoices in sent/ or pending/ to advance coverage forward
        last_service_start: date | None = None
        for toml_path in sorted(invoices_dir.glob("**/*.toml")):
            if toml_path.name == "config.toml":
                continue
            try:
                import tomllib

                data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
                inv_section = data.get("invoice", {})
                if isinstance(inv_section, dict) and "service_start" in inv_section:
                    s_val = inv_section["service_start"]
                    if isinstance(s_val, str):
                        s_date = date.fromisoformat(s_val)
                        if last_service_start is None or s_date > last_service_start:
                            last_service_start = s_date
                    elif isinstance(s_val, date):
                        if last_service_start is None or s_val > last_service_start:
                            last_service_start = s_val
            except Exception:
                continue

        if last_service_start is not None:
            sy = last_service_start.year + (last_service_start.month // 12)
            sm = 1 if last_service_start.month == 12 else last_service_start.month + 1
            chosen_service_start = date(sy, sm, 1)
            last_day = calendar.monthrange(sy, sm)[1]
            chosen_service_end = date(sy, sm, last_day)
            chosen_service_period = f"{calendar.month_name[sm]} {sy}"
        elif re.match(r"^\d{4}-\d{2}$", chosen_period):
            p_year, p_month = int(chosen_period[:4]), int(chosen_period[5:7])
            chosen_service_period = f"{calendar.month_name[p_month]} {p_year}"
            if not chosen_service_start:
                chosen_service_start = date(p_year, p_month, 1)
            if not chosen_service_end:
                last_day = calendar.monthrange(p_year, p_month)[1]
                chosen_service_end = date(p_year, p_month, last_day)

    # Base retainer amount
    amount = record.agreement.fee

    # Render pending TOML content
    toml_lines = [
        "#:schema ../../invoice.schema.json",
        f"# Pending invoice for {record.company.name} ({chosen_period}).",
        "# Run `ab client classify <company>` when added work is added.",
        "",
        "[invoice]",
        f'id = "{chosen_id}"',
        f"date = {chosen_date.isoformat()}",
        f"due_date = {chosen_due_date.isoformat()}",
        f'period = "{chosen_period}"',
    ]
    if chosen_terms:
        toml_lines.append(f'payment_terms = "{chosen_terms}"')
    if chosen_service_period:
        toml_lines.append(f'service_period = "{chosen_service_period}"')
    if chosen_service_start:
        toml_lines.append(f"service_start = {chosen_service_start.isoformat()}")
    if chosen_service_end:
        toml_lines.append(f"service_end = {chosen_service_end.isoformat()}")

    toml_lines.extend([
        "",
        "# Work outside regular retainer scope (unclassified until `ab client classify`)",
        "# [[added]]",
        '# id = "example-task"',
        '# title = "Example task description."',
        "",
        "# Pass-through charges (or queue via `ab client reimburse`)",
        "# [[reimbursement]]",
        '# id = "item-id"',
        '# title = "Item title"',
        '# amount = "100.00"',
        '# tax = "9.50"',
        '# shipping = "0.00"',
        "",
    ])
    pending_file.write_text("\n".join(toml_lines), encoding="utf-8")

    entry = InvoiceRegistryEntry(
        invoice_id=chosen_id,
        period=chosen_period,
        issue_date=chosen_date,
        due_date=chosen_due_date,
        amount=amount,
        status="pending",
        file_path=f"pending/{chosen_period}.toml",
    )
    record_invoice_in_registry(company_id, entry, root)

    return pending_file, entry
