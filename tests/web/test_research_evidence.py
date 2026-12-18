from datetime import datetime

from api.services import evidence
from .test_briefings import DAY, MORNING, READER, client, confirm, preview

URL = "/api/v1/research/evidence"
FACT = dict(asset_id="research:alphabet-a", category="fact", statement="原始记录", source="测试资料",
            event_at="2026-01-04T23:30:00Z", published_at="2026-01-05T00:00:00Z",
            acquired_at="2026-01-05T08:02:00+08:00", status="historical", reliability="high",
            rationale="原始文件", bull="多头", bear="反证", bias="锚定", assumption="前提",
            invalidation="证伪", review_day="2026-02-01")


def propose(c, item, **extra):
    r = c.post(URL+"/preview", json=dict(item=item, **extra))
    assert r.status_code == 200, r.text
    return {"token": r.json()["token"]}


def test_cutoff_precedes_version_selection(client, monkeypatch):
    c = client
    now = "2026-01-05T09:00:02+08:00"
    monkeypatch.setattr(evidence, "_now", lambda: datetime.fromisoformat(now))

    def board(**params):
        r = c.get(URL, params=dict(day=DAY, **params))
        assert r.status_code == 200 and "no-store" in r.headers["Cache-Control"]
        return r.json()

    assert board()["can_edit"]
    token = propose(c, FACT)
    assert not c.path.exists()
    first = c.post(URL+"/confirm", json=token).json()
    assert first["version"] == 1
    assert c.post(URL+"/confirm", json=token).status_code == 409
    assert not board(minute="08:59")["rows"]
    assert board(minute="09:00")["rows"][0]["event_at"].startswith("2026-01-05T07:30")
    now = "2026-01-05T14:02:00+08:00"
    change = dict(FACT, category="inference", statement="新版推论", reason="纠正分类")
    args = dict(id=first["id"], previous=1)
    a, b = [propose(c, change, **args) for _ in range(2)]
    assert c.post(URL+"/confirm", json=a).json()["version"] == 2
    assert c.post(URL+"/confirm", json=b).status_code == 409
    old = board(minute="14:01")
    assert not old["can_edit"] and old["rows"][0]["category"] == "fact"
    assert "新版推论" not in str(board(minute="14:01", record_id=first["id"]))
    assert board()["rows"][0]["category"] == "inference"
    versions = board(record_id=first["id"])["rows"]
    assert [r["version"] for r in versions] == [2, 1]
    assert versions[1]["bear"] == "反证" and versions[0]["reason"] == "纠正分类"
    assert c.post(URL+"/preview", json=dict(item=change, **args)).status_code == 409
    assert c.post(URL+"/preview", json=dict(item=dict(change, asset_id="research:amazon"),
                                           id=first["id"], previous=2)).status_code == 409


def test_categories_and_briefing_reference(client):
    c = client
    ref = dict(day=DAY, slot="08:00", version=1)
    item = dict(FACT, briefing=ref)
    assert c.post(URL+"/preview", json=dict(item=item)).status_code == 422
    confirm(c, preview(c, MORNING))
    for category in ("fact", "consensus", "inference", "judgment"):
        token = propose(c, dict(item, category=category))
        assert c.post(URL+"/confirm", json=token).status_code == 200
    confirm(c, preview(c, dict(MORNING, content="修订")))
    r = c.get(URL, params=dict(day="2099-01-01"), auth=READER).json()
    assert not r["can_edit"] and len(r["rows"]) == 4
    assert all(row["briefing"] == ref for row in r["rows"])
    assert len({row["category"] for row in r["rows"]}) == 4


def test_invalid_evidence_and_access(client):
    c = client
    assert c.get(URL, params=dict(day=DAY, minute="24:01")).status_code == 422
    assert c.post(URL+"/preview", json={"item": FACT}, auth=READER).status_code == 403
    assert c.post(URL+"/preview", json={"item": FACT}, headers={"Origin":"https://other.invalid"}).status_code == 403
    for change in (dict(category="rumour"), dict(asset_id="indicator:510300"), dict(statement=" "),
                   dict(reliability="buy"), dict(published_at="2026-01-05T11:00:00+08:00"),
                   dict(acquired_at="2099-01-01T00:00:00Z"), dict(acquired_at="2026-01-05T12:00:00"),
                   dict(recorded_at="2025-01-01T00:00:00Z")):
        assert c.post(URL+"/preview", json=dict(item=dict(FACT, **change))).status_code == 422
    assert not c.path.exists()
