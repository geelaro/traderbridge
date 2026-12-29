"""Independent golden cases for ETF replacement, with no ledger or data provider."""
from decimal import Decimal

import pytest


def test_cross_fund_exposure():
    core = pytest.importorskip("pios_core")
    positions = [("X", "1000"), ("A", "3000"), ("B", "2000")]
    funds = {"A": [("X", "10"), ("Z", "90")], "B": [("X", "5")]}
    tags = {"X": [["chips"], ["US"], ["USD"], ["compute"], ["growth", "tech"]]}
    def run():
        return core.look_through(net="10000", positions=positions, funds=funds, tags=tags)
    result = run()
    positions.reverse()
    funds["A"].reverse()
    assert run() == result
    assert result["coverage_pct"] == "62.0000"
    assert result["unknown"] == "1900.000000"
    for dim, name in zip(("symbol", "industry", "region", "currency", "ai", "factor"),
                         ("X", "chips", "US", "USD", "compute", "growth")):
        rows = result["groups"][dim]
        assert next(row for row in rows if row["label"] == name) == dict(
            label=name, direct="1000.000000", indirect="400.000000", total="1400.000000", pct="14.0000")
        if dim != "factor":
            assert sum(Decimal(row["total"]) for row in rows) == 6000


def test_common_shock_counts_direct_and_two_funds_once():
    core = pytest.importorskip("pios_core")
    result = core.look_through(net="10000", positions=[("X", "1000"), ("A", "3000"), ("B", "2000")],
                               funds={"A": [("X", "10")], "B": [("X", "5")]},
                               tags={"X": [[], [], [], [], ["growth", "tech"]]}, drop_pct="10")
    rows = result["groups"]["factor"]
    assert [(r["label"], r.get("loss"), r.get("loss_pct")) for r in rows] == [
        (None, None, None), ("growth", "140.000000", "1.4000"), ("tech", "140.000000", "1.4000")]


def test_micro_units_and_missing_net():
    core = pytest.importorskip("pios_core")
    def run(amount):
        return core.look_through(net=None, positions=[("A", amount)], tags={},
                                 funds={"A": [("Y", "66.6667"), ("X", "33.3333")]})
    result = run("0.000001")
    assert result["unknown"] == "0.000000"
    assert result["groups"]["symbol"][-1]["total"] == "0.000001"
    assert all(row["pct"] is None for row in result["groups"]["symbol"])
    for value in ("-1", "1e5", "0.0000001", "NaN"):
        with pytest.raises(ValueError):
            run(value)
