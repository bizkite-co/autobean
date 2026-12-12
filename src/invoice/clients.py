"""Client companies, contacts, and service agreements.

cocli owns the CRM records. A company here keeps a domain, and a contact keeps
a person slug, so the same company can be joined later without a database.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.invoice.models import Invoice, LineItem, Party, _validate_email


class InvoiceRoute(StrEnum):
    """Where this contact appears on an invoice email."""

    to = "to"
    cc = "cc"
    bcc = "bcc"
    none = "none"


class BillingCadence(StrEnum):
    monthly = "monthly"
    yearly = "yearly"


class WorkDisposition(StrEnum):
    """Whether added work is absorbed by the retainer or billed extra."""

    retainer = "retainer"
    additional = "additional"
    discount = "discount"


# Recorded hours stay on the item. Discount bills them at half the additional rate.
DISCOUNT_OF_ADDITIONAL = Decimal("0.5")
HOURLY_DISPOSITIONS = frozenset({WorkDisposition.additional, WorkDisposition.discount})
CLASSIFY_CHOICES = ("retainer", "additional", "discount", "unclassified")


class ClientContact(BaseModel):
    """A person or mailbox at a client company."""

    id: str
    email: str
    name: str = ""
    role: str = ""
    phone: str = ""
    invoice_route: InvoiceRoute = InvoiceRoute.none
    cocli_person_slug: str = ""

    @field_validator("id")
    @classmethod
    def id_must_be_nonempty(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @field_validator("email")
    @classmethod
    def email_must_be_valid(cls, value: str) -> str:
        text = _validate_email(value)
        if not text:
            raise ValueError("email is required")
        return text

    @field_validator("name", "role", "phone", "cocli_person_slug")
    @classmethod
    def text_is_stripped(cls, value: str) -> str:
        return value.strip()


class ClientCompany(BaseModel):
    """A customer. ``cocli_domain`` is the join key into cocli companies."""

    id: str
    name: str
    contacts: list[ClientContact] = Field(default_factory=list)
    cocli_domain: str = ""
    address_lines: list[str] = Field(default_factory=list)
    email_opening: str = ""
    bank_aliases: list[str] = Field(default_factory=list)

    @field_validator("id", "name")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @field_validator("cocli_domain")
    @classmethod
    def domain_is_stripped(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("email_opening")
    @classmethod
    def opening_is_stripped(cls, value: str) -> str:
        return value.strip()

    @field_validator("bank_aliases")
    @classmethod
    def aliases_are_stripped(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item.strip()]


class IncludedService(BaseModel):
    """Contract scope, such as regular maintenance. This is what the fee buys."""

    id: str
    title: str

    @field_validator("id", "title")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text


class RegularWorkItem(BaseModel):
    """Recurring work that fulfills an included service. It is not a separate charge."""

    id: str
    title: str
    service_id: str

    @field_validator("id", "title", "service_id")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text


class Reimbursement(BaseModel):
    """A pass-through cost. Tax stays empty until the amount is known."""

    id: str
    title: str
    description: str = ""
    amount: Decimal = Field(gt=0)
    tax: Decimal | None = Field(default=None, ge=0)
    tax_estimated: bool = False
    shipping: Decimal | None = Field(default=None, ge=0)
    vendor: str = ""
    url: str = ""
    billed: bool = False

    @field_validator("id", "title")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @property
    def total(self) -> Decimal | None:
        if self.tax is None or self.shipping is None:
            return None
        return self.amount + self.tax + self.shipping


class AddedWorkItem(BaseModel):
    """Work outside the standing list. It must be classified before it is billed."""

    id: str
    title: str
    description: str = ""
    disposition: WorkDisposition | None = None
    hours: Decimal | None = Field(default=None, gt=0)

    @field_validator("id")
    @classmethod
    def id_is_canonical_slug(cls, value: str) -> str:
        text = value.strip()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", text):
            raise ValueError("id must be lowercase ASCII words or numbers separated by single hyphens")
        return text

    @field_validator("id", "title")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @field_validator("description")
    @classmethod
    def description_is_stripped(cls, value: str) -> str:
        return value.strip()


class Agreement(BaseModel):
    """The fee, the included scope, and the rate for work outside that scope."""

    id: str
    company_id: str
    cadence: BillingCadence
    fee: Decimal = Field(gt=0)
    included_hours: Decimal = Field(gt=0)
    additional_hourly_rate: Decimal = Field(gt=0)
    payment_terms: str = "Due on date specified"
    net_days: int = 0
    send_day: int | None = None
    due_day: int | None = None
    payment_methods: list[str] = Field(default_factory=list)
    included_services: list[IncludedService]
    regular_work: list[RegularWorkItem] = Field(default_factory=list)

    @field_validator("id", "company_id")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @model_validator(mode="after")
    def regular_work_matches_included_services(self) -> Agreement:
        service_ids = {service.id for service in self.included_services}
        if not service_ids:
            raise ValueError("an agreement needs at least one included service")
        unknown = [item.id for item in self.regular_work if item.service_id not in service_ids]
        if unknown:
            raise ValueError(f"regular work is not part of an included service: {unknown}")
        return self


class PendingInvoiceMetadata(BaseModel):
    """Header metadata for a specific billing event / invoice."""

    id: str | None = None
    date: dt.date | None = None
    due_date: dt.date | None = None
    period: str | None = None
    payment_terms: str | None = None
    service_period: str | None = None
    service_start: dt.date | None = None
    service_end: dt.date | None = None
    notes: str = ""
    supplement_file: str | None = None

    @field_validator("supplement_file")
    @classmethod
    def supplement_path_must_be_sibling_file(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        if not text or "/" in text or "\\" in text or text in {".", ".."}:
            raise ValueError("supplement_file must be a sibling filename")
        return text


class ClientRecord(BaseModel):
    """One client descriptor: the company, its agreement, and open charges."""

    model_config = ConfigDict(populate_by_name=True)

    company: ClientCompany
    agreement: Agreement
    added: list[AddedWorkItem] = Field(default_factory=list)
    reimbursements: list[Reimbursement] = Field(default_factory=list, validation_alias="reimbursement")
    invoice: PendingInvoiceMetadata | None = None

    @model_validator(mode="after")
    def record_is_consistent(self) -> ClientRecord:
        if self.agreement.company_id != self.company.id:
            raise ValueError("agreement is for a different company")
        _unique_ids("contact", [contact.id for contact in self.company.contacts])
        _unique_ids("regular work", [item.id for item in self.agreement.regular_work])
        _unique_ids("added work", [item.id for item in self.added])
        _unique_ids("reimbursement", [item.id for item in self.reimbursements])
        return self


def _unique_ids(kind: str, ids: list[str]) -> None:
    seen: set[str] = set()
    duplicates: list[str] = []
    for item_id in ids:
        if item_id in seen:
            duplicates.append(item_id)
        seen.add(item_id)
    if duplicates:
        raise ValueError(f"{kind} ids must be unique: {duplicates}")


class MailRecipients(BaseModel):
    to: list[str]
    cc: list[str] = Field(default_factory=list)
    bcc: list[str] = Field(default_factory=list)


@runtime_checkable
class ClientDirectory(Protocol):
    """Loads a client company. Another app, or a later USV store, can implement this."""

    def get_company(self, company_id: str) -> ClientCompany:
        """Return the company and its contacts."""
        ...


@runtime_checkable
class AgreementDirectory(Protocol):
    """Loads the agreement for a client company."""

    def get_agreement(self, company_id: str) -> Agreement:
        """Return the current agreement."""
        ...


def mail_recipients(company: ClientCompany) -> MailRecipients:
    """Billing contacts are To. Copy contacts are Cc. Blind copy contacts are Bcc."""
    to = [contact.email for contact in company.contacts if contact.invoice_route == InvoiceRoute.to]
    cc = [contact.email for contact in company.contacts if contact.invoice_route == InvoiceRoute.cc]
    bcc = [contact.email for contact in company.contacts if contact.invoice_route == InvoiceRoute.bcc]
    if not to:
        raise ValueError(f"{company.name} has no billing contact")
    return MailRecipients(to=to, cc=cc, bcc=bcc)


def add_reimbursement(record: ClientRecord, item: Reimbursement) -> ClientRecord:
    """Queue a pass-through charge. The same id cannot be added twice."""
    updated = record.model_copy(update={"reimbursements": [*record.reimbursements, item]})
    return ClientRecord.model_validate(updated.model_dump())


def add_added_work(record: ClientRecord, item: AddedWorkItem) -> ClientRecord:
    """Add a work product or extra task. The same id cannot be added twice."""
    existing_ids = {w.id for w in record.added}
    if item.id in existing_ids:
        raise ValueError(f"work item '{item.id}' already exists on {record.company.id}")
    updated = record.model_copy(update={"added": [*record.added, item]})
    return ClientRecord.model_validate(updated.model_dump())


def set_reimbursement_tax(record: ClientRecord, item_id: str, tax: Decimal) -> ClientRecord:
    """Fill in sales tax so the charge can go on an invoice."""
    found = False
    items: list[Reimbursement] = []
    for item in record.reimbursements:
        if item.id != item_id:
            items.append(item)
            continue
        found = True
        items.append(item.model_copy(update={"tax": tax}))
    if not found:
        raise KeyError(item_id)
    updated = record.model_copy(update={"reimbursements": items})
    return ClientRecord.model_validate(updated.model_dump())


def mark_reimbursements_billed(record: ClientRecord, item_ids: set[str]) -> ClientRecord:
    """Keep a sent charge from appearing on the next invoice."""
    items = [
        item.model_copy(update={"billed": True}) if item.id in item_ids else item for item in record.reimbursements
    ]
    return record.model_copy(update={"reimbursements": items})


def draft_client_invoice(
    record: ClientRecord,
    *,
    invoice_id: str,
    issue_date: dt.date,
    due_date: dt.date,
    issuer: Party | None = None,
) -> Invoice:
    """Draft the next invoice from the client descriptor."""
    open_charges = [item for item in record.reimbursements if not item.billed]
    meta = record.invoice
    terms = (meta.payment_terms if meta else None) or record.agreement.payment_terms
    svc_period = (meta.service_period if meta else "") or ""
    svc_start = meta.service_start if meta else None
    svc_end = meta.service_end if meta else None
    return draft_retainer_invoice(
        record.company,
        record.agreement,
        record.added,
        reimbursements=open_charges,
        invoice_id=invoice_id,
        issue_date=issue_date,
        due_date=due_date,
        issuer=issuer,
        payment_terms=terms,
        service_period=svc_period,
        service_start=svc_start,
        service_end=svc_end,
        notes=(meta.notes if meta else "") or "",
    )


def _hour_label(hours: Decimal) -> str:
    rendered = format(hours, "f")
    unit = "hour" if hours == 1 else "hours"
    return f"{rendered} {unit}"


def _retainer_description(agreement: Agreement, added: list[AddedWorkItem], service_period: str) -> str:
    """Retainer text, with included-hour use listed ahead of the standing work."""
    included: list[str] = []
    used = Decimal(0)
    for item in added:
        if item.disposition != WorkDisposition.retainer:
            continue
        if item.hours is None:
            included.append(f"* {item.title}")
            continue
        used += item.hours
        included.append(f"* {item.title} — {_hour_label(item.hours)}")
    standing = [f"* {item.title}" for item in agreement.regular_work]
    parts: list[str] = []
    if service_period:
        parts.append(f"Monthly retainer fee for {service_period}.")
    if used:
        parts.append(f"Included hours used: {_hour_label(used)} of {_hour_label(agreement.included_hours)}.")
    if included:
        parts.append("# Included this period\n\n" + "\n".join(included))
    if standing:
        parts.append("# Work performed\n\n" + "\n".join(standing))
    return "\n\n".join(parts)


def draft_retainer_invoice(
    company: ClientCompany,
    agreement: Agreement,
    added: list[AddedWorkItem],
    *,
    invoice_id: str,
    issue_date: dt.date,
    due_date: dt.date,
    issuer: Party | None = None,
    reimbursements: list[Reimbursement] | None = None,
    payment_terms: str = "",
    service_period: str = "",
    service_start: dt.date | None = None,
    service_end: dt.date | None = None,
    payment_methods: list[str] | None = None,
    notes: str = "",
) -> Invoice:
    """One retainer line, hourly lines, and reimbursement lines that have tax."""
    if agreement.company_id != company.id:
        raise ValueError("agreement is for a different company")
    unclassified = [item.title for item in added if item.disposition is None]
    if unclassified:
        raise ValueError(f"classify added work before billing: {unclassified}")
    missing_hours = [
        item.title for item in added if item.disposition in HOURLY_DISPOSITIONS and item.hours is None
    ]
    if missing_hours:
        raise ValueError(f"added work needs hours: {missing_hours}")
    charges = reimbursements or []
    open_charges = [item for item in charges if not item.billed]
    needs_tax = [item.title for item in open_charges if item.tax is None]
    if needs_tax:
        raise ValueError(f"reimbursement needs tax: {needs_tax}")
    needs_shipping = [item.title for item in open_charges if item.shipping is None]
    if needs_shipping:
        raise ValueError(f"reimbursement needs shipping: {needs_shipping}")

    recipients = mail_recipients(company)
    description = _retainer_description(agreement, added, service_period)
    lines = [
        LineItem(
            product="Retainer",
            description=description,
            quantity=Decimal("1"),
            unit_price=agreement.fee,
        )
    ]
    for item in added:
        if item.disposition not in HOURLY_DISPOSITIONS:
            continue
        assert item.hours is not None
        unit_price = agreement.additional_hourly_rate
        detail = item.description or item.title
        if item.disposition == WorkDisposition.discount:
            unit_price = unit_price * DISCOUNT_OF_ADDITIONAL
            note = "Billed at 50% of the standard rate."
            if note not in detail:
                detail = f"{detail}\n\n{note}"
        lines.append(
            LineItem(
                product=item.title,
                description=detail,
                quantity=item.hours,
                unit_price=unit_price,
            )
        )
    for charge in charges:
        if charge.billed:
            continue
        assert charge.tax is not None
        assert charge.shipping is not None
        tax_label = "estimated tax" if charge.tax_estimated else "tax"
        detail = f"Reimbursement.\n\n{charge.title}"
        if charge.description:
            detail += f"\n\n{charge.description}"
        if charge.vendor:
            detail += f"\n\nVendor: {charge.vendor}"
        if charge.url:
            detail += f"\n{charge.url}"
        detail += f"\n\nItem ${charge.amount} plus {tax_label} ${charge.tax}."
        detail += f"\nShipping ${charge.shipping}."
        lines.append(
            LineItem(
                product=charge.title,
                description=detail,
                quantity=Decimal("1"),
                unit_price=charge.amount + charge.tax + charge.shipping,
            )
        )
    return Invoice(
        invoice_id=invoice_id,
        client_name=company.name,
        client_email=recipients.to[0],
        issue_date=issue_date,
        due_date=due_date,
        issuer=issuer,
        bill_to=Party(
            name=company.name,
            email=recipients.to[0],
            address_lines=company.address_lines,
        ),
        line_items=lines,
        payment_terms=payment_terms or agreement.payment_terms,
        service_period=service_period,
        service_start=service_start,
        service_end=service_end,
        payment_methods=payment_methods or agreement.payment_methods,
        notes=notes,
        opening=company.email_opening,
    )
