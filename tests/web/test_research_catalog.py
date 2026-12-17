from copy import deepcopy
from dataclasses import replace
from datetime import timedelta

from fastapi.testclient import TestClient

from api.main import app, get_config
from data.research_catalog import FUNDS, REVIEW, research_catalog


URL = "/api/v1/research/catalog"


def test_directory_read_only_and_coverage():
    config = {"watchlist": [{"symbol": "euv", "name": "unverified alias"},
                            {"symbol": "GOOGL"}, {"symbol": "510300"}, {"symbol": "DRAM"}]}
    original = deepcopy(config)
    app.dependency_overrides[get_config] = lambda: config
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.get(URL, params={"date": REVIEW})
        assert response.status_code == 200, response.text
        rows = response.json()["rows"]
        assert [r["symbol"] for r in rows if r["group"] == "fixed"] == [
            "AMZN", "EUV", "NVDA", "INTC", "GOOGL", "SPCX"]
        assert [r["symbol"] for r in rows if r["group"] == "tracking"] == ["MU", "SNDK"]
        assert [r["symbol"] for r in rows if r["group"] == "benchmark"] == ["SPY", "QQQ", "VGT", "SMH"]
        assert [r["symbol"] for r in rows if r["listed"]] == ["EUV", "GOOGL"]
        assert len({r["asset_id"] for r in rows}) == len(rows) == 12
        funds = [r for r in rows if r["kind"] == "etf"]
        assert {r["symbol"]: r["cusip"] for r in funds} == {
            "EUV": "218946663", "SPY": "78462F103", "QQQ": "46090E103",
            "VGT": "92204A702", "SMH": "92189F676"}
        assert all(r["status"] == "verified" and r["name"] and r["exchange"]
                   and r["url"].startswith("https://") and r["source"] for r in funds)
        assert funds[0]["name"].startswith("Corgi ")
        assert client.get(URL, params={"date": "bad"}).status_code == 422
        assert client.post(URL, json={}).status_code in (403, 405)
    assert config == original


def test_identity_dates_incomplete_and_conflicting_evidence():
    euv, spy = FUNDS[:2]

    def check(day, funds, status):
        row = research_catalog({}, day, funds)["rows"][1]
        assert row["status"] == status
        assert not row["listed"]
        if status != "verified":
            assert not row.get("cusip") and not row.get("name")
        assert not {"eligible", "canonical", "trade_symbol"} & row.keys()

    check(REVIEW - timedelta(days=1), FUNDS, "pending")
    check(euv.until, FUNDS, "verified")
    check(euv.until + timedelta(days=1), FUNDS, "expired")
    check(REVIEW, (), "pending")
    check(REVIEW, [euv, euv], "conflict")
    check(REVIEW, [euv, replace(spy, cusip=euv.cusip)], "conflict")
    check(REVIEW, [replace(euv, key=spy.key)], "conflict")
    for change in (dict(cusip="218946661"), dict(url=""), dict(exchange=""), dict(name="")):
        check(REVIEW, [replace(euv, **change)], "pending")
