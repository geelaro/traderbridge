"""Independent, hand-computed flow and price series."""
import pytest


def test_returns():
    core = pytest.importorskip("pios_core")
    r = core.portfolio_returns([(0, "100", "0", "80"), (365, "160", "50", None),
                                (730, "124", "-20", "88")])
    assert r["profit"] == "-6.000000" and r["net_flow"] == "30.000000"
    assert r["twr"] == pytest.approx(1.1 * 0.9 - 1)
    assert r["drawdown"] == pytest.approx(-.1)
    assert r["benchmark"] == pytest.approx(.1) and r["curve"][1][2] is None
    assert r["excess"] == pytest.approx(-.11)
    assert r["volatility"] == pytest.approx(.02**.5)
    assert r["sharpe"] == pytest.approx(0)
    growth = r["annual_mwr"] + 1
    assert 100 * growth**2 + 50 * growth - 20 == pytest.approx(124)


def test_missing_nav_and_invalid_money():
    core = pytest.importorskip("pios_core")
    rows = [(0, "100", "0", None), (365, None, "50", None), (730, "176", "0", None)]
    r = core.portfolio_returns(rows)
    assert r["annual_mwr"] == pytest.approx(.1) and r["profit"] == "26.000000"
    assert all(r[k] is None for k in ("twr", "benchmark", "excess", "drawdown", "volatility", "sharpe"))
    with pytest.raises(ValueError):
        core.portfolio_returns([rows[0], (3, "1.0000001", "0", None)])


def test_attribution_residual_and_turnover():
    core = pytest.importorskip("pios_core")
    assert core.sum_amounts(["0.000001", "90000000000000000000", "-90000000000000000000"]) == "0.000001"
    result = core.return_attribution("11", ["6", "2"], ["0.4", "0.1"], ["10", "-2", "0"],
                                     ["20", "30"], ["100", "150"])
    assert result == dict(sales=3, wins=1, losses=1, avg_win="10.000000", avg_loss="-2.000000",
                          expectancy="2.666667", costs="0.500000", turnover=.2, residual="3.000000")


def test_scenario_calibration():
    core = pytest.importorskip("pios_core")
    assert core.scenario_calibration([]) == []
    bear, base, bull = core.scenario_calibration([(["20", "50", "30"], 1)])
    assert base == pytest.approx((.5, 1, .206549314, 1))
    assert bear[:2] == (.2, 0) and bull[:2] == (.3, 0)
    with pytest.raises(ValueError):
        core.scenario_calibration([(["21", "50", "30"], 2)])
