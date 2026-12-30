"""Point-in-time studies, fixed close-to-close convention, no live strategy imports."""
from collections import defaultdict
from datetime import datetime, time
from decimal import Decimal
from unicodedata import normalize
from uuid import NAMESPACE_URL, uuid5

import exchange_calendars as xcals
from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import local_actions, research_records
from api.services.native_core import CoreUnavailable, require_core
from data import company_prices, strategy_studies as store
from data.research_catalog import UNIVERSE

HORIZONS = (1, 5, 20, 60)
SYMBOLS = [symbol for _, symbol, group, company in UNIVERSE if company or group == "benchmark"]
BASELINES = {
    "trend": "跨资产绝对趋势 · 标的过去 60 日收益为正时观察，否则保持现金",
    "relative": "个股相对强弱 · 过去 20 日跑赢基准时观察，否则跟踪基准",
    "surprise": "重大事件预期差 · 对照首发初值和当时共识，保留无预期差样本",
}


def _now():
    return datetime.now(SGT)


def _key(text):
    return "".join(normalize("NFKC", text).casefold().split())


def preview(path, proposal):
    now = research_records.timestamp(_now())
    item = proposal.item.model_dump(mode="json")
    rows = research_records.query(store.read, path, now)
    if item["kind"] == "strategy":
        symbols = item["universe"]
        if not set(symbols) <= set(SYMBOLS) or len(set(symbols)) != len(symbols) or item["benchmark"] in symbols:
            raise HTTPException(422, "标的池需来自研究目录，不得重复或包含自身基准")
        identity = "strategy/" + _key(item["name"])
    else:
        for k in ("published_at", "acquired_at"):
            item[k] = research_records.timestamp(getattr(proposal.item, k))
        if not item["published_at"] <= item["acquired_at"] <= now:
            raise HTTPException(422, "首次公开、获取、当前时间须依次排列")
        parent = next((r["item"] for r in rows if r["id"] == item["strategy"]
                       and r["version"] == item["strategy_version"] and r["item"]["kind"] == "strategy"), None)
        if not parent or item["symbol"] not in parent["universe"]:
            raise HTTPException(422, "请选择对应策略版本的研究标的")
        identity = f'event/{item["strategy"]}/{item["strategy_version"]}/{item["symbol"]}/' + _key(item["event_key"])
    key = uuid5(NAMESPACE_URL, "pios/studies/" + identity).hex
    prior = next((r for r in rows if r["id"] == key), None)
    if (proposal.id and proposal.id != key) or proposal.previous != (prior["version"] if prior else 0):
        raise HTTPException(409, "记录已存在或版本变化，请在原记录上修订")
    if prior:
        old = prior["item"]
        if item["kind"] == "event" and any(item[k] != old[k] for k in
                ("consensus", "initial", "published_at", "acquired_at", "event_key", "category")):
            raise HTTPException(409, "首次信息不可替换，请另填修订值")
        if old == item:
            raise HTTPException(409, "内容未变化")
    token = local_actions.remember(("studies", path), (key, proposal.previous, item, proposal.reason))
    return dict(token=token, item=item, version=proposal.previous+1, reason=proposal.reason)


def confirm(path, token):
    args = local_actions.consume(("studies", path), token)
    try:
        return research_records.query(store.append, path, *args, lambda: research_records.timestamp(_now()))
    except store.Conflict as exc:
        raise HTTPException(409, "版本或时间变化，请重新核对") from exc


def _dates(row, schedule, cutoff, family):
    # Acquisition cannot precede public release. Backfills describe market response only.
    known = datetime.fromisoformat(row["item"]["acquired_at"])
    closes = schedule["close"]
    i = int(closes.searchsorted(known, side="right"))
    if i >= len(schedule) or known < schedule["open"].iloc[0]:
        row.update(tradable=None, start=None, windows=[dict(days=n, issue="未覆盖") for n in HORIZONS])
        return
    row["tradable"] = max(known, schedule["open"].iloc[i]).astimezone(SGT).isoformat()
    row["start"] = schedule.index[i].date().isoformat()
    # The comparison signal uses only completed closes strictly before release.
    if family != "surprise":
        j = int(closes.searchsorted(datetime.fromisoformat(row["item"]["published_at"]), side="left")) - 1
        lookback = 60 if family == "trend" else 20
        row["baseline"] = dict(days=lookback, kind=family)
        if j < lookback:
            row["baseline"]["issue"] = "未覆盖"
        else:
            row["baseline"].update(start=schedule.index[j-lookback].date().isoformat(),
                                   end=schedule.index[j].date().isoformat())
    row["windows"] = []
    for n in HORIZONS:
        w = dict(days=n)
        if i+n >= len(schedule):
            w["issue"] = "未覆盖"
        else:
            w["end"] = schedule.index[i+n].date().isoformat()
            if closes.iloc[i+n] > cutoff:
                w["issue"] = "未到期"
        row["windows"].append(w)


def _intervals(row):
    if "baseline" in row:
        yield row["baseline"].get("start"), row["baseline"]
    for w in row["windows"]:
        yield row["start"], w


def _measure(events, path):
    symbols, dates = set(), set()
    for row in events:
        for start, w in _intervals(row):
            if "issue" not in w:
                dates.update([start, w["end"]])
                symbols.update([row["item"]["symbol"], row["benchmark"]])
    marks = research_records.query(company_prices.marks_for_symbols, path, sorted(symbols), dates)
    try:
        core = require_core("event_returns", versioned=True)
    except CoreUnavailable:
        core = None
    for row in events:
        for start, w in _intervals(row):
            if "issue" in w:
                continue
            ticker = row["item"]["symbol"]
            pair = (ticker, ticker if w.get("kind") == "trend" else row["benchmark"])
            values = [marks.get((s, d)) for s in pair for d in (start, w["end"])]
            w["marks"] = values
            if not all(values):
                w["issue"] = "缺价"
            elif not core:
                w["issue"] = "pios_core 不可用"
            else:
                try:
                    stock, benchmark, gap = core.event_returns([v["close"] for v in values])
                    w["stock_pct"] = stock
                    if w.get("kind") == "trend":
                        w["marks"] = values[:2]
                    else:
                        w.update(benchmark_pct=benchmark, gap_pp=gap)
                except (ValueError, OverflowError):
                    w["issue"] = "价格或计算异常"
    return core.__version__ if core else None


def board(path, day, minute, writable):
    now = _now()
    end = time.max if minute is None else time.fromisoformat(minute).replace(second=59, microsecond=999999)
    cutoff = min(now, datetime.combine(day, end, tzinfo=SGT))
    stamp = research_records.timestamp(cutoff)
    rows = research_records.query(store.read, path, stamp)
    profiles, versions = {}, defaultdict(list)
    for row in rows:
        item = row["item"]
        if item["kind"] == "strategy":
            profiles[row["id"], row["version"]] = dict(**row, events=[])
        elif item["published_at"] <= stamp and item["acquired_at"] <= stamp:
            versions[row["id"]].append(row)
    schedule = xcals.get_calendar("XNYS").schedule
    events = []
    for history in versions.values():
        row = dict(**history[0], history=history[1:], overlap=False)
        item = row["item"]
        profile = profiles[item["strategy"], item["strategy_version"]]
        row["benchmark"] = profile["item"]["benchmark"]
        _dates(row, schedule, cutoff, profile["item"]["family"])
        profile["events"].append(row)
        events.append(row)
    engine = _measure(events, path)
    for profile in profiles.values():
        latest = {}
        for row in sorted(profile["events"], key=lambda r: r["start"] or ""):
            if row["start"]:
                symbol = row["item"]["symbol"]
                prior = latest.get(symbol)
                if prior and row["start"] <= prior["windows"][-1].get("end", "9999-12-31"):
                    row["overlap"] = prior["overlap"] = True
                latest[symbol] = row
        summary = []
        for index, n in enumerate(HORIZONS):
            windows = [r["windows"][index] for r in profile["events"]]
            gaps = [w["gap_pp"] for w in windows if "gap_pp" in w]
            summary.append(dict(days=n, valid=len(gaps), total=len(windows),
                                low=min(gaps, key=Decimal, default=None), high=max(gaps, key=Decimal, default=None)))
        profile["summary"] = summary
    return dict(profiles=list(profiles.values()), cutoff=cutoff, engine=engine, symbols=SYMBOLS,
                baselines=BASELINES, can_edit=writable and day == now.date() and minute is None)
