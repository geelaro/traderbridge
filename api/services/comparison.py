"""Owner-only review queue. No approval, budget mutation, or order side effects."""
from collections import Counter
from contextlib import nullcontext
from datetime import datetime
from decimal import Decimal
from importlib import import_module
import sqlite3

from fastapi import HTTPException

from analysis.budget import normalize_label
from api.schemas.briefings import SGT
from api.services import budget, decisions, opportunities
from api.services.native_core import require_core
from data import account_ledger as ledger, opportunities as pool, research_evidence


def _ratio(model):
    if not model:
        return None, "缺少三情景"
    try:
        core = require_core("reward_risk", loader=import_module)
        prices = [model["bear"]["target"], model["current"], model["bull"]["target"]]
        return core.reward_risk([format(Decimal(v), "f") for v in prices]), None
    except (ImportError, AttributeError, OSError):
        return None, "需要兼容的 pios_core 0.7.0 或更新版本"
    except (ValueError, OverflowError, RuntimeError, TypeError):
        return None, "计算失败，请核对悲观价 < 现价 < 乐观价及精度"


def _labels(state, symbol):
    names = {"单标的 · " + symbol}
    items = [p for p in state["pending"] if p["symbol"] == symbol]
    if symbol in state["report"]["positions"] and state["rules"]:
        held = state["rules"]["positions"].get(symbol)
        if held:
            items.append(held)
    for item in items:
        names.add("行业 · " + normalize_label(item["industry"]))
        names.update("因子 · " + normalize_label(f) for f in item["factors"])
    return sorted(names)


def _priority(row, today):
    if row["effective"] == "invalid":
        return 0, "先复核", "；".join(row["reasons"]) or "原决策已失效"
    if row["effective"] in ("reject", "defer") or row["due"] < today:
        return 4, "暂不跟进", "已否决、暂缓或超过目标日"
    if row["effective"] == "approved":
        if row["ratio_issue"]:
            return 1, "核对风险收益", row["ratio_issue"]
        return 1, "跟踪批准", "六关通过且人工批准有效"
    if row["as_of"] != today or row["ratio_issue"] or not row["edge"]:
        return 2, "待补证", row["ratio_issue"] or ("报价非今日" if row["as_of"] != today else "缺少预期差评估")
    if row["shared"]:
        return 2, "核对敞口", "与其他机会共用风险来源，尚无有效批准"
    return 3, "待评估", "尚无有效批准，需逐项复核六关"


def board(path, source):
    now = datetime.now(SGT)
    cutoff = now.isoformat(timespec="microseconds")
    today = now.date().isoformat()
    latest = {}
    try:
        for record in pool.history(source, cutoff):
            item = record["item"]
            if item["asset_id"] in opportunities.ASSETS:
                latest.setdefault((item["asset_id"], item["horizon"]), record)
        evidence = research_evidence.read(source, cutoff)
    except sqlite3.Error as exc:
        raise HTTPException(409, "机会或证据暂不可读，请刷新") from exc

    rows = []
    with ledger.transaction(path) if path.exists() else nullcontext() as db:
        state = budget.read_snapshot(db).state
        contexts = decisions.evaluate_opportunities(db, now, latest, state, evidence)
        for (asset, horizon), record in latest.items():
            item = record["item"]
            symbol = opportunities.ASSETS[asset]
            ctx = contexts.get((asset, horizon)) or dict(history=[], effective="watch", invalid_reasons=[])
            action = ctx["history"][0]["snapshot"]["action"] if ctx["history"] else None
            gates = action["gates"] if action and action["opportunity_version"] == record["version"] else {}
            ratio, issue = _ratio(item["estimate"])
            rows.append(dict(asset=asset, symbol=symbol, horizon=horizon, version=record["version"],
                             due=item["due"], as_of=item["as_of"], effective=ctx["effective"],
                             reasons=ctx["invalid_reasons"], edge=gates.get("edge"), reward=gates.get("reward"),
                             price_pct=(record["result"] or {}).get("price_pct"), ratio=ratio, ratio_issue=issue,
                             labels=_labels(state, symbol), expires=action["expires"] if action else None))
    counts = Counter(label for row in rows for label in row["labels"])
    report = state["report"]
    for row in rows:
        row["shared"] = [name for name in row["labels"] if counts[name] > 1]
        row["rank"], row["priority"], row["reason"] = _priority(row, today)
    rows.sort(key=lambda r: (r["rank"], min(r["expires"], r["due"]) if r["effective"] == "approved"
                             else r["due"], r["symbol"], r["horizon"]))
    return dict(rows=rows, cutoff=cutoff, base=report["base"], day=report["day"], issues=report["issues"],
                budget_version=state["version"], wealth_version=state["wealth_version"],
                limits=[limit for limit in report["limits"] if counts[limit["name"]] > 1])
