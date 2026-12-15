"""Preview a US closing brief, optionally sending one Feishu card."""

import argparse
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.bootstrap import setup_runtime
setup_runtime()

import exchange_calendars as xcals

from api.services.card_valuations import SNAPSHOT, card_valuations
from api.services.decision_summary import summarize_scan
from api.services.today import build_market_state, build_positions, build_signals
from data import DataProvider
from data.cache import CacheManager
from utils import load_toml
from utils.notify import Notifier


def latest_close(now: datetime) -> date:
    """The NYSE calendar includes holidays, early closes and DST changes."""
    closes = xcals.get_calendar("XNYS").schedule["close"]
    return closes.loc[closes <= now].index[-1].date()


def fmt(value, suffix=""):
    return "—" if value is None else f"{value:.2f}{suffix}"


def build_brief(config, day, provider, cache):
    market = build_market_state(config, day, provider)
    scan = build_signals(config, day, provider)
    summary = summarize_scan(config, day, provider, cache, market, scan)
    positions = build_positions(config, day, provider)
    errors = [*summary["errors"], *positions["errors"]]
    if scan["missing_symbols"]:
        errors.append("未覆盖标的 " + "、".join(scan["missing_symbols"]))

    market_lines = [
        f"{b['symbol']} {fmt(b['close'])}（{b['as_of'] or '缺行情'}）"
        for b in market["benchmarks"] if b["symbol"] in ("SPY", "QQQ")
    ]
    vix_as_of = "实时" if market["vix_source"] == "realtime" else market["vix_eod_as_of"] or "缺行情"
    market_lines.append(f"VIX {fmt(market['vix'])}（{vix_as_of}） · 市场情绪 {market['sentiment']['label']}")
    snapshot = summary["risk_snapshot"] or {}
    light = {"green": "绿", "yellow": "黄", "red": "红"}.get(market["level"], "未知")
    risk = (f"风险灯 {light} · 模拟组合 VaR {fmt(snapshot.get('var_pct'), '%')}"
            f" · 集中度 HHI {fmt(snapshot.get('hhi'))}")
    actions = [
        f"{s['symbol']} {s['action_label']} · {s['strategy']}（{s['bar_date']}）"
        for s in scan["items"]
    ]
    held = [p for p in positions["items"] if p["status"] == "持有"]
    holdings = [
        f"{p['symbol']} 浮盈亏 {fmt(p['pnl_pct'], '%')} · 距止损 {fmt(p['distance_pct'], '%')}"
        for p in held
    ]
    focus = []
    for position in held:
        if position["near_stop"]:
            status = "已触及或越过" if position["distance_pct"] <= 0 else "接近"
            focus.append(f"{position['symbol']} {status}参考止损线")
    focus += [f"{r['symbol']} 受限 · {r['reason']}" for r in summary["rejected"]]
    focus += [f"{a['symbol']} {a['strategy']} · 关注{a['action_label']}"
              for a in scan["strategy_alerts"] if a["level"] in ("alert", "warn")]

    for row in scan["items"]:
        if row["bar_date"] != day.isoformat():
            errors.append(f"{row['symbol']} 动作来自 {row['bar_date']}，请核对行情日期")
    verdict = summary["verdict_text"]
    if not summary["trading_paused"] and (
        not scan["scan_count"] or "信号门禁分析不可用" in errors
    ):
        verdict = "扫描或门禁数据不足，请核查"
    sections = [
        ("市场概览", "\n".join(market_lines)),
        ("今日判断", verdict + "\n" + risk),
        ("策略动作", "\n".join(actions) or ("未检测到动作" if scan["scan_count"] else "无扫描数据")),
        ("模拟持仓 · 非实盘", "\n".join(holdings) or ("数据不足" if positions["errors"] else "无持仓")),
    ]
    if day >= SNAPSHOT:
        rows = card_valuations(day, provider)["items"]
        sections.append(("决策卡 · 隐含利润年增速（2026 Q3 财务数据、5 年、年回报 10%、期末 25 倍）",
                         "\n".join(f"{r['symbol']} {fmt(r['implied_growth_pct'], '%')} "
                                   f"（{r['price_date'] or '缺行情'}）" for r in rows)))
    sections.append(("下一交易日关注", "\n".join(focus[:8]) or "暂无额外提示"))
    if errors:
        sections.append(("数据提示", "\n".join(dict.fromkeys(errors))))
    return sections


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="watchlist.toml")
    parser.add_argument("--date", type=date.fromisoformat, help="Completed US session (YYYY-MM-DD)")
    parser.add_argument("--notify", action="store_true", help="Send the preview to Feishu")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    latest = latest_close(datetime.now(timezone.utc))
    day = args.date or latest
    if day > latest or not xcals.get_calendar("XNYS").is_session(day.isoformat()):
        parser.error("请选择已收盘的美股交易日")
    sections = build_brief(load_toml(args.config), day, DataProvider(), CacheManager())
    print(f"美股收盘简报 · {day}")
    for label, text in sections:
        print(f"\n{label}\n{text}")
    if args.notify:
        if not Notifier(async_mode=False).closing_brief(day.isoformat(), sections):
            raise SystemExit("日报发送失败，请检查飞书配置和日志")
        print("飞书日报已发送")


if __name__ == "__main__":
    main()
