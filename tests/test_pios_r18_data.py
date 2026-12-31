from data.pios_validation_snapshot import sessions, inspect_rows, latest
from datetime import datetime, timezone


def sample():
    cal = sessions()
    spy = {d: (100,101,99,100,1,'test') for d in cal if d >= '2006-12-29'}
    vix = {d: ('21','2026-12-29T00:00:00+00:00') for d in cal}
    return cal, spy, vix


def test_D01():
    cal,s,v = sample()
    rows,m = inspect_rows(s,v,True)
    assert m['expected']==m['valid']==1260
    assert rows[-1]['day']=='2026-12-28' and rows[-1260]['day']==list(cal)[-1260]


def test_D02():
    cal,s,v=sample()
    d=list(cal)[-500]
    s[d]=(100,101,99,None,1,'test')
    r,m=inspect_rows(s,v,True)
    assert m['valid']==1259 and m['expected']==1260 and m['status']=='DATA_INSUFFICIENT'
    assert r[-500]['day']==d and 'INVALID' in r[-500]['issue']


def test_D05():
    d='2026-12-24'
    versions=[(d,21,'2026-12-24T19:00:00Z'),(d,15,'2026-12-24T18:00:00-05:00')]
    assert latest(versions,datetime(2026,12,24,22,tzinfo=timezone.utc))[d][0]==21
    _,s,v=sample()
    assert inspect_rows(s,v,True,strict=True)[0][-2]['vix'] is None


def test_D06():
    cal,s,v=sample()
    gaps=['2009-08-11','2015-04-09']
    for d in gaps:
        del s[d]
    old,m=inspect_rows(s,v,True)
    for d in gaps:
        s[d]=(100,101,99,100,1,'test')
    new,n=inspect_rows(s,v,True)
    assert m['historical_gaps']==gaps and not n['historical_gaps']
    assert old!=new and n['repairs'][gaps[0]]['source']=='test'
    assert not m['full_history_peak_verified']


def test_D07():
    cal,s,v=sample()
    a,b,c=list(cal)[-3:]
    s[a]=(0,1,2,3,1,'test')
    s[b]=(100,101,99,100,-1,'test')
    s[c]=None
    s['2026-12-25']=s[a]
    r,m=inspect_rows(s,v,True)
    assert all('INVALID' in x['issue'] for x in r[-3:-1])
    assert 'DUPLICATE' in r[-1]['issue'] and '2026-12-25' in m['wrong_session']
    assert m['mode']=='PRICE_ONLY' and r[-1]['dividend'] is None


def test_D08():
    cal,s,v=sample()
    assert '2026-12-25' not in cal and '18:00' in cal['2026-12-24'][1]
    assert '13:30' in cal['2026-07-01'][0] and '14:30' in cal['2026-12-28'][0]
    v['2026-12-24']=('19','2026-12-24T19:00:00+00:00')
    r,_=inspect_rows(s,v,True,strict=True)
    assert r[-2]['vix']=='19' and r[-2]['next_open']==cal['2026-12-28'][0]
    assert 'LATE' in r[-3]['issue']


def test_D09():
    cal,s,v=sample()
    del s['2007-09-04']
    r,m=inspect_rows(s,v,True)
    assert r[0]['day'].startswith('1990') and not r[0]['close']
    a,b,c=m['stress']
    assert a['warmup_valid']<200 and b['warmup_valid']==200
    assert all(x['valid']==x['expected'] for x in [a,b,c])


def test_D05_strict_keeps_eligible_revision():
    day='2026-12-24'
    versions=[(day,26,'2026-12-24T19:00:00Z'),(day,16,'2026-12-28T14:31:00Z')]
    cutoff=datetime(2026,12,31,tzinfo=timezone.utc)
    assert latest(versions,cutoff)[day][0]==16
    assert latest(versions,cutoff,strict=True)[day][0]==26
    assert latest(versions[1:],cutoff,strict=True)[day][0] is None


def test_D07_invalid_volume_and_open_separate():
    cal,s,v=sample()
    a,b,c=list(cal)[-3:]
    s[a]=(None,101,99,100,-1,'test')
    s[b]=(0,101,99,100,1,'test')
    s[c]=(100,101,99,100,'bad','test')
    rows,m=inspect_rows(s,v,True)
    assert 'VOLUME' in rows[-3]['issue'] and rows[-2]['issue']=='INVALID_OPEN'
    assert 'VOLUME' in rows[-1]['issue'] and m['valid']==1257


def test_D06_repair_preserves_prior_artifacts(tmp_path,monkeypatch):
    import sqlite3
    import json
    from data import pios_validation_snapshot as snap
    monkeypatch.setattr(snap,'BASE',tmp_path)
    src=tmp_path/'sources'
    src.mkdir()
    a,b=src/'fixture.db',src/'fixture.vix.db'
    with sqlite3.connect(a) as c,sqlite3.connect(b) as d:
        c.execute('create table ohlcv_daily(symbol,date,open,high,low,close,volume,source)')
        d.execute('create table observations(day,close,observed)')
        c.commit()
        d.commit()
        snap.audit(a,b,snap.END,tmp_path/'old',True)
        old=(tmp_path/'old/manifest.json').read_bytes()
        c.executemany("insert into ohlcv_daily values('SPY',?,100,100,100,100,1,'test')",
                      [('2009-08-11',),('2015-04-09',)])
        c.commit()
        snap.audit(a,b,snap.END,tmp_path/'new',True)
        new=json.loads((tmp_path/'new/manifest.json').read_bytes())
        assert new['content_sha256']!=json.loads(old)['content_sha256']
        assert (tmp_path/'old/manifest.json').read_bytes()==old
        assert set(new['repairs'])=={'2009-08-11','2015-04-09'}
        assert not new['full_history_peak_verified']


def test_D08_terminal_deadline_uses_calendar_only():
    _,s,v=sample()
    t='2026-12-29T12:42:15+00:00'
    final=latest([('2026-12-28','15',t)],datetime(2026,12,31,tzinfo=timezone.utc),strict=True)
    assert final['2026-12-28'][0]=='15'
    rows,_=inspect_rows(s,final,True,strict=True)
    assert rows[-1]['day']=='2026-12-28'
    assert rows[-1]['vix']=='15' and rows[-1]['next_open']=='2026-12-29T14:30:00+00:00'
