from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.invoice.clients import AddedWorkItem, PendingInvoiceMetadata
from src.invoice.supplement import (
    Confidence,
    HoursBasis,
    InvoiceLineJustification,
    InvoiceSupplement,
    load_linked_invoice_supplement,
)


def test_pending_higginbotham_supplement_links_all_invoice_lines() -> None:
    invoice_path = (
        Path(__file__).parents[1]
        / "clients/higginbotham/invoices/pending/2026-12.toml"
    )

    supplement = load_linked_invoice_supplement(invoice_path)

    assert supplement.invoice_id == "1064"
    assert len(supplement.line_items) == 18
    assert supplement.total_hours == Decimal("114")


@pytest.mark.parametrize("line_id", ["Upper", "two words", "double--dash", "punctuation!", "café"])
def test_invoice_line_id_must_be_lowercase_ascii_kebab_case(line_id: str) -> None:
    with pytest.raises(ValidationError, match="lowercase ASCII"):
        AddedWorkItem(id=line_id, title="Example")


def test_duplicate_descriptor_line_ids_are_rejected() -> None:
    supplement = InvoiceSupplement(
        schema_version=1,
        invoice_id="1064",
        invoice_file="2026-12.toml",
        prepared_on="2026-12-08",
        overall_hours_basis=HoursBasis.retrospective_estimate,
        hours_statement="Hours are estimates.",
        methodology="Reconstructed from work records.",
        line_items=[
            InvoiceLineJustification(
                line_item_id="same-id",
                hours_billed=Decimal("1"),
                hours_basis=HoursBasis.retrospective_estimate,
                confidence=Confidence.low,
                justification="Example rationale.",
            )
        ],
    )
    invoice = PendingInvoiceMetadata(id="1064")
    duplicated = [
        AddedWorkItem(id="same-id", title="First", hours=Decimal("1")),
        AddedWorkItem(id="same-id", title="Second", hours=Decimal("1")),
    ]

    with pytest.raises(ValueError, match="invoice added line IDs must be unique"):
        supplement.validate_invoice_descriptor(invoice, duplicated)
