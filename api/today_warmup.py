"""Warm only the read-only inputs to Today, without creating action tokens."""
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from time import monotonic

from api.dependencies import get_config, get_provider
from api.services.today import (
    build_market_state, build_signals, cnn_fear_greed, position_rows,
)
from api.services.today_load import today_load

logger = logging.getLogger("uvicorn.error")


def warm_today(stop=None):
    if stop is not None and stop.is_set():
        return
    start = monotonic()
    try:
        day, config, provider = date.today(), get_config(), get_provider()
        with today_load("warmup", config, day, provider, stop=stop) as load, ThreadPoolExecutor(3) as pool:
            market = pool.submit(load.once, "market", lambda: build_market_state(config, day, load))
            sentiment = pool.submit(load.once, "cnn", lambda: cnn_fear_greed(day))
            positions = pool.submit(position_rows, config, day, load)
            scan = load.signals(config, build_signals)
            rows = positions.result()
            market.result()
            sentiment.result()
        logger.info("Today warmup finished in %.3fs (%d scans, %d positions)",
                    monotonic() - start, scan["scan_count"], len(rows))
    except asyncio.CancelledError:
        if stop is None or not stop.is_set():
            raise
        logger.info("Today warmup stopped during shutdown")
    except Exception as exc:
        logger.warning("Today warmup failed, will retry on request: %s", exc)
