import json
import tomllib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema.validators import extend

from src.invoice.client_store import (
    TomlClientDirectory,
    classify_added,
    interview_classification,
    interview_client,
    parse_client_toml,
    render_client_toml,
    review_client,
)
from src.invoice.clients import (
    AddedWorkItem,
    AgreementDirectory,
    ClientDirectory,
    Reimbursement,
    WorkDisposition,
)


class ScriptedAsk:
    def __init__(self, steps: list[tuple[str, object]]) -> None:
        self._steps = list(steps)

    def _pop(self, kind: str) -> object:
        got, value = self._steps.pop(0)
        if got != kind:
            raise AssertionError(f"expected {kind}, script has {got}")
        return value

    def text(self, label: str, default: str = "") -> str:
        value = self._pop("text")
        if value == "" and default:
            return default
        return str(value)

    def choose(self, label: str, options: tuple[str, ...], default: str) -> str:
        value = str(self._pop("choose"))
        if value not in options:
            raise AssertionError(value)
        return value

    def yes(self, label: str, default: bool = False) -> bool:
        return bool(self._pop("yes"))


def _client_schema() -> Draft202012Validator:
    """Validate as Tombi does: a TOML float is not an integer, even when it is whole."""
    schema = json.loads(TomlClientDirectory().root.joinpath("client.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    type_checker = Draft202012Validator.TYPE_CHECKER.redefine(
        "integer",
        lambda _checker, instance: isinstance(instance, int) and not isinstance(instance, bool),
    )
    return extend(Draft202012Validator, type_checker=type_checker)(schema)


def test_higginbotham_matches_the_shared_schema() -> None:
    directory = TomlClientDirectory()
    text = directory.path_for("higginbotham").read_text(encoding="utf-8")
    validator = _client_schema()
    validator.validate(tomllib.loads(text))

    broken = tomllib.loads(text)
    broken["agreement"]["fee"] = 2000.0
    assert list(validator.iter_errors(broken))
    broken["agreement"]["fee"] = "2000"
    broken["company"]["contacts"][0]["invoice_route"] = "bcc"
    assert list(validator.iter_errors(broken))
    assert text.startswith("#:schema ../client.schema.json\n") or text.startswith("#:schema ./client.schema.json\n")


def test_higginbotham_file_round_trips() -> None:
    directory = TomlClientDirectory()
    record = directory.load("higginbotham")
    path = directory.path_for("higginbotham")

    config_record = record.model_copy(update={"added": [], "reimbursements": []})
    assert parse_client_toml(path.read_text(encoding="utf-8")).company == config_record.company
    assert parse_client_toml(path.read_text(encoding="utf-8")).agreement == config_record.agreement
    assert all(
        item.disposition in (None, WorkDisposition.retainer, WorkDisposition.additional, WorkDisposition.discount)
        for item in record.added
    )

    ups = Reimbursement(
        id="cyberpower-cp1500pfclcd",
        title="CyberPower CP1500PFCLCD PFC Sinewave UPS",
        description="Power reliability for Higginbotham Raspberry PI 5 scraper-worker and loaned NUC13 scraper-worker and scheduler.",
        amount=Decimal("239.95"),
        tax=Decimal("18.60"),
        tax_estimated=True,
        shipping=Decimal("0.00"),
    )
    test_record = record.model_copy(update={"reimbursements": [ups]})
    review = review_client(test_record)
    assert any("CyberPower CP1500PFCLCD PFC Sinewave UPS 18.60" in item for item in review)
    assert ups.description == "Power reliability for Higginbotham Raspberry PI 5 scraper-worker and loaned NUC13 scraper-worker and scheduler."
    assert ups.amount == Decimal("239.95")
    assert ups.tax == Decimal("18.60")
    assert ups.tax_estimated is True
    assert ups.shipping == Decimal("0.00")
    assert ups.total == Decimal("258.55")
    assert ups.billed is False
    assert isinstance(directory, ClientDirectory)
    assert isinstance(directory, AgreementDirectory)


def test_manual_send_date_overwrites_the_scheduled_date(tmp_path: Path) -> None:
    directory = TomlClientDirectory(tmp_path)
    client_dir = tmp_path / "higginbotham"
    pending_dir = client_dir / "invoices" / "pending"
    pending_dir.mkdir(parents=True)
    config = TomlClientDirectory().path_for("higginbotham").read_text(encoding="utf-8")
    (client_dir / "config.toml").write_text(config, encoding="utf-8")
    (pending_dir / "2026-11.toml").write_text(
        "\n".join(
            [
                "[invoice]",
                'id = "1063"',
                "date = 2026-11-15",
                "due_date = 2026-12-01",
                'period = "2026-11"',
                "",
                "[[added]]",
                'id = "phase-1"',
                'title = "Security headers"',
                'disposition = "additional"',
                'hours = "7"',
                "",
            ]
        ),
        encoding="utf-8",
    )

    previous = directory.set_issue_date("higginbotham", date(2026, 11, 10))
    loaded = directory.load("higginbotham")

    assert previous == date(2026, 11, 15)
    assert loaded.invoice is not None
    assert loaded.invoice.date == date(2026, 11, 10)
    assert loaded.invoice.due_date == date(2026, 12, 1)
    assert loaded.added[0].hours == Decimal("7")
    assert "date = 2026-11-10" in (pending_dir / "2026-11.toml").read_text(encoding="utf-8")


def test_move_pending_to_sent(tmp_path: Path) -> None:
    directory = TomlClientDirectory(tmp_path)
    client_dir = tmp_path / "higginbotham"
    pending_dir = client_dir / "pending"
    pending_dir.mkdir(parents=True)
    config_path = client_dir / "config.toml"
    config_path.write_text(TomlClientDirectory().path_for("higginbotham").read_text(encoding="utf-8"), encoding="utf-8")
    
    p_file = pending_dir / "2026-10.toml"
    p_file.write_text('[[added]]\nid = "test"\ntitle = "Test work"\n', encoding="utf-8")
    
    loaded = directory.load("higginbotham")
    assert len(loaded.added) == 1
    assert loaded.added[0].title == "Test work"

    moved = directory.move_pending_to_sent("higginbotham", 2026, "invoice-1062.toml")
    assert len(moved) == 1
    assert (client_dir / "2026" / "sent" / "2026-10-invoice-1062.toml").is_file()
    assert not p_file.exists()


def test_money_floats_are_rejected() -> None:
    text = TomlClientDirectory().path_for("higginbotham").read_text(encoding="utf-8")
    text = text.replace('fee = "2000"', "fee = 2000.0")
    with pytest.raises(ValueError, match="quote fee"):
        parse_client_toml(text)


def test_company_id_must_match_the_file_name(tmp_path: Path) -> None:
    directory = TomlClientDirectory(tmp_path)
    record = TomlClientDirectory().load("higginbotham")
    path = tmp_path / "other.toml"
    path.write_text(render_client_toml(record), encoding="utf-8")
    with pytest.raises(ValueError, match="company id"):
        directory.load("other")


def test_classify_keeps_retainer_hours_on_the_file(tmp_path: Path) -> None:
    directory = TomlClientDirectory(tmp_path)
    record = TomlClientDirectory().load("higginbotham")
    record = record.model_copy(
        update={
            "added": [
                AddedWorkItem(id="user-support", title="User maintenance support."),
                AddedWorkItem(id="campaign-prep", title="Prep site readiness plan."),
            ]
        }
    )
    classified = classify_added(record, "user-support", WorkDisposition.retainer, Decimal("4"))
    classified = classify_added(classified, "campaign-prep", WorkDisposition.additional, Decimal("2"))
    directory.save(classified)
    loaded = directory.load("higginbotham")

    user_support = next(item for item in loaded.added if item.id == "user-support")
    campaign_prep = next(item for item in loaded.added if item.id == "campaign-prep")
    assert user_support.disposition == WorkDisposition.retainer
    assert user_support.hours == Decimal("4")
    assert campaign_prep.hours == Decimal("2")
    user_block = directory.path_for("higginbotham").read_text(encoding="utf-8").split('id = "user-support"', 1)[1]
    user_block = user_block.split("[[added]]", 1)[0]
    assert 'hours = "4"' in user_block


def test_interview_writes_a_descriptor(tmp_path: Path) -> None:
    notes: list[str] = []
    ask = ScriptedAsk(
        [
            ("text", "acme"),
            ("text", "Acme Co"),
            ("text", "acme.example"),
            ("text", "ap@acme.example"),
            ("text", "Accounts Payable"),
            ("text", "Billing"),
            ("choose", "to"),
            ("text", ""),
            ("yes", False),
            ("text", ""),
            ("choose", "yearly"),
            ("text", "nope"),
            ("text", "12000"),
            ("text", "40"),
            ("text", "175"),
            ("text", "Support"),
            ("text", ""),
            ("yes", False),
            ("yes", True),
            ("text", "Weekly checks."),
            ("yes", False),
            ("yes", True),
            ("text", "Rush cutover."),
            ("text", ""),
            ("yes", False),
        ]
    )
    record = interview_client(ask, notes.append)
    path = TomlClientDirectory(tmp_path).save(record)

    assert not ask._steps
    assert notes == ["Fee must be a number greater than zero."]
    assert path.name == "acme.toml"
    loaded = parse_client_toml(path.read_text(encoding="utf-8"))
    assert loaded.company.cocli_domain == "acme.example"
    assert loaded.agreement.cadence.value == "yearly"
    assert loaded.agreement.fee == Decimal("12000")
    assert loaded.agreement.regular_work[0].title == "Weekly checks."
    assert loaded.added[0].disposition is None
    assert loaded.added[0].title == "Rush cutover."


def test_interview_classification_can_leave_work_unclassified() -> None:
    record = TomlClientDirectory().load("higginbotham")
    record = record.model_copy(
        update={
            "added": [
                AddedWorkItem(id="work-1", title="Work 1"),
                AddedWorkItem(id="work-2", title="Work 2"),
            ]
        }
    )
    ask = ScriptedAsk(
        [
            ("choose", "unclassified"),
            ("choose", "additional"),
            ("text", "1.5"),
        ]
    )
    updated = interview_classification(record, ask)
    assert updated.added[0].disposition is None
    assert updated.added[1].disposition == WorkDisposition.additional
    assert updated.added[1].hours == Decimal("1.5")
