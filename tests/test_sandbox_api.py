"""Run the actual sandbox entry point in a clean process with disposable sentinels."""

import os
from pathlib import Path
import subprocess
import sys


def test_sandbox_overrides_inherited_paths_and_confines_writes(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/sandbox_api.py"
    original = tmp_path / "original.db"
    original.write_bytes(b"never open this database")
    config = tmp_path / "watchlist.toml"
    config.write_bytes(b"# unchanged")
    env = dict(os.environ, PYTHONIOENCODING="utf-8",
               TRADERBRIDGE_DB=str(original), MYTRADER_DB=str(original),
               TRADERBRIDGE_DAILY_ARCHIVE="1", TRADERBRIDGE_OWNER_PASSWORD="example-owner-secret",
               TRADERBRIDGE_READER_PASSWORD="example-reader-secret", FEISHU_WEBHOOK="private-webhook")
    check = """
import os, runpy, sys, uvicorn
from pathlib import Path
from fastapi.testclient import TestClient

def check_app(app, **kwargs):
    global sandbox
    sandbox = Path.cwd()
    assert kwargs["host"] == "127.0.0.1"
    assert os.environ["TRADERBRIDGE_DAILY_ARCHIVE"] == "0"
    assert "FEISHU_WEBHOOK" not in os.environ and "MYTRADER_DB" not in os.environ
    base = "http://127.0.0.1:8010"
    admin = ("owner", os.environ["TRADERBRIDGE_OWNER_PASSWORD"])
    reader = ("reader", os.environ["TRADERBRIDGE_READER_PASSWORD"])
    with TestClient(app, base_url=base, headers={"Origin":base,"X-TraderBridge-Action":"confirm"}) as c:
        url = "/api/v1/holdings"
        assert c.get(url).status_code == 401
        assert c.get(url, auth=reader).json()["revision"] == 0
        entry = dict(symbol="GOOGL", day="2025-02-03", kind="opening", quantity=1, price=10, revision=0)
        assert c.post(url, json=entry, auth=reader).status_code == 403
        assert c.post(url, json=entry, auth=admin).status_code == 200
        assert c.get(url, auth=reader).json()["revision"] == 1
        assert c.post(url, json=entry, auth=admin).status_code == 409
        rev = c.get("/api/v1/config", auth=admin).json()["revision"]
        change = dict(symbol="KO",active="weekly_macd",operation="add",revision=rev)
        assert c.post("/api/v1/config/watchlist",json=change,auth=admin).status_code == 200
        assert "KO" in Path("watchlist.toml").read_text()
        assert c.post("/api/v1/risk-report/send",json={"token":"fake"},auth=admin).status_code == 403
        assert Path("sandbox.db").is_file()
        assert not Path("sandbox.db.archive.db").exists()

uvicorn.run = check_app
sys.argv = [sys.argv[1]]
runpy.run_path(sys.argv[0], run_name="__main__")
assert not sandbox.exists()
"""
    result = subprocess.run([sys.executable, "-c", check, str(script)], env=env, cwd=tmp_path,
                            capture_output=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    assert "本机演练环境" in result.stdout
    assert "example-owner-secret" not in result.stdout + result.stderr
    assert not (tmp_path / "logs").exists()
    assert original.read_bytes() == b"never open this database"
    assert config.read_bytes() == b"# unchanged"
