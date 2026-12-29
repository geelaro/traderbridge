"""Read and record local manual holdings. Strategy results stay independent."""

from datetime import date, timedelta
from decimal import Decimal
from importlib import import_module
import sqlite3

from fastapi import HTTPException

from api.services import local_actions
from api.services.market_data import fetch_closes
from data import company_prices, holdings
from data.asset_catalog import describe, directory
from utils.env import load_toml
from utils.market_calendar import us_reference_close


def instruments(config, day=None):
    return directory(config, day or date.today())


def asset_for(assets, symbol, day=None):
    asset = assets.get(symbol) or describe(symbol, day or date.today())
    if not asset["listed"]:
        return {**asset, "name": "已移出观察列表 · 待核对"}
    if not asset["eligible"]:
        return {**asset, "name": asset["name"] + " · 仅保留历史记录"}
    return asset


def overview(config, cache, *, writable=True):
    assets = instruments(config)
    choices = [a for a in assets.values() if a["eligible"]]
    with holdings.ledger(cache.db_path) as db:
        db.execute("BEGIN")
        rows = holdings.entries(db)
        holdings.edit_history(db, rows)
        imported = holdings.imported_ids(db)
    for row in rows:
        row["editable"] = (writable and not row["cancelled"] and row["id"] not in imported
                           and bool(assets.get(row["symbol"], {}).get("listed")))
    balances = []
    for symbol, pos in holdings.balances(rows, separate_fees=True).items():
        asset = asset_for(assets, symbol)
        balances.append({**asset, **pos})
    return dict(choices=choices, balances=balances, history=rows[::-1],
                revision=holdings.revision(rows))


def validate_change(change, config, *, separate_fees=False):
    if change.kind != "undo":
        if change.day > date.today():
            raise HTTPException(422, "日期不能晚于今天")
        if not separate_fees and change.kind == "opening" and change.fee:
            raise HTTPException(422, "期初均价应已包含费用")
    current = instruments(config).get(change.symbol)
    if not current or not current["listed"]:
        raise HTTPException(409, "请先在设置的观察列表中添加该标的")
    if change.kind in ("opening", "buy"):
        asset = instruments(config, change.day)[change.symbol]
        if not (asset["eligible"] and current["eligible"] and asset["asset_id"] == current["asset_id"]):
            raise HTTPException(409, "该标的仅作指标、代码无效或标识不一致，不能新增真实持仓")


def save(change, cache, *, correcting=False, accounts_db=None):
    # Re-read under the same lock as the settings editor to avoid a stale selector.
    with local_actions.config_lock:
        config = load_toml(local_actions.WATCHLIST)
        validate_change(change, config, separate_fees=True)
        # A legacy balance can still be reduced or its last entry undone.
        # Ledger validation rejects oversells and unrelated undo requests.
        try:
            with local_actions.manual_write(cache.db_path, accounts_db, change.symbol) as db:
                if correcting:
                    holdings.correct(db, change)
                else:
                    holdings.record(db, change)
        except holdings.LedgerConflict as exc:
            raise HTTPException(409, str(exc)) from exc


def quotes(config, cache, provider):
    """Quote only current watchlist holdings, independently of strategy readiness."""
    choices = instruments(config)
    with holdings.ledger(cache.db_path) as db:
        positions = holdings.balances(holdings.entries(db))
    return _prices(choices, positions, provider)


def _prices(choices, positions, provider, *, day=None, cache_path=None):
    symbols = [s for s, pos in positions.items() if pos["quantity"] and choices.get(s, {}).get("eligible")]
    today = day or date.today()
    start = today - timedelta(days=30)
    quotes = {}
    if cache_path is not None and symbols:
        dates = {(start + timedelta(days=i)).isoformat() for i in range(31)}
        try:
            marks = company_prices.marks_for_symbols(cache_path, symbols, dates)
        except sqlite3.Error:
            marks = {}
        for (symbol, stamp), mark in marks.items():
            if symbol not in quotes or stamp > quotes[symbol]["day"]:
                quotes[symbol] = {"day": stamp, "close": float(mark["close"])}

    # A stale local mark still counts as a hit. Apply the position's date
    # and split rules after fallback, just as for provider-supplied quotes.
    missing = [s for s in symbols if s not in quotes]
    if missing:
        prices, days = fetch_closes(missing, start.isoformat(), today.isoformat(), provider, min_samples=1)
        for symbol, stamp in days.items():
            quotes[symbol] = {"day": stamp, "close": prices[symbol].dropna().iloc[-1]}

    def usable(symbol, quote_day):
        position = positions[symbol]
        if quote_day >= position["last_day"]:
            return True
        splits = position.get("reference_split_days")
        return (splits is not None and choices[symbol]["currency"] == "USD"
                and not any(d > quote_day for d in splits)
                and us_reference_close(date.fromisoformat(position["last_day"])) == quote_day)
    return {s: quotes[s] for s in symbols if s in quotes and usable(s, quotes[s]["day"])}


def valuation(config, cache, provider):
    choices = instruments(config)
    with holdings.ledger(cache.db_path) as db:
        db.execute("BEGIN")
        rows = holdings.entries(db)
    positions = holdings.balances(rows)
    prices = _prices(choices, positions, provider)
    result = dict(revision=holdings.revision(rows), quotes=prices, marks={}, totals={}, fees={}, issues=[])
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "holding_breakdown", None)):
            raise ImportError
    except (ImportError, AttributeError, OSError):
        result["issues"].append("摊薄成本、累计费用和总盈亏需要兼容的 pios_core 0.15.0 或更新版本")
        return result
    trades = {symbol: [] for symbol in positions}
    for row in rows:
        if not row["cancelled"]:
            trades[row["symbol"]].append((row["kind"], *(format(Decimal(row[k]), "f")
                                            for k in ("quantity", "price", "fee"))))
    for currency in ("USD", "CNY"):
        symbols = [s for s in positions if asset_for(choices, s)["currency"] == currency]
        if not symbols:
            continue
        try:
            inputs = [(format(Decimal(str(prices[s]["close"])), ".6f") if s in prices else None,
                       trades[s]) for s in symbols]
            marks, total, fees, fee_total = core.holding_breakdown(inputs)
            result["marks"].update({s: dict(adjusted=cost, cumulative=pnl, fees=fee)
                                    for s, (cost, pnl), fee in zip(symbols, marks, fees, strict=True)})
            result["totals"][currency] = total
            result["fees"][currency] = fee_total
        except (ValueError, OverflowError, TypeError, RuntimeError):
            result["issues"].append(currency + " 摊薄成本和累计总盈亏计算失败，请核对流水和行情")
    return result


def cycle_trades(rows):
    return [(r["id"], r["symbol"], date.fromisoformat(r["day"]).toordinal(), r["kind"],
             *(format(Decimal(r[k]).normalize(), "f") for k in ("quantity", "price", "fee")))
            for r in rows]


def cycles(config, cache, provider, day, *, current=False, rows=None):
    """Replay only effective rows as of the trading day, preserving the full edit token."""
    day = day or date.today()
    if day > date.today():
        raise HTTPException(422, "请选择今天或之前的日期")
    try:
        core = import_module("pios_core")
        method = "current_holdings" if current else "holding_cycles"
        if core.API_VERSION != 1 or not callable(getattr(core, method, None)):
            raise ImportError
    except (ImportError, AttributeError, OSError) as exc:
        version = "0.18.0" if current else "0.17.0"
        raise HTTPException(503, f"持仓周期需要兼容的 pios_core {version} 或更新版本。请在项目根目录运行 pipenv run install-core，完成后重启 API。") from exc

    if rows is None:
        rows = holdings.read_entries(cache.db_path)
    active = [r for r in rows if not r["cancelled"] and r["day"] <= day.isoformat()]
    assets = instruments(config, day)
    try:
        # Use the existing quote selector only to avoid fetching closed symbols.
        prices = _prices(assets, holdings.balances(active, separate_fees=True), provider, day=day)
        closes = {s: format(Decimal(str(q["close"])), ".6f") for s, q in prices.items()}
        trades = cycle_trades(active)
        totals = {}
        if current:
            items, groups = [], {}
            currencies = {s: asset_for(assets, s, day)["currency"] for s in {r["symbol"] for r in active}}
            for trade in trades:
                groups.setdefault(currencies[trade[1]], []).append(trade)
            for currency, group in groups.items():
                section = core.current_holdings(group, closes)
                if section["cycles"]:
                    items.extend(section["cycles"])
                    if currency != "XXX":
                        totals[currency] = section["totals"]
        else:
            items = core.holding_cycles(trades, closes)
    except (ValueError, TypeError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(409, "持仓周期核算失败，请核对流水和行情") from exc
    for item in items:
        symbol = item["symbol"]
        item["currency"] = asset_for(assets, symbol, day)["currency"]
        item["opened"] = date.fromordinal(item["opened"])
        item["last"] = date.fromordinal(item["last"])
        item["closed_on"] = item["last"] if item["closed"] else None
        item["quote"] = None if item["closed"] else prices.get(symbol)
    result = dict(day=day, revision=holdings.revision(rows), cycles=items)
    if current:
        result["totals"] = totals
    return result
