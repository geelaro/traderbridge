"""Pure orchestration of the frozen research protocol. All portfolio paths use Rust."""
import hashlib
import json
import operator
from collections import Counter
from datetime import date
from decimal import Decimal
from itertools import product
from statistics import mean, median

import numpy as np


def independent(sources):
    return len(sources)==4 and all(sources) and len(set(sources))==4


def native():
    import pios_core
    if (pios_core.API_VERSION!=1 or pios_core.__version__ not in ('0.28.1','0.28.2','0.29.0','0.30.0','0.31.0') or
            not all(callable(getattr(pios_core,'r18_'+k,None)) for k in ('replay','metrics','bootstrap','buffer'))):
        raise RuntimeError('R18 requires pios_core 0.28.1/0.28.2/0.29.0/0.30.0/0.31.0 API 1')
    return pios_core


def matrix(p,parent):
    items={}
    def add(side,cost,arm,label='',**changes):
        fees=list(p['costs']['scenarios'][cost])
        params=dict(hi=20,lo=16,stage2_max_gross_pct=80,restore_consecutive_sessions=5,
                    cooldown_sessions=5,buffer_nav_bp=100,sma=200,restore_vol20_max_pct=30,
                    execution='next_open')
        diff={}
        for key,v in changes.items():
            if key=='total_bp_side':
                old=sum(fees[:3])
                fees[:3]=[v//5,v//5,3*v//5]
            elif key in ('cash_pct_pa','debt_pct_pa'):
                i=p['costs']['columns'].index(key)
                old,fees[i]=fees[i],v
            else:
                old,params[key]=params[key],v
            if old!=v:
                diff[key]=v
        config=dict(side=side,cost=cost,arm=arm,fees=fees,params=params,parent=parent)
        key=hashlib.sha256(json.dumps(config,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if key not in items:
            items[key]=dict(**config,child=key,diff=diff,labels=[],name=f'{side}.{cost}.{arm}'+('.'+label if label else ''),
                            status='NOT_TESTED' if arm=='B5' else 'REGISTERED',proxy=arm=='B5p',R17='NOT_TESTED')
        if label:
            items[key]['labels'].append(label)
    for s,c,a in product(('U','L'),p['costs']['scenarios'],p['rules']['arms']):
        add(s,c,a)
    grid=p['sensitivity']
    for side in ('U','L'):
        for hi,lo in product(grid['hi'],grid['lo']):
            if hi>lo:
                add(side,'C1','P0',f'pair_{hi}_{lo}',hi=hi,lo=lo)
        for k,values in grid['one_at_a_time'].items():
            for v in values:
                add(side,'C1','P0',f'{k}_{v}',**{k:v})
        add(side,'C1','B2hold','no_rebalance')
    return list(items.values())


def folds(p):
    return [list(range(a,b+1)) for *_,a,b in p['walk_forward']['folds']]


def labels(end,horizon,boundary):
    return [i for i in range(1,end+1) if i+horizon<boundary]


def bars(rows):
    def micro(v):
        if v is not None:
            n=Decimal(v)*1000000
            if not n.is_finite() or n!=int(n) or n<=0:
                raise ValueError('invalid scale')
            return int(n)
    for r in rows:
        d=date.fromisoformat(r['day'])
        yield (d.toordinal(),d.month,micro(r['open']),micro(r['close']),micro(r['vix']),1,0,0)


def replay(b,a,start=629):
    v=a['params']
    params=[v[k] for k in ('hi','lo','stage2_max_gross_pct','restore_consecutive_sessions',
                            'cooldown_sessions','buffer_nav_bp','sma','restore_vol20_max_pct')]
    params.append(['next_open','next_close','second_next_open'].index(v['execution']))
    return native().r18_replay(b,start,a['arm'],a['side']=='L',a['fees'],params,None,False)


def statistics(x,rf=None,y=None):
    return native().r18_metrics(x,[0.]*len(x) if rf is None else rf,x if y is None else y)


COMPARISONS=('B0','B2','B1','B3','B4','B5p','B6')


def intervals(series,rf,p):
    spec=p['bootstrap']
    result={}
    n=len(rf)
    for block in [spec['block_sessions'],*spec['other_blocks']]:
        rng=np.random.Generator(np.random.PCG64(spec['seed']))
        starts=rng.integers(0,n-block+1,(spec['iterations'],(n+block-1)//block))
        draws=native().r18_bootstrap(series,rf,starts.tolist(),block)
        out={}
        for j,col in enumerate(zip(*draws)):
            key=COMPARISONS[j//3]+'_'+('sharpe','cagr','mdd_reduction')[j%3]
            out[key]=None if None in col else np.percentile(col,[2.5,97.5],method='linear').tolist()
        result[str(block)]=out
    return result


def gate(obs):
    minimum=dict(oos=630,locked=252,cycles=10,locked_cycles=2,stage1=5,stage2=5,trades=5,regimes=2,complete=True)
    bounds=dict(**minimum,sharpe0=.10,sharpe2=.10,mdd=.02,relative=.15,cagr0=-.02,cagr2=-.01,
                positive=3,lock0=0,lock2=0,lock_mdd=0,lock_cagr=-.02,c2_sharpe=0,c2_mdd=0,robust=6,ci0=0,ci2=0)
    checks={}
    for k,t in bounds.items():
        strict=k in ('lock0','lock2','c2_sharpe','ci0','ci2')
        v=obs.get(k)
        ok=v is not None and (operator.gt if strict else operator.ge)(v,t)
        checks[k]=dict(value=v,threshold=t,op='>' if strict else '>=',passed=ok,
                       reason='met' if ok else 'undefined' if v is None else 'below requirement')
    state='HISTORICAL_SUPPORTED'
    if not all(x['passed'] for x in checks.values()):
        state='HISTORICAL_UNSUPPORTED'
    if not all(checks[k]['passed'] for k in minimum):
        state='DATA_INSUFFICIENT'
    return dict(engineering_status='PASS',evidence_status=state,checks=checks)


def delta(a,b,k='sharpe'):
    if a[k] is not None and b[k] is not None:
        return a[k]-b[k]


def path_data(b,rows,experiment):
    rf=experiment['fees'][3]
    for i,x in enumerate(rows):
        x.update(index=630+i,day=date.fromordinal(b[629+i][0]).isoformat(),name=experiment['name'],
                 fold=(i-1)//126+1,rf=rf*x['days']/36500,
                 ret=x['nav']/x['base']-1 if i else None,
                 turnover=abs(x['trade'])/x['pre'] if x['trade'] else 0.,
                 exposure=x['market']/x['nav'],cash_ratio=x['cash']/x['nav'])


def summarize(rows,bench,period,initial_fee=None):
    def series(key):
        return [x[key] for x in rows]
    def count(key):
        return sum(bool(x[key]) for x in rows)
    n=len(rows)
    ref=[bench[x['index']-630]['ret'] for x in rows]
    m=statistics(series('ret'),series('rf'),ref)
    m.update(name=rows[0]['name'],period=period,first=rows[0]['day'],last=rows[-1]['day'],
             annual_turnover=sum(series('turnover'))*252/n,avg_exposure=mean(series('exposure')),
             median_exposure=median(series('exposure')),cash_weight=mean(series('cash_ratio')),
             trades=count('trade'),signals=count('signal'),merged=series('signal').count(3),
             cycles=len({x['cycle'] for x in rows if x['cycle']}),
             completed=sum(x['completed']>=rows[0]['index'] for x in rows),
             stage1=sum(bool(s&1) for s in series('signal')),stage2=sum(bool(s&2) for s in series('signal')),
             open_cycle=rows[-1]['cycle'],liquidation=rows[-1]['liquidation'])
    for k in ('fee','commission','spread','slippage','interest','finance','turnover','noop','limited',
              'cancel','buffer','restore','drift','missing'):
        m[k]=sum(series(k))
    m['suppressed']=count('suppressed')
    # The first return uses pre-charge NAV. Attribute the opening fee to
    # every diagnostic window containing that return, never to a later fold.
    m['initial_fee']=(bench[0]['initial_fee'] if initial_fee is None else initial_fee) if rows[0]['index']==631 else 0
    m['net_cost']=m['initial_fee']+m['fee']+m['finance']-m['interest']
    m['cost_bp_pa']=m['net_cost']/rows[0]['base']*10000*252/n
    return m


def periods_for(r,p):
    wf=p['walk_forward']
    mark=wf['initial_mark_session']
    end=p['calendar']['expected_sessions']
    groups=folds(p)
    if ([x['index'] for x in r]!=list(range(mark,end+1)) or
            any(a['day']>=b['day'] or (b['index']>mark+1 and a['nav']!=b['base'])
                for a,b in zip(r,r[1:])) or
            [j for group in groups for j in group]!=list(range(mark+1,end+1)) or
            groups[3]+groups[4]!=list(range(wf['locked'][0],wf['locked'][1]+1)) or
            wf['folds'][3][:4]!=wf['folds'][4][:4]):
        raise ValueError('non-contiguous OOS or lock violation')
    periods={'OOS':r[1:],'locked':r[wf['locked'][0]-mark:]}
    periods.update({f'F{i+1}':[r[j-mark] for j in g] for i,g in enumerate(groups)})
    return periods


def evaluate(p,experiments,paths,complete):
    if {a['name'] for a in experiments if a['status']!='NOT_TESTED'}!=set(paths):
        raise ValueError('incomplete experiment matrix')
    metrics=[]
    lookup={}
    groups={}
    for a in experiments:
        name=a['name']
        if name not in paths:
            continue
        r=paths[name]
        base=a['side']+'.'+a['cost']+'.'
        bench=paths[base+'B1']
        periods=periods_for(r,p)
        for year in sorted({x['day'][:4] for x in r[1:]}):
            periods[year]=[x for x in r[1:] if x['day'].startswith(year)]
        for k in (-1,0,1):
            periods[f'regime{k}']=[x for x in r[1:] if x['regime']==k]
        periods['low_bull']=[x for x in r[1:] if x['low_bull']]
        for period,part in periods.items():
            if not part:
                continue
            m=summarize(part,bench,period,r[0]['initial_fee'])
            if period=='OOS':
                m.update(initial_fee=r[0]['initial_fee'],initial_notional=r[0]['initial_notional'],
                         conversion_fee_delta=r[0]['initial_fee']-paths[base+'B0'][0]['initial_fee'])
            metrics.append(m)
            lookup[name,period]=m
            groups[name,period]=part
    for m in metrics:
        s,c,a,*_=m['name'].split('.')
        prefix=f'{s}.{c}.'
        for arm in ('B0','B1','B2'):
            b=lookup[prefix+arm,m['period']]
            m['dCAGR_'+arm]=delta(m,b,'cagr')
            # A cash-yield perturbation changes the reference rate. Apply
            # the same sampled rf to the fixed comparator path as to P0.
            if '.cash_pct_pa_' in m['name']:
                sample=groups[m['name'],m['period']]
                ref=statistics([paths[prefix+arm][x['index']-630]['ret'] for x in sample],
                               [x['rf'] for x in sample])
                m['dSharpe_'+arm]=delta(m,ref)
            else:
                m['dSharpe_'+arm]=delta(m,b)
            m['MDD_reduction_'+arm]=delta(b,m,'mdd')
            if arm=='B0':
                selected=groups[m['name'],m['period']]
                if m['period'] in ('OOS','locked'):
                    for ref in ('B0','B2'):
                        paired=statistics([x['ret'] for x in selected],[x['rf'] for x in selected],
                                          [paths[prefix+ref][x['index']-630]['ret'] for x in selected])
                        for field in ('tracking_error','ir','beta','cor','down_cor','down_n'):
                            m[field+'_'+ref]=paired[field]
        m['cash_opportunity']=lookup[prefix+'B1',m['period']]['cumulative']-m['cumulative']
        m['financing_saved']=lookup[prefix+'B0',m['period']]['finance']-m['finance']
    gates={}
    ci={}
    for s in ('U','L'):
        prefix=s+'.C1.'
        primary=prefix+'P0'
        o=lookup[primary,'OOS']
        lock=lookup[primary,'locked']
        c2=lookup[s+'.C2.P0','OOS']
        b0=lookup[prefix+'B0','OOS']
        pairs=[lookup[a['name'],'OOS'] for a in experiments if a['side']==s and any(k.startswith('pair_') for k in a['labels'])]
        main=paths[primary][1:]
        if len(pairs)!=p['gate']['total_threshold_pairs']:
            raise ValueError('missing sensitivity denominator')
        regimes=Counter(x['regime'] for x in main if x['regime'] in (-1,0,1))
        eligible=complete and all(not x['cancel'] and not x['missing'] for x in main)
        samples=[[x['ret'] for x in paths[prefix+arm][1:]] for arm in ('P0',*COMPARISONS)]
        ci[s]=intervals(samples,[x['rf'] for x in main],p)
        def lower(k):
            v=ci[s]['20'][k+'_sharpe']
            return v[0] if v else None
        def positive(m):
            return m['dSharpe_B0'] is not None and m['dSharpe_B0']>0
        gates[s]=gate(dict(oos=len(main),locked=int(lock['n']),cycles=o['completed'],locked_cycles=lock['completed'],
                           stage1=o['stage1'],stage2=o['stage2'],trades=o['trades'],regimes=sum(v>=60 for v in regimes.values()),
                           complete=eligible,sharpe0=o['dSharpe_B0'],sharpe2=o['dSharpe_B2'],mdd=o['MDD_reduction_B0'],
                           relative=o['MDD_reduction_B0']/b0['mdd'] if b0['mdd'] else None,
                           cagr0=o['dCAGR_B0'],cagr2=o['dCAGR_B2'],
                           positive=sum(positive(lookup[primary,f'F{i}']) for i in range(1,6)),
                           lock0=lock['dSharpe_B0'],lock2=lock['dSharpe_B2'],lock_mdd=lock['MDD_reduction_B0'],
                           lock_cagr=lock['dCAGR_B0'],c2_sharpe=c2['dSharpe_B0'],c2_mdd=c2['MDD_reduction_B0'],
                           robust=sum(positive(x) and x['MDD_reduction_B0']>=0 and x['dCAGR_B0']>=-.02 for x in pairs),
                           ci0=lower('B0'),ci2=lower('B2')))
    return metrics,ci,gates


def assess(rows,falsified=False,risk=False):
    if not rows:
        return dict(state='REVIEW_REQUIRED',reason='DATA_BLOCKED')
    # These fields cross a fixed-point boundary. Reject floats, negatives
    # and bools before computing the monthly cost ratio.
    def invalid(x):
        amounts=(x['trade'],x.get('nav',1),x.get('new_debt',0))
        if x.get('cost') is not None:
            amounts+= (x['cost'],)
        return (any(type(a) is not int or a<0 or a>10**26 for a in amounts)
                or x.get('nav',1)==0 or (not x['trade'] and x.get('cost')))
    if any(invalid(x) for x in rows):
        return dict(state='REVIEW_REQUIRED',engineering_status='FAIL',reason='invalid NAV or costs')
    def window(part):
        def get(k):
            return [r[k] for r in part]
        p=statistics(get('p'),get('rf'),get('b0'))
        b=statistics(get('b0'),get('rf'))
        c=statistics(get('b2'),get('rf'))
        return dict(n=len(part),mdd=p['mdd'],sharpe0=delta(p,b),sharpe2=delta(p,c),
                    cagr0=delta(p,b,'cagr'),cagr2=delta(p,c,'cagr'),excess=delta(p,b,'cumulative'),
                    turnover=sum(get('turnover')),signals=sum(get('signal')),trades=sum(bool(x) for x in get('trade')),
                    costs=None if any(x.get('cost') is None for x in part) else sum(get('cost')))
    # Check every intervening end date, so a large batch cannot hide an
    # earlier invalidation. Count each dated execution once.
    rolling={}
    windows={}
    state='NOT_ENOUGH_OBSERVATIONS'
    first_review=first_invalid=None
    executions=0
    for end,x in enumerate(rows,1):
        executions+=bool(x['trade'])
        if x.get('new_debt',0)>0 or x.get('gross_bp',0)>x.get('initial_limit_bp',10000):
            risk=True
        windows={str(n):window(rows[end-n:end]) for n in (63,126,252) if end>=n}
        if windows:
            rolling[x['day']]=windows
        if end<126 or executions<5:
            continue
        if state=='NOT_ENOUGH_OBSERVATIONS':
            state='PROSPECTIVE_OBSERVING'
        recent=[rolling[rows[end-64]['day']]['63'],windows['63']]
        if all(w['sharpe0'] is not None and w['sharpe0']<=0 and w['excess']<=0 for w in recent):
            first_review=first_review or x['day']
        y=windows.get('252')
        if y and (any(y[k] is not None and y[k]<=0 for k in ('sharpe0','sharpe2')) or y['cagr0']<-.02):
            first_invalid=first_invalid or x['day']
    months={}
    for x in rows:
        if x['trade']:
            months.setdefault(x['day'][:7],[]).append(x)
    costs=[None if any(x.get('cost') is None for x in part) else
           sum(x['cost'] for x in part)*10000/sum(x['trade'] for x in part) for part in months.values()]
    # Compare exact integer totals, including the strict >5bp boundary.
    exceeded=[None if any(x.get('cost') is None for x in part) else
              sum(x['cost'] for x in part)*10000>5*sum(x['trade'] for x in part)
              for part in months.values()]
    breach=any(a and b for a,b in zip(exceeded,exceeded[1:]))
    if not breach and (not exceeded or None in exceeded):
        breach=None
    if risk or breach or first_review:
        state='REVIEW_REQUIRED'
    if falsified or first_invalid:
        state='INVALIDATED'
    return dict(state=state,windows=windows,rolling=rolling,first_review=first_review,
                first_invalid=first_invalid,cost_review=breach,
                monthly_bp=dict(zip(months,costs)),coverage=len(rows))
