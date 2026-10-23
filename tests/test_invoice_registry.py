from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli.invoices import invoice
from src.invoice.client_store import TomlClientDirectory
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
            status="sent",
            file_path="sent/2026/1061.toml",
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
    assert loaded[1].invoice_id == "1062"


def test_ensure_datapackage(tmp_path: Path) -> None:
    dp = ensure_datapackage(tmp_path, name="test-client-invoices")
    assert dp.is_file()
    text = dp.read_text(encoding="utf-8")
    assert '"name": "test-client-invoices"' in text
    assert '"delimiter": "\\u001f"' in text
    assert '"invoices.usv"' in text


def test_higginbotham_invoices_registry() -> None:
    entries = get_client_invoices("higginbotham")
    assert len(entries) >= 2
    ids = [e.invoice_id for e in entries]
    assert "1061" in ids
    assert "1062" in ids


def test_get_next_invoice_id() -> None:
    next_id = get_next_invoice_id()
    assert int(next_id) >= 1063


def test_create_new_invoice_command(tmp_path: Path) -> None:
    # Setup mock client directory
    client_dir = tmp_path / "acme"
    client_dir.mkdir(parents=True)
    (client_dir / "config.toml").write_text(
        TomlClientDirectory().path_for("higginbotham").read_text(encoding="utf-8").replace("higginbotham", "acme"),
        encoding="utf-8",
    )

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

    # Verify registry
    loaded_entries = get_client_invoices("acme", clients_root=tmp_path)
    assert len(loaded_entries) == 1
    assert loaded_entries[0].period == "2026-11"

    # Test error on duplicate creation
    with pytest.raises(FileExistsError):
        create_new_invoice("acme", period="2026-11", clients_root=tmp_path)


def test_cli_invoice_list() -> None:
    runner = CliRunner()
    result = runner.invoke(invoice, ["list", "higginbotham"])
    assert result.exit_code == 0
    assert "1061" in result.output
    assert "1062" in result.output
