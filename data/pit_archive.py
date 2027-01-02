"""Local receipt evidence only. Never feeds a production cache or a decision."""
import csv
import io
import json
import os
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache

import exchange_calendars as xc
import pandas as pd
import requests

from data.pios_validation_snapshot import ROOT, HASH, digest, encode, protocol, safe, unique, utc
from data.sources import CBOEVixSource, YahooChartSource, apply_us_splits

BASE = ROOT / "output" / "pit"
FEEDS = {"VIX": CBOEVixSource.URL,
         "SPY": YahooChartSource.URL + "/SPY?interval=1d&range=5d&events=div%2Csplits"}
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
CBOE_CDN = CBOEVixSource.URL.replace("https://cdn.cboe.com/", "https://cdn-api.cboe.com/")


def now():
    return datetime.now(timezone.utc)


def micros(dt):
    return (dt - EPOCH) // timedelta(microseconds=1)


def grid(first, last):
    a, b = pd.Timestamp(first), pd.Timestamp(last)
    if a > b or b - a > pd.Timedelta(days=10000):
        raise ValueError("invalid date range")
    return dict(_session_bounds(a, b))


@lru_cache(maxsize=16)
def _session_bounds(a, b):
    # Only immutable exchange bounds are reusable. Never cache receipts or cutoffs.
    cal = xc.get_calendar("XNYS", start=a - pd.Timedelta(days=15), end=b + pd.Timedelta(days=15))
    return tuple(
        (str(d.date()), (micros(cal.session_close(d).to_pydatetime()),
                         micros(cal.session_open(cal.next_session(d)).to_pydatetime())))
        for d in cal.sessions_in_range(a, b)
    )


def select(days, observations, cutoff):
    import pios_core
    if (pios_core.API_VERSION != 1 or pios_core.__version__ not in ("0.28.2", "0.29.0", "0.30.0", "0.31.0")
            or not callable(getattr(pios_core, "pit_select", None))):
        raise RuntimeError("PIT requires pios_core 0.28.2/0.29.0/0.30.0/0.31.0 API 1")
    return pios_core.pit_select(list(days.values()), observations, micros(cutoff))


def price(value):
    n = Decimal(str(value))
    if not n.is_finite() or not Decimal("0.000001") <= n < 1000000 or n.as_tuple().exponent < -24:
        raise ValueError("invalid price")
    return format(n, "f")


def parse(symbol, raw, day):
    if symbol == "VIX":
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        if rows.fieldnames != ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]:
            raise ValueError("Cboe schema")
        target = datetime.fromisoformat(day).strftime("%m/%d/%Y")
        matches = [(r["OPEN"], r["CLOSE"]) for r in rows if r["DATE"] == target]
    else:
        chart = json.loads(raw, parse_float=Decimal, object_pairs_hook=unique)["chart"]
        result, = chart["result"]
        meta = result["meta"]
        if chart["error"] or (meta["symbol"], meta["currency"], meta["dataGranularity"]) != ("SPY", "USD", "1d"):
            raise ValueError("unexpected instrument")
        quote, = result["indicators"]["quote"]
        columns = ("open", "close", "high", "low", "volume")
        matches = []
        for ts, *values in zip(result["timestamp"], *(quote[k] for k in columns), strict=True):
            if datetime.fromtimestamp(ts, timezone.utc).date().isoformat() == day:
                matches.append(values)
    if not matches:
        return "STALE", None
    (op, close, *other), = matches
    bar = {"open": price(op), "close": price(close)}
    if symbol == "SPY":
        # Never substitute a later adjusted series for the source bar.
        high, low, volume = other
        if not isinstance(volume, int) or volume <= 0:
            raise ValueError("SPY volume")
        prices = [float(price(x)) for x in (op, close, high, low)]
        frame = pd.DataFrame([[*prices, volume]], columns=[k.title() for k in columns],
                             index=[pd.Timestamp(day)])
        if not apply_us_splits(frame.copy(), "SPY").equals(frame):
            raise ValueError("split review required")
    return "OBSERVED", bar


def path(name, backup=None):
    if backup is None:
        return safe(BASE / name, ROOT)
    if len(backup) != 64 or any(c not in "0123456789abcdef" for c in backup):
        raise ValueError("invalid backup id")
    return safe(ROOT / "output" / "pit-backups" / backup / name, ROOT)


def durable(file, body):
    with file.open("xb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())


def blob(body):
    key = digest(body)
    file = path(key + ".bin")
    if not file.exists():
        durable(file, body)
    if file.read_bytes() != body:
        raise ValueError("damaged object")
    return key


def load(key, backup=None):
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("invalid digest")
    body = path(key + ".bin", backup).read_bytes()
    if digest(body) != key:
        raise ValueError("PIT checksum")
    return body


def replay(head=None, *, backup=None):
    protocol()
    previous = None
    versions = {}
    events = []
    verified = set()
    for i, file in enumerate(sorted(path("", backup).glob("*.receipt")), 1):
        if file != path(f"{i:010}.receipt", backup):
            raise ValueError("receipt gap")
        raw = file.read_bytes()
        receipt = json.loads(raw, object_pairs_hook=unique)
        link = receipt.pop("sha256")
        if receipt["previous"] != previous or digest(encode(receipt)) != link:
            raise ValueError("PIT chain")
        event = json.loads(load(receipt["event"], backup), object_pairs_hook=unique)
        key = event["raw_sha256"]
        if key is not None and key not in verified:
            load(key, backup)
            verified.add(key)
        redirected = event["symbol"] == "VIX" and event["source"] == CBOE_CDN
        if event["protocol"] != HASH or not (redirected or event["source"] == FEEDS[event["symbol"]]):
            raise ValueError("PIT provenance")
        stored = receipt["committed_at"]
        times = [utc(event[k]) for k in ("started_at", "received_at", "validated_at")] + [utc(stored)]
        if times != sorted(times) or (events and times[0] < utc(events[-1]["committed_at"])):
            raise ValueError("PIT clock regression")
        if event["status"] == "OBSERVED":
            group = (event["session_date"], event["symbol"])
            old = versions.get(group)
            if old is None or old["bar"] != event["bar"]:
                versions[group] = dict(bar=event["bar"], revision=old["revision"]+1 if old else 1,
                                       first_seen_at=event["received_at"], version=link,
                                       supersedes=old["version"] if old else None)
            event.update(versions[group])
        events.append(dict(event, committed_at=stored, receipt=link))
        previous = link
    if (head is not None and previous != head) or (backup is not None and previous != backup):
        raise ValueError("PIT head mismatch")
    return events


def backup_archive():
    """Only copy objects reachable from the verified head, never cache databases."""
    events = replay()
    if not events:
        raise ValueError("empty archive")
    head = events[-1]["receipt"]
    path("", head).mkdir(parents=True, exist_ok=True)
    for i, event in enumerate(events, 1):
        name = f"{i:010}.receipt"
        receipt = path(name).read_bytes()
        for key in (json.loads(receipt)["event"], event["raw_sha256"]):
            if key is not None:
                target = path(key + ".bin", head)
                if not target.exists():
                    durable(target, load(key))
        if not path(name, head).exists():
            durable(path(name, head), receipt)
    if replay(backup=head) != events:
        raise ValueError("backup replay mismatch")
    return head


def capture(symbol, day, *, redirected=False):
    if redirected and symbol != "VIX":
        raise ValueError("unexpected redirect")
    events = replay()
    path("").mkdir(exist_ok=True, parents=True)
    start = now()
    if events and start < utc(events[-1]["committed_at"]):
        raise ValueError("clock regression")
    source = CBOE_CDN if redirected else FEEDS[symbol]
    raw = bar = code = None
    try:
        response = requests.get(source, timeout=(5, 25), allow_redirects=False,
                                headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    except requests.RequestException as exc:
        received = now()
        status = "NETWORK_ERROR"
        error = type(exc).__name__
    else:
        received = now()
        raw = blob(response.content)
        code = response.status_code
        status = "HTTP_ERROR"
        if (code in (301, 302, 307, 308) and symbol == "VIX" and not redirected
                and response.headers.get("Location") == CBOE_CDN):
            status = "REDIRECT"
        elif code == 200:
            try:
                status, bar = parse(symbol, response.content, day)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, OSError,
                    csv.Error, InvalidOperation):
                status = "INVALID"
    checked = now()
    event = dict(protocol=HASH, calendar="XNYS "+xc.__version__, session_date=day,
                 symbol=symbol, source=source, http=code, raw_sha256=raw, status=status,
                 finality="UNVERIFIED", published_at=None, bar=bar,
                 started_at=start.isoformat(), received_at=received.isoformat(),
                 validated_at=checked.isoformat())
    if status == "NETWORK_ERROR":
        event["error"] = error
    if status == "REDIRECT":
        event["location"] = CBOE_CDN
    key = blob(encode(event))
    stored = now()  # sampled only after both raw and validated event fsync
    if not start <= received <= checked <= stored:
        raise ValueError("clock regression")
    receipt = dict(previous=events[-1]["receipt"] if events else None,
                   event=key, committed_at=stored.isoformat())
    receipt["sha256"] = digest(encode(receipt))
    durable(path(f"{len(events)+1:010}.receipt"), encode(receipt))
    if status == "REDIRECT":
        return capture(symbol, day, redirected=True)
    return status


def collector_lock():
    from data.pios_validation_runs import writer
    path("collector.lock")
    return writer(path("collector"))


def collect(*, retry=False):
    with collector_lock():
        return _collect(retry)


def _collect(retry):
    protocol()
    at = now()
    days = grid((at - timedelta(days=15)).date(), at.date())
    select(days, [], at)
    day = max(d for d, (close, _) in days.items() if close < micros(at))
    attempts = {s: capture(s, day) for s in FEEDS}
    pending = [s for s, state in attempts.items() if state in ("NETWORK_ERROR", "STALE")]
    if retry and pending and micros(now() + timedelta(minutes=1)) < days[day][1]:
        time.sleep(60)
        for symbol in pending:
            if micros(now()) < days[day][1]:
                attempts[symbol] = capture(symbol, day)
    view = report(day, day, now())
    return {"session": day, "attempts": attempts, "head": view["attempts"][-1]["receipt"],
            "timely": {s: view["coverage"][day][s] is not None for s in FEEDS}}


def report(first, last, cutoff, *, required_receipt=None):
    days = grid(first, last)
    events = replay()
    # An older checkpoint may precede the requested day or newer valid appends.
    if required_receipt is not None and not any(
            e["receipt"] == required_receipt and utc(e["committed_at"]) <= cutoff for e in events):
        raise ValueError("PIT checkpoint receipt missing")
    index = {day: i for i, day in enumerate(days)}
    rows = []
    observations = []
    for e in events:
        day = e["session_date"]
        if day not in days or utc(e["committed_at"]) > cutoff:
            continue
        if e["calendar"] != "XNYS "+xc.__version__:
            raise ValueError("calendar version conflict")
        if e["status"] == "OBSERVED":
            rows.append(e)
            observations.append((index[day], int(e["symbol"] == "SPY"),
                                 *(micros(utc(e[k])) for k in
                                   ("started_at", "received_at", "validated_at", "committed_at"))))
    coverage = {}
    for day, (v, s, pair, status) in zip(days, select(days, observations, cutoff), strict=True):
        coverage[day] = dict(VIX=rows[v] if v is not None else None,
                             SPY=rows[s] if s is not None else None, adjacent_complete=pair,
                             deadline=(EPOCH + timedelta(microseconds=days[day][1])).isoformat(),
                             status=dict(zip(FEEDS, status, strict=True)))
    return dict(level="LOCAL_RECEIPT_ONLY", protocol=HASH, cutoff=cutoff.isoformat(),
                coverage=coverage, attempts=[e for e in events if e["session_date"] in days
                                            and utc(e["committed_at"]) <= cutoff])
