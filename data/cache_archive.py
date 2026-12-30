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


class SignalStore(_CacheBase):
    """Signals and atomic daily publication."""

    def save_signal(
        self, scan_date: str, symbol: str, strategy: str,
        bar_date: str, signal: int, price: float, atr: float,
        indicators: str = "",
    ):
        with self._lock:
            self._save_signal(scan_date, symbol, strategy, bar_date, signal, price, atr, indicators)

    def _save_signal(self, scan_date, symbol, strategy, bar_date, signal, price, atr, indicators=""):
        self.init_schema()
        # Check the marker under the same writer lock as the signal change.
        if not self.conn.in_transaction:
            self.conn.execute("BEGIN IMMEDIATE")
        try:
            if not self.conn.execute(
                "SELECT 1 FROM market_state_history WHERE scan_date=?", (scan_date,)
            ).fetchone():
                self._write_signal(scan_date, symbol, strategy, bar_date, signal, price, atr, indicators)
            self._commit()
        except Exception:
            if not self._batch_mode:
                self.conn.rollback()
            raise

    def _write_signal(self, scan_date, symbol, strategy, bar_date, signal, price, atr, indicators=""):
        self.conn.execute(
            "DELETE FROM signal_history WHERE scan_date = ? AND symbol = ? AND strategy = ?",
            [scan_date, symbol.upper(), strategy],
        )
        self.conn.execute(
            "INSERT INTO signal_history (scan_date, symbol, strategy, bar_date, signal, price, atr, indicators) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [scan_date, symbol.upper(), strategy, bar_date, signal, price, atr, indicators],
        )

    def has_archive(self, day):
        with self._lock:
            self.init_schema()
            return self.conn.execute(
                "SELECT 1 FROM market_state_history WHERE scan_date=?", (day,)
            ).fetchone() is not None

    def save_archive(self, day, signals, positions, portfolio, market, *, replace=False):
        """Publish all four datasets together, including explicit empty portfolios."""
        with self._lock:
            if self._batch_mode:
                raise RuntimeError("Cannot archive inside a cache batch")
            self.init_schema()
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")
                if not replace and self.conn.execute(
                    "SELECT 1 FROM market_state_history WHERE scan_date=?", (day,)
                ).fetchone():
                    return False
                # The first publication also supersedes any ad hoc scans.
                self.conn.execute("DELETE FROM signal_history WHERE scan_date=?", (day,))
                for row in signals:
                    if row["scan_date"] != day:
                        raise ValueError("Signal date does not match archive day")
                    self._write_signal(**row)
                stamp = self.conn.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
                for table, payload in zip(_ARCHIVE_TABLES, (positions, portfolio, market)):
                    self.conn.execute(
                        f"INSERT OR REPLACE INTO {table} (scan_date, recorded_at, payload) VALUES (?,?,?)",
                        (day, stamp, json.dumps(payload, ensure_ascii=False, allow_nan=False)),
                    )
            return True


    def query_signals(self, scan_date: str | None = None, symbol: str | None = None) -> list[dict]:
        query = "SELECT * FROM signal_history WHERE 1=1"
        params = []
        if scan_date:
            query += " AND scan_date >= ?"
            params.append(scan_date)
        if symbol:
            query += " AND symbol = ?"
            params.append(symbol.upper())
        query += " ORDER BY scan_date DESC, symbol ASC"
        with self._lock:
            self.init_schema()
            rows = self.conn.execute(query, params).fetchall()
        return [dict(zip(["id", "scan_date", "symbol", "strategy", "bar_date",
                          "signal", "price", "atr", "indicators"], row)) for row in rows]
