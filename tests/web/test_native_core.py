"""Capability checks must run before native calculations, including replay."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.services import evidence_notices, native_core, sim_orders, sim_plans
from api.services.native_core import CoreUnavailable, require_core


@pytest.mark.parametrize("api", [None, 0, 2, True, 1.0, "1"])
def test_api_version_requires_exact_integer(api):
    with pytest.raises(CoreUnavailable):
        require_core("run", loader=lambda _: SimpleNamespace(API_VERSION=api, run=print))


def test_only_requested_features_are_required_and_checked_each_time():
    core = SimpleNamespace(API_VERSION=1, run=print, replay=None)
    assert require_core("run", loader=lambda _: core) is core
    for name in ("replay", "missing"):
        with pytest.raises(CoreUnavailable):
            require_core("run", name, loader=lambda _: core)
    with pytest.raises(CoreUnavailable):
        require_core("run", versioned=True, loader=lambda _: core)
    core.__version__ = "compatible-build"
    assert require_core("run", versioned=True, loader=lambda _: core) is core
    core.run = None
    with pytest.raises(CoreUnavailable):
        require_core("run", loader=lambda _: core)


def test_notice_load_failures_keep_domain_errors_and_hide_paths(monkeypatch):
    def broken(name):
        assert name == "pios_core"
        raise OSError("private path")

    monkeypatch.setattr(sim_plans, "import_module", broken)
    with pytest.raises(HTTPException) as error:
        sim_plans._notice_core()
    assert error.value.status_code == 503
    assert "private" not in error.value.detail
    monkeypatch.setattr(native_core, "import_module", broken)
    with pytest.raises(evidence_notices.NoticesUnavailable) as error:
        evidence_notices.active_notices([])
    assert "private" not in str(error.value)


def test_execution_rejects_unknown_api_before_calling_extension(monkeypatch):
    core = SimpleNamespace(API_VERSION=2, execution_delta=lambda *args: pytest.fail("incompatible API"))
    monkeypatch.setattr(sim_orders, "import_module", lambda _: core)
    with pytest.raises(HTTPException) as error:
        sim_orders._execution(dict(terms=dict(entry="1", cost="0")), dict(filled=1, gross="1", fees="0"), [], "")
    assert error.value.status_code == 503


def test_services_load_extension_only_through_compatibility_gate():
    for path in Path(native_core.__file__).parent.rglob("*.py"):
        if path == Path(native_core.__file__):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert all(alias.name.split(".")[0] != "pios_core" for alias in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "pios_core", path
            elif isinstance(node, ast.Call) and node.args:
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name in {"import_module", "__import__"}:
                    assert getattr(node.args[0], "value", None) != "pios_core", path
