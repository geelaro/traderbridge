from contextlib import closing
from datetime import datetime
import sqlite3

import pytest

from api.services.briefing_preview import preview as manual
from .test_briefings import DAY, MORNING, NOON, client, confirm, preview
from .test_briefing_reviews import AM, PM, proposal, save
from .test_research_evidence import FACT, URL, propose


def test_manual_preview_freezes_citations_and_reviews(client):
    c = client
    confirm(c, preview(c, MORNING))
    save(c, proposal(c, AM, "morning", "original"))
    confirm(c, preview(c, dict(NOON, content="SPCX 风险：波动")))
    save(c, proposal(c, PM, "changed"))
    claim = dict(FACT, briefing=PM, acquired_at=NOON["acquired_at"])
    first = c.post(URL+"/confirm", json=propose(c, claim)).json()
    cutoff = datetime.fromisoformat(first["recorded_at"])
    save(c, proposal(c, AM, "morning", "later"))
    save(c, proposal(c, PM, "unchanged"))
    revised = dict(claim, briefing=AM, statement="changed link", reason="correction")
    result = c.post(URL+"/confirm", json=propose(c, revised, id=first["id"], previous=1))
    assert result.status_code == 200
    before = c.path.read_bytes()
    historical = manual(c.path, **PM, as_of=cutoff)
    assert historical["mode"] == "manual" and not historical["issues"]
    assert historical["morning"]["review"]["assessment"]["reason"] == "original"
    assert historical["review"]["revision"] == 1
    assert historical["text_delta"]["added"] == ["SPCX 风险：波动"]
    assert "风险" not in historical["pending_spcx"] and len(historical["pending_spcx"]) == 6
    assert [(r["id"], r["version"]) for r in historical["evidence"]] == [(first["id"], 1)]
    latest = manual(c.path, **PM)
    assert latest["review"]["revision"] == 2 and latest["morning"]["review"]["revision"] == 2
    assert latest["evidence"] == [] and manual(c.path, **AM)["evidence"][0]["version"] == 2
    assert before == c.path.read_bytes()


def test_missing_baseline_and_corrupt_edition(client):
    c = client
    confirm(c, preview(c, NOON))
    confirm(c, preview(c, MORNING))
    report = manual(c.path, **PM)
    assert report["morning"] is None and len(report["issues"]) == 3
    assert report["text_delta"]["state"] == "missing_baseline"
    assert len(report["pending_spcx"]) == 7
    with pytest.raises(ValueError, match="尚无"):
        manual(c.path, **PM, as_of=datetime.fromisoformat("2025-01-01T00:00:00+00:00"))
    for stamp in ("2026-01-05T00:00:00", "2099-01-01T00:00:00+08:00"):
        with pytest.raises(ValueError, match="截止时间"):
            manual(c.path, **PM, as_of=datetime.fromisoformat(stamp))
    with closing(sqlite3.connect(c.path)) as db, db:
        db.execute("UPDATE research_briefings SET content='altered'")
    with pytest.raises(ValueError, match="摘要"):
        manual(c.path, **PM)


def test_standalone_preview_defaults_to_references(client, tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    c = client
    confirm(c, preview(c, MORNING))
    save(c, proposal(c, AM, "morning", "private assessment"))
    claim = dict(FACT, briefing=AM, statement="private claim")
    first = c.post(URL+"/confirm", json=propose(c, claim)).json()
    script = Path(__file__).resolve().parents[2] / "scripts" / "briefing_preview.py"
    cmd = [sys.executable, str(script), c.path.name, "--day", DAY, "--slot", "08:00", "--version", "1"]
    before = c.path.read_bytes()

    def run(*flags, code=0):
        proc = subprocess.run(cmd+list(flags), cwd=tmp_path, capture_output=True, text=True,
                              encoding="utf-8", timeout=15)
        assert proc.returncode == code, proc.stderr
        if code:
            assert not proc.stdout and "private" not in proc.stderr
        else:
            return json.loads(proc.stdout)

    summary = run("--as-of", first["recorded_at"])
    assert summary["evidence"][0]["id"] == first["id"] and summary["review_revision"] == 1
    assert "private" not in str(summary) and MORNING["source"] not in str(summary)
    details = run("--details")
    assert details["edition"]["content"] == MORNING["content"]
    assert details["evidence"][0]["statement"] == "private claim"
    run("--as-of", "2026-01-05T00:00:00", code=2)
    assert before == c.path.read_bytes()
    with closing(sqlite3.connect(c.path)) as db, db:
        db.execute("UPDATE briefing_reviews SET payload='private malformed'")
    run("--details", code=2)
