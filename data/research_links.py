"""Offline reference checks for a restored account book and its separate research store."""
from contextlib import closing
import json
import sqlite3

from data import account_ledger
from data.account_validation import validate_book


def _references(book):
    opportunities, evidence, briefings = {}, {}, set()

    def remember(records, key, snapshot):
        if key in records and records[key] is not None and records[key] != snapshot:
            raise ValueError("同一研究版本存在冲突的账本快照")
        records[key] = snapshot

    for row in account_ledger.decisions(book):
        snap = row["snapshot"]
        action = snap["action"]
        key = action["asset_id"], action["horizon"], action["opportunity_version"]
        remember(opportunities, key, snap["opportunity"])
        if {r["id"]: r["version"] for r in snap["evidence"]} != action["evidence"]:
            raise ValueError("决策引用与证据快照不一致")
        for record in snap["evidence"]:
            remember(evidence, (record["id"], record["version"]), record)
            ref = record.get("briefing")
            if ref:
                briefings.add((ref["day"], ref["slot"], ref["version"]))
        for record_id, version in snap.get("disclosure_versions", {}).items():
            evidence.setdefault((record_id, version), None)
    for row in account_ledger.opportunity_reviews(book):
        key = row["asset"], row["horizon"], row["opportunity_version"]
        remember(opportunities, key, row["snapshot"]["case"]["opportunity"])
    return opportunities, evidence, briefings


def verify_links(book, research, *, content_digest):
    """Compare exact referenced editions, ignoring later independent revisions."""
    if book.samefile(research):
        raise ValueError("分户库和研究库必须独立")
    with account_ledger.transaction(book.resolve()) as db:
        validate_book(db)
        opportunities, evidence, briefings = _references(db)
    with closing(sqlite3.connect(research.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        source.execute("BEGIN")
        tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "pios_accounts" in tables:
            raise ValueError("研究库不能使用分户账本")

        def check(table, keys, where, matches):
            result = dict(checked=len(keys), missing=0, mismatch=0)
            for key in keys:
                row = source.execute(f"SELECT * FROM {table} WHERE {where}", key).fetchone() if table in tables else None
                if row is None:
                    result["missing"] += 1
                elif not matches(key, row):
                    result["mismatch"] += 1
            return result

        def match_opportunity(key, row):
            value = dict(json.loads(row["payload"]), version=row["version"], recorded_at=row["recorded_at"])
            return value == opportunities[key]

        def match_evidence(key, row):
            value = dict(json.loads(row["payload"]), id=row["id"], version=row["version"],
                         recorded_at=row["recorded_at"])
            ref = value.get("briefing")
            if ref:
                briefings.add((ref["day"], ref["slot"], ref["version"]))
            return (value["published_at"] == row["published_at"] and value["acquired_at"] == row["acquired_at"]
                    and (evidence[key] is None or value == evidence[key]))

        return dict(
            opportunities=check("opportunities", opportunities, "asset_id=? AND horizon=? AND version=?", match_opportunity),
            evidence=check("research_evidence", evidence, "id=? AND version=?", match_evidence),
            briefings=check("research_briefings", briefings, "day=? AND slot=? AND version=?",
                            lambda _, r: content_digest(r["content"]) == r["digest"]),
        )
