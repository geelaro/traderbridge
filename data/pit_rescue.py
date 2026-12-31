"""Read-only recovery of market fields. No promotion into forward observations."""
from decimal import Decimal
from pathlib import Path

from data.pios_validation_snapshot import (ROOT, END, HASH, protocol, digest, encode,
                                           safe, sessions, stamp, read, utc)
from data.pit_archive import durable, grid, micros, now, select


def recover():
    protocol()
    sources = [ROOT / "trading_data.db", ROOT / "trading_data.db.vix.db"]
    for source in sources:
        if not safe(source, ROOT).is_file():
            raise FileNotFoundError(source.name)
        for suffix in ("-wal", "-shm", "-journal"):
            safe(Path(str(source)+suffix), ROOT)
    first = list(sessions())[-1260]
    days = grid(first, END)
    if list(days) != list(sessions())[-1260:]:
        raise ValueError("calendar mismatch")
    before = stamp(sources)
    cutoff = now()
    bars = read(sources[0], "SELECT date,symbol,open,close,source FROM ohlcv_daily "
                "WHERE symbol IN ('^VIX','SPY') AND date BETWEEN ? AND ? ORDER BY date,symbol", first)
    archive = read(sources[0], "SELECT scan_date,recorded_at,json_extract(payload,'$.vix'),"
                   "json_extract(payload,'$.vix_eod_as_of'),json_extract(payload,'$.vix_source') "
                   "FROM market_state_history WHERE scan_date BETWEEN ? AND ? ORDER BY scan_date", first)
    records = read(sources[1], "SELECT day,close,observed FROM observations "
                   "WHERE day BETWEEN ? AND ? ORDER BY day,observed", first)
    if stamp(sources) != before:
        raise ValueError("source changed during rescue")
    cache = {}
    for day, symbol, op, close, source in bars:
        if day not in days:
            continue
        if (day, symbol) in cache or not source or source == "test":
            raise ValueError("unexpected market source")
        cache[day, symbol] = dict(open=str(op), close=str(close), source=source)
    index = {day: i for i, day in enumerate(days)}
    events = []
    latest = {}
    for day, value, observed in records:
        t = utc(observed)
        if day in days and t <= cutoff:
            if day not in latest or t > latest[day][0]:
                latest[day] = t, value
            events.append((index[day], 0, *([micros(t)]*4)))
    clues = {}
    for day, stamp_utc, value, as_of, source in archive:
        if day not in days:
            continue
        status = "UNVERIFIED"
        if as_of != day:
            status = "STALE"
        elif (source == "eod" and value is not None and day in latest
              and Decimal(str(value)) == Decimal(latest[day][1])):
            t = micros(utc(stamp_utc+"+00:00"))
            events.append((index[day], 1, *([t]*4)))
        clues[day] = dict(as_of=as_of, recorded_utc=stamp_utc, source=source,
                          value=str(value), status=status)
    rows = []
    for day, (valid, clue, _, _) in zip(days, select(days, events, cutoff), strict=True):
        if clue is not None:
            clues[day]["status"] = "CORROBORATION_ONLY"
        vix = cache.get((day, "^VIX"))
        different = bool(vix and day in latest and
                         Decimal(vix["close"]) != Decimal(latest[day][1]))
        rows.append(dict(day=day, spy=cache.get((day, "SPY")), vix=vix, conflict=different,
                         timely=valid is not None, archive=clues.get(day)))
    evidence = encode(dict(level="HISTORICAL_EVIDENCE_ONLY", protocol=HASH, cutoff=cutoff.isoformat(),
                           observations=records, rows=rows, source_stamp=before))
    key = digest(evidence)
    folder = safe(ROOT / "output" / "pit-history" / key, ROOT)
    folder.mkdir(parents=True)
    durable(folder / "market.json", evidence)
    return dict(sha256=key, days=len(rows), timely=sum(r["timely"] for r in rows),
                spy=sum(bool(r["spy"]) for r in rows), vix=sum(bool(r["vix"]) for r in rows),
                conflicts=[r["day"] for r in rows if r["conflict"]],
                additional_clues=[r["day"] for r in rows if not r["timely"] and
                                  (r["archive"] or {}).get("status") == "CORROBORATION_ONLY"],
                stale=[d for d, c in clues.items() if c["status"] == "STALE"])
