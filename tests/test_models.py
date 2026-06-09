from decimal import Decimal
from datetime import date

import pytest
from pydantic import ValidationError

from src.models.amount import Amount
from src.models.account import AccountName, VALID_ROOTS
from src.models.transaction import Posting, Transaction


class TestAmount:
    def test_construction(self) -> None:
        a = Amount(number=Decimal("42.50"), currency="USD")
        assert a.number == Decimal("42.50")
        assert a.currency == "USD"

    def test_default_currency(self) -> None:
        a = Amount(number=Decimal("10"))
        assert a.currency == "USD"

    def test_lowercase_currency_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Amount(number=Decimal("10"), currency="usd")

    def test_mixed_case_currency_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Amount(number=Decimal("10"), currency="Usd")

    def test_zero_amount(self) -> None:
        a = Amount(number=Decimal("0"))
        assert a.number == Decimal("0")

    def test_negative_amount(self) -> None:
        a = Amount(number=Decimal("-100.00"))
        assert a.number == Decimal("-100.00")


class TestAccountName:
    def test_from_string_full(self) -> None:
        acct = AccountName.from_string("Assets:Bank:Checking")
        assert acct.root == "Assets"
        assert acct.parts == ("Bank", "Checking")

    def test_from_string_two_parts(self) -> None:
        acct = AccountName.from_string("Expenses:Food")
        assert acct.root == "Expenses"
        assert acct.parts == ("Food",)

    def test_to_string(self) -> None:
        acct = AccountName(root="Income", parts=("Freelance",))
        assert acct.to_string() == "Income:Freelance"

    def test_str(self) -> None:
        acct = AccountName(root="Assets", parts=("Bank", "Checking"))
        assert str(acct) == "Assets:Bank:Checking"

    def test_invalid_root(self) -> None:
        with pytest.raises(ValidationError):
            AccountName.from_string("Invalid:Something")

    def test_single_segment_rejected(self) -> None:
        with pytest.raises(ValueError, match="at least 2 segments"):
            AccountName.from_string("Assets")

    def test_empty_parts_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Account parts cannot be empty"):
            AccountName.from_string("Assets:")

    def test_lowercase_root_in_parts(self) -> None:
        acct = AccountName.from_string("Expenses:Food:takeout")
        assert acct.parts == ("Food", "takeout")

    @pytest.mark.parametrize("root", sorted(VALID_ROOTS))
    def test_all_valid_roots(self, root: str) -> None:
        acct = AccountName.from_string(f"{root}:Test")
        assert acct.root == root


class TestPosting:
    def test_construction(self) -> None:
        posting = Posting(
            account=AccountName.from_string("Expenses:Food:Dining"),
            units=Amount(number=Decimal("50.00")),
        )
        assert posting.account.root == "Expenses"
        assert posting.units.number == Decimal("50.00")
        assert posting.cost is None

    def test_with_cost(self) -> None:
        posting = Posting(
            account=AccountName.from_string("Assets:Investments"),
            units=Amount(number=Decimal("10"), currency="AAPL"),
            cost=Amount(number=Decimal("1500.00")),
        )
        assert posting.cost is not None
        assert posting.cost.number == Decimal("1500.00")

    def test_with_flag(self) -> None:
        posting = Posting(
            account=AccountName.from_string("Expenses:Stuff"),
            units=Amount(number=Decimal("25")),
            flag="*",
        )
        assert posting.flag == "*"

    def test_with_metadata(self) -> None:
        posting = Posting(
            account=AccountName.from_string("Expenses:Stuff"),
            units=Amount(number=Decimal("25")),
            metadata={"source": "manual"},
        )
        assert posting.metadata == {"source": "manual"}


class TestTransaction:
    def test_minimal(self) -> None:
        txn = Transaction(
            date=date(2025, 1, 15),
            narration="Test transaction",
        )
        assert txn.date == date(2025, 1, 15)
        assert txn.narration == "Test transaction"
        assert txn.flag == "*"
        assert txn.postings == []

    def test_with_postings(self) -> None:
        txn = Transaction(
            date=date(2025, 1, 15),
            payee="Amazon",
            narration="Purchase",
            flag="*",
            postings=[
                Posting(
                    account=AccountName.from_string("Expenses:Shopping"),
                    units=Amount(number=Decimal("42.50")),
                ),
                Posting(
                    account=AccountName.from_string("Assets:CreditCards:Chase"),
                    units=Amount(number=Decimal("-42.50")),
                ),
            ],
        )
        assert len(txn.postings) == 2
        assert txn.payee == "Amazon"

    def test_with_metadata(self) -> None:
        txn = Transaction(
            date=date(2025, 1, 15),
            narration="With metadata",
            metadata={"plaid_id": "abc123"},
        )
        assert txn.metadata["plaid_id"] == "abc123"

    def test_with_tags_and_links(self) -> None:
        txn = Transaction(
            date=date(2025, 1, 15),
            narration="Tagged",
            tags=frozenset({"tag1"}),
            links=frozenset({"link1"}),
        )
        assert "tag1" in txn.tags
        assert "link1" in txn.links

    def test_missing_date_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Transaction()  # type: ignore[call-arg]

    def test_empty_narration_allowed(self) -> None:
        txn = Transaction(date=date(2025, 1, 15), narration="")
        assert txn.narration == ""
