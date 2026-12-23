from datetime import date, timedelta

import pytest

from data import holdings, ledger_backup
from .test_holding_cycles import DAY, OPEN, URL, client, sample

CARDS = "/api/v1/decision-cards"
PATH = CARDS + "/cycles"


def report(client, day=DAY):
    response = client.get(PATH, params={"date": day})
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers["cache-control"]
    return response.json()


def note(key, reason, **extra):
    body = dict(symbol="KO", day=DAY, previous_id=0, revision=4, fields=dict(reason=reason))
    if key:
        body["cycle_id"] = key
    return {**body, **extra}


def test_separate_snapshots_replay_and_totals(client, sample):
    historical = report(client, OPEN["day"])
    assert not sample and len(historical["items"]) == 1
    assert historical["items"][0]["holding_days"] == 1
    assert historical["summaries"][0]["combined"]["cumulative"] == "-105.00"
    for key in [1, 3]:
        body = note(key, str(key))
        assert client.post(CARDS, json=body).is_success
        assert client.post(CARDS, json=body).status_code == 409
    assert client.post(CARDS, json=note(3, "new", previous_id=2)).is_success
    assert client.post(CARDS, json=note(3, "bad", symbol="SPY")).status_code == 409
    assert client.post(CARDS, json=note(3, "bad", day=OPEN["day"])).status_code == 409
    assert client.post(CARDS, json=note(1, "bad", previous_id=1, revision=3)).status_code == 409
    assert client.post(CARDS, json=note(1, "bad"), headers={"Origin":"https://other.invalid"}).status_code == 403
    assert not report(client, OPEN["day"])["items"][0]["reviews"]
    book = report(client)
    old, active = book["items"]
    assert old["closed_on"] == OPEN["day"] and old["quote"] is None
    assert old["reviews"][0]["fees"] == "5.00" and old["reviews"][0]["realized"] == "-100.00"
    assert [n["fields"]["reason"] for n in active["reviews"]] == ["new", "3"]
    assert active["entry_ids"] == [3, 4] and active["intraday"]["totals"]["net"] == "18.00"
    total, = book["summaries"]
    assert total["currency"] == "USD" and total["intraday"]["net"] == "18.00"
    assert [(total[k]["cumulative"], total[k]["fees"]) for k in ("historical", "current", "combined")] == [
        ("-105.00","5.00"), ("67.00","3.00"), ("-38.00","8.00")]
    assert client.get(PATH, params={"date": str(date.today()+timedelta(days=1))}).status_code == 422


def test_legacy_and_changed_cycles_require_confirmation(client, sample):
    assert client.post(CARDS, json=note(None, "legacy", day=OPEN["day"])).is_success
    assert client.post(CARDS, json=note(None, "ambiguous", previous_id=1)).is_success
    assert client.post(CARDS, json=note(3, "third")).is_success
    book = report(client)
    assert book["items"][0]["reviews"][0]["fields"]["reason"] == "legacy"
    assert [n["fields"]["reason"] for n in book["pending"]] == ["ambiguous"]
    saved = book["items"][1]["reviews"][0]
    change = dict(OPEN, kind="buy", entry_id=3, price=100, fee=2, revision=4)
    assert client.post(URL+"/correct", json=change).is_success
    merged = report(client)
    assert saved in merged["pending"] and not merged["items"][0]["reviews"]
    assert client.post(URL+"/correct", json=dict(change, day=DAY, revision=5)).is_success
    split = report(client)
    assert saved in split["pending"] and not split["items"][1]["reviews"]
    assert client.post(CARDS, json=note(3, "reassessed", revision=6)).is_success
    assert client.post(URL, json=dict(symbol="KO", revision=6, kind="undo", entry_id=4)).is_success
    assert any(n["fields"]["reason"] == "reassessed" for n in report(client)["pending"])


def test_manual_cycle_backup_keeps_edits_pairs_and_notes(client, sample, tmp_path):
    edit = dict(OPEN, kind="buy", day=DAY, entry_id=3, price=101, fee=2, revision=4)
    assert client.post(URL+"/correct", json=edit).is_success
    pair = dict(symbol="KO", day=DAY, revision=5, version=0, save=True,
                pairs=[dict(buy_id=3, sell_id=4, quantity="2")])
    assert client.post(URL+"/intraday", json=pair).is_success
    assert client.post(CARDS, json=note(3, "audit", revision=5)).is_success
    path = tmp_path/"test.db"
    copy = tmp_path/"restored.db"
    archive = tmp_path/"backup"
    password = "test-only-password"
    ledger_backup.backup(path, archive, password)
    ledger_backup.restore(archive, copy, password)
    def snapshot(file):
        with holdings.ledger(file) as db:
            return ledger_backup._snapshot(db, ledger_backup.TABLES + (
                "manual_entry_edits", "manual_intraday", "manual_cycle_reviews"))
    assert snapshot(path) == snapshot(copy)
