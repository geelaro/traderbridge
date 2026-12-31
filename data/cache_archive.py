"""Analytical snapshots and scan archives, separate from trading state."""
from __future__ import annotations

import json
from typing import Optional, Tuple

from .cache_base import _ARCHIVE_TABLES, _CacheBase


class AnalysisSnapshotStore(_CacheBase):
    """Persist derived analysis snapshots separately from live risk state."""

    def save_risk_snapshot(self, as_of: str, snapshot: dict):
        with self._lock:
            self.init_schema()
            self.conn.execute(
                """INSERT INTO portfolio_risk_snapshots (as_of, snapshot)
                   VALUES (?, ?)
                   ON CONFLICT(as_of) DO UPDATE SET
                       snapshot = excluded.snapshot,
                       created_at = datetime('now','localtime')""",
                [as_of, json.dumps(snapshot, ensure_ascii=False)],
            )
            self._commit()

    def load_risk_snapshot(self, as_of: str) -> Optional[dict]:
        with self._lock:
            self.init_schema()
            row = self.conn.execute(
                "SELECT snapshot FROM portfolio_risk_snapshots WHERE as_of = ?",
                [as_of],
            ).fetchone()
        if not row:
            return None
        try:
            snapshot = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        return snapshot if isinstance(snapshot, dict) else None

    def load_previous_risk_snapshot(self, as_of: str) -> Optional[Tuple[str, dict]]:
        """Return the latest valid snapshot strictly before *as_of*."""
        with self._lock:
            self.init_schema()
            rows = self.conn.execute(
                """SELECT as_of, snapshot FROM portfolio_risk_snapshots
                   WHERE as_of < ? ORDER BY as_of DESC""",
                [as_of],
            )
            for snapshot_date, raw_snapshot in rows:
                try:
                    snapshot = json.loads(raw_snapshot)
                except (TypeError, ValueError):
                    continue
                if isinstance(snapshot, dict):
                    return snapshot_date, snapshot
        return None


def _signal_values(scan_date, symbol, strategy, bar_date, signal, price, atr, indicators=""):
    return scan_date, symbol.upper(), strategy, bar_date, signal, price, atr, indicators


def _insert_signals(db, rows):
    # Keep each statement below SQLite's legacy 999-parameter limit.
    for start in range(0, len(rows), 100):
        batch = rows[start:start + 100]
        slots = ",".join(["(?,?,?,?,?,?,?,?)"] * len(batch))
        db.execute(
            "INSERT INTO signal_history (scan_date,symbol,strategy,bar_date,signal,price,atr,indicators) "
            f"VALUES {slots}", [value for row in batch for value in row],
        )


class SignalStore(_CacheBase):
    """Signals and atomic daily publication."""

    def save_signal(
        self, scan_date: str, symbol: str, strategy: str,
        bar_date: str, signal: int, price: float, atr: float,
        indicators: str = "",
    ):
        # A failed replacement must undo its DELETE even inside a larger batch.
        with self._atomic_write() as db:
            if self.has_archive(scan_date):
                return
            values = _signal_values(scan_date, symbol, strategy, bar_date, signal, price, atr, indicators)
            db.execute(
                "DELETE FROM signal_history WHERE scan_date = ? AND symbol = ? AND strategy = ?",
                values[:3],
            )
            _insert_signals(db, [values])

    def has_archive(self, day):
        with self._lock:
            self.init_schema()
            return self.conn.execute(
                "SELECT 1 FROM market_state_history WHERE scan_date=?", (day,)
            ).fetchone() is not None

    def save_archive(self, day, signals, positions, portfolio, market, *, replace=False):
        """Publish all four datasets together, including explicit empty portfolios."""
        with self._lock:
            if self._batch_mode or self.conn.in_transaction:
                raise RuntimeError("Cannot archive inside a cache batch or pending transaction")
            self.init_schema()
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")
                if not replace and self.conn.execute(
                    "SELECT 1 FROM market_state_history WHERE scan_date=?", (day,)
                ).fetchone():
                    return False
                rows = []
                for row in signals:
                    if row["scan_date"] != day:
                        raise ValueError("Signal date does not match archive day")
                    rows.append(_signal_values(**row))
                self.conn.execute("DELETE FROM signal_history WHERE scan_date=?", (day,))
                _insert_signals(self.conn, rows)
                # Validate every input through SQLite before discarding earlier
                # duplicates. Keep the same IDs as sequential replacements.
                if len({row[1:3] for row in rows}) < len(rows):
                    self.conn.execute(
                        """DELETE FROM signal_history WHERE scan_date=?1 AND id NOT IN (
                               SELECT MAX(id) FROM signal_history WHERE scan_date=?1
                               GROUP BY symbol, strategy
                           )""", (day,),
                    )
                stamp = self.conn.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
                for table, payload in zip(_ARCHIVE_TABLES, (positions, portfolio, market)):
                    self.conn.execute(
                        f"INSERT OR REPLACE INTO {table} (scan_date, recorded_at, payload) VALUES (?,?,?)",
                        (day, stamp, json.dumps(payload, ensure_ascii=False, allow_nan=False)),
                    )
            return True

    def query_signals(
        self, scan_date: str | None = None, symbol: str | None = None, *,
        through: str | None = None, strategy: str | None = None,
    ) -> list[dict]:
        """Return signal observations within the inclusive scan-date bounds."""
        query = "SELECT * FROM signal_history WHERE 1=1"
        params = []
        if scan_date:
            query += " AND scan_date >= ?"
            params.append(scan_date)
        if through:
            query += " AND scan_date <= ?"
            params.append(through)
        if strategy:
            query += " AND strategy = ?"
            params.append(strategy)
        if symbol:
            query += " AND symbol = ?"
            params.append(symbol.upper())
        query += " ORDER BY scan_date DESC, symbol ASC"
        with self._lock:
            self.init_schema()
            rows = self.conn.execute(query, params).fetchall()
        return [dict(zip(["id", "scan_date", "symbol", "strategy", "bar_date",
                          "signal", "price", "atr", "indicators"], row)) for row in rows]
