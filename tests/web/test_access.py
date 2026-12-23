import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.access import DashboardAccess
from api.main import create_app

OWNER = ("owner", "sample-owner-credential")
READER = ("reader", "sample-reader-credential")


@pytest.fixture
def secured(monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", OWNER[1])
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    with TestClient(create_app(), base_url="http://127.0.0.1:8000") as client:
        yield client


def test_credentials_required_before_validation(secured):
    assert secured.get("/api/v1/health").status_code == 200
    for path in ("/", "/api/v1/decision-cards", "/api/v1/decision-cards/cycles", "/api/v1/holdings", "/openapi.json"):
        denied = secured.get(path)
        assert denied.status_code == 401
        assert "Basic" in denied.headers["www-authenticate"]
        assert secured.get(path, auth=("owner", "wrong")).status_code == 401
    assert secured.get("/api/v1/holdings", auth=READER).status_code == 200
    assert secured.post("/api/v1/holdings/intraday", auth=READER, json={}).status_code == 403
    assert secured.post("/api/v1/holdings/correct", auth=READER, json={},
                        headers={"Origin": "http://127.0.0.1:8000",
                                 "X-TraderBridge-Action": "confirm"}).status_code == 403
    for route in ("holdings", "decision-cards", "risk-report/send",
                  "config/watchlist", "decision-summary/snapshot"):
        assert secured.post("/api/v1/" + route, json={}).status_code == 401
        assert secured.post("/api/v1/" + route, json={}, auth=READER).status_code == 403


def test_owner_still_needs_local_confirmation(secured, monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX", "1")
    url = "/api/v1/risk-report/send"
    assert secured.post(url, auth=OWNER, json={"token": "demo"}).status_code == 403
    response = secured.post(url, auth=OWNER, json={"token": "demo"},
                            headers={"Origin": "http://127.0.0.1:8000", "X-TraderBridge-Action": "confirm"})
    assert response.status_code == 403 and "演练" in response.json()["detail"]


def test_reader_only_and_invalid_config(monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    with TestClient(DashboardAccess(FastAPI())) as client:
        assert client.get("/openapi.json", auth=OWNER).status_code == 401
        assert client.get("/openapi.json", auth=READER).status_code == 200
    for invalid in ("", "short", READER[1]):
        monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", invalid)
        with pytest.raises(RuntimeError):
            DashboardAccess(FastAPI())


def test_credentials_do_not_leak_between_apps(monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
        with TestClient(create_app()) as protected:
            assert protected.get("/openapi.json").status_code == 401
    with TestClient(create_app()) as local:
        assert local.get("/openapi.json").status_code == 200
