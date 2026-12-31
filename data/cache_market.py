"""Historical price storage and incremental coverage queries."""
from __future__ import annotations

import sqlite3
from datetime import date
from typing import List, Optional, Tuple

import pandas as pd

from .cache_base import _CacheBase
from .protocol import OHLCV_COLUMNS
from .market_coverage import uncovered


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
        cutoff = through.isoformat()
        with self._read_snapshot() as db:
            return {
                symbol: list(reversed(db.execute(sql, (symbol.upper(), cutoff, float("inf"))).fetchall()))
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
            # A combined MIN/MAX walks every bar. Both scalar lookups seek
            # to an end of the (symbol, date) index on the same snapshot.
            return self.conn.execute(
                """SELECT
                    (SELECT date FROM ohlcv_daily WHERE symbol = ?1 ORDER BY date LIMIT 1),
                    (SELECT date FROM ohlcv_daily WHERE symbol = ?1 ORDER BY date DESC LIMIT 1)""",
                (symbol.upper(),),
            ).fetchone()

    # -- save ---------------------------------------------------------------

    def save(self, symbol: str, df: pd.DataFrame, source: str = "") -> int:
        """Return the number of accepted bars, including unchanged cache hits."""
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
        # UPSERT would otherwise silently accept repeated dates, even when
        # the duplicates fall in different SQL chunks.
        if len(set(dates)) != len(dates):
            raise sqlite3.IntegrityError("Duplicate daily bars for the same symbol and date")
        prices = df.reindex(columns=OHLCV_COLUMNS, fill_value=0)
        prices = prices.astype(object).where(prices.notna(), None)
        key = symbol.upper()
        # pandas.to_sql commits SQLite connections, including a caller's transaction.
        # 100 rows x 8 parameters fits SQLite's legacy 999-variable limit.
        with self._atomic_write() as db:
            rows = prices.itertuples(index=False, name=None)
            for offset in range(0, len(dates), 100):
                batch = dates[offset:offset + 100]
                values = ",".join(["(?,?,?,?,?,?,?,?)"] * len(batch))
                params = [value for day in batch for value in (key, day, *next(rows), source)]
                db.execute(
                    f"""INSERT INTO ohlcv_daily (symbol,date,open,high,low,close,volume,source)
                        VALUES {values}
                        ON CONFLICT(symbol,date) DO UPDATE SET
                            open=excluded.open, high=excluded.high, low=excluded.low,
                            close=excluded.close, volume=excluded.volume, source=excluded.source
                        WHERE (open,high,low,close,volume,source) IS NOT
                              (excluded.open,excluded.high,excluded.low,excluded.close,
                               excluded.volume,excluded.source)""",
                    params,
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
        gaps = uncovered([row[0] for row in rows], req_start, req_end)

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
