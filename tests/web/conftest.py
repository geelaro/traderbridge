import pytest

from api.main import app


@pytest.fixture(autouse=True)
def _clear_api_overrides():
    yield
    app.dependency_overrides.clear()
