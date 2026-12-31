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
