"""Read-only data builders for the new Today workspace."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date
from math import isfinite

import exchange_calendars as xcals
import pandas as pd

from api.services.today_load import TodayLoad
from analysis.hypothetical_positions import compute_hypothetical_positions
from analysis.proximity import proximity_summary_by_symbol
from analysis.strategy_alerts import LEVELS, strategy_alerts
from analysis.risk_monitor import (
    compute_china_market_state,
    compute_directional_risk,
    compute_risk_state,
    compute_symbol_sentiment,
)
from data.realtime import get_fear_greed, get_realtime_vix
from utils.market_state import MarketStateClassifier
from strategy.signal_scanner import SignalScanner
from utils.trade_actions import TradeAction, action_label, has_action

logger = logging.getLogger(__name__)


def _number(value):
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


def _sentiment(value, as_of=None):
    value = value or {}
    return {
        "score": _number(value.get("score")),
        "label": value.get("label", "数据不可用"),
        "as_of": value.get("as_of") or as_of,
        "rsi14": _number(value.get("rsi14")),
        "vs_ma200_pct": _number(value.get("vs_ma200_pct")),
    }


def _last_date(frame):
    return pd.Timestamp(frame.index[-1]).date().isoformat() if not frame.empty else None


def _load_bars(provider, symbol, start, end, errors):
    try:
        frame = provider.get_daily(symbol, start=start, end=end)
        if frame is None or frame.empty:
            errors.append(f"{symbol} 行情为空")
            return pd.DataFrame()
        return frame.loc[frame.index <= pd.Timestamp(end)]
    except Exception as exc:
        logger.warning("Today data unavailable for %s: %s", symbol, exc)
        errors.append(f"{symbol} 行情不可用")
        return pd.DataFrame()


def _start_date(config, target_date, minimum_years=2):
    years = max(int(config.get("scanner", {}).get("lookback_years", 3)), minimum_years)
    return (pd.Timestamp(target_date) - pd.DateOffset(years=years)).date().isoformat()


def _trend(spy, qqq):
    if spy.empty:
        return []
    prices = spy[["Close"]].rename(columns={"Close": "SPY"})
    if not qqq.empty:
        prices = prices.join(qqq[["Close"]].rename(columns={"Close": "QQQ"}), how="inner")
    prices = prices.dropna().tail(90)
    if prices.empty:
        return []
    first_spy = _number(prices["SPY"].iloc[0])
    first_qqq = _number(prices["QQQ"].iloc[0]) if "QQQ" in prices else None
    if not first_spy or ("QQQ" in prices and not first_qqq):
        return []
    return [
        {
            "date": pd.Timestamp(index).date().isoformat(),
            "spy": round((float(row["SPY"]) / first_spy - 1) * 100, 2),
            "qqq": round((float(row["QQQ"]) / first_qqq - 1) * 100, 2)
            if first_qqq else None,
        }
        for index, row in prices.iterrows()
    ]


def cnn_fear_greed(target_date: date) -> dict | None:
    if target_date != date.today():
        return None
    try:
        reading = get_fear_greed(timeout=2)
    except Exception as exc:
        logger.debug("CNN Fear & Greed unavailable: %s", exc)
        return None
    if reading is None:
        return None
    score, rating = reading
    if not 0 <= score <= 100:
        return None
    return {"score": score, "rating": rating}


def _vix_spy_warning(spy, vix):
    """Compare the same two consecutive closes only. Never use the intraday VIX."""
    if any(len(frame) < 2 or "Close" not in frame for frame in (spy, vix)):
        return None
    start, end = spy.index[-2:]
    try:
        calendar = xcals.get_calendar("XNYS")
        if (calendar.previous_session(end) != start
                or calendar.session_close(end) > pd.Timestamp.now(tz="UTC")
                or not vix.index[-2:].equals(spy.index[-2:])):
            return None
    except (ValueError, IndexError):
        return None
    a, b, c, d = [_number(x) for frame in (spy, vix) for x in frame["Close"].iloc[-2:]]
    if any(x is None or x <= 0 for x in (a, b, c, d)):
        return None
    if b > a and d > c:
        return "both_up"
    if b < a and d < c:
        return "both_down"
    return None


def build_market_state(config: dict, target_date: date, provider, *, include_realtime=True) -> dict:
    """Compute market risk for the Today view."""
    end = target_date.isoformat()
    start = _start_date(config, target_date)
    errors = []
    frames = {
        symbol: _load_bars(provider, symbol, start, end, errors)
        for symbol in ("SPY", "QQQ", "^VIX", "510300", "510500")
    }

    realtime_vix = None
    if include_realtime and target_date == date.today() and not frames["SPY"].empty and not frames["^VIX"].empty:
        try:
            realtime_vix = get_realtime_vix()
        except Exception as exc:
            logger.debug("Realtime VIX unavailable: %s", exc)

    state = compute_risk_state(
        frames["SPY"], frames["^VIX"],
        realtime_vix=realtime_vix, qqq_df=frames["QQQ"],
    )
    china = compute_china_market_state(frames["510300"], frames["510500"])
    regime = volatility = None
    if not frames["SPY"].empty:
        try:
            classified = MarketStateClassifier(frames["SPY"]).classify()
            regime = classified.regime.name
            volatility = classified.volatility.name
        except Exception as exc:
            logger.debug("Market regime unavailable: %s", exc)

    indicators = state.indicators
    benchmarks = []
    for symbol in ("SPY", "QQQ"):
        prefix = symbol.lower()
        sentiment = state.market_sentiments.get(symbol)
        benchmarks.append({
            "symbol": symbol,
            "label": symbol,
            "level": state.market_states.get(symbol, {}).get("level"),
            "as_of": _last_date(frames[symbol]),
            "close": _number(indicators.get(f"{prefix}_close")),
            "sentiment": _sentiment(sentiment, _last_date(frames[symbol])),
            "return_5d_pct": _number(indicators.get(f"{prefix}_5d_return_pct")),
            "return_20d_pct": _number(indicators.get(f"{prefix}_20d_return_pct")),
        })
    benchmarks.append({
        "symbol": "CN",
        "label": "中国大盘整体",
        "level": china.get("level") if china.get("available") else None,
        "as_of": china.get("as_of"),
        "close": None,
        "sentiment": _sentiment({
            "score": china.get("sentiment_score"),
            "label": china.get("sentiment_label"),
        }, china.get("as_of")),
        "return_5d_pct": None,
        "return_20d_pct": None,
    })

    return {
        "target_date": end,
        "level": state.level.value,
        "reasons": state.reasons,
        "top_risk_level": state.top_risk_level,
        "top_risk_reasons": state.top_risk_reasons,
        "regime": regime,
        "volatility": volatility,
        "sentiment": _sentiment({
            "score": state.sentiment_score,
            "label": state.sentiment_label,
        }, indicators.get("as_of")),
        "vix": _number(indicators.get("vix")),
        "vix_source": indicators.get("vix_source"),
        "vix_eod_as_of": indicators.get("vix_eod_as_of"),
        "vix_spy_warning": _vix_spy_warning(frames["SPY"], frames["^VIX"]),
        "benchmarks": benchmarks,
        "trend": _trend(frames["SPY"], frames["QQQ"]),
        "errors": errors,
    }


def _symbol_context(provider, symbol, start, end, errors):
    frame = _load_bars(provider, symbol, start, end, errors)
    if frame.empty:
        return None, {}, None
    return compute_symbol_sentiment(frame), compute_directional_risk(frame), _last_date(frame)


def _directional_risk(value):
    return {
        side: {
            "level": value.get(side, {}).get("level"),
            "reasons": value.get(side, {}).get("reasons", []),
        }
        for side in ("long", "short")
    }


def build_signals(config: dict, target_date: date, provider) -> dict:
    """Scan research signals without writing signal_history or submitting orders."""
    end = target_date.isoformat()
    start = _start_date(config, target_date)
    errors = []
    watchlist = [item for item in config.get("watchlist", []) if item.get("symbol")]
    active_map = {item["symbol"]: item.get("active") for item in watchlist}
    scanner = SignalScanner(
        provider, cache=None,
        preview=strategy_alerts,
        lookback_years=int(config.get("scanner", {}).get("lookback_years", 3)),
    )
    if isinstance(provider, TodayLoad):
        scanner.replay_cache = provider.history.replay
    try:
        results = scanner.scan(config, target_date=end)
    except Exception as exc:
        logger.warning("Today signal scan failed: %s", exc)
        errors.append("策略扫描不可用")
        results = []

    observed = {item["symbol"] for item in results}
    blocked = sorted({item["symbol"] for item in results
                      if item.get("indicators", {}).get("SPY_available") == 0})
    if blocked:
        errors.append("SPY 行情或均线样本不足，突破策略暂停开仓（仍检查退出）：" + "、".join(blocked))
    all_by_symbol = {}
    for result in results:
        all_by_symbol.setdefault(result["symbol"], []).append(result)
    context = {}
    counts = {action.value: 0 for action in TradeAction if action != TradeAction.HOLD}
    items = []
    alerts = []
    unavailable = set()
    for result in results:
        symbol = result["symbol"]
        strategy = result["strategy"]
        if result.get("strategy_alerts") is None:
            unavailable.add(f"{symbol} · {strategy}")
        for alert in result.get("strategy_alerts") or []:
            alerts.append({
                **alert, "symbol": symbol, "strategy": strategy,
                "primary": strategy == active_map.get(symbol),
                "bar_date": result["bar_date"],
                "action_label": action_label(alert),
            })
        if not has_action(result):
            continue
        if symbol not in context:
            context[symbol] = _symbol_context(provider, symbol, start, end, errors)
        sentiment, directional, _ = context[symbol]
        action = result["action"]
        action_value = action.value if isinstance(action, TradeAction) else str(action)
        price = _number(result.get("price")) or 0.0
        atr = _number(result.get("atr")) or 0.0
        is_entry = action_value in ("open_long", "open_short")
        stop_factor, target_factor = ((-2.0, 3.0) if action_value == "open_long"
                                      else (2.0, -3.0))
        stop = price + stop_factor * atr if is_entry and price > 0 and atr > 0 else None
        target = price + target_factor * atr if stop is not None else None
        counts[action_value] = counts.get(action_value, 0) + 1
        items.append({
            "symbol": symbol,
            "name": result.get("name", symbol),
            "strategy": result["strategy"],
            "primary": result["strategy"] == active_map.get(symbol),
            "action": action_value,
            "action_label": action_label(result),
            "action_reason": result.get("action_reason") or "",
            "bar_date": result["bar_date"],
            "price": price,
            "atr": atr,
            "indicators": {
                key: number for key, value in (result.get("indicators") or {}).items()
                if (number := _number(value)) is not None
            },
            "sentiment": _sentiment(sentiment) if sentiment else None,
            "directional_risk": _directional_risk(directional),
            "stop_price": stop,
            "target_price": target,
            "stop_pct": (stop / price - 1) * 100 if stop is not None else None,
            "target_pct": (target / price - 1) * 100 if target is not None else None,
            "other_strategies": [
                {
                    "strategy": other["strategy"],
                    "primary": other["strategy"] == active_map.get(symbol),
                    "action_label": action_label(other),
                    "bar_date": other.get("bar_date"),
                }
                for other in all_by_symbol[symbol]
                if other["strategy"] != result["strategy"]
            ],
        })
    items.sort(key=lambda item: (item["symbol"], not item["primary"], item["strategy"]))
    alerts.sort(key=lambda item: (LEVELS.index(item["level"]), not item["primary"],
                                  item["symbol"], item["strategy"]))
    return {
        "target_date": end,
        "requested_symbols": len(watchlist),
        "observed_symbols": len(observed),
        "missing_symbols": sorted(set(active_map) - observed),
        "counts": counts,
        "scan_count": len(results),
        "strategy_distribution": dict(Counter(result["strategy"] for result in results)),
        "proximity": proximity_summary_by_symbol(results),
        "strategy_alerts": alerts,
        "alerts_unavailable": sorted(unavailable),
        "items": items,
        "errors": errors,
    }


def position_rows(config, target_date, provider):
    def compute():
        return compute_hypothetical_positions(
            config, target_date, provider, include_closed=True, replay_cache=provider.history.replay,
        )

    if not isinstance(provider, TodayLoad):
        return compute_hypothetical_positions(config, target_date, provider, include_closed=True)
    return provider.calculated("positions", compute, lambda rows: all(
        row.get("direction") != "UNKNOWN" for row in rows
    ))


def build_positions(config: dict, target_date: date, provider) -> dict:
    """Build a simulated watchlist only; no broker position is consulted."""
    end = target_date.isoformat()
    start = _start_date(config, target_date)
    errors = []
    try:
        rows = position_rows(config, target_date, provider)
    except Exception as exc:
        logger.warning("Today position watch failed: %s", exc)
        errors.append("策略持仓计算不可用")
        rows = []

    contexts = {}
    items = []
    for row in rows:
        symbol = row["symbol"]
        if symbol not in contexts:
            contexts[symbol] = _symbol_context(provider, symbol, start, end, errors)
        sentiment, _, price_as_of = contexts[symbol]
        distance = _number(row.get("distance_pct"))
        near_stop = row.get("status") == "持有" and distance is not None and distance < 5
        items.append({
            "symbol": symbol,
            "strategy": row["strategy"],
            "status": row["status"],
            "direction": row.get("direction", "FLAT"),
            "action": row.get("action"),
            "entry_date": row.get("entry_date"),
            "entry_price": _number(row.get("entry_price")),
            "current_price": _number(row.get("current_price")),
            "price_as_of": price_as_of,
            "pnl_pct": _number(row.get("pnl_pct")),
            "stop_price": _number(row.get("stop_price")),
            "distance_pct": distance,
            "days_held": row.get("days_held"),
            "sentiment": _sentiment(sentiment) if sentiment else None,
            "near_stop": near_stop,
        })
    return {
        "target_date": end,
        "items": items,
        "open_count": sum(item["status"] == "持有" for item in items),
        "near_stop_count": sum(item["near_stop"] for item in items),
        "errors": errors,
    }


def build_context(config: dict) -> dict:
    """Expose watchlist choices without leaking the rest of watchlist.toml."""
    items = []
    for item in config.get("watchlist", []):
        symbol = item.get("symbol")
        if not symbol:
            continue
        active = item.get("active", "")
        items.append({
            "symbol": symbol,
            "name": item.get("name", symbol),
            "active": ", ".join(active) if isinstance(active, list) else str(active),
        })
    return {"watchlist": items}
