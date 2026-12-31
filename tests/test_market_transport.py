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


def chart(quote):
    return {"chart": {"result": [{
        "timestamp": [1736121600, 1736208000, 1736294400],
        "indicators": {"quote": [quote]},
    }]}}


@pytest.mark.parametrize("broken,expected_dates", [
    ({"volume": [100, 200]}, ["2025-01-06", "2025-01-07"]),
    ({"volume": [100, float("inf"), 300]}, ["2025-01-06", "2025-01-08"]),
    ({"close": [11, "invalid", 13]}, ["2025-01-06", "2025-01-08"]),
    ({"volume": [100, False, 300]}, ["2025-01-06", "2025-01-08"]),
    ({"volume": [100, 2**63, 300]}, ["2025-01-06", "2025-01-08"]),
    ({"low": None}, []),
    (None, []),
])
def test_partial_yahoo_quotes_do_not_poison_other_symbols(monkeypatch, temp_cache, broken, expected_dates):
    valid = dict(open=[10, 11, 12], high=[12, 13, 14], low=[9, 10, 11],
                 close=[11, 12, 13], volume=[100, 200, 300])
    session = MagicMock()
    session.get.return_value.json.side_effect = [
        chart({**valid, **broken} if broken is not None else None), chart(valid),
    ]
    monkeypatch.setattr(sources, "_yahoo_session", lambda: session)
    provider = DataProvider(cache=temp_cache, sources=[sources.YahooChartSource()])
    first = provider.get_daily("AAPL", "2025-01-06", "2025-01-08")
    assert [day.date().isoformat() for day in first.index] == expected_dates
    closes = {"2025-01-06": 11., "2025-01-07": 12., "2025-01-08": 13.}
    assert first.Close.tolist() == [closes[day] for day in expected_dates]
    assert not is_in_cooldown(temp_cache, "yahoo_chart")
    assert len(provider.get_daily("MSFT", "2025-01-06", "2025-01-08")) == 3


@pytest.mark.parametrize("payload", [None, {"chart": "unavailable"}])
def test_invalid_yahoo_envelope_still_marks_source_failure(monkeypatch, payload):
    session = MagicMock()
    session.get.return_value.json.return_value = payload
    monkeypatch.setattr(sources, "_yahoo_session", lambda: session)
    frame = sources.YahooChartSource().fetch("AAPL", "2025-01-06", "2025-01-08")
    assert frame.empty and frame.attrs["source_error"] == "ValueError"
    session.close.assert_called_once_with()


def test_bad_timestamp_does_not_shift_next_quote(monkeypatch):
    payload = chart(dict(open=[10, 11, 12], high=[12, 13, 14], low=[9, 10, 11],
                         close=[11, 12, 13], volume=[100, 200, 300]))
    payload["chart"]["result"][0]["timestamp"][1] = None
    session = MagicMock()
    session.get.return_value.json.return_value = payload
    monkeypatch.setattr(sources, "_yahoo_session", lambda: session)
    frame = sources.YahooChartSource().fetch("AAPL", "2025-01-06", "2025-01-08")
    assert frame.index.strftime("%Y-%m-%d").tolist() == ["2025-01-06", "2025-01-08"]
    assert frame.Close.tolist() == [11., 13.]
