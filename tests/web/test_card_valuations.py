from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.main import app, get_provider, get_cache, get_config
from api.schemas.holdings import Entry, Undo
from api.services import reviews
from data import holdings
from data.cache import CacheManager
from .support import _client, _Provider, _config


def add(cache, symbol, day, kind="buy"):
    with holdings.ledger(cache.db_path, writing=True) as db:
        holdings.record(db, Entry(symbol=symbol, day=day, kind=kind, quantity=2, price=100,
                                  revision=holdings.revision(holdings.entries(db))))


def test_card_prices_are_bounded_and_missing_symbols_remain_visible(monkeypatch, tmp_path):
    class Clock(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 15)

    monkeypatch.setattr(reviews, "date", Clock)
    provider = _Provider()
    provider.frames["EUV"] = pd.DataFrame({"Close": [19]}, index=pd.to_datetime(["2026-12-14"]))
    provider.frames["GOOGL"] = pd.DataFrame(
        {"Close": [250, 0, 800]}, index=pd.to_datetime(["2026-12-11", "2026-12-14", "2026-12-15"])
    )
    cache = CacheManager(str(tmp_path / "review.db"))

    def config():
        return {"watchlist": [{"symbol": "GOOGL"}, {"symbol": "EUV"}]}

    with _client(provider, config=config, cache=cache) as client:
        url = "/api/v1/decision-cards/valuations?date="
        assert client.get(url + "2026-12-16").status_code == 422
        assert client.get(url + "2026-12-14").json()["items"] == []
        assert not provider.calls
        for symbol in ("GOOGL", "XYZ", "EUV"):
            add(cache, symbol, "2026-12-11")
        assert client.get(url + "2026-12-10").json()["items"] == []
        result = client.get(url + "2026-12-14").json()
        rows = {r["symbol"]: r for r in result["items"]}
        assert set(rows) == {"GOOGL", "XYZ", "EUV"}
        assert rows["XYZ"]["close"] is None
        assert rows["EUV"]["close"] == 19
        row = rows["GOOGL"]
        assert row["close"] == 250 and row["price_date"] == "2026-12-11"
        pe = 250 * 122.94 / (2353.1 - 1290.52 + 233.0488788299141)
        assert row["adjusted_pe"] == pytest.approx(pe)
        assert row["implied_growth_pct"] == pytest.approx(100 * (1.1 * (pe / 25)**0.2 - 1))
        assert client.get(url + "2026-12-15").json()["items"][0]["close"] == 800
        assert {c[0] for c in provider.calls} == {"GOOGL", "EUV"}
    cache.close()


def test_only_real_positions_with_dated_review_history(tmp_path):
    cache = CacheManager(str(tmp_path / "manual.db"))
    app.dependency_overrides[get_cache] = lambda: cache
    app.dependency_overrides[get_config] = _config
    app.dependency_overrides[get_provider] = _Provider
    url = "/api/v1/decision-cards"
    with TestClient(app, base_url="http://localhost:8000", headers={
        "Origin": "http://localhost:8000", "X-TraderBridge-Action": "confirm",
    }) as client:
        assert client.get(url).json()["items"] == []
        day = date.today()
        note = dict(day=str(day), symbol="AAPL", fields={"reason": "检查利润率"}, revision=0, previous_id=0)
        assert client.post(url, json=note).status_code == 409
        add(cache, "AAPL", str(day - timedelta(days=1)))
        note["revision"] = 1
        assert client.post(url, json=note, headers={"Origin": "https://other.invalid"}).status_code == 403
        assert client.post(url, json=dict(note, fields={"reason": "  "})).status_code == 422
        assert client.post(url, json=note).is_success
        assert client.post(url, json=note).status_code == 409
        assert client.post(url, json=dict(note, previous_id=1, fields={"reason": "下调预期"})).is_success
        add(cache, "AAPL", str(day), "sell")
        prior = client.get(url, params={"date": str(day - timedelta(days=1))}).json()
        assert prior["items"][0]["quantity"] == 2 and not prior["items"][0]["reviews"]
        response = client.get(url)
        assert "no-store" in response.headers["cache-control"]
        item, = response.json()["items"]
        assert item["quantity"] == 0
        assert [r["fields"]["reason"] for r in item["reviews"]] == ["下调预期", "检查利润率"]
        assert item["reviews"][0]["quantity"] == 2
        assert client.get(url + "/valuations").json()["items"] == []
        assert client.post(url, json=dict(note, previous_id=2)).status_code == 409
        assert client.get(url + "/html").status_code == 404
    cache.close()


def test_undone_opening_does_not_create_review_card(tmp_path):
    cache = CacheManager(str(tmp_path / "undo.db"))
    day = str(date.today())
    add(cache, "AAPL", day)
    with holdings.ledger(cache.db_path, writing=True) as db:
        holdings.record(db, Undo(kind="undo", entry_id=1, symbol="AAPL", revision=1))
    with _client(_Provider(), cache=cache) as client:
        assert client.get("/api/v1/decision-cards").json()["items"] == []
        assert client.get("/api/v1/decision-cards/valuations").json()["items"] == []
    cache.close()
