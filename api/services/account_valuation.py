"""Snapshot broker histories once, price each open symbol once, then replay by currency."""
from collections import defaultdict
from datetime import date, timedelta
import sqlite3

import pandas as pd
from decimal import Decimal
from importlib import import_module

from fastapi import HTTPException

from api.services import holdings as positions
from data import account_ledger as ledger, company_prices, holdings


def current_rows(rows):
    """Select one account's open cycles before aggregation or pagination."""
    effective = [row for row in rows if not row["cancelled"]]
    if not effective:
        return []
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "holding_cycles", None)):
            raise ImportError
    except (AttributeError, ImportError, OSError) as exc:
        raise HTTPException(503, "分户持仓需要支持周期识别的 pios_core，请检查扩展并重启 API") from exc
    try:
        cycles = core.holding_cycles(positions.cycle_trades(effective), {})
        ids = {key for cycle in cycles if not cycle["closed"] for key in cycle["entry_ids"]}
    except (TypeError, ValueError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(409, "分户周期识别失败，请核对流水") from exc
    return [row for row in effective if row["id"] in ids]


class CachedFirst:
    def __init__(self, path, provider):
        self.path = path
        self.provider = provider

    def get_daily(self, symbol, start, end):
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        days = {(first + timedelta(days=i)).isoformat() for i in range((last-first).days + 1)}
        try:
            marks = company_prices.marks(self.path, symbol, symbol, days)
        except sqlite3.Error:
            marks = {}
        if marks:
            return pd.DataFrame({"Close": [float(m["close"]) for m in marks.values()]},
                                index=pd.to_datetime([day for _, day in marks])).sort_index()
        return self.provider.get_daily(symbol, start=start, end=end)


def report(path, config, provider, *, cache_path=None):
    result = dict(revisions={}, currencies={}, quotes={}, missing=[], unknown=[])
    if not path.exists():
        return result
    with ledger.transaction(path) as db:
        histories = ledger.all_histories(db, ledger.accounts(db))
    # Never hold the SQLite snapshot while waiting for market data.
    result["revisions"] = {key: holdings.revision(rows) for key, rows in histories.items()}
    if not any(histories.values()):
        return result
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "broker_portfolio", None)):
            raise ImportError
    except (AttributeError, ImportError, OSError) as exc:
        raise HTTPException(503, "合并估值需要 pios_core 0.20.0 或更新版本。请运行 pipenv run install-core 并重启 API。") from exc

    day = date.today()
    assets = positions.instruments(config, day)
    currencies, active = {}, {}
    groups = defaultdict(list)
    for history in histories.values():
        rows = current_rows(history)
        for symbol, balance in holdings.balances(rows).items():
            if symbol not in currencies:
                currencies[symbol] = positions.asset_for(assets, symbol, day)["currency"]
            if balance["quantity"] and currencies[symbol] != "XXX":
                if symbol not in active or active[symbol]["last_day"] < balance["last_day"]:
                    active[symbol] = balance
        by_currency = defaultdict(list)
        for row in rows:
            if currencies[row["symbol"]] != "XXX":
                by_currency[currencies[row["symbol"]]].append(row)
        for currency, entries in by_currency.items():
            groups[currency].append(positions.cycle_trades(entries))

    for symbol, balance in active.items():
        balance["reference_split_days"] = [r["day"] for history in histories.values()
                                           for r in history if r["symbol"] == symbol
                                           and r["kind"] == "split" and not r["cancelled"]]
    source = CachedFirst(cache_path, provider) if cache_path is not None else provider
    quotes = positions._prices(assets, active, source, day=day)
    result["unknown"] = sorted(s for s, currency in currencies.items() if currency == "XXX")
    result["missing"] = sorted(active.keys() - quotes.keys())
    result["quotes"] = {s: dict(day=q["day"], close=float(q["close"])) for s, q in quotes.items()}
    try:
        closes = {s: format(Decimal(str(q["close"])), ".6f") for s, q in quotes.items()}
        for currency, books in groups.items():
            result["currencies"][currency] = core.broker_portfolio(books, closes)
    except (TypeError, ValueError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(409, "合并估值失败，请核对分户流水和行情") from exc
    return result
