"""Company dossier assembled only from evidence visible at the requested cutoff."""
from datetime import datetime, timedelta
from importlib import import_module

import exchange_calendars as xcals
from fastapi import HTTPException

from api.services import evidence
from api.services.card_valuations import implied_growth
from data import company_prices, research_evidence

HORIZONS = (5, 20, 60)
SECTIONS = ("thesis", "forecast", "earnings", "filing", "guidance", "valuation")


def _visible(rows, asset):
    return [r for r in rows if r["asset_id"] == asset and (r.get("observation") or {}).get("kind") == "company"]


def _usable(row):
    return row["status"] in ("current", "historical") and row["reliability"] != "unverified"


def _reaction(path, symbol, benchmark, published, cutoff, core):
    closes = xcals.get_calendar("XNYS").schedule["close"]
    index = closes.searchsorted(published, side="left") - 1
    if index < 0 or published > closes.iloc[-1]:
        return dict(issue="发布日期超出交易日历", windows=[])
    dates = {n: closes.index[index+n].date().isoformat() for n in (0, *HORIZONS)
             if index+n < len(closes) and closes.iloc[index+n] <= cutoff}
    prices = evidence._query(company_prices.marks, path, symbol, benchmark, set(dates.values()))
    start = dates[0]
    windows = []
    for n in HORIZONS:
        end = dates.get(n)
        row = dict(days=n, end=end, stock=prices.get((symbol, end)), benchmark=prices.get((benchmark, end)))
        if not end:
            row["issue"] = "未到期" if index+n < len(closes) else "超出交易日历"
        elif not all((s, d) in prices for s in (symbol, benchmark) for d in (start, end)):
            row["issue"] = "缺少起止收盘价"
        elif not core:
            row["issue"] = "计算扩展不可用"
        else:
            values = [prices[s, d]["close"] for s in (symbol, benchmark) for d in (start, end)]
            row["stock_pct"], row["benchmark_pct"], row["gap_pp"] = core.event_returns(values)
        windows.append(row)
    return dict(start=start, stock=prices.get((symbol, start)), benchmark=prices.get((benchmark, start)),
                windows=windows)


def _valuation(rows, core):
    if not rows:
        return None
    latest = rows[0]
    basis = latest["observation"]["basis"]
    # Do not count multiple editions for the same observation day.
    sample = {}
    for row in rows:
        if row["source"] == latest["source"] and row["observation"]["basis"] == basis:
            sample.setdefault(row["event_at"][:10], row)
    values = [r["observation"]["value"] for r in sample.values() if _usable(r)]
    if not _usable(latest):
        return None
    return dict(pe=values[0], basis=basis, source=latest["source"], day=latest["event_at"][:10],
                samples=len(values), start=min(day for day, r in sample.items() if _usable(r)),
                rank_pct=core.pe_rank(values[0], values[1:]) if core and len(values)>1 else None,
                growth_pct=round(implied_growth(float(values[0])), 4))


def report(path, day, minute, asset, period, benchmark, writable):
    if asset not in evidence.COMPANIES:
        raise HTTPException(422, "请选择研究目录中的上市公司")
    data = evidence.board(path, day, minute, None, writable)
    data["assets"] = evidence.COMPANIES
    rows = sorted(_visible(data.pop("rows"), asset),
                  key=lambda r: (r["event_at"], r["published_at"], r["observation"]["edition"], r["id"]),
                  reverse=True)
    periods = list(dict.fromkeys(r["observation"]["event_key"] for r in rows))
    if period and period not in periods:
        raise HTTPException(404, "该时点无此财期")
    period = period or next(iter(periods), None)
    sections = {k: [] for k in SECTIONS}
    for row in rows:
        obs = row["observation"]
        if obs["event_key"] == period:
            sections[obs["section"]].append(row)
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not all(callable(getattr(core, k, None))
                                            for k in ("pe_rank", "event_returns", "earnings_gap")):
            core = None
    except (ImportError, OSError, AttributeError):
        core = None
    data.update(periods=periods, period=period, sections=sections, benchmark=benchmark,
                engine=core.__version__ if core else None, valuation=None, reaction=None, gaps=[])
    if not period:
        return data
    ceiling = max((r["event_at"] for r in sections["valuation"]), default="")
    valuations = [r for r in rows if r["observation"]["section"] == "valuation" and r["event_at"] <= ceiling]
    data["valuation"] = _valuation(valuations, core) if sections["valuation"] else None
    # Preserve the forecast actually known before the first release, even after later edits.
    releases = [r for r in sections["earnings"] if _usable(r)]
    if releases:
        published = datetime.fromisoformat(min(r["published_at"] for r in releases))
        before = evidence._stamp(published - timedelta(microseconds=1))
        prior = _visible(evidence._query(research_evidence.read, path, before), asset)
        for actual in releases:
            obs = actual["observation"]
            candidates = [r for r in prior if _usable(r) and r["observation"]["section"] == "forecast"
                          and r["observation"]["event_key"] == period and r["observation"]["basis"] == obs["basis"]]
            expected = max(candidates, key=lambda r: (r["published_at"], r["observation"]["edition"], r["id"]),
                           default=None)
            gap = core.earnings_gap(obs["value"], expected["observation"]["value"]) if expected and core else None
            data["gaps"].append(dict(actual_id=actual["id"], expected=expected, gap=gap))
        data["reaction"] = _reaction(path, evidence.COMPANIES[asset], benchmark, published, data["cutoff"], core)
    return data
