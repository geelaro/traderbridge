"""Tests for utils/logging.py JsonFormatter."""

import json
import logging
from io import StringIO
from utils.logging import JsonFormatter


class TestJsonFormatter:
    def test_basic_format(self):
        fmt = JsonFormatter()
        record = logging.LogRecord(
            "test", logging.INFO, "path", 10, "hello world", (), None,
        )
        output = fmt.format(record)
        data = json.loads(output)
        assert data["level"] == "INFO"
        assert data["logger"] == "test"
        assert data["message"] == "hello world"
        assert "ts" in data

    def test_extra_fields_merged(self):
        fmt = JsonFormatter()
        record = logging.LogRecord(
            "live", logging.WARNING, "path", 20, "risk event", (), None,
        )
        record.symbol = "AAPL"
        record.event = "circuit_break"
        record.detail = "drawdown 30%"
        output = fmt.format(record)
        data = json.loads(output)
        assert data["symbol"] == "AAPL"
        assert data["event"] == "circuit_break"
        assert data["detail"] == "drawdown 30%"

    def test_exception_included(self):
        fmt = JsonFormatter()
        try:
            raise ValueError("test error")
        except ValueError:
            import sys
            record = logging.LogRecord(
                "live", logging.ERROR, "path", 30, "failed", (),
                sys.exc_info(),
            )
            output = fmt.format(record)
        data = json.loads(output)
        assert "exception" in data
        assert "test error" in data["exception"]

    def test_empty_extra_ignored(self):
        fmt = JsonFormatter()
        record = logging.LogRecord(
            "live", logging.INFO, "path", 10, "msg", (), None,
        )
        record.symbol = ""
        record.detail = ""
        output = fmt.format(record)
        data = json.loads(output)
        assert "symbol" not in data
        assert "detail" not in data


def test_credentials_scrubbed_from_console_json_and_exception(monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", "private-raw-secret")
    from utils.logging import ConsoleFormatter
    try:
        raise ValueError("https://example.org/bot/v2/hook/private-id?token=private-token")
    except ValueError:
        import sys
        record = logging.LogRecord("test", logging.ERROR, "path", 1,
                                   "private-raw-secret Authorization: Basic private-key account_id=%s", ("private-number",),
                                   sys.exc_info())
    record.detail = {"account_id": 123456, "nested": [{"app_secret": "private-token"}]}
    for formatter in (ConsoleFormatter(), JsonFormatter()):
        output = formatter.format(record)
        assert "private-" not in output and "123456" not in output
        assert "[redacted]" in output


def test_query_not_logged():
    from utils.logging import AccessLogFilter
    record = logging.LogRecord("uvicorn.access", logging.INFO, "path", 1, "%s %s %s %s %d",
                               ("localhost", "GET", "/api/v1/config?unrelated=private-id", "1.1", 200), None)
    assert AccessLogFilter().filter(record)
    assert "private-id" not in record.getMessage()
    assert "/api/v1/config" in record.getMessage()
    record.args = ("localhost", "POST", "/api/v1/accounts/private-id/confirm", "1.1", 200)
    assert AccessLogFilter().filter(record)
    assert "private-id" not in record.getMessage()
    assert "/accounts/[redacted]/confirm" in record.getMessage()
