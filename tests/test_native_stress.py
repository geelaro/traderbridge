"""Independent golden inputs for the native scenario comparison."""
import pytest


def test_stress_replay():
    core = pytest.importorskip("pios_core")
    inputs = dict(net="10000", cash="4000", adjustable=["700", "300"], target="10", manual="800",
                  shocks=[("1400", "30", True), ("6000", "10", True), ("0", "5", False),
                          ("1400", "20", True), ("6000", "2", True)])
    current, suggested, chosen = core.stress_balance(**inputs)
    assert current["losses"]["stock"] == dict(base="1400.000000", loss="420.000000", pct="4.2000")
    assert suggested["gap"] == "0.000000" and suggested["cash"] == "4400.000000"
    assert chosen["cash"] == "4200.000000" and chosen["losses"]["stock"]["loss"] == "360.000000"
    for invalid in (dict(net="0"), dict(target="100.1"), dict(manual="5000.01"), dict(adjustable=["1500"])):
        with pytest.raises(ValueError):
            core.stress_balance(**(inputs | invalid))
