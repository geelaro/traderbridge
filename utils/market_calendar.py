"""Shared closing dates for US market reports and archives."""

from datetime import date, datetime

import exchange_calendars as xcals


def latest_close(now: datetime) -> date:
    """The NYSE calendar includes holidays, early closes and DST changes."""
    closes = xcals.get_calendar("XNYS").schedule["close"]
    return closes.loc[closes <= now].index[-1].date()


def us_reference_close(day: date) -> str:
    """Last US session on or before a recorded calendar date."""
    return xcals.get_calendar("XNYS").date_to_session(day.isoformat(), direction="previous").date().isoformat()
