import pytest
import pios_core as core

M=10**6
ZERO=[0]*5
C1=[1,1,3,2,6]


def play(v,arm='P0',lever=False,cost=ZERO,custom=None,prices=None,opening=None,buffer=100,actions=None,tr=False,prior=21):
    prices=prices or [100]*len(v)
    bars=[(i,1,100*M,100*M,prior*M,1,0,0) for i in range(250)]
    for i,x in enumerate(v):
        o=(opening or prices)[i]
        bars.append((250+i,1,None if not o else o*M,prices[i]*M,x*M if x else None,
                     *(actions or {}).get(i,(1,0,0))))
    return core.r18_replay(bars,250,arm,lever,cost,[20,16,80,5,5,buffer,200,30,0],custom,tr)


def test_D03():
    r=play([21,None,15])
    assert not any(x['signal'] for x in r) and r[-1]['missing'] and r[-1]['risk_checked']


def test_D04():
    r=play([15,14],opening=[100,0])
    assert r[-1]['cancel'] and not r[-1]['trade'] and r[-1]['shares']==1000


def test_S01():
    for v,expected in [([21,20,19],[0,0,1]),([17,15],[0,2]),([21,15],[0,3]),([15,14,16],[3,0,0])]:
        r=play(v,prior=v[0] if v[0]>=16 else 21)
        assert [x['signal'] for x in r]==expected


def test_S02():
    r=play([21,19,21,19,15,14,13,12,11],lever=True)
    assert r[3]['suppressed']==1 and r[4]['signal']==2
    assert sum(bool(x['trade']) for x in r)==2 and all(x['risk_checked'] for x in r)


def test_S03():
    u,l=[play([21,19,17,15,14],lever=x) for x in [False,True]]
    assert u[1]['noop'] and not u[2]['trade']
    assert l[2]['repaid']==20000*M and not l[2]['debt']
    for r in [u,l]:
        assert r[-1]['cash']==20000*M and r[-1]['shares']==800
        assert {x['core'] for x in r}=={700}


def test_S04():
    r=play([15,40]+[21]*6,prices=list(range(100,108)),lever=True)
    assert r[1]['shares']==r[6]['shares']<r[7]['shares']
    assert r[6]['restore'] and not r[7]['debt'] and r[7]['cash']>=0


def test_S05():
    for score,target in [('0.4',4),('0.8',8)]:
        r=core.continuous_review(capital='10000',risk_pct='1',amount='10000',loss='1000',entry='20',exit_price='18',cost='0',lot=1,prior=[],scores=[score]*4,maximum='10',buffer='0',slippage='0',held='0',pending='0',available='10000',sellable='0')
        assert float(r['target_pct'])==target
    from analysis.pios_validation import independent
    assert not independent(['a','b',None,'d']) and not independent(['a','b','a','d'])


def test_S06():
    assert not core.r18_buffer(101*M,100*M,M,False)
    assert core.r18_buffer(102*M,100*M,M,False)
    assert not core.r18_buffer(102*M,100*M,M,True)


def test_S07():
    r=play([15,14],custom=(9,1,0,0,0,0))
    assert r[1]['limited'] and r[1]['shares']==9 and r[1]['trade']==-100*M


def test_C01():
    x=play([21,21],prices=[100,120],opening=[100,110],custom=(0,8,200*M,0,0,-2),cost=[10,10,30,0,0])[1]
    assert [x[k] for k in ['overnight','trade','fee','cash','shares','nav']]==[80*M,-220*M,1100000,418900000,6,1138900000]
    assert x['nav']/x['base']-1==pytest.approx(.1389)


def test_C02():
    x=play([21,21],custom=(0,1,0,60*M,0,-1),cost=[200,0,0,0,0])[1]
    assert (x['fee'],x['repaid'],x['cash'],x['debt'])==(2*M,60*M,38*M,0)


def test_C03():
    fees=[play([21,21],custom=(0,100,11000*M,0,0,q),cost=C1)[1]['fee'] for q in [100,-100]]
    assert fees==[5*M,5*M] and sum(fees)==10*M


def test_C04():
    r=core.r18_replay([(1,1,M,M,21*M,1,0,0),(4,1,M,M,21*M,1,0,0)],0,'B0',False,C1,
                      [20,16,80,5,5,100,200,30,0],(1,100,36500*M,36500*M,0,0),False)
    assert (r[1]['interest'],r[1]['finance'],r[1]['nav']-r[0]['nav'])==(6*M,18*M,-12*M)


def test_C05():
    for frozen,n in [(0,4),(100,3)]:
        x=play([21,21],custom=(0,0,500*M,0,frozen*M,5),cost=C1)[1]
        assert x['shares']==n and x['cash']>=frozen*M


def test_C06():
    for qty in [0,-1]:
        a,b=[play([21,21],custom=(0,5,0,0,0,qty),cost=c)[1] for c in [ZERO,[10,10,30,0,0]]]
        assert a['trade']==b['trade'] and a['nav']>=b['nav']
        assert bool(b['fee'])==bool(qty)


def test_C07():
    r=play([15,15],opening=[100,90])
    assert r[1]['overnight']==-10000*M and r[1]['trade']==-18000*M
    assert play([15,15],opening=[100,None])[1]['cancel']
    with pytest.raises(ValueError,match='insolvent'):
        play([21,21],prices=[100,10],lever=True)


def test_C08():
    kwargs=dict(prices=[100,50,50],actions={1:(2,M,252)})
    r=play([21]*3,**kwargs)
    assert r[1]['shares']==2000 and r[1]['receivable']==2000*M and r[1]['nav']==r[2]['nav']==102000*M
    assert r[2]['cash']==2000*M and not r[2]['receivable']
    with pytest.raises(ValueError):
        play([21]*3,tr=True,**kwargs)


def test_B01():
    for arm in ['P0','B1']:
        r=play([21]*5,arm)
        assert all(x['nav']==100000*M for x in r)
        m=core.r18_metrics([0.]*4,[0.]*4,[0.]*4)
        assert m['sharpe'] is None and m['calmar'] is None


def test_B02():
    for l in (True,False):
        for arm in 'P0 B0 B1 B2 B3 B4 B5p B6'.split():
            r=play([21]*3,arm,l,C1)
            assert r[1]['base']==100000*M and len(r)==3
            assert bool(r[0]['debt'])==(l and arm not in ('B1','B2'))
            if arm in ('B1','B2'):
                assert r[1]['finance']==0
            if arm=='B2':
                assert r[0]['cash']>19000*M


def test_stress_and_boundaries():
    for gap in (5,10):
        x=play([15,15],opening=[100,100-gap])[1]
        assert x['overnight']==-gap*1000*M
    for mult in (2,3,4,5):
        x=play([21,21],custom=(0,10,0,0,0,-1),cost=[1,1,3*mult,0,0])[1]
        assert x['slippage']==30000*mult
    with pytest.raises((ValueError,OverflowError)):
        play([21,21],custom=(0,10**30,0,0,0,0))
    with pytest.raises(ValueError):
        play([21,21],arm='B5')


def test_native_metrics_validation():
    for values in [[],[float('nan')],[float('inf')],[-1.]]:
        with pytest.raises(ValueError):
            core.r18_metrics(values,values,values)
    with pytest.raises(ValueError):
        core.r18_bootstrap([[0.],[0.]],[0.],[[1]],1)
    x=core.r18_metrics([.2,-.25,1/3],[0.]*3,[.2,-.25,1/3])
    assert x['mdd']==pytest.approx(.25) and x['ir'] is None and x['recovery']==3


def test_synthetic_correlations():
    import numpy as np
    x=np.array([1,1,-1,-1]*5)
    z=np.array([1,-1,1,-1]*5)
    risks=[]
    for rho in (.60,.95,1.):
        y=rho*x+(1-rho*rho)**.5*z
        prices=[[f'{p:.6f}' for p in 100*np.cumprod(np.r_[1,1+.01*series])] for series in [x,y]]
        result=core.risk_contribution('100000',['50000','50000'],prices,20)
        assert result['correlations'][0][1]==pytest.approx(rho,abs=.00001)
        risks.append(result['annual_volatility'])
    assert risks[0]<risks[1]<risks[2]
    for multiple in (2,3,4,5):
        shocked=[[f'{p:.6f}' for p in 100*np.cumprod(np.r_[1,1+.01*multiple*series])] for series in [x,z]]
        r=core.risk_contribution('100000',['50000','50000'],shocked,20)
        assert not core.r18_buffer(2000*M,1000*M,M,r['annual_volatility']>.20)


def test_B02_trend_changes_only_and_monthly():
    # Prehistory is flat. No transition at the mark, including for L.
    r=play([21,21,21],arm='B6',lever=True)
    assert not any(x['action'] or x['pending'] for x in r)
    b=[(i,1 if i<251 else 2,100*M,100*M,21*M,1,0,0) for i in range(253)]
    r=core.r18_replay(b,250,'B2',False,C1,[20,16,80,5,5,100,200,30,0],None,False)
    assert [x['action'] for x in r]==[0,8,0]
    assert not any(x['debt'] or x['finance'] for x in r)


def test_C08_split_does_not_fabricate_trend_exit():
    r=play([21,21,21],arm='B6',prices=[100,50,50],actions={1:(2,0,0)})
    assert r[-1]['trade']==0 and r[-1]['shares']==2000
    assert r[-1]['ma']==50*M and r[-1]['regime']==0


def test_C02_debt_uses_one_aggregate_commission():
    # Two shares gross 2.000002, rounded commission 201 micros (not 2*101).
    b=[(0,1,1000001,1000001,21*M,1,0,0),(1,1,1000001,1000001,19*M,1,0,0),
       (2,1,1000001,1000001,19*M,1,0,0)]
    r=core.r18_replay(b,1,'P0',True,[1,0,0,0,0],[20,16,80,5,5,0,200,30,0],(1,4,0,1999801,0,0),False)
    assert r[-1]['trade']==-2000002 and r[-1]['fee']==201 and r[-1]['debt']==0


def test_S06_strict_buffer_in_replay():
    # 100 shares at $1, $100 NAV. 1% boundary in whole shares.
    for cash,amount in [(23750000,0),(22500000,-M*2)]:
        # 80% of $123.75 = 99 shares, 80% of $122.50 = 98.
        r=play([15,15],prices=[1,1],custom=(70,30,cash,0,0,0))
        assert r[1]['trade']==amount
        assert bool(r[1]['buffer'])==(not amount)


def test_S02_cooldown_boundary_and_stricter_phase():
    r=play([19,21,19,21,19,21,19,15])
    assert [i for i,x in enumerate(r) if x['suppressed']]==[2,4]
    assert r[6]['signal']==1 and r[7]['signal']==2
    limited=play([15,15],custom=(9,1,0,0,0,0))
    assert limited[1]['limited'] and limited[1]['shares']==9


def test_W02_open_does_not_depend_on_close():
    for arm in ['P0','B3','B4','B5p','B6']:
        a,b=[play([15,15,15],arm=arm,lever=True,prices=[90,p,100],opening=[90,95,100],cost=C1) for p in (80,120)]
        assert a[0]==b[0]
        for k in ['pre','trade','repaid','cash','fee','shares','debt']:
            assert a[1][k]==b[1][k]
        assert a[1]['nav']!=b[1]['nav']


def test_D04_missing_open_does_not_delay_and_close_variant_is_distinct():
    bars=[(i,1,None if i==2 else 100*M,100*M,(21 if i==0 else 15)*M,1,0,0) for i in range(4)]
    r,s=[core.r18_replay(bars,1,'P0',False,ZERO,[20,16,80,5,5,100,200,30,mode],None,False) for mode in [0,1]]
    assert r[1]['cancel'] and not r[2]['trade'] and not r[2]['pending']
    assert s[1]['trade']==-20000*M and not s[1]['cancel']


def test_B03_proxy_filters_and_independent_arms():
    assert play([15,15],arm='B5p')[0]['signal']==0
    assert play([15,15],arm='B5p',prices=[90,90])[0]['signal']==3
    assert play([15,15],arm='B3')[0]['signal']==1
    assert play([15,15],arm='B4')[0]['signal']==2


def test_C03_two_sides_single_path():
    # Recover after a genuine five-close confirmation at a constant $100.
    # Prehistory at 99 keeps the MA below the last five closes.
    bars=[(i,1,99*M,99*M,21*M,1,0,0) for i in range(200)]
    bars.extend((200+i,1,100*M,100*M,v*M,1,0,0) for i,v in enumerate([15,21,21,21,21,21,21]))
    r=core.r18_replay(bars,200,'P0',False,[1,1,3,0,0],[20,16,80,5,5,0,200,30,0],(300,200,100*M,0,0,0),False)
    assert [x['trade'] for x in r if x['trade']]==[-10000*M,10000*M]
    assert sum(x['fee'] for x in r)==10*M and r[-1]['nav']==50090*M


def test_research_rejects_unverified_extension(monkeypatch):
    from analysis.pios_validation import native
    from data.pit_archive import select

    monkeypatch.setattr(core, "__version__", "99.0.0")
    with pytest.raises(RuntimeError, match="R18 requires"):
        native()
    with pytest.raises(RuntimeError, match="PIT requires"):
        select({}, [], None)
