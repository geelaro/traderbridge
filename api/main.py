"""Local dashboard API and optional production React bundle.

Run with: pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
from pathlib import Path

from utils.bootstrap import setup_runtime

setup_runtime()

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from utils.logging import AccessLogFilter
from api.access import DashboardAccess
from api.archive_scheduler import lifespan
from api.dependencies import get_cache, get_config, get_provider
from api.routes import holdings, performance, research, risk, settings, today

__all__ = ["app", "get_cache", "get_config", "get_provider", "mount_dashboard"]

app = FastAPI(title="TraderBridge Local API", version="1.0.0", lifespan=lifespan)
app.add_middleware(DashboardAccess)
logging.getLogger("uvicorn.access").addFilter(AccessLogFilter())


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


for section in (today, holdings, research, performance, risk, settings):
    app.include_router(section.router, prefix="/api/v1")


def mount_dashboard(application: FastAPI, dist: Path) -> None:
    """Serve only compiled assets and known UI routes, never the project tree."""
    index = dist / "index.html"
    if not index.is_file() or not (dist / "assets").is_dir():
        return
    application.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    def frontend():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    for route in ("/", "/holdings", "/settings", "/research", "/performance", "/risk",
                  "/research/{view}", "/performance/{view}", "/risk/{view}"):
        application.add_api_route(route, frontend, methods=["GET"], include_in_schema=False)


mount_dashboard(app, Path(__file__).resolve().parents[1] / "frontend" / "dist")
