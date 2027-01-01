"""Explicit, foreground R18 worker. No service registration or trading tasks."""
import argparse
import json
import math
import time

from utils.bootstrap import setup_runtime


def check(condition):
    if not condition:
        raise ValueError("invalid forward observation")


def observations(request, key, coverage, attempts, at):
    from data import pit_archive as pit
    from data import pios_validation_runs as runs
    check(request["run_id"] == key and request["synthetic"] is False and request["side"] in ("U", "L"))
    check(set(request) <= {"run_id", "synthetic", "side", "rows", "risk", "falsified"})
    check(all(type(request.get(k, False)) is bool for k in ("risk", "falsified")))
    rows = request["rows"]
    check(isinstance(rows, list) and rows and all(isinstance(row, dict) for row in rows))
    days = list(coverage)
    check([r["day"] for r in rows] == days[1:1+len(rows)])
    runs.validate(rows, False)
    # Reconstruct what was observable at each historical decision and measurement.
    # Never substitute a later correction for an earlier version.
    by_day = {}
    for event in attempts:
        if event["status"] == "OBSERVED":
            by_day.setdefault(event["session_date"], []).append(event)
    bounds = pit.grid(days[0], days[len(rows)])
    bound = []
    for i, row in enumerate(rows):
        check(set(row) <= {"day", "p", "b0", "b2", "rf", "trade", "cost", "turnover", "signal",
                           "nav", "gross_bp", "new_debt", "approval", "price_valid", "source",
                           "observed", "signal_at"})
        check(isinstance(row["source"], str) and row["source"].strip() and row["source"].lower().strip() != "test")
        check(type(row["signal"]) is bool and row["nav"] > 0)
        check(all(type(row[k]) is int and 0 <= row[k] <= 10**26 for k in ("nav","trade","new_debt")))
        cost = row.get("cost")
        check(cost is None or (type(cost) is int and 0 <= cost <= 10**26 and (row["trade"] or not cost)))
        check(all(type(row[k]) in (int, float) and math.isfinite(row[k]) for k in ("p","b0","b2","rf","turnover")))
        check(row["turnover"] >= 0 and all(row[k] > -1 for k in ("p","b0","b2","rf")))
        check(coverage[row["day"]]["adjacent_complete"] and pit.utc(row["observed"]) <= at)
        references = {}
        for day, field in ((days[i], "signal_at"), (days[i+1], "observed")):
            events = by_day.get(day, [])
            candidates = [(0, int(e["symbol"] == "SPY"),
                           *(pit.micros(pit.utc(e[k])) for k in
                             ("started_at","received_at","validated_at","committed_at"))) for e in events]
            vix, spy, _, _ = pit.select({day: bounds[day]}, candidates, pit.utc(row[field]))[0]
            check(vix is not None and spy is not None)
            references[field] = {"VIX": events[vix]["receipt"], "SPY": events[spy]["receipt"]}
        bound.append(dict(row, pit_receipts=references))
    return dict(request, rows=bound)


def update(db, key, coverage, attempts, at):
    from analysis.pios_validation import assess
    from data import pios_validation_runs as runs, pios_validation_snapshot as snap
    source = snap.safe(db.parent / "observations.approved.json")
    if not source.is_file():
        return "WAITING_INPUT"
    request = json.loads(source.read_bytes(), object_pairs_hook=snap.unique)
    payload = observations(request, key, coverage, attempts, at)
    with runs.connection(db) as connection:
        previous = connection.execute("SELECT input FROM status_events ORDER BY seq DESC LIMIT 1").fetchone()
        if previous:
            prior = json.loads(previous[0])
            check(prior.get("side") == request["side"] and len(request["rows"]) >= len(prior["rows"]))
    result = runs.append(db, key, payload, assess)
    if (result["state"] in ("NOT_ENOUGH_OBSERVATIONS", "PROSPECTIVE_OBSERVING")
            and len(payload["rows"]) < len(coverage)-1):
        return "INPUT_BEHIND"
    return result["state"]


def tick(collect, monitor):
    from data.r18_forward import checkpoint
    return checkpoint(collect, update if monitor else None)


def main():
    setup_runtime()
    from data.r18_forward import CHECK_SECONDS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="allow scheduled public PIT requests")
    parser.add_argument("--monitor", action="store_true", help="process approved, complete observation prefixes")
    parser.add_argument("--watch", action="store_true", help="stay in foreground until interrupted")
    args = parser.parse_args()
    while True:
        try:
            result = tick(args.collect, args.monitor)
            print(json.dumps(result), flush=True)
            failed = result["monitor"] == "INPUT_BLOCKED" or any(
                status != "OBSERVED" for status in result["capture"].values())
        except Exception as exc:
            print(json.dumps({"status":"BLOCKED", "error":type(exc).__name__}), flush=True)
            failed = True
        if not args.watch:
            return int(failed)
        time.sleep(CHECK_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
