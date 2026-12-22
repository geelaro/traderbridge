"""Read-only sizing for manual simulation. No Python calculation fallback."""
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from importlib import import_module
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from api.services import decisions

Amount = Annotated[str, Field(pattern=r"^[0-9]{1,20}\.[0-9]{6}$")]


class Size(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    quantity: int = Field(gt=0, le=2**53 - 1)
    cash_required: Amount
    risk_budget: Amount
    planned_loss: Amount


def _amount(value):
    # Existing ledger values may use exponent notation or sub-micro FX precision.
    try:
        number = Decimal(value)
        if not number.is_finite() or not 0 < number < 10**20:
            raise InvalidOperation
        return format(number.quantize(Decimal("0.000001"), rounding=ROUND_DOWN), "f")
    except (InvalidOperation, TypeError, ValueError):
        raise HTTPException(409, "预算金额无效，请核对账本") from None


def preview(path, source, body):
    capital, plan = decisions.approved_budget(path, source, body)
    return calculate(body, capital, plan)


def calculate(body, capital, plan, prior=()):
    inputs = dict(capital=_amount(capital), amount=_amount(plan["amount"]), loss=_amount(plan["loss"]),
                  risk_pct=body.risk_pct, entry=body.entry, exit_price=body.exit_price,
                  cost=body.cost, lot=body.lot)
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1:
            raise RuntimeError("unsupported sizing API")
        try:
            requested = getattr(body, "planned_quantity", None)
            if prior or requested is not None:
                result = core.allocate_long(**inputs, requested=requested, prior=list(prior))
            else:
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
