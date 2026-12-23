"""Cycle-scoped manual reviews. Read ledger, notes and pair choices in one snapshot."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import sqlite3

from fastapi import HTTPException

from api.schemas.holdings import ReviewFields
from api.services import intraday
from api.services.card_valuations import card_valuations
from api.services import local_actions
from api.services.holdings import asset_for, cycle_trades, instruments
from data import account_ledger, account_origins, holdings
from data.intraday import selections


def _report(rows, quote=None):
    try:
        import pios_core as core
        if core.API_VERSION != 1 or not callable(getattr(core, "holding_summary", None)):
            raise ImportError
        closes = {}
        if quote and quote["close"] is not None:
            closes[quote["symbol"]] = format(Decimal(str(quote["close"])), ".6f")
        return core.holding_summary(cycle_trades(rows), closes)
    except (AttributeError, ImportError, OSError) as exc:
        raise HTTPException(503, "周期复盘需要 pios_core 0.19.0 或更新版本。请在项目根目录运行 pipenv run install-core，完成后重启 API。") from exc
    except (TypeError, ValueError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(409, "请核对周期流水或行情") from exc


def _refs(cycle, by_id):
    return [[i, by_id[i].get("edit_count", 0)] for i in cycle["entry_ids"]]


def _matches(note, refs):
    # Further trades can extend the same cycle, but a changed or removed
    # constituent must never silently rewrite the original decision context.
    saved = note["entries"]
    return bool(saved) and saved == refs[:len(saved)]


def save(cache, change, *, accounts_db=None):
    with local_actions.manual_write(cache.db_path, accounts_db, change.symbol) as db:
        rows = holdings.entries(db)
        day = change.day.isoformat()
        cycle, refs = _validate(rows, change, holdings.cycle_notes(db, day))
        holdings.append_cycle_note(db, change, cycle, refs)


def _validate(rows, change, notes):
    day = change.day.isoformat()
    if change.day > date.today():
        raise HTTPException(422, "请选择今天或之前的日期")
    if change.revision != holdings.revision(rows):
        raise HTTPException(409, "流水已变化，请刷新")
    active = [r for r in rows if r["symbol"] == change.symbol and not r["cancelled"] and r["day"] <= day]
    cycle = next((c for c in _report(active)["cycles"] if c["cycle_id"] == change.cycle_id), None)
    if cycle is None:
        raise HTTPException(409, "所选周期不存在，请刷新")
    refs = _refs(cycle, {r["id"]: r for r in active})
    latest = next((n["id"] for n in notes
                   if n["cycle_id"] == change.cycle_id and _matches(n, refs)), 0)
    if change.previous_id != latest:
        raise HTTPException(409, "周期复盘已更新，请刷新")
    return cycle, refs


def save_account(path, account, change):
    with account_ledger.transaction(path, write=True) as db:
        rows = account_ledger.history(db, account)
        day = change.day.isoformat()
        account_origins.context(db, account, rows, day)
        cycle, refs = _validate(rows, change, account_origins.notes(db, account, day))
        account_origins.append(db, account, change.symbol, cycle["cycle_id"], day,
                               change.fields.model_dump_json(), cycle, refs)



def _attach(items, by_id, notes, legacy, all_rows):
    cards = {c["cycle_id"]: c for c in items}
    refs = {key: _refs(c, by_id) for key, c in cards.items()}
    pending = []
    for note in notes + legacy:
        old = "first_entry" in note
        key = note["first_entry"] if old else note["cycle_id"]
        card = cards.get(key)
        valid = card is not None and card["symbol"] == note["symbol"]
        if valid and old:
            # Legacy snapshots covered the whole symbol. Require a unique cycle
            # and unchanged ledger through the note date before displaying one.
            valid = (sum(c["symbol"] == note["symbol"] and c["opened"] <= note["day"] for c in items) == 1
                     and not any(r["symbol"] == note["symbol"] and (r["cancelled"] or r.get("edit_count"))
                                 for r in all_rows if r["day"] <= note["day"]))
        elif valid:
            valid = _matches(note, refs[key])
        record = {k: note[k] for k in ("id", "symbol", "day", "created_at", "quantity", "basis", "realized")}
        record.update(fields=ReviewFields.model_validate_json(note["fields"]), legacy=old, fees=note.get("fees"),
                      cycle_id=key)
        (card["reviews"] if valid else pending).append(record)
    for item in items:
        item["previous_id"] = next((r["id"] for r in item["reviews"] if not r["legacy"]), 0)
        item["reviews"].sort(key=lambda n: (n["day"], n["created_at"], not n["legacy"], n["id"]), reverse=True)
    return pending


def book(config, cache, day, provider):
    if day > date.today():
        raise HTTPException(422, "请选择今天或之前的日期")
    cutoff = day.isoformat()
    with holdings.ledger(cache.db_path) as db:
        db.execute("BEGIN")
        rows = holdings.entries(db)
        holdings.edit_history(db, rows)
        notes = holdings.cycle_notes(db, cutoff)
        legacy = holdings.review_history(db, cutoff)
        saved = selections(db)
    return _build(config, day, provider, rows, notes, legacy, saved)


def account_book(path, account, config, day, provider):
    if day > date.today():
        raise HTTPException(422, "请选择今天或之前的日期")
    cutoff = day.isoformat()
    with account_ledger.transaction(path) as db:
        rows = account_ledger.history(db, account)
        legacy, saved = account_origins.context(db, account, rows, cutoff)
        notes = account_origins.notes(db, account, cutoff)
    return dict(_build(config, day, provider, rows, notes, legacy, saved), account=account, writable=True)


def _build(config, day, provider, rows, notes, legacy, saved):
    cutoff = day.isoformat()
    grouped = defaultdict(list)
    by_id = {}
    for row in rows:
        if not row["cancelled"] and row["day"] <= cutoff:
            grouped[row["symbol"]].append(row)
            by_id[row["id"]] = row
    assets = instruments(config, day)
    active = {s: p for s, p in holdings.balances(by_id.values(), separate_fees=True).items() if p["quantity"]}
    priced = [s for s in active if assets.get(s, {}).get("eligible")]
    quotes = {q["symbol"]: q for q in card_valuations(day, provider, active, priced)["items"]}
    items, summaries = [], []
    for symbol, trades in grouped.items():
        asset = asset_for(assets, symbol, day)
        report = _report(trades, quotes.get(symbol))
        cycles = report.pop("cycles")
        for cycle in cycles:
            history = [by_id[i] for i in cycle["entry_ids"]]
            opened = date.fromordinal(cycle.pop("opened"))
            last = date.fromordinal(cycle.pop("last"))
            end = last if cycle["closed"] else day
            cycle.update(name=asset["name"], currency=asset["currency"], opened=opened.isoformat(),
                         closed_on=last if cycle["closed"] else None, holding_days=(end-opened).days+1,
                         quote=None if cycle["closed"] else quotes.get(symbol), reviews=[],
                         intraday=intraday.review_matches(history, saved))
            items.append(cycle)
        totals = intraday.review_matches(trades, saved, details=False)["totals"]
        summaries.append(dict(symbol=symbol, currency=asset["currency"], intraday=totals, **report))
    pending = _attach(items, by_id, notes, legacy, rows)
    visible_days = {(r["symbol"], r["day"]) for r in by_id.values()}
    orphaned = intraday.orphaned_matches(saved, visible_days, cutoff)
    for entry in orphaned:
        entry["currency"] = asset_for(assets, entry["symbol"], day)["currency"]
    return dict(target_date=day, revision=holdings.revision(rows), items=items,
                history=list(reversed(by_id.values())), summaries=summaries, pending=pending, orphaned=orphaned)


def sources(path):
    if not path.exists():
        return []
    try:
        with account_ledger.transaction(path) as db:
            return [dict(account=a["id"], alias=a["alias"], broker=a["broker"])
                    for a in account_ledger.accounts(db)]
    except (sqlite3.Error, holdings.LedgerConflict) as exc:
        raise HTTPException(409, "分户账本不可用，请核对配置") from exc
