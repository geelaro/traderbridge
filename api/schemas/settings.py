from typing import Any

from pydantic import BaseModel


class ConfigurationResponse(BaseModel):
    revision: str
    watchlist: list[dict[str, Any]]
    strategy_names: list[str]
    strategy_params: dict[str, Any]
    settings: dict[str, Any]
