"""Backtest orchestration shared by the eventual non-Streamlit research UI."""

from __future__ import annotations

from collections import Counter
from datetime import date

import pandas as pd

from analysis.drawdown_attribution import historical_drawdown_attribution
from analysis.drawdown import drawdown_summary, underwater_curve
from analysis.risk_metrics import risk_adjusted_summary
from api.services.json_values import json_value
from engine.portfolio import Leg, PortfolioBacktest
from engine.trader import BacktestEngine
from strategy import STRATEGY_MAP
from utils.metrics import drawdown_stats, exposure_from_trades


class BacktestUnavailable(ValueError):
    """The requested backtest cannot run with the available input data."""


def _dates(target_date: date, years: int) -> tuple[str, str]:
    return (
        (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat(),
        target_date.isoformat(),
    )


def _curve(series: pd.Series) -> list[dict]:
    return [
        {"date": pd.Timestamp(index).date().isoformat(), "value": json_value(float(value))}
        for index, value in series.items()
    ]


def _risk(curve: pd.Series) -> dict:
    returns = curve.pct_change(fill_method=None).dropna()
    if returns.empty:
        return {"risk_adjusted": None, "drawdown": None, "underwater": []}
    return {
        "risk_adjusted": json_value(risk_adjusted_summary(returns)),
        "drawdown": json_value(drawdown_summary(returns, top_n=5)),
        "underwater": _curve(underwater_curve(returns)),
    }


def build_single_backtest(
    symbol: str, strategy_name: str, years: int, target_date: date, provider,
) -> dict:
    start, end = _dates(target_date, years)
    frame = provider.get_daily(symbol, start=start, end=end)
    if frame is None or frame.empty:
        raise BacktestUnavailable(f"{symbol} 无行情数据")
    frame = frame.loc[frame.index <= pd.Timestamp(end)].sort_index()
    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    strategy = STRATEGY_MAP[strategy_name]()
    if len(frame) <= strategy.min_bars:
        raise BacktestUnavailable(
            f"{symbol} 数据不足: {len(frame)} 根K线，策略至少需要 {strategy.min_bars + 1} 根"
        )

    signals = strategy.calculate_indicators(frame.copy())
    engine = BacktestEngine(initial_capital=10000)
    benchmark = engine.run(strategy, signals)
    result = engine.get_result(benchmark)
    buy_hold = result.initial_capital * frame["Close"] / float(frame["Close"].iloc[0])
    indicator_cols = [
        col for col in signals.columns
        if col not in ("Open", "High", "Low", "Close", "Volume", "Signal")
    ]
    last = signals.iloc[-1]
    indicators = {
        col: number for col in indicator_cols[:18]
        if (number := json_value(last[col])) is not None
        and isinstance(number, (int, float))
    }
    return {
        "symbol": symbol,
        "strategy": strategy_name,
        "start": start,
        "end": end,
        "data_as_of": pd.Timestamp(frame.index[-1]).date().isoformat(),
        "bars": len(frame),
        "metrics": {
            "initial_capital": result.initial_capital,
            "final_equity": json_value(result.final_equity),
            "total_return_pct": json_value(result.total_return_pct),
            "cagr_pct": json_value(result.cagr_pct),
            "sharpe_ratio": json_value(result.sharpe_ratio),
            "max_drawdown_pct": json_value(result.max_drawdown_pct),
            "win_rate_pct": json_value(result.win_rate_pct),
            "profit_factor": json_value(result.profit_factor),
            "total_trades": result.total_trades,
            "buy_hold_return_pct": json_value(result.buy_hold_return_pct),
            "avg_win_pct": json_value(result.avg_win_pct),
            "avg_loss_pct": json_value(result.avg_loss_pct),
        },
        "equity": _curve(result.equity_curve),
        "buy_hold": _curve(buy_hold),
        "trades": [
            {
                "direction": trade.direction,
                "entry_date": pd.Timestamp(trade.entry_date).date().isoformat(),
                "exit_date": pd.Timestamp(trade.exit_date).date().isoformat(),
                "quantity": trade.quantity,
                "entry_price": json_value(trade.entry_price),
                "exit_price": json_value(trade.exit_price),
                "pnl": json_value(trade.pnl),
                "pnl_pct": json_value(trade.pnl_pct),
                "exit_reason": trade.exit_reason,
                "holding_days": trade.holding_days,
            }
            for trade in result.trades
        ],
        "latest_indicators": indicators,
        **_risk(result.equity_curve),
    }


def build_strategy_comparison(
    symbol: str, strategies: list[str], years: int, target_date: date, provider,
) -> dict:
    rows = []
    errors = []
    for name in strategies:
        try:
            result = build_single_backtest(symbol, name, years, target_date, provider)
        except BacktestUnavailable as exc:
            errors.append(f"{name}: {exc}")
            continue
        metrics = result["metrics"]
        rows.append({
            "strategy": name,
            "data_as_of": result["data_as_of"],
            "sharpe_ratio": metrics["sharpe_ratio"],
            "total_return_pct": metrics["total_return_pct"],
            "max_drawdown_pct": metrics["max_drawdown_pct"],
            "win_rate_pct": metrics["win_rate_pct"],
            "total_trades": metrics["total_trades"],
        })
    rows.sort(key=lambda row: row["sharpe_ratio"] if row["sharpe_ratio"] is not None else float("-inf"),
              reverse=True)
    return {
        "symbol": symbol,
        "years": years,
        "target_date": target_date.isoformat(),
        "rows": rows,
        "errors": errors,
    }


def run_portfolio_backtest(
    config: dict, strategy_name: str, allocation: str, years: int,
    target_date: date, provider,
):
    start, end = _dates(target_date, years)
    symbols = list(dict.fromkeys(
        str(item["symbol"]) for item in config.get("watchlist", [])
        if item.get("symbol")
    ))
    if not symbols:
        raise BacktestUnavailable("watchlist 为空")
    if len(symbols) > 30:
        raise BacktestUnavailable("组合回测最多支持 30 个标的")
    legs = [Leg(symbol, strategy_name) for symbol in symbols]
    backtest = PortfolioBacktest(
        legs=legs, initial_capital=100000, allocation=allocation,
    )
    try:
        result = backtest.run(start=start, end=end, provider=provider)
    except RuntimeError as exc:
        if str(exc) == "所有标的均无数据":
            raise BacktestUnavailable(str(exc)) from exc
        raise
    return result, symbols, start, end


def build_portfolio_backtest(
    config: dict, strategy_name: str, allocation: str, years: int,
    target_date: date, provider,
) -> dict:
    result, symbols, start, end = run_portfolio_backtest(
        config, strategy_name, allocation, years, target_date, provider,
    )
    curve = result.equity_curve
    rejections = Counter(str(item.get("reason", "unknown")) for item in result.rejections)
    current_dd, _, longest_dd = drawdown_stats(curve)
    exposure, last_exposure, top_weights = exposure_from_trades(result, curve)
    closed = result.closed_trades
    pnl_rows = pd.DataFrame([
        {
            "symbol": trade.symbol,
            "month": pd.Timestamp(trade.entry_time).strftime("%Y-%m"),
            "pnl": float(trade.pnl),
        }
        for trade in closed if trade.pnl is not None
    ])
    by_symbol = []
    by_month = []
    if not pnl_rows.empty:
        for symbol, group in pnl_rows.groupby("symbol"):
            by_symbol.append({
                "symbol": symbol,
                "pnl": float(group["pnl"].sum()),
                "trades": len(group),
                "win_rate_pct": float((group["pnl"] > 0).mean() * 100),
            })
        by_symbol.sort(key=lambda item: -item["pnl"])
        by_month = [
            {"month": month, "pnl": float(group["pnl"].sum()), "trades": len(group)}
            for month, group in pnl_rows.groupby("month")
        ]
    episodes = historical_drawdown_attribution(
        curve, closed, top_n_episodes=10, min_depth_pct=0,
    )
    return {
        "symbols": symbols,
        "strategy": strategy_name,
        "allocation": allocation,
        "start": start,
        "end": end,
        "data_as_of": pd.Timestamp(curve.index[-1]).date().isoformat(),
        "metrics": {
            "initial_capital": result.initial_capital,
            "final_equity": json_value(result.final_equity),
            "total_return_pct": json_value(result.total_return_pct),
            "cagr_pct": json_value(result.cagr_pct),
            "sharpe_ratio": json_value(result.sharpe_ratio),
            "max_drawdown_pct": json_value(result.max_drawdown_pct),
            "win_rate_pct": json_value(result.win_rate_pct),
            "profit_factor": json_value(result.profit_factor),
            "total_trades": result.total_trades,
            "avg_win": json_value(result.avg_win),
            "avg_loss": json_value(result.avg_loss),
            "avg_hold_days": json_value(result.avg_hold_days),
        },
        "equity": _curve(curve),
        "trades": [
            {
                "symbol": trade.symbol,
                "direction": trade.direction,
                "entry_date": pd.Timestamp(trade.entry_time).date().isoformat(),
                "exit_date": pd.Timestamp(trade.exit_time).date().isoformat()
                if trade.exit_time is not None else None,
                "quantity": trade.qty,
                "entry_price": json_value(trade.entry_price),
                "exit_price": json_value(trade.exit_price),
                "pnl": json_value(trade.pnl),
                "pnl_pct": json_value(trade.pnl_pct),
                "exit_reason": trade.reason,
                "holding_days": trade.hold_days,
            }
            for trade in result.trades
        ],
        "rejection_count": len(result.rejections),
        "rejection_reasons": dict(rejections),
        "portfolio_risk": {
            "current_drawdown_pct": json_value(current_dd),
            "longest_drawdown_bars": longest_dd,
            "approx_exposure": _curve(exposure),
            "last_exposure_pct": json_value(last_exposure),
            "avg_exposure_pct": json_value(float(exposure.mean())) if not exposure.empty else 0.0,
            "invested_time_pct": json_value(float((exposure > 0.1).mean() * 100))
            if not exposure.empty else 0.0,
            "top_weights_pct": top_weights,
        },
        "pnl_attribution": {
            "total_pnl": json_value(float(pnl_rows["pnl"].sum()))
            if not pnl_rows.empty else 0.0,
            "by_symbol": by_symbol,
            "by_month": by_month,
        },
        "drawdown_attribution": json_value(episodes),
        **_risk(curve),
    }
