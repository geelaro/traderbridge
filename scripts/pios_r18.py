"""Manual offline research only."""
import argparse
import os
import tempfile


def inputs(snapshot,config):
    from data.pios_validation_snapshot import HASH,RULES,protocol,safe,encode,digest,unique,sessions,END
    import json
    from data.pios_validation_snapshot import CONFIG
    from pathlib import Path
    if Path(config).absolute()!=CONFIG and safe(config).name!='protocol.json':
        raise ValueError('unapproved protocol path')
    p=protocol(config)
    f=safe(snapshot)
    if f.name!='manifest.json':
        raise ValueError('expected manifest')
    m=json.loads(f.read_bytes(),object_pairs_hook=unique)
    sid=m.pop('snapshot_id')
    if digest(encode(m))!=sid or m['protocol_hash']!=HASH or m['rules_hash']!=RULES or m['as_of']!=END:
        raise ValueError('snapshot identity')
    m['snapshot_id']=sid
    raw=safe(f.with_name('market.json')).read_bytes()
    if digest(raw)!=m['content_sha256']:
        raise ValueError('snapshot changed')
    rows=json.loads(raw,object_pairs_hook=unique)
    if [x['day'] for x in rows]!=list(sessions()):
        raise ValueError('session mismatch')
    if any((x['source']=='test')!=(m['level']=='L0') for x in rows if x['source']):
        raise ValueError('source mismatch')
    from data.pios_validation_snapshot import verify_market
    verify_market(rows,m)
    return p,m,rows


def calculate(out,p,m,rows,experiments):
    from analysis import pios_validation as v
    from data.pios_validation_snapshot import table,encode,digest,SPEC
    def save(name,obj):
        (out/name).write_bytes(encode(obj))
    save('protocol.json',p)
    save('manifest.json',m)
    save('market.json',rows)
    (out/SPEC.name).write_bytes(SPEC.read_bytes())
    table(out/'coverage.csv',rows)
    table(out/'folds.csv',[dict(fold=i+1,**dict(zip(p['walk_forward']['columns'],dates))) for i,dates in enumerate(m['folds'])])
    save('registered.json',experiments)
    work=[dict(a) for a in experiments]
    main=rows[-1260:]
    paths={}
    if any(not x['close'] or not x['vix'] or (x['issue'] and (x['open'] or x['issue']!='INVALID_OPEN')) for x in main):
        for a in work:
            if a['status']=='REGISTERED':
                a['status']='DATA_INSUFFICIENT'
        table(out/'experiments.csv',work)
        save('gate_report.json',{'engineering_status':'BLOCKED','evidence_status':'DATA_INSUFFICIENT'})
        raise ValueError('incomplete calendar')
    b=list(v.bars(main))
    core=v.native()
    # R15 uses the trailing range only. Never rank against the future.
    history=rows[-2520:]
    vix=[x['vix'] for x in history]
    spy=[x['close'] for x in history]
    background=[]
    for i in range(1261,len(history)+1):
        _,changes,ranks,ma,_=core.vix_market(vix[i-1260:i],spy[i-1260:i])
        record=dict(day=history[i-1]['day'],ma200_distance=ma)
        record.update(zip(('change1','change5','change20'),changes))
        record.update(zip(('rank252','rank756','rank1260'),ranks))
        for n in (20,60):
            prices=spy[i-n-1:i]
            if all(prices):
                from decimal import Decimal
                ret=[float(Decimal(y)/Decimal(x)-1) for x,y in zip(prices,prices[1:])]
                record['vol'+str(n)]=v.statistics(ret)['vol']
        background.append(record)
    table(out/'background.csv',background)
    errors=[]
    for a in work:
        if a['status']=='NOT_TESTED':
            continue
        try:
            r=v.replay(b,a)
            v.path_data(b,r,a)
            paths[a['name']]=r
            a['status']='PRICE_ONLY' if m['opens']==1260 else 'INCOMPLETE_OPEN'
        except (ValueError,OverflowError) as exc:
            a.update(status='FAIL',reason=str(exc))
            errors.append(a['name'])
    table(out/'experiments.csv',work)
    if errors:
        save('gate_report.json',dict(engineering_status='FAIL',failed=errors,evidence_status='NOT_RUN'))
        raise ValueError('native failure')
    # This adapter can only attest to price returns. Retain the exact
    # reasons for the veto instead of an unexplained constant.
    blockers=['PRICE_ONLY','DIVIDENDS_UNKNOWN']
    if m['level']=='L0':
        blockers.append('SYNTHETIC')
    if m['opens']!=len(main):
        blockers.append('INCOMPLETE_OPEN')
    metrics,ci,gates=v.evaluate(p,work,paths,not blockers)
    for result in gates.values():
        result['checks']['complete']['reason']=','.join(blockers)
    daily=[x for r in paths.values() for x in r]
    for x in daily:
        prefix='.'.join(x['name'].split('.')[:2])+'.'
        for arm in ('B0','B2'):
            x['excess_'+arm]=x['ret']-paths[prefix+arm][x['index']-630]['ret'] if x['index']>630 else None
    events=[x for x in daily if any(x[k] for k in ('raw','action','restore','pending','cancel','missing'))]
    table(out/'daily_nav.csv',daily)
    table(out/'events.csv',events)
    table(out/'metrics.csv',metrics)
    table(out/'cost_comparison.csv',[dict(name=x['name'],period=x['period'],return_net=x['cumulative'],
          return_C0=ideal['cumulative'],delta=x['cumulative']-ideal['cumulative'],
          initial_fee=x.get('initial_fee',0),fees=x['fee'],interest=x['interest'],finance=x['finance'],
          cash_opportunity=x['cash_opportunity'],financing_saved=x['financing_saved'])
          for x in metrics if x['period'] in ('OOS','locked') and x['name'].count('.')==2
          for ideal in metrics if ideal['period']==x['period'] and ideal['name']==x['name'][:2]+'C0'+x['name'][4:]])
    names={x['name'] for x in work if x['labels']}
    table(out/'sensitivity.csv',[x for x in metrics if x['name'] in names and x['period']=='OOS'])
    save('bootstrap.json',ci)
    save('gate_report.json',gates)
    stress=[]
    for window in m['stress']:
        section=[x for x in rows if window['first']<=x['day']<=window['last']]
        pos=rows.index(section[0])
        if window['warmup_valid']<200 or window['valid']!=len(section):
            stress.append(dict(**window,status='BLOCKED'))
            continue
        hist=list(v.bars(rows[pos-200:pos+len(section)]))
        for a in work:
            if a['name'] not in [s+'.C1.'+k for s in 'UL' for k in ['P0','B0','B2']]:
                continue
            r=v.replay(hist,a,199)[1:]
            stats=v.statistics([x['nav']/x['base']-1 for x in r],[x['days']*2/36500 for x in r])
            stress.append(dict(**window,**stats,name=a['name'],status='PRICE_ONLY'))
    table(out/'stress.csv',stress)
    lines=['# R18 A–D · '+m['level']+' PRICE_ONLY','',
           '使用已见历史作时间顺序诊断。分红、拆股尺度和历史首次可得时间未经核实。无交易授权。' if m['level']=='L1' else '仅为合成样本。',
           '完整 B5 及 R17 四维历史为 NOT_TESTED。B5p 仅为趋势与波动代理。金额为微美元，比例为小数。',
           '信号收盘后形成，默认下一交易日开盘执行。开仓费单列并计入首日收益。费用不含税或额外冲击。',
           'ES 取最差 ceil(5% × n) 日。5/20 日重叠窗口相关。状态分组收益按所选日期连接。区间限单条历史路径，额外比较为探索。',
           '','|场景|窗口|CAGR|MDD|Sharpe|调仓|完整周期|','|---|---|---:|---:|---:|---:|---:|']
    for x in metrics:
        if x['period'] in ('OOS','locked') and '.C1.' in x['name'] and x['name'].count('.')==2:
            lines.append('|{name}|{period}|{cagr:.3%}|{mdd:.3%}|{sharpe}|{trades}|{completed}|'.format(**x))
    for s,g in gates.items():
        lines.extend(['',s+' '+g['evidence_status'],'未满足 '+', '.join(k for k,t in g['checks'].items() if not t['passed'])])
    (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    hashes={k:digest(encode(value)) for k,value in dict(daily=daily,events=events,metrics=metrics,ci=ci,gates=gates,stress=stress,background=background,experiments=work).items()}
    result=digest(encode(hashes))
    save('hashes.json',dict(economic=result,**hashes))
    return result,daily,events,metrics,gates


def build_meta(m,experiments):
    from analysis.pios_validation import native
    from data.pios_validation_snapshot import ROOT,digest,encode,HASH,RULES
    import subprocess
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=ROOT)
    files=['analysis/pios_validation.py','scripts/pios_r18.py','data/pios_validation_runs.py',
           'data/pios_validation_snapshot.py','native/crates/pios-risk/src/r18.rs','native/bindings/python/src/lib.rs']
    return dict(protocol=HASH,rules=RULES,snapshot=m['snapshot_id'],content=m['content_sha256'],
                calendar=m['calendar'],level=m['level'],seed=18,schema=1,core=native().__version__,api=1,
                commit=git('rev-parse','HEAD').decode().strip(),
                diff=digest(git('diff','HEAD','--',*files)),
                sources=digest(encode({k:digest((ROOT/k).read_bytes().replace(b'\r\n',b'\n')) for k in files})),
                experiments=digest(encode(experiments)))


def run(snapshot,protocol,output_dir):
    from analysis.pios_validation import matrix
    from data.pios_validation_snapshot import safe,HASH,destination
    from data.pios_validation_runs import execute,status
    from pathlib import Path
    import uuid
    p,m,rows=inputs(snapshot,protocol)
    experiments=matrix(p,HASH)
    meta=build_meta(m,experiments)
    out=destination(output_dir)
    if out.is_relative_to(Path(snapshot).absolute().parent):
        raise ValueError('separate output required')
    f=out/'r18.db'
    def compute():
        tmp=out/('attempt-'+uuid.uuid4().hex)
        tmp.mkdir()
        result=calculate(tmp,p,m,rows,experiments)
        for x in tmp.iterdir():
            dest=safe(out/x.name)
            if dest.exists():
                if dest.read_bytes()!=x.read_bytes():
                    raise ValueError('artifact conflict')
                continue
            x.rename(dest)
        if not any(tmp.iterdir()):
            tmp.rmdir()
        return result
    key=execute(f,meta,compute)
    print(key,status(f,key)['economic'])
    return key


def show(run_id,research_db):
    import json
    from data.pios_validation_runs import status
    print(json.dumps(status(research_db,run_id),sort_keys=True))


def replay(run_id,research_db,output_dir):
    import json
    from data.pios_validation_snapshot import fresh,safe,encode,digest,SPEC,RULES
    from data.pios_validation_runs import status,backup,table_hashes
    f=safe(research_db)
    old=status(f,run_id)
    if not old['economic']:
        raise ValueError('incomplete run')
    out=fresh(output_dir)
    copy=out/'backup/r18.db'
    restored=out/'restore/r18.db'
    backup(f,copy)
    # A restored database must not depend on files in the original run.
    archive={}
    for name in ('manifest.json','protocol.json','market.json',SPEC.name,'registered.json'):
        raw=safe(f.parent/name).read_bytes()
        archive[name]=digest(raw)
        (copy.parent/name).write_bytes(raw)
    if archive[SPEC.name]!=RULES or archive['registered.json']!=old['meta']['experiments']:
        raise ValueError('archived rules or experiments changed')
    backup(copy,restored)
    for name,expected in archive.items():
        raw=safe(copy.parent/name).read_bytes()
        if digest(raw)!=expected:
            raise ValueError('archive mismatch')
        (restored.parent/name).write_bytes(raw)
    if status(restored,run_id)!=old:
        raise ValueError('restore mismatch')
    target=out/'recomputed'
    key=run(restored.parent/'manifest.json',restored.parent/'protocol.json',target)
    other=status(target/'r18.db',key)
    a=table_hashes(f)
    b=table_hashes(restored)
    c=table_hashes(target/'r18.db')
    outputs=('daily_nav.csv','events.csv','metrics.csv','bootstrap.json','gate_report.json',
             'sensitivity.csv','experiments.csv','cost_comparison.csv','stress.csv','background.csv','report.md')
    # CSV writers always emit CRLF. Text reports may use the host line ending.
    artifacts={name:digest(safe(f.parent/name).read_bytes()) for name in outputs}
    same=(key==run_id and a==b==c and old['economic']==other['economic'] and
          old['gates']==other['gates'] and
          all(digest((target/name).read_bytes())==artifacts[name] for name in outputs))
    check=dict(consistent=same,archive=archive,artifacts=artifacts,run_id=run_id,original=old['counts'],restored=status(restored,run_id)['counts'],
               recomputed=other['counts'],economic=other['economic'],tables=a,platform_abs_tol=1e-10)
    (out/'verification.json').write_bytes(encode(check))
    print(json.dumps(check))
    if not same:
        raise ValueError('replay mismatch')


def monitor(run_id,research_db,observations,output_dir):
    import json
    from data.pios_validation_snapshot import fresh,safe,encode,unique
    from data.pios_validation_runs import append,resume
    from analysis.pios_validation import assess
    source=safe(observations)
    if source.suffix!='.json' or not source.name.startswith('observations'):
        raise ValueError('observations JSON required')
    request=json.loads(source.read_bytes(),object_pairs_hook=unique)
    out=fresh(output_dir)
    if 'revision' in request:
        if request.get('synthetic') is not True:
            raise ValueError('only synthetic revision rehearsals are authorized')
        result=resume(research_db,run_id,request['revision'],request['rows'],assess)
    else:
        result=append(research_db,run_id,request,assess)
    (out/'monitor.json').write_bytes(encode(result))
    print(result['state'],result['level'])


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(PYTHON_DOTENV_DISABLED='1',TRADERBRIDGE_LOG_DIR=tmp)
        from utils.bootstrap import setup_runtime
        setup_runtime()
        from data.pios_validation_snapshot import audit
        parser=argparse.ArgumentParser()
        subs=parser.add_subparsers(required=True)
        def command(name,fn,fields):
            sub=subs.add_parser(name)
            sub.set_defaults(fn=fn)
            for field in fields.split():
                sub.add_argument('--'+field,required=True)
            return sub
        audit_cmd=command('audit',audit,'cache-db vix-db as-of output-dir')
        audit_cmd.add_argument('--synthetic',action='store_true')
        audit_cmd.add_argument('--strict',action='store_true',help='Enforce VIX observation deadlines only. No SPY PIT claim.')
        command('run',run,'snapshot protocol output-dir')
        command('status',show,'run-id research-db')
        command('replay',replay,'run-id research-db output-dir')
        command('monitor',monitor,'run-id research-db observations output-dir')
        args=vars(parser.parse_args())
        args.pop('fn')(**args)


if __name__=='__main__':
    main()
