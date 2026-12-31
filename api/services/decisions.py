"""Owner-only decisions. No budget mutation, order creation or broker access."""
from contextlib import closing, contextmanager
from datetime import datetime
import sqlite3

from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.schemas.decisions import GATES
from api.services import budget, local_actions, opportunities
from data import account_ledger as ledger, opportunities as pool, research_evidence


def decision_context(db, source, asset, horizon, *, latest_only=False, state=None):
    now = datetime.now(SGT)
    cutoff = now.isoformat(timespec="microseconds")
    matches = pool.history(source, cutoff, latest_for=(asset, horizon))
    opportunity = matches[0] if matches else None
    if not opportunity or asset not in opportunities.ASSETS:
        raise HTTPException(404, "请先保存该期限的研究机会")
    latest = ledger.latest_decisions(db)
    history = None if latest_only else ledger.decisions(db, asset, horizon)
    return _assemble(now, opportunity, state if state is not None else budget.read_snapshot(db).state,
                     research_evidence.read(source, cutoff), latest, _owners(latest, now), history)


def _owners(latest, now):
    # Include approvals outside the visible comparison list. Only a chain's
    # own approval is exempt when rechecking its reservation.
    today = now.date().isoformat()
    owners = {}
    for key, row in latest.items():
        action = row["snapshot"]["action"]
        if action["status"] == "approved" and action["expires"] >= today:
            owners.setdefault(action["reservation"], set()).add(key)
    return owners


def evaluate_opportunities(db, now, records, state, refs):
    """Evaluate the board against one shared set of current decisions."""
    if not db or not records:
        return {}
    latest = ledger.latest_decisions(db)
    owners = _owners(latest, now)
    return {key: _effective(_assemble(now, record, state, refs, latest, owners))
            for key, record in records.items()}


def _assemble(now, opportunity, state, refs, latest, owners, history=None):
    asset = opportunity["item"]["asset_id"]
    key = asset, opportunity["item"]["horizon"]
    symbol = opportunities.ASSETS[asset]
    if history is None:
        history = [latest[key]] if key in latest else []
    return dict(sizing=(state["report"]["investable"], state["symbols"].get(symbol)),
                today=now.date().isoformat(), opportunity=opportunity, evidence=refs, gates=GATES,
                symbol=symbol, history=history, budget_version=state["version"],
                wealth_version=state["wealth_version"], revision=state["revision"],
                issues=state["report"]["issues"], listed=symbol in state["symbols"],
                held=symbol in state["report"]["positions"], valuation_day=state["report"]["day"],
                reservations=[p for p in state["pending"] if p["symbol"] == symbol
                              and (p["id"] not in owners or owners[p["id"]] == {key})])


def _snapshot(ctx, action):
    refs = {r["id"]: r for r in ctx["evidence"]}
    selected = []
    for key, version in action["evidence"].items():
        if key not in refs or refs[key]["version"] != version:
            raise HTTPException(409, "研究证据已变化，请刷新后重审")
        selected.append(refs[key])
    opportunity = ctx["opportunity"]
    if opportunity["version"] != action["opportunity_version"]:
        raise HTTPException(409, "机会已修订，请刷新后重审")
    item = opportunity["item"]
    today = ctx["today"]
    plan = next((r for r in ctx["reservations"] if r["id"] == action["reservation"]), None)
    issues = list(ctx["issues"])
    for key, label in GATES.items():
        if action["gates"][key]["result"] != "pass":
            issues.append(label + "尚未通过")
    if not any(r["asset_id"] == action["asset_id"] for r in selected):
        issues.append("至少关联一条本标的研究证据")
    if any(r["status"] in ("missing", "delayed") or r["reliability"] == "unverified"
           or (r["review_day"] and r["review_day"] < today) for r in selected):
        issues.append("关联证据缺失、延迟、未核实或已过复核日")
    if not item["estimate"]:
        issues.append("风险收益待补证，请先补齐三情景估值")
    if not today <= action["expires"] <= item["due"]:
        issues.append("有效期须在今天至机会目标日之间")
    if ctx["valuation_day"] != today or item["as_of"] != today:
        issues.append("批准需使用今日估值和今日机会报价")
    if not ctx["listed"]:
        issues.append("标的未列入可持仓观察列表")
    if not plan:
        issues.append("请选择该标的未被其他批准占用的在途预算")
    elif not ctx["held"] and (plan["quote"] or {}).get("day") != ctx["valuation_day"]:
        issues.append("在途预算报价已过期")
    # Track new disclosures too, including evidence not yet selected by the owner.
    baseline = {r["id"]: r["version"] for r in ctx["evidence"]
                if r["asset_id"] == item["asset_id"] and r["category"] in ("fact", "consensus")}
    return dict(action=action, actor="owner", opportunity=opportunity, evidence=selected,
                disclosure_versions=baseline,
                reservation=plan, issues=issues, **{k: ctx[k] for k in
                ("budget_version", "wealth_version", "revision", "today", "symbol")})


def _read(path, source, asset, horizon, *, latest_only=False):
    if not path.exists():
        raise HTTPException(409, "请先在真实持仓登记券商账户")
    with ledger.transaction(path) as db:
        return decision_context(db, source, asset, horizon, latest_only=latest_only)


def board(path, source, asset, horizon):
    ctx = _effective(_read(path, source, asset, horizon))
    del ctx["sizing"]
    return ctx


def approved_decision(db, source, asset, horizon, state):
    ctx = decision_context(db, source, asset, horizon, latest_only=True, state=state)
    if _effective(ctx)["effective"] != "approved":
        raise HTTPException(409, "请先完成有效的六关审批")
    return ctx


def _effective(ctx):
    ctx["effective"] = "watch"
    ctx["invalid_reasons"] = []
    if ctx["history"]:
        saved = ctx["history"][0]["snapshot"]
        action = saved["action"]
        ctx["effective"] = action["status"]
        if action["status"] == "approved":
            try:
                current = _snapshot(ctx, action)
                if current["disclosure_versions"] != saved.get("disclosure_versions"):
                    ctx["invalid_reasons"] = ["同标的事实或共识有变化，或原批准缺少证据基线，请重新评估六关"]
                elif current != saved or current["issues"]:
                    ctx["invalid_reasons"] = current["issues"] or ["账本、估值、预算或日期已变化，请重新审批"]
            except HTTPException as exc:
                ctx["invalid_reasons"] = [exc.detail]
            if ctx["invalid_reasons"]:
                ctx["effective"] = "invalid"
    return ctx


def _review(ctx, action):
    previous = ctx["history"][0]["version"] if ctx["history"] else 0
    if action["previous"] != previous:
        raise HTTPException(409, "决策已修订，请刷新后重试")
    return _snapshot(ctx, action)


def preview(path, source, body):
    ctx = _read(path, source, body.asset_id, body.horizon, latest_only=True)
    snapshot = _review(ctx, body.model_dump(mode="json"))
    token = local_actions.remember(("decision", path, source), snapshot)
    return dict(token=token, **snapshot)


def confirm(path, source, body):
    saved = local_actions.consume(("decision", path, source), body.token)
    action = saved["action"]
    approving = action["status"] == "approved"
    if approving != body.approve:
        raise HTTPException(409, "批准须由本人明确确认")
    with guarded_write(path, source) as db:
        ctx = decision_context(db, source, action["asset_id"], action["horizon"], latest_only=True)
        current = _review(ctx, action)
        if current != saved:
            raise HTTPException(409, "关联数据已变化，请重新预览")
        if approving and current["issues"]:
            raise HTTPException(409, "；".join(current["issues"]))
        stamp = datetime.now(SGT).isoformat(timespec="microseconds")
        key = ledger.append_decision(db, current, stamp)
    return dict(id=key, version=action["previous"] + 1, recorded_at=stamp)


@contextmanager
def guarded_write(path, source):
    # Hold both writers until the decision commits. The research DB is never modified.
    with local_actions.config_lock, closing(sqlite3.connect(source.as_uri() + "?mode=rw", uri=True)) as guard:
        guard.execute("BEGIN IMMEDIATE")
        with ledger.transaction(path, write=True) as db:
            yield db


def approved_budget(path, source, body):
    return current_budget(_read(path, source, body.asset_id, body.horizon, latest_only=True), body)


def current_budget(ctx, body):
    _effective(ctx)
    if ctx["effective"] != "approved" or ctx["history"][0]["id"] != body.decision_id:
        raise HTTPException(409, "请使用当前有效的已批准决策")
    plan = ctx["history"][0]["snapshot"]["reservation"]
    capital, currency = ctx["sizing"]
    if capital is None or currency != "USD" or plan["base"] != currency:
        raise HTTPException(409, "试算需要有效的美元可投资资产和同币种预算")
    return capital, plan
