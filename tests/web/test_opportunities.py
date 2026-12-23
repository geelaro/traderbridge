from datetime import datetime
from decimal import Decimal


from api.services import opportunities
from .test_briefings import client, READER

URL = "/api/v1/research/opportunities"
DAY = "2026-01-05"
ITEM = dict(asset_id="research:alphabet-a", horizon="medium", previous=0,
            as_of=DAY, due="2026-07-05", thesis="需求增长", uncertainty="成本波动")


def case(target, probability):
    return dict(target=target, probability_pct=probability, assumption="需求假设", basis="样本频率")


MODEL = dict(current="100", source="收盘价", dividend="2", fees="0.5",
             bear=case(80, 20), base=case(110, 50), bull=case(140, 30))


def test_preview_history_and_permissions(client, monkeypatch):
    now = "2026-01-05T15:00:00+08:00"
    monkeypatch.setattr(opportunities, "_now", lambda: datetime.fromisoformat(now))
    c = client
    proposal = dict(ITEM, estimate=MODEL)
    assert c.post(URL+"/preview", json=proposal, auth=READER).status_code == 403
    assert c.post(URL+"/preview", json=proposal, headers={"Origin": ""}).status_code == 403
    assert not c.get(URL, params=dict(day=DAY), auth=READER).json()["can_edit"]
    first, stale = [c.post(URL+"/preview", json=proposal).json() for _ in range(2)]
    assert not c.path.exists()
    assert Decimal(first["result"]["weighted"]) == 113
    assert Decimal(first["result"]["price_pct"]) == 13
    assert Decimal(first["result"]["net_pct"]) == Decimal("14.5")

    def save(p):
        return c.post(URL+"/confirm", json=dict(token=p["token"]))

    assert save(first).json()["version"] == 1
    assert save(first).status_code == save(stale).status_code == 409
    now = "2026-01-06T09:00:00+08:00"
    for horizon in ("short", "medium", "core"):
        item = dict(ITEM, horizon=horizon, previous=int(horizon == "medium"))
        preview = c.post(URL+"/preview", json=item).json()
        assert preview["result"] is None
        assert save(preview).json()["version"] == item["previous"] + 1
    old = c.get(URL, params=dict(day=DAY))
    assert "no-store" in old.headers["Cache-Control"]
    assert not old.json()["can_edit"] and len(old.json()["rows"]) == 1
    assert old.json()["rows"][0]["result"] == first["result"]
    assert len(c.get(URL, params=dict(day="2026-01-06")).json()["rows"]) == 4


def test_validation_and_missing_costs(client, monkeypatch):
    monkeypatch.setattr(opportunities, "_now", lambda: datetime.fromisoformat("2026-01-05T12:00:00+08:00"))
    for change in [dict(current=0), dict(bear=case(80, "19.9999")), dict(base=case(200, 50)),
                   dict(fees=-1), dict(bull=case(140, 101)), dict(base=dict(MODEL["base"], basis=" ")),
                   dict(bear=dict(MODEL["bear"], due=DAY))]:
        assert client.post(URL+"/preview", json=dict(ITEM, estimate=dict(MODEL, **change))).status_code == 422
    for change in [dict(due=DAY), dict(asset_id="unknown"), dict(as_of="2026-01-06")]:
        assert client.post(URL+"/preview", json=dict(ITEM, **change)).status_code == 422
    model = dict(MODEL, fees=None, bear=case(80, "33.3333"),
                 base=case(110, "33.3334"), bull=case(140, "33.3333"))
    out = client.post(URL+"/preview", json=dict(ITEM, estimate=model)).json()["result"]
    assert Decimal(out["weighted"]) == 110 and out["net_pct"] is None


def test_latest_query_filters_by_pair_and_cutoff_before_limit(tmp_path):
    from data.opportunities import append, history

    path = tmp_path / "research.db"
    pair = (ITEM["asset_id"], ITEM["horizon"])
    for i, stamp in enumerate(["2026-01-01", "2026-01-01", "2026-01-02"]):
        append(path, dict(item=dict(ITEM, previous=i)), lambda: stamp)
    append(path, dict(item=dict(ITEM, horizon="short")), lambda: "2026-01-03")
    assert history(path, "2025-12-31", latest_for=pair) == []
    assert history(path, "2026-01-01", latest_for=pair) == history(path, "2026-01-01")[:1]
    assert history(path, "2026-01-03", latest_for=pair)[0]["version"] == 3
    assert len(history(path, "2026-01-03")) == 4


def test_focus_visibility_and_latest_revisions(client, monkeypatch):
    from data import opportunities as store, research_evidence

    url = "/api/v1/research/focus"
    now = "2026-01-05T15:00:00.000000+08:00"
    later = "2026-01-06T15:00:00.000000+08:00"
    monkeypatch.setattr(opportunities, "_now", lambda: datetime.fromisoformat(now))
    assert client.get(url, auth=None).status_code == 401
    assert client.get(url).json() == {"day": DAY, "rows": []}
    assert not client.path.exists()
    claim = dict(asset_id=ITEM["asset_id"], category="fact", reliability="high",
                 status="current", published_at=now, acquired_at=now, statement="private")
    for key in ("a", "b"):
        research_evidence.append(client.path, key, 0, claim, lambda: now)
    research_evidence.append(client.path, "c", 0, dict(claim, category="judgment"), lambda: now)
    research_evidence.append(client.path, "c", 1, dict(claim, category="judgment", status="missing"), lambda: now)
    research_evidence.append(client.path, "d", 0, dict(claim, category="consensus", reliability="unverified"), lambda: now)
    research_evidence.append(client.path, "e", 0, dict(claim, category="inference"), lambda: later)
    research_evidence.append(client.path, "f", 0, dict(claim, asset_id="macro:us"), lambda: now)
    row = dict(asset_id=ITEM["asset_id"], symbol="GOOGL", categories=["fact"], evidence_count=4, due={})
    assert client.get(url).json()["rows"] == [row]
    store.append(client.path, dict(item=ITEM), lambda: now)
    store.append(client.path, dict(item=dict(ITEM, previous=1, due="2026-08-01")), lambda: now)
    store.append(client.path, dict(item=dict(ITEM, previous=2)), lambda: later)
    store.append(client.path, dict(item=dict(ITEM, horizon="short")), lambda: now)
    row["due"] = {"medium": "2026-08-01", "short": ITEM["due"]}
    assert client.get(url, auth=READER).json() == dict(day=DAY, rows=[row])
