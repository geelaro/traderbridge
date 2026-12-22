"""Price manual holdings only. Read historical fundamentals without importing sample positions."""

import json
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

from api.services.market_data import fetch_closes

SNAPSHOT = date(2026, 12, 11)
CARDS = Path(__file__).resolve().parents[2] / "docs/decision-cards/src/cards.json"


def implied_growth(pe):
    """Five years at a 10% required return and a terminal P/E of 25."""
    return (1.10 * (pe / 25) ** 0.2 - 1) * 100


def card_valuations(day: date, provider, positions: dict, priced: list[str]) -> dict:
    fundamentals = {}
    if priced and day >= SNAPSHOT and CARDS.is_file():
        source = json.loads(CARDS.read_text(encoding="utf-8"))
        fundamentals = {s: source[s]["financials"] for s in priced if s in source}
    # Do not backfill a historical analysis with earnings published later.
    start = day - timedelta(days=14)
    closes, dates = fetch_closes(priced, start.isoformat(), day.isoformat(), provider, min_samples=1)
    items = []
    for symbol, position in positions.items():
        price = pe = growth = None
        if dates.get(symbol, "") >= position["last_day"]:
            price = float(closes[symbol].dropna().iloc[-1])
        if price is not None and symbol in fundamentals and dates[symbol] >= SNAPSHOT.isoformat():
            fin = fundamentals[symbol]
            profit = fin["reported"] - fin["unusual"] + fin["tax_effect"]
            shares = fin["shares"]
            if all(isfinite(x) and x > 0 for x in (shares, profit)):
                pe = price * shares / profit
                # Match the offline calculator's default five-year scenario.
                growth = implied_growth(pe)
        items.append(dict(symbol=symbol, price_date=dates.get(symbol) if price is not None else None, close=price,
                          adjusted_pe=pe, implied_growth_pct=growth))
    return dict(target_date=day.isoformat(), snapshot_date=SNAPSHOT.isoformat(), items=items)
