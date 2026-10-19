from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.invoice.models import Invoice, LineItem, Party, WorkProductRef, work_product_refs

RETAINER_MD = """\
# Work to be performed

* Weekly end-to-end test suite execution.
* Regular system maintenance.
"""


def test_existing_constructor_subtotal() -> None:
    inv = Invoice(
        invoice_id="INV-001",
        client_name="Acme Corp",
        client_email="billing@acme.com",
        issue_date=date(2026, 9, 30),
        due_date=date(2026, 10, 29),
        line_items=[
            LineItem(description="Consulting", quantity=Decimal("10"), unit_price=Decimal("150")),
            LineItem(description="Expenses", quantity=Decimal("1"), unit_price=Decimal("250")),
        ],
    )
    assert inv.subtotal == Decimal("1750")
    assert inv.line_items[0].total == Decimal("1500")


def test_invoice_1061_shape_and_work_list() -> None:
    work = work_product_refs(
        "bizkite",
        [
            SimpleNamespace(id="maint-2026-09", title="September retainer"),
            {"id": "crm-prospects", "title": "Prospect CRM", "source": "website"},
        ],
    )
    inv = Invoice(
        invoice_id="1061",
        client_name="Higginbotham",
        issue_date=date(2026, 9, 30),
        due_date=date(2026, 10, 29),
        issuer=Party(
            name="BizKite LLC",
            address_lines=["2108 N ST #7694", "Sacramento, CA 95816"],
            email="mark@bizkite.net",
            phone="+1 (714) 900-3710",
            website="https://bizkite.net",
        ),
        bill_to=Party(
            name="Higginbotham",
            address_lines=["500 W. 13th St.", "Fort Worth, TX 76102"],
        ),
        line_items=[
            LineItem(
                product="Retainer fee",
                description=RETAINER_MD,
                unit_price=Decimal("2000.00"),
                work=work,
            )
        ],
        notes="Thank you for your business.",
        pay_url="https://bizkite.net/pay/1061",
    )

    assert inv.line_items[0].quantity == Decimal("1")
    assert inv.line_items[0].total == Decimal("2000.00")
    assert inv.subtotal == Decimal("2000.00")
    assert [ref.source for ref in inv.line_items[0].work] == ["bizkite", "website"]
    assert inv.resolved_bill_to().address_lines == ["500 W. 13th St.", "Fort Worth, TX 76102"]
    dumped = inv.model_dump()
    assert dumped["line_items"][0]["work"][0]["id"] == "maint-2026-09"
    assert dumped["subtotal"] == Decimal("2000.00")


def test_line_item_accepts_work_dicts() -> None:
    item = LineItem.model_validate(
        {
            "description": "Consulting",
            "unit_price": "150",
            "quantity": "2",
            "work": [{"source": "tasks", "id": "t-1", "title": "Design"}],
        }
    )
    assert item.total == Decimal("300")
    assert item.work == [WorkProductRef(source="tasks", id="t-1", title="Design")]


def test_future_due_date_is_allowed() -> None:
    inv = Invoice(
        invoice_id="1061",
        client_name="Higginbotham",
        issue_date=date(2026, 9, 30),
        due_date=date(2027, 1, 1),
        line_items=[LineItem(description="Retainer", unit_price=Decimal("1"))],
    )
    assert inv.due_date == date(2027, 1, 1)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", Decimal("0")),
        ("quantity", Decimal("-1")),
        ("unit_price", Decimal("0")),
        ("unit_price", Decimal("-5")),
    ],
)
def test_non_positive_amounts_rejected(field: str, value: Decimal) -> None:
    payload: dict[str, object] = {"description": "Work", "unit_price": Decimal("10")}
    payload[field] = value
    with pytest.raises(ValidationError):
        LineItem.model_validate(payload)


def test_empty_description_rejected() -> None:
    with pytest.raises(ValidationError, match="description must be non-empty"):
        LineItem(description="  ", unit_price=Decimal("10"))


def test_invalid_client_email_rejected() -> None:
    with pytest.raises(ValidationError, match="invalid email address"):
        Invoice(
            invoice_id="1",
            client_name="Acme",
            client_email="not-an-email",
            issue_date=date(2026, 9, 30),
            due_date=date(2026, 9, 30),
        )


def test_blank_client_email_is_allowed() -> None:
    inv = Invoice(
        invoice_id="1061",
        client_name="Higginbotham",
        issue_date=date(2026, 9, 30),
        due_date=date(2026, 9, 30),
    )
    assert inv.client_email == ""
    assert inv.resolved_bill_to().email == ""


def test_due_before_issue_rejected() -> None:
    with pytest.raises(ValidationError, match="due_date must be on or after issue_date"):
        Invoice(
            invoice_id="1",
            client_name="Acme",
            issue_date=date(2026, 10, 2),
            due_date=date(2026, 10, 1),
        )


def test_empty_work_product_id_rejected() -> None:
    with pytest.raises(ValidationError, match="non-empty"):
        WorkProductRef(source="bizkite", id="  ")


def test_work_product_refs_reject_blank_source() -> None:
    with pytest.raises(ValueError, match="source must be non-empty"):
        work_product_refs("  ", [])
