"""Render the frozen checklist from actual pytest JUnit outcomes."""
import csv
import re
from pathlib import Path
from xml.etree import ElementTree as ET


def render(root):
    xml=root/'output/r18/acceptance.xml'
    spec=root/'docs/pios/r18/PIOS-R18-AD-Codex.md'
    cases={k:(given,expected) for k,given,expected in re.findall(
        r'^\| ([DWSCBMP]\d\d) \| (.*?) \| (.*?) \|$',spec.read_text(encoding='utf8'),re.M)}
    if len(cases)!=44:
        raise ValueError('expected 44 cases')
    evidence={}
    for node in ET.parse(xml).iter('testcase'):
        key=node.get('name').removeprefix('test_')
        key=key.split('_')[0]
        if key not in cases:
            continue
        name=node.get('classname').replace('.','/')+'.py::'+node.get('name')
        state='FAIL' if any(child.tag in ('failure','error') for child in node) else (
            'NOT_RUN' if node.find('skipped') is not None else 'PASS')
        if key in evidence:
            previous,prior=evidence[key]
            name=previous+' | '+name
            if prior!='PASS':
                state=prior
        evidence[key]=(name,state)
    rows=[]
    for k,(given,expected) in cases.items():
        test,state=evidence.get(k,('','NOT_RUN'))
        rows.append(dict(case_id=k,subcase='CLI' if k=='P04' else 'engineering',test_node=test,
                         fixture_kind='offline contract / synthetic',expected=expected,
                         actual='pytest '+state,status=state,evidence_path='output/r18/acceptance.xml#'+test,
                         reason=given))
    rows.append(dict(case_id='P04',subcase='Web',status='DEFERRED_WEB',actual='NOT_RUN',reason='R18-E'))
    with (root/'docs/pios/r18/acceptance_matrix.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0],lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    if set(cases)!=set(evidence) or any(s!='PASS' for _,s in evidence.values()):
        raise SystemExit('incomplete or failed engineering evidence')
    print(len(evidence),'IDs, P04 CLI only')


if __name__=='__main__':
    render(Path(__file__).resolve().parents[1])
