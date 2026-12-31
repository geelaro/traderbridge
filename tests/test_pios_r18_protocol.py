import pytest
from data.pios_validation_snapshot import protocol, SPEC, CONFIG, digest, encode


def test_W04(tmp_path):
    p = protocol()
    assert digest(encode(p)) == "8be3d65e026c4312ed9e27e9cdf0d56af53d5af48976a1e7e6fed33ca871de6e"
    assert digest(SPEC.read_bytes()) == "937160191f67dce490b9f3182209d297cb2ad7037e79c6fb6ae845d29345ee23"
    raw = CONFIG.read_text()
    for changed in [raw.replace('"hi":20','"hi":22'),raw.replace('"C1":[1','"C1":[0'),
                    '{"id":0,'+raw[1:], '{"extra":0,'+raw[1:],raw.replace('1260','NaN')]:
        f = tmp_path/'protocol.json'
        f.write_text(changed)
        with pytest.raises(ValueError):
            protocol(f)


def test_P06_incomplete_evidence_cannot_pass(tmp_path):
    from scripts.pios_r18_matrix import outcomes
    f=tmp_path/'evidence.xml'
    f.write_text('<testsuite><testcase classname="tests.sample" name="test_D01"/>'
                 '<testcase classname="tests.sample" name="test_D01_extra"><skipped/></testcase>'
                 '<testcase classname="tests.sample" name="test_D02"><failure/></testcase></testsuite>')
    names=['tests/sample.py::test_'+x for x in ('D01','D01_extra','D01_missing','D02')]
    assert list(outcomes(f,names).values())==['PASS','NOT_RUN','NOT_RUN','FAIL']
    with pytest.raises(ValueError):
        outcomes(f,names[:-1])
