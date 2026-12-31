"""End-of-day watchlist and manual portfolio snapshots."""

from datetime import timedelta
from decimal import Decimal

from api.services.holdings import asset_for, instruments
from api.services.json_values import json_value
from api.services.market_data import fetch_closes
from api.services.today import build_market_state, build_positions
from data import holdings
from data.protocol import classify_symbol
from strategy.signal_scanner import SignalScanner


class SignalBuffer:
    """Delay scanner writes until the entire archive is ready."""

    def __init__(self):
        self.rows = []

    def save_signal(self, **row):
        self.rows.append(row)


def portfolio_snapshot(config, day, cache, provider):
    end = day.isoformat()
    with holdings.ledger(cache.db_path) as db:
        rows = [row for row in holdings.entries(db) if row["day"] <= end]
    positions = holdings.balances(rows)
    choices = instruments(config, day)
    symbols = [s for s, pos in positions.items() if pos["quantity"]]
    eligible = [s for s in symbols if choices.get(s, {}).get("eligible")]
    prices, dates = fetch_closes(eligible, (day - timedelta(days=30)).isoformat(),
                                end, provider, min_samples=1)
    items = []
    for symbol in symbols:
        pos = positions[symbol]
        quote = dict(price_as_of=None, close=None, value=None, unrealized=None)
        if dates.get(symbol, "") >= pos["last_day"]:
            close = Decimal(str(prices[symbol].dropna().iloc[-1]))
            value = close * pos["quantity"]
            quote = dict(price_as_of=dates[symbol], close=str(close), value=str(value),
                         unrealized=str(value - pos["basis"]))
        items.append({**asset_for(choices, symbol, day), **quote,
                      "quantity": str(pos["quantity"]), "basis": str(pos["basis"]),
                      "realized": str(pos["realized"])})
    return dict(target_date=end, items=items)


def coverage_gaps(config, end, rows, positions):
    # Weekly signals can legitimately refer to the preceding Friday.
    available = {(r["symbol"], r["strategy"]) for r in rows}
    prices = {p["symbol"]: p["price_as_of"] for p in positions["items"]}
    gaps = []
    for item in config["watchlist"]:
        active = item.get("active")
        symbol = item["symbol"]
        if active and (symbol not in prices or (
                classify_symbol(symbol) == "us" and prices[symbol] != end)):
            gaps.append(f"{symbol} 策略持仓或当日行情缺失")
        strategies = (["ensemble"] if isinstance(active, list) and active
                      else [active, *item.get("monitor", [])])
        for strategy in strategies:
            if strategy and (item["symbol"], strategy) not in available:
                gaps.append(f"{item['symbol']}/{strategy}")
    return gaps


def archive(config, day, cache, provider, *, replace=False):
    end = day.isoformat()
    if not replace and cache.has_archive(end):
        return None
    buffer = SignalBuffer()
    scanner = SignalScanner(provider, cache=buffer,
                            lookback_years=config.get("scanner", {}).get("lookback_years", 3))
    scanner.scan(config, target_date=end)
    if not buffer.rows:
        raise RuntimeError("扫描无有效结果，未归档")
    positions = build_positions(config, day, provider)
    portfolio = portfolio_snapshot(config, day, cache, provider)
    market = build_market_state(config, day, provider, include_realtime=False)
    gaps = coverage_gaps(config, end, buffer.rows, positions)
    gaps.extend(positions["errors"])
    gaps.extend(market["errors"])
    gaps.extend(b["symbol"] for b in market["benchmarks"]
                if b["symbol"] in ("SPY", "QQQ") and b["as_of"] != end)
    if any(not p["price_as_of"] for p in portfolio["items"]):
        gaps.append("真实持仓缺少报价")
    market["archive_gaps"] = gaps
    if cache.save_archive(end, buffer.rows, json_value(positions), portfolio,
                          json_value(market), replace=replace):
        return len(buffer.rows), gaps
    return None
