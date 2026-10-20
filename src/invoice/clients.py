"""Client companies, contacts, and service agreements.

cocli owns the CRM records. A company here keeps a domain, and a contact keeps
a person slug, so the same Higginbotham can be joined later without a database.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator, model_validator

from src.invoice.models import Invoice, LineItem, Party, _validate_email

if TYPE_CHECKING:
    from datetime import date


class InvoiceRoute(StrEnum):
    """Where this contact appears on an invoice email."""

    to = "to"
    cc = "cc"
    none = "none"


class BillingCadence(StrEnum):
    monthly = "monthly"
    yearly = "yearly"


class WorkDisposition(StrEnum):
    """Whether added work is absorbed by the retainer or billed extra."""

    retainer = "retainer"
    additional = "additional"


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


class AddedWorkItem(BaseModel):
    """Work outside the standing list. It must be classified before it is billed."""

    id: str
    title: str
    disposition: WorkDisposition | None = None
    hours: Decimal | None = Field(default=None, gt=0)

    @field_validator("id", "title")
    @classmethod
    def required_text(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text


class Agreement(BaseModel):
    """The fee, the included scope, and the rate for work outside that scope."""

    id: str
    company_id: str
    cadence: BillingCadence
    fee: Decimal = Field(gt=0)
    included_hours: Decimal = Field(gt=0)
    additional_hourly_rate: Decimal = Field(gt=0)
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


class MailRecipients(BaseModel):
    to: list[str]
    cc: list[str] = Field(default_factory=list)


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
    """Billing contacts are To. Copy contacts are Cc."""
    to = [contact.email for contact in company.contacts if contact.invoice_route == InvoiceRoute.to]
    cc = [contact.email for contact in company.contacts if contact.invoice_route == InvoiceRoute.cc]
    if not to:
        raise ValueError(f"{company.name} has no billing contact")
    return MailRecipients(to=to, cc=cc)


def draft_retainer_invoice(
    company: ClientCompany,
    agreement: Agreement,
    added: list[AddedWorkItem],
    *,
    invoice_id: str,
    issue_date: date,
    due_date: date,
    issuer: Party | None = None,
) -> Invoice:
    """One retainer line, plus hourly lines for added work that is outside the fee."""
    if agreement.company_id != company.id:
        raise ValueError("agreement is for a different company")
    unclassified = [item.title for item in added if item.disposition is None]
    if unclassified:
        raise ValueError(f"classify added work before billing: {unclassified}")
    missing_hours = [
        item.title for item in added if item.disposition == WorkDisposition.additional and item.hours is None
    ]
    if missing_hours:
        raise ValueError(f"additional work needs hours: {missing_hours}")

    recipients = mail_recipients(company)
    retainer_items = [item.title for item in agreement.regular_work]
    retainer_items.extend(item.title for item in added if item.disposition == WorkDisposition.retainer)
    description = "# Work Performed\n\n" + "\n".join(f"* {title}" for title in retainer_items)
    lines = [
        LineItem(
            product="Retainer",
            description=description,
            quantity=Decimal("1"),
            unit_price=agreement.fee,
        )
    ]
    for item in added:
        if item.disposition != WorkDisposition.additional:
            continue
        assert item.hours is not None
        lines.append(
            LineItem(
                product=item.title,
                description=item.title,
                quantity=item.hours,
                unit_price=agreement.additional_hourly_rate,
            )
        )
    return Invoice(
        invoice_id=invoice_id,
        client_name=company.name,
        client_email=recipients.to[0],
        issue_date=issue_date,
        due_date=due_date,
        issuer=issuer,
        bill_to=Party(name=company.name, email=recipients.to[0]),
        line_items=lines,
    )
