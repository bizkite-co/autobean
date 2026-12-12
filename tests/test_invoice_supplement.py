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


def test_linked_supplement_matches_invoice_lines(tmp_path: Path) -> None:
    invoice_path = tmp_path / "2001.toml"
    invoice_path.write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "2001"',
                'supplement_file = "2001-supplement.toml"',
                "",
                "[[added]]",
                'id = "host-cutover"',
                'title = "Host cutover"',
                'hours = "2"',
                "",
                "[[added]]",
                'id = "review"',
                'title = "Review"',
                'hours = "1"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "2001-supplement.toml").write_text(
        "\n".join(
            [
                "schema_version = 1",
                'invoice_id = "2001"',
                'invoice_file = "2001.toml"',
                "prepared_on = 2026-12-08",
                'overall_hours_basis = "retrospective_estimate"',
                'hours_statement = "Hours are estimates."',
                'methodology = "Reconstructed from work records."',
                "",
                "[[line_items]]",
                'line_item_id = "host-cutover"',
                'hours_billed = "2"',
                'hours_basis = "retrospective_estimate"',
                'confidence = "low"',
                'justification = "Example rationale."',
                "",
                "[[line_items]]",
                'line_item_id = "review"',
                'hours_billed = "1"',
                'hours_basis = "retrospective_estimate"',
                'confidence = "low"',
                'justification = "Example rationale."',
                "",
            ]
        ),
        encoding="utf-8",
    )

    supplement = load_linked_invoice_supplement(invoice_path)

    assert supplement.invoice_id == "2001"
    assert len(supplement.line_items) == 2
    assert supplement.total_hours == Decimal("3")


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
