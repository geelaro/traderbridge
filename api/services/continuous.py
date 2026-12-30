"""Read-only continuous exposure review. Never creates an executable instruction."""
from datetime import datetime, timedelta
from decimal import Decimal
from importlib import import_module
import json
from unicodedata import normalize

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from api.schemas.briefings import SGT
from api.services import budget, decisions, local_actions, research_records, simulation_budget
from api.services.native_amounts import budget_amount, fixed, negated
from api.services.native_core import require_core
from data import account_ledger as ledger, continuous_reviews, strategy_studies

DIMENSIONS = ("fundamental", "valuation", "trend", "macro")
REASONS = {
    "add": "超过缓冲区，可复核增持，仍需单独建立模拟计划",
    "reduce_review": "超过缓冲区，仅提示复核减仓，不释放预算",
    "hold": "目标与现有敞口一致",
    "buffer": "整手调整金额未超过净资产缓冲与往返成本之和",
    "lot": "差额不足一手，保持原仓",
    "budget": "剩余现金或风险预算不足一手，暂停增持",
    "pending": "差额涉及在途占用，请先核对计划，不模拟卖出未持有证券",
    "over_limit": "现有敞口超过许可上限，优先复核风险，不适用执行缓冲",
}


def _profiles(source, now, symbol, horizon, strategy=None):
    latest = {}
    for row in research_records.query(strategy_studies.read, source, research_records.timestamp(now), strategy):
        if row["item"]["kind"] == "strategy":
            latest.setdefault(row["id"], row)
    return [r for r in latest.values() if symbol in r["item"]["universe"]
            and r["item"].get("allocation_horizon") == horizon]


def options(path, source, asset, horizon):
    if not path.exists():
        raise HTTPException(409, "请先在真实持仓登记券商账户")
    with ledger.transaction(path) as db:
        snapshot = budget.read_snapshot(db)
        ctx = decisions.approved_decision(db, source, asset, horizon, snapshot.state)
    plan = snapshot.wealth.confirmed_plan
    accounts = [dict(id=a["id"], alias=a["alias"]) for a in snapshot.wealth.book["accounts"]
                if plan["scope"].get(a["id"]) == "invest"]
    saved = ctx["history"][0]
    return dict(accounts=accounts, profiles=_profiles(source, datetime.now(SGT), ctx["symbol"], horizon),
                decision_id=saved["id"], evidence=saved["snapshot"]["evidence"],
                reservation=saved["snapshot"]["reservation"],
                reviews=continuous_reviews.read(source, saved["id"]))


def _signals(body, snapshot, now):
    selected = {r["id"]: r for r in snapshot["evidence"]}
    sources, briefings, refs = set(), set(), []
    for key in DIMENSIONS:
        rating = body.ratings[key]
        ref = selected.get(rating.id)
        if not ref or ref["version"] != rating.version:
            raise HTTPException(409, "评分只能引用本次审批绑定的证据版本")
        source = "".join(normalize("NFKC", ref["source"]).casefold().split())
        citation = ref.get("briefing")
        if source in sources or (citation and json.dumps(citation, sort_keys=True) in briefings):
            raise HTTPException(409, "同源证据不能重复计分，请补充独立来源")
        if not timedelta(0) <= now - datetime.fromisoformat(ref["published_at"]) <= timedelta(days=body.max_age_days):
            raise HTTPException(409, "证据已超出本次设定的有效天数")
        if key != "macro" and ref["asset_id"] != body.asset_id:
            raise HTTPException(409, "基本面、估值和趋势须引用本标的证据")
        sources.add(source)
        if citation:
            briefings.add(json.dumps(citation, sort_keys=True))
        refs.append(dict(dimension=key, **{k: ref[k] for k in (
            "id", "version", "statement", "source", "reliability", "published_at", "review_day", "status")}))
    return refs


def _balances(core, budget_view, body, symbol, reservation):
    state = budget_view.state
    plan = budget_view.wealth.confirmed_plan
    if plan["scope"].get(body.account_id) != "invest":
        raise HTTPException(409, "请选择当前估值中的投资账户")
    lines = budget_view.wealth.confirmed_result["lines"]
    others = [p for p in state["pending"] if p["id"] != reservation["id"]]
    same = [p for p in others if p["symbol"] == symbol]
    # Reservations without account assignments are conservatively charged here.
    cash = [fixed(r["value"]) for r in lines if r.get("account_id") == body.account_id
            and r["kind"] == "cash" and r["currency"] == "USD"]
    available = core.sum_amounts(cash + [negated(plan["reserve"]), negated(body.frozen)]
                                 + [negated(p["amount"]) for p in others])
    if Decimal(available) < 0:
        raise HTTPException(409, "分户现金无法覆盖冻结、生活预留与其他在途占用")
    # Mark actual and simulated shares at the same quote, keeping approved capital fixed.
    positions = [(r["account_id"], fixed(r["quantity"])) for r in lines
                 if r["kind"] == "security" and r["name"] == symbol and r["eligible"] and r["currency"] == "USD"]
    shares = core.sum_amounts([qty for _, qty in positions] or ["0"])
    held = core.original_value(shares, body.entry)
    sellable = core.sum_amounts([qty for owner, qty in positions if owner == body.account_id] or ["0"])
    return dict(available=available, held=fixed(held), sellable=sellable,
                pending=core.sum_amounts([p["amount"] for p in same] or ["0"]))


def review(path, source, body):
    if not path.exists():
        raise HTTPException(409, "请先登记账户")
    with ledger.transaction(path) as db:
        return _review(db, source, body)


def _review(db, source, body):
    if body.invalidated:
        raise HTTPException(409, "已报告基本面证伪，请暂停调整并重新评估六关，禁止自动改变期限")
    now = datetime.now(SGT)
    observed = body.observed_at.astimezone(SGT)
    if observed.date() != now.date() or not timedelta(0) <= now-observed <= timedelta(minutes=15):
        raise HTTPException(409, "报价必须是新加坡当日最近 15 分钟内的观测")
    budget_view = budget.read_snapshot(db)
    ctx = decisions.decision_context(db, source, body.asset_id, body.horizon,
                                     latest_only=True, state=budget_view.state)
    capital, reservation = decisions.current_budget(ctx, body)
    snapshot = ctx["history"][0]["snapshot"]
    if reservation["bucket"] != ("core" if body.horizon == "core" else "active"):
        raise HTTPException(409, "决策期限与预算用途不匹配，短中期使用主动仓，长期使用核心仓")
    if observed < datetime.fromisoformat(ctx["history"][0]["recorded_at"]):
        raise HTTPException(409, "请在审批后重新核对报价")
    prior, versions = simulation_budget.commitments(db, reservation["id"])
    if any(Decimal(body.risk_pct) != Decimal(rate) for _, _, rate in versions):
        raise HTTPException(409, "同一笔在途预算的风险比例须与已有计划一致")
    profiles = _profiles(source, now, ctx["symbol"], body.horizon, body.strategy)
    profile = next((p for p in profiles if (p["id"], p["version"]) ==
                    (body.strategy, body.strategy_version)), None)
    if not profile:
        raise HTTPException(409, "策略版本或标的池变化，请刷新并重新核对")
    refs = _signals(body, snapshot, now)
    try:
        core = require_core("continuous_review", "sum_amounts", "original_value",
                            versioned=True, loader=import_module)
        balances = _balances(core, budget_view, body, ctx["symbol"], reservation)
        inputs = {k: getattr(body, k) for k in ("entry", "exit_price", "cost", "risk_pct", "lot",
                                                 "maximum", "slippage", "buffer")}
        result = core.continuous_review(
            **inputs, **balances, capital=budget_amount(capital),
            amount=budget_amount(reservation["amount"]), loss=budget_amount(reservation["loss"]),
            scores=[body.ratings[k].score for k in DIMENSIONS], prior=prior)
    except (ImportError, AttributeError, TypeError, OSError) as exc:
        raise HTTPException(503, "连续仓位需要 pios_core 0.27.0 或更新版本") from exc
    except (ArithmeticError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return dict(simulation_only=True, model="R17-v2", engine=core.__version__, observed_at=observed,
                at=now, symbol=ctx["symbol"], inputs=body.model_dump(mode="json"), strategy=profile,
                evidence=refs, commitments=versions, reservation=reservation, capital=capital,
                revision=ctx["revision"], budget_version=ctx["budget_version"], wealth_version=ctx["wealth_version"],
                expires=snapshot["action"]["expires"], balances=balances, result=result,
                reason=REASONS[result["status"]])


def _stable(report):
    return jsonable_encoder({k:v for k,v in report.items() if k != "at"}, custom_encoder={Decimal: str})


def preview(path, source, body):
    report = review(path, source, body)
    token = local_actions.remember(("continuous", path, source), (body, _stable(report)))
    return dict(report, token=token)


def confirm(path, source, token):
    import sqlite3
    from contextlib import closing

    body, previous = local_actions.consume(("continuous", path, source), token)
    with local_actions.config_lock, closing(sqlite3.connect(source.as_uri()+"?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        with ledger.transaction(path, write=True) as accounts:
            current = _stable(_review(accounts, source, body))
            if current != previous:
                raise HTTPException(409, "审批、账本或研究依据已变化，请重新试算")
            return continuous_reviews.append(db, body.decision_id, current, research_records.timestamp(datetime.now(SGT)))
