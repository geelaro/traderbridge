"""Local HTTP API for gradually replacing the Streamlit dashboard.

Run with: pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache

from utils.bootstrap import setup_runtime

setup_runtime()

from fastapi import Depends, FastAPI, Query

from api.schemas import (
    ContextResponse,
    MarketStateResponse,
    PositionsResponse,
    SignalsResponse,
)
from api.services.today import (
    build_context,
    build_market_state,
    build_positions,
    build_signals,
)
from data import DataProvider
from utils.env import load_toml


app = FastAPI(title="TraderBridge Local API", version="1.0.0")


@lru_cache(maxsize=1)
def get_provider() -> DataProvider:
    return DataProvider()


def get_config() -> dict:
    return load_toml("watchlist.toml")


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/context", response_model=ContextResponse)
def context(config: dict = Depends(get_config)) -> dict:
    return build_context(config)


@app.get("/api/v1/market-state", response_model=MarketStateResponse)
def market_state(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_market_state(config, target_date or date.today(), provider)


@app.get("/api/v1/signals", response_model=SignalsResponse)
def signals(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_signals(config, target_date or date.today(), provider)


@app.get("/api/v1/position-watch", response_model=PositionsResponse)
def position_watch(
    target_date: date | None = Query(default=None, alias="date"),
    config: dict = Depends(get_config),
    provider: DataProvider = Depends(get_provider),
) -> dict:
    return build_positions(config, target_date or date.today(), provider)
