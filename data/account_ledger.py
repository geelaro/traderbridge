"""Opt-in local account books. No implicit migration from the manual ledger."""

import json
import sqlite3
from contextlib import closing, contextmanager
from uuid import uuid4

from data import account_origins
from data.holdings import LedgerConflict


def initialize(db):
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
    db.execute("PRAGMA user_version=1")


@contextmanager
def transaction(path, *, write=False, create=False):
    """Use a single snapshot for all accounts. Only registration may create a file."""
    mode = "rwc" if create else "rw" if write else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write or create else "BEGIN")
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
        )}
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if create and not tables and not version:
            initialize(db)
        else:
            expected = {"pios_accounts", "pios_entries"}
            if version >= 2:
                expected.add("pios_funds")
            if version >= 3:
                expected.add("pios_wealth")
            if version >= 4:
                expected.add("pios_budgets")
            if version >= 5:
                expected.add("pios_decisions")
            if version >= 6:
                expected.update(("pios_sim_plans", "pios_sim_checks"))
            if version >= 7:
                expected.add("pios_sim_events")
            if version >= 8:
                expected.add("pios_opportunity_reviews")
            if version >= 9:
                expected.add("pios_stress")
            if version >= 11:
                expected.add("pios_journal")
            if "pios_origins" in tables:
                expected.update(account_origins.COLUMNS)
            if version not in range(1, 12) or tables != expected:
                raise LedgerConflict("文件不是兼容的独立分户账本")
        yield db


def enable_funds(db):
    """Upgrade only on a confirmed write or restoration, in the caller's transaction."""
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        db.execute("""CREATE TABLE pios_funds (
            id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES pios_accounts(id),
            external_id TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
            currency TEXT NOT NULL, amount TEXT NOT NULL, debt TEXT,
            peer TEXT REFERENCES pios_accounts(id), target_currency TEXT, received TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, undone_at TEXT
        )""")
        db.execute("""CREATE UNIQUE INDEX pios_fund_ref ON pios_funds(account_id, external_id)
                      WHERE undone_at IS NULL""")
        db.execute("PRAGMA user_version=2")


def fund_rows(db):
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return []
    return [dict(r) for r in db.execute("SELECT * FROM pios_funds ORDER BY id")]


def enable_wealth(db):
    enable_funds(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 2:
        db.execute("""CREATE TABLE pios_wealth (
            id INTEGER PRIMARY KEY, plan TEXT NOT NULL, snapshot TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("PRAGMA user_version=3")


def wealth_version(db, version=None):
    if db.execute("PRAGMA user_version").fetchone()[0] < 3:
        return None
    return db.execute("""SELECT * FROM pios_wealth WHERE ? IS NULL OR id=?
                         ORDER BY id DESC LIMIT 1""", (version, version)).fetchone()


def save_wealth(db, plan, snapshot):
    enable_wealth(db)
    return db.execute("INSERT INTO pios_wealth(plan,snapshot) VALUES (?,?)",
                      (plan, snapshot)).lastrowid


def enable_budgets(db):
    enable_wealth(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 3:
        db.execute("""CREATE TABLE pios_budgets (
            id INTEGER PRIMARY KEY, wealth_id INTEGER NOT NULL REFERENCES pios_wealth(id),
            snapshot TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("PRAGMA user_version=4")


def budget_version(db, version=None):
    if db.execute("PRAGMA user_version").fetchone()[0] < 4:
        return None
    return db.execute("""SELECT * FROM pios_budgets WHERE ? IS NULL OR id=?
                         ORDER BY id DESC LIMIT 1""", (version, version)).fetchone()


def save_budget(db, wealth_id, snapshot):
    enable_budgets(db)
    return db.execute("INSERT INTO pios_budgets(wealth_id,snapshot) VALUES (?,?)",
                      (wealth_id, snapshot)).lastrowid


def save_fund(db, row):
    enable_funds(db)
    db.execute("""INSERT INTO pios_funds
        (account_id,external_id,day,kind,currency,amount,debt,peer,target_currency,received)
        VALUES (:account_id,:external_id,:day,:kind,:currency,:amount,:debt,:peer,:target_currency,:received)
    """, row)


def undo_fund(db, entry_id):
    db.execute("UPDATE pios_funds SET undone_at=CURRENT_TIMESTAMP WHERE id=?", (entry_id,))


def register(db, broker, alias):
    account = uuid4().hex
    try:
        db.execute("INSERT INTO pios_accounts(id, broker, alias) VALUES (?,?,?)",
                   (account, broker, alias))
    except sqlite3.IntegrityError as exc:
        raise LedgerConflict("账户别名已存在") from exc
    return account


def accounts(db):
    return [dict(row) for row in db.execute("SELECT * FROM pios_accounts ORDER BY rowid")]


def all_histories(db, accounts):
    """Read a consistent broker snapshot in entry order without two queries per account."""
    histories = {a["id"]: [] for a in accounts}
    for row in db.execute("SELECT *, undone_at IS NOT NULL AS cancelled FROM pios_entries ORDER BY id"):
        if row["account_id"] not in histories:
            raise LedgerConflict("分户流水缺少所属账户")
        histories[row["account_id"]].append(dict(row))
    return histories


def account_revision(db, account):
    """Match holdings.revision for raw broker rows without materializing all trades."""
    row = db.execute("""
        SELECT count(e.id) + count(e.undone_at)
        FROM pios_accounts a LEFT JOIN pios_entries e ON e.account_id=a.id
        WHERE a.id=? GROUP BY a.id""", (account,)).fetchone()
    if row is None:
        raise LedgerConflict("未知账户")
    return row[0]


def assignment_state(db, account, symbol):
    revision = account_revision(db, account)
    overlaps = {}
    for owner, alias, entry_id in db.execute("""
            SELECT a.id,a.alias,e.id FROM pios_entries e JOIN pios_accounts a ON a.id=e.account_id
            WHERE e.symbol=? AND e.undone_at IS NULL ORDER BY a.rowid,e.id""", (symbol,)):
        overlaps.setdefault(owner, (alias, []))[1].append(entry_id)
    return revision, overlaps


def symbol_history(db, account, symbol):
    return [dict(row) for row in db.execute("""
        SELECT id,external_id,source_line,symbol,day,kind,quantity,price,fee,undone_at IS NOT NULL AS cancelled
        FROM pios_entries WHERE account_id=? AND symbol=? ORDER BY id
    """, (account, symbol))]


def history(db, account):
    if not db.execute("SELECT 1 FROM pios_accounts WHERE id=?", (account,)).fetchone():
        raise LedgerConflict("未知账户")
    return [dict(row) for row in db.execute("""
        SELECT *, undone_at IS NOT NULL AS cancelled
        FROM pios_entries WHERE account_id=? ORDER BY id
    """, (account,))]


def insert(db, account, rows):
    rows = list(rows)
    if any(r["kind"] == "split" for r in rows):
        enable_funds(db)  # Older readers would interpret split factors as purchases.
    batch = uuid4().hex
    db.executemany("""INSERT INTO pios_entries
        (account_id, batch, external_id, source_line, symbol, day, kind, quantity, price, fee)
        VALUES (:account, :batch, :external_id, :line, :symbol, :day, :kind, :quantity, :price, :fee)
    """, (dict(row, account=account, batch=batch) for row in rows))
    return batch


def undo(db, account, batch):
    if account_origins.protected(db, batch):
        raise LedgerConflict("原账本归户批次不可作为普通流水撤销")
    latest = db.execute("""SELECT batch FROM pios_entries
        WHERE account_id=? AND undone_at IS NULL ORDER BY id DESC LIMIT 1""", (account,)).fetchone()
    if not latest or latest[0] != batch:
        raise LedgerConflict("只能撤销本账户最近一批有效导入")
    db.execute("""UPDATE pios_entries SET undone_at=CURRENT_TIMESTAMP
        WHERE account_id=? AND batch=? AND undone_at IS NULL""", (account, batch))


def enable_decisions(db):
    enable_budgets(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 4:
        db.execute("""CREATE TABLE pios_decisions (
            id INTEGER PRIMARY KEY, asset TEXT NOT NULL, horizon TEXT NOT NULL,
            version INTEGER NOT NULL, snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
            UNIQUE(asset,horizon,version))""")
        db.execute("PRAGMA user_version=5")


def decisions(db, asset=None, horizon=None, *, latest_only=False):
    if db.execute("PRAGMA user_version").fetchone()[0] < 5:
        return []
    query = "SELECT * FROM pios_decisions WHERE 1=1"
    params = []
    if asset is not None:
        query += " AND asset=?"
        params.append(asset)
    if horizon is not None:
        query += " AND horizon=?"
        params.append(horizon)
    query += " ORDER BY id DESC"
    if latest_only:
        query += " LIMIT 1"
    return [dict(row, snapshot=json.loads(row["snapshot"])) for row in db.execute(query, params)]


def occupied_reservations(db, asset, horizon, today):
    """Only the newest decision in each other chain can hold a reservation."""
    if db.execute("PRAGMA user_version").fetchone()[0] < 5:
        return set()
    rows = db.execute("""SELECT snapshot FROM pios_decisions WHERE id IN (
        SELECT max(id) FROM pios_decisions WHERE NOT (asset=? AND horizon=?)
        GROUP BY asset, horizon)""", (asset, horizon))
    actions = (json.loads(row[0])["action"] for row in rows)
    return {a["reservation"] for a in actions if a["status"] == "approved" and a["expires"] >= today}


def append_decision(db, snapshot, stamp):
    enable_decisions(db)
    action = snapshot["action"]
    key = (action["asset_id"], action["horizon"])
    previous = db.execute("SELECT max(version) FROM pios_decisions WHERE asset=? AND horizon=?", key).fetchone()[0]
    if (previous or 0) != action["previous"]:
        raise LedgerConflict("决策已修订，请刷新后重试")
    return db.execute("INSERT INTO pios_decisions(asset,horizon,version,snapshot,recorded_at) VALUES (?,?,?,?,?)",
                      (*key, action["previous"] + 1, json.dumps(snapshot, ensure_ascii=False), stamp)).lastrowid


def check_decisions(db):
    versions = {}
    for row in reversed(decisions(db)):
        snapshot = row["snapshot"]
        key = row["asset"], row["horizon"]
        action = snapshot["action"]
        if ((action["asset_id"], action["horizon"]) != key or action["previous"] != versions.get(key, 0)
                or row["version"] != action["previous"] + 1):
            raise ValueError("决策版本链不一致")
        versions[key] = row["version"]
        for name, lookup in (("wealth_version", wealth_version), ("budget_version", budget_version)):
            if snapshot[name] and not lookup(db, snapshot[name]):
                raise ValueError("决策引用的估值或预算不存在")


def enable_sim_plans(db):
    enable_decisions(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 5:
        db.execute("""CREATE TABLE pios_sim_plans (
            id INTEGER PRIMARY KEY, decision_id INTEGER NOT NULL UNIQUE REFERENCES pios_decisions(id),
            account_id TEXT NOT NULL REFERENCES pios_accounts(id),
            snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL)""")
        _create_checks(db)
        db.execute("PRAGMA user_version=6")

def _create_checks(db):
    db.execute("""CREATE TABLE pios_sim_checks (
        id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES pios_sim_plans(id),
        snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX pios_sim_history ON pios_sim_checks(plan_id, id)")


def sim_plans(db, plan_id=None, *, decision_id=None):
    if db.execute("PRAGMA user_version").fetchone()[0] < 6:
        return []
    if decision_id is not None:
        rows = db.execute("SELECT * FROM pios_sim_plans WHERE decision_id=? ORDER BY id", (decision_id,))
    elif plan_id is not None:
        rows = db.execute("SELECT * FROM pios_sim_plans WHERE id=?", (plan_id,))
    else:
        rows = db.execute("SELECT * FROM pios_sim_plans ORDER BY id DESC")
    # Keep existing review snapshots comparable after the v10 upgrade.
    return [dict(id=row["id"], decision_id=row["decision_id"], account_id=row["account_id"],
                 snapshot=json.loads(row["snapshot"]), recorded_at=row["recorded_at"]) for row in rows]


def save_sim_plan(db, snapshot, stamp):
    enable_sim_plans(db)
    terms = snapshot["terms"]
    if terms.get("planned_quantity") is not None:
        enable_multi(db)
    if db.execute("PRAGMA user_version").fetchone()[0] >= 10:
        return db.execute("""INSERT INTO pios_sim_plans(decision_id,account_id,snapshot,recorded_at,batch)
            SELECT ?,?,?,?,coalesce(max(batch),0)+1 FROM pios_sim_plans WHERE decision_id=?""",
            (terms["decision_id"], terms["account_id"], json.dumps(snapshot, ensure_ascii=False),
             stamp, terms["decision_id"])).lastrowid
    try:
        return db.execute("""INSERT INTO pios_sim_plans(decision_id, account_id, snapshot, recorded_at)
            VALUES (?,?,?,?)""", (terms["decision_id"], terms["account_id"],
                                  json.dumps(snapshot, ensure_ascii=False), stamp)).lastrowid
    except sqlite3.IntegrityError as exc:
        raise LedgerConflict("该决策已有模拟计划或账户无效") from exc


def save_sim_check(db, plan_id, snapshot, stamp):
    return db.execute("INSERT INTO pios_sim_checks(plan_id,snapshot,recorded_at) VALUES (?,?,?)",
                      (plan_id, json.dumps(snapshot, ensure_ascii=False), stamp)).lastrowid


def sim_checks(db, plan_id, *, latest_only=False):
    query = "SELECT * FROM pios_sim_checks WHERE plan_id=? ORDER BY id DESC"
    rows = db.execute(query + (" LIMIT 1" if latest_only else ""), (plan_id,))
    return [dict(row, snapshot=json.loads(row["snapshot"])) for row in rows]


def sim_notice_history(db, plan_id, through):
    """Read only this plan's archived checks, in commit order through the requested ID."""
    if db.execute("PRAGMA user_version").fetchone()[0] < 6 or not db.execute(
            "SELECT 1 FROM pios_sim_plans WHERE id=?", (plan_id,)).fetchone():
        return None
    rows = db.execute("""SELECT id,snapshot,recorded_at FROM pios_sim_checks
                         WHERE plan_id=? AND id<=? ORDER BY id""",
                      (plan_id, through if through is not None else 2**63-1))
    return [dict(row, snapshot=json.loads(row["snapshot"])) for row in rows]


def sim_notice_page(db, after, through, limit):
    """Read a bounded global page plus one predecessor per plan in the same snapshot."""
    if db.execute("PRAGMA user_version").fetchone()[0] < 6:
        return None if after or through else (0, 0, {})
    if through is None:
        through = db.execute("SELECT coalesce(max(id),0) FROM pios_sim_checks").fetchone()[0]
    if after > through or any(
            key and not db.execute("SELECT 1 FROM pios_sim_checks WHERE id=?", (key,)).fetchone()
            for key in (after, through)):
        return None

    rows = db.execute("""WITH page AS (
            SELECT id,plan_id FROM pios_sim_checks
            WHERE id>:after AND id<=:through ORDER BY id LIMIT :limit
        ), selected AS (
            SELECT id FROM page
            UNION ALL
            SELECT (SELECT id FROM pios_sim_checks
                    WHERE plan_id=t.plan_id AND id<=:after ORDER BY id DESC LIMIT 1)
            FROM (SELECT DISTINCT plan_id FROM page) t
        )
        SELECT c.id,c.plan_id,c.snapshot,c.recorded_at,p.decision_id,d.asset
        FROM selected s JOIN pios_sim_checks c ON c.id=s.id
        LEFT JOIN pios_sim_plans p ON p.id=c.plan_id
        LEFT JOIN pios_decisions d ON d.id=p.decision_id
        ORDER BY c.id""", dict(after=after, through=through, limit=limit))
    groups = {}
    cursor = after
    for row in rows:
        if not row["asset"]:
            raise ValueError("模拟检查缺少关联计划或决策")
        groups.setdefault(row["plan_id"], []).append(dict(row, snapshot=json.loads(row["snapshot"])))
        cursor = row["id"]
    return cursor, through, groups


def check_sim_plans(db):
    history = {r["id"]: r for r in decisions(db)}
    for row in sim_plans(db):
        terms = row["snapshot"]["terms"]
        decision = history.get(row["decision_id"])
        if (not decision or decision["snapshot"]["action"]["status"] != "approved"
                or terms["account_id"] != row["account_id"] or terms["decision_id"] != decision["id"]
                or terms["asset_id"] != decision["asset"] or terms["horizon"] != decision["horizon"]):
            raise ValueError("模拟计划与批准决策不一致")
        for event in sim_checks(db, row["id"]):
            if event["snapshot"]["status"] not in ("blocked", "waiting", "alert"):
                raise ValueError("模拟触发记录状态无效")


def enable_sim_events(db):
    enable_sim_plans(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 6:
        _create_events(db)
        db.execute("PRAGMA user_version=7")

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


def sim_events(db, *, plan_id=None, key=None):
    if db.execute("PRAGMA user_version").fetchone()[0] < 7:
        return []
    query = "SELECT * FROM pios_sim_events"
    params = ()
    if key is not None:
        query += " WHERE account_id=? AND ref=?"
        params = key
    elif plan_id is not None:
        query += " WHERE plan_id=?"
        params = (plan_id,)
    return [dict(row, snapshot=json.loads(row["snapshot"])) for row in db.execute(query+" ORDER BY id", params)]


def append_sim_event(db, snapshot, stamp):
    enable_sim_events(db)
    item = snapshot["event"]
    if item["kind"] == "reduce":
        enable_multi(db)
    return db.execute("""INSERT INTO pios_sim_events(account_id,plan_id,ref,kind,snapshot,recorded_at)
        VALUES (?,?,?,?,?,?)""", (item["account_id"], item.get("plan_id"), item["ref"], item["kind"],
                                  json.dumps(snapshot, ensure_ascii=False), stamp)).lastrowid


def check_sim_events(db):
    plans = {row["id"]: row for row in sim_plans(db)}
    alerts = {row["id"]: row["plan_id"] for row in db.execute("SELECT * FROM pios_sim_checks")
              if json.loads(row["snapshot"])["status"] == "alert"}
    linked = {}
    held = {}
    last = {}
    for row in sim_events(db):
        snapshot = row["snapshot"]
        event = snapshot["event"]
        plan_id = row["plan_id"]
        if any(event.get(k) != row[k] for k in ("account_id", "plan_id", "ref", "kind")):
            raise ValueError("模拟回执与索引不一致")
        if row["kind"] == "unmatched":
            if plan_id is not None or snapshot["report"] is not None:
                raise ValueError("待核对成交不能关联计划")
            continue
        plan = plans.get(plan_id)
        if (not plan or plan["account_id"] != row["account_id"]
                or plan["snapshot"]["symbol"] != snapshot["symbol"]
                or (row["kind"] == "open") != (plan_id not in last)
                or snapshot["previous"] != last.get(plan_id, 0)):
            raise ValueError("模拟回执计划或版本链不一致")
        if row["kind"] in ("fill", "reduce"):
            quantity = event["quantity"]
            if type(quantity) is not int or quantity < 1:
                raise ValueError("模拟成交数量无效")
            held[plan_id] = held.get(plan_id, 0) + (quantity if row["kind"] == "fill" else -quantity)
            if row["kind"] == "reduce" and (held[plan_id] < 0 or
                    snapshot["execution"]["held"] != held[plan_id] or
                    event["reason"] not in ("price_stop", "invalidation", "rebalance")):
                raise ValueError("模拟减仓与持仓不一致")
        check_id = snapshot.get("check_id")
        if alerts.get(check_id) != plan_id or linked.setdefault(plan_id, check_id) != check_id:
            raise ValueError("模拟回执与报价提醒不一致")
        last[plan_id] = row["id"]


def enable_opportunity_reviews(db):
    enable_sim_events(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 7:
        db.execute("""CREATE TABLE pios_opportunity_reviews (
            id INTEGER PRIMARY KEY, asset TEXT NOT NULL, horizon TEXT NOT NULL,
            opportunity_version INTEGER NOT NULL, version INTEGER NOT NULL,
            snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
            UNIQUE(asset,horizon,opportunity_version,version))""")
        db.execute("PRAGMA user_version=8")


def opportunity_reviews(db, key=None):
    if db.execute("PRAGMA user_version").fetchone()[0] < 8:
        return []
    query = "SELECT * FROM pios_opportunity_reviews"
    if key:
        query += " WHERE asset=? AND horizon=? AND opportunity_version=?"
    return [dict(row, snapshot=json.loads(row["snapshot"]))
            for row in db.execute(query+" ORDER BY id DESC", key or ())]


def append_opportunity_review(db, snapshot, stamp):
    enable_opportunity_reviews(db)
    note = snapshot["note"]
    key = (note["asset_id"], note["horizon"], note["opportunity_version"])
    last = db.execute("""SELECT max(version) FROM pios_opportunity_reviews
        WHERE asset=? AND horizon=? AND opportunity_version=?""", key).fetchone()[0]
    if (last or 0) != note["previous"]:
        raise LedgerConflict("复盘已有新版本，请刷新后重试")
    return db.execute("""INSERT INTO pios_opportunity_reviews
        (asset,horizon,opportunity_version,version,snapshot,recorded_at) VALUES (?,?,?,?,?,?)""",
        (*key, note["previous"]+1, json.dumps(snapshot, ensure_ascii=False), stamp)).lastrowid


def check_opportunity_reviews(db):
    versions = {}
    decisions_by_id = {r["id"]: r for r in decisions(db)}
    events = {r["id"]: r for r in sim_events(db)}
    plans = {r["id"]: r for r in sim_plans(db)}
    for row in reversed(opportunity_reviews(db)):
        snap = row["snapshot"]
        note = snap["note"]
        case = snap["case"]
        opp = case["opportunity"]
        item = opp["item"]
        key = (row["asset"], row["horizon"], row["opportunity_version"])
        if (key != (item["asset_id"], item["horizon"], opp["version"])
                or key != (note["asset_id"], note["horizon"], note["opportunity_version"])
                or versions.get(key, 0) != note["previous"] or row["version"] != note["previous"]+1
                or (row["recorded_at"][:10] < item["due"] and note["outcome"] != "pending")
                or snap["proposal_status"] != ("pending" if note["proposal"] else None)):
            raise ValueError("复盘版本、到期日或提案状态不一致")
        versions[key] = row["version"]
        traded = False
        for link in case["links"]:
            decision = decisions_by_id.get(link["decision"]["id"])
            if decision != link["decision"] or decision["snapshot"]["opportunity"] != opp:
                raise ValueError("复盘与原始决策不一致")
            plan = link["plan"]
            if plan and (plans.get(plan["id"]) != plan or plan["decision_id"] != decision["id"]):
                raise ValueError("复盘与模拟计划不一致")
            for event in link["events"]:
                if not plan or events.get(event["id"]) != event or event["plan_id"] != plan["id"]:
                    raise ValueError("复盘与模拟回执不一致")
                traded |= event["kind"] == "fill"
        if traded != case["traded"]:
            raise ValueError("复盘成交分类不一致")


def enable_stress(db):
    enable_opportunity_reviews(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 8:
        db.execute("""CREATE TABLE pios_stress (
            id INTEGER PRIMARY KEY, wealth_id INTEGER NOT NULL REFERENCES pios_wealth(id),
            snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("PRAGMA user_version=9")


def enable_multi(db):
    """Rebuild both children with the parent in the caller's write transaction."""
    enable_stress(db)
    if db.execute("PRAGMA user_version").fetchone()[0] != 9:
        return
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
    db.execute("PRAGMA user_version=10")


def stress_history(db, version):
    if db.execute("PRAGMA user_version").fetchone()[0] < 9:
        return []
    return [dict(row, snapshot=json.loads(row["snapshot"])) for row in db.execute(
        "SELECT * FROM pios_stress WHERE wealth_id=? ORDER BY id DESC", (version,))]


def append_stress(db, snapshot):
    enable_stress(db)
    version = snapshot["version"]
    last = db.execute("SELECT max(id) FROM pios_stress WHERE wealth_id=?", (version,)).fetchone()[0]
    if snapshot["previous"] != (last or 0):
        raise LedgerConflict("该估值已有更新的压力记录，请重新试算")
    return db.execute("INSERT INTO pios_stress(wealth_id,snapshot) VALUES (?,?)",
                      (version, json.dumps(snapshot, ensure_ascii=False))).lastrowid


def check_stress(db):
    last = {}
    for key, version, raw in db.execute("SELECT id,wealth_id,snapshot FROM pios_stress ORDER BY id"):
        item = json.loads(raw)
        if (item["version"] != version or item["previous"] != last.get(version, 0)
                or item["actor"] != "owner" or not item["reason"].strip()
                or item["decision"] not in ("approved", "declined")
                or len(item["comparison"]) != 3 or len(item["inputs"]["shocks"]) != 5):
            raise ValueError("压力试算记录与估值版本不一致")
        last[version] = key


def enable_journal(db):
    enable_multi(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 10:
        db.execute("""CREATE TABLE pios_journal (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('diary','rule')),
            subject TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0),
            review_id INTEGER REFERENCES pios_opportunity_reviews(id),
            snapshot TEXT NOT NULL, recorded_at TEXT NOT NULL,
            UNIQUE(kind,subject,version))""")
        db.execute("PRAGMA user_version=11")


def journal(db):
    if db.execute("PRAGMA user_version").fetchone()[0] < 11:
        return []
    return [dict(row, snapshot=json.loads(row["snapshot"]))
            for row in db.execute("SELECT * FROM pios_journal ORDER BY id DESC")]


def append_journal(db, snap, stamp):
    enable_journal(db)
    return db.execute("""INSERT INTO pios_journal(kind,subject,version,review_id,snapshot,recorded_at)
                         VALUES (?,?,?,?,?,?)""", (snap["kind"], snap["subject"], snap["previous"]+1,
                         snap["review_id"], json.dumps(snap, ensure_ascii=False), stamp)).lastrowid


def check_journal(db):
    history = {}
    proposals = {r["id"]: r["snapshot"]["note"].get("proposal") for r in opportunity_reviews(db)}
    for row in reversed(journal(db)):
        snap = row["snapshot"]
        revisions = history.setdefault((row["kind"], row["subject"]), [])
        if (any(row[k] != snap[k] for k in ("kind", "subject", "review_id"))
                or row["version"] != len(revisions)+1 or snap["previous"] != len(revisions)
                or snap["effective"] > row["recorded_at"][:10] or not snap["text"].strip()):
            raise ValueError("知识记录版本或日期不一致")
        if row["kind"] == "rule":
            source = snap.get("restore")
            if (snap["effective"] != row["recorded_at"][:10] or snap.get("approved") is not True
                    or proposals.get(row["review_id"]) != snap["text"]
                    or (source is not None and (not 1 <= source <= len(revisions)
                        or revisions[source-1]["review_id"] != snap["review_id"]))):
                raise ValueError("原则与原提案不一致")
        elif (row["subject"] != snap["effective"] or not 0 <= snap["minutes"] <= 1440):
            raise ValueError("投资日记日期或用时无效")
        revisions.append(row)
