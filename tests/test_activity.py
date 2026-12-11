"""Daily activity log. Files stay until someone removes them by hand."""

import json
import logging
from datetime import date

from src.activity import LOGGER_NAME, activity_path, read_activity, record


def _home(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    logger = logging.getLogger(LOGGER_NAME)
    logger.handlers.clear()


def test_events_land_in_a_year_month_day_file(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    monkeypatch.setattr("src.activity._local_today", lambda: date(2026, 12, 10))

    record("Synced Chase", event="plaid.sync.item", institution="Chase", new_count=2)

    path = tmp_path / "logs" / "2026" / "12" / "2026-12-10.jsonl"
    assert activity_path() == path
    row = json.loads(path.read_text(encoding="utf-8"))
    assert row["message"] == "Synced Chase"
    assert row["event"] == "plaid.sync.item"
    assert row["institution"] == "Chase"
    assert row["new_count"] == 2
    assert row["level"] == "INFO"
    assert read_activity() == [row]


def test_a_new_day_does_not_remove_the_previous_file(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    kept = activity_path(date(2026, 11, 30))
    kept.parent.mkdir(parents=True)
    kept.write_text('{"message":"kept"}\n', encoding="utf-8")

    days = iter((date(2026, 12, 9), date(2026, 12, 10)))
    monkeypatch.setattr("src.activity._local_today", lambda: next(days))
    record("first day")
    record("second day")

    assert kept.read_text(encoding="utf-8") == '{"message":"kept"}\n'
    assert read_activity(date(2026, 12, 9))[0]["message"] == "first day"
    assert read_activity(date(2026, 12, 10))[0]["message"] == "second day"
    assert (tmp_path / "logs" / "2026" / "11" / "2026-11-30.jsonl").is_file()
    assert (tmp_path / "logs" / "2026" / "12" / "2026-12-09.jsonl").is_file()
    assert (tmp_path / "logs" / "2026" / "12" / "2026-12-10.jsonl").is_file()


def test_a_missing_day_is_empty(tmp_path, monkeypatch) -> None:
    _home(monkeypatch, tmp_path)
    assert read_activity(date(2020, 1, 1)) == []
