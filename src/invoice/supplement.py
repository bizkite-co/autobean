"""Structured support for reconstructed or recorded invoice hours."""

from __future__ import annotations

import re
import tomllib
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

if TYPE_CHECKING:
    from src.invoice.clients import AddedWorkItem, PendingInvoiceMetadata


class HoursBasis(StrEnum):
    """Provenance of the hours associated with an invoice line."""

    contemporaneous_time_record = "contemporaneous_time_record"
    retrospective_estimate = "retrospective_estimate"
    fixed_fee_or_no_hours = "fixed_fee_or_no_hours"


class Confidence(StrEnum):
    high = "high"
    medium = "medium"
    medium_low = "medium-low"
    low = "low"
    unassessed = "unassessed"


class EvidenceRef(BaseModel):
    """A traceable source supporting the work description or estimate."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    date_or_period: str = ""

    @field_validator("source", "detail", "date_or_period")
    @classmethod
    def text_is_stripped(cls, value: str) -> str:
        return value.strip()


class InvoiceLineJustification(BaseModel):
    """Hours provenance and scope rationale for one invoice descriptor line."""

    model_config = ConfigDict(extra="forbid")

    line_item_id: str = Field(min_length=1)
    hours_billed: Decimal = Field(ge=0)
    hours_basis: HoursBasis
    confidence: Confidence = Confidence.unassessed
    justification: str = Field(min_length=1)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    overlap_review: str = ""
    time_records_available: bool = False

    @field_validator("line_item_id", "justification", "overlap_review")
    @classmethod
    def text_is_stripped(cls, value: str) -> str:
        return value.strip()

    @field_validator("line_item_id")
    @classmethod
    def line_item_id_is_canonical_slug(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
            raise ValueError("line_item_id must be lowercase ASCII words or numbers separated by single hyphens")
        return value

    @model_validator(mode="after")
    def contemporaneous_basis_requires_records(self) -> InvoiceLineJustification:
        if self.hours_basis == HoursBasis.contemporaneous_time_record and not self.time_records_available:
            raise ValueError("contemporaneous time basis requires time_records_available=true")
        return self


class InvoiceSupplement(BaseModel):
    """Reusable invoice supplement, linked to invoice descriptor line IDs."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(ge=1)
    invoice_id: str = Field(min_length=1)
    invoice_file: str = Field(min_length=1)
    prepared_on: date
    overall_hours_basis: HoursBasis
    hours_statement: str = Field(min_length=1)
    methodology: str = Field(min_length=1)
    line_items: list[InvoiceLineJustification]
    known_gaps: list[str] = Field(default_factory=list)

    @field_validator("invoice_id", "invoice_file", "hours_statement", "methodology")
    @classmethod
    def required_text_is_stripped(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text

    @field_validator("known_gaps")
    @classmethod
    def gaps_are_stripped(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value.strip()]

    @model_validator(mode="after")
    def line_ids_are_unique(self) -> InvoiceSupplement:
        ids = [item.line_item_id for item in self.line_items]
        if len(ids) != len(set(ids)):
            raise ValueError("supplement line_item_id values must be unique")
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_hours(self) -> Decimal:
        return sum((item.hours_billed for item in self.line_items), Decimal("0"))

    def validate_invoice_descriptor(
        self,
        invoice: PendingInvoiceMetadata,
        added_items: list[AddedWorkItem],
    ) -> InvoiceSupplement:
        """Check invoice identity and ensure each explanation matches a billed line."""
        if invoice.id != self.invoice_id:
            raise ValueError(f"supplement invoice_id {self.invoice_id!r} does not match invoice {invoice.id!r}")
        invoice_line_ids = [item.id for item in added_items]
        if len(invoice_line_ids) != len(set(invoice_line_ids)):
            duplicates = sorted({item_id for item_id in invoice_line_ids if invoice_line_ids.count(item_id) > 1})
            raise ValueError(f"invoice added line IDs must be unique: {duplicates}")
        invoice_ids = {item.id: item for item in added_items}
        supplement_ids = {item.line_item_id for item in self.line_items}
        missing = sorted(supplement_ids - invoice_ids.keys())
        if missing:
            raise ValueError(f"supplement references unknown invoice line IDs: {missing}")
        undocumented = sorted(item.id for item in added_items if item.hours is not None and item.id not in supplement_ids)
        if undocumented:
            raise ValueError(f"invoice lines with hours are missing supplement entries: {undocumented}")
        for item in self.line_items:
            invoice_hours = invoice_ids[item.line_item_id].hours
            if invoice_hours is None or invoice_hours != item.hours_billed:
                raise ValueError(
                    f"supplement hours for {item.line_item_id!r} ({item.hours_billed}) "
                    f"do not match invoice hours ({invoice_hours})"
                )
        return self


def load_invoice_supplement(path: Path) -> InvoiceSupplement:
    """Load and validate a supplement TOML document."""
    raw: Any = tomllib.loads(path.read_text(encoding="utf-8"))
    return InvoiceSupplement.model_validate(raw)


def load_linked_invoice_supplement(invoice_path: Path) -> InvoiceSupplement:
    """Load the sibling supplement named by an invoice TOML descriptor."""
    from src.invoice.clients import AddedWorkItem, PendingInvoiceMetadata

    invoice_raw = tomllib.loads(invoice_path.read_text(encoding="utf-8"))
    metadata = PendingInvoiceMetadata.model_validate(invoice_raw.get("invoice", {}))
    if metadata.supplement_file is None:
        raise ValueError(f"{invoice_path}: invoice does not declare supplement_file")
    supplement_path = invoice_path.parent / metadata.supplement_file
    supplement = load_invoice_supplement(supplement_path)
    if supplement.invoice_file != invoice_path.name:
        raise ValueError(
            f"supplement invoice_file {supplement.invoice_file!r} does not match {invoice_path.name!r}"
        )
    added = [AddedWorkItem.model_validate(item) for item in invoice_raw.get("added", [])]
    return supplement.validate_invoice_descriptor(metadata, added)
