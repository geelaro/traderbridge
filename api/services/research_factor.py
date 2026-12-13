"""Factor attribution built from the shared portfolio backtest and ETF proxies."""

from __future__ import annotations

from datetime import date

import pandas as pd

from analysis.factor_attribution import FactorAttribution
from analysis.factor_returns import FactorReturns
from api.services.json_values import json_value
from api.services.research import run_portfolio_backtest


class FactorUnavailable(ValueError):
    """The requested factor regression cannot be computed reliably."""


_REQUIRED_FACTORS = {
    "full": {"mkt", "smb", "hml", "mom", "qmj", "bab", "rf"},
    "ff3": {"mkt", "smb", "hml", "rf"},
}


def build_factor_attribution(
    config: dict, strategy_name: str, allocation: str, mode: str,
    years: int, rolling_window: int, target_date: date, provider,
) -> dict:
    portfolio, symbols, start, end = run_portfolio_backtest(
        config, strategy_name, allocation, years, target_date, provider,
    )
    equity = portfolio.equity_curve
    factors = FactorReturns(mode=mode, provider=provider).load(start, end)
    if factors.empty:
        raise FactorUnavailable("因子 ETF 数据不足")
    missing = sorted(_REQUIRED_FACTORS[mode] - set(factors.columns))
    if missing:
        raise FactorUnavailable(f"因子数据不完整: {', '.join(missing)}")

    attribution = FactorAttribution(equity, factors)
    try:
        result = attribution.regress()
    except ValueError as exc:
        raise FactorUnavailable(str(exc)) from exc

    annual = attribution.contribution().resample("YE").sum()
    annual_contribution = [
        {
            "year": int(index.year),
            "values": {name: json_value(float(value)) for name, value in row.items()},
        }
        for index, row in annual.iterrows()
    ]
    rolling_warning = None
    try:
        rolling = attribution.rolling_alpha(window_days=rolling_window)
    except ValueError as exc:
        rolling_warning = str(exc)
        rolling = pd.DataFrame()
    rolling_points = [
        {
            "date": pd.Timestamp(index).date().isoformat(),
            "alpha_daily": json_value(float(row["alpha_daily"])),
            "alpha_annual": json_value(float(row["alpha_annual"])),
            "alpha_tstat": json_value(float(row["alpha_tstat"])),
            "r_squared": json_value(float(row["r_squared"])),
        }
        for index, row in rolling.iterrows()
    ]

    return {
        "strategy": strategy_name,
        "allocation": allocation,
        "mode": mode,
        "start": start,
        "end": end,
        "symbols": symbols,
        "portfolio_data_as_of": pd.Timestamp(equity.index[-1]).date().isoformat(),
        "factor_data_as_of": pd.Timestamp(factors.index[-1]).date().isoformat(),
        "portfolio": {
            "total_return_pct": json_value(portfolio.total_return_pct),
            "max_drawdown_pct": json_value(portfolio.max_drawdown_pct),
            "total_trades": portfolio.total_trades,
        },
        "regression": {
            "alpha_daily": json_value(result.alpha_daily),
            "alpha_annual": json_value(result.alpha_annual),
            "alpha_tstat": json_value(result.alpha_tstat),
            "alpha_pvalue": json_value(result.alpha_pvalue),
            "alpha_is_significant": result.alpha_is_significant,
            "r_squared": json_value(result.r_squared),
            "adj_r_squared": json_value(result.adj_r_squared),
            "n_obs": result.n_obs,
            "verdict": result.verdict,
            "factors": [
                {
                    "name": name,
                    "beta": json_value(result.betas[name]),
                    "tstat": json_value(result.beta_tstats[name]),
                    "pvalue": json_value(result.beta_pvalues[name]),
                    "significant": abs(result.beta_tstats[name]) >= 2,
                }
                for name in result.factor_names
            ],
        },
        "annual_contribution": annual_contribution,
        "rolling_window": rolling_window,
        "rolling": rolling_points,
        "rolling_warning": rolling_warning,
    }
