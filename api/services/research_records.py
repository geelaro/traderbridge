"""Timestamp and database error conventions for point-in-time research."""
import sqlite3

from fastapi import HTTPException

from api.schemas.briefings import SGT


def timestamp(value):
    return value.astimezone(SGT).isoformat(timespec="microseconds")


def query(fn, *args):
    try:
        return fn(*args)
    except sqlite3.Error as exc:
        raise HTTPException(409, "研究证据库不可用，请检查本地数据库权限") from exc
