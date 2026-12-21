"""Read-only portfolio risk analyses for the local dashboard API."""

from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from analysis.concentration import concentration_summary
from analysis.correlation_analysis import correlation_summary
from analysis.evt import evt_summary
from analysis.garch import forward_var_summary
from analysis.hypothetical_positions import compute_hypothetical_positions
from analysis.risk_decomposition import risk_decomposition_summary, risk_parity_weights
from analysis.stress import run_scenarios
from analysis.var import portfolio_returns, var_summary
from analysis.var_coverage import coverage_backtest
from analysis.what_if import apply_rebalance, compare_portfolios
from api.services.json_values import json_value
from api.services.market_data import fetch_closes
from api.services.today import position_rows
from api.services.today_load import TodayLoad
from utils.sectors import DEFAULT_SECTORS

logger = logging.getLogger(__name__)


class RiskDataUnavailable(ValueError):
    """No usable long-only portfolio can be constructed for the request."""


def _symbols(config: dict, source: str, target_date: date, provider) -> tuple[list[str], list[str], bool]:
    watchlist = list(dict.fromkeys(
        item["symbol"] for item in config.get("watchlist", []) if item.get("symbol")
    ))
    if len(watchlist) > 30:
        raise RiskDataUnavailable("风险分析最多支持 30 个标的")
    if source == "watchlist":
        return watchlist, [], False
    if isinstance(provider, TodayLoad):
        # include_closed also reports unpriced positions with no entry date.
        # Exclude those just as the original open-only calculation does.
        rows = [row for row in position_rows(config, target_date, provider)
                if row.get("entry_date") is not None]
    else:
        rows = compute_hypothetical_positions(config, target_date, provider) or []
    if not rows:
        return watchlist, [], True
    longs = list(dict.fromkeys(r["symbol"] for r in rows if r.get("direction") == "LONG"))
    shorts = list(dict.fromkeys(r["symbol"] for r in rows if r.get("direction") == "SHORT"))
    return longs, shorts, False


def load_risk_portfolio(
    config: dict, source: str, target_date: date, provider, years: int,
) -> tuple[pd.DataFrame, dict[str, float], dict]:
    symbols, shorts, fallback = _symbols(config, source, target_date, provider)
    if not symbols:
        raise RiskDataUnavailable("没有可分析的多头标的")
    start = (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat()
    end = target_date.isoformat()
    prices, dates = fetch_closes(symbols, start, end, provider)
    used = [s for s in symbols if s in prices and prices[s].count() >= 2]
    if not used:
        raise RiskDataUnavailable("组合行情数据不足")
    prices = prices[used]
    weights = {symbol: 1.0 for symbol in used}
    return prices, weights, {
        "source": "watchlist" if fallback else source,
        "fallback_to_watchlist": fallback,
        "requested_symbols": symbols,
        "used_symbols": used,
        "missing_symbols": [s for s in symbols if s not in used],
        "excluded_short_symbols": shorts,
        "symbol_data_as_of": {s: dates[s] for s in used},
        "start": start,
        "end": end,
    }


def _section(name: str, fn, errors: list[str]):
    try:
        return fn()
    except Exception as exc:
        logger.warning("Risk analysis %s unavailable: %s", name, exc)
        errors.append(f"{name} 不可用: {type(exc).__name__}")
        return None


def build_risk_analytics(
    config: dict, source: str, years: int, target_date: date, provider,
    coverage_confidence: float,
) -> dict:
    long_prices, weights, meta = load_risk_portfolio(
        config, source, target_date, provider, years=18,
    )
    risk_start = (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat()
    prices = long_prices.loc[long_prices.index >= pd.Timestamp(risk_start)]
    if prices.empty:
        raise RiskDataUnavailable("所选回看区间无组合行情")
    effective = [s for s in weights if prices[s].count() >= 2]
    if not effective:
        raise RiskDataUnavailable("所选回看区间行情不足")
    weights = {s: weights[s] for s in effective}
    prices = prices[effective]
    meta["missing_symbols"] = [s for s in meta["requested_symbols"] if s not in effective]
    meta["used_symbols"] = effective
    meta["symbol_data_as_of"] = {
        s: meta["symbol_data_as_of"][s] for s in effective
    }
    errors = []
    returns = portfolio_returns(prices, weights)
    concentration = concentration_summary(weights, sector_map=DEFAULT_SECTORS)
    correlation = _section(
        "相关性", lambda: correlation_summary(prices, weights=weights), errors,
    ) if len(weights) >= 2 else None
    decomposition = _section(
        "风险贡献", lambda: risk_decomposition_summary(prices, weights), errors,
    )
    if decomposition is not None:
        by_symbol = decomposition.pop("by_symbol")
        decomposition["by_symbol"] = (
            by_symbol.reset_index().rename(columns={"index": "symbol"}).to_dict("records")
            if not by_symbol.empty else []
        )
    stress = _section("压力场景", lambda: run_scenarios(long_prices, weights), errors)
    parity = _section(
        "风险平价", lambda: risk_parity_weights(prices, symbols=list(weights)).to_dict(), errors,
    )
    var = evt = forward_var = coverage = None
    if not returns.empty:
        var = _section("VaR", lambda: var_summary(returns), errors)
        evt = _section("EVT", lambda: evt_summary(returns), errors)
        forward_var = _section(
            "前瞻 VaR", lambda: forward_var_summary(returns, confidences=(0.95, 0.99)), errors,
        )
        if len(returns) >= 500:
            coverage = {
                method: _section(
                    f"{method} 覆盖率",
                    lambda method=method: coverage_backtest(
                        returns, confidence=coverage_confidence, method=method, window=250,
                    ),
                    errors,
                )
                for method in ("historical", "ewma")
            }
            for result in coverage.values():
                if result is not None:
                    for key in ("violation_series", "var_series"):
                        result[key] = {ts.date().isoformat(): value
                                       for ts, value in result[key].items()}
    else:
        errors.append("组合收益序列为空")
    return json_value({
        **meta,
        "lookback_years": years,
        "risk_start": risk_start,
        "weights": {s: 1 / len(weights) for s in weights},
        "n_return_bars": len(returns),
        "concentration": concentration,
        "correlation": correlation,
        "var": var,
        "evt": evt,
        "forward_var": forward_var,
        "coverage_confidence": coverage_confidence,
        "coverage": coverage,
        "stress": stress,
        "decomposition": decomposition,
        "risk_parity_weights": parity,
        "errors": errors,
    })


def build_what_if(
    config: dict, source: str, years: int, target_date: date,
    preset: str, provider,
) -> dict:
    prices, weights, meta = load_risk_portfolio(
        config, source, target_date, provider, years=years,
    )
    if preset == "risk_parity":
        after = risk_parity_weights(prices, symbols=list(weights)).to_dict()
    elif preset == "equal_weight":
        after = dict(weights)
    elif preset in ("drop_top", "halve_top"):
        top = risk_decomposition_summary(prices, weights).get("top_contributor")
        if not top:
            raise RiskDataUnavailable("无法计算风险贡献最大标的")
        delta = -weights[top] if preset == "drop_top" else -weights[top] / 2
        after = apply_rebalance(weights, {top: delta})
    else:
        after = dict(weights)
    if not after:
        raise RiskDataUnavailable("调仓方案无有效权重")
    comparison = compare_portfolios(prices, weights, after, sector_map=DEFAULT_SECTORS)
    before_total = sum(weights.values())
    after_total = sum(after.values())
    return json_value({
        **meta,
        "preset": preset,
        "before_weights": {s: w / before_total for s, w in weights.items()},
        "after_weights": {s: w / after_total for s, w in after.items()},
        "comparison": comparison,
    })
