from datetime import date
from decimal import Decimal
from pathlib import Path

from src.invoice.registry import InvoiceRegistryEntry, read_registry, write_registry
from src.reconcile.issued import BankCredit, IssuedInvoice, coverable_invoices, settle_issued_invoices


def _invoice(invoice_id: str, issued: date, amount: str, client: str = "acme") -> IssuedInvoice:
    return IssuedInvoice(client, invoice_id, issued, Decimal(amount))


def _credit(source_id: str, posted: date, amount: str, hint: str = "") -> BankCredit:
    return BankCredit(source_id, posted, Decimal(amount), hint)


def test_one_deposit_covers_one_invoice() -> None:
    covered = coverable_invoices(
        [_invoice("2001", date(2024, 3, 1), "2000.00")],
        [_credit("dep-1", date(2024, 3, 20), "2000.00")],
    )
    assert [item.invoice_id for item in covered] == ["2001"]


def test_one_deposit_does_not_choose_between_two_invoices() -> None:
    covered = coverable_invoices(
        [
            _invoice("2001", date(2024, 3, 1), "2000.00"),
            _invoice("2002", date(2024, 3, 10), "2000.00"),
        ],
        [_credit("dep-1", date(2024, 3, 20), "2000.00")],
    )
    assert covered == []


def test_two_deposits_cover_both_invoices() -> None:
    covered = coverable_invoices(
        [
            _invoice("2001", date(2024, 3, 1), "2000.00"),
            _invoice("2002", date(2024, 4, 1), "2000.00"),
        ],
        [
            _credit("dep-1", date(2024, 3, 20), "2000.00"),
            _credit("dep-2", date(2024, 4, 18), "2000.00"),
        ],
    )
    assert [item.invoice_id for item in covered] == ["2001", "2002"]


def test_a_named_deposit_stays_with_that_client() -> None:
    covered = coverable_invoices(
        [_invoice("2001", date(2024, 3, 1), "500.00", client="other")],
        [_credit("dep-1", date(2024, 3, 20), "500.00", hint="acme")],
    )
    assert covered == []


def test_settle_moves_the_folder_and_leaves_the_ledger(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    journal = ledger / "chase.beancount"
    journal.write_text(
        "\n".join(
            [
                '2024-03-20 * "Orig Name Intuit" "payment"',
                '  source: "intuit"',
                '  intuit-id: "dep-1"',
                '  qb-category: "Income"',
                "  Assets:Bank:Chase:Checking:X1111  2000.00 USD",
                "  Income:Consulting:Acme  -2000.00 USD",
                "",
                '2024-03-21 * "Online Transfer" "move"',
                '  source: "intuit"',
                '  intuit-id: "dep-transfer"',
                '  qb-category: "Transfer"',
                "  Assets:Bank:Chase:Checking:X1111  2000.00 USD",
                "  Equity:Transfers  -2000.00 USD",
                "",
            ]
        ),
        encoding="utf-8",
    )
    before = journal.read_text(encoding="utf-8")
    invoices = tmp_path / "clients" / "acme" / "invoices"
    folder = invoices / "issued" / "2024" / "2001"
    folder.mkdir(parents=True)
    (folder / "2001.toml").write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "2001"',
                "date = 2024-03-01",
                "due_date = 2024-03-31",
                'period = "2024-03"',
                "",
                "[[line]]",
                'title = "Services"',
                'amount = "2000.00"',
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
                period="2024-03",
                issue_date=date(2024, 3, 1),
                due_date=date(2024, 3, 31),
                amount=Decimal("2000.00"),
                status="issued",
                file_path="issued/2024/2001/2001.toml",
            )
        ],
    )

    settled = settle_issued_invoices(home=tmp_path, clients_root=tmp_path / "clients")

    assert [item.invoice.invoice_id for item in settled] == ["2001"]
    assert (invoices / "paid" / "2024" / "2001" / "2001.toml").is_file()
    assert not (invoices / "issued").exists()
    rows = read_registry(invoices / "invoices.usv")
    assert rows[0].status == "paid"
    assert rows[0].file_path == "paid/2024/2001/2001.toml"
    assert journal.read_text(encoding="utf-8") == before
    again = settle_issued_invoices(home=tmp_path, clients_root=tmp_path / "clients")
    assert again == []
