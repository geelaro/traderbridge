import pytest
from data.pios_validation_snapshot import protocol,HASH
from analysis.pios_validation import matrix,folds,labels,replay,statistics,intervals,gate

P=protocol()


def bars():
    return [(i,1,100000000,100000000,21000000,1,0,0) for i in range(1260)]


def test_W01():
    groups=folds(P)
    assert [i for g in groups for i in g]==list(range(631,1261))
    assert len(groups[3]+groups[4])==252
    f=P['walk_forward']['folds']
    assert f[3][:4]==f[4][:4] and all(x[3]<x[4] for x in f)


def test_W02():
    b=bars()
    a=matrix(P,HASH)[0]
    first=replay(b,a)
    b[999]=(999,1,90000000,92000000,15000000,1,0,0)
    other=replay(b,a)
    assert first[:370]==other[:370] and first[370]!=other[370]
    assert a==matrix(P,HASH)[0]


def test_W03():
    assert labels(504,60,505)==list(range(1,445))
    assert labels(504,0,505)==list(range(1,505))


def test_W05():
    b=bars()
    b[755]=(755,1,100000000,100000000,15000000,1,0,0)
    a=next(x for x in matrix(P,HASH) if x['name']=='L.C1.P0')
    r=replay(b,a)
    assert r[126]['pending']==3 and r[126]['debt'] and r[126]['until2']>756
    assert r[127]['trade']<0 and r[126]['nav']==r[127]['base']
    assert sum(bool(x['initial_fee']) for x in r)==1
    assert [r[i-630] for f in folds(P) for i in f]==replay(b,a)[1:]


def test_B03():
    a=matrix(P,HASH)
    assert len({x['child'] for x in a})==len(a)
    assert sum(x['arm']=='B5' and x['status']=='NOT_TESTED' for x in a)==10
    assert sum(x['arm']=='B5p' and x['proxy'] for x in a)==10
    assert all(x['R17']=='NOT_TESTED' and x['parent']==HASH for x in a)
    assert sum(any(k.startswith('pair_') for k in x['labels']) for x in a)==16
    assert len([x for x in a if x['cost']=='C1' and x['arm']=='P0'])==62


def test_M01():
    for n in [2,3]:
        r=statistics([.2,-.25,1/3][:n])
        assert r['mdd']==pytest.approx(.25) and r['peak']==1 and r['trough']==2
        assert r['recovery']==(3 if n==3 else None) and r['duration']==n-1


def test_M02():
    x=[0.]*251+[.1]
    r=statistics(x,x,x)
    assert r['cagr']==pytest.approx(.1) and r['ir'] is None and r['sharpe'] is None


def test_M03():
    assert statistics([-.1,-.2])['cagr']<0
    assert statistics([0.])['vol'] is None and statistics([0.,0.])['sharpe'] is None
    for bad in [float('nan'),float('inf')]:
        with pytest.raises(ValueError):
            statistics([bad])


def test_M04():
    x=[.01,-.01]*50
    a=intervals([x,x,x],[0.]*100,P)
    assert a==intervals([x,x,x],[0.]*100,P)
    assert len(a)==3 and all(v==[0,0] for group in a.values() for v in group.values())


def evidence():
    return dict(oos=630,locked=252,cycles=10,locked_cycles=2,stage1=5,stage2=5,trades=5,regimes=2,
                sharpe0=.12,sharpe2=.12,mdd=.03,relative=.16,cagr0=.01,cagr2=.01,positive=3,
                lock0=.1,lock2=.1,lock_mdd=0,lock_cagr=0,c2_sharpe=.1,c2_mdd=0,
                robust=6,ci0=.01,ci2=.01,complete=True)


def test_M05():
    assert gate(evidence())['evidence_status']=='HISTORICAL_SUPPORTED'
    for k,v in [('sharpe2',-.01),('robust',1),('lock0',0),('ci2',None)]:
        g=gate(dict(evidence(),**{k:v}))
        assert g['engineering_status']=='PASS' and g['evidence_status']=='HISTORICAL_UNSUPPORTED'
        assert not g['checks'][k]['passed']


def test_M06():
    for k in ['cycles','locked_cycles','trades','complete']:
        assert gate(dict(evidence(),**{k:0}))['evidence_status']=='DATA_INSUFFICIENT'


def test_W01_actual_windows_and_missing_days():
    from analysis.pios_validation import periods_for,path_data
    b=bars()
    a=matrix(P,HASH)[0]
    r=replay(b,a)
    path_data(b,r,a)
    periods=periods_for(r,P)
    assert periods['locked']==periods['F4']+periods['F5']
    assert periods['OOS']==sum((periods['F'+str(i)] for i in range(1,6)),[])
    assert periods['locked'][0]['index']==1009 and periods['locked'][-1]['index']==1260
    with pytest.raises(ValueError):
        periods_for(r[:200]+r[201:],P)
    with pytest.raises(ValueError):
        periods_for(r[:200]+r[199:200]+r[201:],P)


def test_W05_prefix_replay_and_initial_cost():
    from analysis.pios_validation import path_data,summarize
    a=next(x for x in matrix(P,HASH) if x['name']=='L.C1.P0')
    b=bars()
    b[755]=(755,1,100000000,100000000,15000000,1,0,0)
    r=replay(b,a)
    for group in folds(P):
        assert replay(b[:group[-1]],a)==r[:group[-1]-629]
    path_data(b,r,a)
    assert r[1]['ret']==pytest.approx((r[1]['interest']-r[1]['finance']-r[0]['initial_fee'])/100_000_000_000)
    for start,end in [(1,631),(1,127),(127,253)]:
        m=summarize(r[start:end],r,'test')
        assert m['net_cost']==m['finance']-m['interest']+m['fee']+(r[0]['initial_fee'] if start==1 else 0)


def test_M05_all_frozen_boundaries():
    for k,v in evidence().items():
        if k in ('complete','oos','locked','cycles','locked_cycles','stage1','stage2','trades','regimes'):
            assert gate(dict(evidence(),**{k:0}))['evidence_status']=='DATA_INSUFFICIENT'
        else:
            assert gate(dict(evidence(),**{k:-1}))['evidence_status']=='HISTORICAL_UNSUPPORTED'
    assert gate(dict(evidence(),sharpe0=.10,sharpe2=.10,mdd=.02,relative=.15,cagr0=-.02,
                     cagr2=-.01,lock_cagr=-.02))['evidence_status']=='HISTORICAL_SUPPORTED'
    for k in ['lock0','lock2','c2_sharpe','ci0','ci2']:
        assert not gate(dict(evidence(),**{k:0}))['checks'][k]['passed']
