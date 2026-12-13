"""Read-only operational and data-quality views for the local API."""

from __future__ import annotations

import hashlib
import logging
from collections import Counter
from datetime import date
from pathlib import Path

import pandas as pd

from api.services.json_values import json_value
from data.quality import flag_missing, flag_non_trading, flag_price_jumps, quality_report
from data.source_health import source_health_report
from utils.sectors import get_sector

logger = logging.getLogger(__name__)


def _splits_changed(cache) -> bool:
    path = Path(__file__).resolve().parents[2] / "data" / "splits.json"
    stored = cache.load_metadata("splits_hash")
    return bool(stored and path.exists() and stored != hashlib.sha256(path.read_bytes()).hexdigest())


def build_operations(config: dict, target_date: date, provider, cache, days: int) -> dict:
    symbols = list(dict.fromkeys(
        item["symbol"] for item in config.get("watchlist", []) if item.get("symbol")
    ))
    sectors = {}
    for symbol in symbols:
        sectors.setdefault(get_sector(symbol), []).append(symbol)

    trades = cache.query_trade_pnl(limit=30)
    with cache._lock:
        cache.init_schema()
        ops = cache.conn.execute(
            "SELECT ts, source, level, event, symbol, detail, value "
            "FROM ops_log ORDER BY ts DESC LIMIT 50"
        ).fetchall()
        reject_24h = cache.conn.execute(
            "SELECT COUNT(*) FROM ops_log WHERE event IN ('gate_reject','risk_reject') "
            "AND ts >= datetime('now','localtime','-24 hours')"
        ).fetchone()[0]
        total_24h = cache.conn.execute(
            "SELECT COUNT(*) FROM ops_log WHERE ts >= datetime('now','localtime','-24 hours')"
        ).fetchone()[0]
    columns = ("ts", "source", "level", "event", "symbol", "detail", "value")
    ops_rows = [dict(zip(columns, row)) for row in ops]
    source_health = source_health_report(cache, days=days)

    end = target_date.isoformat()
    start = (pd.Timestamp(target_date) - pd.Timedelta(days=90)).date().isoformat()
    quality = []
    errors = []
    for symbol in symbols:
        try:
            frame = provider.get_daily(symbol, start=start, end=end)
            if frame is None or frame.empty:
                errors.append(f"{symbol} 行情为空")
                continue
            frame = frame.loc[frame.index <= pd.Timestamp(end)].copy()
            if frame.empty:
                errors.append(f"{symbol} 截止日期前无行情")
                continue
            report = quality_report(flag_non_trading(flag_price_jumps(flag_missing(frame))))
            quality.append({
                "symbol": symbol,
                "data_as_of": pd.Timestamp(frame.index[-1]).date().isoformat(),
                **report,
            })
        except Exception as exc:
            logger.warning("Data quality unavailable for %s: %s", symbol, exc)
            errors.append(f"{symbol} 数据质量不可用")

    return json_value({
        "as_of": end, "source_health_days": days,
        "sectors": sectors,
        "trades": trades,
        "trades_total_pnl": sum(row["pnl"] for row in trades),
        "ops": ops_rows,
        "ops_by_event": dict(Counter(row["event"] for row in ops_rows)),
        "reject_24h": reject_24h,
        "total_24h": total_24h,
        "source_health": source_health,
        "data_quality": quality,
        "splits_changed": _splits_changed(cache),
        "errors": errors,
    })
