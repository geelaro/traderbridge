"""Value one consistent account snapshot and retain each confirmed household plan."""
import json
from datetime import date
from decimal import Decimal
from hashlib import sha256

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from analysis.wealth import calculate
from api.services import local_actions
from data import account_ledger as ledger
from data import funds, holdings
from data.asset_catalog import describe


def ledger_digest(accounts, trades, movements):
    payload = json.dumps([accounts, trades, movements], sort_keys=True, default=str)
    return sha256(payload.encode()).hexdigest()


def _book(db):
    accounts = ledger.accounts(db) if db else []
    ids = [a["id"] for a in accounts]
    movements = ledger.fund_rows(db) if db else []
    trades, items, issues = [], [], []
    if not accounts:
        issues.append("尚未登记账户，请先在真实持仓登记")
    for account in accounts:
        key = account["id"]
        rows = ledger.history(db, key)
        trades.extend(rows)
        for symbol, pos in holdings.balances(rows).items():
            if pos["quantity"] <= 0:
                continue
            currency = describe(symbol, date.fromisoformat(pos["last_day"]))["currency"]
            if currency == "XXX":
                issues.append(f"{symbol} 币种未核实")
            items.append(dict(account_id=key, name=symbol, currency=currency, kind="security",
                              quantity=str(pos["quantity"]), basis=str(pos["basis"])))
    report = funds.replay(ids, movements, trades)
    names = {a["id"]: a["alias"] for a in accounts}
    pockets = {(b["account_id"], b["currency"]) for b in report["balances"]}
    for owner, currency in sorted({(r["account_id"], r["currency"]) for r in items} - pockets):
        if currency != "XXX":
            issues.append(f"{names[owner]} 缺少 {currency} 现金与负债期初，零余额也需登记")
    for key in ids:
        if not any(owner == key for owner, _ in pockets):
            issues.append(names[key] + " 未登记现金与负债期初")
    for r in report["pending"]:
        if (r["account_id"], r["currency"]) not in pockets:
            issues.append(f"{names[r['account_id']]} 缺少 {r['currency']} 期初，成交未核算")
    checked = set()
    for r in report["history"]:
        pocket = r["account_id"], r["currency"]
        if r["kind"] == "check" and pocket not in checked:
            checked.add(pocket)
            if r["cash_gap"] or r["debt_gap"]:
                issues.append(f"{names[pocket[0]]} {pocket[1]} 对账存在差额")
    for b in report["balances"]:
        if b["cash"] < 0:
            issues.append(f"{names[b['account_id']]} {b['currency']} 现金为负，请核对负债")
        for kind in ("cash", "debt"):
            if b[kind]:
                items.append(dict(account_id=b["account_id"], currency=b["currency"], kind=kind,
                                  name="现金" if kind == "cash" else "负债", quantity=str(b[kind])))
    last_day = max((r["day"] for r in report["history"] + report["pending"]), default="")
    last_day = max(last_day, max((r["day"] for r in trades if not r["cancelled"]), default=""))
    latest = ledger.wealth_version(db) if db else None
    version = latest["id"] if latest else 0
    ledger_revision = ledger_digest(accounts, trades, movements)
    digest = sha256(f"{ledger_revision}:{version}".encode()).hexdigest()
    # Match prices to the actual split events, including reversals on the same day.
    splits = {}
    for row in trades:
        if row["kind"] == "split":
            splits.setdefault(row["symbol"], []).append([row["id"], row["cancelled"]])
    saved = json.loads(latest["snapshot"]) if latest else {}
    plan = json.loads(latest["plan"]) if latest else None
    if plan:
        previous = saved.get("splits", {})
        for symbol in previous.keys() | splits.keys():
            if previous.get(symbol) != splits.get(symbol):
                plan["prices"].pop(symbol, None)
    return dict(accounts=accounts, items=items, issues=issues, last_day=last_day,
                revision=digest, version=version, currencies=funds.CURRENCIES,
                plan=plan, splits=splits, ledger_revision=ledger_revision,
                valuation_current=saved.get("ledger_revision") == ledger_revision,
                saved_at=latest["created_at"] if latest else None)


def _value(book, plan):
    return jsonable_encoder(calculate(book, plan or {}), custom_encoder={Decimal: str})


def overview(path, version=None):
    if version is not None:
        if path.exists():
            with ledger.transaction(path) as db:
                prior = ledger.wealth_version(db, version)
                if prior:
                    return dict(version=version, saved_at=prior["created_at"],
                                plan=json.loads(prior["plan"]), **json.loads(prior["snapshot"]))
        raise HTTPException(404, "没有该财富战略版本")
    if path.exists():
        with ledger.transaction(path) as db:
            book = _book(db)
    else:
        book = _book(None)
    return dict(**book, result=_value(book, book["plan"]))


def preview(path, proposal):
    if not path.exists():
        raise HTTPException(409, "请先登记账户")
    with ledger.transaction(path) as db:
        book = _book(db)
    if proposal.revision != book["revision"]:
        raise HTTPException(409, "账本或设置已变化，请刷新")
    plan = proposal.plan.model_dump(mode="json")
    symbols = {r["name"] for r in book["items"] if r["kind"] == "security"}
    currencies = {r["currency"] for r in book["items"]} - {plan["base"], "XXX"}
    if (not set(plan["scope"]) <= {a["id"] for a in book["accounts"]}
            or not set(plan["prices"]) <= symbols or not set(plan["rates"]) <= currencies):
        raise HTTPException(422, "请核对账户、证券或换汇方向")
    snapshot = dict(accounts=book["accounts"], result=_value(book, plan),
                    ledger_revision=book["ledger_revision"], splits=book["splits"])
    token = local_actions.remember(("wealth", path), (proposal.revision, plan, snapshot))
    return dict(token=token, **snapshot)


def confirm(path, token):
    revision, plan, snapshot = local_actions.consume(("wealth", path), token)
    with ledger.transaction(path, write=True) as db:
        book = _book(db)
        if revision != book["revision"] or snapshot["result"] != _value(book, plan):
            raise HTTPException(409, "账本或设置已变化，请重新预览")
        version = ledger.save_wealth(db, json.dumps(plan, ensure_ascii=False),
                                     json.dumps(snapshot, ensure_ascii=False))
    return dict(version=version, message="财富战略已保存")
