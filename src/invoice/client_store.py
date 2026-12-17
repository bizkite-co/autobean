"""TOML client descriptors.

One directory per company, ``clients/<id>/config.toml``, under the book home.
Each file points at ``client.schema.json`` with a Tombi ``#:schema`` directive.
The schema ships with the program and is copied into the book. cocli keeps
CRM bodies as Markdown with YAML frontmatter and uses TOML for its own config.
These files are the billing config, joined to cocli later by domain and person slug.
"""

from __future__ import annotations

import json
import re
import tomllib
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from pydantic import ValidationError

if TYPE_CHECKING:
    from collections.abc import Callable

from src.books import clients_dir
from src.invoice.clients import (
    CLASSIFY_CHOICES,
    HOURLY_DISPOSITIONS,
    AddedWorkItem,
    Agreement,
    BillingCadence,
    ClientCompany,
    ClientContact,
    ClientRecord,
    IncludedService,
    InvoiceRoute,
    PendingInvoiceMetadata,
    RegularWorkItem,
    Reimbursement,
    WorkDisposition,
)

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_MONEY_KEYS = frozenset({"fee", "included_hours", "additional_hourly_rate", "hours", "amount", "tax", "shipping"})
_HEADER = """\
#:schema ./client.schema.json
# Client descriptor for Autobean. Tombi uses the schema above while you edit.
# The company and agreement are the standing contract. Regular work is included in the fee.
# Leave [[added]] unclassified until you run: ab client classify <company-id>
# [[reimbursement]] is a pass-through charge. Leave tax off until the amount is known.
# Quote money as decimals, for example "150.00". A bare 150.00 is a float and is rejected.
"""


class Ask(Protocol):
    """Answers for a guided edit. The CLI fills this; tests pass a script."""

    def text(self, label: str, default: str = "") -> str:
        """A free-text answer. Empty means the caller typed nothing."""
        ...

    def choose(self, label: str, options: tuple[str, ...], default: str) -> str:
        """One of ``options``."""
        ...

    def yes(self, label: str, default: bool = False) -> bool:
        """A yes or no answer."""
        ...


def schema_directory() -> Path:
    """Schema files shipped with the program."""
    return Path(__file__).resolve().parent / "schemas"


def install_client_schemas(clients_root: Path) -> None:
    """Copy the program schemas into an account ``clients/`` directory."""
    clients_root.mkdir(parents=True, exist_ok=True)
    for path in sorted(schema_directory().glob("*.schema.json")):
        target = clients_root / path.name
        data = path.read_bytes()
        if target.is_file() and target.read_bytes() == data:
            continue
        target.write_bytes(data)


def default_clients_dir() -> Path:
    """Account ``clients/`` directory, independent of the working directory."""
    return clients_dir()


class TomlClientDirectory:
    """``ClientDirectory`` and ``AgreementDirectory`` backed by TOML files."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_clients_dir()

    def path_for(self, company_id: str) -> Path:
        slug = company_id.strip()
        if not _SLUG.fullmatch(slug):
            raise ValueError(f"company id must be a lowercase slug: {company_id}")
        config = self.root / slug / "config.toml"
        if config.is_file():
            return config
        return self.root / f"{slug}.toml"

    def list_ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        ids = set(path.stem for path in self.root.glob("*.toml") if _SLUG.fullmatch(path.stem))
        for p in self.root.iterdir():
            if p.is_dir() and _SLUG.fullmatch(p.name) and (p / "config.toml").is_file():
                ids.add(p.name)
        return sorted(ids)

    def load(self, company_id: str) -> ClientRecord:
        slug = company_id.strip()
        if not _SLUG.fullmatch(slug):
            raise ValueError(f"company id must be a lowercase slug: {company_id}")
        config_path = self.root / slug / "config.toml"
        single_path = self.root / f"{slug}.toml"

        if config_path.is_file():
            record = parse_client_toml(config_path.read_text(encoding="utf-8"), source=str(config_path))
            if record.company.id != slug:
                raise ValueError(f"{config_path}: company id is {record.company.id}, directory is {slug}")

            pending_dir = self.root / slug / "invoices" / "pending"
            if not pending_dir.is_dir():
                pending_dir = self.root / slug / "pending"
            added = list(record.added)
            reimbursements = list(record.reimbursements)
            invoice_meta: PendingInvoiceMetadata | None = None
            if pending_dir.is_dir():
                for p_file in sorted(pending_dir.glob("*.toml")):
                    p_raw = tomllib.loads(p_file.read_text(encoding="utf-8"))
                    _reject_money_floats(p_raw, str(p_file))
                    if "invoice" in p_raw and isinstance(p_raw["invoice"], dict):
                        inv_data = dict(p_raw["invoice"])
                        if "id" in inv_data:
                            inv_data["id"] = str(inv_data["id"])
                        invoice_meta = PendingInvoiceMetadata.model_validate(inv_data)
                    if "added" in p_raw and isinstance(p_raw["added"], list):
                        for a in p_raw["added"]:
                            added.append(AddedWorkItem.model_validate(a))
                    if "reimbursement" in p_raw and isinstance(p_raw["reimbursement"], list):
                        for r in p_raw["reimbursement"]:
                            reimbursements.append(Reimbursement.model_validate(r))
            return record.model_copy(update={"added": added, "reimbursements": reimbursements, "invoice": invoice_meta})

        if not single_path.is_file():
            raise FileNotFoundError(single_path)
        record = parse_client_toml(single_path.read_text(encoding="utf-8"), source=str(single_path))
        if record.company.id != single_path.stem:
            raise ValueError(f"{single_path}: company id is {record.company.id}, file is {single_path.stem}.toml")
        return record

    def save(self, record: ClientRecord) -> Path:
        slug = record.company.id
        config_path = self.root / slug / "config.toml"
        if config_path.is_file():
            try:
                disk_record = parse_client_toml(config_path.read_text(encoding="utf-8"), source=str(config_path))
                if disk_record.company != record.company or disk_record.agreement != record.agreement:
                    config_record = record.model_copy(update={"added": [], "reimbursements": []})
                    config_path.write_text(render_client_toml(config_record), encoding="utf-8")
            except Exception:
                config_record = record.model_copy(update={"added": [], "reimbursements": []})
                config_path.write_text(render_client_toml(config_record), encoding="utf-8")
            if record.added or record.reimbursements or record.invoice:
                pending_dir = self.root / slug / "invoices" / "pending"
                if not pending_dir.is_dir():
                    pending_dir = self.root / slug / "pending"
                pending_dir.mkdir(parents=True, exist_ok=True)

                period = record.invoice and record.invoice.period
                if not period:
                    existing = sorted(pending_dir.glob("*.toml"))
                    period = existing[-1].stem if existing else "current"

                p_path = pending_dir / f"{period}.toml"
                schema_directive = (
                    "#:schema ../../invoice.schema.json"
                    if "invoices" in pending_dir.parts
                    else "#:schema ./client.schema.json"
                )
                p_lines = [schema_directive]

                if record.invoice:
                    p_lines.extend(["", "[invoice]"])
                    if record.invoice.id:
                        p_lines.append(_field("id", record.invoice.id))
                    if record.invoice.date:
                        p_lines.append(f"date = {record.invoice.date.isoformat()}")
                    if record.invoice.due_date:
                        p_lines.append(f"due_date = {record.invoice.due_date.isoformat()}")
                    if record.invoice.period:
                        p_lines.append(_field("period", record.invoice.period))
                    if record.invoice.payment_terms:
                        p_lines.append(_field("payment_terms", record.invoice.payment_terms))
                    if record.invoice.service_period:
                        p_lines.append(_field("service_period", record.invoice.service_period))
                    if record.invoice.service_start:
                        p_lines.append(f"service_start = {record.invoice.service_start.isoformat()}")
                    if record.invoice.service_end:
                        p_lines.append(f"service_end = {record.invoice.service_end.isoformat()}")
                    if record.invoice.notes:
                        p_lines.append(_field("notes", record.invoice.notes))

                for w in record.added:
                    p_lines.extend(["", *_added_lines(w)])
                for c in record.reimbursements:
                    p_lines.extend(["", *_reimbursement_lines(c)])
                p_path.write_text("\n".join(p_lines).strip() + "\n", encoding="utf-8")
                return p_path
            return config_path
        path = self.path_for(record.company.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_client_toml(record), encoding="utf-8")
        return path

    def set_issue_date(self, company_id: str, issued_on: date) -> date | None:
        """Store the date a manual send will print. Returns the previous date."""
        record = self.load(company_id)
        if record.invoice is None:
            raise ValueError(f"{company_id} has no pending invoice")
        previous = record.invoice.date
        due = record.invoice.due_date
        if due is not None and due < issued_on:
            raise ValueError(f"due date {due.isoformat()} is before {issued_on.isoformat()}")
        if previous == issued_on:
            return previous
        updated = record.model_copy(update={"invoice": record.invoice.model_copy(update={"date": issued_on})})
        self.save(updated)
        return previous

    def move_pending_to_sent(self, company_id: str, year: int | str, filename: str) -> list[Path]:
        """Move pending/*.toml to invoices/sent/{year}/{filename} once billed/sent."""
        slug = company_id.strip()
        pending_dir = self.root / slug / "invoices" / "pending"
        sent_dir = self.root / slug / "invoices" / "sent" / str(year)
        if not pending_dir.is_dir():
            pending_dir = self.root / slug / "pending"
            sent_dir = self.root / slug / str(year) / "sent"
        sent_dir.mkdir(parents=True, exist_ok=True)
        moved = []
        if pending_dir.is_dir():
            for p_file in sorted(pending_dir.glob("*.toml")):
                target = sent_dir / (f"{p_file.stem}-{filename}" if not p_file.name.startswith(filename) else p_file.name)
                p_file.rename(target)
                moved.append(target)
        return moved

    def get_company(self, company_id: str) -> ClientCompany:
        return self.load(company_id).company

    def get_agreement(self, company_id: str) -> Agreement:
        return self.load(company_id).agreement


def parse_client_toml(text: str, *, source: str = "client descriptor") -> ClientRecord:
    """Validate a descriptor. Money must be quoted so TOML does not use floats."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{source}: {exc}") from exc
    _reject_money_floats(raw, source)
    try:
        return ClientRecord.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"{source}: {exc}") from exc


def render_client_toml(record: ClientRecord) -> str:
    """Write a descriptor the same way ``parse_client_toml`` reads it."""
    lines = [_HEADER.rstrip("\n"), "", *_company_lines(record.company), "", *_agreement_lines(record.agreement)]
    for work in record.added:
        lines.extend(["", *_added_lines(work)])
    for charge in record.reimbursements:
        lines.extend(["", *_reimbursement_lines(charge)])
    return "\n".join(lines) + "\n"


def review_client(record: ClientRecord) -> list[str]:
    """Notes that do not make the file invalid, but block billing or need a decision."""
    notes: list[str] = []
    if not any(contact.invoice_route == InvoiceRoute.to for contact in record.company.contacts):
        notes.append(f"{record.company.name} has no billing contact")
    for work in record.added:
        if work.disposition is None:
            notes.append(f"unclassified added work: {work.title}")
        elif work.disposition in HOURLY_DISPOSITIONS and work.hours is None:
            notes.append(f"{work.disposition.value} work needs hours: {work.title}")
    for charge in record.reimbursements:
        if charge.billed:
            continue
        if charge.tax is None:
            notes.append(f"reimbursement needs tax: {charge.title}")
        elif charge.tax_estimated:
            notes.append(f"estimated tax: {charge.title} {charge.tax}")
        if charge.shipping is None:
            notes.append(f"reimbursement needs shipping: {charge.title}")
    return notes


def classify_added(
    record: ClientRecord,
    item_id: str,
    disposition: WorkDisposition | None,
    hours: Decimal | None = None,
) -> ClientRecord:
    """Set one added item. Retainer hours count against the included hours."""
    if disposition is None:
        hours = None
    found = False
    added: list[AddedWorkItem] = []
    for item in record.added:
        if item.id != item_id:
            added.append(item)
            continue
        found = True
        added.append(item.model_copy(update={"disposition": disposition, "hours": hours}))
    if not found:
        raise KeyError(item_id)
    return record.model_copy(update={"added": added})


def interview_client(ask: Ask, note: Callable[[str], None] = lambda _message: None) -> ClientRecord:
    """Walk through a new descriptor. Added work is left unclassified."""
    company_id = _ask_slug(ask, note, "Company id")
    name = _ask_required(ask, note, "Company name")
    domain = ask.text("cocli domain (optional)").strip().lower()
    contacts = _ask_contacts(ask, note)
    agreement_id = ask.text("Agreement id", default=f"{company_id}-retainer").strip() or f"{company_id}-retainer"
    cadence = ask.choose("Cadence", ("monthly", "yearly"), default="monthly")
    fee = _ask_decimal(ask, note, "Fee")
    included_hours = _ask_decimal(ask, note, "Included hours")
    rate = _ask_decimal(ask, note, "Additional hourly rate")
    services = _ask_services(ask, note)
    regular = _ask_regular_work(ask, note, services)
    added = _ask_added(ask, note)
    return ClientRecord(
        company=ClientCompany(id=company_id, name=name, cocli_domain=domain, contacts=contacts),
        agreement=Agreement(
            id=agreement_id,
            company_id=company_id,
            cadence=BillingCadence(cadence),
            fee=fee,
            included_hours=included_hours,
            additional_hourly_rate=rate,
            included_services=services,
            regular_work=regular,
        ),
        added=added,
    )


def interview_classification(
    record: ClientRecord,
    ask: Ask,
    note: Callable[[str], None] = lambda _message: None,
) -> ClientRecord:
    """Ask retainer, additional, discount, or unclassified for each added item."""
    updated = record
    for item in record.added:
        current = item.disposition.value if item.disposition else "unclassified"
        choice = ask.choose(
            item.title,
            CLASSIFY_CHOICES,
            default=current,
        )
        disposition = None if choice == "unclassified" else WorkDisposition(choice)
        hours = None
        if disposition in HOURLY_DISPOSITIONS:
            default_hours = format(item.hours, "f") if item.hours is not None else ""
            hours = _ask_decimal(ask, note, f"Hours for {item.title}", default=default_hours)
        updated = classify_added(updated, item.id, disposition, hours)
    return updated


def _company_lines(company: ClientCompany) -> list[str]:
    lines = ["[company]", _field("id", company.id), _field("name", company.name)]
    if company.cocli_domain:
        lines.append(_field("cocli_domain", company.cocli_domain))
    if company.address_lines:
        lines.append(f"address_lines = {json.dumps(company.address_lines)}")
    if company.email_opening:
        lines.append(_field("email_opening", company.email_opening))
    if company.bank_aliases:
        lines.append(f"bank_aliases = {json.dumps(company.bank_aliases)}")
    for contact in company.contacts:
        lines.extend(["", "[[company.contacts]]", *_contact_lines(contact)])
    return lines


def _contact_lines(contact: ClientContact) -> list[str]:
    lines = [_field("id", contact.id), _field("email", contact.email)]
    for name in ("name", "role", "phone", "cocli_person_slug"):
        value = getattr(contact, name)
        if value:
            lines.append(_field(name, value))
    lines.append(_field("invoice_route", contact.invoice_route.value))
    return lines


def _agreement_lines(agreement: Agreement) -> list[str]:
    lines = [
        "[agreement]",
        _field("id", agreement.id),
        _field("company_id", agreement.company_id),
        _field("cadence", agreement.cadence.value),
        _field("fee", format(agreement.fee, "f")),
        _field("included_hours", format(agreement.included_hours, "f")),
        _field("additional_hourly_rate", format(agreement.additional_hourly_rate, "f")),
    ]
    if agreement.payment_terms:
        lines.append(_field("payment_terms", agreement.payment_terms))
    if agreement.net_days is not None:
        lines.append(f"net_days = {agreement.net_days}")
    if agreement.send_day is not None:
        lines.append(f"send_day = {agreement.send_day}")
    if agreement.due_day is not None:
        lines.append(f"due_day = {agreement.due_day}")
    if agreement.payment_methods:
        lines.append(f"payment_methods = {json.dumps(agreement.payment_methods)}")
    for service in agreement.included_services:
        lines.extend(["", "[[agreement.included_services]]", _field("id", service.id), _field("title", service.title)])
    for item in agreement.regular_work:
        lines.extend(
            [
                "",
                "[[agreement.regular_work]]",
                _field("id", item.id),
                _field("title", item.title),
                _field("service_id", item.service_id),
            ]
        )
    return lines


def _reimbursement_lines(item: Reimbursement) -> list[str]:
    lines = [
        "[[reimbursement]]",
        _field("id", item.id),
        _field("title", item.title),
    ]
    if item.description:
        lines.append(_field("description", item.description))
    lines.append(_field("amount", format(item.amount, "f")))
    if item.tax is not None:
        lines.append(_field("tax", format(item.tax, "f")))
    if item.tax_estimated:
        lines.append("tax_estimated = true")
    if item.shipping is not None:
        lines.append(_field("shipping", format(item.shipping, "f")))
    if item.vendor:
        lines.append(_field("vendor", item.vendor))
    if item.url:
        lines.append(_field("url", item.url))
    if item.billed:
        lines.append("billed = true")
    return lines


def _added_lines(item: AddedWorkItem) -> list[str]:
    lines = ["[[added]]", _field("id", item.id), _field("title", item.title)]
    if item.description:
        lines.append(_field("description", item.description))
    if item.disposition is not None:
        lines.append(_field("disposition", item.disposition.value))
    if item.hours is not None:
        lines.append(_field("hours", format(item.hours, "f")))
    return lines


def _field(key: str, value: str) -> str:
    return f"{key} = {json.dumps(value)}"


def _reject_money_floats(raw: object, source: str) -> None:
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in _MONEY_KEYS and isinstance(value, float):
                raise ValueError(f"{source}: quote {key} as a decimal string")
            _reject_money_floats(value, source)
    elif isinstance(raw, list):
        for value in raw:
            _reject_money_floats(value, source)


def _ask_slug(ask: Ask, note: Callable[[str], None], label: str) -> str:
    while True:
        value = ask.text(label).strip().lower()
        if _SLUG.fullmatch(value):
            return value
        note("Use a lowercase slug, such as acme.")


def _ask_required(ask: Ask, note: Callable[[str], None], label: str) -> str:
    while True:
        value = ask.text(label).strip()
        if value:
            return value
        note(f"{label} is required.")


def _ask_decimal(ask: Ask, note: Callable[[str], None], label: str, default: str = "") -> Decimal:
    while True:
        raw = ask.text(label, default=default).strip() or default
        try:
            value = Decimal(raw)
        except InvalidOperation:
            value = Decimal(0)
        if value > 0:
            return value
        note(f"{label} must be a number greater than zero.")


def _ask_contacts(ask: Ask, note: Callable[[str], None]) -> list[ClientContact]:
    contacts: list[ClientContact] = []
    while True:
        email = ask.text("Contact email").strip()
        name = ask.text("Contact name (optional)").strip()
        role = ask.text("Contact role (optional)").strip()
        route = ask.choose("Invoice route", ("to", "cc", "none"), default="to" if not contacts else "cc")
        contact_id = ask.text("Contact id", default=_slug_or_blank(email.split("@", 1)[0])).strip()
        try:
            contact = ClientContact(
                id=contact_id,
                email=email,
                name=name,
                role=role,
                invoice_route=InvoiceRoute(route),
            )
        except ValidationError as exc:
            note(str(exc))
            continue
        contacts.append(contact)
        if not ask.yes("Add another contact?", default=False):
            break
    if not any(contact.invoice_route == InvoiceRoute.to for contact in contacts):
        note("This company has no billing contact. Add one with route 'to' before billing.")
    return contacts


def _ask_services(ask: Ask, note: Callable[[str], None]) -> list[IncludedService]:
    services: list[IncludedService] = []
    while True:
        title = _ask_required(ask, note, "Included service")
        service_id = ask.text("Service id", default=_slug_or_blank(title)).strip() or _slug_or_blank(title)
        try:
            services.append(IncludedService(id=service_id, title=title))
        except ValidationError as exc:
            note(str(exc))
            continue
        if not ask.yes("Add another included service?", default=False):
            return services


def _ask_regular_work(
    ask: Ask,
    note: Callable[[str], None],
    services: list[IncludedService],
) -> list[RegularWorkItem]:
    items: list[RegularWorkItem] = []
    service_ids = tuple(service.id for service in services)
    while ask.yes("Add regular work included in the fee?", default=not items):
        title = _ask_required(ask, note, "Regular work")
        if len(service_ids) == 1:
            service_id = service_ids[0]
        else:
            service_id = ask.choose("Included service", service_ids, service_ids[0])
        item_id = f"regular-{len(items) + 1}"
        try:
            items.append(RegularWorkItem(id=item_id, title=title, service_id=service_id))
        except ValidationError as exc:
            note(str(exc))
    return items


def _ask_added(ask: Ask, note: Callable[[str], None]) -> list[AddedWorkItem]:
    items: list[AddedWorkItem] = []
    while ask.yes("Add work that is not on the regular list?", default=False):
        title = _ask_required(ask, note, "Added work")
        item_id = ask.text("Added work id", default=_unique_slug(title, [item.id for item in items])).strip()
        try:
            items.append(AddedWorkItem(id=item_id or _unique_slug(title, [item.id for item in items]), title=title))
        except ValidationError as exc:
            note(str(exc))
    return items


def _slug_or_blank(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _unique_slug(text: str, taken: list[str]) -> str:
    base = _slug_or_blank(text) or "item"
    slug = base
    suffix = 2
    while slug in taken:
        slug = f"{base}-{suffix}"
        suffix += 1
    return slug


unique_slug = _unique_slug
slug_or_blank = _slug_or_blank

