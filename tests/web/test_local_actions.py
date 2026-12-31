from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.main import app, get_cache
from api.services import local_actions as actions
from scripts import kill_switch
from utils.env import load_toml


@pytest.fixture
def client():
    with TestClient(app, base_url="http://127.0.0.1:8000", headers={
        "Origin": "http://127.0.0.1:5173", "X-TraderBridge-Action": "confirm",
    }) as http:
        yield http


def test_watchlist_roundtrip_and_conflicts(client, tmp_path, monkeypatch):
    path = tmp_path / "watchlist.toml"
    path.write_text('# keep me\n[[watchlist]]\nsymbol="AAPL"\nactive="weekly_macd"\n'
                    'custom=7\n[risk]\nlimit=0.2\n', encoding="utf-8")
    monkeypatch.setattr(actions, "WATCHLIST", path)
    url = "/api/v1/config/watchlist"

    def change(op, **kwargs):
        return {"revision": actions.revision(load_toml(path)), "operation": op,
                "active": "weekly_macd", **kwargs}

    add = change("add", symbol=" mu ", monitor=["daily_macd_kdj"])
    assert client.post(url, json=add, headers={"Origin": "https://evil.invalid"}).status_code == 403
    assert client.post(url, json=add, headers={"X-TraderBridge-Action": ""}).status_code == 403
    assert client.post(url, json=add).status_code == 200
    assert client.post(url, json=add).status_code == 409
    assert client.post(url, json=change("add", symbol="mu")).status_code == 409
    assert client.post(url, json=change("add", symbol="X", active="invalid")).status_code == 422
    assert client.post(url, json=change("edit", original="AAPL", symbol="TSLA")).status_code == 200
    assert client.post(url, json=change("delete", original="MU")).status_code == 200
    doc = load_toml(path)
    assert len(doc["watchlist"]) == 1 and doc["watchlist"][0]["custom"] == 7
    assert doc["risk"]["limit"] == .2 and "# keep me" in path.read_text()


def test_preview_bound_actions_are_not_replayable(client, monkeypatch):
    cache = Mock()
    app.dependency_overrides[get_cache] = lambda: cache
    token = actions.remember("snapshot", ("2024-01-02", {"var_pct": 2}))
    send, save = "/api/v1/risk-report/send", "/api/v1/decision-summary/snapshot"
    assert client.post(send, json={"token": token}).status_code == 409
    assert client.post(save, json={"token": token}).status_code == 200
    assert client.post(save, json={"token": token}).status_code == 409
    cache.save_risk_snapshot.assert_called_once_with("2024-01-02", {"var_pct": 2})
    notifier = Mock(available=True)
    factory = Mock(return_value=notifier)
    monkeypatch.setattr(actions, "Notifier", factory)
    token = actions.remember("report", {"as_of": "2024-01-02", "sections": [{"title": "demo"}]})
    assert client.post(send, json={"token": token}).status_code == 200
    assert client.post(send, json={"token": token}).status_code == 409
    factory.assert_called_once_with(async_mode=False)
    notifier.enqueue.assert_called_once()
    assert "demo" in str(notifier.enqueue.call_args)
    notifier.enqueue.return_value = False
    failed = actions.remember("report", {"as_of": "2024-01-02", "sections": [{"title": "demo"}]})
    assert client.post(send, json={"token": failed}).status_code == 502
    assert client.post(send, json={"token": failed}).status_code == 409
    assert notifier.enqueue.call_count == 2
    assert client.post("/api/v1/kill-switch/trigger", json={}).status_code == 404


def test_manual_command_needs_reason_and_confirmation(monkeypatch):
    switch = Mock()
    switch.trigger.return_value = {}
    switch.get_state.return_value = {}
    monkeypatch.setattr(kill_switch, "_switch", lambda: switch)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    with pytest.raises(SystemExit):
        kill_switch.main(["trigger"])
    with pytest.raises(SystemExit):
        kill_switch.main(["trigger", "--reason", "test"])
    switch.trigger.assert_not_called()
    kill_switch.main(["preview", "--reason", "test"])
    switch.trigger.assert_called_once_with("test", dry_run=True)
    monkeypatch.setattr("builtins.input", lambda _: "CONFIRM")
    kill_switch.main(["reset", "--reason", "review"])
    switch.reset.assert_called_once_with("review")
