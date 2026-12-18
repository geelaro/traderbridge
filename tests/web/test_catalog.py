from datetime import date, timedelta

from api.services import research, today
from data.cache import CacheManager
from .support import _Provider, _client


def test_history_endpoints_deduplicate_and_filter_without_rescanning(tmp_path):
    provider = _Provider()
    cache = CacheManager(db_path=str(tmp_path / "history.db"))
    first = (date.today() - timedelta(days=2)).isoformat()
    second = (date.today() - timedelta(days=1)).isoformat()
    cache.save_signal(second, "AAPL", "weekly_macd_kdj", first, 1,
                      152.0, 2.0, '{"_action":"open_long","RSI":55}')
    # A late backfill has a higher SQLite ID, but an older observation.
    cache.save_signal(first, "AAPL", "weekly_macd_kdj", first, 1,
                      150.0, 1.0, '{"_action":"open_long","RSI":40}')
    cache.save_signal(second, "AAPL", "spy_ma_breakout", second, 0,
                      152.0, 2.0, "{}")
    cache.record_decision("trade_buy", symbol="AAPL", context={"risk_light": "yellow"})
    cache.record_alert("risk_light", {"level": "yellow"})
    with _client(provider, cache=cache) as client:
        signals = client.get("/api/v1/history/signals?days=7")
        inactive = client.get("/api/v1/history/signals?days=7&only_active=false&action=hold")
        decisions = client.get("/api/v1/history/decisions?days=7&symbol=AAPL")
        alerts = client.get("/api/v1/history/alerts?days=7&alert_type=risk_light")
        invalid = client.get("/api/v1/history/signals?days=999")
    assert signals.status_code == 200, signals.text
    assert signals.json()["event_count"] == 1
    assert signals.json()["items"][0]["confirmations"] == 2
    assert signals.json()["items"][0]["last_confirmed"] == second
    assert signals.json()["items"][0]["atr"] == 2.0
    assert signals.json()["items"][0]["price"] == 152.0
    assert signals.json()["items"][0]["indicators"]["RSI"] == 55
    assert inactive.json()["event_count"] == 1
    assert decisions.json()["counts"] == {"trade_buy": 1}
    assert decisions.json()["by_risk_light"]["yellow"]["trade_buy"] == 1
    assert decisions.json()["attribution"]["n_unmatched"] == 1
    assert alerts.json()["by_type"] == {"risk_light": 1}
    assert invalid.status_code == 422
    cache.close()


def test_config_cards_and_strategy_comparison_are_bounded(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(research, "build_single_backtest", lambda symbol, name, years, target, provider: {
        "data_as_of": "2024-02-23",
        "metrics": {
            "sharpe_ratio": 2.0 if name == "weekly_macd_kdj" else 1.0,
            "total_return_pct": 10.0, "max_drawdown_pct": -5.0,
            "win_rate_pct": 50.0, "total_trades": 3,
        },
    })
    with _client(provider) as client:
        config = client.get("/api/v1/config")
        cards = client.get("/api/v1/examples/decision-cards")
        html = client.get("/api/v1/examples/decision-cards/html")
        invalid_file = client.get("/api/v1/examples/decision-cards/../../watchlist.toml")
        comparison = client.get(
            "/api/v1/research/strategy-comparison?symbol=AAPL&years=2"
            "&strategy=turtle_trading&strategy=weekly_macd_kdj&date=2024-02-23"
        )
        unknown = client.get("/api/v1/research/strategy-comparison?symbol=AAPL&strategy=bad")
    assert config.status_code == 200
    assert config.json()["watchlist"][0]["symbol"] == "AAPL"
    assert "log" not in config.json()["settings"]
    assert cards.status_code == 200
    assert len(cards.json()["files"]) == 3
    assert html.status_code == 200
    assert html.headers["content-type"].startswith("text/html")
    assert invalid_file.status_code in (404, 422)
    assert comparison.status_code == 200, comparison.text
    assert [row["strategy"] for row in comparison.json()["rows"]] == [
        "weekly_macd_kdj", "turtle_trading",
    ]
    assert unknown.status_code == 422
