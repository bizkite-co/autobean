from datetime import date
from decimal import Decimal
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


class TestParseChaseChecking:
    def test_parses_transactions(self) -> None:
        from src.importers.chase import parse_chase_csv

        transactions = parse_chase_csv(str(FIXTURES / "chase_checking.csv"))

        assert len(transactions) == 4

        # Debit — outflow
        assert transactions[0].date == date(2025, 1, 15)
        assert transactions[0].payee == "AMAZON MKTP US"
        assert transactions[0].postings[0].units.number == Decimal("-42.50")
        assert transactions[0].postings[0].account.to_string() == "Assets:Bank:Checking"

        # Credit — inflow
        assert transactions[1].date == date(2025, 1, 16)
        assert transactions[1].payee == "DIRECT DEPOSIT"
        assert transactions[1].postings[0].units.number == Decimal("1500.00")

        # Debit
        assert transactions[2].postings[0].units.number == Decimal("-23.45")

        # Check — also outflow
        assert transactions[3].postings[0].units.number == Decimal("-500.00")

    def test_short_format(self) -> None:
        from src.importers.chase import parse_chase_csv

        transactions = parse_chase_csv(str(FIXTURES / "chase_checking_signed.csv"))

        assert len(transactions) == 3
        assert transactions[0].postings[0].units.number == Decimal("-42.50")
        assert transactions[1].postings[0].units.number == Decimal("1500.00")

    def test_metadata(self) -> None:
        from src.importers.chase import parse_chase_csv

        transactions = parse_chase_csv(str(FIXTURES / "chase_checking.csv"))

        assert transactions[0].metadata["source"] == "chase"
        assert transactions[0].metadata["type"] == "debit"


class TestParseChaseCredit:
    def test_parses_transactions(self) -> None:
        from src.importers.chase import parse_chase_csv

        transactions = parse_chase_csv(str(FIXTURES / "chase_credit.csv"))

        assert len(transactions) == 3

        # Sale — outflow
        assert transactions[0].date == date(2025, 1, 15)
        assert transactions[0].payee == "AMAZON MKTP US"
        assert transactions[0].postings[0].units.number == Decimal("-42.50")
        assert transactions[0].postings[0].account.to_string() == "Assets:CreditCards:Chase"

        # Payment — inflow
        assert transactions[2].payee == "PAYMENT THANK YOU"
        assert transactions[2].postings[0].units.number == Decimal("500.00")

    def test_metadata(self) -> None:
        from src.importers.chase import parse_chase_csv

        transactions = parse_chase_csv(str(FIXTURES / "chase_credit.csv"))

        assert transactions[0].metadata["source"] == "chase"
        assert transactions[0].metadata["category"] == "MERCHANDISE"
        assert transactions[0].metadata["type"] == "sale"


class TestParseAmex:
    def test_standard_format(self) -> None:
        from src.importers.amex import parse_amex_csv

        transactions = parse_amex_csv(str(FIXTURES / "amex_standard.csv"))

        assert len(transactions) == 3

        # Charge — outflow (positive in CSV = charge, we flip to negative)
        assert transactions[0].date == date(2025, 1, 15)
        assert transactions[0].payee == "AMAZON MKTP US"
        assert transactions[0].postings[0].units.number == Decimal("-42.50")
        assert transactions[0].postings[0].account.to_string() == "Assets:CreditCards:Amex"

        # Payment — inflow (negative in CSV = payment, we flip to positive)
        assert transactions[2].payee == "PAYMENT - THANK YOU"
        assert transactions[2].postings[0].units.number == Decimal("500.00")

    def test_metadata(self) -> None:
        from src.importers.amex import parse_amex_csv

        transactions = parse_amex_csv(str(FIXTURES / "amex_standard.csv"))

        assert transactions[0].metadata["source"] == "amex"


class TestUnrecognizedFormat:
    def test_chase_raises(self) -> None:
        import pytest

        from src.importers.chase import parse_chase_csv

        with pytest.raises(ValueError, match="unrecognized Chase CSV format"):
            parse_chase_csv(str(FIXTURES / "sample.csv"))

    def test_amex_raises(self) -> None:
        import pytest

        from src.importers.amex import parse_amex_csv

        with pytest.raises(ValueError, match="unrecognized Amex CSV format"):
            parse_amex_csv(str(FIXTURES / "sample.csv"))
