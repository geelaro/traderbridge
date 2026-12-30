"""Unified DataProvider — gateway for all market-data requests.

Responsibilities
----------------
1. Route a symbol to the correct data source(s).
2. Check local cache; identify gaps.
3. Fetch only missing date ranges from external sources (fallback chain).
4. Merge + cache + return a complete DataFrame.
"""

import logging
import time
from collections import OrderedDict
from datetime import datetime
from threading import Lock
from typing import Iterator, List, Optional, Tuple

import pandas as pd

from .cache import CacheManager
from .daily_requests import DailyRequests
from .market_coverage import uncovered
from .quality import usable_daily
from .protocol import (
    OHLCV_COLUMNS,
    SOURCE_PRIORITY,
    DataSource,
    classify_symbol,
    CN_SYMBOLS,
)
from .sources import (
    TencentSource,
    SinaSource,
    SinaUSSource,
    YahooChartSource,
    AKShareSource,
    CBOEVixSource,
)
from .source_health import is_in_cooldown, record_fetch_result

logger = logging.getLogger(__name__)


# Limit retry traffic for an exact gap; keep memory bounded in long-lived services.
_SYMBOL_RETRY_WINDOW_SECONDS = 15 * 60
_MAX_GAP_MISSES = 1024


# ---------------------------------------------------------------------------
# Trading-calendar helpers (used for gap detection)
# ---------------------------------------------------------------------------

try:
    import exchange_calendars as xcals
    _HAS_XCALS = True
except ImportError:
    xcals = None  # type: ignore[assignment]
    _HAS_XCALS = False

_CALENDARS: dict = {}

def _get_calendar(market: str):
    """Lazy-load exchange calendar by market tag ('us'|'cn'|'hk').

    Falls back to None quietly — callers use weekday heuristic instead.
    """
    if not _HAS_XCALS:
        return None
    if market not in _CALENDARS:
        code = {"us": "XNYS", "cn": "XSHG", "hk": "XHKG"}.get(market, "XNYS")
        try:
            _CALENDARS[market] = xcals.get_calendar(code)
        except Exception:
            logger.debug("Could not load calendar %s for market %s", code, market)
            _CALENDARS[market] = None
    return _CALENDARS[market]

# ---------------------------------------------------------------------------
# DataProvider
# ---------------------------------------------------------------------------


def _utc_now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def _us_daily_end(end: str, now: pd.Timestamp) -> str:
    return _daily_end("us", end, now)


def _daily_end(market: str, end: str, now: pd.Timestamp) -> str:
    """Keep unfinished sessions out of daily history, including early closes."""
    if end < now.date().isoformat():
        return end
    cal = _get_calendar(market)
    if cal is None:
        return end
    closes = cal.schedule["close"]
    if closes.empty or not (closes.index[0].date() <= now.date() <= closes.index[-1].date()):
        return end
    completed = closes.searchsorted(now, side="right")
    return min(end, closes.index[completed - 1].date().isoformat()) if completed else end


class DataProvider:
    """Unified market-data access point.

    .. code-block:: python

        from data import DataProvider

        dp = DataProvider()
        df = dp.get_daily("AAPL",  start="2022-01-01", end="2024-12-31")
        df = dp.get_daily("510300", start="2022-01-01", end="2024-12-31")
    """

    def __init__(
        self,
        cache: Optional[CacheManager] = None,
        sources: Optional[List[DataSource]] = None,
    ):
        self.cache = cache or CacheManager()
        self._sources: List[DataSource] = sources or [
            CBOEVixSource(),  # ^VIX / VIX only
            SinaUSSource(),
            TencentSource(),
            SinaSource(),
            YahooChartSource(),
            AKShareSource(),
        ]
        # Throttle only the exact missing interval, never a whole symbol.
        self._requests = DailyRequests()
        self._misses = OrderedDict()
        self._miss_lock = Lock()
        # Deduplicate cross-source drift warnings — only warn once per
        # (symbol, source) pair per session.
        self._cross_source_warned: set = set()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_daily(
        self,
        symbol: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
        force_refresh: bool = False,
    ) -> pd.DataFrame:
        """Return daily OHLCV for *symbol*.

        On first call, fetches from external sources and caches locally.
        Subsequent calls return cached data (incremental updates).

        Parameters
        ----------
        symbol : str
            Ticker (e.g. "AAPL", "510300", "sh510300").
        start : str | None
        end : str | None
        force_refresh : bool
            If True, skip cache and re-fetch everything.
        """
        sym = symbol.upper().strip()
        # Resolve CN aliases
        if sym in CN_SYMBOLS:
            sym = CN_SYMBOLS[sym].upper()
        market = classify_symbol(sym)

        if end is None:
            end = datetime.now().strftime("%Y-%m-%d")

        if market in ("us", "cn"):
            end = _daily_end(market, end, _utc_now())

        # If no start, try to return whatever the cache has
        if start is None:
            cached_start, _ = self.cache.date_range(sym)
            start = cached_start or "2015-01-01"

        if start > end:
            return pd.DataFrame(columns=OHLCV_COLUMNS)

        return self._requests.run(
            sym, (start, end, force_refresh), lambda: self._daily_window(sym, start, end, force_refresh)
        )

    def _daily_window(self, sym, start, end, force_refresh):
        cached = None if force_refresh else self._load_from_cache(sym, start, end)
        gaps = self._find_gaps(sym, start, end, force_refresh, cached)
        if force_refresh:
            with self._miss_lock:
                for key in list(self._misses):
                    if key[0] == sym and key[1] <= end and key[2] >= start:
                        del self._misses[key]

        changed = False
        for batch in self._gap_batches(sym, gaps, start, end, force_refresh):
            if self._fill_gaps(sym, batch, cached, force_refresh):
                changed = True
        if changed or cached is None:
            return self._load_from_cache(sym, start, end)
        return cached

    def _gap_batches(self, sym, gaps, start, end, force_refresh):
        """Batch interior holes. Keep pre-listing history and fresh tails independent."""
        interior = []
        for left, right in gaps:
            skip = not force_refresh and self._recent_miss((sym, left, right))
            if not skip and left != start and right != end:
                interior.append((left, right))
                continue
            # Do not span a throttled gap with another request.
            if interior:
                yield interior
                interior = []
            if not skip:
                yield [(left, right)]
        if interior:
            yield interior

    def _fill_gaps(self, sym, pending, cached, force_refresh):
        """Try each adapter at most once per batch. Earlier sources win ties."""
        calendar = _get_calendar(classify_symbol(sym))
        start, end = pending[0][0], pending[-1][1]
        covered = cached.loc[start:end].index if len(pending) > 1 else pd.DatetimeIndex([])
        initial_size = len(covered)
        priorities = iter(self.list_sources(sym))
        while pending:
            # One bounding request even if many isolated bars failed validation.
            fetched, source = self._fetch_from_sources(
                sym, pending[0][0], pending[-1][1],
                bypass_cooldown=force_refresh, priorities=priorities,
            )
            if fetched is None or fetched.empty:
                break
            if len(covered):
                fetched = fetched.loc[~fetched.index.isin(covered)]
                if fetched.empty:
                    continue
            self._check_cross_source_drift(sym, fetched, source)
            self.cache.save(sym, fetched, source=source or "unknown")
            covered = covered.union(fetched.index)
            pending = uncovered(covered, start, end, calendar, allow_tail_lag=True)

        if pending:
            with self._miss_lock:
                for left, right in pending:
                    key = (sym, left, right)
                    self._misses[key] = time.monotonic()
                    self._misses.move_to_end(key)
                    if len(self._misses) > _MAX_GAP_MISSES:
                        self._misses.popitem(last=False)
        return len(covered) > initial_size

    def _recent_miss(self, key):
        with self._miss_lock:
            now = time.monotonic()
            while self._misses:
                oldest = next(iter(self._misses.values()))
                if now - oldest < _SYMBOL_RETRY_WINDOW_SECONDS:
                    break
                self._misses.popitem(last=False)
            return key in self._misses

    def get_data(
        self,
        symbol: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
        freqs: Optional[List[str]] = None,
        force_refresh: bool = False,
    ) -> dict:
        """Return OHLCV for *symbol* at requested frequencies.

        Parameters
        ----------
        freqs : list
            e.g. ``["D"]`` or ``["D", "W"]``.  Defaults to ``["D"]``.

        Returns
        -------
        dict[str, pd.DataFrame]
            ``{"D": df_daily, "W": df_weekly}`` — weekly is resampled from
            daily (Friday close, cached internally).
        """
        if freqs is None:
            freqs = ["D"]
        result = {}
        if "D" in freqs or "W" in freqs:
            df_daily = self.get_daily(symbol, start=start, end=end, force_refresh=force_refresh)
            result["D"] = df_daily
        if "W" in freqs:
            result["W"] = self._resample_weekly(df_daily) if "D" in result and not result["D"].empty else pd.DataFrame()
        return result

    @staticmethod
    def _resample_weekly(df: pd.DataFrame) -> pd.DataFrame:
        """Resample daily OHLCV to weekly (Friday close)."""
        if df is None or df.empty:
            return pd.DataFrame()
        return (
            df.resample("W-FRI")
            .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            .dropna()
        )

    def cached_range(self, symbol: str) -> Tuple[Optional[str], Optional[str]]:
        """Return (earliest, latest) cached dates for *symbol*."""
        sym = symbol.strip().upper()
        return self.cache.date_range(CN_SYMBOLS.get(sym, sym).upper())

    def list_sources(self, symbol: str) -> List[str]:
        """Return ordered list of source names that can serve *symbol*."""
        market = classify_symbol(symbol)
        sources = SOURCE_PRIORITY.get(market, SOURCE_PRIORITY["default"])
        return sources

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _load_from_cache(
        self, symbol: str, start: str, end: str
    ) -> pd.DataFrame:
        return usable_daily(self.cache.load(symbol, start, end))

    def _find_gaps(self, symbol, start, end, force, cached=None):
        if force:
            return [(start, end)]
        if cached is None:
            cached = self._load_from_cache(symbol, start, end)
        calendar = _get_calendar(classify_symbol(symbol))
        return uncovered(cached.index, start, end, calendar, allow_tail_lag=True)

    def _fetch_from_sources(
        self, symbol: str, start: str, end: str, *, bypass_cooldown: bool, priorities: Iterator[str],
    ) -> Tuple[pd.DataFrame, Optional[str]]:
        """Try sources in priority order; return (df, actual_source_name).

        Sources that fail are recorded in the persisted source_health table
        (see data/source_health.py) and skipped while in cooldown — a
        transient failure degrades fetches for ~15 minutes, not for the
        rest of the process's life. (Previously this used an in-memory
        _failed_sources set with no expiry; a single empty result could
        blacklist a source for the lifetime of a shared provider.)

        ``bypass_cooldown`` is set only for an explicit caller-requested
        ``force_refresh`` — a deliberate manual retry should not be silently
        swallowed by an unrelated recent failure's cooldown window. Ordinary
        gap-fill/incremental fetches still respect cooldown normally.
        """
        for source_name in priorities:
            src = self._find_source_by_name(source_name)
            if src is None:
                continue
            if not bypass_cooldown and self._is_source_cooling_down(source_name):
                logger.info("[%s] 数据源 %s 冷却中，跳过", symbol, source_name)
                continue
            try:
                if not src.supports(symbol):
                    continue
                logger.info("Fetching %s from %s (%s → %s)", symbol, source_name, start, end)
                df = src.fetch(symbol, start, end)
                if df is not None and not df.empty:
                    df = usable_daily(df)
                    df = df.loc[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))]
                if df is not None and not df.empty:
                    logger.info("[%s] 从 %s 获取 %d 根日线，截至 %s", symbol, source_name,
                                len(df), df.index[-1].date())
                    self._record_health(source_name, success=True)
                    return df, source_name
                # No trades in one date range is not evidence of a source outage.
                # The per-request retry windows above still throttle repeated misses.
                detail = df.attrs.get("source_error") if df is not None else None
                logger.info("[%s] %s 未返回有效日线 (%s 至 %s)", symbol, source_name, start, end)
                self._record_health(source_name, success=False, detail=detail or "empty result",
                                    cooldown=bool(detail))
            except (ConnectionError, TimeoutError, OSError, ValueError, KeyError) as exc:
                logger.warning("Source %s failed for %s", source_name, symbol)
                self._record_health(source_name, success=False, detail=str(exc)[:200])
            except Exception as exc:
                logger.exception("Source %s unexpected error for %s", source_name, symbol)
                self._record_health(source_name, success=False, detail=str(exc)[:200])
        return pd.DataFrame(columns=OHLCV_COLUMNS), None

    def _is_source_cooling_down(self, source_name: str) -> bool:
        """Persisted, time-window cooldown check — see data/source_health.py.

        Best-effort: a health-store read failure must never block an actual
        data fetch, so any exception here is treated as "not cooling down".
        """
        try:
            return is_in_cooldown(self.cache, source_name)
        except Exception:
            logger.debug("source_health cooldown check failed for %s", source_name, exc_info=True)
            return False

    def _record_health(self, source_name: str, success: bool, detail: str = "",
                       *, cooldown: bool = True) -> None:
        """Best-effort health record — must never break the fetch path."""
        try:
            record_fetch_result(self.cache, source_name, success=success, detail=detail, cooldown=cooldown)
        except Exception:
            logger.debug("source_health record failed for %s", source_name, exc_info=True)

    def _find_source_by_name(self, name: str) -> Optional[DataSource]:
        for src in self._sources:
            if src.name == name:
                return src
        return None

    def _check_cross_source_drift(
        self, symbol: str, fetched: pd.DataFrame, source: Optional[str],
        tolerance: float = 0.01,
    ) -> None:
        """Warn when *fetched* close prices disagree with the existing cache.

        Detects silent provider switches that change splits / adjustments
        midstream. Compares overlapping dates and the cached bar immediately
        adjacent to the fetched range (boundary drift catches split-adjust
        differences between sources). Logs a warning at most once per
        (symbol, source) per process — never blocks the write.
        """
        if fetched is None or fetched.empty or source is None:
            return
        key = (symbol.upper(), source)
        if key in self._cross_source_warned:
            return

        try:
            f_start = str(pd.Timestamp(fetched.index[0]).date())
            f_end = str(pd.Timestamp(fetched.index[-1]).date())
            # Pull cache covering 5 bars before/after the fetched window
            pad_start = (pd.Timestamp(f_start) - pd.Timedelta(days=14)).date().isoformat()
            pad_end = (pd.Timestamp(f_end) + pd.Timedelta(days=14)).date().isoformat()
            cached = self.cache.load(symbol, pad_start, pad_end)
        except Exception:
            return
        if cached is None or cached.empty:
            return

        # 1) Same-date overlap
        common = fetched.index.normalize().intersection(cached.index.normalize())
        max_overlap_drift = 0.0
        for d in common[:5]:  # sample up to 5 overlapping bars
            try:
                fc = float(fetched.loc[fetched.index.normalize() == d, "Close"].iloc[0])
                cc = float(cached.loc[cached.index.normalize() == d, "Close"].iloc[0])
                if cc > 0:
                    drift = abs(fc - cc) / cc
                    if drift > max_overlap_drift:
                        max_overlap_drift = drift
            except (IndexError, KeyError):
                continue

        # 2) Boundary check — last cached bar before fetch vs first fetched bar
        boundary_drift = 0.0
        before = cached[cached.index < pd.Timestamp(f_start)]
        if not before.empty:
            try:
                prev_close = float(before["Close"].iloc[-1])
                first_close = float(fetched["Close"].iloc[0])
                if prev_close > 0:
                    # Compare relative move; >20% single-bar jump is suspicious
                    boundary_drift = abs(first_close - prev_close) / prev_close
            except (IndexError, KeyError):
                pass

        if max_overlap_drift > tolerance:
            logger.warning(
                "cross-source drift: %s from %s differs %.2f%% on %d overlapping bars; "
                "possible split/adjustment divergence",
                symbol, source, max_overlap_drift * 100, len(common),
            )
            self._cross_source_warned.add(key)
        elif boundary_drift > 0.20:
            logger.warning(
                "cross-source boundary jump: %s from %s — %.1f%% move vs prior cached bar; "
                "verify split/adjustment alignment",
                symbol, source, boundary_drift * 100,
            )
            self._cross_source_warned.add(key)

    @staticmethod
    def _is_complete(df: pd.DataFrame, start: str, end: str, market: str = "us") -> bool:
        """Check continuity from the first observed bar through the requested end.

        Callers checking a specific historical prefix use _find_gaps instead.
        """
        if df is None or df.empty:
            return False
        dates = pd.DatetimeIndex(df.index).sort_values()
        return not uncovered(dates, dates[0].date(), end, _get_calendar(market), allow_tail_lag=True)
