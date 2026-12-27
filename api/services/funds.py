"""Preview and confirm local cash movements against one consistent account snapshot."""

from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from importlib import import_module
from decimal import Decimal
import json

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from api.services import holdings as positions, local_actions
from data import holdings
from data import account_ledger as ledger
from data.funds import CURRENCIES, replay
from utils.market_calendar import us_reference_close


def _read(db):
    histories = ledger.all_histories(db, ledger.accounts(db))
    accounts = list(histories)
    rows = ledger.fund_rows(db)
    trades = [t for entries in histories.values() for t in entries]
    revision = sha256(json.dumps([accounts, rows, trades], sort_keys=True).encode()).hexdigest()
    return accounts, rows, trades, revision


def _report(accounts, rows, trades, revision):
    result = replay(accounts, rows, trades)
    latest = next((r for r in reversed(rows) if not r["undone_at"]), None)
    result.update(revision=revision, latest=latest, currencies=CURRENCIES)
    return jsonable_encoder(result, custom_encoder={Decimal: str})


def overview(path):
    if not path.exists():
        return _report([], [], [], "")
    with ledger.transaction(path) as db:
        return _report(*_read(db))


def _cached_close(cache, symbol, day):
    # Local OHLCV only. Never send account symbols to a quote service.
    frame = cache.load(symbol, (day - timedelta(days=30)).isoformat(), day.isoformat())
    if frame.empty or "Close" not in frame:
        return None
    for stamp, raw in frame["Close"].dropna().iloc[::-1].items():
        price = Decimal(str(raw))
        if price.is_finite() and price > 0 and stamp.date() <= day:
            return stamp.date().isoformat(), format(price, ".6f")
    return None


def assets(path, config, cache):
    """One account and currency per row, with a shared ledger revision."""
    if not path.exists():
        return dict(revision="", items=[], totals=[])
    with ledger.transaction(path) as db:
        accounts, rows, trades, revision = _read(db)
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "currency_assets", None)):
            raise ImportError
    except (ImportError, AttributeError, OSError) as exc:
        raise HTTPException(503, "账户资产需要 pios_core 0.22.0 或更新版本，请升级并重启 API") from exc
    cash = {(r["account_id"], r["currency"]): (format(r["cash"], "f"), format(r["debt"], "f"))
            for r in replay(accounts, rows, trades)["balances"]}
    day = date.today()
    catalog = positions.instruments(config, day)
    groups = defaultdict(list)
    for trade in trades:
        if not trade["cancelled"] and trade["day"] <= day.isoformat():
            unit = positions.asset_for(catalog, trade["symbol"], day)["currency"]
            groups[trade["account_id"], unit].append(trade)
    prices, by_currency = {}, defaultdict(list)
    for key in sorted(cash.keys() | groups.keys()):
        owner, unit = key
        entries = groups.get(key, [])
        symbols = {s: b for s, b in holdings.balances(entries).items() if b["quantity"]}
        if not symbols and key not in cash:
            continue
        closes, days = {}, set()
        for symbol, position in symbols.items():
            if unit == "XXX":
                continue
            if symbol not in prices:
                prices[symbol] = _cached_close(cache, symbol, day)
            quote = prices[symbol]
            # A holiday entry may legitimately follow the last US close.
            # Never carry a pre-split price across a split.
            holiday_close = (quote and unit == "USD" and quote[0] < position["last_day"]
                             and not any(r["symbol"] == symbol and r["kind"] == "split"
                                         and r["day"] > quote[0] for r in entries)
                             and us_reference_close(date.fromisoformat(position["last_day"])) == quote[0])
            if quote and (quote[0] >= position["last_day"] or holiday_close):
                closes[symbol] = quote[1]
                days.add(quote[0])
        book = (positions.cycle_trades(entries), closes, cash.get(key))
        by_currency[unit].append((owner, book, symbols.keys() - closes.keys(), days))

    def line(unit, amounts, missing, days):
        total, value, pnl, net = amounts
        return dict(currency=unit, assets=total, market_value=value, holding_pnl=pnl,
                    cash=net, missing=sorted(missing), quote_days=sorted(days))

    items, totals = [], []
    for unit, parts in sorted(by_currency.items()):
        try:
            amounts, combined = core.currency_assets([part[1] for part in parts])
        except (TypeError, ValueError, ArithmeticError, RuntimeError) as exc:
            raise HTTPException(409, "账户资产核算失败，请核对持仓与资金记录") from exc
        missing_all, days_all = set(), set()
        for (owner, _, missing, days), account in zip(parts, amounts, strict=True):
            items.append(dict(account_id=owner, **line(unit, account, missing, days)))
            missing_all.update(missing)
            days_all.update(days)
        if unit != "XXX":
            totals.append(dict(accounts=len(parts), **line(unit, combined, missing_all, days_all)))
    return dict(revision=revision, items=items, totals=totals)


def _simulate(accounts, rows, trades, row):
    candidate = dict(row, id=(rows[-1]["id"] if rows else 0) + 1)
    result = replay(accounts, [*rows, candidate], trades, validating=candidate)
    impacts = [r for r in result["history"] if r["id"] == candidate["id"] and r["kind"] == row["kind"]]
    balances = [b for b in result["balances"] if any(
        (b["account_id"], b["currency"]) == (r["account_id"], r["currency"]) for r in impacts)]
    return jsonable_encoder(dict(impacts=impacts, balances=balances), custom_encoder={Decimal: str})


def preview(path, body):
    row = body.model_dump(mode="json")
    with ledger.transaction(path) as db:
        accounts, rows, trades, revision = _read(db)
        result = _simulate(accounts, rows, trades, row)
    result["token"] = local_actions.remember(("funds", path), (row, revision))
    return result


def confirm(path, token):
    row, revision = local_actions.consume(("funds", path), token)
    with ledger.transaction(path, write=True) as db:
        accounts, rows, trades, current = _read(db)
        if current != revision:
            raise HTTPException(409, "账户、持仓或资金记录已变化，请重新预览")
        _simulate(accounts, rows, trades, row)
        ledger.save_fund(db, row)
    return {"message": "已登记资金记录"}


def undo(path, body):
    with ledger.transaction(path, write=True) as db:
        accounts, rows, trades, revision = _read(db)
        latest = next((r for r in reversed(rows) if not r["undone_at"]), None)
        if revision != body.revision or not latest or latest["id"] != body.id:
            raise HTTPException(409, "只能撤销当前账本最近一笔有效资金记录，请刷新")
        ledger.undo_fund(db, body.id)
        replay(accounts, ledger.fund_rows(db), trades)
    return {"message": "已撤销资金记录，两端余额已同步重算"}
