"""Reprice the published cards without treating historical financials as live data."""

import json
from datetime import date, timedelta
from math import isfinite
from pathlib import Path

from api.services.market_data import fetch_closes

SNAPSHOT = date(2026, 12, 11)
CARDS = Path(__file__).resolve().parents[2] / "docs/decision-cards/src/cards.json"


def card_valuations(day: date, provider) -> dict:
    cards = json.loads(CARDS.read_text(encoding="utf-8"))
    # Do not backfill a historical analysis with earnings published later.
    start = max(SNAPSHOT, day - timedelta(days=14))
    closes, dates = fetch_closes(cards, start.isoformat(), day.isoformat(), provider, min_samples=1)
    items = []
    for symbol, card in cards.items():
        price = pe = growth = None
        if symbol in dates:
            price = float(closes[symbol].dropna().iloc[-1])
            fin = card["financials"]
            profit = fin["reported"] - fin["unusual"] + fin["tax_effect"]
            shares = fin["shares"]
            if all(isfinite(x) and x > 0 for x in (shares, profit)):
                pe = price * shares / profit
                # Match the offline calculator's default five-year scenario.
                growth = (1.10 * (pe / 25) ** 0.2 - 1) * 100
        items.append(dict(symbol=symbol, price_date=dates.get(symbol), close=price,
                          adjusted_pe=pe, implied_growth_pct=growth))
    return dict(target_date=day.isoformat(), snapshot_date=SNAPSHOT.isoformat(), items=items)
