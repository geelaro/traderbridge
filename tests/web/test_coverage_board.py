"""R10A. Point-in-time release phases and industry evidence, no data downloads."""
from datetime import datetime

import pytest

from api.services import evidence
from .test_briefings import DAY, READER, client
from .test_research_evidence import FACT, URL, propose

BOARD = "/api/v1/research/coverage"


def at(hour):
    return f"{DAY}T{hour}:00+08:00"


def macro(phase, when, statement, edition=1):
    return dict(FACT, asset_id="macro:us", statement=statement,
                category="consensus" if phase == "consensus" else "fact",
                event_at=at(when), published_at=at(when), acquired_at=at(when),
                observation=dict(kind="macro", phase=phase, event_key="测试非农 · 12月",
                                 release_at=at("09:00"), edition=edition))


def save(c, item, **args):
    r = c.post(URL+"/confirm", json=propose(c, item, **args))
    assert r.status_code == 200, r.text
    return r.json()


def test_macro_cutoff_and_conflicts(client, monkeypatch):
    c = client
    now = at("08:40")
    monkeypatch.setattr(evidence, "_now", lambda: datetime.fromisoformat(now))
    forecast = macro("consensus", "08:30", "预期 10 万人")
    first = propose(c, forecast)
    save(c, forecast)
    assert c.post(URL+"/confirm", json=first).status_code == 409
    assert c.post(URL+"/preview", json=dict(item=forecast)).status_code == 409
    now = at("14:30")
    save(c, macro("revision", "14:00", "修订 14 万人", 2))
    save(c, macro("reaction", "09:10", "测试 SPY 发布后 10 分钟 +1%"))
    save(c, macro("revision", "13:00", "修订 13 万人"))
    save(c, macro("initial", "09:00", "初值 12 万人"))
    def calendar(minute):
        r = c.get(BOARD, params=dict(day=DAY, minute=minute), auth=READER)
        assert r.status_code == 200 and "no-store" in r.headers["Cache-Control"]
        assert not r.json()["can_edit"]
        return r.json()["calendar"]
    assert calendar("08:39") == []
    early = calendar("14:29")[0]
    assert early["consensus"][0]["statement"] == "预期 10 万人" and not early["initial"]
    event, = calendar("14:30")
    assert [r["observation"]["edition"] for r in event["revision"]] == [1, 2]
    assert event["initial"][0]["statement"] == "初值 12 万人"
    assert event["reaction"][0]["statement"].startswith("测试 SPY")
    assert c.get(BOARD, params=dict(day=DAY, minute="24:00")).status_code == 422


@pytest.mark.parametrize("phase,when", [("consensus", "09:00"), ("initial", "10:00"),
                                        ("revision", "09:00"), ("reaction", "08:59")])
def test_phase_time_guard(client, phase, when):
    item = macro(phase, when, "测试")
    assert client.post(URL+"/preview", json={"item": item}).status_code == 422
    assert not client.path.exists()


def test_sector_traceability(client, monkeypatch):
    now = at("10:00")
    monkeypatch.setattr(evidence, "_now", lambda: datetime.fromisoformat(now))
    for sector, driver in zip(("AI", "设备", "DRAM", "NAND", "HDD"), ("供需", "资本开支", "库存", "价格", "技术")):
        item = dict(FACT, statement=sector+" 测试资料", observation=dict(
            kind="industry", event_key="测试月报", sector=sector, driver=driver, direction="上升"))
        ref = save(client, item)
    now = at("11:00")
    correction = dict(item, reason="来源更正", observation=dict(item["observation"], direction="下降"))
    save(client, correction, id=ref["id"], previous=1)
    assert client.post(URL+"/preview", json=dict(item=dict(correction, source="其他"),
                                                id=ref["id"], previous=2)).status_code == 409
    def sectors(minute):
        return client.get(BOARD, params=dict(day=DAY, minute=minute)).json()["sectors"]
    assert sectors("10:59")["HDD"][0]["observation"]["direction"] == "上升"
    latest = sectors("11:00")
    assert all(len(rows) == 1 for rows in latest.values())
    assert latest["HDD"][0]["version"] == 2
    assert latest["HDD"][0]["observation"]["direction"] == "下降"
