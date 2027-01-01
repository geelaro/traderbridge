"""Process-local credential lookup and a crash-safe per-target lock."""
from contextlib import closing, contextmanager
import os
import json
from pathlib import Path
import sqlite3


class Rejected(Exception):
    """Safe diagnostic without raw input."""


def read_config(path):
    # The dashboard provides a live reader for encrypted settings.
    return path() if callable(path) else json.loads(path.read_text("utf-8"))


def check(condition, reason):
    if not condition:
        raise Rejected(reason)


def credential(name):
    directory = os.getenv("CREDENTIALS_DIRECTORY")
    if directory:
        secret = Path(directory) / name
        if secret.is_file():
            return secret.read_text("utf-8").rstrip("\r\n")
    return os.environ[name]


@contextmanager
def exclusive(target, suffix=".schedule.lock"):
    lock = target.with_name(target.name + suffix)
    check(target.is_absolute() and not lock.is_symlink(), "invalid_target")
    with closing(sqlite3.connect(lock, timeout=0)) as guard:
        try:
            guard.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc):
                raise Rejected("already_running") from None
            raise
        yield


def may_write(config):
    return config.get("allow_import") is True or config.get("allow_archive") is True
