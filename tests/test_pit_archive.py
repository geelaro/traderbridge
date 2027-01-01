import json
import shutil
import sqlite3
from datetime import timedelta
from types import SimpleNamespace

import pytest
import requests

from data import pit_archive as pit, pit_rescue as rescue

DAY = "2026-12-28"
AT = pit.utc("2026-12-28T22:00:00Z")


def vix(close="15.43", day="12/28/2026"):
    return f"DATE,OPEN,HIGH,LOW,CLOSE\n{day},16,17,14,{close}\n".encode()


def spy(symbol="SPY"):
    quote = dict(open=[600], close=[601.12345678], high=[602], low=[599], volume=[1234])
    result = dict(meta=dict(symbol=symbol, currency="USD", dataGranularity="1d"),
                  timestamp=[int(AT.timestamp())], indicators=dict(quote=[quote]))
    return json.dumps(dict(chart=dict(result=[result], error=None))).encode()


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setattr(pit, "ROOT", tmp_path)
    monkeypatch.setattr(pit, "BASE", tmp_path / "pit")
    ctx = SimpleNamespace(time=AT, price=vix(), code=200)

    def get(url, **kwargs):
        assert url in pit.FEEDS.values() and not kwargs["allow_redirects"]
        if ctx.code == 0:
            raise requests.Timeout("private detail")
        return SimpleNamespace(status_code=ctx.code,
                               content=ctx.price if url == pit.FEEDS["VIX"] else spy())

    monkeypatch.setattr(pit.requests, "get", get)
    monkeypatch.setattr(pit, "now", lambda: ctx.time)
    return ctx


def test_required_receipt_can_precede_report_range_but_not_cutoff(archive):
    head = pit.collect()["head"]
    next_day = "2026-12-29"
    view = pit.report(next_day, next_day, AT + timedelta(days=1), required_receipt=head)
    assert not view["attempts"]
    with pytest.raises(ValueError, match="checkpoint receipt missing"):
        pit.report(DAY, DAY, AT - timedelta(seconds=1), required_receipt=head)


def test_roundtrip_and_recovery(archive, tmp_path, monkeypatch):
    result = pit.collect()
    assert result["session"] == DAY and all(result["timely"].values())
    view = pit.report(DAY, DAY, AT)
    bar = view["coverage"][DAY]["SPY"]
    assert bar["bar"] == {"open": "600", "close": "601.12345678"}
    assert bar["published_at"] is None and bar["finality"] == "UNVERIFIED"
    assert pit.load(bar["raw_sha256"]) == spy()
    restored = shutil.copytree(pit.BASE, tmp_path / "restore")
    monkeypatch.setattr(pit, "BASE", restored)
    assert pit.replay(result["head"]) == view["attempts"]
    assert pit.report(DAY, DAY, AT) == view
    with pytest.raises(ValueError, match="head mismatch"):
        pit.replay("bad")


def test_cutoff_revision_and_late(archive):
    pit.capture("VIX", DAY)
    archive.time += timedelta(minutes=1)
    pit.capture("VIX", DAY)
    archive.price = vix("15.55")
    archive.time += timedelta(minutes=1)
    pit.capture("VIX", DAY)
    archive.price = vix("15.80")
    archive.time = pit.utc("2026-12-29T09:30:00-05:00")
    pit.capture("VIX", DAY)
    before = pit.report(DAY, DAY, AT)
    assert len(before["attempts"]) == 1
    after = pit.report(DAY, DAY, archive.time)
    a, b, c, d = after["attempts"]
    assert a["version"] == b["version"] == c["supersedes"]
    assert a["first_seen_at"] == b["first_seen_at"]
    assert c["version"] == d["supersedes"] and d["revision"] == 3
    assert after["coverage"][DAY]["VIX"] == c
    assert not pit.report(DAY, DAY, AT-timedelta(seconds=1))["attempts"]


@pytest.mark.parametrize("code,raw,status", [
    (0, b"", "NETWORK_ERROR"), (429, b"limit", "HTTP_ERROR"),
    (200, vix(day="12/24/2026"), "STALE"), (200, vix("NaN"), "INVALID"),
    (200, vix()+vix(), "INVALID"), (200, b"invalid", "INVALID")])
def test_failure_record(archive, code, raw, status):
    archive.code, archive.price = code, raw
    assert pit.capture("VIX", DAY) == status
    event, = pit.replay()
    assert event["bar"] is None and "private detail" not in str(event)
    if code:
        assert pit.load(event["raw_sha256"]) == raw
    assert pit.report(DAY, DAY, AT)["coverage"][DAY]["VIX"] is None


def test_repeated_calendar_queries_share_only_immutable_bounds():
    first = pit.grid(DAY, DAY)
    bounds = first.pop(DAY)
    hits = pit._session_bounds.cache_info().hits
    assert pit.grid(AT.date(), AT.date()) == {DAY: bounds}
    assert pit._session_bounds.cache_info().hits == hits + 1
    assert DAY not in pit.grid("2026-12-29", "2026-12-30")
    with pytest.raises(ValueError, match="invalid date range"):
        pit.grid("2026-12-29", DAY)


def test_invalid_instrument_and_calendar():
    with pytest.raises(ValueError):
        pit.parse("SPY", spy("QQQ"), DAY)
    days = pit.grid("2026-11-27", "2026-11-30")
    assert list(days) == ["2026-11-27", "2026-11-30"]
    assert days["2026-11-27"] == tuple(pit.micros(pit.utc(x)) for x in
                                        ("2026-11-27T18:00:00Z", "2026-11-30T14:30:00Z"))
    assert pit.grid("2026-03-06", "2026-03-09")["2026-03-06"][1] == pit.micros(
        pit.utc("2026-03-09T13:30:00Z"))


def test_clock_and_tamper(archive):
    pit.collect()
    archive.time -= timedelta(seconds=1)
    with pytest.raises(ValueError, match="clock"):
        pit.collect()
    pit.path(pit.digest(vix())+".bin").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        pit.replay()


def test_receipt_gap_and_frozen_version(archive, monkeypatch):
    import pios_core
    pit.collect()
    pit.path("0000000001.receipt").rename(pit.path("0000000003.receipt"))
    with pytest.raises(ValueError, match="gap"):
        pit.replay()
    monkeypatch.setattr(pios_core, "__version__", "0.28.1")
    with pytest.raises(RuntimeError):
        pit.collect()


def test_isolation(archive, tmp_path):
    source = tmp_path / "trading_data.db"
    source.write_bytes(b"untouched")
    pit.BASE.mkdir()
    pit.path("0000000001.receipt").hardlink_to(source)
    with pytest.raises(ValueError, match="link"):
        pit.collect()
    assert source.read_bytes() == b"untouched"


def test_rescue_separate_no_promotion(archive, tmp_path, monkeypatch):
    monkeypatch.setattr(rescue, "ROOT", tmp_path)
    cache = tmp_path/"trading_data.db"
    hist = tmp_path/"trading_data.db.vix.db"
    db = sqlite3.connect(cache)
    db.executescript("""
        CREATE TABLE ohlcv_daily(date,symbol,open,close,source);
        INSERT INTO ohlcv_daily VALUES('2026-12-28','^VIX',15,15.5,'cboe');
        CREATE TABLE market_state_history(scan_date,recorded_at,payload);
        INSERT INTO market_state_history VALUES('2026-12-28','2026-12-28 22:00:00',
        '{"vix":15.43,"vix_eod_as_of":"2026-12-28","vix_source":"eod"}');
    """)
    db.close()
    db = sqlite3.connect(hist)
    db.executescript("""
        CREATE TABLE observations(day,close,observed);
        INSERT INTO observations VALUES('2026-12-28','15.43','2026-12-29T14:31:00Z');
    """)
    db.close()
    before = [x.read_bytes() for x in (cache, hist)]
    monkeypatch.setattr(rescue, "now", lambda: AT + timedelta(days=2))
    r = rescue.recover()
    assert r["conflicts"] == r["additional_clues"] == [DAY]
    assert r["timely"] == 0 and not pit.BASE.exists()
    assert before == [x.read_bytes() for x in (cache, hist)]
    assert pit.digest((tmp_path/"output"/"pit-history"/r["sha256"]/"market.json").read_bytes()) == r["sha256"]


@pytest.mark.parametrize("target,allowed", [
    (pit.CBOE_CDN, True), (pit.CBOE_CDN+"?url=other", False),
    ("http://localhost/account", False)])
def test_redirect_only_official_once(archive, monkeypatch, target, allowed):
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        if url == pit.FEEDS["VIX"]:
            return SimpleNamespace(status_code=307, headers={"Location": target}, content=b"307")
        return SimpleNamespace(status_code=200, content=vix())

    monkeypatch.setattr(pit.requests, "get", get)
    status = pit.capture("VIX", DAY)
    assert status == ("OBSERVED" if allowed else "HTTP_ERROR")
    assert calls == [pit.FEEDS["VIX"]] + ([pit.CBOE_CDN] if allowed else [])
    assert [e["source"] for e in pit.replay()] == calls


def test_backup_idempotence_and_recovery(archive):
    result = pit.collect()
    pit.path("unrelated.txt").write_bytes(b"out of scope")
    key = pit.backup_archive()
    assert pit.backup_archive() == key == result["head"]
    assert not pit.path("unrelated.txt", key).exists()
    assert pit.replay(backup=key) == pit.replay()
    pit.path("0000000002.receipt", key).write_bytes(b"{}")
    with pytest.raises((KeyError, ValueError)):
        pit.replay(backup=key)
    with pytest.raises(ValueError):
        pit.replay(backup="../pit")


def test_retry_stale_only(archive, monkeypatch):
    archive.price = vix(day="12/24/2026")

    def wake(seconds):
        assert seconds == 60
        archive.time += timedelta(seconds=seconds)
        archive.price = vix()

    monkeypatch.setattr(pit.time, "sleep", wake)
    assert all(pit.collect(retry=True)["timely"].values())
    assert [e["status"] for e in pit.replay()] == ["STALE", "OBSERVED", "OBSERVED"]


def test_late_not_promoted(archive):
    archive.time = pit.utc("2026-12-29T14:30:00Z")
    pit.capture("VIX", DAY)
    row = pit.report(DAY, DAY, archive.time)["coverage"][DAY]
    assert row["status"] == {"VIX": "LATE", "SPY": "MISSING"}
    assert row["VIX"] is None
