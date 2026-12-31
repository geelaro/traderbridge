"""Offline XNYS snapshot. No provider or account dependencies."""
import csv
import hashlib
import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

import exchange_calendars as xc

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'output/r18'
SPEC = ROOT/'docs/pios/r18/PIOS-R18-AD-Codex.md'
CONFIG = SPEC.with_name('protocol.v1.json')
HASH = '8be3d65e026c4312ed9e27e9cdf0d56af53d5af48976a1e7e6fed33ca871de6e'
RULES = '937160191f67dce490b9f3182209d297cb2ad7037e79c6fb6ae845d29345ee23'
END = '2026-12-28'


def digest(b):
    return hashlib.sha256(b).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def unique(items):
    if len(dict(items)) != len(items):
        raise ValueError('duplicate key')
    return dict(items)


def protocol(path=CONFIG):
    obj = json.loads(Path(path).read_bytes(), object_pairs_hook=unique)
    if digest(encode(obj)) != HASH or digest(SPEC.read_bytes()) != RULES:
        raise ValueError('frozen version conflict')
    return obj


def safe(path, root=None):
    root=root or BASE
    p = Path(path).absolute()
    if not p.is_relative_to(root) or p == root or p.resolve() != p or '..' in p.parts:
        raise ValueError('outside research directory or alias')
    for x in [p,*p.parents]:
        if x.is_symlink() or (x.is_file() and x.stat().st_nlink != 1):
            raise ValueError('link')
    return p


def fresh(path):
    p = safe(path)
    p.mkdir(parents=True)
    return p


def table(path, rows):
    with path.open('x', newline='', encoding='utf8') as f:
        w = csv.DictWriter(f, fieldnames=dict.fromkeys(k for r in rows for k in r))
        w.writeheader()
        w.writerows(rows)


def utc(t):
    dt = datetime.fromisoformat(t.replace('Z','+00:00'))
    if dt.tzinfo is None:
        raise ValueError('timezone required')
    return dt.astimezone(timezone.utc)


@lru_cache
def sessions():
    c = xc.get_calendar('XNYS',start='1990-01-01',end='2026-12-31')
    return {str(i.date()):(o.isoformat(),cl.isoformat())
            for i,o,cl in c.schedule.loc[:END,['open','close']].itertuples()}


def latest(rows,cutoff):
    out = {}
    seen = set()
    for d,x,t in rows:
        at = utc(t)
        if at > cutoff:
            continue
        if (d,at) in seen:
            raise ValueError('duplicate VIX version')
        seen.add((d,at))
        if d not in out or at > utc(out[d][1]):
            out[d] = x,at.isoformat()
    return out


def price(x):
    if x is not None:
        n = Decimal(str(x))
        if n.is_finite() and 0 < n < 1000000:
            n = n.quantize(Decimal('.000001'),rounding=ROUND_HALF_UP)
            if n:
                return format(n,'f')


def inspect_rows(spy,vix,synthetic,strict=False):
    cal = sessions()
    days = list(cal)
    rows = []
    previous = None
    for i,d in enumerate(days):
        opening,closing = cal[d]
        nxt = cal[days[i+1]][0] if i+1<len(days) else None
        issues = []
        o=h=l=c=volume=src=None
        if d not in spy:
            issues.append('SPY_ABSENT')
        elif spy[d] is None:
            issues.append('SPY_DUPLICATE')
        else:
            *ohlc,volume,src=spy[d]
            if (src=='test') != synthetic:
                raise ValueError('fixture/source mismatch')
            if src not in ('test','futu','sina_us','yahoo_chart','tencent','yahoo','yfinance'):
                issues.append('UNKNOWN_SOURCE')
            o,h,l,c=map(price,ohlc)
            if not all([o,h,l,c]) or not 0 <= (volume if volume is not None else -1) < 1e18:
                issues.append('INVALID')
            if c and h and l and not (Decimal(l)<=min(Decimal(o or c),Decimal(c))<=max(Decimal(o or c),Decimal(c))<=Decimal(h)):
                issues.append('INVALID_SCALE')
            if previous and c and not Decimal('.6') < Decimal(c)/Decimal(previous) < Decimal('1.5'):
                issues.append('CHECK_SPLIT')
        previous=c
        v,t=vix.get(d,(None,None))
        if not price(v):
            issues.append('VIX_INVALID' if d in vix else 'VIX_ABSENT')
            v=None
        elif strict and (not nxt or not utc(closing)<utc(t)<utc(nxt)):
            v=None
            issues.append('LATE')
        rows.append(dict(day=d,expected=1,open=o,high=h,low=l,close=c,volume=volume,source=src,
                         vix=str(v) if v else None,observed=t,vix_source=('fixture' if synthetic else 'Cboe') if t else None,
                         regular_open=opening,regular_close=closing,next_open=nxt,dividend=None,
                         issue='|'.join(issues),valid=int(not issues)))
    def summary(part):
        return dict(first=part[0]['day'],last=part[-1]['day'],expected=len(part),
                    valid=sum(x['valid'] for x in part),opens=sum(bool(x['open']) for x in part),
                    closes=sum(bool(x['close']) for x in part),vix=sum(bool(x['vix']) for x in part))
    p=protocol()
    stress=[]
    for start,end in p['calendar']['stress_months']:
        part=[x for x in rows if start<=x['day'][:7]<=end]
        j=days.index(part[0]['day'])
        stress.append(dict(**summary(part),warmup_valid=sum(x['valid'] for x in rows[j-200:j])))
    known=p['calendar']['known_spy_gaps_to_verify']
    main=summary(rows[-1260:])
    return rows,dict(**main,stress=stress,mode='PRICE_ONLY',status='DATA_INSUFFICIENT',
                     wrong_session=sorted((set(spy)|set(vix))-set(cal)),
                     historical_gaps=[d for d in days if d>='2006-12-29' and d not in spy],
                     repairs={d:rows[days.index(d)] for d in known if d in spy},
                     full_history_peak_verified=False,warmup=summary(rows[-2520:-1260]),
                     source_counts={str(k):sum(x['source']==k for x in rows[-1260:]) for k in set(x['source'] for x in rows[-1260:])},
                     folds=[[days[-1261+i] for i in f] for f in p['walk_forward']['folds']])


def stamp(paths):
    return [(p.stat().st_size,p.stat().st_mtime_ns) if p.exists() else None
            for x in paths for p in (x,Path(str(x)+'-wal'))]


def read(path,sql,start):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        table_name=sql.split(' FROM ')[1].split()[0]
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'",(table_name,)).fetchone():
            raise ValueError('unexpected schema')
        return list(db.execute(sql,(start,END)))


def audit(cache_db,vix_db,as_of,output_dir,synthetic=False):
    protocol()
    if as_of!=END:
        raise ValueError('cutoff')
    paths=[Path(x).absolute() for x in (cache_db,vix_db)]
    expected=[ROOT/'trading_data.db',ROOT/'trading_data.db.vix.db']
    if synthetic:
        expected=[safe(paths[0]).parent/name for name in ('fixture.db','fixture.vix.db')]
    if paths!=expected:
        raise ValueError('unapproved source')
    for x in paths:
        safe(x,BASE if synthetic else ROOT)
        if not x.is_file():
            raise FileNotFoundError(x.name)
        for suffix in ('-wal','-shm','-journal'):
            safe(str(x)+suffix,BASE if synthetic else ROOT)
    before=stamp(paths)
    cutoff=datetime.now(timezone.utc)
    spy={}
    for d,*row in read(paths[0],"SELECT date,open,high,low,close,volume,source FROM ohlcv_daily WHERE symbol='SPY' AND date BETWEEN ? AND ? ORDER BY date",'2006-12-29'):
        spy[d]=row if d not in spy else None
    vtime=datetime.now(timezone.utc)
    v=latest(read(paths[1],"SELECT day,close,observed FROM observations WHERE day BETWEEN ? AND ? ORDER BY day,observed",'1990-01-01'),cutoff)
    if before!=stamp(paths):
        raise ValueError('source changed')
    rows,m=inspect_rows(spy,v,synthetic)
    out=fresh(output_dir)
    raw=encode(rows)
    (out/'market.json').write_bytes(raw)
    table(out/'coverage.csv',rows)
    table(out/'gaps.csv',[x for x in rows if x['issue']])
    m.update(snapshot_cutoff=cutoff.isoformat(),vix_read_at=vtime.isoformat(),source_versions=before,
             content_sha256=digest(raw),protocol_hash=HASH,rules_hash=RULES,calendar='XNYS '+xc.__version__,
             timezone='America/New_York',as_of=END,level='L0' if synthetic else 'L1',
             availability='assumed after close before next open, SPY PIT unavailable',
             split='cache scale unverified',dividends='unknown',fallback=False,
             commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip())
    m['snapshot_id']=digest(encode(m))
    (out/'manifest.json').write_bytes(encode(m))
    print(m['snapshot_id'],m['first'],m['valid'],m['source_counts'],m['historical_gaps'][:10])
