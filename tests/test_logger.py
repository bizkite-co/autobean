"""Tests for structured JSON logging."""

import json
import logging
from unittest.mock import MagicMock

from src.logger import JsonFormatter, get_logger


def test_json_formatter_formats_record() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="test message",
        args=(),
        exc_info=None,
    )
    output = formatter.format(record)
    parsed = json.loads(output)

    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "test.logger"
    assert parsed["message"] == "test message"
    assert "timestamp" in parsed
    assert "error_type" not in parsed


def test_json_formatter_formats_exception() -> None:
    formatter = JsonFormatter()
    try:
        raise ValueError("Invalid configuration provided")
    except ValueError:
        import sys
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="test.logger",
        level=logging.ERROR,
        pathname=__file__,
        lineno=25,
        msg="Execution failed",
        args=(),
        exc_info=exc_info,
    )
    output = formatter.format(record)
    parsed = json.loads(output)

    assert parsed["level"] == "ERROR"
    assert parsed["error_type"] == "ValueError"
    assert parsed["error_message"] == "Invalid configuration provided"
    assert "ValueError: Invalid configuration provided" in parsed["stack_trace"]


def test_json_formatter_includes_extra_fields() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=45,
        msg="Order placed",
        args=(),
        exc_info=None,
    )
    record.__dict__["order_id"] = "ord_999"
    record.__dict__["total_amount"] = 150.25
    record.__dict__["unserializable"] = MagicMock()

    output = formatter.format(record)
    parsed = json.loads(output)

    assert parsed["order_id"] == "ord_999"
    assert parsed["total_amount"] == 150.25
    assert "<MagicMock" in parsed["unserializable"]


def test_get_logger_configures_stream_handler(monkeypatch: object) -> None:
    logger = get_logger("custom.module")
    assert logger.name == "custom.module"
    assert len(logger.handlers) == 1
    assert isinstance(logger.handlers[0].formatter, JsonFormatter)
