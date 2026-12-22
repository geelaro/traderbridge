import pytest


def test_evidence_notices_keep_distinct_ids_and_first_issue_versions():
    core = pytest.importorskip("pios_core")
    first = ("a", "asset", "feed", 1, "missing", "high")
    second = (*first[:3], 2, "missing", "low")
    other = ("b", *first[1:])
    assert core.evidence_notices([second, other, first, first]) == [
        (0, [("low", 0), ("missing", 2)]), (1, [("missing", 1)])]
    assert core.evidence_notices([]) == []
    with pytest.raises(ValueError, match="冲突"):
        core.evidence_notices([first, (*first[:-1], "low")])
    with pytest.raises(ValueError, match="研究对象"):
        core.evidence_notices([first, ("a", "other", *second[2:])])
