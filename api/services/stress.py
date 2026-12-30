"""Read-only scenario previews and owner decisions. Never create trading instructions."""
import json
from decimal import Decimal
from importlib import import_module

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from api.services import exposure, local_actions, wealth
from api.services.native_amounts import exact_amount
from api.services.native_core import require_core
from data import account_ledger as ledger


def history(path, version):
    if not path.exists():
        return []
    with ledger.transaction(path) as db:
        return ledger.stress_history(db, version)


def preview(path, request):
    version = request.exposure.version
    saved = wealth.overview(path, version)
    result = saved["result"]
    if result["net"] is None or Decimal(result["net"]) <= 0 or result["liquidity"] is None:
        raise HTTPException(409, "请先补全估值并确认净值为正")
    report = exposure.calculate(saved, request.exposure)
    symbol = request.symbol
    holdings = [exact_amount(r["value"]) for r in result["lines"]
                if r["kind"] == "security" and r["eligible"] and r["name"] == symbol]
    if not holdings or symbol not in request.exposure.stocks:
        raise HTTPException(422, "请选择可投资账户中直接持有的股票")
    factors = request.exposure.stocks[symbol].factors
    groups = report["groups"]
    amounts = {row["label"]: row["total"] for row in groups["factor"]}
    stock = next(row["total"] for row in groups["symbol"] if row["label"] == symbol)
    total = report["securities"]
    shocks = [(stock, request.stock, True), (total, request.market, True),
              (amounts.get(request.rates_factor, "0"), request.rates, request.rates_factor in factors),
              (amounts.get(request.tech_factor, "0"), request.tech, request.tech_factor in factors),
              (total, request.liquidity, True)]
    inputs = dict(net=exact_amount(result["net"]), cash=exact_amount(result["liquidity"]),
                  adjustable=holdings, target=exact_amount(request.target), manual=request.manual, shocks=shocks)
    try:
        core = require_core("stress_balance", versioned=True, loader=import_module)
        comparison = core.stress_balance(**inputs)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (AttributeError, ImportError, TypeError, RuntimeError, OSError) as exc:
        raise HTTPException(503, "压力测试需要兼容的 pios_core 0.5.0 或更新版本") from exc
    previous = history(path, version)
    snapshot = dict(version=version, day=result["day"], base=result["base"], symbol=symbol,
                    rates_factor=request.rates_factor, tech_factor=request.tech_factor,
                    unknown=report["unknown"], unclassified=amounts[None], selected=jsonable_encoder(report["selected"]),
                    inputs=inputs, comparison=comparison, engine=core.__version__,
                    previous=previous[0]["id"] if previous else 0)
    token = local_actions.remember(("stress", path), (snapshot, saved))
    return dict(token=token, snapshot=snapshot)


def confirm(path, decision):
    snapshot, saved = local_actions.consume(("stress", path), decision.token)
    with ledger.transaction(path, write=True) as db:
        row = ledger.wealth_version(db, snapshot["version"])
        if not row or row["created_at"] != saved["saved_at"] or json.loads(row["snapshot"])["result"] != saved["result"]:
            raise HTTPException(409, "估值快照已变化，请重新试算")
        key = ledger.append_stress(db, dict(snapshot, actor="owner", decision=decision.decision,
                                            reason=decision.reason))
    return dict(id=key)
