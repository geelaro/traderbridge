"""Pure, dated portfolio valuation from explicit marks and ledger balances."""
from decimal import Decimal, localcontext


def calculate(book, plan, *, close_day=None):
    with localcontext() as ctx:
        ctx.prec = 72
        return _calculate(book, plan, close_day)


def _calculate(book, plan, close_day):
    base, day = plan.get("base"), plan.get("day")
    issues = list(book["issues"])
    if close_day is None and not plan.get("complete"):
        issues.append("尚未确认全部账户及账外资产负债已登记")
    if day and day < book["last_day"]:
        issues.append("估值日早于最新流水，请更新估值")
    scope = plan.get("scope", {})
    for account in book["accounts"]:
        if account["id"] not in scope:
            issues.append(account["alias"] + " 未指定资产用途")

    def mark(group, key, label):
        item = plan.get(group, {}).get(key)
        if not item or item["day"] not in (day, close_day or day):
            issues.append(f"{key} 缺少估值日{label}")
            return None
        return Decimal(item["value"])

    lines, allocation = [], {}
    gross = debt = eligible = cash = Decimal(0)
    other = [dict(account_id=None, currency=base, name=r["name"], kind=r["kind"], quantity=r["amount"])
             for r in plan.get("other", [])]
    for row in book["items"] + other:
        key, kind, currency = row["account_id"], row["kind"], row["currency"]
        price = mark("prices", row["name"], "价格") if kind == "security" else 1
        rate = 1 if currency == base else mark("rates", currency, "汇率")
        use = scope.get(key) == "invest" if key else kind != "locked"
        value = Decimal(row["quantity"]) * price * rate if price and rate else None
        lines.append(dict(**row, value=value, eligible=use or kind == "debt", weight=None))
        if value is None:
            continue
        if kind == "debt":
            debt += value
        else:
            gross += value
            allocation[kind] = allocation.get(kind, 0) + value
            if use:
                eligible += value
                if kind == "cash":
                    cash += value

    reserve = Decimal(plan.get("reserve", 0))
    if not issues and reserve > cash:
        issues.append("生活预留超过可投资账户及账外可用现金")
    known = gross - debt if any(r["value"] is not None for r in lines) else None
    investable, liquidity = eligible - debt - reserve, cash - reserve
    goals = {}
    for key, goal in plan.get("goals", {}).items():
        target = Decimal(goal["target"])
        goals[key] = dict(**goal, gap=None if issues else max(0, target - investable),
                          progress=None if issues else investable / target,
                          liquid_gap=None if issues else max(0, Decimal(goal["liquidity"]) - liquidity))
    if not issues and gross:
        for row in lines:
            if row["kind"] != "debt":
                row["weight"] = row["value"] / gross
    return dict(base=base, day=day, issues=list(dict.fromkeys(issues)), lines=lines,
                known_net=known, allocation={} if issues else allocation, goals=goals,
                gross=None if issues else gross, debt=None if issues else debt,
                net=None if issues else gross - debt, investable=None if issues else investable,
                liquidity=None if issues else liquidity)
