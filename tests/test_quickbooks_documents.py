"""QuickBooks customer invoice PDFs become invoice descriptors. No live books."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from src.invoice.quickbooks_documents import parse_invoice_text, render_invoice_toml

_RETAINER = """
INVOICE
Bill to
Acme
Invoice details
Invoice no.: 2001
Invoice date: 08/30/2026
Due date: 09/29/2026
#       Date               Product or service                         Description                                      Qty      Rate          Amount
1.                         Retainer fee                               Monthly retainer fee                                   $2,000.00        $2,000.00
                                                                      Included hours.
Total                      $2,000.00
Ways to pay
Note to customer
Thank you for your business.
"""

_STARTUP = """
Bill to
Acme
Invoice no.: 1049
Invoice date: 12/02/2025
Due date: 12/02/2025
#       Date               Product or service                        Description                                   Qty      Rate       Amount
1.                         Services                                  Begin work startup fee                          1   $1,500.00      $1,500.00
Total                     $1,500.00
Note to customer
"""

_CREDIT = """
Bill to                                   Invoice details
Acme                                      Invoice no.: 1008
                                          Invoice date: 04/11/2023
                                          Due date: 05/11/2023
Product or service                                                                                        Amount
1.   Reimbursement                                                                                            −$300.00
     Reimbursement for a returned service.
2.   Retainer fee                                                                                             $2,000.00
     Monthly retainer fee
Total                                                                                                    $1,700.00
"""

_PRORATE = """
Bill to
Acme
Invoice no.: 1000
Invoice date: 1/31/23
Due date: 2/1/23
Product or service                                                                                                         Amount
1.   Retainer fee                                                                                                              $2,000.00
     Monthly retainer fee
2.   Retainer fee (per day)                                                                            6 units × $65.52         $393.12
Total      $2,393.12
"""


def test_retainer_invoice_keeps_the_line_and_the_date() -> None:
    document = parse_invoice_text(_RETAINER)
    assert document.invoice_id == "2001"
    assert document.issued == date(2026, 8, 30)
    assert document.due == date(2026, 9, 29)
    assert document.client_slug == "acme"
    assert document.lines[0].title == "Retainer fee"
    assert document.lines[0].amount == Decimal("2000.00")
    assert document.lines[0].description == "Monthly retainer fee Included hours."
    assert document.total == Decimal("2000.00")
    text = render_invoice_toml(document)
    assert 'id = "2001"' in text
    assert 'disposition = "retainer"' in text
    assert 'amount = "2000"' in text
    assert "notes = " in text


def test_startup_fee_keeps_quantity_and_rate() -> None:
    document = parse_invoice_text(_STARTUP)
    line = document.lines[0]
    assert line.title == "Services"
    assert line.quantity == "1"
    assert line.rate == Decimal("1500.00")
    assert line.amount == Decimal("1500.00")
    assert line.description == "Begin work startup fee"


def test_credit_and_prorated_day_keep_their_amounts() -> None:
    credit = parse_invoice_text(_CREDIT)
    assert credit.bill_to == "Acme"
    assert [line.amount for line in credit.lines] == [Decimal("-300.00"), Decimal("2000.00")]
    assert credit.lines[0].title == "Reimbursement"
    prorated = parse_invoice_text(_PRORATE)
    assert prorated.issued == date(2023, 1, 31)
    assert prorated.lines[1].quantity == "6"
    assert prorated.lines[1].rate == Decimal("65.52")
    assert prorated.lines[1].amount == Decimal("393.12")
    assert sum(line.amount for line in prorated.lines) == prorated.total


def test_issued_invoice_is_outside_paid_and_outstanding(tmp_path: Path) -> None:
    from datetime import date

    from src.invoice.registry import InvoiceRegistryEntry, write_registry
    from src.invoice.reports import generate_invoice_summary

    invoices = tmp_path / "acme" / "invoices"
    folder = invoices / "issued" / "2025" / "1049"
    folder.mkdir(parents=True)
    (folder / "1049.toml").write_text(
        '[invoice]\nid = "1049"\ndate = 2025-12-02\ndue_date = 2025-12-02\n\n[[line]]\ntitle = "Services"\namount = "1500"\n',
        encoding="utf-8",
    )
    write_registry(
        invoices / "invoices.usv",
        [
            InvoiceRegistryEntry(
                invoice_id="1049",
                period="2025-12",
                issue_date=date(2025, 12, 2),
                due_date=date(2025, 12, 2),
                amount=Decimal("1500.00"),
                status="issued",
                file_path="issued/2025/1049/1049.toml",
            )
        ],
    )
    summary = generate_invoice_summary(clients_root=tmp_path, as_of=date(2026, 12, 13))
    assert summary.outstanding_count == 0
    assert summary.paid_count == 0
    assert summary.total_paid_ytd == Decimal("0.00")


def test_import_skips_an_invoice_the_book_already_has(tmp_path: Path) -> None:
    from src.invoice.quickbooks_documents import import_quickbooks_invoices

    kept = tmp_path / "clients" / "acme" / "invoices" / "paid" / "2026" / "2001"
    kept.mkdir(parents=True)
    (kept / "2001.toml").write_text('[invoice]\nid = "2001"\n', encoding="utf-8")
    source = tmp_path / "empty"
    source.mkdir()
    result = import_quickbooks_invoices(source, tmp_path / "clients")
    assert result.written == ()
    assert result.skipped == ()
