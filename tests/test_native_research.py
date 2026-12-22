import pytest


def test_company_metrics():
    core = pytest.importorskip("pios_core")
    assert core.earnings_gap("-0.3", "-0.5") == "0.200000"
    assert core.pe_rank("25", ["10", "30"]) == "66.6667"
    assert core.event_returns(["100", "110", "200", "210"]) == ["10.0000", "5.0000", "5.0000"]
    with pytest.raises(ValueError):
        core.pe_rank("25", [])
    with pytest.raises(ValueError):
        core.event_returns(["20", "21", "0", "100"])
