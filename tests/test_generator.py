from datetime import date
from decimal import Decimal

from src.invoice.models import Invoice, LineItem


def test_invoice_subtotal() -> None:
    inv = Invoice(
        invoice_id="INV-001",
        client_name="Acme Corp",
        client_email="billing@acme.com",
        issue_date=date.today(),
        due_date=date.today(),
        line_items=[
            LineItem(description="Consulting", quantity=Decimal("10"), unit_price=Decimal("150")),
            LineItem(description="Expenses", quantity=Decimal("1"), unit_price=Decimal("250")),
        ],
    )
    assert inv.subtotal == Decimal("1750")
