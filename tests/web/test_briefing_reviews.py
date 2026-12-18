import sqlite3
from contextlib import closing

from analysis.briefing_delta import CHECKS, FIELDS, compare, suggestions
from .test_briefings import DAY, MORNING, NOON, READER, URL, client, confirm, preview

API = URL + "/review"
AM = dict(day=DAY, slot="08:00", version=1)
PM = dict(AM, slot="14:00")


def load(c, ref, **params):
    response = c.get(API, params={**ref, **params})
    assert response.status_code == 200 and "no-store" in response.headers["Cache-Control"]
    return response.json()


def proposal(c, ref, outcome, reason="样本核对"):
    state = load(c, ref)
    changes = {k: "" for k in FIELDS} if outcome == "changed" else {}
    if changes:
        changes["增量证据"] = "新增披露"
    return dict(edition=ref, previous=state["previous"], morning_revision=state["morning_revision"],
                assessment=dict(checks=state["draft"], outcome=outcome, reason=reason, changes=changes))


def check(c, body):
    r = c.post(API+"/preview", json=body)
    assert r.status_code == 200, r.text
    return dict(token=r.json()["token"])


def save(c, body):
    r = c.post(API+"/confirm", json=check(c, body))
    assert r.status_code == 200, r.text
    return r.json()["revision"]


def test_line_deltas_and_explicit_tags():
    assert compare(None, "午间")["state"] == "missing_baseline"
    assert compare("A\r\n B ", "B\n\nA")["state"] == "same"
    assert compare("A\nA\nB", "B\nC\nA") == dict(state="different", added=["C"], removed=["A"])
    draft = suggestions("其他标的 趋势：上行\nSPCX 风险：获取失败 · 超时\nSPCX | 催化: 测试\nSPCX 确认：未覆盖")
    assert tuple(draft) == CHECKS and len(draft) == 7
    assert draft["趋势"]["status"] == draft["确认"]["status"] == "uncovered"
    assert draft["风险"]["status"] == "failed"
    assert draft["催化"] == dict(status="covered", note="测试")


def test_repeated_and_conflicting_tags_are_not_positive_evidence():
    for a, b, expected in [
        ("未覆盖", "未覆盖", "uncovered"),
        ("缺失", "暂无数据", "uncovered"),
        ("获取失败：超时", "获取失败：断开", "failed"),
        ("未覆盖", "获取失败", "uncovered"),
        ("测试", "未覆盖", "uncovered"),
        ("测试", "补充", "covered"),
    ]:
        for first, second in [(a, b), (b, a)]:
            row = suggestions(f"SPCX 风险：{first}\nSPCX 风险：{second}")["风险"]
            assert row == dict(status=expected, note=f"{first}\n{second}")


def test_frozen_review_and_conflicts(client):
    c = client
    assert c.get(API, params=AM).status_code == 404 and not c.path.exists()
    confirm(c, preview(c, dict(MORNING, content="SPCX 催化：样本\n原文")))
    assert save(c, proposal(c, AM, "morning")) == 1
    confirm(c, preview(c, dict(NOON, content="SPCX 风险：获取失败\n新增披露")))
    state = load(c, PM)
    assert state["morning_check"]["revision"] == 1
    assert state["delta"]["added"] == ["SPCX 风险：获取失败", "新增披露"]
    stale = check(c, proposal(c, PM, "changed"))
    assert save(c, proposal(c, AM, "morning", "修订检查")) == 2
    assert c.post(API+"/confirm", json=stale).status_code == 409
    body = proposal(c, PM, "changed")
    first, second = check(c, body), check(c, body)
    assert c.post(API+"/confirm", json=first).json()["revision"] == 1
    for token in (first, second):
        assert c.post(API+"/confirm", json=token).status_code == 409
    save(c, proposal(c, AM, "morning", "再次核对"))
    confirm(c, preview(c, dict(MORNING, content="新版晨报")))
    frozen = load(c, PM)
    assert frozen["baseline"] == 1 and frozen["morning_check"]["revision"] == 2
    assert frozen["morning_revision"] == 3
    assert save(c, proposal(c, PM, "unchanged")) == 2
    assert load(c, PM)["selected"]["assessment"]["changes"] == {}
    assert load(c, PM, revision=1)["selected"] == frozen["selected"]
    assert load(c, dict(AM, version=2))["previous"] == 0
    assert c.get(API, params=dict(PM, revision=3)).status_code == 404


def test_missing_baseline_and_equal_content(client):
    c = client
    confirm(c, preview(c, NOON))
    assert save(c, proposal(c, PM, "missing_baseline")) == 1
    confirm(c, preview(c, MORNING))
    assert load(c, PM)["delta"]["state"] == "missing_baseline"
    assert c.post(API+"/preview", json=proposal(c, PM, "changed")).status_code == 422
    confirm(c, preview(c, dict(NOON, content="原文\n晨报")))
    ref = dict(PM, version=2)
    assert load(c, ref)["delta"]["state"] == "same"
    assert c.post(API+"/preview", json=proposal(c, ref, "changed")).status_code == 422
    for state in ("uncovered", "failed", "unchanged"):
        save(c, proposal(c, ref, state))
        assert load(c, ref)["selected"]["assessment"]["outcome"] == state
    assert load(c, ref)["selected"]["assessment"]["changes"] == {}


def test_permissions_and_validation(client):
    c = client
    confirm(c, preview(c, MORNING))
    body = proposal(c, AM, "morning")
    token = check(c, body)
    assert c.post(API+"/confirm", json=token, auth=READER).status_code == 403
    assert c.post(API+"/preview", json=body, headers={"Origin":"https://other.invalid"}).status_code == 403
    assert c.get(API, params=AM, auth=READER).status_code == 200
    body["assessment"]["checks"]["风险"]["status"] = "failed"
    assert c.post(API+"/preview", json=body).status_code == 422
    del body["assessment"]["checks"]["风险"]
    assert c.post(API+"/preview", json=body).status_code == 422
    with closing(sqlite3.connect(c.path)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='briefing_reviews'").fetchone()
