from types import SimpleNamespace

import pytest

from api.services import position_size
from .test_accounts import READER, book
from .test_decisions import EVIDENCE, FACT, URL, approve, board, ready, save

SIZE = URL + "/size"


def request(item, key=1):
    return dict(asset_id=item["asset_id"], horizon=item["horizon"], decision_id=key,
                risk_pct="1", entry="20", exit_price="18")


def test_approval_required(ready):
    c, item = ready
    body = request(item)
    assert c.post(SIZE, json=body, auth=READER).status_code == 403
    assert c.post(SIZE, json=body, headers={"Origin": ""}).status_code == 403
    assert c.post(SIZE, json=body).status_code == 409
    key = approve(c, item).json()["id"]
    assert c.post(SIZE, json=request(item, key+1)).status_code == 409
    for change in (dict(capital="1000"), dict(loss="99"), dict(entry=20), dict(lot=True)):
        assert c.post(SIZE, json=dict(request(item, key), **change)).status_code == 422
    save(c, EVIDENCE, dict(id=next(iter(item["evidence"])), previous=1,
                           item=dict(FACT, reason="修订", statement="新版")))
    assert c.post(SIZE, json=request(item, key)).status_code == 409


def test_extension_failure_isolated(ready, monkeypatch):
    c, item = ready
    body = request(item, approve(c, item).json()["id"])
    before = board(c, item)

    def missing(name):
        raise ImportError(name)

    def excessive(**inputs):
        return dict(quantity=5, cash_required="101.000000", risk_budget="10.000000", planned_loss="10.000000")

    for loader in (missing, lambda _: SimpleNamespace(API_VERSION=1, size_long=excessive), lambda _: SimpleNamespace(API_VERSION=2),
                   lambda _: SimpleNamespace(API_VERSION=1, size_long=lambda **kw: {})):
        monkeypatch.setattr(position_size, "import_module", loader)
        assert c.post(SIZE, json=body).status_code == 503
        assert board(c, item) == before


def test_native_size(ready):
    pytest.importorskip("pios_core")
    c, item = ready
    key = approve(c, item).json()["id"]
    body = request(item, key)
    before = board(c, item)
    assert c.post(SIZE, json=body).json() == dict(
        decision_id=key, simulation_only=True, currency="USD", api_version=1,
        quantity=5, risk_budget="10.000000", cash_required="100.000000", planned_loss="10.000000")
    assert c.post(SIZE, json=dict(body, risk_pct="0.4")).json()["quantity"] == 2
    for change in (dict(lot=6), dict(exit_price="20"), dict(cost="0.0000001"), dict(risk_pct="NaN")):
        assert c.post(SIZE, json=dict(body, **change)).status_code == 422
    assert board(c, item) == before
