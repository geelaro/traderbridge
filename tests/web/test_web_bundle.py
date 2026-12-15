from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.main import mount_dashboard


def test_dashboard_serves_compiled_assets_and_deep_links_only(tmp_path):
    dist = tmp_path / "dist"
    app = FastAPI()
    mount_dashboard(app, dist)
    with TestClient(app) as client:
        assert client.get("/").status_code == 404
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<main>Dashboard</main>")
    (dist / "assets" / "app.js").write_text("void 0")
    (dist / "private.txt").write_text("not public")
    mount_dashboard(app, dist)
    with TestClient(app) as client:
        for path in ("/", "/holdings", "/settings", "/research/cards", "/performance/decisions", "/risk/report"):
            assert client.get(path).text == "<main>Dashboard</main>"
        assert client.get("/assets/app.js").text == "void 0"
        for path in ("/private.txt", "/api/v1/missing", "/watchlist.toml", "/assets/missing"):
            assert client.get(path).status_code == 404
