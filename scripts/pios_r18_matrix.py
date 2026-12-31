"""Require each declared R18 contract, including auxiliary tests, in JUnit."""
import argparse
import ast
import csv
import re
from pathlib import Path
from xml.etree import ElementTree as ET

AUXILIARY = {
    'test_native_metrics_validation': 'M03',
    'test_stress_and_boundaries': 'C07',
    'test_synthetic_correlations': 'C07',
    'test_monitor_thresholds': 'P05',
    'test_reject_aliased_sources': 'P03',
}


def contracts(root):
    paths = [root/'tests/test_native_r18.py', *sorted((root/'tests').glob('test_pios_r18_*.py'))]
    tests = {}
    for path in paths:
        tree = ast.parse(path.read_text(encoding='utf8'))
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith('test_'):
                continue
            key = AUXILIARY.get(fn.name, fn.name.split('_')[1])
            name = path.relative_to(root).as_posix() + '::' + fn.name
            if name in tests:
                raise ValueError('duplicate contract ' + name)
            tests[name] = key
    return tests


def outcomes(xml, required):
    observed = {}
    for node in ET.parse(xml).iter('testcase'):
        name = node.get('classname', '').replace('.', '/') + '.py::' + node.get('name', '')
        if name not in required or name in observed:
            raise ValueError('unexpected or repeated test ' + name)
        if any(child.tag in ('failure', 'error') for child in node):
            state = 'FAIL'
        elif node.find('skipped') is not None:
            state = 'NOT_RUN'
        else:
            state = 'PASS'
        observed[name] = state
    return {name: observed.get(name, 'NOT_RUN') for name in required}


def render(root, evidence='output/r18/acceptance.xml'):
    xml = root/evidence
    spec = root/'docs/pios/r18/PIOS-R18-AD-Codex.md'
    cases = {k: (given, expected) for k, given, expected in re.findall(
        r'^\| ([DWSCBMP]\d\d) \| (.*?) \| (.*?) \|$', spec.read_text(encoding='utf8'), re.M)}
    required = contracts(root)
    if len(cases) != 44 or set(required.values()) != set(cases):
        raise ValueError('checklist and test inventory disagree')
    actual = outcomes(xml, required)
    rows = []
    for key, (given, expected) in cases.items():
        nodes = [name for name, k in required.items() if k == key]
        states = [actual[name] for name in nodes]
        status = next(k for k in ('FAIL', 'NOT_RUN', 'PASS') if k in states)
        rows.append(dict(case_id=key, subcase='CLI' if key=='P04' else 'engineering',
                         test_node=' | '.join(nodes), fixture_kind='offline contract / synthetic',
                         expected=expected, actual=f'{states.count("PASS")}/{len(nodes)} pytest',
                         status=status, evidence_path=xml.relative_to(root).as_posix(), reason=given))
    rows.append(dict(case_id='P04', subcase='Web', status='DEFERRED_WEB', actual='NOT_RUN', reason='R18-E'))
    with (root/'docs/pios/r18/acceptance_matrix.csv').open('w', encoding='utf8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    if any(s!='PASS' for s in actual.values()):
        raise SystemExit('incomplete or failed engineering evidence')
    print(len(cases), 'IDs, P04 CLI only,', len(actual), 'contracts')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--evidence', default='output/r18/acceptance.xml')
    render(Path(__file__).resolve().parents[1], parser.parse_args().evidence)
