"""Read-only sizing for manual simulation. No Python calculation fallback."""
from decimal import Decimal
from importlib import import_module

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from api.services.native_core import require_core
from api.services import decisions
from api.services.native_amounts import Amount, budget_amount


class Size(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    quantity: int = Field(gt=0, le=2**53 - 1)
    cash_required: Amount
    risk_budget: Amount
    planned_loss: Amount


def preview(path, source, body):
    capital, plan = decisions.approved_budget(path, source, body)
    return calculate(body, capital, plan)


def calculate(body, capital, plan, prior=()):
    inputs = dict(capital=budget_amount(capital), amount=budget_amount(plan["amount"]), loss=budget_amount(plan["loss"]),
                  risk_pct=body.risk_pct, entry=body.entry, exit_price=body.exit_price,
                  cost=body.cost, lot=body.lot)
    try:
        try:
            requested = getattr(body, "planned_quantity", None)
            if prior or requested is not None:
                core = require_core("allocate_long", loader=import_module)
                result = core.allocate_long(**inputs, requested=requested, prior=list(prior))
            else:
                core = require_core("size_long", loader=import_module)
                result = core.size_long(**inputs)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        size = Size.model_validate(result)
        if ((requested is not None and requested != size.quantity) or size.quantity % body.lot or
                not 0 < Decimal(size.cash_required) <= min(Decimal(inputs["amount"]), Decimal(inputs["capital"])) or
                not 0 < Decimal(size.planned_loss) <= Decimal(size.risk_budget) <= Decimal(inputs["loss"])):
            raise RuntimeError("invalid sizing result")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "仓位计算扩展不可用，请检查 pios_core 安装和版本") from exc
    return dict(decision_id=body.decision_id, simulation_only=True, currency="USD",
                api_version=core.API_VERSION, **size.model_dump())
