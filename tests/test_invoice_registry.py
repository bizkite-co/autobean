from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli.invoices import invoice
from src.cli.tui import AutobeanApp
from tests.example_client import patch_clients_root, write_example_client
from src.invoice.client_store import TomlClientDirectory
from src.invoice.clients import AddedWorkItem, WorkDisposition, add_added_work
from src.invoice.registry import (
    USV_DELIMITER,
    InvoiceRegistryEntry,
    create_new_invoice,
    ensure_datapackage,
    get_client_invoices,
    get_next_invoice_id,
    read_registry,
    record_invoice_in_registry,
    write_registry,
)
from src.invoice.service import DefaultInvoiceManager, InvoiceManager


def test_usv_row_serialization() -> None:
    entry = InvoiceRegistryEntry(
        invoice_id="1062",
        period="2026-10",
        issue_date=date(2026, 10, 23),
        due_date=date(2026, 11, 22),
        amount=Decimal("2258.55"),
        status="pending",
        file_path="pending/2026-10.toml",
    )
    row = entry.to_usv_row()
    assert USV_DELIMITER in row
    parts = row.split(USV_DELIMITER)
    assert parts == [
        "1062",
        "2026-10",
        "2026-10-23",
        "2026-11-22",
        "2258.55",
        "pending",
        "pending/2026-10.toml",
    ]

    restored = InvoiceRegistryEntry.from_usv_row(row)
    assert restored == entry


def test_registry_file_round_trip(tmp_path: Path) -> None:
    usv_path = tmp_path / "invoices.usv"
    entries = [
        InvoiceRegistryEntry(
            invoice_id="1061",
            period="2026-09",
            issue_date=date(2026, 9, 30),
            due_date=date(2026, 10, 29),
            amount=Decimal("2000.00"),
            status="paid",
            file_path="paid/2026/1061.toml",
        ),
        InvoiceRegistryEntry(
            invoice_id="1062",
            period="2026-10",
            issue_date=date(2026, 10, 23),
            due_date=date(2026, 11, 22),
            amount=Decimal("2258.55"),
            status="pending",
            file_path="pending/2026-10.toml",
        ),
    ]
    write_registry(usv_path, entries)
    loaded = read_registry(usv_path)
    assert len(loaded) == 2
    assert loaded[0].invoice_id == "1061"
    assert loaded[0].status == "paid"
    assert loaded[1].invoice_id == "1062"
    assert loaded[1].status == "pending"


def test_registry_is_sorted_by_invoice_id(tmp_path: Path) -> None:
    usv_path = tmp_path / "invoices.usv"
    entries = [
        InvoiceRegistryEntry(
            invoice_id="1064",
            period="2026-12",
            issue_date=date(2026, 12, 15),
            due_date=date(2027, 1, 1),
            amount=Decimal("100.00"),
            status="sent",
            file_path="sent/2026/1064/1064.toml",
        ),
        InvoiceRegistryEntry(
            invoice_id="1008",
            period="2023-06",
            issue_date=date(2023, 6, 1),
            due_date=date(2023, 6, 1),
            amount=Decimal("50.00"),
            status="issued",
            file_path="issued/2023/1008/1008.toml",
        ),
        InvoiceRegistryEntry(
            invoice_id="1061",
            period="2026-09",
            issue_date=date(2026, 9, 30),
            due_date=date(2026, 10, 29),
            amount=Decimal("2000.00"),
            status="paid",
            file_path="paid/2026/1061/1061.toml",
        ),
    ]
    write_registry(usv_path, entries)
    assert [entry.invoice_id for entry in read_registry(usv_path)] == ["1008", "1061", "1064"]


def test_ensure_datapackage(tmp_path: Path) -> None:
    dp = ensure_datapackage(tmp_path, name="test-client-invoices")
    assert dp.is_file()
    text = dp.read_text(encoding="utf-8")
    assert '"name": "test-client-invoices"' in text
    assert '"delimiter": "\\u001f"' in text
    assert '"invoices.usv"' in text


def test_registry_amount_follows_the_invoice_file(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    invoices = client_dir / "invoices"
    sent = invoices / "sent" / "2026"
    sent.mkdir(parents=True)
    write_example_client(tmp_path)
    (sent / "2001.toml").write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "2001"',
                "date = 2026-11-10",
                "due_date = 2026-12-01",
                'period = "2026-11"',
                "",
                "[[added]]",
                'id = "extra"',
                'title = "Extra"',
                'disposition = "additional"',
                'hours = "2"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    write_registry(
        invoices / "invoices.usv",
        [
            InvoiceRegistryEntry(
                invoice_id="2001",
                period="2026-11",
                issue_date=date(2026, 11, 15),
                due_date=date(2026, 12, 1),
                amount=Decimal("2000.00"),
                status="sent",
                file_path="sent/2026/2001.toml",
            )
        ],
    )

    entries = get_client_invoices("acme", tmp_path)
    assert entries[0].amount == Decimal("2300.00")
    assert read_registry(invoices / "invoices.usv")[0].amount == Decimal("2300.00")


def test_registry_reads_a_paid_invoice(tmp_path: Path) -> None:
    write_example_client(tmp_path)
    paid = tmp_path / "acme" / "invoices" / "paid" / "2026" / "1001"
    paid.mkdir(parents=True)
    (paid / "1001.toml").write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "1001"',
                "date = 2026-10-31",
                "due_date = 2026-11-30",
                'period = "2026-10"',
                "",
            ]
        ),
        encoding="utf-8",
    )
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

    entries = get_client_invoices("acme", tmp_path)
    assert [entry.invoice_id for entry in entries] == ["1001"]
    assert entries[0].status == "paid"
    assert entries[0].file_path == "paid/2026/1001/1001.toml"


def test_get_next_invoice_id(tmp_path: Path) -> None:
    write_example_client(tmp_path)
    pending = tmp_path / "acme" / "invoices" / "pending"
    pending.mkdir(parents=True)
    (pending / "2026-10.toml").write_text('[invoice]\nid = "2001"\n', encoding="utf-8")
    assert get_next_invoice_id(tmp_path) == "2002"


def test_create_new_invoice_command(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    write_example_client(tmp_path)

    path, entry = create_new_invoice(
        "acme",
        period="2026-11",
        issue_date=date(2026, 11, 1),
        due_date=date(2026, 12, 1),
        clients_root=tmp_path,
    )
    assert path.is_file()
    assert path.name == "2026-11.toml"
    assert entry.period == "2026-11"
    assert entry.status == "pending"

    loaded_entries = get_client_invoices("acme", clients_root=tmp_path)
    assert len(loaded_entries) == 1
    assert loaded_entries[0].period == "2026-11"

    with pytest.raises(FileExistsError):
        create_new_invoice("acme", period="2026-11", clients_root=tmp_path)


def test_invoice_manager_transitions_and_pdf_archiving(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    write_example_client(tmp_path)

    journal = tmp_path / "invoices.beancount"
    real_journal = Path("ledger/invoices.beancount")
    real_before = real_journal.read_text(encoding="utf-8") if real_journal.is_file() else ""
    manager = DefaultInvoiceManager(
        clients_root=tmp_path,
        journal_path=journal,
        activity_log_path=tmp_path / "activity.log",
    )
    assert isinstance(manager, InvoiceManager)

    # 1. Create pending invoice
    p_path, entry = manager.create_invoice(
        "acme",
        period="2026-11",
        invoice_id="2001",
        issue_date=date(2026, 11, 1),
        due_date=date(2026, 12, 1),
    )
    assert p_path.is_file()
    assert entry.status == "pending"
    (p_path.parent / "2026-11-supplement.toml").write_text(
        'invoice_id = "2001"\ninvoice_file = "2026-11.toml"\n',
        encoding="utf-8",
    )
    (p_path.parent / "2026-11-scope-comparison.md").write_text("scope\n", encoding="utf-8")

    # 2. Mark sent with PDF bytes
    mock_pdf = b"%PDF-1.4 mock invoice binary"
    sent_toml = manager.mark_sent("acme", "2001", pdf_bytes=mock_pdf)
    assert sent_toml.is_file()
    assert "sent/2026/2001/2001.toml" in str(sent_toml)
    assert not p_path.exists()
    sent_pdf = sent_toml.with_suffix(".pdf")
    assert sent_pdf.is_file()
    assert sent_pdf.read_bytes() == mock_pdf
    supplement = (sent_toml.parent / "2026-11-supplement.toml").read_text(encoding="utf-8")
    assert supplement.count('invoice_file = "2001.toml"') == 1
    assert (sent_toml.parent / "2026-11-scope-comparison.md").is_file()
    assert not (p_path.parent / "2026-11-supplement.toml").exists()

    entries = manager.list_invoices("acme")
    assert entries[0].status == "sent"
    assert "sent/2026/2001/2001.toml" in entries[0].file_path

    # 3. Mark paid (moving both TOML and PDF)
    paid_toml = manager.mark_paid("acme", "2001")
    assert paid_toml.is_file()
    assert "paid/2026/2001/2001.toml" in str(paid_toml)
    assert not sent_toml.exists()
    assert not sent_pdf.exists()

    paid_pdf = paid_toml.with_suffix(".pdf")
    assert paid_pdf.is_file()
    assert paid_pdf.read_bytes() == mock_pdf
    assert (paid_toml.parent / "2026-11-supplement.toml").is_file()
    assert (paid_toml.parent / "2026-11-scope-comparison.md").is_file()

    entries_after = manager.list_invoices("acme")
    assert entries_after[0].status == "paid"
    assert "paid/2026/2001/2001.toml" in entries_after[0].file_path
    assert 'Payment for Invoice 2001' in journal.read_text(encoding="utf-8")
    real_after = real_journal.read_text(encoding="utf-8") if real_journal.is_file() else ""
    assert real_after == real_before
    assert "Invoice 2001" not in real_after


def test_cli_invoice_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_example_client(tmp_path)
    patch_clients_root(monkeypatch, tmp_path)
    manager = DefaultInvoiceManager(clients_root=tmp_path)
    manager.create_invoice(
        "acme",
        period="2026-10",
        invoice_id="1001",
        issue_date=date(2026, 10, 31),
        due_date=date(2026, 11, 30),
    )
    manager.mark_sent("acme", "1001", pdf_bytes=b"%PDF-1.4 mock")

    runner = CliRunner()
    result = runner.invoke(invoice, ["list"])
    assert result.exit_code == 0
    assert "1001" in result.output
    assert "sent" in result.output


def test_tui_app_instantiation() -> None:
    app = AutobeanApp()
    assert app.TITLE == "autobean"
    assert isinstance(app.invoice_manager, InvoiceManager)


def test_create_new_invoice_auto_advances_period_and_sets_service_period(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    write_example_client(tmp_path)

    # First invoice: 2026-10
    create_new_invoice("acme", period="2026-10", clients_root=tmp_path)

    # Next invoice without period: should advance automatically to 2026-11
    path2, entry2 = create_new_invoice("acme", clients_root=tmp_path)
    assert entry2.period == "2026-11"
    assert entry2.issue_date == date(2026, 11, 15)
    assert entry2.due_date == date(2026, 12, 1)
    content = path2.read_text(encoding="utf-8")
    assert "date = 2026-11-15" in content
    assert "due_date = 2026-12-01" in content
    assert 'service_period = "November 2026"' in content
    assert 'service_start = 2026-11-01' in content
    assert 'service_end = 2026-11-30' in content
    assert 'payment_terms = "Due on date specified"' in content


def test_add_added_work_and_saving_to_pending(tmp_path: Path) -> None:
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    write_example_client(tmp_path)

    create_new_invoice("acme", period="2026-11", clients_root=tmp_path)
    directory = TomlClientDirectory(tmp_path)
    record = directory.load("acme")

    item = AddedWorkItem(
        id="botnet-mitigation",
        title="Mitigate and resolve minor botnet incident",
        disposition=WorkDisposition.retainer,
    )
    updated = add_added_work(record, item)
    assert len(updated.added) == 1
    assert updated.added[0].id == "botnet-mitigation"

    with pytest.raises(ValueError, match="already exists"):
        add_added_work(updated, item)

    saved_path = directory.save(updated)
    assert (tmp_path / "acme" / "invoices" / "pending" / "2026-11.toml").is_file()
    saved_content = (tmp_path / "acme" / "invoices" / "pending" / "2026-11.toml").read_text(encoding="utf-8")
    assert 'id = "botnet-mitigation"' in saved_content
    assert 'title = "Mitigate and resolve minor botnet incident"' in saved_content
    assert 'disposition = "retainer"' in saved_content

    # Verify reloaded
    reloaded = directory.load("acme")
    assert any(w.id == "botnet-mitigation" for w in reloaded.added)

