from datetime import date
from decimal import Decimal
from pathlib import Path

from click.testing import CliRunner

from src.cli.invoices import invoice
from src.invoice.client_store import TomlClientDirectory
from src.invoice.journal import (
    format_invoice_issued_beancount,
    format_invoice_paid_beancount,
)
from src.invoice.mail import client_test_invoice
from src.invoice.reports import generate_invoice_summary
from src.invoice.service import DefaultInvoiceManager


def test_generate_invoice_summary() -> None:
    summary = generate_invoice_summary()
    assert summary.as_of == date.today()
    assert summary.paid_count >= 1
    assert summary.total_paid_ytd >= Decimal("2000.00")
    assert (summary.pending_count + summary.outstanding_count) >= 1
    if summary.pending_count > 0:
        assert summary.total_pending >= Decimal("2000.00")
    if summary.outstanding_count > 0:
        assert summary.total_outstanding >= Decimal("2000.00")


def test_beancount_formatting() -> None:
    inv = client_test_invoice("acme", invoice_id="1062")
    issued = format_invoice_issued_beancount(inv, "acme")
    assert f'{inv.issue_date.isoformat()} * "Acme" "Invoice 1062"' in issued
    assert "Assets:AccountsReceivable:Acme" in issued
    assert "Income:Consulting:Acme" in issued

    paid = format_invoice_paid_beancount("1062", "acme", Decimal("2258.55"), date(2026, 10, 25))
    assert '2026-10-25 * "acme" "Payment for Invoice 1062"' in paid
    assert "Assets:Bank:Checking  2,258.55 USD" in paid
    assert "Income:Consulting:Acme  -2,258.55 USD" in paid
    assert "AccountsReceivable" not in paid


def test_process_due_invoices_dry_run(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    (client_dir / "config.toml").write_text(
        TomlClientDirectory().path_for("acme").read_text(encoding="utf-8").replace("acme", "acme"),
        encoding="utf-8",
    )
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


def test_cli_invoice_report_and_journal() -> None:
    runner = CliRunner()
    res_report = runner.invoke(invoice, ["report"])
    assert res_report.exit_code == 0
    assert "Invoice Financial Summary" in res_report.output
    assert "Pending (Unbilled)" in res_report.output
    assert "1062" in res_report.output

    res_process = runner.invoke(invoice, ["process-due", "--dry-run"])
    assert res_process.exit_code == 0
    assert "Would dispatch" in res_process.output or "No pending invoices" in res_process.output

    res_journal = runner.invoke(invoice, ["journal", "acme", "1062"])
    assert res_journal.exit_code == 0
    assert "Checking" in res_journal.output
    assert "Income:Consulting:Acme" in res_journal.output
    assert "AccountsReceivable" not in res_journal.output
