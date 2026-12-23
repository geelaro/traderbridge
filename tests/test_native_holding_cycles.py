"""Independent decimal checks for the PyO3 manual-cycle contract."""
from decimal import Decimal as D, ROUND_HALF_UP
from random import Random

import pytest

core = pytest.importorskip("pios_core")


def money(value):
    rounded = value.quantize(D(".01"), rounding=ROUND_HALF_UP)
    return str(rounded.copy_abs() if rounded == 0 else rounded)


def test_partial_sales_match_decimal_reference_at_every_prefix():
    rng = Random(20260204)
    rows = []
    held = basis = fees = net = D(0)
    for i in range(1, 201):
        buy = i < 200 and (not held or i == 199 or rng.randrange(2))
        lots = rng.randint(1, 500) if buy else rng.randint(1, int(held*100))
        qty = D(lots)/100 if i < 200 else held
        price = D(rng.randint(1, 1000000))/1000
        fee = D(rng.randint(0, 9999))/10000
        rows.append((i, "KO", 1, "buy" if buy else "sell", str(qty), str(price), str(fee)))
        fees += fee
        if buy:
            basis += price * qty
            net += price * qty
            held += qty
        else:
            basis -= (basis*qty/held).quantize(D("1e-12"), rounding=ROUND_HALF_UP)
            net -= price * qty
            held -= qty
        report, = core.holding_cycles(rows, {"KO": "98.125"})
        value = held * D("98.125")
        assert report["basis"] == money(basis)
        assert report["realized"] == money(basis-net)
        assert report["fees"] == money(fees)
        assert report["floating"] == money(value-basis)
        assert report["cumulative"] == money(value-net-fees)
        assert report["breakeven"] == (money((net+fees)/held) if held else None)
        assert report["adjusted"] == (money(net/held) if held else None)
    assert report["closed"] and report["basis"] == "0.00"


def test_fractional_positions_negative_cost_and_overflow():
    entries = [(1, "A", 1, "opening", "0.2", "1", "0"),
               (2, "A", 2, "sell", "0.1", "3", "0.005")]
    mark, = core.holding_cycles(entries, {"A": "1"})
    assert (mark["adjusted"], mark["breakeven"]) == ("-1.00", "-0.95")
    assert mark["fees"] == "0.01" and mark["cumulative"] == "0.20"
    with pytest.raises(ValueError):
        core.holding_cycles(entries, {"A": "0"})
    with pytest.raises(ValueError):
        core.holding_cycles([(1, "A", 1, "buy", "9999999999999999", "9999999999999999", "0")], {})


def test_summary_sums_unrounded_cycles_and_rejects_mixed_symbols():
    rows = [(1, "KO", 1, "buy", "1", "1", "0.004"),
            (2, "KO", 1, "sell", "1", "2", "0"),
            (3, "KO", 2, "buy", "1", "1", "0.004")]
    report = core.holding_summary(rows, {"KO": "2"})
    assert report["combined"]["fees"] == "0.01"
    assert report["combined"]["cumulative"] == "1.99"
    assert report["current"]["cumulative"] == report["historical"]["cumulative"] == "1.00"
    with pytest.raises(ValueError):
        core.holding_summary(rows + [(4, "OTHER", 2, "buy", "1", "1", "0")], {})
