"""Shared budget occupancy for simulated plans and continuous reviews."""
from fastapi import HTTPException

from data import account_ledger as ledger, simulation_reads


def commitments(db, reservation_id, exclude=None):
    # A reservation may span multiple decisions. Even the plan under review
    # can have invalidated the entire reservation before its latest event.
    plans = [p for p in ledger.sim_plans(db) if p["snapshot"]["reservation_id"] == reservation_id]
    last = {}
    for event in simulation_reads.plan_events(db, [p["id"] for p in plans]):
        if event["snapshot"]["event"].get("reason") == "invalidation":
            raise HTTPException(409, "该预算已记录基本面证伪，请重新研究并申请新预算")
        last[event["plan_id"]] = event

    prior, versions = [], []
    for row in plans:
        if row["id"] == exclude:
            continue
        snap = row["snapshot"]
        latest = last.get(row["id"])
        report = latest["snapshot"]["report"] if latest else dict(
            filled=0, remaining=snap["sizing"]["quantity"], spent="0")
        terms = snap["terms"]
        prior.append((terms["entry"], terms["exit_price"], terms["cost"],
                      report["filled"], report["remaining"], report["spent"]))
        versions.append((row["id"], latest["id"] if latest else 0, terms["risk_pct"]))
    return prior, versions
