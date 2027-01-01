"""Explicit, foreground R18 worker. No service registration or trading tasks."""
import argparse
import json
import time

from utils.bootstrap import setup_runtime


def update(db, key, coverage, attempts, at):
    from analysis.pios_validation import assess
    from data.r18_forward import observations, check, observation_state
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
    return observation_state(result, payload["rows"], coverage)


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
