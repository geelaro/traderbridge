"""Public cache API. All stores on a CacheManager share one connection and lock."""
from __future__ import annotations

from typing import Optional

from .cache_archive import AnalysisSnapshotStore, SignalStore
from .cache_base import _ARCHIVE_TABLES, _CacheBase, _SCHEMA_DDL, default_db_path
from .cache_market import OhlcvCache
from .cache_state import AlertUpdate, StateStore

OPS_SRC_LIVE = "live_trader"
OPS_SRC_DASHBOARD = "dashboard"
OPS_SRC_BROKER = "broker"


class OpsLogger(_CacheBase):
    """Operational event logging — ops_log, order_log, slippage_log."""

    def log_ops(self, event: str, symbol: str = "", detail: str = "",
                value: float = 0, level: str = "INFO", source: str = OPS_SRC_LIVE):
        """Record an operational event (pause, rejection, slippage, etc.)."""
        with self._lock:
            self.init_schema()
            self.conn.execute(
                "INSERT INTO ops_log (source, level, event, symbol, detail, value) VALUES (?,?,?,?,?,?)",
                [source, level, event, symbol, detail, value],
            )
            self._commit()

    def operations_overview(self, limit: int = 50) -> tuple[list[dict], int, int]:
        """Return the latest events and independent 24-hour counts on the same snapshot."""
        with self._read_snapshot() as db:
            rows = db.execute(
                """SELECT ts, source, level, event, symbol, detail, value
                   FROM ops_log ORDER BY ts DESC, rowid DESC LIMIT ?""", (limit,),
            ).fetchall()
            total, rejected = db.execute(
                """SELECT COUNT(*), COUNT(CASE WHEN event IN ('gate_reject','risk_reject') THEN 1 END)
                   FROM ops_log WHERE ts >= datetime('now','localtime','-24 hours')"""
            ).fetchone()
        columns = ("ts", "source", "level", "event", "symbol", "detail", "value")
        return [dict(zip(columns, row)) for row in rows], total, rejected


class MetadataStore(_CacheBase):
    """Application metadata that is not live operational risk state."""

    def save_metadata(self, key: str, value: str):
        with self._lock:
            self.init_schema()
            self.conn.execute(
                """INSERT INTO app_metadata (key, value) VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET
                       value = excluded.value,
                       updated_at = datetime('now','localtime')""",
                [key, value],
            )
            self._commit()

    def load_metadata(self, key: str) -> Optional[str]:
        with self._lock:
            self.init_schema()
            row = self.conn.execute(
                "SELECT value FROM app_metadata WHERE key = ?", [key]
            ).fetchone()
        return row[0] if row else None


class CacheManager(OhlcvCache, StateStore, AnalysisSnapshotStore, MetadataStore, OpsLogger, SignalStore):
    """Backward-compatible facade. Use a narrower store for single-domain callers."""

    def trading_preview(self) -> CacheManager:
        """Seed a private dry-run session with one consistent risk snapshot."""
        preview = CacheManager(":memory:")
        with self._read_snapshot() as source, preview.write_transaction():
            preview.conn.executemany(
                "INSERT OR REPLACE INTO risk_state (key, value) VALUES (?, ?)",
                source.execute(
                    "SELECT key, value FROM risk_state WHERE key IN "
                    "('date','day_start_equity','peak_equity','daily_trade_count',"
                    "'consecutive_losses','trading_paused','pause_reason') OR key LIKE 'portfolio:%'"
                ),
            )
            preview.conn.executemany(
                "INSERT INTO entry_prices (symbol, price, entry_date) VALUES (?, ?, ?)",
                source.execute("SELECT symbol, price, entry_date FROM entry_prices"),
            )
            preview.conn.executemany(
                "INSERT INTO account_entry_prices (scope, symbol, price, entry_date) VALUES (?, ?, ?, ?)",
                source.execute("SELECT scope, symbol, price, entry_date FROM account_entry_prices"),
            )
        return preview
