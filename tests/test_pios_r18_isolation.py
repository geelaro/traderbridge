import json
import sqlite3
import sys
from functools import partial
from analysis.pios_validation import assess
from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from pathlib import Path

import pytest
from data import pios_validation_runs as db
from data import pios_validation_snapshot as snap
from analysis.pios_validation import native


def fixture(i=1):
    return dict(name='U.C1.P0',index=i,day='2026-01-01',nav=100,fee=5)


def calc():
    return 'economic',[fixture()],[fixture()],[dict(period='OOS',name='U.C1.P0')],{'U':{'evidence_status':'DATA_INSUFFICIENT'}}


@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.setattr(snap,'BASE',tmp_path)
    return tmp_path/'run'/'r18.db'


def submit(store,fn=calc):
    return db.execute(store,{'level':'L0','protocol':snap.HASH},fn)


def test_P01(store):
    with ThreadPoolExecutor(4) as pool:
        ids=list(pool.map(lambda _:submit(store),range(4)))
    assert len(set(ids+[submit(store)]))==1
    x=db.status(store,ids[0])
    assert x['economic']=='economic' and x['counts']['decision_events']==1
    assert x['counts']['observations']==1 and x['counts']['attempt']==1
    with pytest.raises(ValueError):
        db.execute(store,{'protocol':'changed'},calc)


def test_P02(store,monkeypatch):
    with pytest.raises(KeyboardInterrupt):
        submit(store,lambda:(_ for _ in ()).throw(KeyboardInterrupt()))
    for core in [None,type('Core',(),{'API_VERSION':2})]:
        with monkeypatch.context() as ctx:
            ctx.setitem(sys.modules,'pios_core',core)
            with pytest.raises((ImportError,RuntimeError)):
                submit(store,native)
    key=submit(store)
    r=db.status(store,key)
    assert r['attempts']==['INTERRUPTED','BLOCKED','BLOCKED','PASS']
    assert r['counts']['decision_events']==1


def test_P03(store,monkeypatch):
    import socket
    import ast
    root=store.parent.parent
    cache,vix,owner=[root/k for k in ('fixture.db','fixture.vix.db','owner.db')]
    owner.write_bytes(b'forbidden')
    with sqlite3.connect(cache) as c:
        c.execute('create table ohlcv_daily(symbol,date,open,high,low,close,volume,source)')
        c.execute("insert into ohlcv_daily values('SPY','2026-12-28',100,100,100,100,1,'test')")
        c.execute('create table order_log(secret)')
    with sqlite3.connect(vix) as c:
        c.execute('create table observations(day,close,observed)')
    before=[x.read_bytes() for x in [cache,vix,owner]]
    sql=[]
    connect=sqlite3.connect
    def guard(url,**kw):
        assert url in [x.as_uri()+'?mode=ro' for x in (cache,vix)]
        c=connect(url,**kw)
        c.set_trace_callback(sql.append)
        return c
    monkeypatch.setattr(sqlite3,'connect',guard)
    monkeypatch.setattr(socket,'socket',lambda *a,**k:pytest.fail('network'))
    snap.audit(cache,vix,snap.END,root/'out',True)
    for f in [owner,cache]:
        with pytest.raises(ValueError):
            snap.audit(f,vix,snap.END,root/'bad')
    assert before==[x.read_bytes() for x in [cache,vix,owner]]
    assert sql.count('PRAGMA query_only=ON')==2 and not any('order_log' in x for x in sql)
    for f in ['scripts/pios_r18.py','analysis/pios_validation.py','data/pios_validation_runs.py','data/pios_validation_snapshot.py']:
        src=(snap.ROOT/f).read_text(encoding='utf8')
        for n in ast.walk(ast.parse(src)):
            if isinstance(n,(ast.Import,ast.ImportFrom)):
                modules=[n.module] if isinstance(n,ast.ImportFrom) else [a.name for a in n.names]
                assert all(x.split('.')[0] not in {'broker','live','requests','socket','httpx','httpx2','api'} for x in modules)
        assert not any(k in src for k in ['watchlist.toml','submit_order','kill_switch','account_ledger','utils.notify','schtasks'])


def test_P04(store):
    key=submit(store)
    before=store.read_bytes()
    assert db.status(store,key)==db.status(store,key)
    assert submit(store)==key and store.read_bytes()==before
    for f in [store.parent/'owner.db',store.parent.parent.parent/'r18.db']:
        with pytest.raises(ValueError):
            submit(f)
    with pytest.raises(ValueError):
        partial(db.append,assess=assess)(store,key,{'synthetic':False,'rows':[]})
    result=partial(db.append,assess=assess)(store,key,{'synthetic':True,'rows':[]})
    assert result['reason']=='DATA_BLOCKED' and result==partial(db.append,assess=assess)(store,key,{'synthetic':True,'rows':[]})
    assert db.status(store,key)['counts']['status_events']==1


def samples(n):
    return [dict(day=(date(2027,1,1)+timedelta(days=i)).isoformat(),p=.001*(-1)**i,
                 b0=.001*(-1)**i+.0002,b2=.001*(-1)**i+.0001,rf=0.,trade=100000,cost=50 if i<59 else 60,
                 turnover=.01,signal=True) for i in range(n)]


def test_P05(store):
    key=submit(store)
    def add(n):
        return partial(db.append,assess=assess)(store,key,dict(synthetic=True,rows=samples(n)))
    assert assess([dict(r,cost=60) for r in samples(62)])['state']=='REVIEW_REQUIRED'
    assert add(62)['state']=='NOT_ENOUGH_OBSERVATIONS'
    r=add(126)
    assert r['state']=='REVIEW_REQUIRED' and r['cost_review']
    assert add(252)['state']=='INVALIDATED'
    assert add(253)['state']=='INVALIDATED'
    assert assess(samples(10),falsified=True)['state']=='INVALIDATED'
    assert assess(samples(10),risk=True)['state']=='REVIEW_REQUIRED'
    with pytest.raises(ValueError):
        partial(db.resume,assess=assess)(store,key,{},samples(1))
    independent=store.parent.parent/'proof'/'recomputed'/'r18.db'
    assert submit(independent)==key
    proof=independent.parent.parent/'verification.json'
    proof.write_bytes(snap.encode(dict(economic='economic',consistent=True,run_id=key,tables=db.table_hashes(independent))))
    req=dict(version='v2',repair='new inputs',confirmed=True,replay=str(proof))
    new=samples(1)
    new[0]['day']='2029-01-03'
    assert partial(db.resume,assess=assess)(store,key,req,new)['state']=='NOT_ENOUGH_OBSERVATIONS'
    assert db.status(store,key)['counts']['status_events']==5
    assert db.status(store,key)['meta']['protocol']==snap.HASH


def test_P06(store):
    with pytest.raises(ValueError):
        submit(store,lambda:(_ for _ in ()).throw(ValueError('invalid')))
    key=submit(store)
    restored=store.parent.parent/'restore'/'r18.db'
    db.backup(store,restored)
    r=db.status(restored,key)
    assert r==db.status(store,key)
    assert r['attempts']==['FAIL','PASS'] and r['gates']['U']['evidence_status']=='DATA_INSUFFICIENT'
    assert r['meta']['protocol']==snap.HASH and r['monitor']=='NOT_RUN'
    with pytest.raises(ValueError):
        db.status(store,'unknown')


def test_W04_identity(store):
    from analysis.pios_validation import matrix
    p=snap.protocol()
    key=submit(store)
    for group,field,value in [('rules','hi',22),('costs','primary','C0')]:
        altered={**p,group:dict(p[group],**{field:value})}
        other=snap.digest(snap.encode(altered))
        with pytest.raises(ValueError):
            db.execute(store,{'protocol':other,'level':'L0'},calc)
        assert matrix(altered,other)[0]['child']!=matrix(p,snap.HASH)[0]['child']
    assert db.status(store,key)['counts']['experiment']==1


def test_monitor_thresholds(store):
    flat=[dict(r,cost=None,trade=0) for r in samples(252)]
    assert assess(flat)['state']=='NOT_ENOUGH_OBSERVATIONS'
    assert assess(flat)['windows']['252']['costs'] is None
    assert assess([dict(flat[0],nav=0)])['engineering_status']=='FAIL'
    high=[dict(x,cost=50,b0=x['p']-.0002,b2=x['p']+.0001) for x in samples(252)]
    assert assess(high[:126])['state']=='PROSPECTIVE_OBSERVING'
    assert assess(high)['state']=='INVALIDATED'
    for r in [dict(day='2026-12-30'),dict(day='2099-01-02')]:
        with pytest.raises(ValueError):
            db.validate([r],False)


def test_reject_aliased_sources(store):
    root=store.parent.parent
    sentinel=root/'owner.db'
    sentinel.write_bytes(b'never open')
    alias=root/'fixture.db'
    alias.hardlink_to(sentinel)
    with pytest.raises(ValueError):
        snap.audit(alias,root/'fixture.vix.db',snap.END,root/'out',True)
    assert sentinel.read_bytes()==b'never open'


def test_P05_reject_fake_replay_and_stale_confirmation(store):
    key=submit(store)
    req=dict(synthetic=True,rows=samples(126))
    assert db.append(store,key,req,assess)['state']=='REVIEW_REQUIRED'
    new=[dict(samples(1)[0],day='2030-01-02')]
    with pytest.raises(ValueError):
        db.resume(store,key,dict(version='v2',repair='done',confirmed=True,replay='a'*64),new,assess)
    db.append(store,key,dict(synthetic=True,rows=samples(252)),assess)
    assert db.append(store,key,req,assess)['state']=='INVALIDATED'
    assert db.status(store,key)['counts']['status_events']==2


def test_P05_batched_windows_and_unknown_cost():
    data=[dict(x,cost=None) for x in samples(126)]
    assert assess(data)['cost_review'] is None
    # First 126 are adverse. A later strong window cannot silently resume.
    later=[dict(x,cost=None,p=x['b0']+.002) for x in samples(189)[126:]]
    assert assess(data+later)['state']=='REVIEW_REQUIRED'
    assert assess([dict(samples(1)[0],trade=1.25)])['engineering_status']=='FAIL'


def test_P04_invalid_output_no_side_effects(store):
    foreign=store.parent
    foreign.mkdir()
    (foreign/'manifest.json').write_text('{}')
    before=list(foreign.iterdir())
    with pytest.raises(ValueError):
        submit(store)
    assert list(foreign.iterdir())==before
    with pytest.raises(ValueError):
        snap.fresh(foreign/'nested')


def test_P03_wal_and_source_changed(store,monkeypatch):
    root=store.parent.parent
    src=root/'src'
    src.mkdir()
    a,b=src/'fixture.db',src/'fixture.vix.db'
    from contextlib import closing
    with closing(sqlite3.connect(a)) as c, closing(sqlite3.connect(b)) as v:
        c.execute('pragma journal_mode=WAL')
        c.execute('create table ohlcv_daily(symbol,date,open,high,low,close,volume,source)')
        c.execute("insert into ohlcv_daily values('SPY','2026-12-28',100,100,100,100,1,'test')")
        c.commit()
        v.execute('create table observations(day,close,observed)')
        v.execute("insert into observations values('2026-12-28',21,'2026-12-28T22:00:00Z')")
        v.commit()
        snap.audit(a,b,snap.END,root/'snapshot',True)
        assert json.loads((root/'snapshot/market.json').read_bytes())[-1]['close']=='100.000000'
        orig=snap.read
        def changing(*args):
            out=orig(*args)
            c.execute('update ohlcv_daily set close=99')
            c.commit()
            return out
        monkeypatch.setattr(snap,'read',changing)
        with pytest.raises(ValueError,match='source changed'):
            snap.audit(a,b,snap.END,root/'changed',True)
        assert not (root/'changed').exists()


def test_D05_reject_claimed_pit_and_future_timestamp(store):
    from scripts.pios_r18 import inputs
    root=store.parent.parent
    data=[dict(day=d,source='tencent',vix_source='Cboe',observed='2030-01-01T00:00:00Z') for d in snap.sessions()]
    raw=snap.encode(data)
    (root/'market.json').write_bytes(raw)
    for level in ['L1','L2']:
        m=dict(level=level,protocol_hash=snap.HASH,rules_hash=snap.RULES,as_of=snap.END,
               content_sha256=snap.digest(raw),snapshot_cutoff='2026-12-31T01:00:00Z')
        m['snapshot_id']=snap.digest(snap.encode(m))
        (root/'manifest.json').write_bytes(snap.encode(m))
        with pytest.raises(ValueError):
            inputs(root/'manifest.json',snap.CONFIG)


def test_P06_cli_replay_from_backup_after_source_removed(store):
    """Exercise actual frozen matrix and storage, including a non-flat market."""
    import math
    from contextlib import closing
    from scripts.pios_r18 import run,replay,show
    root=store.parent.parent
    a,b=root/'fixture.db',root/'fixture.vix.db'
    with closing(sqlite3.connect(a)) as c,closing(sqlite3.connect(b)) as v:
        c.execute('create table ohlcv_daily(symbol,date,open,high,low,close,volume,source)')
        v.execute('create table observations(day,close,observed)')
        for i,d in enumerate(list(snap.sessions())[-1260:]):
            p=round(100+10*math.sin(i/20),5)
            c.execute("insert into ohlcv_daily values('SPY',?,?,?,?,?,1,'test')",(d,p,p+1,p-1,p))
            v.execute("insert into observations values(?,?,'2026-12-29T15:00:00Z')",(d,15 if i%30<5 else 21))
        c.commit()
        v.commit()
    # Synthetic input directory and outputs must be separate.
    snap.audit(a,b,snap.END,root/'snap',True)
    a.rename(root/'market-offline.db')
    b.rename(root/'vix-offline.db')
    m=root/'snap/manifest.json'
    key=run(m,snap.CONFIG,store.parent)
    assert key==run(m,snap.CONFIG,store.parent)
    original=db.status(store,key)
    assert original['counts']['attempt']==1
    assert original['counts']['observations']==142*631
    assert original['gates']['L']['evidence_status']=='DATA_INSUFFICIENT'
    assert original['gates']['U']['checks']['locked']['value']==252
    assert 'SYNTHETIC' in original['gates']['U']['checks']['complete']['reason']
    import csv
    from analysis.pios_validation import statistics
    with (store.parent/'daily_nav.csv').open() as f:
        rr=[x for x in csv.DictReader(f) if x['name'] in ('U.C1.P0.cash_pct_pa_4','U.C1.B0') and x['ret']]
    rf=[float(x['rf']) for x in rr if x['name'].startswith('U.C1.P0')]
    base=statistics([float(x['ret']) for x in rr if x['name']=='U.C1.B0'],rf)
    with (store.parent/'metrics.csv').open() as f:
        metric=next(x for x in csv.DictReader(f) if x['name']=='U.C1.P0.cash_pct_pa_4' and x['period']=='OOS')
    assert float(metric['dSharpe_B0'])==pytest.approx(float(metric['sharpe'])-base['sharpe'])
    before=snap.digest(store.read_bytes())
    show(key,store)
    assert snap.digest(store.read_bytes())==before
    out=root/'verified'
    replay(key,store,out)
    assert json.loads((out/'verification.json').read_bytes())['consistent']
    for name in ['daily_nav.csv','events.csv','metrics.csv','gate_report.json','bootstrap.json']:
        assert (store.parent/name).read_bytes()==(out/'recomputed'/name).read_bytes()
    for name in ('manifest.json','market.json','registered.json','protocol.json',snap.SPEC.name):
        assert (out/'restore'/name).read_bytes()==(out/'backup'/name).read_bytes()==(store.parent/name).read_bytes()
    db.verify_resume(store,key,out/'verification.json')
    with sqlite3.connect(out/'recomputed/r18.db') as conn:
        conn.execute("UPDATE observations SET i=9999 WHERE i=630 AND name='L.C1.P0'")
    with pytest.raises(ValueError):
        db.verify_resume(store,key,out/'verification.json')


def test_P05_hard_constraints_and_late_input(store):
    key=submit(store)
    for k,v in [('gross_bp',10001),('new_debt',1)]:
        assert assess([dict(samples(1)[0],**{k:v})])['state']=='REVIEW_REQUIRED'
    real=store.parent.parent/'separate'/'r18.db'
    other=db.execute(real,dict(level='L1',protocol=snap.HASH),calc)
    result=db.append(real,other,dict(synthetic=False,rows=[dict(samples(1)[0],day='2026-12-31')]),assess)
    assert result['reason']=='DATA_BLOCKED' and result['level']=='NOT_RUN'
    assert db.status(store,key)['counts']['status_events']==0
