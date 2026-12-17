"""Vendor bills from mail link onto a charge. They do not add a posting."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from click.testing import CliRunner

from src.cli.main import cli
from src.mail.review import looks_like_incoming_invoice, MailHeader
from src.vendors.bills import link_saved_bills, parse_bill_text
from src.vendors.store import VendorAccount, write_vendor


def test_renewal_notice_is_vendor_bill_mail() -> None:
    header = MailHeader("1", "<a@b>", "Registrar Support <support@example.test>", "Important auto-renewal information", date(2026, 12, 14))
    assert looks_like_incoming_invoice(header)


def test_parse_bill_text_reads_the_total_and_the_item() -> None:
    text = "\n".join(
        [
            "Your bill is past due.",
            "Amount past due: $12.00 USD",
            "A1001     | August 1, 2026 | August 1, 2026 | Past due | $12.00 USD | USD",
            "Total          | $12.00 USD",
        ]
    )
    invoice_id, total, lines = parse_bill_text(text)
    assert invoice_id == ""
    assert total == Decimal("12.00")
    assert lines == ("A1001 12.00",)


def test_parse_renewal_summary_total_and_products() -> None:
    text = "\n".join(
        [
            "| Order Number",
            "| 221343965",
            "| Initial Charge",
            "| $12.00",
            "| Final Cost",
            "| $12.00",
            "| example.test",
            "| 2 years",
            "| $10.00",
            "| example.org",
            "| 1 year",
            "| $2.00",
        ]
    )
    invoice_id, total, lines = parse_bill_text(text)
    assert invoice_id == "221343965"
    assert total == Decimal("12.00")
    assert lines == ("example.test 2 years 10.00", "example.org 1 year 2.00")


def test_bill_lines_are_a_collection(tmp_path: Path) -> None:
    from src.reconcile.journal import parse_transactions

    write_vendor(
        VendorAccount(
            id="acme-host",
            name="Acme Host",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
        ),
        tmp_path / "vendors",
    )
    mail = tmp_path / "mail" / "2026-12-04-acme-host-dddddddd"
    mail.mkdir(parents=True)
    (mail / "message.toml").write_text(
        '[message]\nfrom = "Acme Host <billing@acme-host.test>"\nsubject = "Important auto-renewal information"\ndate = "2026-12-04"\n',
        encoding="utf-8",
    )
    (mail / "body.txt").write_text(
        "\n".join(
            [
                "| Order Number",
                "| 221343965",
                "| Initial Charge",
                "| $12.00",
                "| example.test",
                "| 2 years",
                "| $10.00",
                "| example.org",
                "| 1 year",
                "| $2.00",
            ]
        ),
        encoding="utf-8",
    )
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "checking.beancount").write_text(
        '2026-12-07 * "Acme Host" "ACMEHOST* COIQ"\n  plaid_id: "charge-1"\n  Assets:Bank:Checking  -12.00 USD\n',
        encoding="utf-8",
    )
    result = link_saved_bills(tmp_path / "mail", ledger, vendors_root=tmp_path / "vendors")
    text = (ledger / "checking.beancount").read_text(encoding="utf-8")
    assert result.linked == 1
    assert "bill-line:" not in text
    assert 'bill-lines: "example.test 2 years 10.00\n  example.org 1 year 2.00"' in text
    stored = parse_transactions(text)[0].metadata["bill-lines"]
    assert stored.splitlines() == ["example.test 2 years 10.00", "example.org 1 year 2.00"]


def test_bill_summary_keeps_refund_fields_and_drops_the_address() -> None:
    from src.vendors.bills import parse_bill_summary, read_bill_body

    text = "\n".join(
        [
            "| Renewal Date",
            "| Dec 4, 2026",
            "| Order Number",
            "| 221343965",
            "| Transaction ID",
            "| 100000001",
            "| User Name",
            "| Example User",
            "| Address",
            "| Example Person",
            "| 1 Main St",
            "| Example City",
            "| CA, 90000",
            "| US",
            "| Payment source",
            "| Credit Card **** 9999",
            "| Initial Charge",
            "| $12.00",
            "| Final Cost",
            "| $12.00",
            "| Total Refund",
            "| N/A",
            "| Refund Transaction ID",
            "| N/A",
            "| Refunded to",
            "| N/A",
            "| Auto-Renew Product(s)",
            "| Product",
            "| example.test",
        ]
    )
    fields = dict(parse_bill_summary(text))
    assert fields["Renewal Date"] == "Dec 4, 2026"
    assert fields["Order Number"] == "221343965"
    assert fields["Transaction ID"] == "100000001"
    assert fields["User Name"] == "Example User"
    assert fields["Payment source"] == "Credit Card **** 9999"
    assert fields["Initial Charge"] == "$12.00"
    assert fields["Final Cost"] == "$12.00"
    assert fields["Total Refund"] == "N/A"
    assert fields["Refund Transaction ID"] == "N/A"
    assert fields["Refunded to"] == "N/A"
    assert "Address" not in fields
    assert "1 Main St" not in fields.values()
    assert "Example Person" not in fields.values()
    assert "example.test" not in fields.values()
    assert read_bill_body("../ledger") == ""
    assert read_bill_body("/tmp/body.txt") == ""


def test_parse_labeled_invoice_total() -> None:
    invoice_id, total, lines = parse_bill_text("Invoice: 100\nBalance Due: $3.50 USD\n")
    assert invoice_id == "100"
    assert total == Decimal("3.50")
    assert lines == ()


def test_link_writes_the_bill_on_the_charge_and_not_a_second_posting(tmp_path: Path) -> None:
    write_vendor(
        VendorAccount(
            id="acme-host",
            name="Acme Host",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
        ),
        tmp_path / "vendors",
    )
    mail = tmp_path / "mail" / "2026-08-01-acme-host-aaaaaaaa"
    mail.mkdir(parents=True)
    (mail / "message.toml").write_text(
        "\n".join(
            [
                "[message]",
                'from = "Acme Host <billing@acme-host.test>"',
                'subject = "Invoice overdue"',
                'date = "2026-08-01"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    (mail / "body.txt").write_text("Invoice: A100\nBalance Due: $12.00 USD\n", encoding="utf-8")
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "checking.beancount").write_text(
        "\n".join(
            [
                '2026-08-03 * "Acme Host" "ACMEHOST*RENEW"',
                '  plaid_id: "charge-1"',
                "  Assets:Bank:Checking  -12.00 USD",
                "",
                '2026-08-03 * "Other" "ACMEHOST*OTHER"',
                '  plaid_id: "charge-2"',
                "  Assets:Bank:Checking  -4.00 USD",
                "",
            ]
        ),
        encoding="utf-8",
    )
    result = link_saved_bills(tmp_path / "mail", ledger, vendors_root=tmp_path / "vendors")
    text = (ledger / "checking.beancount").read_text(encoding="utf-8")
    assert result.linked == 1
    assert 'vendor-bill: "acme-host/A100"' in text
    assert 'bill-lines: "Bill 12.00"' in text
    assert text.count("Assets:Bank:Checking") == 2
    assert 'plaid_id: "charge-2"' in text


def test_a_charge_keeps_the_bill_whose_id_it_names(tmp_path: Path) -> None:
    write_vendor(
        VendorAccount(
            id="acme-host",
            name="Acme Host",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
        ),
        tmp_path / "vendors",
    )
    mail = tmp_path / "mail" / "2026-08-01-acme-host-cccccccc"
    mail.mkdir(parents=True)
    (mail / "message.toml").write_text(
        '[message]\nfrom = "Acme Host <billing@acme-host.test>"\nsubject = "Invoice overdue"\ndate = "2026-08-01"\n',
        encoding="utf-8",
    )
    (mail / "body.txt").write_text(
        "Amount past due: $9.75 USD\nA100001 | August 1, 2026 | Past due | $9.75 USD | USD\n",
        encoding="utf-8",
    )
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "checking.beancount").write_text(
        '2026-08-20 * "Acme Host" "ACMEHOST#A100001"\n  plaid_id: "named"\n  Assets:Bank:Checking  -9.75 USD\n\n'
        '2026-08-03 * "Acme Host" "ACMEHOST#B200002"\n  plaid_id: "other"\n  Assets:Bank:Checking  -9.75 USD\n',
        encoding="utf-8",
    )
    result = link_saved_bills(tmp_path / "mail", ledger, vendors_root=tmp_path / "vendors")
    text = (ledger / "checking.beancount").read_text(encoding="utf-8")
    assert result.linked == 1
    assert 'vendor-bill: "acme-host/A100001"' in text
    assert 'bill-lines: "A100001 9.75"' in text
    other = text.split('plaid_id: "other"', 1)[1]
    assert "vendor-bill" not in other


def test_two_charges_of_the_same_amount_stay_unlinked(tmp_path: Path) -> None:
    write_vendor(
        VendorAccount(
            id="acme-host",
            name="Acme Host",
            category="Business Services",
            bank_aliases=["ACMEHOST"],
        ),
        tmp_path / "vendors",
    )
    mail = tmp_path / "mail" / "2026-08-01-acme-host-bbbbbbbb"
    mail.mkdir(parents=True)
    (mail / "message.toml").write_text(
        '[message]\nfrom = "Acme Host <billing@acme-host.test>"\nsubject = "Invoice"\ndate = "2026-08-01"\n',
        encoding="utf-8",
    )
    (mail / "body.txt").write_text("Bill total: $12.00\n", encoding="utf-8")
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "checking.beancount").write_text(
        '2026-08-02 * "Acme Host" "ACMEHOST A"\n  plaid_id: "a"\n  Assets:Bank:Checking  -12.00 USD\n\n'
        '2026-08-04 * "Acme Host" "ACMEHOST B"\n  plaid_id: "b"\n  Assets:Bank:Checking  -12.00 USD\n',
        encoding="utf-8",
    )
    result = link_saved_bills(tmp_path / "mail", ledger, vendors_root=tmp_path / "vendors")
    text = (ledger / "checking.beancount").read_text(encoding="utf-8")
    assert result.ambiguous == 1
    assert "vendor-bill" not in text


def test_mail_bills_command_reports_the_counts(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    result = CliRunner().invoke(cli, ["mail", "bills"])
    assert result.exit_code == 0
    assert "0 linked" in result.output
