"""Value one consistent account snapshot and retain each confirmed household plan."""
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from importlib import import_module

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from analysis.wealth import calculate
from api.services import local_actions
from api.services.native_core import require_core
from data import account_ledger as ledger
from data import company_prices, funds, holdings, wealth_archive
from utils.market_calendar import latest_close
from data.asset_catalog import describe


def ledger_digest(accounts, trades, movements):
    payload = json.dumps([accounts, trades, movements], sort_keys=True, default=str)
    return sha256(payload.encode()).hexdigest()


def _net_cash(balances):
    """Only automatic valuation needs native netting. Never publish a partial result."""
    try:
        core = require_core("sum_amounts", loader=import_module)
        for balance in balances:
            amount = core.sum_amounts([format(balance["cash"], "f"), format(balance["debt"].copy_negate(), "f")])
            if not isinstance(amount, str):
                raise TypeError
            net = Decimal(amount)
            if not net.is_finite():
                raise ValueError
            if net:
                yield dict(account_id=balance["account_id"], currency=balance["currency"],
                           kind="cash" if net > 0 else "debt",
                           name="现金" if net > 0 else "融资借贷", quantity=str(net.copy_abs()))
    except (ImportError, AttributeError, OSError, TypeError, RuntimeError, ValueError, ArithmeticError) as exc:
        raise HTTPException(503, "自动估值需要兼容的 pios_core 和有效的资金余额") from exc


@dataclass(frozen=True)
class BookSnapshot:
    """Current book and its last confirmation, read in the same transaction."""
    book: dict
    confirmed_plan: dict | None
    confirmed_result: dict | None

    def current_value(self):
        return _value(self.book, self.book["plan"])


def read_book(db, *, automatic=False) -> BookSnapshot:
    accounts = ledger.accounts(db) if db else []
    ids = [a["id"] for a in accounts]
    movements = ledger.fund_rows(db) if db else []
    trades, items, issues = [], [], []
    if not accounts:
        issues.append("尚未登记账户，请先在真实持仓登记")
    trade_days = {}
    histories = ledger.all_histories(db, accounts) if db else {}
    for key, rows in histories.items():
        trades.extend(rows)
        if automatic:
            for row in rows:
                if not row["cancelled"]:
                    symbol = row["symbol"]
                    trade_days[symbol] = max(row["day"], trade_days.get(symbol, ""))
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
    funded = {owner for owner, _ in pockets}
    for key in ids:
        if key not in funded:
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
    if automatic:
        if report["balances"]:
            items.extend(_net_cash(report["balances"]))
    else:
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
    confirmed = json.loads(latest["plan"]) if latest else None
    plan = confirmed
    if confirmed:
        # Split adjustments invalidate current marks only. Historical reports
        # must retain the exact prices the owner confirmed.
        plan = dict(confirmed, prices=confirmed.get("prices", {}).copy())
        previous = saved.get("splits", {})
        for symbol in previous.keys() | splits.keys():
            if previous.get(symbol) != splits.get(symbol):
                plan["prices"].pop(symbol, None)
    book = dict(trade_days=trade_days, accounts=accounts, items=items, issues=issues, last_day=last_day,
                revision=digest, version=version, currencies=funds.CURRENCIES,
                plan=plan, splits=splits, ledger_revision=ledger_revision,
                valuation_current=saved.get("ledger_revision") == ledger_revision,
                saved_at=latest["created_at"] if latest else None)
    return BookSnapshot(book, confirmed, saved.get("result"))


def _value(book, plan, *, close_day=None):
    return jsonable_encoder(calculate(book, plan or {}, close_day=close_day), custom_encoder={Decimal: str})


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
            snapshot = read_book(db)
    else:
        snapshot = read_book(None)
    return dict(**snapshot.book, result=snapshot.current_value())


def preview(path, proposal):
    if not path.exists():
        raise HTTPException(409, "请先登记账户")
    with ledger.transaction(path) as db:
        book = read_book(db).book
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
        book = read_book(db).book
        if revision != book["revision"] or snapshot["result"] != _value(book, plan):
            raise HTTPException(409, "账本或设置已变化，请重新预览")
        version = ledger.save_wealth(db, json.dumps(plan, ensure_ascii=False),
                                     json.dumps(snapshot, ensure_ascii=False))
    return dict(version=version, message="财富战略已保存")


def automatic(path, cache, session=None):
    """Project registered assets without attesting to household completeness."""
    close = (session or latest_close(datetime.now(timezone.utc))).isoformat()
    if path.exists():
        with ledger.transaction(path) as db:
            book = read_book(db, automatic=True).book
    else:
        book = read_book(None).book
    saved = book["plan"] or {}
    base = saved.get("base", "USD")
    day = max(close, book["last_day"], saved.get("day", ""))
    plan = dict(base=base, day=day, complete=False, reserve=saved.get("reserve", "0"),
                scope={a["id"]: saved.get("scope", {}).get(a["id"], "invest") for a in book["accounts"]},
                other=saved.get("other", []), goals=saved.get("goals", {}), prices={}, rates={})
    securities = {i["name"]: book["trade_days"][i["name"]] for i in book["items"] if i["kind"] == "security"}
    currencies = {i["currency"] for i in book["items"]} - {base, "XXX"}
    requested = []
    for group, keys in (("prices", securities), ("rates", sorted(currencies))):
        for key in keys:
            earliest = max(close, securities.get(key, "") if group == "prices" else "")
            manual = saved.get(group, {}).get(key)
            if manual and earliest <= manual["day"] <= day:
                plan[group][key] = manual
                continue
            if earliest > close:
                book["issues"].append(f"{key} 最新成交晚于收盘行情，请等待收盘或补录价格")
                continue
            symbol = key if group == "prices" else key + base + "=X"
            requested.append((group, key, symbol))
    try:
        marks = company_prices.marks_for_symbols(cache, (s for _, _, s in requested), {close})
    except sqlite3.Error:
        book["issues"].append("本地行情缓存不可用")
        marks = {}
    for group, key, symbol in requested:
        mark = marks.get((symbol, close))
        if mark:
            plan[group][key] = dict(day=close, value=mark["close"], source=("本地收盘 · " + mark["source"])[:60])
    book.update(plan=plan, close_day=close, automatic=True, settings_day=saved.get("day"))
    return dict(**book, result=_value(book, plan, close_day=close))


def archive_close(path, cache, session):
    snapshot = automatic(path, cache, session)
    if (snapshot["result"]["issues"]
            or snapshot["plan"]["day"] != session.isoformat()
            or not any(use == "invest" for use in snapshot["plan"]["scope"].values())):
        return False
    with ledger.transaction(path) as db:
        if read_book(db).book["revision"] != snapshot["revision"]:
            return False
        return wealth_archive.record(path, snapshot)
