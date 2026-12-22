"""Golden examples for pios_core 0.3.0, no order or account IO."""
import pytest


def replay(*receipts):
    core = pytest.importorskip("pios_core")
    return core.replay_long_order(quantity=5, lower="19.5", entry="20", cost="0.10",
                                  receipts=list(receipts))


FILL = ("f1", "fill", 2, "19.5", "0.12")
CANCEL = ("c1", "cancel", None, None, None)


def test_simulated_partial_cancellation():
    assert replay()["status"] == "open"
    assert replay(FILL)["status"] == "partial"
    assert replay(FILL, CANCEL, CANCEL, FILL) == dict(
        status="cancelled", filled=2, cancelled=3, remaining=0, unique_events=2,
        gross="39.000000", fees="0.120000", spent="39.120000", reserved="0.000000",
        released="60.300000", over_budget=False, outside_band=[])


def test_simulated_fill_deviation():
    report = replay(FILL, ("f2", "fill", 3, "21", "0.001"))
    assert report["status"] == "filled"
    assert report["spent"] == "102.121000"
    assert report["outside_band"] == ["f2"] and report["over_budget"]


@pytest.mark.parametrize("receipt", [
    ("f1", "fill", 1, "19.5", "0.12"),
    ("f2", "fill", None, None, None),
    ("f2", "fill", 4, "20", "0"),
    ("f2", "fill", 3, "20", "0.0000001"),
    ("c1", "cancel", 1, None, None),
    ("c1", "unknown", None, None, None),
])
def test_simulated_conflict_is_rejected(receipt):
    with pytest.raises(ValueError):
        replay(FILL, receipt)


def test_shared_limits_and_reduction_delta():
    core = pytest.importorskip("pios_core")
    args = dict(capital="1000", amount="100", loss="10", risk_pct="1", entry="20",
                exit_price="18", cost="0", lot=1, prior=[("20", "18", "0", 1, 1, "20")])
    assert core.allocate_long(**args, requested=3)["cash_required"] == "60.000000"
    with pytest.raises(ValueError):
        core.allocate_long(**args, requested=4)
    assert core.execution_delta("20", "0", 2, "41", "1", [(1, "22", "0.5")]) == dict(
        held=1, proceeds="22.000000", sell_fees="0.500000", price_delta="1.000000", fee_delta="1.500000")
