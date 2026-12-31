"""Read simulated activity within the caller's account-ledger transaction."""
import json
import sqlite3

from data import account_ledger as ledger
from data.account_schema import RESERVATION_KEY
from data.holdings import LedgerConflict


def reservation_plans(db, reservation_id):
    """Read only matching snapshots, in the same newest-first order as the ledger."""
    if db.execute("PRAGMA user_version").fetchone()[0] < 6:
        return []
    try:
        # Keep unassigned plans visible so a broken snapshot cannot free budget.
        rows = db.execute(f"""SELECT id,snapshot FROM pios_sim_plans
                              WHERE {RESERVATION_KEY}=? OR {RESERVATION_KEY} IS NULL
                              ORDER BY id DESC""", (reservation_id,))
    except sqlite3.OperationalError as exc:
        if "no such function: json_extract" not in str(exc):
            raise
        rows = db.execute("SELECT id,snapshot FROM pios_sim_plans ORDER BY id DESC")
    plans = []
    for row in rows:
        snapshot = json.loads(row["snapshot"])
        if snapshot.get("reservation_id") is None:
            raise LedgerConflict("模拟计划缺少预算编号，请核对账本")
        if snapshot["reservation_id"] == reservation_id:
            plans.append(dict(id=row["id"], snapshot=snapshot))
    return plans


def plan_events(db, plan_ids):
    """Stream each plan's events in commit order, including superseded reports."""
    if not plan_ids or db.execute("PRAGMA user_version").fetchone()[0] < 7:
        return
    # Stay below SQLite's legacy 999-variable limit.
    for offset in range(0, len(plan_ids), 500):
        batch = plan_ids[offset:offset + 500]
        marks = ",".join("?" for _ in batch)
        rows = db.execute(f"""SELECT plan_id,id,snapshot FROM pios_sim_events
                              WHERE plan_id IN ({marks}) ORDER BY plan_id,id""", batch)
        for row in rows:
            yield dict(row, snapshot=json.loads(row["snapshot"]))


def decision_history(db, decision_id):
    plans = ledger.sim_plans(db, decision_id=decision_id)
    if not plans:
        return []
    by_id = {p["id"]: dict(p, checks=[], order_ref=None) for p in plans}
    checks = db.execute("""SELECT c.* FROM pios_sim_checks c
                           JOIN pios_sim_plans p ON p.id=c.plan_id
                           WHERE p.decision_id=? ORDER BY c.plan_id,c.id DESC""", (decision_id,))
    for row in checks:
        by_id[row["plan_id"]]["checks"].append(dict(row, snapshot=json.loads(row["snapshot"])))
    if db.execute("PRAGMA user_version").fetchone()[0] >= 7:
        orders = db.execute("""SELECT e.plan_id,e.ref FROM pios_sim_events e
                               JOIN pios_sim_plans p ON p.id=e.plan_id
                               WHERE p.decision_id=? AND e.kind='open'""", (decision_id,))
        for row in orders:
            by_id[row["plan_id"]]["order_ref"] = row["ref"]
    return list(by_id.values())
