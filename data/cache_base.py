"""Connection, transaction ownership and schema migrations shared by cache stores."""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional


_ARCHIVE_TABLES = ("strategy_position_history", "portfolio_daily_snapshot", "market_state_history")

_SCHEMA_DDL = [
    *[f"""CREATE TABLE IF NOT EXISTS {table} (
        scan_date TEXT PRIMARY KEY, recorded_at TEXT NOT NULL, payload TEXT NOT NULL
    )""" for table in _ARCHIVE_TABLES],
    """CREATE TABLE IF NOT EXISTS ohlcv_daily (
        symbol   TEXT    NOT NULL,
        date     TEXT    NOT NULL,
        open     REAL,
        high     REAL,
        low      REAL,
        close    REAL,
        volume   INTEGER,
        source   TEXT,
        PRIMARY KEY (symbol, date)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol ON ohlcv_daily(symbol)",
    "CREATE INDEX IF NOT EXISTS idx_ohlcv_date  ON ohlcv_daily(date)",
    """CREATE TABLE IF NOT EXISTS signal_history (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        scan_date TEXT    NOT NULL,
        symbol    TEXT    NOT NULL,
        strategy  TEXT    NOT NULL,
        bar_date  TEXT    NOT NULL,
        signal    INTEGER NOT NULL,
        price     REAL,
        atr       REAL,
        indicators TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_signal_scan ON signal_history(scan_date)",
    "CREATE INDEX IF NOT EXISTS idx_signal_sym  ON signal_history(symbol)",
    """CREATE TABLE IF NOT EXISTS risk_state (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS entry_prices (
        symbol     TEXT PRIMARY KEY,
        price      REAL NOT NULL,
        entry_date TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS account_entry_prices (
        scope TEXT NOT NULL, symbol TEXT NOT NULL, price REAL NOT NULL,
        entry_date TEXT NOT NULL, PRIMARY KEY (scope, symbol)
    )""",
    """CREATE TABLE IF NOT EXISTS order_log (
        order_id   TEXT,
        symbol     TEXT,
        side       TEXT,
        qty        INTEGER,
        price      REAL,
        status     TEXT,
        created_at TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_order_log_id_status ON order_log(order_id, status)",
    """CREATE TABLE IF NOT EXISTS slippage_log (
        order_id      TEXT,
        symbol        TEXT,
        side          TEXT,
        signal_price  REAL,
        fill_price    REAL,
        slippage_pct  REAL,
        created_at    TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS trade_pnl (
        symbol      TEXT,
        side        TEXT,
        qty         INTEGER,
        entry_price REAL,
        exit_price  REAL,
        pnl         REAL,
        pnl_pct     REAL,
        exit_date   TEXT,
        order_id    TEXT PRIMARY KEY
    )""",
    "CREATE INDEX IF NOT EXISTS idx_trade_pnl_exit ON trade_pnl(exit_date DESC)",
    """CREATE TABLE IF NOT EXISTS ops_log (
        ts         TEXT DEFAULT (datetime('now','localtime')),
        source     TEXT DEFAULT 'live_trader',
        level      TEXT DEFAULT 'INFO',
        event      TEXT,
        symbol     TEXT,
        detail     TEXT,
        value      REAL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_ops_event    ON ops_log(event)",
    "CREATE INDEX IF NOT EXISTS idx_ops_ts       ON ops_log(ts)",
    """CREATE TABLE IF NOT EXISTS alert_history (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        ts         TEXT NOT NULL,
        alert_type TEXT NOT NULL,
        payload    TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_alert_ts   ON alert_history(ts)",
    "CREATE INDEX IF NOT EXISTS idx_alert_type ON alert_history(alert_type)",
    """CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER PRIMARY KEY
    )""",
]


# ======================================================================
# Shared base
# ======================================================================


def default_db_path() -> Path:
    """Resolve the primary database without opening SQLite."""
    return Path(os.getenv("TRADERBRIDGE_DB") or os.getenv("MYTRADER_DB") or "trading_data.db").resolve()


class _CacheBase:
    """Shared connection lifecycle, schema init, commit control.

    All non-read methods are guarded by a ``threading.RLock`` so a single
    SQLite connection is safe for multi-threaded access.
    """

    def __init__(self, db_path: str | None = None):
        if db_path == ":memory:":
            self.db_path = Path(":memory:")  # SQLite sentinel, never resolve to a file
        else:
            self.db_path = default_db_path() if db_path is None else Path(db_path).resolve()
        self._conn: Optional[sqlite3.Connection] = None
        self._schema_ready = False
        self._batch_mode = False
        self._lock = threading.RLock()

    # -- connection ---------------------------------------------------------

    @property
    def conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            return self._conn

    def close(self):
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
            self._schema_ready = self._batch_mode = False

    def _commit(self):
        if not self._batch_mode:
            self.conn.commit()

    def enable_batch(self):
        """Defer all commits — caller must call commit_batch() once."""
        with self._lock:
            self.init_schema()
            self._batch_mode = True

    def commit_batch(self):
        """Flush all deferred writes in one commit."""
        with self._lock:
            self.conn.commit()
            self._batch_mode = False

    @contextmanager
    def _read_snapshot(self):
        """Keep related SELECTs on one SQLite snapshot. Never finish a caller's transaction."""
        with self._lock:
            self.init_schema()
            db = self.conn
            if db.in_transaction:
                yield db
                return
            db.execute("BEGIN")
            try:
                yield db
            finally:
                db.rollback()  # release the read snapshot, including on failure

    @contextmanager
    def write_transaction(self):
        """Commit related cache writes together, including nested store calls."""
        with self._lock:
            if self._batch_mode:
                raise RuntimeError("Cannot start a durable transaction inside a cache batch")
            self.init_schema()
            with self.conn:
                self.conn.execute("BEGIN IMMEDIATE")
                self._batch_mode = True
                try:
                    yield
                finally:
                    self._batch_mode = False

    @contextmanager
    def _atomic_write(self):
        """Run one multi-statement operation without committing an enclosing batch."""
        with self._lock:
            self.init_schema()
            db = self.conn
            if not self._batch_mode and not db.in_transaction:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    yield db
                return

            # SQLite commits on release of an outermost savepoint.
            if not db.in_transaction:
                db.execute("BEGIN")
            db.execute("SAVEPOINT cache_write")
            try:
                yield db
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK TO cache_write")
                    db.execute("RELEASE cache_write")
                raise
            else:
                db.execute("RELEASE cache_write")

    # -- schema -------------------------------------------------------------

    def init_schema(self):
        """Create all tables, indexes, and run migrations."""
        with self._lock:
            if self._schema_ready:
                return
            # PRAGMAs must run before any table DDL
            try:
                self.conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError:
                pass
            try:
                self.conn.execute("PRAGMA synchronous = NORMAL")
            except sqlite3.OperationalError:
                pass
            with self.conn:
                for stmt in _SCHEMA_DDL:
                    self.conn.execute(stmt)
                self._run_migrations()
            self._schema_ready = True

    def _run_migrations(self):
        """Versioned schema migrations. Called from init_schema (lock held)."""
        cur = self.conn.execute(
            "SELECT MAX(version) FROM (SELECT 0 AS version UNION ALL SELECT MAX(version) FROM schema_version)"
        )
        row = cur.fetchone()
        cur.close()
        current = row[0] if row else 0

        migrations = [
            (1, [
                "ALTER TABLE ohlcv_daily ADD COLUMN source TEXT DEFAULT ''",
                "ALTER TABLE ops_log ADD COLUMN source TEXT DEFAULT 'live_trader'",
                "ALTER TABLE ops_log ADD COLUMN level TEXT DEFAULT 'INFO'",
            ]),
            (2, [
                "CREATE INDEX IF NOT EXISTS idx_ops_src_ts ON ops_log(source, ts)",
            ]),
            (3, [
                """CREATE TABLE IF NOT EXISTS decision_history (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts                TEXT NOT NULL,
                    decision_type     TEXT NOT NULL,
                    symbol            TEXT,
                    reason            TEXT,
                    risk_light        TEXT,
                    vix               REAL,
                    portfolio_value   REAL,
                    num_positions     INTEGER,
                    concentration_hhi REAL,
                    effective_bets    REAL,
                    var_95            REAL,
                    drawdown_pct      REAL,
                    payload           TEXT
                )""",
                "CREATE INDEX IF NOT EXISTS idx_decision_ts   ON decision_history(ts)",
                "CREATE INDEX IF NOT EXISTS idx_decision_type ON decision_history(decision_type)",
                "CREATE INDEX IF NOT EXISTS idx_decision_sym  ON decision_history(symbol)",
            ]),
            (4, [
                """CREATE TABLE IF NOT EXISTS source_health (
                    source              TEXT NOT NULL,
                    date                TEXT NOT NULL,
                    success_count       INTEGER DEFAULT 0,
                    failure_count       INTEGER DEFAULT 0,
                    last_failure_ts     TEXT,
                    last_failure_detail TEXT,
                    PRIMARY KEY (source, date)
                )""",
                "CREATE INDEX IF NOT EXISTS idx_source_health_date ON source_health(date)",
            ]),
            (5, [
                """CREATE TABLE IF NOT EXISTS portfolio_risk_snapshots (
                    as_of      TEXT PRIMARY KEY,
                    snapshot   TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                )""",
            ]),
            (6, [
                """CREATE TABLE IF NOT EXISTS app_metadata (
                    key        TEXT PRIMARY KEY,
                    value      TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                )""",
                """INSERT OR IGNORE INTO app_metadata (key, value)
                   SELECT 'splits_hash', value FROM risk_state WHERE key = 'splits_hash'""",
                "DELETE FROM risk_state WHERE key = 'splits_hash'",
            ]),
            (7, [
                """CREATE INDEX IF NOT EXISTS idx_source_failure
                   ON source_health(source, last_failure_ts) WHERE last_failure_ts IS NOT NULL""",
                """CREATE INDEX IF NOT EXISTS idx_alert_type_ts
                   ON alert_history(alert_type, ts)""",
            ]),
        ]

        for version, statements in migrations:
            if version <= current:
                continue
            for stmt in statements:
                try:
                    self.conn.execute(stmt)
                except sqlite3.OperationalError as exc:
                    # The base schema already includes the v1 columns on new databases.
                    if version != 1 or not str(exc).startswith("duplicate column name:"):
                        raise
            self.conn.execute(
                "INSERT OR REPLACE INTO schema_version (version) VALUES (?)",
                [version],
            )
