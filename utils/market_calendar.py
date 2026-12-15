"""Shared closing dates for US market reports and archives."""

from datetime import date, datetime

import exchange_calendars as xcals


def latest_close(now: datetime) -> date:
    """The NYSE calendar includes holidays, early closes and DST changes."""
    closes = xcals.get_calendar("XNYS").schedule["close"]
    return closes.loc[closes <= now].index[-1].date()
