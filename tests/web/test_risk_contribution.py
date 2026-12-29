import sqlite3
from types import SimpleNamespace

import exchange_calendars as xcals
import pytest

from api.dependencies import get_cache
from .test_accounts import READER, WEALTH, add_fund, book, connect, preview, register
from .test_decisions import save


def test_confirmed_risk_windows(book, tmp_path):
    core = pytest.importorskip("pios_core")
    if not hasattr(core, "risk_contribution"):
        pytest.skip("needs pios_core 0.23.0")
    url = WEALTH + "/risk-contribution"
    cache = tmp_path / "prices.db"
    day = "2025-02-05"
    days = [s.date().isoformat() for s in xcals.get_calendar("XNYS").schedule.loc[:day].tail(61).index]
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=cache)
        assert c.get(url, auth=READER).status_code == 403
        assert c.get(url).status_code == 409
        a, b = register(c), register(c, "账户乙")
        for key in (a, b):
            add_fund(c, key, "opening", 500, "initial", debt="0")
            assert c.post(key+"/confirm", json=preview(c, key)).is_success
        plan = dict(base="USD", day=day, complete=True, reserve="0",
                    scope={k.split("/")[-1]: "invest" for k in (a, b)},
                    prices={"GOOGL": dict(value="50", day=day, source="样本")})
        save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
        with sqlite3.connect(cache) as db:
            db.execute("CREATE TABLE ohlcv_daily(symbol TEXT,date TEXT,close REAL,source TEXT)")
            db.executemany("INSERT INTO ohlcv_daily VALUES ('GOOGL',?,?,'fixture')",
                           [(d, 50+i%3) for i,d in enumerate(days)])
            db.execute("INSERT INTO ohlcv_daily VALUES ('GOOGL','2025-02-06',1000,'future')")
        data = c.get(url).json()
        assert data["symbols"] == ["GOOGL"] and data["sessions"] == days
        for w in data["windows"]:
            assert w["coverage"] == 1 and w["metrics"]["weights"] == [0.5]
            assert w["metrics"]["contributions"] == pytest.approx([1])
        with sqlite3.connect(cache) as db:
            db.execute("DELETE FROM ohlcv_daily WHERE date=?", (days[10],))
        updated = c.get(url).json()
        assert updated["price_revision"] != data["price_revision"]
        short, long = updated["windows"]
        assert short["metrics"] and long["metrics"] is None and long["samples"] == 58
        assert long["missing"]["GOOGL"] == [days[10]]
        add_fund(c, a, "deposit", 20, "new", day=day)
        stale = c.get(url).json()
        assert stale["issues"] and not stale["windows"]


def test_risk_underlying_overlap_and_shock(book, tmp_path):
    from .test_exposure import seed, sample

    pytest.importorskip("pios_core")
    url = WEALTH + "/risk-contribution/exposure"
    with connect() as c:
        c.app.dependency_overrides[get_cache] = lambda: SimpleNamespace(db_path=tmp_path / "empty.db")
        seed(c)
        plan = c.get(WEALTH+"?version=1").json()["plan"]
        plan["reserve"] = "3000"
        save(c, WEALTH, dict(revision=c.get(WEALTH).json()["revision"], plan=plan))
        body = dict(sample(), version=3, budget_version=0, drop_pct="10")
        assert c.post(url, json=body, auth=READER).status_code == 403
        assert c.post(url, json=body, headers={"Origin": ""}).status_code == 403
        assert c.post(url, json=dict(body, version=1)).status_code == 409
        assert c.post(url, json=dict(body, budget_version=1)).status_code == 409
        assert c.post(url, json=dict(body, drop_pct="101")).status_code == 422
        before = book.read_bytes()
        response = c.post(url, json=body)
        assert response.is_success, response.text
        r = response.json()
        assert r["symbols"] == ["NVDA"] and r["values"] == ["1400.000000"]
        assert r["exposure"]["unknown"] == "4600.000000"
        assert r["exposure"]["selected"]["TESTA"]["edition"]["revision"] == 2
        assert all(not w["metrics"] for w in r["windows"])
        for row in r["exposure"]["groups"]["factor"]:
            if row["label"]:
                assert row["pct"] == "20.0000" and row["loss_pct"] == "2.0000"
                assert row["loss"] == "140.000000"
            else:
                assert "loss" not in row
        assert book.read_bytes() == before
        for revision in body["funds"]["TESTA"]["editions"]:
            revision["components"] = [dict(symbol="NEW", weight_pct="100")]
        unknown = c.post(url, json=body).json()
        assert unknown["issues"] and not unknown["windows"]
        body["stocks"]["NEW"] = dict(currency="USD")
        assert c.post(url, json=body).json()["symbols"] == ["NEW", "NVDA"]
        for revision in body["funds"]["TESTA"]["editions"]:
            revision["components"] *= 2
        assert c.post(url, json=body).status_code == 422


@pytest.mark.parametrize("window", [20, 60])
def test_r15_golden_closes_and_candidate_limit(window):
    """Independent R15 fixture: orthogonal, zero-mean shocks with unit annual variance."""
    from decimal import Decimal

    core = pytest.importorskip("pios_core")
    if not hasattr(core, "candidate_risk"):
        pytest.skip("needs pios_core 0.25.0")
    scale = (Decimal(window - 1) / (252 * window)).sqrt()

    def closes(shocks):
        price = Decimal("10000")
        marks = [str(price)]
        for i in range(window):
            price *= 1 + scale * Decimal(shocks[i % 4])
            marks.append(format(price, ".6f"))
        return marks

    # A = .30 X, B = .36 X + .48 Y. X=(+,-,+,-), Y=(+,+,-,-).
    prices = [closes([".30", "-.30", ".30", "-.30"]), closes([".84", ".12", "-.12", "-.84"])]
    inputs = ("1000", ["500", "500"], prices, window)
    risk = core.risk_contribution(*inputs)
    assert risk["volatilities"] == pytest.approx([.30, .60], abs=1e-8)
    assert risk["correlations"][0][1] == pytest.approx(.6, abs=1e-8)
    assert risk["annual_variance"] == pytest.approx(.1665, abs=1e-8)
    assert risk["contributions"] == pytest.approx([11/37, 26/37], abs=1e-8)
    assert sum(risk["contributions"]) == pytest.approx(1)
    for limit, blocked in [("40.8", True), ("40.81", False)]:
        vol, left, share, exceeded = core.candidate_risk(*inputs, 1, limit)
        assert vol == pytest.approx(.1665**.5, abs=1e-8)
        assert left == pytest.approx(float(limit)/100 - vol)
        assert share == pytest.approx(26/37, abs=1e-8)
        assert exceeded is blocked
