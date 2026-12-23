"""Explicit one-time assignment of a complete manual symbol history."""
from datetime import date

from fastapi import HTTPException

from api.services import cycle_reviews, local_actions
from api.services.ledger_csv import totals
from data import account_ledger, account_origins, holdings, intraday
from utils.env import load_toml


def _snapshot(manual, db, account, symbol):
    history = account_ledger.history(db, account)
    if symbol in account_origins.links(db):
        raise HTTPException(409, "该标的已归户，请刷新持仓")
    if any(r["symbol"] == symbol and not r["cancelled"] for r in history):
        raise HTTPException(409, "目标账户已有该标的流水，不能重复迁入。请先核对两边的成交。")
    config = load_toml(local_actions.WATCHLIST)
    if symbol not in {a["symbol"].strip().upper() for a in config.get("watchlist", [])}:
        raise HTTPException(409, "请先将该标的加入观察列表")
    rows = [r for r in holdings.entries(manual) if r["symbol"] == symbol]
    if not any(not r["cancelled"] for r in rows):
        raise HTTPException(409, "没有可归户的有效流水")
    cutoff = date.max.isoformat()
    others = {a["id"]: (a["alias"], trades) for a in account_ledger.accounts(db) if a["id"] != account
              if (trades := [r["id"] for r in account_ledger.history(db, a["id"])
                             if r["symbol"] == symbol and not r["cancelled"]])}
    return dict(rows=rows, others=others, target=holdings.revision(history), config=local_actions.revision(config),
                notes=[n for n in holdings.cycle_notes(manual, cutoff) if n["symbol"] == symbol],
                legacy=[n for n in holdings.review_history(manual, cutoff) if n["symbol"] == symbol],
                pairs={d: v for (s, d), v in intraday.selections(manual).items() if s == symbol})


def transfer(path, cache, account, symbol, token):
    key = ("assign", path, cache.db_path, account, symbol)
    expected = local_actions.consume(key, token) if token else None
    with local_actions.config_lock, holdings.ledger(cache.db_path, writing=bool(token)) as manual:
        if not token:
            manual.execute("BEGIN")
        with account_ledger.transaction(path, write=bool(token)) as db:
            source = _snapshot(manual, db, account, symbol)
            rows = source["rows"]
            active = [r for r in rows if not r["cancelled"]]
            cycle_reviews._report(active)  # Require compatible Rust replay before changing ownership.
            if not token:
                balance, = totals(holdings.balances([r.copy() for r in active]))
                return dict(token=local_actions.remember(key, source), balance=balance,
                            count=len(active), first=active[0]["day"], last=active[-1]["day"],
                            reviews=len(source["notes"]) + len(source["legacy"]),
                            others=[alias for alias, _ in source["others"].values()])
            if source != expected:
                raise HTTPException(409, "流水、复盘或账户已变化，请重新预览")
            batch = account_ledger.insert(db, account, [
                dict(r, external_id=f"legacy:{r['id']}", line=r["id"]) for r in active])
            account_origins.record(db, account, symbol, batch, source)
            return dict(account=account, symbol=symbol, count=len(active))
