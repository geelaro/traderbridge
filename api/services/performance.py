"""Read-only PnL and risk report views for the local API."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, time

from analysis.hypothetical_positions import compute_hypothetical_positions
from analysis.pnl_breakdown import (
    realized_pnl_summary,
    resolve_period,
    unrealized_pnl_summary,
)
from analysis.risk_report import RiskReport
from api.services.json_values import json_value


def build_pnl(config: dict, target_date: date, period: str, provider, cache) -> dict:
    positions = compute_hypothetical_positions(config, target_date, provider) or []
    hypothetical = [{**position, "shares": 1} for position in positions]
    since, _ = resolve_period(period, datetime.combine(target_date, time.min))
    until = target_date.isoformat()
    realized = realized_pnl_summary(cache, since=since, until=until)
    unrealized = unrealized_pnl_summary(hypothetical)
    return json_value({
        "as_of": until,
        "period": period,
        "since": since,
        "until": until,
        "unrealized_basis": "hypothetical_per_share",
        "realized": realized,
        "unrealized": unrealized,
        "mixed_total": realized["total"] + unrealized["total"],
    })


def build_risk_report(config: dict, provider, cache) -> dict:
    report = RiskReport(config, provider, cache)
    data = report.build()
    return json_value({
        **data,
        "markdown": report.format_markdown(data),
        "sections": [asdict(section) for section in data["sections"]],
    })
