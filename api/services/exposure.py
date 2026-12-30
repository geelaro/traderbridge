"""Replay a disclosure file against an immutable wealth version without mutating the ledger."""
from datetime import date
from decimal import Decimal
from importlib import import_module

from fastapi import HTTPException

from api.services.native_core import require_core
from api.services import wealth


def _edition(symbol, fund, day):
    if day < fund.valid_from or (fund.valid_until and day > fund.valid_until):
        raise HTTPException(422, f"{symbol} 基金身份在估值日无效")
    seen = {}
    for row in fund.editions:
        key = row.disclosed, row.revision
        if key in seen and row != seen[key]:
            raise HTTPException(422, f"{symbol} 同一披露版本存在冲突")
        seen[key] = row
    return max((r for r in seen.values() if r.available <= day),
               key=lambda r: (r.disclosed, r.revision), default=None)


def _amount(value):
    raw = format(Decimal(value), "f")
    return raw.rstrip("0").rstrip(".") if "." in raw else raw


def preview(path, request):
    return calculate(wealth.overview(path, request.version), request)


def calculate(saved, request, *, drop_pct=None):
    result = saved["result"]
    day = date.fromisoformat(result["day"])
    securities = {r["name"] for r in result["lines"] if r["kind"] == "security"}
    funds, stocks = request.funds, request.stocks
    missing = securities - funds.keys() - stocks.keys()
    if missing:
        raise HTTPException(422, "请明确持仓属于基金或股票：" + "、".join(sorted(missing)))
    if funds.keys() - securities or funds.keys() & stocks.keys():
        raise HTTPException(422, "基金必须属于当前快照且不能同时列为股票")
    if len({f.identifier for f in funds.values()}) != len(funds):
        raise HTTPException(422, "基金标识重复")
    if sum(len(r.components) for f in funds.values() for r in f.editions) > 50000:
        raise HTTPException(422, "成分记录超过五万条，请缩小文件范围")
    positions, unpriced = [], []
    for row in result["lines"]:
        if row["value"] is None:
            mark = saved["plan"]["prices"].get(row["name"]) if row["kind"] == "security" else None
            unpriced.append(dict(symbol=row["name"], currency=row["currency"], kind=row["kind"],
                                 quantity=row["quantity"],
                                 price=mark["value"] if mark and mark["day"] == result["day"] else None))
        elif row["kind"] == "security":
            positions.append((row["name"], _amount(row["value"])))
    selected, weights = {}, {}
    priced = {symbol for symbol, _ in positions}
    for symbol, fund in sorted(funds.items()):
        edition = _edition(symbol, fund, day)
        selected[symbol] = dict(fund.model_dump(exclude={"editions"}),
                                edition=edition.model_dump(exclude={"components"}) if edition else None)
        if symbol in priced:
            weights[symbol] = [(c.symbol, c.weight_pct) for c in edition.components] if edition else []
    tags = {symbol: [[v] if v else [] for v in (t.industry, t.region, t.currency, t.ai)] + [t.factors]
            for symbol, t in stocks.items()}
    net = result["net"]
    try:
        core = require_core("original_value", "look_through", loader=import_module)
        for line in unpriced:
            line["original"] = line["quantity"] if line["kind"] != "security" else None
            if line["price"]:
                line["original"] = core.original_value(_amount(line["quantity"]), _amount(line["price"]))
        report = core.look_through(net=_amount(net) if net and Decimal(net) > 0 else None,
                                   positions=positions, funds=weights, tags=tags,
                                   **({"drop_pct": drop_pct} if drop_pct is not None else {}))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ImportError, AttributeError, RuntimeError, TypeError, OSError) as exc:
        if drop_pct is not None:
            raise HTTPException(503, "共同风险分析需要 pios_core 0.24.0 或更新版本") from exc
        raise HTTPException(503, "ETF 穿透需要兼容的 pios_core 0.4.0 或更新版本") from exc
    adjustable = sorted({r["name"] for r in result["lines"]
                         if r["kind"] == "security" and r["eligible"] and r["name"] in stocks})
    return dict(version=request.version, day=day, adjustable=adjustable, base=result["base"], net=net, issues=result["issues"],
                unpriced=unpriced, selected=selected, **report)
