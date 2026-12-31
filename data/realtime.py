"""Real-time quote endpoints — bypass the cache for live values.

The persistent cache stores EOD bars (one row per trading day).  Some
decisions need *now* values, especially the VIX-spike alert: a daemon
tick at 22:00 BJT shouldn't fire on yesterday's stale VIX when SPY is
clearly crashing intraday.

Yahoo Finance supplies delayed intraday VIX quotes. CNN supplies the
Fear & Greed score. Neither feed writes to the historical OHLCV store.

Failure mode
------------
Any error (network, parse, missing fields) returns ``None``.  Callers
must fall back to the cached EOD value.  The cache layer is the source
of truth; real-time is a best-effort overlay.

Caching
-------
Each successful fetch is cached in-process for ``ttl`` seconds (default
60).  Prevents hammering Yahoo when multiple callers within the same
daemon tick (alerter + dashboard + risk_monitor) ask for VIX.  Reset by
calling :func:`reset_cache` (mainly for tests).
"""

from __future__ import annotations

from concurrent.futures import Future, TimeoutError
import logging
import sys
import threading
import time
from typing import Optional

import requests

logger = logging.getLogger(__name__)


# Realtime quote uses its OWN session, NOT shared with data.sources._yahoo_session.
# Why: _yahoo_session warms with a fc.yahoo.com cookie request needed by Yahoo's
# historical chart endpoint.  That cookie marks the session for tighter rate
# limits on the realtime endpoints — empirically spark/chart 429 within seconds
# of acquiring the cookie.  Realtime endpoints work fine WITHOUT cookies, so we
# build a minimal session here and keep it isolated.
_REALTIME_SESSION: Optional[requests.Session] = None
_REALTIME_SESSION_LOCK = threading.Lock()


def _realtime_session() -> requests.Session:
    """Lightweight Yahoo session for realtime endpoints — no fc.yahoo.com cookie."""
    global _REALTIME_SESSION
    if _REALTIME_SESSION is not None:
        return _REALTIME_SESSION
    with _REALTIME_SESSION_LOCK:
        if _REALTIME_SESSION is not None:
            return _REALTIME_SESSION
        s = requests.Session()
        s.trust_env = True
        s.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        })
        _REALTIME_SESSION = s
        return s


_DEFAULT_TTL = 60.0
_DEFAULT_TIMEOUT = 5.0

# Module-level cache: {key: (timestamp, value)}.  Lock-protected for
# multi-threaded daemons that may call from notify worker + main tick.
_cache: dict = {}
_cache_lock = threading.Lock()
_pending: dict[str, Future] = {}


def _cached_quote(key, ttl, timeout, fetch):
    """Share in-flight work per feed. A reset detaches any unfinished requests."""
    with _cache_lock:
        cached = _cache.get(key)
        if cached and time.monotonic() - cached[0] < ttl:
            _incr_metric(f"realtime_{key}_cache_hits_total")
            return cached[1]
        if not 0 < timeout <= threading.TIMEOUT_MAX:
            return None  # Cache-only. Neither start nor join a network request.
        request = _pending.get(key)
        owner = request is None
        if owner:
            request = _pending[key] = Future()

    if not owner:
        _incr_metric(f"realtime_{key}_coalesced_total")
        try:
            return request.result(timeout=timeout)
        except TimeoutError:
            return None

    try:
        _incr_metric(f"realtime_{key}_cache_misses_total")
        value = fetch()
        with _cache_lock:
            if value is not None and _pending.get(key) is request:
                _cache[key] = (time.monotonic(), value)
        request.set_result(value)
        return value
    except BaseException as exc:
        request.set_exception(exc)
        raise
    finally:
        with _cache_lock:
            if _pending.get(key) is request:
                del _pending[key]


def _price(value):
    if type(value) in (int, float) and 0 < value <= sys.float_info.max:
        return float(value)
    return None


def _last_close(closes):
    if isinstance(closes, list):
        for value in reversed(closes):
            price = _price(value)
            if price is not None:
                return price
    return None


def get_realtime_vix(
    timeout: float = _DEFAULT_TIMEOUT,
    ttl: float = _DEFAULT_TTL,
) -> Optional[float]:
    """Fetch current VIX value from Yahoo (≈15-minute delayed for free).

    Tries two JSON endpoints in order, first success wins:

    1. ``query1/v8/finance/spark`` — lightest, sometimes rate-limited.
    2. ``query2/v8/finance/chart`` — same backend, often 429s the worst.

    Reserve half of the timeout for fallback. Requests limits socket
    inactivity, so DNS and a response arriving in chunks can still run long.
    A caller joining another fetch waits at most its own timeout.

    On total failure returns ``None`` — caller should fall back to the
    cached EOD VIX (CBOE).  Yahoo's HTML page is intentionally NOT used
    as a fallback because the CDN serves a stale snapshot from the last
    market close, so returning it as "realtime" actively misleads:
    falling back to the CBOE EOD value with a honest "yesterday's close"
    label is preferable.
    """
    def fetch():
        deadline = time.monotonic() + timeout
        quote = _try_spark(timeout / 2)
        if quote is not None:
            return quote
        remaining = deadline - time.monotonic()
        return _try_chart(remaining) if remaining > 0 else None

    return _cached_quote("vix", ttl, timeout, fetch)


def _incr_metric(name: str) -> None:
    """Best-effort metric increment — never raises."""
    try:
        from utils import metrics_server
        metrics_server.incr(name)
    except Exception:
        pass


def _try_spark(timeout: float = _DEFAULT_TIMEOUT) -> Optional[float]:
    """Yahoo `query1/v8/finance/spark` — lightweight chart endpoint.

    Response shape:
        {"^VIX": {"timestamp": [...], "close": [...], "previousClose": x,
                  "chartPreviousClose": y, ...}}
    """
    url = "https://query1.finance.yahoo.com/v8/finance/spark"
    params = {"symbols": "^VIX", "range": "1d", "interval": "1m"}
    try:
        s = _realtime_session()
        r = s.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        logger.debug("Realtime VIX spark fetch failed: %s", e)
        return None
    block = data.get("^VIX") if isinstance(data, dict) else None
    if not isinstance(block, dict):
        return None
    # Previous close is EOD data. Let chart try for an intraday quote first.
    return _last_close(block.get("close")) or _price(block.get("regularMarketPrice"))


def _try_chart(timeout: float = _DEFAULT_TIMEOUT) -> Optional[float]:
    """Yahoo `query2/v8/finance/chart/^VIX` — heavier endpoint (fallback)."""
    url = "https://query2.finance.yahoo.com/v8/finance/chart/^VIX"
    params = {"interval": "1m", "range": "1d"}
    try:
        s = _realtime_session()
        r = s.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        logger.debug("Realtime VIX chart fetch failed: %s", e)
        return None
    return _extract_latest_quote(data)


def get_fear_greed(
    timeout: float = _DEFAULT_TIMEOUT,
    ttl: float = _DEFAULT_TTL,
) -> Optional[tuple[float, str]]:
    """Fetch CNN Fear & Greed Index — (score 0-100, rating label).

    Source: CNN's internal dataviz JSON endpoint at
    ``production.dataviz.cnn.io/index/fearandgreed/graphdata``.
    This is far more stable than parsing the marketing-page HTML at
    ``edition.cnn.com/markets/fear-and-greed`` — CNN changes page
    markup frequently but this internal API has been stable for years.
    The HTML page is also geo-blocked from several regions (451), the
    JSON endpoint is more permissive.

    Behind a proxy in China set ``HTTPS_PROXY`` in ``.env`` — session
    has ``trust_env=True`` so it's picked up automatically.

    Returns
    -------
    (score, rating) tuple where rating is one of:
    ``'extreme fear'`` / ``'fear'`` / ``'neutral'`` / ``'greed'`` /
    ``'extreme greed'``.  Returns ``None`` on any error so callers can
    gracefully show "unavailable".

    Score thresholds (CNN's own):
    - 0-25  : extreme fear
    - 25-45 : fear
    - 45-55 : neutral
    - 55-75 : greed
    - 75-100: extreme greed
    """
    return _cached_quote("fear_greed", ttl, timeout, lambda: _fetch_fear_greed(timeout))


def _fetch_fear_greed(timeout):
    url = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
    try:
        s = _realtime_session()
        r = s.get(url, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        logger.debug("CNN fear_greed fetch failed: %s", e)
        return None

    fg = data.get("fear_and_greed") if isinstance(data, dict) else None
    if not isinstance(fg, dict):
        return None
    score = fg.get("score")
    rating = fg.get("rating")
    if type(score) not in (int, float) or not 0 <= score <= 100 or not isinstance(rating, str):
        return None
    return float(score), rating.lower()


def reset_cache() -> None:
    """Clear the in-process realtime cache.  Used by tests."""
    with _cache_lock:
        _cache.clear()
        _pending.clear()


# ---------------------------------------------------------------------------
# Internal
# ---------------------------------------------------------------------------


def _extract_latest_quote(data: dict) -> Optional[float]:
    """Parse Yahoo chart v8 response and return the latest valid close.

    Preference order:
      1. ``meta.regularMarketPrice`` — Yahoo's authoritative "last trade".
      2. Last non-null entry in ``indicators.quote[0].close`` — fallback
         for slightly older quote responses.
    """
    try:
        result = data["chart"]["result"][0]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(result, dict):
        return None

    meta = result.get("meta")
    if isinstance(meta, dict):
        price = _price(meta.get("regularMarketPrice"))
        if price is not None:
            return price
    try:
        return _last_close(result["indicators"]["quote"][0]["close"])
    except (KeyError, IndexError, TypeError):
        return None


def direct_usd_quote(pair: str, day: str, timeout: float = 3.0) -> str | None:
    """Read an explicitly identified, same-local-day Yahoo direct FX quote."""
    from datetime import datetime
    from decimal import Decimal, InvalidOperation

    if pair not in {"HKDUSD", "CNHUSD"}:
        raise ValueError("Unsupported direct FX pair")
    symbol = pair + "=X"
    try:
        response = _realtime_session().get(
            f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={"interval": "1m", "range": "1d"}, timeout=timeout,
        )
        response.raise_for_status()
        chart = response.json(parse_float=Decimal)["chart"]
        if chart.get("error"):
            return None
        meta = chart["result"][0]["meta"]
        stamp = meta["regularMarketTime"]
        if (meta["symbol"] != symbol or meta["currency"] != "USD"
                or not isinstance(stamp, int) or stamp > time.time()
                or datetime.fromtimestamp(stamp).date().isoformat() != day):
            return None
        quote = Decimal(str(meta["regularMarketPrice"]))
        if quote.is_finite() and quote > 0 and quote.as_tuple().exponent >= -10 and quote.adjusted() < 20:
            return format(quote, "f")
    except (requests.RequestException, InvalidOperation, ValueError, TypeError, KeyError,
            IndexError, AttributeError, OSError, OverflowError) as exc:
        logger.warning("FX query failed for %s: %s", pair, type(exc).__name__)
    return None
