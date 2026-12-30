"""Historical price storage and incremental coverage queries."""
from __future__ import annotations

from datetime import date
from typing import List, Optional, Tuple

import pandas as pd

from .cache_base import _CacheBase
from .protocol import OHLCV_COLUMNS


class OhlcvCache(_CacheBase):
    """OHLCV daily cache with incremental-update helpers."""

    def recent_closes(self, symbols: list[str], through: date) -> dict[str, list[tuple[str, float]]]:
        """Read bounded series using the symbol/date index without a provider fetch."""
        sql = """
            SELECT date, close FROM ohlcv_daily
            WHERE symbol = ? AND date <= ? AND typeof(close) IN ('real','integer')
              AND close > 0 AND close < ?
            ORDER BY date DESC LIMIT 30
        """
        with self._lock:
            self.init_schema()
            return {
                symbol: [(day, price) for day, price in reversed(
                    self.conn.execute(sql, (symbol.upper(), through.isoformat(), float("inf"))).fetchall()
                )]
                for symbol in dict.fromkeys(symbols)
            }

    # -- load ---------------------------------------------------------------

    def load(
        self, symbol: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.DataFrame:
        """Return cached bars for *symbol*, or empty DataFrame."""
        with self._lock:
            self.init_schema()
            query = "SELECT date, open, high, low, close, volume FROM ohlcv_daily WHERE symbol = ?"
            params = [symbol.upper()]

            if start:
                query += " AND date >= ?"
                params.append(str(pd.Timestamp(start).date()))
            if end:
                query += " AND date <= ?"
                params.append(str(pd.Timestamp(end).date()))

            query += " ORDER BY date ASC"
            df = pd.read_sql_query(
                query, self.conn, params=params, index_col="date", parse_dates=["date"]
            )
        if df.empty:
            return pd.DataFrame(columns=OHLCV_COLUMNS)

        df.rename(columns={
            "open": "Open", "high": "High", "low": "Low",
            "close": "Close", "volume": "Volume",
        }, inplace=True)

        for col in OHLCV_COLUMNS:
            if col not in df.columns:
                df[col] = 0
        return df[OHLCV_COLUMNS]

    def date_range(self, symbol: str) -> Tuple[Optional[str], Optional[str]]:
        """Return (earliest_date, latest_date) cached for *symbol*."""
        with self._lock:
            self.init_schema()
            cur = self.conn.execute(
                "SELECT MIN(date), MAX(date) FROM ohlcv_daily WHERE symbol = ?",
                [symbol.upper()],
            )
            row = cur.fetchone()
            cur.close()
        if row is None or row[0] is None:
            return None, None
        return row[0], row[1]

    # -- save ---------------------------------------------------------------

    def save(self, symbol: str, df: pd.DataFrame, source: str = "") -> int:
        """Insert or replace bars. Returns number of rows written."""
        with self._lock:
            if df is None or df.empty:
                return 0
            return self._save(symbol, df, source)

    def _save(self, symbol: str, df: pd.DataFrame, source: str = "") -> int:
        if df.index.name != "date" and "date" not in df.columns:
            raise ValueError("DataFrame must have a 'date' index or column")
        raw_dates = df["date"] if "date" in df.columns else df.index
        if isinstance(raw_dates, pd.DatetimeIndex):
            dates = [str(day) for day in raw_dates.date]
        else:
            dates = [str(pd.Timestamp(day).date()) for day in raw_dates]
        prices = df.reindex(columns=OHLCV_COLUMNS, fill_value=0)
        prices = prices.astype(object).where(prices.notna(), None)
        key = symbol.upper()
        # pandas.to_sql commits SQLite connections, including a caller's transaction.
        # Bound both statements below SQLite's legacy 999-variable limit.
        with self._atomic_write() as db:
            for offset in range(0, len(dates), 500):
                batch = dates[offset:offset + 500]
                slots = ",".join("?" for _ in batch)
                db.execute(f"DELETE FROM ohlcv_daily WHERE symbol=? AND date IN ({slots})", [key, *batch])
            rows = prices.itertuples(index=False, name=None)
            for offset in range(0, len(dates), 100):
                batch = dates[offset:offset + 100]
                values = ",".join(["(?,?,?,?,?,?,?,?)"] * len(batch))
                params = [value for day in batch for value in (key, day, *next(rows), source)]
                db.execute(
                    "INSERT INTO ohlcv_daily (symbol,date,open,high,low,close,volume,source) "
                    f"VALUES {values}", params,
                )
        return len(dates)

    # -- incremental helpers ------------------------------------------------

    def missing_ranges(
        self, symbol: str, start: str, end: str
    ) -> List[Tuple[str, str]]:
        """Return merged (start_date, end_date) tuples that need fetching.

        Compares the requested interval against what's already cached.
        Adjacent gaps (separated by ≤ 7 calendar days) are merged into a
        single larger range to minimise round-trips.
        """
        req_start_ts = pd.Timestamp(start).normalize()
        req_end_ts = pd.Timestamp(end).normalize()
        req_start = str(req_start_ts.date())
        req_end = str(req_end_ts.date())

        with self._lock:
            self.init_schema()
            rows = self.conn.execute(
                """
                SELECT date FROM ohlcv_daily
                WHERE symbol = ? AND date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                [symbol.upper(), req_start, req_end],
            ).fetchall()
        cached_dates = [pd.Timestamp(row[0]).normalize() for row in rows]

        if not cached_dates:
            return [(req_start, req_end)]

        gaps: List[Tuple[str, str]] = []
        first = cached_dates[0]
        if req_start_ts < first:
            gap_end = first - pd.Timedelta(days=1)
            if req_start_ts <= gap_end:
                gaps.append((str(req_start_ts.date()), str(gap_end.date())))

        prev = first
        for current in cached_dates[1:]:
            # 7-day threshold tolerates long-weekend / holiday clusters
            # (Fri → following Wed = 5 days, Christmas-NYE gap = 6 days).
            # Anything beyond that is a real missing window worth re-fetching.
            if (current - prev).days > 7:
                gap_start = prev + pd.Timedelta(days=1)
                gap_end = current - pd.Timedelta(days=1)
                if gap_start <= gap_end:
                    gaps.append((str(gap_start.date()), str(gap_end.date())))
            prev = current

        last = cached_dates[-1]
        if req_end_ts > last:
            gap_start = last + pd.Timedelta(days=1)
            if gap_start <= req_end_ts:
                gaps.append((str(gap_start.date()), str(req_end_ts.date())))

        if len(gaps) <= 1:
            return gaps

        merged: List[Tuple[str, str]] = []
        cur_start, cur_end = gaps[0]
        for gs, ge in gaps[1:]:
            gs_ts = pd.Timestamp(gs)
            cur_end_ts = pd.Timestamp(cur_end)
            if (gs_ts - cur_end_ts).days <= 8:
                cur_end = ge
            else:
                merged.append((cur_start, cur_end))
                cur_start, cur_end = gs, ge
        merged.append((cur_start, cur_end))
        return merged
