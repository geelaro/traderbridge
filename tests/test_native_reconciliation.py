"""One USD synthetic account. Reference IDs are scoped by the caller."""
import pytest


def test_incremental_replay_and_conflicts():
    core = pytest.importorskip("pios_core")
    a = ("fill-1", 1, "GOOGL", 101, "buy", "2", "100", "0.1")
    b = ("fill-2", 1, "GOOGL", 102, "sell", "1.5", "110", "0.1")
    args = dict(opening=[("GOOGL", "1")], snapshot=[("GOOGL", "1.5")], history=[a], since=100, as_of=102)
    assert core.reconcile_fills(**args, batch=[b, b, (*a[:5], "2.0", "100.00", "0.10")]) == ([0], 2, [])
    assert core.reconcile_fills(**args, batch=[b, (a[0], 2, *a[2:5], "3", *a[6:])]) == (
        [0, 1], 0, [("GOOGL", "2.500000", "1.500000")])
    for invalid in [(*a[:-1], "0.2"), (a[0], 3, *a[2:]), (*b[:3], 103, *b[4:]),
                    (*b[:4], "cancel", *b[5:]), (*b[:5], "-1", *b[6:])]:
        with pytest.raises(ValueError):
            core.reconcile_fills(**args, batch=[invalid])
