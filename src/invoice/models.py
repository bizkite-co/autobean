from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator


class WorkProduct(Protocol):
    """A billable item from another app. Any object with these attributes qualifies."""

    id: str
    title: str


class WorkProductRef(BaseModel):
    """Pointer from an invoice line back to work owned by another app."""

    source: str
    id: str
    title: str = ""

    @field_validator("source", "id")
    @classmethod
    def identifier_must_be_nonempty(cls, v: str) -> str:
        text = v.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @field_validator("title")
    @classmethod
    def title_is_stripped(cls, v: str) -> str:
        return v.strip()


def work_product_refs(
    source: str,
    products: Iterable[WorkProduct | Mapping[str, Any]],
) -> list[WorkProductRef]:
    """Build a line-item work list from other apps' objects or plain mappings.

    Mappings may supply their own ``source``. Otherwise every ref uses ``source``.
    """
    if not source.strip():
        raise ValueError("source must be non-empty")

    refs: list[WorkProductRef] = []
    for item in products:
        if isinstance(item, Mapping):
            refs.append(_ref_from_mapping(source, item))
        else:
            refs.append(WorkProductRef(source=source, id=item.id, title=item.title))
    return refs


def _ref_from_mapping(source: str, item: Mapping[str, Any]) -> WorkProductRef:
    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise ValueError("work product id must be a non-empty string")
    title = item.get("title") or ""
    if not isinstance(title, str):
        raise ValueError("work product title must be a string")
    item_source = item.get("source") or source
    if not isinstance(item_source, str) or not item_source.strip():
        raise ValueError("work product source must be a non-empty string")
    return WorkProductRef(source=item_source, id=item_id, title=title)


class Party(BaseModel):
    """Issuer or bill-to block on an invoice."""

    name: str
    address_lines: list[str] = Field(default_factory=list)
    email: str = ""
    phone: str = ""
    website: str = ""

    @field_validator("name")
    @classmethod
    def name_must_be_nonempty(cls, v: str) -> str:
        text = v.strip()
        if not text:
            raise ValueError("name must be non-empty")
        return text

    @field_validator("email")
    @classmethod
    def email_must_be_valid_when_set(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("address_lines")
    @classmethod
    def address_lines_are_stripped(cls, v: list[str]) -> list[str]:
        return [line.strip() for line in v if line.strip()]


class LineItem(BaseModel):
    """One billed row. ``description`` is Markdown."""

    description: str
    unit_price: Decimal = Field(gt=0)
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    product: str = ""
    service_date: date | None = None
    work: list[WorkProductRef] = Field(default_factory=list)

    @field_validator("description")
    @classmethod
    def description_must_be_nonempty(cls, v: str) -> str:
        text = v.strip()
        if not text:
            raise ValueError("description must be non-empty")
        return text

    @field_validator("product")
    @classmethod
    def product_is_stripped(cls, v: str) -> str:
        return v.strip()

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> Decimal:
        return self.quantity * self.unit_price


class Invoice(BaseModel):
    invoice_id: str
    client_name: str
    issue_date: date
    due_date: date
    client_email: str = ""
    line_items: list[LineItem] = Field(default_factory=list)
    notes: str = ""
    opening: str = ""
    issuer: Party | None = None
    bill_to: Party | None = None
    payment_methods: list[str] = Field(default_factory=list)
    pay_url: str = ""
    payment_terms: str = ""
    service_period: str = ""
    service_start: date | None = None
    service_end: date | None = None

    @field_validator("invoice_id", "client_name")
    @classmethod
    def required_text(cls, v: str) -> str:
        text = v.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @field_validator("client_email")
    @classmethod
    def client_email_must_be_valid_when_set(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("payment_methods")
    @classmethod
    def payment_methods_are_stripped(cls, v: list[str]) -> list[str]:
        return [method.strip() for method in v if method.strip()]

    @model_validator(mode="after")
    def due_date_may_be_in_the_future(self) -> "Invoice":
        if self.due_date < self.issue_date:
            raise ValueError("due_date must be on or after issue_date")
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def subtotal(self) -> Decimal:
        return sum((item.total for item in self.line_items), Decimal("0"))

    def resolved_bill_to(self) -> Party:
        """Bill-to block, falling back to the flat client name and email."""
        if self.bill_to is not None:
            return self.bill_to
        return Party(name=self.client_name, email=self.client_email)


def _validate_email(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    local, separator, domain = text.partition("@")
    if not separator or not local or not domain or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("invalid email address")
    if any(part == "" for part in domain.split(".")):
        raise ValueError("invalid email address")
    return text
