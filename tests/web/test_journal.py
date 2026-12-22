from datetime import date, timedelta

from api.services import journal
from data import account_ledger as ledger
from data.ledger_backup import backup, restore
from .test_accounts import BASE, READER, book, connect, preview, register
from .test_decisions import ready, save
from .test_opportunity_reviews import URL as REVIEWS, note

URL = BASE+"/journal"


def test_diary_version_and_permissions(book):
    with connect() as c:
        assert c.get(URL, auth=READER).status_code == 403
        assert c.get(URL).status_code == 409 and not book.exists()
        register(c)
        today = c.get(URL).json()["today"]
        body = dict(kind="diary", day=today, text="重新核对资本开支", minutes=25, previous=0)
        for changes in [dict(day=(date.fromisoformat(today)+timedelta(days=1)).isoformat()),
                        dict(minutes=True), dict(minutes=1441), dict(text="  ")]:
            assert c.post(URL+"/preview", json=dict(body, **changes)).status_code == 422
        assert c.post(URL+"/preview", json=body, auth=READER).status_code == 403
        assert c.post(URL+"/preview", json=body, headers={"Origin": ""}).status_code == 403
        token = preview(c, URL, body)
        with ledger.transaction(book) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        save(c, URL, body)
        assert c.post(URL+"/confirm", json=token).status_code == 409
        save(c, URL, dict(body, minutes=30, previous=1))
        assert [r["snapshot"]["minutes"] for r in c.get(URL).json()["history"]] == [30, 25]


def test_approved_rules_and_restore(ready, book, tmp_path):
    c, item = ready
    first = save(c, REVIEWS, note(item))["id"]
    body = dict(kind="rule", subject="估值纪律", reason="独立复算后采用", review_id=first, previous=0)
    assert c.post(URL+"/confirm", json=preview(c, URL, body)).status_code == 422
    assert not c.get(URL).json()["history"]

    def approve(data):
        token = dict(preview(c, URL, data), approve=True)
        assert c.post(URL+"/confirm", json=token).status_code == 200
        assert c.post(URL+"/confirm", json=token).status_code == 409

    approve(body)
    second = save(c, REVIEWS, note(item, previous=1, proposal="降低增长假设"))["id"]
    assert c.post(URL+"/preview", json=dict(body, previous=1)).status_code == 409
    approve(dict(body, previous=1, review_id=second))
    approve(dict(body, previous=2, restore=1, review_id=None))
    history = c.get(URL).json()["history"]
    assert [r["version"] for r in history] == [3, 2, 1]
    assert [r["review_id"] for r in history] == [first, second, first]
    assert history[0]["snapshot"]["text"] == history[2]["snapshot"]["text"]
    vault, restored = tmp_path/"journal.vault", tmp_path/"copy.pios.db"
    backup(book, vault, "test-password-123", accounts=True)
    restore(vault, restored, "test-password-123", accounts=True)
    assert journal.board(restored)["history"] == history


def test_report_as_of_and_maturity(ready, monkeypatch):
    from api.services import opportunity_reviews
    from importlib.util import find_spec

    c, item = ready
    now = journal._now()
    day = now.date().isoformat()
    url = URL+"/report?period=month&day="+day
    assert c.get(url, auth=READER).status_code == 403
    assert c.get(URL+"/report?period=bad").status_code == 422
    entry = dict(kind="diary", day=day, previous=0, minutes=20, text="比较原判断")
    save(c, URL, entry)
    save(c, REVIEWS, note(item))
    assert c.post(REVIEWS+"/preview", json=note(item, previous=1, realized_scenario="base")).status_code == 422
    prior = c.get(url).json()
    assert prior["early"] == 1 and not prior["samples"] and prior["minutes"] == 20
    later = now + timedelta(days=11)
    monkeypatch.setattr(journal, "_now", lambda: later)
    monkeypatch.setattr(opportunity_reviews, "_now", lambda: later)
    save(c, URL, dict(entry, previous=1, minutes=35))
    save(c, REVIEWS, note(item, previous=1, outcome="poor", realized_scenario="bear"))
    assert c.get(url).json() == prior
    report = c.get(URL+"/report?period=week").json()
    assert report["samples"] == 1 and report["counts"] == {"good_poor": 1}
    if find_spec("pios_core"):
        assert report["rates"][0][:2] == [.2, 1.0]
