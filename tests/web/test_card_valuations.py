from datetime import date

import pandas as pd
import pytest

from api.routes import research
from .support import _client, _Provider


def test_card_prices_are_bounded_and_missing_symbols_remain_visible(monkeypatch):
    monkeypatch.setattr(research, "_today", lambda: date(2026, 12, 15))
    provider = _Provider()
    provider.frames["GOOGL"] = pd.DataFrame(
        {"Close": [250, 0, 800]}, index=pd.to_datetime(["2026-12-11", "2026-12-14", "2026-12-15"])
    )
    with _client(provider) as client:
        url = "/api/v1/decision-cards/valuations?date="
        for day in ("2026-12-10", "2026-12-16"):
            assert client.get(url + day).status_code == 422
        assert not provider.calls
        result = client.get(url + "2026-12-14").json()
        rows = {r["symbol"]: r for r in result["items"]}
        assert len(rows) == 5
        assert rows["BRK.B"]["close"] is None
        assert rows["KO"]["implied_growth_pct"] is None
        row = rows["GOOGL"]
        assert row["close"] == 250 and row["price_date"] == "2026-12-11"
        pe = 250 * 122.94 / (2353.1 - 1290.52 + 233.0488788299141)
        assert row["adjusted_pe"] == pytest.approx(pe)
        assert row["implied_growth_pct"] == pytest.approx(100 * (1.1 * (pe / 25)**0.2 - 1))
        assert client.get(url + "2026-12-15").json()["items"][0]["close"] == 800
