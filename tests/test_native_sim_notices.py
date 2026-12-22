"""Contract and independent grouping oracle for archived simulation checks."""
from itertools import groupby, product

import pytest


def test_notice_transitions():
    core = pytest.importorskip("pios_core")
    states = [("waiting", None, "outside"), ("alert", None, "hit"),
              ("blocked", 409, "stop"), ("blocked", 409, "expired"), ("blocked", 503, "expired")]
    for sequence in product(states, repeat=5):
        rows = [(i*3+1, *state) for i, state in enumerate(sequence)]
        expected = []
        start = 0
        for state, group in groupby(sequence):
            end = start + len(list(group))
            if state[0] != "waiting":
                expected.append((start, end-1, end if end < len(rows) else None))
            start = end
        assert core.sim_notice_runs(rows) == expected
    with pytest.raises(ValueError, match="递增"):
        core.sim_notice_runs([rows[0], rows[0]])
