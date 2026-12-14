"""Read-only research analyses used by the future dashboard."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta

import pandas as pd

from analysis.brinson import (
    SECTOR_ETF,
    brinson_attribution,
    compute_period_returns,
    portfolio_sector_breakdown,
)
from analysis.forward_return import compute_forward_returns, summarise
from analysis.hypothetical_positions import compute_hypothetical_positions
from api.services.json_values import json_value
from api.services.market_data import fetch_closes
from strategy import STRATEGY_MAP
from utils.sectors import DEFAULT_SECTORS

class ResearchUnavailable(ValueError):
    """The requested analysis has insufficient data or usable holdings."""


def build_forward_returns(
    config: dict, symbol: str, strategy_name: str, direction: int,
    horizons: list[int], years: int, target_date: date, provider,
) -> dict:
    start = (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat()
    end = target_date.isoformat()
    frame = provider.get_daily(symbol, start=start, end=end)
    if frame is None or frame.empty:
        raise ResearchUnavailable(f"{symbol} 无行情数据")
    frame = frame.loc[frame.index <= pd.Timestamp(end)].sort_index()
    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    params = config.get("strategy", {}).get(strategy_name, {})
    strategy = STRATEGY_MAP[strategy_name](**params)
    if len(frame) < strategy.min_bars:
        raise ResearchUnavailable(
            f"{symbol} 数据不足: {len(frame)} 根K线，策略至少需要 {strategy.min_bars} 根"
        )

    signals = strategy.calculate_indicators(frame.copy())
    # Weekly labels can fall on a holiday or beyond the last available session.
    # Keep completed signals sparse, but measure every horizon in trading days.
    daily = frame[["Close"]].copy()
    daily["Signal"] = 0
    events = signals.loc[(signals.index <= frame.index[-1]) & (signals["Signal"] == direction)]
    positions = frame.index.get_indexer(events.index, method="pad")
    daily.iloc[positions[positions >= 0], daily.columns.get_loc("Signal")] = direction
    returns = compute_forward_returns(daily, horizons=horizons, direction=direction)
    stats = summarise(returns, direction=direction)
    best = max(stats.horizons, key=lambda item: abs(item.sharpe)) if stats.horizons else None
    return {
        "symbol": symbol,
        "strategy": strategy_name,
        "direction": stats.direction,
        "start": start,
        "end": end,
        "data_as_of": pd.Timestamp(frame.index[-1]).date().isoformat(),
        "bars": len(frame),
        "requested_horizons": horizons,
        "n_signals": stats.n_signals,
        "best_horizon": best.horizon if best else None,
        "verdict": stats.verdict,
        "horizons": json_value([asdict(item) for item in stats.horizons]),
        "samples": [
            {
                "date": pd.Timestamp(index).date().isoformat(),
                "returns": {str(h): json_value(float(row[h])) for h in horizons},
            }
            for index, row in returns.iterrows()
        ],
    }


def _period_dates(period: str, target_date: date) -> tuple[str, str]:
    if period == "ytd":
        start = date(target_date.year, 1, 1)
    else:
        days = {"30d": 30, "90d": 90, "180d": 180, "1y": 365}[period]
        start = target_date - timedelta(days=days)
    return start.isoformat(), target_date.isoformat()


def build_brinson(
    config: dict, source: str, period: str, target_date: date, provider,
) -> dict:
    start, end = _period_dates(period, target_date)
    watchlist = list(dict.fromkeys(
        item["symbol"] for item in config.get("watchlist", []) if item.get("symbol")
    ))
    if len(watchlist) > 30:
        raise ResearchUnavailable("业绩归因最多支持 30 个标的")

    excluded_shorts = []
    fallback = False
    if source == "hypothetical":
        positions = compute_hypothetical_positions(config, target_date, provider) or []
        excluded_shorts = [row["symbol"] for row in positions if row.get("direction") == "SHORT"]
        symbols = [row["symbol"] for row in positions if row.get("direction") == "LONG"]
        if not positions:
            symbols = watchlist
            fallback = True
    else:
        symbols = watchlist
    symbols = list(dict.fromkeys(symbols))
    if not symbols:
        raise ResearchUnavailable("没有可计算的多头标的")

    prices, symbol_dates = fetch_closes(symbols, start, end, provider)
    returns = compute_period_returns(prices, start, end)
    if not returns:
        raise ResearchUnavailable("组合价格数据不足")
    sector_weights, sector_returns = portfolio_sector_breakdown(
        symbols, DEFAULT_SECTORS, returns,
    )
    if not sector_weights:
        raise ResearchUnavailable("无法按行业聚合组合")

    etfs = sorted(set(SECTOR_ETF.values()))
    benchmark_prices, benchmark_dates = fetch_closes(etfs, start, end, provider)
    benchmark_returns = compute_period_returns(benchmark_prices, start, end)
    available_sectors = [
        sector for sector, etf in SECTOR_ETF.items() if etf in benchmark_returns
    ]
    if not available_sectors:
        raise ResearchUnavailable("行业基准 ETF 数据不足")
    benchmark_weights = {sector: 1 / len(available_sectors) for sector in available_sectors}
    benchmark_sector_returns = {
        sector: benchmark_returns[SECTOR_ETF[sector]] for sector in available_sectors
    }
    result = brinson_attribution(
        sector_weights, sector_returns, benchmark_weights, benchmark_sector_returns,
    )
    by_sector = result["by_sector"].reset_index().to_dict("records")
    return json_value({
        "source": "watchlist" if fallback else source,
        "fallback_to_watchlist": fallback,
        "period": period,
        "start": start,
        "end": end,
        "symbols": list(returns),
        "missing_symbols": [symbol for symbol in symbols if symbol not in returns],
        "excluded_short_symbols": excluded_shorts,
        "symbol_data_as_of": symbol_dates,
        "benchmark_data_as_of": benchmark_dates,
        "missing_benchmark_etfs": [etf for etf in etfs if etf not in benchmark_returns],
        "totals": result["totals"],
        "by_sector": by_sector,
    })
