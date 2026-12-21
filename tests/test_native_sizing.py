"""Compare the installed wheel with an independent Decimal oracle."""
from decimal import Decimal
from random import Random

import pytest


def test_long_sizing_matches_decimal():
    core = pytest.importorskip("pios_core")
    assert core.API_VERSION == 1
    rng = Random(17)
    for _ in range(1000):
        cents = rng.randint(2, 100000)
        price = Decimal(cents) / 100
        stop = price - Decimal(rng.randint(1, cents-1)) / 100
        lot = rng.choice([1, 10, 100])
        cost = Decimal(rng.randint(0, 100)) / 100
        rate = Decimal(rng.randint(1, 20000)) / 10000
        amount = rng.randint(1, 100000)
        loss = rng.randint(1, 1000)
        budget = min(loss, Decimal(100000) * rate / 100)
        cash = price + cost
        risk = cash - stop
        qty = int(min(amount // (cash * lot), budget // (risk * lot))) * lot
        inputs = dict(capital="100000", amount=str(amount), loss=str(loss), entry=str(price),
                      exit_price=str(stop), risk_pct=str(rate), lot=lot, cost=str(cost))
        if not qty:
            with pytest.raises(ValueError, match="不足一手"):
                core.size_long(**inputs)
            continue
        assert core.size_long(**inputs) == dict(
            quantity=qty, cash_required=f"{cash * qty:.6f}",
            planned_loss=f"{risk * qty:.6f}", risk_budget=f"{Decimal(budget):.6f}")
