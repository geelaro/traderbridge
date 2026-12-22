import json
from copy import deepcopy

import pytest

from api.services.briefing_assistant import assist


@pytest.fixture
def report():
    row = dict(id="local-id", version=2, asset_id="research:test", source="private source",
               category="fact", status="current", reliability="high", statement="本季收入增加",
               published_at="t1", acquired_at="t2", recorded_at="t3", rationale="private notes")
    return dict(mode="manual", cutoff="t4", evidence=[row], edition={"content": "private report"},
                review={"outcome": "unchanged"}, alerts={"notices": []})


def finding():
    return dict(kind="observation", note="需核实增幅", uncertainty="未提供具体数值",
                citations=[dict(ref=1, version=2, quote="收入增加")])


def test_provenance_is_local_and_manual_report_is_unchanged(report):
    report["evidence"].append(dict(report["evidence"][0], id="other", statement="收入下降"))
    before = deepcopy(report)

    def generate(context, schema):
        assert "private" not in context and "local-id" not in context
        assert json.loads(context)["evidence"][1]["ref"] == 2
        assert not schema["additionalProperties"]
        item = finding()
        item["kind"] = "conflict"
        item["citations"].append(dict(ref=2, version=2, quote="收入下降"))
        return json.dumps(dict(findings=[item]))

    result = assist(report, generate)
    assert report == before and result["mode"] == "assisted"
    links = result["assistance"]["findings"][0]["citations"]
    assert [r["id"] for r in links] == ["local-id", "other"]
    assert links[0]["source"] == "private source" and links[0]["recorded_at"] == "t3"
    assert result["review"] == report["review"] and result["alerts"] == report["alerts"]


@pytest.mark.parametrize("change", [
    {"ref": 2}, {"ref": 0}, {"version": 1}, {"version": True},
    {"quote": "虚构"}, {"quote": ""}, {"id": "other"},
])
def test_single_invalid_citation_discards_entire_draft(report, change):
    bad = finding()
    bad["citations"][0].update(change)
    result = assist(report, lambda *_: json.dumps(dict(findings=[finding(), bad])))
    assert result == dict(report, assistance=dict(status="fallback", reason="invalid_response"))


@pytest.mark.parametrize("bad", [
    "not JSON", '{"findings":[],"findings":[]}', json.dumps(dict(findings=[dict(finding(), approved=True)])),
    json.dumps(dict(findings=[dict(finding(), kind="conflict")])),
    json.dumps(dict(findings=[dict(finding(), uncertainty=" ")])),
    json.dumps(dict(findings=[dict(finding(), citations=finding()["citations"]*2)])),
])
def test_no_unverified_output(report, bad):
    assert assist(report, lambda *_: bad)["assistance"]["reason"] == "invalid_response"


def test_manual_fallback(report):
    def timeout(*_):
        raise TimeoutError("private error")

    assert assist(report, timeout)["assistance"] == dict(status="fallback", reason="timeout")
    report["evidence"][0]["statement"] = "大" * 20000
    assert assist(report, None)["assistance"]["reason"] == "context_too_large"
    report["evidence"].clear()
    assert assist(report, None)["assistance"]["reason"] == "no_evidence"
