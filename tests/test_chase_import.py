from datetime import date
from decimal import Decimal
from pathlib import Path

from src.importers.chase import import_chase_csv, unseen_checking_rows
from src.models.account import AccountName
from src.models.amount import Amount
from src.models.transaction import Posting, Transaction


def _row(posted: date, amount: str, payee: str) -> Transaction:
    return Transaction(
        date=posted,
        payee=payee,
        narration=payee,
        postings=[
            Posting(
                account=AccountName(root="Assets", parts=("Bank", "Checking")),
                units=Amount(number=Decimal(amount), currency="USD"),
            )
        ],
        metadata={"source": "chase", "type": "ach_credit"},
    )


def test_unique_date_and_amount_counts_as_already_imported() -> None:
    incoming = [_row(date(2026, 1, 2), "2000.00", "ORIG CO NAME HIGGINBOTHAM INS")]
    existing = [(date(2026, 1, 2), 200000, "higginbotham ins vendor pmt")]
    assert unseen_checking_rows(incoming, existing) == []


def test_a_different_amount_on_that_day_is_kept() -> None:
    incoming = [_row(date(2026, 1, 2), "2271.49", "ORIG CO NAME EXAMPLE")]
    existing = [(date(2026, 1, 2), 200000, "higginbotham ins vendor pmt")]
    kept = unseen_checking_rows(incoming, existing)
    assert len(kept) == 1
    assert kept[0].metadata["chase-id"]


def test_import_writes_once(tmp_path: Path) -> None:
    source = tmp_path / "Chase1111_Activity.csv"
    source.write_text(
        "\n".join(
            [
                "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #",
                "CREDIT,01/02/2026,ORIG CO NAME EXAMPLE,2000.00,ACH_CREDIT,2000.00,",
                "DEBIT,01/03/2026,COFFEE,-4.00,DEBIT_CARD,1996.00,",
                "",
            ]
        ),
        encoding="utf-8",
    )
    ledger = tmp_path / "ledger"
    (ledger / "prior.beancount").parent.mkdir()
    (ledger / "prior.beancount").write_text(
        "\n".join(
            [
                '2026-01-03 * "COFFEE SHOP" "card"',
                "  Assets:Bank:Checking  -4.00 USD",
                "",
            ]
        ),
        encoding="utf-8",
    )
    first = import_chase_csv(source, ledger, account_mask="1111")
    second = import_chase_csv(source, ledger, account_mask="1111")
    assert first.read == 2
    assert first.written == 1
    assert first.already_imported == 1
    assert second.written == 0
    text = (ledger / "chase" / "checking.beancount").read_text(encoding="utf-8")
    assert "2000.00 USD" in text
    assert text.count("COFFEE") == 0
