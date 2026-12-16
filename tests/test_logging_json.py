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


def test_test_logs_are_isolated():
    import os
    from pathlib import Path
    from utils import logging as project_logging

    assert Path(project_logging._log_dir) == Path(os.environ["TRADERBRIDGE_DB"]).parent / "logs"


def test_rotation_retries_without_dropping_lines(tmp_path, monkeypatch, capsys):
    import os
    from pathlib import Path
    from utils.logging import _WindowsRotatingHandler

    path = tmp_path / "shared.log"
    path.write_text("before\n", encoding="utf-8")
    previous = tmp_path / "shared.log.1"
    previous.write_text("older\n", encoding="utf-8")
    handler = _WindowsRotatingHandler(path, maxBytes=8, backupCount=2, delay=True, encoding="utf-8")
    def write(message):
        handler.handle(logging.makeLogRecord({"msg": message}))
        assert handler.stream is None

    def locked(*args):
        exc = PermissionError("sharing violation")
        exc.winerror = 32
        raise exc

    try:
        with path.open("ab"), monkeypatch.context() as patch:
            if os.name != "nt":
                patch.setattr(Path, "rename", locked)
            write("first")
            write("second")
        assert handler._retry_at > 0
        assert path.read_text(encoding="utf-8").splitlines() == ["before", "first", "second"]
        assert previous.read_text(encoding="utf-8").strip() == "older"
        handler._retry_at = 0
        write("after")
        assert previous.read_text(encoding="utf-8").splitlines() == ["before", "first", "second"]
        assert (tmp_path / "shared.log.2").read_text(encoding="utf-8").strip() == "older"
        assert path.read_text(encoding="utf-8").strip() == "after"
        assert not (tmp_path / "shared.log.pending").exists()
        err = capsys.readouterr().err
        assert "Logging error" not in err and err.count("shared.log") == 1
    finally:
        handler.close()


def test_concurrent_windows_rotation(tmp_path):
    import os
    import subprocess
    import sys

    if os.name != "nt":
        import pytest
        pytest.skip("Windows file sharing")
    worker = """
import logging, sys, time
from pathlib import Path
from utils.logging import _WindowsRotatingHandler
root = Path(sys.argv[1])
name = sys.argv[2]
handler = _WindowsRotatingHandler(root / "shared.log", maxBytes=110, backupCount=50,
                                  delay=True, encoding="utf-8")
(root / name).touch()
for _ in range(1000):
    if (root / "a").exists() and (root / "b").exists():
        break
    time.sleep(.005)
for i in range(80):
    handler.handle(logging.makeLogRecord({"msg": f"{name}-event-{i}"}))
    time.sleep(.002)
handler.close()
"""
    jobs = [subprocess.Popen([sys.executable, "-c", worker, str(tmp_path), name],
                             env=dict(os.environ, TRADERBRIDGE_LOG_DIR=str(tmp_path)),
                             stderr=subprocess.PIPE) for name in "ab"]
    for job in jobs:
        err = job.communicate(timeout=30)[1]
        assert job.returncode == 0 and b"Logging error" not in err, err
    lines = [line for path in tmp_path.glob("shared.log*") if path.suffix != ".lock"
             for line in path.read_text(encoding="utf-8").splitlines()]
    assert sorted(lines) == sorted(f"{name}-event-{i}" for name in "ab" for i in range(80))
