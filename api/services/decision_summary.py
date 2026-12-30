"""Read-only reconstruction of the Today decision summary."""

from __future__ import annotations

import json
import logging
from datetime import date

from analysis.what_if import compare_portfolios
from api.services.audit import KILL_SWITCH_KEYS, kill_switch_state
from api.services.json_values import json_value
from api.services.risk_analytics import RiskDataUnavailable, load_risk_portfolio
from api.services.today import build_market_state, build_signals
from utils.market_state import MarketRegime, MarketState, Volatility
from utils.sectors import DEFAULT_SECTORS
from strategy.signal_gate import SignalGate

logger = logging.getLogger(__name__)


def _operational_state(cache, target_date: date) -> tuple[dict | None, bool, str]:
    today = target_date == date.today()
    keys = ("risk_operational_snapshot", "date", "trading_paused", "pause_reason")
    values = cache.load_risk_state_many(keys + KILL_SWITCH_KEYS if today else keys)
    raw = values.get("risk_operational_snapshot")
    snapshot = None
    if raw:
        try:
            value = json.loads(raw)
            if isinstance(value, dict) and value.get("as_of") == target_date.isoformat():
                snapshot = value
        except (TypeError, ValueError):
            logger.warning("Operational risk snapshot is malformed")
    if today:
        manual = kill_switch_state(values)
        if manual.get("active"):
            reason = "Kill Switch: " + str(manual.get("reason") or "")
            if snapshot is not None:
                snapshot.update(paused=True, pause_reason=reason)
            return snapshot, True, reason
    if snapshot is not None:
        return snapshot, bool(snapshot.get("paused")), str(snapshot.get("pause_reason") or "")
    if values.get("date") != target_date.isoformat():
        return None, False, ""
    return None, values.get("trading_paused") == "True", values.get("pause_reason") or ""


def _gate_state(market: dict) -> MarketState | None:
    if not market.get("regime") or not market.get("volatility"):
        return None
    return MarketState(
        regime=MarketRegime[market["regime"]],
        volatility=Volatility[market["volatility"]],
        adx=0, ma20=0, ma50=0, ma200=0, bb_width_pct=0,
    )


def _rejected(config: dict, market: dict, signals: list[dict]) -> list[dict]:
    state = _gate_state(market)
    ms_config = config.get("market_state", {})
    gate = SignalGate(
        ms_enabled=ms_config.get("enabled", False),
        market_state=state,
        vol_high_scalar=ms_config.get("vol_high_scalar", 0.7),
    )
    rejected = []
    for signal in signals:
        action = signal["action"]
        if action == "open_short":
            ok, reason = False, "SHORT_ENTRY_RESEARCH_ONLY"
        elif action == "open_long":
            ok, reason = gate.allow_buy(signal, {}, None)
        else:
            ok, reason = True, ""
        if not ok:
            rejected.append({
                "symbol": signal["symbol"], "strategy": signal["strategy"],
                "reason": reason,
            })
    return rejected


def _risk_snapshot(config: dict, target_date: date, provider, cache) -> tuple[dict | None, dict | None]:
    years = max(int(config.get("scanner", {}).get("lookback_years", 3)), 1)
    prices, weights, _ = load_risk_portfolio(
        config, "hypothetical", target_date, provider, years,
    )
    if len(weights) < 2:
        raise RiskDataUnavailable("风险快照至少需要两个标的")
    snapshot = compare_portfolios(prices, weights, weights, sector_map=DEFAULT_SECTORS)["before"]
    previous = cache.load_previous_risk_snapshot(target_date.isoformat())
    if previous is None:
        return snapshot, None
    comparison_date, previous_snapshot = previous
    delta = {
        key: snapshot[key] - previous_snapshot[key]
        for key in ("var_pct", "hhi", "sector_hhi", "effective_n")
        if key in snapshot and isinstance(previous_snapshot.get(key), (int, float))
    }
    delta["comparison_date"] = comparison_date
    return snapshot, delta


def _verdict(market: dict, paused: bool, pause_reason: str,
             signals: list[dict], rejected: list[dict]) -> tuple[str, str]:
    if paused:
        return "paused", f"交易已暂停: {pause_reason}" if pause_reason else "交易已暂停"
    if market["level"] == "red":
        return "red", "市场风险偏高"
    if not signals:
        return "no_signal", "今日无策略动作"
    if len(rejected) >= len(signals):
        return "all_blocked", "今日策略动作全部受到门禁限制"
    remaining = len(signals) - len(rejected)
    if market["top_risk_level"] == "high":
        return "top_caution", f"今日有 {remaining} 个未被门禁拦截的动作，大盘上涨过热"
    return "actionable", f"今日有 {remaining} 个未被门禁拦截的策略动作"


def build_decision_summary(config: dict, target_date: date, provider, cache) -> dict:
    market = build_market_state(config, target_date, provider)
    scan = build_signals(config, target_date, provider)
    return summarize_scan(config, target_date, provider, cache, market, scan)


def summarize_scan(config, target_date: date, provider, cache, market: dict, scan: dict) -> dict:
    """Share the same market and scan observations across all sections of a brief."""
    signals = scan["items"]
    errors = [*market["errors"], *scan["errors"]]
    try:
        rejected = _rejected(config, market, signals)
    except Exception as exc:
        logger.warning("Signal gate summary unavailable: %s", exc)
        rejected = []
        errors.append("信号门禁分析不可用")
    try:
        snapshot, delta = _risk_snapshot(config, target_date, provider, cache)
    except Exception as exc:
        logger.warning("Read-only risk snapshot unavailable: %s", exc)
        snapshot = delta = None
        errors.append("风险快照不可用")
    live_risk, paused, pause_reason = _operational_state(cache, target_date)
    verdict_code, verdict_text = _verdict(market, paused, pause_reason, signals, rejected)
    return json_value({
        "target_date": target_date.isoformat(),
        "verdict_code": verdict_code, "verdict_text": verdict_text,
        "risk_level": market["level"], "risk_reasons": market["reasons"],
        "top_risk_level": market["top_risk_level"],
        "top_risk_reasons": market["top_risk_reasons"],
        "sentiment": market["sentiment"],
        "regime": market["regime"], "volatility": market["volatility"],
        "signals": signals, "signals_total": len(signals),
        "rejected": rejected, "rejected_count": len(rejected),
        "risk_snapshot": snapshot, "risk_delta": delta,
        "live_risk": live_risk, "trading_paused": paused,
        "pause_reason": pause_reason, "errors": errors,
    })
