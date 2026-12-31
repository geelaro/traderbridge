"""Dedicated research store, serialized writers and immutable event identities."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager,closing
from datetime import datetime,timezone

from data.pios_validation_snapshot import safe,digest,encode,utc


TABLES=('experiment','run','attempt','observations','decision_events','metrics','status_events')
APP=180004
DDL="""
CREATE TABLE experiment(id TEXT PRIMARY KEY,meta BLOB NOT NULL);
CREATE TABLE run(id TEXT PRIMARY KEY,economic TEXT,gates BLOB);
CREATE TABLE attempt(seq INTEGER PRIMARY KEY,id TEXT,state TEXT,reason TEXT);
CREATE TABLE observations(name TEXT,i INTEGER,payload BLOB,PRIMARY KEY(name,i));
CREATE TABLE decision_events(name TEXT,i INTEGER,payload BLOB,PRIMARY KEY(name,i));
CREATE TABLE metrics(name TEXT,period TEXT,payload BLOB,PRIMARY KEY(name,period));
CREATE TABLE status_events(seq INTEGER PRIMARY KEY,request TEXT UNIQUE,input BLOB,result BLOB);
"""


def checked(path):
    f=safe(path)
    if f.name!='r18.db':
        raise ValueError('dedicated research database required')
    for ext in ('-journal','-wal','-shm','.lock'):
        safe(str(f)+ext)
    return f


@contextmanager
def writer(f):
    f.parent.mkdir(parents=True,exist_ok=True)
    with open(str(f)+'.lock','a+b') as lock:
        if os.name=='nt':
            import msvcrt
            for _ in range(1200):
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError('research lock')
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX)
        yield


@contextmanager
def connection(path,write=False):
    f=checked(path)
    with closing(sqlite3.connect(f.as_uri()+('?mode=rw' if write else '?mode=ro'),uri=True)) as c:
        c.execute('PRAGMA trusted_schema=OFF')
        if c.execute('PRAGMA application_id').fetchone()[0]!=APP:
            raise ValueError('wrong database')
        if not write:
            c.execute('PRAGMA query_only=ON')
            c.execute('BEGIN')
        yield c


def identity(c,key):
    row=c.execute('SELECT meta FROM experiment WHERE id=?',(key,)).fetchone()
    if not row or digest(row[0])!=key:
        raise ValueError('run identity mismatch')
    return json.loads(row[0])


def execute(path,meta,compute):
    f=checked(path)
    raw=encode(meta)
    key=digest(raw)
    with writer(f):
        if not f.exists():
            if any(x.name!=f.name+'.lock' for x in f.parent.iterdir()):
                raise ValueError('output not empty')
            with closing(sqlite3.connect(f)) as c:
                c.executescript('BEGIN; PRAGMA application_id=180004;'+DDL)
                c.execute('INSERT INTO experiment VALUES (?,?)',(key,raw))
                c.commit()
        with connection(f,True) as c:
            identity(c,key)
            if c.execute('SELECT 1 FROM run WHERE id=?',(key,)).fetchone():
                return key
            with c:
                c.execute("UPDATE attempt SET state='INTERRUPTED' WHERE state='RUNNING'")
                seq=c.execute("INSERT INTO attempt(id,state) VALUES (?,'RUNNING')",(key,)).lastrowid
            try:
                economic,days,events,metrics,gates=compute()
                with c:
                    for table,items,col in [('observations',days,'index'),('decision_events',events,'index'),('metrics',metrics,'period')]:
                        c.executemany(f'INSERT INTO {table} VALUES (?,?,?)',((x['name'],x[col],encode(x)) for x in items))
                    c.execute('INSERT INTO run VALUES (?,?,?)',(key,economic,encode(gates)))
                    c.execute("UPDATE attempt SET state='PASS' WHERE seq=?",(seq,))
            except Exception as exc:
                state='BLOCKED' if isinstance(exc,(ImportError,RuntimeError,AttributeError,OSError)) or str(exc)=='incomplete calendar' else 'FAIL'
                with c:
                    c.execute('UPDATE attempt SET state=?,reason=? WHERE seq=?',(state,str(exc),seq))
                raise
    return key


def status(path,key):
    with connection(path) as c:
        meta=identity(c,key)
        row=c.execute('SELECT economic,gates FROM run WHERE id=?',(key,)).fetchone()
        last=c.execute('SELECT result FROM status_events ORDER BY seq DESC LIMIT 1').fetchone()
        attempts=c.execute('SELECT state,reason FROM attempt ORDER BY seq').fetchall()
        return dict(run_id=key,meta=meta,economic=row[0] if row else None,gates=json.loads(row[1]) if row else {},
                    attempts=[x[0] for x in attempts],errors=[x[1] for x in attempts if x[1]],
                    monitor=json.loads(last[0]) if last else 'NOT_RUN',
                    counts={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in TABLES})


def backup(source,destination):
    f=checked(destination)
    f.parent.mkdir(parents=True,exist_ok=True)
    with connection(source) as c:
        f.touch(exist_ok=False)
        with closing(sqlite3.connect(f)) as target:
            c.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()!=('ok',):
                raise ValueError('backup failed')


def validate(rows,synthetic):
    days=[r['day'] for r in rows]
    if days!=sorted(set(days)):
        raise ValueError('duplicate or unordered')
    if synthetic or not days:
        return
    import exchange_calendars as xc
    if days[-1]<'2027-01-01' or days[-1]>datetime.now(timezone.utc).date().isoformat():
        raise ValueError('not prospective')
    cal=xc.get_calendar('XNYS',start='2026-12-31',end=days[-1])
    expected=cal.schedule.loc['2027-01-01':days[-1]]
    if days!=[str(x.date()) for x in expected.index]:
        raise ValueError('missing prospective sessions')
    for j,(row,op,close) in enumerate(zip(rows,expected.open,expected.close)):
        previous_close=cal.schedule.iloc[j]['close']
        observed=utc(row['observed'])
        if (not row['source'] or row['source']=='test' or not previous_close<=utc(row['signal_at'])<op<=observed
                or observed<close or observed>datetime.now(timezone.utc) or not row['approval'] or not row['price_valid']):
            raise ValueError('late or unverified')


def append(path,key,request,assess,*,revision=None):
    f=checked(path)
    with writer(f),connection(f,True) as c:
        meta=identity(c,key)
        synthetic=meta['level']=='L0'
        if request.get('synthetic') is not synthetic or not c.execute('SELECT 1 FROM run').fetchone():
            raise ValueError('scope mismatch')
        raw=encode(dict(request,revision=revision))
        rid=digest(raw)
        old=c.execute('SELECT result FROM status_events WHERE request=?',(rid,)).fetchone()
        if old:
            return json.loads(old[0])
        prior=c.execute('SELECT input,result FROM status_events ORDER BY seq DESC LIMIT 1').fetchone()
        rows=request['rows']
        previous={}
        if revision is not None and not prior:
            raise ValueError('no paused observation')
        if prior:
            data,previous=map(json.loads,prior)
            earlier=data['rows']
            if revision is not None:
                versions={json.loads(x[0])['version'] for x in c.execute('SELECT result FROM status_events')}
                if (not synthetic or previous['state'] not in ('REVIEW_REQUIRED','INVALIDATED') or
                    not revision.get('repair') or revision.get('confirmed') is not True or
                    len(revision.get('replay',''))!=64 or not revision.get('version') or
                    revision['version'] in versions or not rows or
                    (earlier and rows[0]['day']<=earlier[-1]['day'])):
                    raise ValueError('new version, confirmation, repair, replay and new window required')
            elif rows[:len(earlier)]!=earlier:
                raise ValueError('immutable observations')

        try:
            validate(rows,synthetic)
            result=assess(rows,request.get('falsified',False),request.get('risk',False))
            if result.get('reason')=='DATA_BLOCKED':
                result['resume_after_repair']=rows[-1].get('day') if rows else None
        except (KeyError,ValueError,TypeError,ArithmeticError):
            result=dict(state='REVIEW_REQUIRED',reason='DATA_BLOCKED',resume_after_repair=rows[-1].get('day') if rows else None)
        if not revision and previous.get('state') in ('REVIEW_REQUIRED','INVALIDATED') and result['state']!='INVALIDATED':
            result['state']=previous['state']
        result.update(level='L0' if synthetic else 'NOT_RUN' if result.get('reason') else 'L3',version=revision['version'] if revision else previous.get('version','v1'))
        with c:
            c.execute('INSERT INTO status_events(request,input,result) VALUES (?,?,?)',(rid,raw,encode(result)))
        return result


def resume(path,key,request,rows,assess):
    if not request:
        raise ValueError('explicit manual confirmation required')
    return append(path,key,dict(synthetic=True,rows=rows),assess,revision=request)
