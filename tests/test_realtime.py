"""Tests for data/realtime.py — Yahoo intraday VIX fetch."""

import time
from unittest.mock import MagicMock, patch

import pytest
import requests

from data.realtime import (
    _extract_latest_quote,
    get_fear_greed,
    get_realtime_vix,
    reset_cache,
)


@pytest.fixture(autouse=True)
def _clean_cache():
    """Each test starts with empty realtime cache."""
    reset_cache()
    yield
    reset_cache()


def _mock_yahoo_response(payload: dict, status: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = payload
    resp.status_code = status
    if status >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"{status}")
    return resp


# ===================================================================
# _extract_latest_quote — pure parser
# ===================================================================


class TestExtractLatestQuote:
    def test_prefers_regular_market_price(self):
        data = {
            "chart": {"result": [{
                "meta": {"regularMarketPrice": 18.45},
                "indicators": {"quote": [{"close": [17.0, 17.5]}]},
            }]},
        }
        assert _extract_latest_quote(data) == 18.45

    def test_falls_back_to_last_close(self):
        """When meta.regularMarketPrice missing, scan close array."""
        data = {
            "chart": {"result": [{
                "meta": {},
                "indicators": {"quote": [{"close": [17.0, 17.5, 18.2]}]},
            }]},
        }
        assert _extract_latest_quote(data) == 18.2

    def test_skips_trailing_nulls_in_close(self):
        """Yahoo often pads with null for incomplete bars."""
        data = {
            "chart": {"result": [{
                "meta": {},
                "indicators": {"quote": [{"close": [17.0, 17.5, None, None]}]},
            }]},
        }
        assert _extract_latest_quote(data) == 17.5

    def test_zero_or_negative_price_rejected(self):
        data = {
            "chart": {"result": [{
                "meta": {"regularMarketPrice": 0},
                "indicators": {"quote": [{"close": [-1.0, 0.0]}]},
            }]},
        }
        assert _extract_latest_quote(data) is None

    def test_malformed_response_returns_none(self):
        assert _extract_latest_quote({}) is None
        assert _extract_latest_quote({"chart": None}) is None
        assert _extract_latest_quote({"chart": {"result": []}}) is None
        assert _extract_latest_quote({"chart": {"result": [None]}}) is None


# ===================================================================
# get_realtime_vix — fetch wrapper with cache
# ===================================================================


def _spark_payload(price: float) -> dict:
    """Build a Yahoo spark-shaped response with the given final close."""
    return {"^VIX": {"timestamp": [1, 2], "close": [17.0, price]}}


class TestGetRealtimeVix:
    def test_happy_path_returns_price(self):
        session = MagicMock()
        session.get.return_value = _mock_yahoo_response(_spark_payload(18.45))
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() == 18.45

    def test_returns_none_on_request_error(self):
        session = MagicMock()
        session.get.side_effect = requests.ConnectionError("offline")
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() is None

    def test_returns_none_on_timeout(self):
        session = MagicMock()
        session.get.side_effect = requests.Timeout("slow")
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() is None

    def test_returns_none_on_http_error(self):
        session = MagicMock()
        session.get.return_value = _mock_yahoo_response({}, status=403)
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() is None

    def test_returns_none_on_invalid_json(self):
        """Both endpoints return invalid JSON → None."""
        json_fail = MagicMock()
        json_fail.raise_for_status = MagicMock()
        json_fail.json.side_effect = ValueError("not json")
        session = MagicMock()
        session.get.side_effect = [json_fail, json_fail]
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() is None

    def test_cache_hit_skips_network(self):
        """Second call within TTL should not hit Yahoo."""
        session = MagicMock()
        session.get.return_value = _mock_yahoo_response(_spark_payload(18.45))
        with patch("data.realtime._realtime_session", return_value=session):
            v1 = get_realtime_vix(ttl=60)
            v2 = get_realtime_vix(ttl=60)
            v3 = get_realtime_vix(ttl=60)
        assert v1 == v2 == v3 == 18.45
        # Only the first call hit Yahoo (spark succeeds on first try)
        assert session.get.call_count == 1

    def test_cache_expires_after_ttl(self):
        """Calls after TTL expiry should re-hit Yahoo."""
        session = MagicMock()
        session.get.side_effect = [
            _mock_yahoo_response(_spark_payload(18.45)),
            _mock_yahoo_response(_spark_payload(19.20)),
        ]
        with patch("data.realtime._realtime_session", return_value=session):
            v1 = get_realtime_vix(ttl=0.05)
            time.sleep(0.1)  # let TTL expire
            v2 = get_realtime_vix(ttl=0.05)
        assert v1 == 18.45
        assert v2 == 19.20
        assert session.get.call_count == 2

    def test_failure_not_cached_so_next_call_retries(self):
        """A failed fetch shouldn't poison the cache.

        Two-endpoint fallback: total failure consumes 2 calls,
        then a successful spark call on retry adds 1 more.
        """
        session = MagicMock()
        session.get.side_effect = [
            requests.ConnectionError("offline"),  # spark
            requests.ConnectionError("offline"),  # chart
            _mock_yahoo_response(_spark_payload(18.45)),  # retry: spark ok
        ]
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() is None
            assert get_realtime_vix() == 18.45
        assert session.get.call_count == 3

    def test_reset_cache_forces_refetch(self):
        session = MagicMock()
        session.get.return_value = _mock_yahoo_response(_spark_payload(18.45))
        with patch("data.realtime._realtime_session", return_value=session):
            get_realtime_vix(ttl=60)
            assert session.get.call_count == 1
            reset_cache()
            get_realtime_vix(ttl=60)
        assert session.get.call_count == 2

    def test_falls_back_to_chart_when_spark_fails(self):
        """If spark endpoint fails, chart endpoint is tried as backup."""
        session = MagicMock()
        chart_payload = {
            "chart": {"result": [{
                "meta": {"regularMarketPrice": 18.45},
                "indicators": {"quote": [{"close": []}]},
            }]},
        }
        session.get.side_effect = [
            _mock_yahoo_response({}, status=429),         # spark rate-limited
            _mock_yahoo_response(chart_payload),          # chart works
        ]
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() == 18.45
        assert session.get.call_count == 2

    def test_both_apis_fail_returns_none(self):
        """spark + chart both 429 → None (no HTML fallback by design,
        since the HTML page serves Yahoo CDN cached EOD value which would
        be served to the user as 'realtime', misleadingly)."""
        session = MagicMock()
        session.get.side_effect = [
            _mock_yahoo_response({}, status=429),  # spark
            _mock_yahoo_response({}, status=429),  # chart
        ]
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_realtime_vix() is None
        assert session.get.call_count == 2


# ===================================================================
# get_fear_greed — CNN dataviz JSON
# ===================================================================


def _mock_fg_response(payload: dict, status: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = payload
    resp.status_code = status
    if status >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"{status}")
    return resp


class TestGetFearGreed:
    """CNN Fear & Greed JSON endpoint parsing.

    Endpoint shape:
        {"fear_and_greed": {"score": float, "rating": str, "timestamp": ..., ...}, ...}
    """

    def test_parses_score_and_rating(self):
        payload = {"fear_and_greed": {
            "score": 27.2, "rating": "Fear",  # rating could be capitalised
            "timestamp": "2026-06-11T08:36:31+00:00",
        }}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            result = get_fear_greed()
        assert result == (27.2, "fear")  # lowercased

    def test_int_score_coerced_to_float(self):
        payload = {"fear_and_greed": {"score": 75, "rating": "extreme greed"}}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            result = get_fear_greed()
        assert result == (75.0, "extreme greed")

    def test_network_error_returns_none(self):
        session = MagicMock()
        session.get.side_effect = requests.ConnectionError("blocked")
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_fear_greed() is None

    def test_http_error_returns_none(self):
        session = MagicMock()
        session.get.return_value = _mock_fg_response({}, status=451)
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_fear_greed() is None

    def test_malformed_json_returns_none(self):
        # fear_and_greed missing
        payload = {"other_field": "x"}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_fear_greed() is None

    def test_missing_score_returns_none(self):
        payload = {"fear_and_greed": {"rating": "fear"}}  # no score
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_fear_greed() is None

    def test_non_string_rating_returns_none(self):
        payload = {"fear_and_greed": {"score": 50, "rating": 3}}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            assert get_fear_greed() is None

    def test_cache_returns_same_value_within_ttl(self):
        payload = {"fear_and_greed": {"score": 50.0, "rating": "neutral"}}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            r1 = get_fear_greed(ttl=60)
            r2 = get_fear_greed(ttl=60)
        # Second call must come from cache — exactly 1 network call.
        assert session.get.call_count == 1
        assert r1 == r2 == (50.0, "neutral")

    def test_cache_expires_after_ttl(self):
        payload = {"fear_and_greed": {"score": 50.0, "rating": "neutral"}}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(payload)
        with patch("data.realtime._realtime_session", return_value=session):
            get_fear_greed(ttl=0.01)
            time.sleep(0.02)
            get_fear_greed(ttl=0.01)
        assert session.get.call_count == 2

    def test_vix_and_fg_caches_are_separate(self):
        """VIX cache miss should NOT serve fear_greed cache and vice versa."""
        fg_payload = {"fear_and_greed": {"score": 50.0, "rating": "neutral"}}
        session = MagicMock()
        session.get.return_value = _mock_fg_response(fg_payload)
        with patch("data.realtime._realtime_session", return_value=session):
            r = get_fear_greed()
        assert r == (50.0, "neutral")
        # Now look up VIX cache — should be empty, not contaminated
        from data.realtime import _cache
        assert "fear_greed" in _cache
        assert "vix" not in _cache


def test_previous_close_is_not_an_intraday_vix(monkeypatch):
    import data.realtime as rt

    session = MagicMock()
    session.get.side_effect = [
        _mock_yahoo_response({"^VIX": {"close": [None], "previousClose": 17, "chartPreviousClose": 18}}),
        _mock_yahoo_response({"chart": {"result": [{"meta": {"regularMarketPrice": 22}}]}}),
    ]
    monkeypatch.setattr(rt, "_realtime_session", lambda: session)
    assert get_realtime_vix() == 22
    assert session.get.call_count == 2


@pytest.mark.parametrize("bad", [True, float("inf"), float("nan"), 10**400, -1, 0, "17"])
def test_invalid_intraday_quotes_are_never_cached(monkeypatch, bad):
    import data.realtime as rt

    session = MagicMock()
    session.get.side_effect = [
        _mock_yahoo_response({"^VIX": {"close": [bad], "regularMarketPrice": bad}}),
        _mock_yahoo_response({"chart": {"result": [{"meta": {"regularMarketPrice": bad},
                                                   "indicators": {"quote": [{"close": [bad]}]}}]}}),
        _mock_yahoo_response(_spark_payload(21)),
    ]
    monkeypatch.setattr(rt, "_realtime_session", lambda: session)
    assert get_realtime_vix() is None
    assert get_realtime_vix() == 21


def test_malformed_quote_containers_do_not_break_fallback(monkeypatch):
    import data.realtime as rt

    session = MagicMock()
    session.get.side_effect = [
        _mock_yahoo_response({"^VIX": {"close": 17}}),
        _mock_yahoo_response({"chart": {"result": [{"meta": [1], "indicators": {"quote": [None]}}]}}),
    ]
    monkeypatch.setattr(rt, "_realtime_session", lambda: session)
    assert get_realtime_vix() is None


@pytest.mark.parametrize("score", [True, float("inf"), float("nan"), -0.1, 100.1])
def test_invalid_fear_greed_scores_are_rejected(monkeypatch, score):
    import data.realtime as rt

    session = MagicMock()
    session.get.return_value = _mock_yahoo_response({"fear_and_greed": {"score": score, "rating": "fear"}})
    monkeypatch.setattr(rt, "_realtime_session", lambda: session)
    assert rt.get_fear_greed() is None


@pytest.mark.parametrize("value", [None, 23.5])
def test_concurrent_misses_share_one_result_and_retry_after_failure(monkeypatch, value):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    import data.realtime as rt

    started, joined = Event(), Event()

    def fetch(timeout):
        started.set()
        assert joined.wait(5)
        return value

    monkeypatch.setattr(rt, "_incr_metric", lambda name: joined.set() if "coalesced" in name else None)
    spark = MagicMock(side_effect=fetch)
    monkeypatch.setattr(rt, "_try_spark", spark)
    monkeypatch.setattr(rt, "_try_chart", lambda _: None)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(get_realtime_vix)
        assert started.wait(5)
        second = pool.submit(get_realtime_vix)
        assert first.result(5) == second.result(5) == value
    assert spark.call_count == 1
    assert get_realtime_vix() == value
    assert spark.call_count == (2 if value is None else 1)


def test_reset_detaches_pending_fetch_and_keeps_new_quote(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    import data.realtime as rt

    started, release = Event(), Event()

    def slow(timeout):
        started.set()
        assert release.wait(5)
        return 12

    monkeypatch.setattr(rt, "_try_spark", slow)
    with ThreadPoolExecutor(1) as pool:
        old = pool.submit(get_realtime_vix)
        assert started.wait(5)
        try:
            reset_cache()
            monkeypatch.setattr(rt, "_try_spark", lambda _: 26)
            assert get_realtime_vix() == 26
        finally:
            release.set()
        assert old.result(5) == 12
    assert get_realtime_vix() == 26


@pytest.mark.parametrize("elapsed,expected", [(0.25, 4.75), (3., 2.), (5., None), (6., None)])
def test_vix_fallback_uses_only_remaining_time(monkeypatch, elapsed, expected):
    import data.realtime as rt

    clock = MagicMock()
    clock.monotonic.return_value = 100.

    def slow(timeout):
        assert timeout == 2.5
        clock.monotonic.return_value += elapsed
        return None

    monkeypatch.setattr(rt, "time", clock)
    monkeypatch.setattr(rt, "_try_spark", slow)
    chart = MagicMock(return_value=22.)
    monkeypatch.setattr(rt, "_try_chart", chart)
    value = get_realtime_vix(timeout=5.)
    if expected is None:
        assert value is None
        chart.assert_not_called()
    else:
        assert value == 22.
        chart.assert_called_once_with(expected)


def test_vix_waiter_has_its_own_budget_and_does_not_cancel_owner(monkeypatch):
    from concurrent.futures import Future, TimeoutError
    import data.realtime as rt

    pending = Future()
    waiting = MagicMock(side_effect=TimeoutError)
    monkeypatch.setattr(pending, "result", waiting)
    monkeypatch.setitem(rt._pending, "vix", pending)
    assert get_realtime_vix(timeout=1.25) is None
    waiting.assert_called_once_with(timeout=1.25)
    assert not pending.done() and rt._pending["vix"] is pending


@pytest.mark.parametrize("timeout", [0., -1., float("nan"), float("inf")])
def test_invalid_realtime_timeout_only_reads_cache(monkeypatch, timeout):
    import data.realtime as rt

    session = MagicMock()
    monkeypatch.setattr(rt, "_realtime_session", session)
    assert get_realtime_vix(timeout=timeout) is None
    assert get_fear_greed(timeout=timeout) is None
    session.assert_not_called()
    monkeypatch.setattr(rt, "_try_spark", lambda _: 21.)
    assert get_realtime_vix() == 21.
    assert get_realtime_vix(timeout=timeout) == 21.
