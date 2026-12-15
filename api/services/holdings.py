"""Read and record local manual holdings. Strategy results stay independent."""

from datetime import date, timedelta

from fastapi import HTTPException

from api.services import local_actions
from api.services.market_data import fetch_closes
from data import holdings
from data.protocol import classify_symbol
from utils.env import load_toml


def instruments(config):
    result = {}
    for item in config.get("watchlist", []):
        symbol = item["symbol"].strip().upper()
        currency = {"us": "USD", "cn": "CNY"}.get(classify_symbol(symbol))
        if currency:
            result[symbol] = dict(symbol=symbol, name=item.get("name") or symbol, currency=currency)
    return result


def asset_for(choices, symbol):
    return choices.get(symbol) or dict(symbol=symbol, name="已移出观察列表",
                                       currency="CNY" if classify_symbol(symbol) == "cn" else "USD")


def overview(config, cache):
    choices = instruments(config)
    with holdings.ledger(cache.db_path) as db:
        rows = holdings.entries(db)
    balances = []
    for symbol, pos in holdings.balances(rows).items():
        asset = asset_for(choices, symbol)
        balances.append({**asset, **pos})
    return dict(choices=list(choices.values()), balances=balances, history=rows[::-1],
                revision=holdings.revision(rows))


def save(change, cache):
    if change.kind != "undo":
        if change.day > date.today():
            raise HTTPException(422, "日期不能晚于今天")
        if change.kind == "opening" and change.fee:
            raise HTTPException(422, "期初均价应已包含费用")
    # Re-read under the same lock as the settings editor to avoid a stale selector.
    with local_actions.config_lock:
        choices = instruments(load_toml(local_actions.WATCHLIST))
        if change.symbol not in choices:
            raise HTTPException(409, "请先在设置的观察列表中添加该标的")
        try:
            with holdings.ledger(cache.db_path, writing=True) as db:
                holdings.record(db, change)
        except holdings.LedgerConflict as exc:
            raise HTTPException(409, str(exc)) from exc


def quotes(config, cache, provider):
    """Quote only current watchlist holdings, independently of strategy readiness."""
    choices = instruments(config)
    with holdings.ledger(cache.db_path) as db:
        positions = holdings.balances(holdings.entries(db))
    symbols = [s for s, pos in positions.items() if pos["quantity"] and s in choices]
    today = date.today()
    prices, days = fetch_closes(symbols, (today - timedelta(days=30)).isoformat(),
                                today.isoformat(), provider, min_samples=1)
    return {s: {"day": day, "close": prices[s].dropna().iloc[-1]}
            for s, day in days.items() if day >= positions[s]["last_day"]}
