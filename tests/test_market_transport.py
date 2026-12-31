"""Exercise daily HTTP adapters offline, including their session lifetimes."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import MagicMock

import pytest
import requests

from data import sources
from data.provider import DataProvider
from data.source_health import is_in_cooldown


@pytest.mark.parametrize("adapter,symbol", [
    (sources.SinaSource, "510300"),
    (sources.SinaUSSource, "AAPL"),
    (sources.TencentSource, "AAPL"),
    (sources.CBOEVixSource, "^VIX"),
    (sources.YahooChartSource, "AAPL"),
])
def test_adapter_connect_failure_closes_session_and_preserves_failure(monkeypatch, adapter, symbol):
    session = MagicMock()
    session.get.side_effect = requests.ConnectTimeout("offline")
    monkeypatch.setattr(sources, "_make_session", lambda: session)
    monkeypatch.setattr(sources, "_yahoo_session", lambda: session)
    frame = adapter().fetch(symbol, "2025-01-06", "2025-01-06")
    assert frame.empty and frame.attrs["source_error"] == "ConnectTimeout"
    assert session.get.call_args.kwargs["timeout"] == (5, 15)
    session.close.assert_called_once_with()


def test_primary_timeout_uses_backup_and_skips_primary_on_next_symbol(monkeypatch, temp_cache):
    primary, backup = MagicMock(), MagicMock()
    primary.get.side_effect = requests.ReadTimeout("offline")

    def response(url, params, **kwargs):
        code = params["param"].split(",")[0]
        result = MagicMock()
        row = ["2025-01-06", "10", "11", "12", "9", "100"]
        result.json.return_value = {"code": 0, "data": {code: {"day": [row]}}}
        return result

    backup.get.side_effect = response
    factory = MagicMock(side_effect=[primary, backup, backup])
    monkeypatch.setattr(sources, "_make_session", factory)
    provider = DataProvider(cache=temp_cache, sources=[sources.SinaUSSource(), sources.TencentSource()])
    for symbol in ("AAPL", "MSFT"):
        frame = provider.get_daily(symbol, "2025-01-06", "2025-01-06")
        assert frame.Close.tolist() == [11.]
    assert is_in_cooldown(temp_cache, "sina_us")
    assert not is_in_cooldown(temp_cache, "tencent")
    assert primary.get.call_count == primary.close.call_count == 1
    assert backup.get.call_count == backup.close.call_count == 2


def test_yahoo_parallel_charts_share_cookie_but_not_mutable_sessions(monkeypatch):
    monkeypatch.setattr(sources, "_YAHOO_RETRY_AT", 0.)
    monkeypatch.setattr(sources, "_YAHOO_COOKIES", None)
    charts = Barrier(4)
    warmups, requests_seen = [], []

    def get(session, url, **kwargs):
        if url == "https://fc.yahoo.com":
            warmups.append(kwargs["timeout"])
            session.cookies.set("example", "ready")
        else:
            requests_seen.append((session, session.cookies.get("example")))
            charts.wait(5)
        result = MagicMock()
        result.json.return_value = {"chart": {"result": []}}
        return result

    monkeypatch.setattr(requests.Session, "get", get)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda symbol: sources.YahooChartSource().fetch(
            symbol, "2025-01-06", "2025-01-06"), ["AAPL", "MSFT", "SPY", "NVDA"]))
    assert len({s for s, _ in requests_seen}) == 4
    assert all(value == "ready" for _, value in requests_seen)
    assert warmups == [(5, 5)]


def test_yahoo_warmup_outage_does_not_delay_every_chart(monkeypatch):
    now = 100.
    monkeypatch.setattr(sources, "monotonic", lambda: now)
    monkeypatch.setattr(sources, "_YAHOO_COOKIES", None)
    monkeypatch.setattr(sources, "_YAHOO_RETRY_AT", 0.)
    calls = []

    def get(session, url, **kwargs):
        if url == "https://fc.yahoo.com":
            calls.append(now)
            if len(calls) == 1:
                raise requests.Timeout()
            session.cookies.set("example", "ready")
        result = MagicMock()
        result.json.return_value = {"chart": {"result": []}}
        return result

    monkeypatch.setattr(requests.Session, "get", get)
    for now in (100., 101., 159., 160., 365.):
        frame = sources.YahooChartSource().fetch("AAPL", "2025-01-06", "2025-01-06")
        assert frame.empty and "source_error" not in frame.attrs
    assert calls == [100., 160.]


def test_yahoo_expired_cookie_is_replaced(monkeypatch):
    cookies = requests.cookies.RequestsCookieJar()
    cookies.set("example", "old", expires=1)
    monkeypatch.setattr(sources, "_YAHOO_COOKIES", cookies)
    monkeypatch.setattr(sources, "_YAHOO_RETRY_AT", 0.)

    def get(session, url, **kwargs):
        assert url == "https://fc.yahoo.com"
        session.cookies.set("example", "new")

    monkeypatch.setattr(requests.Session, "get", get)
    with sources._yahoo_session() as session:
        assert session.cookies.get("example") == "new"
