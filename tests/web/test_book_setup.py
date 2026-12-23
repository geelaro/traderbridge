import pytest
from fastapi.testclient import TestClient

from api.main import create_app, get_cache
from data.cache import CacheManager
from .test_accounts import BASE, HOST, OWNER, READER

SETUP = BASE + "/setup"
HOLDINGS = "/api/v1/holdings"
HEADERS = {"Origin": HOST, "X-TraderBridge-Action": "confirm"}
BODY = {"password": OWNER[1]}


@pytest.fixture
def local(tmp_path, monkeypatch):
    primary = tmp_path / "my.db"
    monkeypatch.setenv("TRADERBRIDGE_DB", str(primary))
    cache = CacheManager()
    def client(host="127.0.0.1"):
        app = create_app()
        app.dependency_overrides[get_cache] = lambda: cache
        return TestClient(app, base_url=HOST, headers=HEADERS, client=(host, 1234))
    yield client, tmp_path / "my.db.pios.db"
    cache.close()


def test_configure_once_and_reopen(local):
    client, path = local
    with client() as c:
        assert c.get(HOLDINGS).json()["account_setup"]
        assert c.get(BASE).status_code == 403
        assert c.post(SETUP, json={"password": "short"}).status_code == 422
        assert c.post(SETUP, json=BODY, headers={"Origin": "http://localhost:5173"}).status_code == 403
        assert c.post(SETUP, json=BODY).is_success
        assert not path.exists()
        assert OWNER[1].encode() not in c.app.state.owner_setup.file.read_bytes()
        assert c.get(HOLDINGS).status_code == 401
        assert c.post(SETUP, json=BODY, auth=OWNER).status_code == 403
        assert c.get(HOLDINGS, auth=OWNER).json()["account_books"]
        assert c.post(BASE, auth=OWNER, json=dict(broker="IBKR", alias="长期")).is_success
        assert path.exists()
    with client() as c:
        assert c.get(BASE).status_code == 401
        assert c.get(BASE, auth=("owner", "incorrect")).status_code == 401
        assert c.get(BASE, auth=OWNER).json()["accounts"][0]["alias"] == "长期"
        assert not c.get(HOLDINGS, auth=OWNER).json()["account_setup"]


def test_no_remote_setup_or_takeover(local, monkeypatch):
    client, path = local
    with client("192.0.2.1") as c:
        assert not c.get(HOLDINGS).json()["account_setup"]
        assert c.post(SETUP, json=BODY).status_code == 403
    with client() as c:
        assert c.post(SETUP, json=BODY, headers={"X-Forwarded-For": "192.0.2.1"}).status_code == 403
    monkeypatch.setenv("TRADERBRIDGE_READER_PASSWORD", READER[1])
    with client() as c:
        assert c.post(SETUP, auth=READER, json=BODY).status_code == 403
        assert not c.get(HOLDINGS, auth=READER).json()["account_setup"]
    monkeypatch.delenv("TRADERBRIDGE_READER_PASSWORD")
    path.touch()
    with client() as c:
        assert c.post(SETUP, json=BODY).status_code == 403
        assert c.get(BASE).status_code == 403
    monkeypatch.setenv("TRADERBRIDGE_SANDBOX", "1")
    with client() as c:
        assert c.post(SETUP, json=BODY).status_code == 404
        assert not c.get(HOLDINGS).json()["account_setup"]


def test_preconfigured_owner_and_path(local, monkeypatch, tmp_path):
    client, path = local
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", OWNER[1])
    with client() as c:
        assert c.app.state.accounts_db == path
        assert c.get(HOLDINGS, auth=OWNER).json()["account_books"]
        assert c.post(SETUP, auth=OWNER, json=BODY).status_code == 403
        assert not path.exists()
    custom = tmp_path / "existing.pios.db"
    monkeypatch.setenv("TRADERBRIDGE_ACCOUNTS_DB", str(custom))
    with client() as c:
        assert c.app.state.accounts_db == custom
        assert c.post(BASE, auth=OWNER, json=dict(broker="FUTU", alias="保留")).is_success
        assert custom.exists() and not path.exists()


def test_restored_book_does_not_expose_manual_archive(local, monkeypatch):
    client, path = local
    path.touch()
    with client() as c:
        assert c.get("/api/v1/health").is_success
        for url in (HOLDINGS, "/api/v1/decision-cards/cycles", "/api/v1/holdings/current", "/"):
            result = c.get(url)
            assert result.status_code == 403 and "no-store" in result.headers["cache-control"]
        assert c.post(HOLDINGS, json={}).status_code == 403
    monkeypatch.setenv("TRADERBRIDGE_OWNER_PASSWORD", OWNER[1])
    with client() as c:
        assert c.get(HOLDINGS).status_code == 401
        assert c.get(HOLDINGS, auth=OWNER).is_success
