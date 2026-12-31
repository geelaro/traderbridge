"""Explicit local PIT operations. No scheduler, account, signal or execution entrypoints."""
import argparse
import json

from utils.bootstrap import setup_runtime


def main():
    setup_runtime()
    from data import pit_archive as pit
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("collect").add_argument("--retry", action="store_true")
    commands.add_parser("backup")
    commands.add_parser("rescue")
    verify = commands.add_parser("verify")
    verify.add_argument("--head")
    verify.add_argument("--backup")
    report = commands.add_parser("report")
    report.add_argument("first")
    report.add_argument("last")
    report.add_argument("--as-of")
    args = parser.parse_args()
    failed = False
    if args.action == "collect":
        result = pit.collect(retry=args.retry)
        failed = not all(result["timely"].values()) or any(
            x != "OBSERVED" for x in result["attempts"].values())
    elif args.action == "rescue":
        from data.pit_rescue import recover
        result = recover()
    elif args.action == "backup":
        result = dict(head=pit.backup_archive(), verified=True)
    elif args.action == "verify":
        events = pit.replay(backup=args.backup)
        head = events[-1]["receipt"] if events else None
        failed = not head or bool(args.head and head != args.head)
        result = dict(attempts=len(events), head=head, verified=not failed)
    else:
        cutoff = pit.utc(args.as_of) if args.as_of else pit.now()
        result = pit.report(args.first, args.last, cutoff)
    print(json.dumps(result, ensure_ascii=True))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
