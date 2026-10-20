import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.invoice.generator import generate_invoice_pdf, render_invoice_html
from src.invoice.models import Invoice, LineItem, Party, WorkProductRef

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"

RETAINER = """\
Monthly retainer fee

# Work to be performed

* Weekly end-to-end test suite execution.
* Regular system maintenance.
"""


def _invoice_1061() -> Invoice:
    return Invoice(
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
                description=RETAINER,
                unit_price=Decimal("2000.00"),
                work=[WorkProductRef(source="tasks", id="internal-work-id", title="September retainer")],
            )
        ],
        notes="Thank you for your business.",
        payment_methods=["Visa", "Bank"],
        pay_url="https://bizkite.net/pay/1061",
    )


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


def test_html_renders_markdown_and_escapes_text() -> None:
    inv = _invoice_1061().model_copy(update={"client_name": "<script>alert(1)</script>", "bill_to": None})
    inv.line_items[0].description = RETAINER + "\n<script>bad()</script>\n"
    html = render_invoice_html(inv, TEMPLATES)

    assert "<h1>Work to be performed</h1>" in html
    assert "<li>Weekly end-to-end test suite execution.</li>" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>bad()</script>" not in html
    assert "Invoice no.: 1061" in html
    assert "09/30/2026" in html
    assert "10/29/2026" in html
    assert "$2,000.00" in html
    assert "https://bizkite.net/pay/1061" in html
    assert "View and pay" in html
    assert 'src="sky-kite.png"' in html
    assert "internal-work-id" not in html


def test_html_formats_multi_line_totals() -> None:
    inv = Invoice(
        invoice_id="INV-001",
        client_name="Acme Corp",
        client_email="billing@acme.com",
        issue_date=date(2026, 9, 30),
        due_date=date(2026, 9, 30),
        line_items=[
            LineItem(description="Consulting", quantity=Decimal("10"), unit_price=Decimal("150")),
            LineItem(description="Expenses", quantity=Decimal("1"), unit_price=Decimal("250")),
        ],
    )
    html = render_invoice_html(inv, TEMPLATES)
    assert "$150.00" in html
    assert "$1,500.00" in html
    assert "$250.00" in html
    assert "$1,750.00" in html
    assert "billing@acme.com" in html


def test_pdf_contains_invoice_1061_text() -> None:
    pdf = generate_invoice_pdf(_invoice_1061(), TEMPLATES)
    assert pdf.startswith(b"%PDF")
    text = " ".join(_pdf_text(pdf).split())
    for snippet in (
        "I N VO I C E",
        "BizKite LLC",
        "2108 N ST #7694",
        "mark@bizkite.net",
        "Higginbotham",
        "500 W. 13th St.",
        "Fort Worth, TX 76102",
        "1061",
        "09/30/2026",
        "10/29/2026",
        "Retainer fee",
        "Monthly retainer fee",
        "Work to be performed",
        "Weekly end-to-end test suite execution.",
        "Regular system maintenance.",
        "$2,000.00",
        "Ways to pay",
        "Visa",
        "Thank you for your business.",
        "View and pay",
    ):
        assert snippet in text, snippet


def test_missing_template_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        render_invoice_html(_invoice_1061(), tmp_path)


def _pdf_text(pdf: bytes) -> str:
    completed = subprocess.run(
        ["pdftotext", "-layout", "-", "-"],
        input=pdf,
        capture_output=True,
        check=True,
    )
    return completed.stdout.decode()
