from datetime import date
from decimal import Decimal

from src.invoice.email_renderer import format_date, format_money, render_invoice_email, render_plain_text, render_html
from src.invoice.models import Invoice, LineItem, Party


def _sample_invoice(**overrides: object) -> Invoice:
    payload: dict[str, object] = {
        "invoice_id": "1061",
        "client_name": "Acme",
        "client_email": "ap@example.com",
        "issue_date": date(2026, 9, 30),
        "due_date": date(2026, 10, 29),
        "issuer": Party(
            name="BizKite LLC",
            address_lines=["2108 N ST #7694", "Sacramento, CA 95816"],
            email="mark@bizkite.net",
            phone="+1 (714) 451-4350",
            website="https://bizkite.net",
        ),
        "line_items": [
            LineItem(
                product="Retainer",
                description="# Work Performed\n\n* Weekly test suite\n* DB backups",
                unit_price=Decimal("2000.00"),
            )
        ],
        "pay_url": "https://bizkite.net/pay/1061",
    }
    payload.update(overrides)
    return Invoice.model_validate(payload)


def test_format_helpers() -> None:
    assert format_money("2000.00") == "$2,000.00"
    assert format_money(1234.5) == "$1,234.50"
    assert format_date(date(2026, 10, 21)) == "October 21, 2026"


def test_render_plain_text() -> None:
    inv = _sample_invoice()
    plain = render_plain_text(inv)

    assert "Dear Acme," in plain
    assert "INVOICE 1061" in plain
    assert "Total Due:   $2,000.00" in plain
    assert "Due Date:    October 29, 2026" in plain
    assert "Pay Online:  https://bizkite.net/pay/1061" in plain
    assert "Retainer — $2,000.00" in plain
    assert "* Weekly test suite" in plain
    assert "BizKite LLC" in plain
    assert "mark@bizkite.net" in plain
    assert "invoice-1061.pdf" in plain or "Invoice 1061 is attached" in plain


def test_render_html_with_pay_button() -> None:
    inv = _sample_invoice()
    rich_html = render_html(inv)

    assert "<!DOCTYPE html>" in rich_html
    assert "Invoice #1061" in rich_html
    assert "Dear Acme," in rich_html
    assert "$2,000.00" in rich_html
    assert "October 29, 2026" in rich_html
    assert 'href="https://bizkite.net/pay/1061"' in rich_html
    assert "Pay Invoice" in rich_html
    assert "<li>Weekly test suite</li>" in rich_html
    assert "<li>DB backups</li>" in rich_html
    assert "BizKite LLC" in rich_html
    assert "2108 N ST #7694" in rich_html
    assert "mark@bizkite.net" in rich_html
    assert "+1 (714) 451-4350" in rich_html
    assert "ui-monospace" in rich_html


def test_reimbursement_description_and_monospace_dollars() -> None:
    inv = _sample_invoice(
        line_items=[
            LineItem(
                product="CyberPower UPS",
                description="Reimbursement: CyberPower UPS\n\nPower reliability for Raspberry PI 5.\n\nItem $239.95 plus tax $18.60.\nShipping $0.00.",
                unit_price=Decimal("258.55"),
            )
        ]
    )
    rich_html = render_html(inv)
    assert "Power reliability for Raspberry PI 5." in rich_html
    assert "$239.95" in rich_html
    assert "$18.60" in rich_html
    assert "$0.00" in rich_html
    assert "ui-monospace" in rich_html


def test_render_html_without_pay_url_shows_payment_methods() -> None:
    inv = _sample_invoice(
        pay_url="",
        payment_methods=["ACH Transfer: Routing 123, Account 456", "Check to BizKite LLC"],
    )
    rich_html = render_html(inv)

    assert "Pay Invoice" not in rich_html
    assert "Payment instructions:" in rich_html
    assert "ACH Transfer: Routing 123, Account 456" in rich_html
    assert "Check to BizKite LLC" in rich_html


def test_render_html_shows_a_note_when_one_is_set() -> None:
    inv = _sample_invoice(
        opening="Please confirm that you received this invoice. We appreciate your business.",
        notes="Response to the UpGuard review. Follow-up work is scheduled for January.",
    )
    rich_html = render_html(inv)
    plain = render_plain_text(inv)
    assert ">Note</div>" in rich_html
    assert "Response to the UpGuard review." in rich_html
    assert "Note: Response to the UpGuard review." in plain
    assert plain.index("We appreciate your business") < plain.index("Note:") < plain.index("INVOICE")
    assert rich_html.index("We appreciate your business") < rich_html.index(">Note</div>") < rich_html.index("Amount Due")


def test_render_html_omits_the_note_box_when_empty() -> None:
    assert ">Note</div>" not in render_html(_sample_invoice())


def test_render_invoice_email_returns_both() -> None:
    inv = _sample_invoice()
    plain, rich_html = render_invoice_email(inv)

    assert plain.startswith("Dear Acme,")
    assert "Please confirm that you received this invoice." not in plain
    assert rich_html.startswith("<!DOCTYPE html>")
