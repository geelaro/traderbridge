"""Review only effective manual positions, including separately archived exits."""
from datetime import date

from fastapi import HTTPException

from api.schemas.holdings import ReviewFields
from api.services.card_valuations import card_valuations
from api.services import local_actions
from api.services.holdings import asset_for, instruments
from data import holdings


def _snapshot(db, day):
    if day > date.today():
        raise HTTPException(422, "请选择今天或之前的日期")
    rows = holdings.entries(db)
    history = [r for r in rows if not r["cancelled"] and r["day"] <= day.isoformat()]
    return holdings.revision(rows), history, holdings.balances(history, separate_fees=True)


def book(config, cache, day):
    with holdings.ledger(cache.db_path) as db:
        db.execute("BEGIN")
        revision, history, positions = _snapshot(db, day)
        notes = holdings.review_history(db, day.isoformat())
    assets = instruments(config, day)
    items = []
    for symbol, pos in positions.items():
        asset = asset_for(assets, symbol, day)
        versions = [dict(row, fields=ReviewFields.model_validate_json(row["fields"]))
                    for row in notes if row["first_entry"] == pos["first_entry"]]
        items.append(dict(**asset, **pos, reviews=versions))
    return dict(revision=revision, target_date=day, items=items, history=history[::-1])


def valuations(cache, day, provider, config):
    with holdings.ledger(cache.db_path) as db:
        revision, _, positions = _snapshot(db, day)
    active = {s: p for s, p in positions.items() if p["quantity"]}
    assets = instruments(config, day)
    priced = [s for s in active if assets.get(s, {}).get("eligible")]
    return dict(card_valuations(day, provider, active, priced), revision=revision)


def save(cache, change, *, accounts_db=None):
    with local_actions.manual_write(cache.db_path, accounts_db, change.symbol) as db:
        revision, _, positions = _snapshot(db, change.day)
        pos = positions.get(change.symbol)
        if not pos:
            raise HTTPException(409, "该日期没有此标的的有效真实持仓记录")
        versions = holdings.review_history(db, change.day.isoformat())
        latest = next((r["id"] for r in versions if r["first_entry"] == pos["first_entry"]), 0)
        if revision != change.revision or latest != change.previous_id:
            raise HTTPException(409, "持仓或复盘已更新，请刷新后重试")
        holdings.append_review(db, change, pos)
