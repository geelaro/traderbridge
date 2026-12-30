"""Versioned budget snapshots and manual reservations in the owner's separate book."""
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from analysis.budget import evaluate
from api.services import candidate_risk, local_actions, wealth
from data import account_ledger as ledger
from data.asset_catalog import directory
from utils.env import load_toml


@dataclass(frozen=True)
class BudgetSnapshot:
    """Transaction-local inputs. Only state may enter a response or a saved budget."""
    state: dict
    wealth: wealth.BookSnapshot


def read_snapshot(db, change=None) -> BudgetSnapshot:
    assets = wealth.read_book(db)
    return BudgetSnapshot(_evaluate(db, assets, change), assets)


def _evaluate(db, assets, change):
    book = assets.book
    value = assets.current_value()
    last = ledger.budget_version(db) if db else None
    prior = json.loads(last["snapshot"]) if last else {}
    version = last["id"] if last else 0
    today = date.today().isoformat()
    revision = sha256(f'{book["revision"]}:{version}:{today}'.encode()).hexdigest()
    rules = prior.get("rules")
    pending = prior.get("pending", [])
    checked = prior.get("checked", False) and prior.get("book_revision") == book["revision"]
    proposal = release = None
    if change:
        if change.revision != revision:
            raise HTTPException(409, "账本、日期或预算已变化，请刷新后重试")
        if not book["plan"]:
            raise HTTPException(409, "请先保存财富估值")
        if change.release:
            # A release never edits rules or re-attests a changed ledger.
            release = change.release
            if not any(p["id"] == release for p in pending):
                raise HTTPException(409, "在途计划已释放或不存在")
            pending = [p for p in pending if p["id"] != release]
        else:
            rules = change.rules.model_dump(mode="json")
            if rules["volatility_cap"] is None:
                rules.pop("volatility_cap")
            checked = change.checked
        if change.proposal:
            proposal = dict(**change.proposal.model_dump(mode="json"), id=version+1, base=value["base"])
    if any(p["base"] != value["base"] for p in pending):
        value = dict(value, issues=[*value["issues"], "在途计划币种与当前估值不同，请切回原币或核对后释放"],
                     investable=None)
    if book["plan"] and not book["valuation_current"]:
        message = "账本已变化或旧版估值未绑定账本，请重新确认财富估值"
        if change and not release and not proposal:
            raise HTTPException(409, message)
        value = dict(value, issues=[*value["issues"], message], investable=None)
    watchlist = directory(load_toml(local_actions.WATCHLIST), date.today())
    symbols = {s: a["currency"] for s, a in watchlist.items() if a["eligible"] and a["currency"] != "XXX"}
    report = evaluate(value, rules, pending, proposal, today, checked)
    cap = (rules or {}).get("volatility_cap")
    previous_cap = (prior.get("rules") or {}).get("volatility_cap")
    if proposal and Decimal(cap or "0") != Decimal(previous_cap or "0"):
        report["issues"].append("请先单独保存并确认年化波动率上限")
    if (proposal or cap) and report["limits"] and not release:
        comparison = candidate_risk.compare(value, report, pending, proposal, symbols, cap)
        report["comparison"] = comparison
        if cap:
            report["issues"].extend(comparison["issues"])
            report["allowed"] = not report["issues"]
    if proposal:
        symbol = proposal["symbol"]
        if symbol not in symbols:
            report["issues"].append("拟新增标的未列入可持仓观察列表")
        elif symbol not in report["positions"] and (proposal["quote"] or {}).get("day") != today:
            report["issues"].append("新标的需填写今日原币单价与来源")
        report["allowed"] = not report["issues"]
    return jsonable_encoder(dict(symbols=symbols, version=version, revision=revision, wealth_version=book["version"],
                                 book_revision=book["revision"], checked=checked, rules=rules,
                                 pending=pending, proposal=proposal, release=release, report=report),
                            custom_encoder={Decimal: str})


def overview(path, version=None):
    if not path.exists() and version is None:
        return read_snapshot(None).state
    if path.exists():
        with ledger.transaction(path) as db:
            if version is None:
                return read_snapshot(db).state
            row = ledger.budget_version(db, version)
            if row:
                return dict(json.loads(row["snapshot"]), saved_at=row["created_at"])
    raise HTTPException(404, "预算版本不存在")


def preview(path, change):
    if not path.exists():
        raise HTTPException(409, "请先登记账户与估值")
    with ledger.transaction(path) as db:
        state = read_snapshot(db, change).state
    token = local_actions.remember(("budget", path), (change, state))
    return dict(state, token=token)


def confirm(path, token):
    change, previewed = local_actions.consume(("budget", path), token)
    with ledger.transaction(path, write=True) as db:
        state = read_snapshot(db, change).state
        if state != previewed:
            raise HTTPException(409, "预算结果已变化，请重新核对")
        if change.proposal and not state["report"]["allowed"]:
            raise HTTPException(409, "风险检查未通过，禁止新增占用")
        if change.proposal:
            state["pending"].append(state["proposal"])
        state.pop("symbols")
        state["version"] += 1
        version = ledger.save_budget(db, state["wealth_version"], json.dumps(state, ensure_ascii=False))
    return dict(version=version, message="已保存预算版本")
