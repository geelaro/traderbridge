"""Consolidated exposure and loss budgets. No quotes, I/O or order submission."""
from collections import defaultdict
from decimal import Decimal as D, localcontext
from unicodedata import normalize


def normalize_label(name):
    return "".join(normalize("NFKC", name).upper().split())


def positions(valuation):
    """Combine the same instrument across brokers, preserving non-investable exposure."""
    result = {}
    for line in valuation["lines"]:
        if line["kind"] not in ("security", "investment"):
            continue
        key = line["name"] if line["kind"] == "security" else "账外·" + line["name"]
        row = result.setdefault(key, dict(value=D(0), invested=D(0)))
        if line["value"] is None:
            row.update(value=None, invested=None)
        elif row["value"] is not None:
            row["value"] += D(line["value"])
            if line["eligible"]:
                row["invested"] += D(line["value"])
    return result


def evaluate(valuation, rules, pending, proposal, today, checked):
    with localcontext() as ctx:
        ctx.prec = 80
        return _evaluate(valuation, rules, pending, proposal, today, checked)


def _evaluate(v, rules, pending, proposal, today, checked):
    issues = list(v["issues"])
    held = positions(v)
    result = dict(issues=issues, positions=held, buckets=[], limits=[], allowed=False,
                  day=v["day"], base=v["base"], investable=v["investable"])
    if not checked:
        issues.append("请核对全部持仓及在途计划")
    if v["day"] != today:
        issues.append("估值非今日，请更新价格和汇率")
    if not rules:
        issues.append("尚未配置预算和限额")
        return result
    missing = held.keys() - rules["positions"].keys()
    if missing:
        issues.append("缺少分类或风险估计 · " + "、".join(sorted(missing)))
    if v["investable"] is None or D(v["investable"]) <= 0:
        issues.append("缺少有效的正可投资资产")
        return result
    if missing or v["issues"]:
        return result

    capital = D(v["investable"])
    caps = rules["limits"]
    rows = defaultdict(lambda: [D(0), D(0), D(0)])
    buckets = {k: [D(0), D(0), D(0)] for k in ("core", "active", "reserve")}
    tags = {}

    def add(key, item, value, invested, loss, stage):
        industry = normalize_label(item["industry"])
        factors = tuple(sorted({normalize_label(f) for f in item["factors"]}))
        if tags.setdefault(key, (industry, factors)) != (industry, factors):
            issues.append(key + " 的行业或因子分类不一致")
        buckets[item["bucket"]][stage] += invested
        rows["portfolio", "组合风险"][stage] += loss
        rows["symbol", "单标的 · " + key][stage] += value
        rows["industry", "行业 · " + industry][stage] += value
        for factor in factors:
            rows["factor", "因子 · " + factor][stage] += value

    rows["portfolio", "组合风险"]
    for key, balances in held.items():
        item = rules["positions"][key]
        value = balances["value"]
        add(key, item, value, balances["invested"], value * D(item["stress"]) / 100, 0)
    for stage, plans in [(1, pending), (2, [proposal] if proposal else [])]:
        for plan in plans:
            value, loss = D(plan["amount"]), D(plan["loss"])
            add(plan["symbol"], plan, value, value, loss, stage)
            name = "在途 #" + str(plan["id"]) if stage == 1 else "拟新增"
            rows["single", name + " · " + plan["symbol"]][stage] = loss

    # Net reserve balances the three buckets, including debt and living allowance once.
    reserve = buckets["reserve"]
    for i in range(3):
        reserve[i] = (capital if i == 0 else 0) - buckets["core"][i] - buckets["active"][i]
    for key, amounts in buckets.items():
        target = D(rules["targets"][key])
        weight = amounts[0] * 100 / capital
        result["buckets"].append(dict(key=key, target=target, actual=amounts[0], weight=weight,
                                      deviation=weight-target, pending=amounts[1], change=amounts[2],
                                      projected=sum(amounts)*100/capital))

    def check(name, amounts, ceiling):
        left = ceiling - sum(amounts)
        result["limits"].append(dict(name=name, current=amounts[0], pending=amounts[1],
                                     change=amounts[2], ceiling=ceiling, left=left))
        if left < 0:
            issues.append(name + " 超限")

    for (kind, name), amounts in rows.items():
        check(name, amounts, capital * D(caps[kind]) / 100)
    floor = capital * D(caps["liquidity"]) / 100
    available = min(reserve[0], D(v["liquidity"]))
    check("可动用现金（扣流动性下限）", [0, -reserve[1], -reserve[2]], available - floor)
    result["allowed"] = not issues
    return result
