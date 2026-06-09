from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class LineItem:
    description: str
    quantity: Decimal
    unit_price: Decimal

    @property
    def total(self) -> Decimal:
        return self.quantity * self.unit_price


@dataclass
class Invoice:
    invoice_id: str
    client_name: str
    client_email: str
    issue_date: date
    due_date: date
    line_items: list[LineItem] = field(default_factory=list)
    notes: str = ""

    @property
    def subtotal(self) -> Decimal:
        return sum((item.total for item in self.line_items), Decimal("0"))
