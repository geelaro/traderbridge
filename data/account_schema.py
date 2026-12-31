"""Versioned account-book schema shared by live books and logical restores.

All DDL runs on the caller's connection. Never advance a book on a read.
"""
import sqlite3

from data import account_origins
from data.holdings import LedgerConflict


def _accounts(db):
    db.execute("""CREATE TABLE pios_accounts (
        id TEXT PRIMARY KEY, broker TEXT NOT NULL, alias TEXT NOT NULL COLLATE NOCASE UNIQUE,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("""CREATE TABLE pios_entries (
        id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        external_id TEXT NOT NULL, batch TEXT NOT NULL, source_line INTEGER NOT NULL,
        symbol TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
        quantity TEXT NOT NULL, price TEXT NOT NULL, fee TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, undone_at TEXT
    )""")
    db.execute("""CREATE UNIQUE INDEX pios_active_ref ON pios_entries(account_id, external_id)
                  WHERE undone_at IS NULL""")
    db.execute("CREATE INDEX pios_history ON pios_entries(account_id, id)")


def _funds(db):
    db.execute("""CREATE TABLE pios_funds (
        id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        external_id TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
        currency TEXT NOT NULL, amount TEXT NOT NULL, debt TEXT,
        peer TEXT REFERENCES pios_accounts(id), target_currency TEXT, received TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, undone_at TEXT
    )""")
    db.execute("""CREATE UNIQUE INDEX pios_fund_ref ON pios_funds(account_id, external_id)
                  WHERE undone_at IS NULL""")


def _wealth(db):
    db.execute("""CREATE TABLE pios_wealth (
        id INTEGER PRIMARY KEY, plan TEXT NOT NULL, snapshot TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")


def _budgets(db):
    db.execute("""CREATE TABLE pios_budgets (
        id INTEGER PRIMARY KEY, wealth_id INTEGER NOT NULL REFERENCES pios_wealth(id),
        snapshot TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")


def _decisions(db):
    db.execute("""CREATE TABLE pios_decisions (
        id INTEGER PRIMARY KEY, asset TEXT NOT NULL, horizon TEXT NOT NULL,
        version INTEGER NOT NULL, snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
        UNIQUE(asset,horizon,version))""")


def _sim_plans(db):
    db.execute("""CREATE TABLE pios_sim_plans (
        id INTEGER PRIMARY KEY, decision_id INTEGER NOT NULL UNIQUE REFERENCES pios_decisions(id),
        account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL)""")
    _create_checks(db)


def _create_checks(db):
    db.execute("""CREATE TABLE pios_sim_checks (
        id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES pios_sim_plans(id),
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX pios_sim_history ON pios_sim_checks(plan_id, id)")


def _create_events(db, multi=False):
    kinds = "'open','fill','cancel','reduce'" if multi else "'open','fill','cancel'"
    db.execute(f"""CREATE TABLE pios_sim_events (
        id INTEGER PRIMARY KEY,
        account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        plan_id INTEGER REFERENCES pios_sim_plans(id),
        ref TEXT NOT NULL, kind TEXT NOT NULL,
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
        UNIQUE(account_id,ref),
        CHECK ((kind='unmatched' AND plan_id IS NULL)
            OR (kind IN ({kinds}) AND plan_id IS NOT NULL)))""")
    db.execute("CREATE UNIQUE INDEX pios_sim_one_order ON pios_sim_events(plan_id) WHERE kind='open'")
    db.execute("CREATE INDEX pios_sim_by_plan ON pios_sim_events(plan_id,id)")


def _opportunity_reviews(db):
    db.execute("""CREATE TABLE pios_opportunity_reviews (
        id INTEGER PRIMARY KEY, asset TEXT NOT NULL, horizon TEXT NOT NULL,
        opportunity_version INTEGER NOT NULL, version INTEGER NOT NULL,
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
        UNIQUE(asset,horizon,opportunity_version,version))""")


def _stress(db):
    db.execute("""CREATE TABLE pios_stress (
        id INTEGER PRIMARY KEY, wealth_id INTEGER NOT NULL REFERENCES pios_wealth(id),
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")


def _multi(db):
    for table in ("checks", "events", "plans"):
        db.execute(f"ALTER TABLE pios_sim_{table} RENAME TO old_{table}")
    for index in ("history", "one_order", "by_plan"):
        db.execute(f"DROP INDEX pios_sim_{index}")
    db.execute("""CREATE TABLE pios_sim_plans (
        id INTEGER PRIMARY KEY, decision_id INTEGER NOT NULL REFERENCES pios_decisions(id),
        account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
        batch INTEGER NOT NULL CHECK(batch>0), UNIQUE(decision_id,batch))""")
    _create_checks(db)
    _create_events(db, multi=True)
    db.execute("INSERT INTO pios_sim_plans SELECT *,1 FROM old_plans")
    for table in ("checks", "events"):
        db.execute(f"INSERT INTO pios_sim_{table} SELECT * FROM old_{table}")
        db.execute(f"DROP TABLE old_{table}")
    db.execute("DROP TABLE old_plans")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise LedgerConflict("模拟账本升级失败，引用不完整")


def _journal(db):
    db.execute("""CREATE TABLE pios_journal (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('diary','rule')),
        subject TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0),
        review_id INTEGER REFERENCES pios_opportunity_reviews(id),
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
        UNIQUE(kind,subject,version))""")


# Table and column order is also the insertion order for logical restores.
# Each step lists new or changed tables only. Version 10 adds a plan batch.
_PLAN = ("id", "decision_id", "account_id", "snapshot", "recorded_at")
_STEPS = (
    (_accounts, {
        "pios_accounts": ("id", "broker", "alias", "created_at"),
        "pios_entries": ("id", "account_id", "external_id", "batch", "source_line", "symbol",
                         "day", "kind", "quantity", "price", "fee", "created_at", "undone_at"),
    }),
    (_funds, {
        "pios_funds": ("id", "account_id", "external_id", "day", "kind", "currency", "amount",
                       "debt", "peer", "target_currency", "received", "created_at", "undone_at"),
    }),
    (_wealth, {"pios_wealth": ("id", "plan", "snapshot", "created_at")}),
    (_budgets, {"pios_budgets": ("id", "wealth_id", "snapshot", "created_at")}),
    (_decisions, {"pios_decisions": ("id", "asset", "horizon", "version", "snapshot", "recorded_at")}),
    (_sim_plans, {
        "pios_sim_plans": _PLAN,
        "pios_sim_checks": ("id", "plan_id", "snapshot", "recorded_at"),
    }),
    (_create_events, {
        "pios_sim_events": ("id", "account_id", "plan_id", "ref", "kind", "snapshot", "recorded_at"),
    }),
    (_opportunity_reviews, {
        "pios_opportunity_reviews": ("id", "asset", "horizon", "opportunity_version", "version",
                                     "snapshot", "recorded_at"),
    }),
    (_stress, {"pios_stress": ("id", "wealth_id", "snapshot", "recorded_at")}),
    (_multi, {"pios_sim_plans": _PLAN + ("batch",)}),
    (_journal, {
        "pios_journal": ("id", "kind", "subject", "version", "review_id", "snapshot", "recorded_at"),
    }),
)
LATEST = len(_STEPS)


def columns(version, *, origins=False):
    if not 1 <= version <= LATEST:
        raise LedgerConflict("文件不是兼容的独立分户账本")
    result = {}
    for _, changes in _STEPS[:version]:
        result.update(changes)
    if origins:
        result.update(account_origins.COLUMNS)
    return result


# SQLite requires the indexed expression and the WHERE expression to match.
RESERVATION_KEY = "json_extract(snapshot, '$.reservation_id')"


def _index_reservations(db):
    try:
        db.execute(f"""CREATE INDEX IF NOT EXISTS pios_sim_reservation
                       ON pios_sim_plans({RESERVATION_KEY})""")
    except sqlite3.OperationalError as exc:
        # JSON1 was optional before SQLite 3.38. Keep the legacy read path there.
        if "no such function: json_extract" not in str(exc):
            raise


def upgrade(db, target):
    """Apply missing steps in order, leaving commit and rollback to the caller."""
    current = db.execute("PRAGMA user_version").fetchone()[0]
    if not 0 <= current <= LATEST or not 1 <= target <= LATEST:
        raise LedgerConflict("文件不是兼容的独立分户账本")
    for step in range(current, target):
        migrate, _ = _STEPS[step]
        migrate(db)
        db.execute(f"PRAGMA user_version={step + 1}")
    if target >= 6:
        # Also cover pre-index books and the v10 table rebuild, after old_plans
        # and any index with the same name have been dropped.
        _index_reservations(db)


def prepare_restore(db, snapshot):
    """Identify the exact original schema before creating any optional tables."""
    if not isinstance(snapshot, dict) or any(
            not isinstance(table, dict) or not isinstance(table.get("columns"), list)
            or not isinstance(table.get("rows"), list) for table in snapshot.values()):
        raise ValueError("分户账本结构不兼容")
    origins = "pios_origins" in snapshot
    actual = {name: tuple(table["columns"]) for name, table in snapshot.items()}
    for version in range(1, LATEST + 1):
        expected = columns(version, origins=origins)
        if actual == expected:
            upgrade(db, version)
            if origins:
                account_origins.initialize(db)
            return tuple(expected)
    raise ValueError("分户账本结构不兼容")
