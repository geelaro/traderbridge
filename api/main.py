"""Local dashboard API and optional production React bundle.

Run with: pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path

from utils.bootstrap import setup_runtime

setup_runtime()

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from utils.logging import AccessLogFilter
from api.access import DashboardAccess
from api.book_setup import LocalOwner, book_path
from api.archive_scheduler import lifespan as archive_lifespan
from api.briefing_scheduler import lifespan as briefing_lifespan
from api.r18_scheduler import lifespan as r18_lifespan
from api.today_warmup import warm_today
from api.dependencies import dashboard_resources, get_cache, get_config, get_provider
from api.routes import holdings, performance, research, risk, settings, today

__all__ = ["app", "create_app", "get_cache", "get_config", "get_provider", "mount_dashboard"]

logging.getLogger("uvicorn.access").addFilter(AccessLogFilter())


@asynccontextmanager
async def lifespan(application):
    async with (dashboard_resources(), archive_lifespan(application) as stop,
                briefing_lifespan(stop), r18_lifespan(application, stop)):
        task = None
        if (os.getenv("TRADERBRIDGE_TODAY_WARMUP", "1") != "0"
                and os.getenv("TRADERBRIDGE_SANDBOX") != "1"):
            task = asyncio.create_task(asyncio.to_thread(warm_today, stop))
        try:
            yield
        finally:
            stop.set()
            if task:
                # Cancelling a to_thread task does not stop the underlying thread.
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    await task
                    raise


def health() -> dict[str, str]:
    return {"status": "ok"}


def mount_dashboard(application: FastAPI, dist: Path) -> None:
    """Serve only compiled assets and known UI routes, never the project tree."""
    index = dist / "index.html"
    if not index.is_file() or not (dist / "assets").is_dir():
        return
    application.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    def frontend():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    for route in ("/", "/wealth", "/holdings", "/settings", "/research", "/performance", "/risk",
                  "/research/{view}", "/performance/{view}", "/risk/{view}"):
        application.add_api_route(route, frontend, methods=["GET"], include_in_schema=False)


def create_app() -> FastAPI:
    """Keep middleware and dependency overrides local to each application."""
    application = FastAPI(title="TraderBridge Local API", version="1.0.0", lifespan=lifespan)
    path = book_path()
    setup = LocalOwner(path) if path else None
    application.state.owner_setup = setup
    application.add_middleware(DashboardAccess, setup=setup)
    application.add_api_route("/api/v1/health", health, methods=["GET"])
    for section in (today, holdings, research, performance, risk, settings):
        application.include_router(section.router, prefix="/api/v1")
    if path:
        from api.routes.accounts import router
        application.state.accounts_db = path
        application.include_router(router, prefix="/api/v1")
    mount_dashboard(application, Path(__file__).resolve().parents[1] / "frontend" / "dist")
    return application


app = create_app()
