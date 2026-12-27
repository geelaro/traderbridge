"""Date-bounded market inputs shared by risk reports and live alerts."""

from datetime import date
import logging

import pandas as pd

from data import realtime

logger = logging.getLogger(__name__)


def daily_window(provider, symbol: str, start: str, end: str) -> pd.DataFrame:
    """Enforce the requested dates even when a provider returns its full cache."""
    try:
        frame = provider.get_daily(symbol, start=start, end=end)
        if frame is not None and not frame.empty:
            return frame.loc[(frame.index >= pd.Timestamp(start)) & (frame.index <= pd.Timestamp(end))]
    except Exception as exc:
        logger.warning("Risk data unavailable for %s: %s", symbol, exc)
    return pd.DataFrame()


def load_risk_inputs(provider, target_date: date) -> dict:
    """Load up to two years of daily bars. Only today's view can use live VIX."""
    end = target_date.isoformat()
    start = (pd.Timestamp(target_date) - pd.DateOffset(years=2)).date().isoformat()
    spy = daily_window(provider, "SPY", start, end)
    vix = daily_window(provider, "^VIX", start, end)
    live = None
    if target_date == date.today() and not spy.empty and not vix.empty:
        try:
            live = realtime.get_realtime_vix()
        except Exception as exc:
            logger.debug("Realtime VIX unavailable: %s", exc)
    return {
        "spy_df": spy, "vix_df": vix, "realtime_vix": live,
        "qqq_df": daily_window(provider, "QQQ", start, end),
    }
