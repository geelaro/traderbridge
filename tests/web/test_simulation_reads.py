"""Guard query counts, archival order and reservation isolation."""
import sqlite3
from contextlib import closing

import pytest
from fastapi import HTTPException

from api.services.simulation_budget import commitments
from data import account_ledger as ledger, simulation_reads


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.row_factory = sqlite3.Row
        ledger.initialize(conn)
        yield conn


def plan(db, decision=1, reservation="r", *, multi=True):
    terms = dict(account_id="a", decision_id=decision, entry="20", exit_price="19",
                 cost="1", risk_pct="1")
    if multi:
        terms["planned_quantity"] = 3
    return ledger.save_sim_plan(db, dict(terms=terms, sizing=dict(quantity=3),
                                         reservation_id=reservation), "now")


def event(db, key, ref, kind="open", reason=None):
    item = dict(account_id="a", plan_id=key, kind=kind, ref=ref, reason=reason)
    return ledger.append_sim_event(db, dict(event=item, report=dict(filled=1, remaining=2, spent="20")), "now")


def trace_reads(db):
    queries = []
    db.set_trace_callback(lambda sql: queries.append(sql) if sql.startswith("SELECT") else None)
    return queries


def test_legacy_plan_before_events(db):
    key = plan(db, multi=False)
    assert commitments(db, "r") == ([("20", "19", "1", 0, 3, "0")], [(key, 0, "1")])
    assert simulation_reads.decision_history(db, 1) == [dict(ledger.sim_plans(db)[0], checks=[], order_ref=None)]


def test_reservations_span_decisions_and_batches(db):
    first = plan(db)
    event(db, first, "order")
    fill = event(db, first, "fill", "fill")
    other = plan(db, reservation="other")
    event(db, other, "other")
    event(db, other, "cancel", "cancel", "invalidation")
    keys = [plan(db, decision=2) for _ in range(500)]
    queries = trace_reads(db)
    prior, versions = commitments(db, "r")
    assert len(queries) == 3
    assert versions == [(key, 0, "1") for key in reversed(keys)] + [(first, fill, "1")]
    assert prior[-1] == ("20", "19", "1", 1, 2, "20")
    assert commitments(db, "r", exclude=first)[1] == versions[:-1]


def test_earlier_invalidation_blocks_even_excluded_plan(db):
    key = plan(db)
    event(db, key, "order")
    event(db, key, "reduce", "reduce", "invalidation")
    event(db, key, "later", "reduce")
    with pytest.raises(HTTPException) as error:
        commitments(db, "r", exclude=key)
    assert error.value.status_code == 409


def test_history_reads_three_sets_and_keeps_plan_and_check_order(db):
    keys = [plan(db) for _ in range(25)]
    other = plan(db, decision=2)
    for key in keys + [other]:
        ledger.save_sim_check(db, key, dict(status="waiting"), "now")
        ledger.save_sim_check(db, key, dict(status="alert"), "now")
        event(db, key, str(key))
        event(db, key, f"fill-{key}", "fill")
    queries = trace_reads(db)
    history = simulation_reads.decision_history(db, 1)
    assert len(queries) == 3
    assert [row["id"] for row in history] == keys
    for row in history:
        assert row["order_ref"] == str(row["id"])
        assert row["checks"] == ledger.sim_checks(db, row["id"])
        assert row["checks"][:1] == ledger.sim_checks(db, row["id"], latest_only=True)
