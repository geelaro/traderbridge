"""Read-only history views backed by the existing cache tables."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, timedelta
from heapq import nlargest

from analysis.decision_attribution import decision_attribution_summary
from api.services.json_values import json_value
from utils.trade_actions import action_label, has_action, restore_action


def build_signal_history(
    cache, days: int, symbol: str | None, strategy: str | None,
    action: str | None, only_active: bool, limit: int,
) -> dict:
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = cache.query_signals(scan_date=since, symbol=symbol, strategy=strategy)
    events = {}
    for row in rows:
        # Pass decoded metadata to the action helpers and reuse it for display.
        raw = row.get("indicators")
        try:
            indicators = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            indicators = {}
        record = restore_action({**row, "indicators": indicators if isinstance(indicators, dict) else {}})
        resolved = record.get("action") or {
            1: "legacy_buy", -1: "legacy_sell", 0: "hold",
        }.get(row["signal"], "hold")
        if (action and resolved != action) or (only_active and not has_action(record)):
            continue
        key = (row["symbol"], row["strategy"], row["bar_date"], row["signal"], resolved)
        event = events.get(key)
        if event is None:
            event = {
                "symbol": row["symbol"], "strategy": row["strategy"],
                "bar_date": row["bar_date"], "signal": row["signal"],
                "action": resolved, "action_label": action_label(record),
                "price": row["price"], "atr": row["atr"],
                "first_seen": row["scan_date"],
                "last_confirmed": row["scan_date"],
                "latest_id": row["id"], "confirmations": 0,
                "indicators": {}, "_scan_dates": set(),
            }
            events[key] = event
        event["first_seen"] = min(event["first_seen"], row["scan_date"])
        event["_scan_dates"].add(row["scan_date"])
        if (row["scan_date"], row["id"]) >= (event["last_confirmed"], event["latest_id"]):
            event["last_confirmed"] = row["scan_date"]
            event["latest_id"] = row["id"]
            event["price"] = row["price"]
            event["atr"] = row["atr"]
            event["indicators"] = record["indicators"]

    # Counts include every matching event. Page only after merging confirmations.
    matches = events.values()
    page = nlargest(limit, matches, key=lambda item: (
        item["bar_date"], item["last_confirmed"], item["latest_id"],
    ))
    for event in page:
        event["confirmations"] = len(event.pop("_scan_dates"))
    return json_value({
        "days": days, "event_count": len(events),
        "symbol_count": len({item["symbol"] for item in matches}),
        "open_count": sum(item["action"] in ("open_long", "open_short") for item in matches),
        "close_count": sum(item["action"] in ("close_long", "close_short") for item in matches),
        "items": page,
    })


def build_decision_history(
    cache, days: int, decision_type: str | None,
    symbol: str | None, risk_light: str | None, limit: int,
) -> dict:
    decisions = cache.query_decisions(
        days=days, decision_type=decision_type, symbol=symbol,
        risk_light=risk_light, limit=limit,
    )
    by_light = {}
    for row in decisions:
        light = row.get("risk_light") or "unknown"
        bucket = by_light.setdefault(light, {})
        kind = row["decision_type"]
        bucket[kind] = bucket.get(kind, 0) + 1
    trades = cache.query_trade_pnl(limit=5000) if decisions else []
    attribution = decision_attribution_summary(decisions, trades, group_by="risk_light")
    return json_value({
        "days": days,
        "counts": dict(Counter(row["decision_type"] for row in decisions)),
        "by_risk_light": by_light,
        "attribution": attribution,
        "items": decisions,
    })


def build_alert_history(cache, days: int, alert_type: str | None, limit: int) -> dict:
    counts, rows = cache.alert_page(days, alert_type, limit)
    by_type, by_day = Counter(), Counter()
    for day, kind, count in counts:
        by_type[kind] += count
        by_day[day] += count
    return json_value({
        "days": days, "total": sum(by_type.values()),
        "by_type": dict(by_type), "by_day": dict(by_day), "items": rows,
    })


KILL_SWITCH_KEYS = ("kill_switch:state", "kill_switch:active", "kill_switch:reason", "kill_switch:triggered_at")


def kill_switch_state(values: dict[str, str]) -> dict:
    raw = values.get("kill_switch:state")
    state = None
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                state = parsed
        except (TypeError, ValueError):
            pass
    if state is None:
        state = {
            "active": values.get("kill_switch:active") == "1",
            "reason": values.get("kill_switch:reason") or "",
            "triggered_at": values.get("kill_switch:triggered_at") or "",
        }
    return state


def build_kill_switch_status(cache) -> dict:
    values, history = cache.risk_state_with_alerts(
        KILL_SWITCH_KEYS, ("kill_switch", "kill_switch_reset"), days=365, limit=20,
    )
    state = kill_switch_state(values)
    return {
        "active": bool(state.get("active")),
        "reason": str(state.get("reason") or ""),
        "triggered_at": str(state.get("triggered_at") or ""),
        "history": history,
    }
