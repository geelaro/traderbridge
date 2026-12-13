"""Historical analog and Monte Carlo research without UI or file writes."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from analysis.historical_analog import (
    analog_summary_by_tag,
    find_closest_analogs,
    find_drop_events,
)
from analysis.macro_calendar import macro_tag
from api.services.json_values import json_value
from api.services.research_views import ResearchUnavailable
from engine.portfolio import Leg, PortfolioBacktest


_HORIZONS = (3, 5, 10, 20, 60)


def _events(frame: pd.DataFrame) -> list[dict]:
    return [
        {"date": pd.Timestamp(index).date().isoformat(), **json_value(row.to_dict())}
        for index, row in frame.iterrows()
    ]


def build_historical_analog(
    symbol: str, target_date: date, years: int, threshold_pct: float,
    top_n: int, provider,
) -> dict:
    start = (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat()
    end = target_date.isoformat()
    frame = provider.get_daily(symbol, start=start, end=end)
    if frame is None or frame.empty or "Close" not in frame:
        raise ResearchUnavailable(f"{symbol} 历史行情不足")
    prices = pd.to_numeric(frame.loc[frame.index <= pd.Timestamp(end), "Close"], errors="coerce")
    prices = prices.replace([np.inf, -np.inf], np.nan).dropna().sort_index()
    if len(prices) < 2:
        raise ResearchUnavailable(f"{symbol} 历史行情不足")

    as_of = pd.Timestamp(prices.index[-1]).date()
    drop_pct = (float(prices.iloc[-1]) / float(prices.iloc[-2]) - 1) * 100
    tag = macro_tag(prices.index[-1]) or "OTHER"
    events = find_drop_events(prices, drop_threshold_pct=threshold_pct, horizons=_HORIZONS)
    past = events.loc[events.index < pd.Timestamp(as_of)] if not events.empty else events
    summary = analog_summary_by_tag(past, horizons=_HORIZONS)
    closest = find_closest_analogs(
        past, today_drop_pct=drop_pct, today_macro_tag=tag, top_n=top_n,
    )
    same_tag = past[past["macro_tag"] == tag] if tag != "OTHER" and not past.empty else past.iloc[0:0]
    same_tag_stats = []
    for horizon in _HORIZONS:
        series = same_tag[f"fwd_{horizon}d"].dropna() if not same_tag.empty else pd.Series(dtype=float)
        same_tag_stats.append({
            "horizon": horizon,
            "n": len(series),
            "mean_pct": json_value(float(series.mean())) if not series.empty else None,
            "median_pct": json_value(float(series.median())) if not series.empty else None,
            "win_rate_pct": json_value(float((series > 0).mean() * 100))
            if not series.empty else None,
        })
    return {
        "symbol": symbol,
        "start": start,
        "end": end,
        "data_as_of": as_of.isoformat(),
        "close": float(prices.iloc[-1]),
        "drop_pct": json_value(drop_pct),
        "macro_tag": tag,
        "threshold_pct": threshold_pct,
        "threshold_met": drop_pct <= threshold_pct,
        "historical_event_count": len(past),
        "summary_by_tag": json_value(summary.to_dict("records")) if not summary.empty else [],
        "closest": _events(closest),
        "same_tag_stats": same_tag_stats,
    }


def build_monte_carlo(
    symbol: str, strategy_name: str, years: int, target_date: date,
    simulations: int, provider,
) -> dict:
    start = (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat()
    end = target_date.isoformat()
    try:
        result = PortfolioBacktest(
            [Leg(symbol, strategy_name)], initial_capital=10000,
        ).run(start=start, end=end, provider=provider)
    except RuntimeError as exc:
        if str(exc) == "所有标的均无数据":
            raise ResearchUnavailable(str(exc)) from exc
        raise
    trades = np.array([
        trade.pnl / result.initial_capital * 100
        for trade in result.closed_trades if trade.pnl is not None
    ], dtype=float)
    output = {
        "symbol": symbol,
        "strategy": strategy_name,
        "start": start,
        "end": end,
        "data_as_of": pd.Timestamp(result.equity_curve.index[-1]).date().isoformat(),
        "n_trades": len(trades),
        "simulations": simulations,
        "seed": 42,
        "sufficient_trades": len(trades) >= 5,
        "win_rate_pct": float((trades > 0).mean() * 100) if len(trades) else None,
        "median_max_drawdown_pct": None,
        "p95_max_drawdown_pct": None,
        "risk_level": None,
        "max_drawdowns_pct": [],
    }
    if len(trades) < 5:
        return output
    rng = np.random.default_rng(42)
    max_drawdowns = []
    for _ in range(simulations):
        shuffled = rng.permutation(trades)
        equity = np.r_[100.0, 100.0 * np.cumprod(1 + shuffled / 100)]
        peak = np.maximum.accumulate(equity)
        max_drawdowns.append(float(np.max((peak - equity) / peak * 100)))
    p50 = float(np.percentile(max_drawdowns, 50))
    p95 = float(np.percentile(max_drawdowns, 95))
    output.update({
        "median_max_drawdown_pct": p50,
        "p95_max_drawdown_pct": p95,
        "risk_level": "low" if p95 <= 15 else "medium" if p95 <= 25 else "high",
        "max_drawdowns_pct": max_drawdowns,
    })
    return json_value(output)
