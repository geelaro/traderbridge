"""Native-currency cash and principal replay for a local multi-account book."""

import re
from datetime import date
from decimal import Decimal

from data.asset_catalog import describe
from data.holdings import LedgerConflict

CURRENCIES = ("USD", "CNY", "HKD", "EUR", "GBP", "JPY", "CAD", "AUD", "SGD", "CHF")
SNAPSHOTS = {"opening", "check"}
SIGNS = {"deposit": 1, "withdrawal": -1, "dividend": 1, "fee": -1, "borrow": 1,
         "repay": -1, "transfer": -1, "fx": -1}
ZERO = Decimal(0)


def _amount(raw):
    value = Decimal(raw)
    if not value.is_finite() or value < 0 or value >= 10**12 or value != round(value, 6):
        raise LedgerConflict("金额须为非负数，最多 12 位整数和 6 位小数")
    return value


def _legs(row, accounts):
    """One immutable source row generates both legs, so they cannot be undone separately."""
    owner, currency, kind = row["account_id"], row["currency"], row["kind"]
    amount = _amount(row["amount"])
    peer, target = row["peer"], row["target_currency"]
    if owner not in accounts or currency not in CURRENCIES:
        raise LedgerConflict("账户或币种无效")
    if date.fromisoformat(row["day"]) > date.today():
        raise LedgerConflict("流水日期不能晚于今天")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", row["external_id"]):
        raise LedgerConflict("来源编号无效")
    if ((kind == "transfer") != (peer is not None) or (kind == "fx") != (target is not None)
            or (kind == "fx") != (row["received"] is not None)
            or (kind in SNAPSHOTS) != (row["debt"] is not None)):
        raise LedgerConflict("请核对负债、转入账户或换汇信息")
    if kind in SNAPSHOTS:
        return [(owner, currency, amount, _amount(row["debt"]))]
    if kind not in SIGNS or not amount:
        raise LedgerConflict("流水金额必须大于 0")
    delta = amount * SIGNS[kind]
    legs = [(owner, currency, delta, delta if kind in ("borrow", "repay") else ZERO)]
    if kind == "transfer":
        if peer == owner or peer not in accounts:
            raise LedgerConflict("请选择另一已登记账户")
        legs.append((peer, currency, amount, ZERO))
    if kind == "fx":
        received = _amount(row["received"])
        if target == currency or target not in CURRENCIES or not received:
            raise LedgerConflict("换汇须指定另一币种并填写实际到账金额")
        legs.append((owner, target, received, ZERO))
    return legs


def replay(accounts, rows, trades, *, validating=None):
    """Opening is start-of-day. Checks compare end-of-day without changing balances."""
    balances, history, seen, pending = {}, [], set(), []
    timeline = []
    for row in rows:
        legs = _legs(row, accounts)
        if row.get("undone_at"):
            continue
        for owner in {leg[0] for leg in legs}:
            ref = owner, row["external_id"]
            if ref in seen:
                raise LedgerConflict("资金来源编号重复")
            seen.add(ref)
        priority = {"opening": 0, "check": 3}.get(row["kind"], 2)
        timeline.append((row["day"], priority, row, legs))

    for trade in trades:
        if trade["cancelled"] or trade["kind"] not in ("buy", "sell"):
            continue
        currency = describe(trade["symbol"], date.fromisoformat(trade["day"]))["currency"]
        sign = 1 if trade["kind"] == "sell" else -1
        amount = sign * Decimal(trade["quantity"]) * Decimal(trade["price"]) - Decimal(trade["fee"])
        timeline.append((trade["day"], 1, trade, [(trade["account_id"], currency, amount, ZERO)]))

    debited = set()
    for day, priority, row, legs in sorted(timeline, key=lambda item: item[:2]):
        kind = row["kind"]
        for owner, currency, cash, debt in legs:
            key = (owner, currency)
            event = dict(account_id=owner, currency=currency, day=day, kind=kind,
                         external_id=row["external_id"], id=row["id"], symbol=row.get("symbol"),
                         peer=row.get("peer") if owner == row["account_id"] else row["account_id"],
                         source_line=row.get("source_line"), created_at=row.get("created_at"))
            if kind == "fx":
                rate = Decimal(row["received"]) / Decimal(row["amount"])
                event.update(rate=str(rate), pair=row["currency"] + "/" + row["target_currency"])
            if kind == "opening":
                if key in balances:
                    raise LedgerConflict("该账户币种已有期初，核对余额请使用对账快照")
                balances[key] = dict(account_id=owner, currency=currency, since=day, cash=ZERO,
                                     debt=ZERO, external=ZERO)
            if key not in balances:
                if priority == 1:
                    pending.append(dict(**event, amount=cash))
                    continue
                raise LedgerConflict(f"请先为相关账户登记 {currency} 期初，日期不得晚于该笔流水")
            state = balances[key]
            if kind == "check":
                event.update(cash_gap=cash - state["cash"], debt_gap=debt - state["debt"],
                             actual_cash=cash, actual_debt=debt)
                cash = debt = ZERO
            state["cash"] += cash
            state["debt"] += debt
            if kind in ("deposit", "withdrawal"):
                state["external"] += cash
            if state["debt"] < 0:
                raise LedgerConflict("还款金额超过未偿负债")
            if row is validating and cash < 0:
                debited.add(key)
            if key in debited and cash < 0 and state["cash"] < 0:
                raise LedgerConflict(f"{day} {currency} 可用现金不足，请核对期初、入金或借款")
            history.append(dict(**event, amount=cash, debt_change=debt,
                                cash=state["cash"], debt=state["debt"]))

    totals = {}
    for state in balances.values():
        currency = state["currency"]
        group = totals.setdefault(currency, dict(currency=currency, cash=ZERO, debt=ZERO, external=ZERO))
        for field in ("cash", "debt", "external"):
            group[field] += state[field]
    return dict(balances=list(balances.values()), totals=list(totals.values()),
                history=history[::-1], pending=pending[::-1],
                cancelled=[r for r in reversed(rows) if r.get("undone_at")])
