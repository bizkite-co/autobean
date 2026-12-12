from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli.invoices import invoice
from src.invoice.journal import (
    format_invoice_issued_beancount,
    format_invoice_paid_beancount,
)
from src.invoice.models import Invoice, LineItem
from src.invoice.reports import generate_invoice_summary
from src.invoice.service import DefaultInvoiceManager
from tests.example_client import patch_clients_root, write_example_client


def test_generate_invoice_summary(tmp_path: Path) -> None:
    write_example_client(tmp_path)
    paid = tmp_path / "acme" / "invoices" / "paid" / "2026" / "1001"
    paid.mkdir(parents=True)
    (paid / "1001.toml").write_text('[invoice]\nid = "1001"\ndate = 2026-10-31\ndue_date = 2026-11-30\nperiod = "2026-10"\n', encoding="utf-8")
    from src.invoice.registry import InvoiceRegistryEntry, write_registry

    write_registry(
        tmp_path / "acme" / "invoices" / "invoices.usv",
        [
            InvoiceRegistryEntry(
                invoice_id="1001",
                period="2026-10",
                issue_date=date(2026, 10, 31),
                due_date=date(2026, 11, 30),
                amount=Decimal("2000.00"),
                status="paid",
                file_path="paid/2026/1001/1001.toml",
            )
        ],
    )
    summary = generate_invoice_summary(clients_root=tmp_path, as_of=date(2026, 12, 31))
    assert summary.paid_count == 1
    assert summary.total_paid_ytd == Decimal("2000.00")


def test_beancount_formatting() -> None:
    inv = Invoice(
        invoice_id="1001",
        client_name="Acme",
        client_email="billing@example.com",
        issue_date=date(2026, 10, 31),
        due_date=date(2026, 11, 30),
        line_items=[LineItem(product="Retainer", description="Monthly fee.", unit_price=Decimal("2000"))],
    )
    issued = format_invoice_issued_beancount(inv, "acme")
    assert '2026-10-31 * "Acme" "Invoice 1001"' in issued
    assert "Assets:AccountsReceivable:Acme" in issued
    assert "Income:Consulting:Acme" in issued

    paid = format_invoice_paid_beancount("1001", "acme", Decimal("2000.00"), date(2026, 10, 25))
    assert '2026-10-25 * "acme" "Payment for Invoice 1001"' in paid
    assert "Assets:Bank:Checking  2,000.00 USD" in paid
    assert "Income:Consulting:Acme  -2,000.00 USD" in paid
    assert "AccountsReceivable" not in paid


def test_process_due_invoices_dry_run(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    write_example_client(tmp_path)
    manager = DefaultInvoiceManager(
        clients_root=tmp_path,
        journal_path=tmp_path / "invoices.beancount",
        activity_log_path=tmp_path / "activity.log",
    )
    manager.create_invoice(
        "acme",
        invoice_id="1062",
        period="2026-10",
        issue_date=date(2026, 10, 26),
        due_date=date(2026, 11, 1),
    )
    results = manager.process_due_invoices(target_date=date(2026, 12, 31), dry_run=True)
    assert len(results) == 1
    entry, msg = results[0]
    assert entry.invoice_id == "1062"
    assert msg == "dry-run"


def test_cli_invoice_report_and_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_example_client(tmp_path)
    patch_clients_root(monkeypatch, tmp_path)
    manager = DefaultInvoiceManager(
        clients_root=tmp_path,
        journal_path=tmp_path / "invoices.beancount",
        activity_log_path=tmp_path / "activity.log",
    )
    manager.create_invoice(
        "acme",
        invoice_id="1001",
        period="2026-10",
        issue_date=date(2026, 10, 26),
        due_date=date(2026, 11, 1),
    )

    runner = CliRunner()
    res_report = runner.invoke(invoice, ["report"])
    assert res_report.exit_code == 0
    assert "Invoice Financial Summary" in res_report.output
    assert "Pending (Unbilled)" in res_report.output
    assert "1001" in res_report.output

    res_process = runner.invoke(invoice, ["process-due", "--dry-run"])
    assert res_process.exit_code == 0
    assert "Would dispatch" in res_process.output or "No pending invoices" in res_process.output

    res_journal = runner.invoke(invoice, ["journal", "acme", "1001"])
    assert res_journal.exit_code == 0
    assert "Checking" in res_journal.output
    assert "Income:Consulting:Acme" in res_journal.output
    assert "AccountsReceivable" not in res_journal.output
