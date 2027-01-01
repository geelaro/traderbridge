"""Read a single frozen R18 result. No simulation, market lookup or ledger access."""
import json
import os
import sqlite3
from decimal import Decimal
from pathlib import Path

from api.schemas.research_validation import Metric, Monitor, Point, Results, Side, ValidationReport, Watch
from data import pios_validation_runs as runs
from data import pios_validation_snapshot as snapshot


class InvalidReport(Exception):
    pass


def _require(ok):
    if not ok:
        raise InvalidReport()


def _usd(micro):
    _require(type(micro) is int and abs(micro) <= 10**26)
    return format(Decimal(micro).scaleb(-6), "f")


def _series(db, name, start, end):
    points = []
    for i, raw in db.execute("SELECT i,payload FROM observations WHERE name=? AND i>? ORDER BY i", (name, start)):
        row = json.loads(raw)
        _require(row["name"] == name and i == row["index"] == start + len(points) + 1 and i <= end)
        point = Point(day=row["day"], nav=_usd(row["nav"]), exposure=row["exposure"])
        _require(not points or points[-1].day < point.day)
        points.append(point)
    _require(len(points) == end - start)
    return points


def _metrics(db, side, protocol, paths):
    # The final two folds are one locked window. Use the stored aggregate,
    # never compound the folds or reset the daily series in the web layer.
    wf = protocol["walk_forward"]
    start = wf["initial_mark_session"]
    ranges = {"OOS": (start+1, protocol["calendar"]["expected_sessions"]), "locked": wf["locked"]}
    ranges.update({f"F{i}": fold[-2:] for i, fold in enumerate(wf["folds"], 1)})
    days = [x.day for x in paths["P0"]]
    _require(all([x.day for x in series] == days for series in paths.values()))
    _require(days[-1].isoformat() == protocol["calendar"]["last_session"])
    groups = {}
    # B5 has no historical evidence. The B5p trend proxy is labelled separately.
    arms = [f"C1.{arm}" for arm in protocol["rules"]["arms"] if arm != "B5"]
    arms.extend(f"{cost}.P0" for cost in protocol["costs"]["scenarios"] if cost != "C1")
    for arm in arms:
        name = f"{side}.{arm}"
        group = {}
        for period, raw in db.execute("SELECT period,payload FROM metrics WHERE name=?", (name,)):
            if period not in ranges:
                continue
            row = json.loads(raw)
            _require(row["name"] == name and row["period"] == period)
            for key in ("net_cost", "finance", "interest"):
                row[key] = _usd(row[key])
            metric = Metric.model_validate(row)
            first, last = ranges[period]
            _require((metric.first, metric.last, metric.n) ==
                     (days[first-start-1], days[last-start-1], last-first+1))
            group[period] = metric
        _require(group.keys() == ranges.keys())
        groups[arm] = group
    return groups


def _monitor(db):
    event = db.execute("SELECT input,result FROM status_events ORDER BY seq DESC LIMIT 1").fetchone()
    if not event:
        return None
    request, result = map(json.loads, event)
    # The monitor belongs to the whole run and has its own fixed scenario.
    return Monitor.model_validate(dict(result, side=request.get("side")))


_CHECKS = frozenset("""
    oos locked cycles locked_cycles stage1 stage2 trades regimes complete sharpe0 sharpe2
    mdd relative cagr0 cagr2 positive lock0 lock2 lock_mdd lock_cagr c2_sharpe c2_mdd
    robust ci0 ci2
""".split())


def _load(db, side, protocol):
    (key,), = db.execute("SELECT id FROM experiment LIMIT 2").fetchall()
    meta = runs.identity(db, key)
    _require(meta["protocol"] == snapshot.HASH and meta["rules"] == snapshot.RULES
             and meta["schema"] == meta["api"] == 1)
    state, = db.execute("SELECT state FROM attempt WHERE id=? ORDER BY seq DESC LIMIT 1", (key,)).fetchone()
    header = dict(run_id=key, snapshot=meta["snapshot"], protocol=protocol["id"],
                  level=meta["level"], core=meta["core"], state=state, side=side)
    run = db.execute("SELECT gates FROM run WHERE id=?", (key,)).fetchone()
    if state != "PASS":
        _require(run is None)
        return ValidationReport(**header, results=None)
    gate = json.loads(run[0])[side]
    checks = gate["checks"]
    # A–D produces price-only paths. A positive efficacy claim is incompatible
    # with this protocol and must not be displayed as a successful validation.
    _require(gate["engineering_status"] == state and checks.keys() == _CHECKS
             and checks["complete"]["passed"] is False
             and gate["evidence_status"] == "DATA_INSUFFICIENT")
    paths = {arm: _series(db, f"{side}.C1.{arm}", protocol["walk_forward"]["initial_mark_session"],
                          protocol["calendar"]["expected_sessions"]) for arm in ("P0", "B0", "B2")}
    results = Results(evidence=gate["evidence_status"], checks=checks,
                      blockers=checks["complete"]["reason"].split(","), paths=paths,
                      metrics=_metrics(db, side, protocol, paths), monitor=_monitor(db))
    return ValidationReport(**header, results=results)


def read_report(side: Side) -> ValidationReport | None:
    try:
        folder = Path(os.getenv("TRADERBRIDGE_R18_RUN", "review/final"))
        _require(not folder.anchor and folder.parts and ".." not in folder.parts)
        path = runs.checked(snapshot.BASE / folder / "r18.db")
        if not path.exists():
            return None
        protocol = snapshot.protocol()
        with runs.connection(path) as db:
            report = _load(db, side, protocol)
        try:
            status = snapshot.safe(path.with_name("watch.json"))
            if status.exists():
                data = json.loads(status.read_bytes(), object_pairs_hook=snapshot.unique)
                _require(data["run_id"] == report.run_id)
                report.watch = Watch.model_validate(data)
        except (ValueError, TypeError, KeyError, OSError, InvalidReport):
            report.watch_error = True
        return report
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError,
            sqlite3.Error, OverflowError, RecursionError, RuntimeError) as exc:
        raise InvalidReport() from exc
