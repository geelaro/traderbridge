"""Unified logging — console (human-readable), file (structured JSON).

Usage:
    from utils.logging import get_logger
    logger = get_logger(__name__)
    logger.info("message")
    logger.warning("something", extra={"symbol": "AAPL"})

Named loggers ("live", "daily") → logs/{name}.log + console, isolated.
All other loggers → logs/traderbridge.log (JSON) + console (text).
"""

import json
import logging
import re
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

CONSOLE_FORMAT = (
    "%(asctime)s  %(levelname)-7s  %(name)-18s  %(message)s"
)
FILE_FORMAT = (
    "%(asctime)s  %(levelname)-7s  %(name)-18s  %(message)s"
)


# Mask structured fields and common HTTP credential forms before serialization.
_SENSITIVE = re.compile(
    r"(?i)\b(?:authorization|(?:[a-z]+_)*(?:password|token|secret|webhook|api_key|"
    r"account(?:_?id|_?no|_?number)?|acc_id|chat_id))\b"
)
_FIELD = re.compile(
    r"""(?ix)(\b(?:authorization|(?:[a-z]+_)*(?:password|token|secret|webhook|api_key|
    account(?:_?id|_?no|_?number)?|acc_id|chat_id))\b["']?\s*[:=]\s*)
    (?:"[^"]*"|'[^']*'|(?:(?:basic|bearer)\s+)?[^\s&,;}]+)"""
)
_WEBHOOK = re.compile(r"(?i)(/bot/v2/hook/)[^\s/?&#]+")
_USERINFO = re.compile(r"(?i)(https?://)[^/\s@]+@")


def redact(value):
    if isinstance(value, dict):
        return {k: "[redacted]" if _SENSITIVE.fullmatch(str(k)) else redact(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if not isinstance(value, str):
        return value
    for key in ("TRADERBRIDGE_OWNER_PASSWORD", "TRADERBRIDGE_READER_PASSWORD",
                "FEISHU_APP_SECRET", "FEISHU_WEBHOOK", "FEISHU_CHAT_ID"):
        secret = os.getenv(key)
        if secret and len(secret) >= 8:
            value = value.replace(secret, "[redacted]")
    value = _FIELD.sub(r"\1[redacted]", value)
    value = _WEBHOOK.sub(r"\1[redacted]", value)
    return _USERINFO.sub(r"\1[redacted]@", value)


class ConsoleFormatter(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))


class AccessLogFilter(logging.Filter):
    """Uvicorn logs request targets including query strings by default."""

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, target, protocol, status = record.args
            path = str(target).partition("?")[0]
            path = re.sub(r"^/api/v1/accounts/[^/]+", "/api/v1/accounts/[redacted]", path)
            record.args = (client, method, path, protocol, status)
        return True


class JsonFormatter(logging.Formatter):
    """JSON-line formatter for ingest by Loki / ELK / Datadog.

    Emits one JSON object per line with standard ECS-like fields.
    Extra fields passed via ``logger.info("msg", extra={"symbol": "AAPL"})``
    are merged into the JSON object.
    """

    def format(self, record: logging.LogRecord) -> str:
        obj = {
            "ts": f"{self.formatTime(record, '%Y-%m-%dT%H:%M:%S')}.{int(record.msecs):03d}000Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Merge extra fields (symbol, event, duration_ms, …)
        for key in ("symbol", "event", "detail", "value", "duration_ms"):
            val = getattr(record, key, None)
            if val is not None and val != "":
                obj[key] = val
        if record.exc_info and record.exc_info[1]:
            obj["exception"] = str(record.exc_info[1])
        return json.dumps(redact(obj), ensure_ascii=False, default=str)


class _WindowsRotatingHandler(RotatingFileHandler):
    """Release idle file handles and defer rotation while a peer denies renames."""

    _retry_at = 0.0

    def emit(self, record):
        # Windows append and rename can race. Serialize the full check/write/close
        # sequence, including records below the rotation threshold.
        if os.name != "nt":
            return self._emit_closed(record)
        import msvcrt
        try:
            with open(self.baseFilename + ".rotate.lock", "a+b") as lock:
                for _ in range(50):
                    try:
                        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except PermissionError:
                        time.sleep(0.002)
                else:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                self._emit_closed(record)
        except OSError:
            self.handleError(record)

    def _emit_closed(self, record):
        try:
            super().emit(record)
        finally:
            if self.stream:
                self.stream.close()
                self.stream = None

    def shouldRollover(self, record):
        return time.monotonic() >= self._retry_at and super().shouldRollover(record)

    def doRollover(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.backupCount <= 0:
            return
        path = Path(self.baseFilename)
        try:
            self._archive(path)
            self._retry_at = 0.0
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (32, 33):
                raise
            # FileHandler.emit will reopen the active log in append mode.
            if not self._retry_at:
                print(f"日志 {path.name} 被占用，继续追加并在 60 秒后重试轮转", file=sys.stderr)
            self._retry_at = time.monotonic() + 60

    def _archive(self, path):
        # Reserve the current file before touching older backups. Windows
        # rename never overwrites. Finish an interrupted rotation first.
        pending = Path(self.baseFilename + ".pending")
        if not pending.exists():
            if not path.exists():
                return
            path.rename(pending)
        for index in range(self.backupCount - 1, 0, -1):
            older = Path(f"{path}.{index}")
            if older.exists():
                older.replace(f"{path}.{index + 1}")
        pending.replace(f"{path}.1")


_FileHandler = _WindowsRotatingHandler if os.name == "nt" else RotatingFileHandler

_log_initialized = False

# Stored by setup_logging() for use by _setup_named_logger()
_log_dir = "logs"
_max_bytes = 10 * 1024 * 1024
_backup_count = 3

# Track which named loggers have their own handlers
_named_initialized: set = set()

# Logger names that get their own log file (not routed to shared traderbridge.log)
_NAMED_LOGGERS = {"live", "daily"}


def setup_logging(
    level: str = "INFO",
    log_dir: str = "logs",
    max_bytes: int = 10 * 1024 * 1024,  # 10 MB
    backup_count: int = 3,
    config_path: str = "watchlist.toml",
):
    """One-time setup — called at process start.

    Sets up root logger with console + shared file (for modules not
    covered by a named logger).  Named loggers ("live", "daily") are
    set up lazily by get_logger().

    If *config_path* exists, reads [log] section from TOML config.
    """
    global _log_initialized, _log_dir, _max_bytes, _backup_count
    if _log_initialized:
        return
    _log_initialized = True

    # Try reading from config file
    try:
        from utils.env import load_toml
        cfg = load_toml(config_path)
        log_cfg = cfg.get("log", {})
        level = log_cfg.get("level", level)
        log_dir = log_cfg.get("file_dir", log_dir)
        max_bytes = log_cfg.get("max_bytes", max_bytes)
        backup_count = log_cfg.get("backup_count", backup_count)
    except Exception:
        pass

    log_dir = os.getenv("TRADERBRIDGE_LOG_DIR") or log_dir
    _log_dir = log_dir
    _max_bytes = max_bytes
    _backup_count = backup_count

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Console — everything
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG)
    console.setFormatter(ConsoleFormatter(CONSOLE_FORMAT, datefmt="%H:%M:%S"))
    root.addHandler(console)

    # Shared file — captures all loggers that don't have their own file
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    shared_file = _FileHandler(
        log_path / "traderbridge.log",
        maxBytes=max_bytes,
        backupCount=backup_count,
        delay=True,
        encoding="utf-8",
    )
    shared_file.setLevel(logging.DEBUG)
    shared_file.setFormatter(JsonFormatter())
    root.addHandler(shared_file)

    # Suppress noisy libraries
    for lib in ["matplotlib", "urllib3", "PIL"]:
        logging.getLogger(lib).setLevel(logging.WARNING)


def _setup_named_logger(logger: logging.Logger, name: str):
    """Give *logger* its own file handler; stop propagation so its
    messages don't land in the shared traderbridge.log or root console.

    Named loggers only write to file, not console — use print() for
    interactive terminal output."""

    log_path = Path(_log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    file_handler = _FileHandler(
        log_path / f"{name}.log",
        maxBytes=_max_bytes,
        backupCount=_backup_count,
        delay=True,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JsonFormatter())
    logger.addHandler(file_handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    # Route sub-module logs to the same file, suppress console noise
    if name == "live":
        for lib in ["futu"]:
            lib_logger = logging.getLogger(lib)
            lib_logger.setLevel(logging.INFO)
            lib_logger.addHandler(file_handler)
            lib_logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    logger = logging.getLogger(name)
    if name in _NAMED_LOGGERS and name not in _named_initialized:
        _setup_named_logger(logger, name)
        _named_initialized.add(name)
    return logger
