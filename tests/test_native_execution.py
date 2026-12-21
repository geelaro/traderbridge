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
