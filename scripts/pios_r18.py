"""Manual offline research only."""
import argparse
import os
import tempfile


def inputs(snapshot,config):
    from data.pios_validation_snapshot import HASH,RULES,protocol,safe,encode,digest,unique,sessions,END
    import json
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
    if any(not x['close'] or not x['vix'] or x['issue'] in ('INVALID_SCALE','CHECK_SPLIT','UNKNOWN_SOURCE') for x in main):
        for a in work:
            if a['status']=='REGISTERED':
                a['status']='DATA_INSUFFICIENT'
        table(out/'experiments.csv',work)
        save('gate_report.json',{'engineering_status':'BLOCKED','evidence_status':'DATA_INSUFFICIENT'})
        raise ValueError('incomplete calendar')
    b=list(v.bars(main))
    v.native()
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
    metrics,ci,gates=v.evaluate(p,work,paths,False)
    daily=[x for r in paths.values() for x in r]
    for x in daily:
        prefix='.'.join(x['name'].split('.')[:2])+'.'
        for arm in ('B0','B2'):
            x['excess_'+arm]=x['ret']-paths[prefix+arm][x['index']-630]['ret'] if x['index']>630 else None
    events=[x for x in daily if any(x[k] for k in ('raw','action','restore','pending','cancel','missing'))]
    table(out/'daily_nav.csv',daily)
    table(out/'events.csv',events)
    table(out/'metrics.csv',metrics)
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
    hashes={k:digest(encode(value)) for k,value in dict(daily=daily,events=events,metrics=metrics,ci=ci,gates=gates,stress=stress,experiments=work).items()}
    result=digest(encode(hashes))
    save('hashes.json',dict(economic=result,**hashes))
    return result,daily,events,metrics,gates


def run(snapshot,protocol,output_dir):
    from analysis.pios_validation import matrix
    from data.pios_validation_snapshot import fresh,HASH
    p,m,rows=inputs(snapshot,protocol)
    print(calculate(fresh(output_dir),p,m,rows,matrix(p,HASH))[0])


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
        command('audit',audit,'cache-db vix-db as-of output-dir').add_argument('--synthetic',action='store_true')
        command('run',run,'snapshot protocol output-dir')
        args=vars(parser.parse_args())
        args.pop('fn')(**args)


if __name__=='__main__':
    main()
