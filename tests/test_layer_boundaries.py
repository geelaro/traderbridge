"""Layer-boundary enforcement — encodes AGENTS.md "Layer-import enforcement"
as executable checks instead of manually-run grep commands (see
AGENTS.md "Module boundaries (layer contract)").

Uses ``ast`` rather than regex/grep so docstring/comment mentions of e.g.
"broker.submit_order" don't produce false positives — AGENTS.md's own grep
commands have exactly this limitation in practice: `live/decision_logger.py`
and `broker/mock.py` both mention `.submit_order` only inside a docstring
(a bullet point and a usage example respectively), which a plain grep
would flag but isn't a real violation. ast.walk() only sees real
Import/ImportFrom/Attribute nodes, not string literals.
"""

from __future__ import annotations

import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent

# Tests and scripts intentionally cross layers. Prune generated trees before
# traversing them: reports/rust-tools also contains a complete Python environment.
_EXCLUDED_TOP_DIRS = {
    "tests", "scripts", "archive", "htmlcov", ".venv", ".git", "reports",
    ".agents", ".claude", ".mypy_cache", ".pytest_cache", ".today-cache",
}

_BROKER_VALUE_TYPES = {"Order", "OrderSide", "OrderStatus", "OrderType"}

# AGENTS.md: broker.submit_order calls should only appear in the daemon
# order path, the emergency Kill Switch path, and the RetryingBroker
# passthrough (broker/base.py is the ABC declaring the method signature).
_SUBMIT_ORDER_ALLOWED_FILES = {
    "live/order_manager.py",
    "live/kill_switch.py",
    "broker/middleware.py",
    "broker/base.py",
}


def _iter_py_files(*dirs: str):
    for d in dirs:
        base = ROOT / d
        if base.exists():
            yield from base.rglob("*.py")


def _iter_all_py_files(root=ROOT):
    def fail(error):
        raise error

    for current, dirs, files in os.walk(root, onerror=fail):
        base = Path(current)
        if base == root:
            dirs[:] = [d for d in dirs if d not in _EXCLUDED_TOP_DIRS]
        elif base == root / "frontend":
            dirs[:] = [d for d in dirs if d not in {"node_modules", "dist"}]
        elif root / "native" in (base, *base.parents):
            dirs[:] = [d for d in dirs if d != "target"]
        for name in files:
            if name.endswith(".py"):
                yield base / name


def test_layer_scan_visits_new_packages_but_not_build_outputs(tmp_path):
    source = {"live_trader.py", "new_package/feature.py", "api/services/reports/sample.py"}
    generated = {"reports/rust-tools/build/lib/third_party.py", "frontend/node_modules/module.py",
                 "native/target/build.py", "native/daily_grid/target/generated.py"}
    for name in source | generated:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert {p.relative_to(tmp_path).as_posix() for p in _iter_all_py_files(tmp_path)} == source


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _is_type_checking_guard(node: ast.AST) -> bool:
    """True if *node* is an `if TYPE_CHECKING:` guard — its body is type-only
    (annotations, Protocol stubs), not a runtime dependency."""
    if not isinstance(node, ast.If):
        return False
    test = node.test
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    if isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING":
        return True  # typing.TYPE_CHECKING
    if isinstance(test, ast.BoolOp) and all(
        isinstance(v, ast.Name) and v.id == "TYPE_CHECKING" for v in test.values
    ):
        return True
    return False


def _iter_code_nodes(tree: ast.Module):
    """Yield every AST node in *tree* except those inside an ``if
    TYPE_CHECKING:`` guard — type-only imports/annotations are not runtime
    layer dependencies, so a ``from live import ...`` that only feeds a
    type hint must not trip the boundary check."""
    def _walk(node):
        if _is_type_checking_guard(node):
            for child in node.orelse:
                yield from _walk(child)
            return
        yield node
        for child in ast.iter_child_nodes(node):
            yield from _walk(child)

    yield from _walk(tree)


def _top_level_import_modules(tree: ast.Module):
    """Yield (root_module_name, lineno) for every import in *tree*.

    'from a.b import c' → ('a', lineno); 'import a.b' → ('a', lineno).
    """
    for node in _iter_code_nodes(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0], node.lineno
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module.split(".")[0], node.lineno


class TestAnalysisDoesNotImportLive:
    """analysis/ MUST NOT import live/ — analysis is pure-compute and must
    stay usable without a broker/daemon in scope (AGENTS.md "analysis/ is
    pure compute")."""

    def test_no_live_imports(self):
        violations = []
        for path in _iter_py_files("analysis"):
            for mod, lineno in _top_level_import_modules(_parse(path)):
                if mod == "live":
                    violations.append(f"{path.relative_to(ROOT).as_posix()}:{lineno}")
        assert not violations, f"analysis/ must not import live/: {violations}"

    def test_import_does_not_load_futu_sdk(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import analysis, sys; assert 'futu' not in sys.modules",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert result.returncode == 0, result.stderr


class TestLowLayersDoNotImportLiveOrBroker:
    """strategy/, data/, utils/ are below live/ and broker/ in the layer
    stack — depending on either would invert the dependency direction."""

    def test_no_live_or_broker_imports(self):
        violations = []
        for d in ("strategy", "data", "utils"):
            for path in _iter_py_files(d):
                for mod, lineno in _top_level_import_modules(_parse(path)):
                    if mod in ("live", "broker"):
                        rel = path.relative_to(ROOT).as_posix()
                        violations.append(f"{rel}:{lineno} imports {mod}")
        assert not violations, (
            f"strategy/, data/, utils/ must not import live/ or broker/: {violations}"
        )


class TestOperationalRiskStateWrites:
    """risk_state is reserved for live operational guardrails."""

    def test_writes_are_confined_to_live_layer(self):
        violations = []
        write_methods = {"save_risk_state", "save_risk_state_many"}
        for path in _iter_all_py_files():
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith("live/"):
                continue
            tree = _parse(path)
            for node in _iter_code_nodes(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in write_methods
                ):
                    violations.append(f"{rel}:{node.lineno}")
        assert not violations, f"risk_state writes must stay in live/: {violations}"


class TestEngineOnlyImportsBrokerValueTypes:
    """engine/ may reference broker VALUE TYPES (Order/OrderSide/OrderStatus
    /OrderType — plain dataclasses/enums shared as vocabulary) but never a
    broker IMPLEMENTATION (Broker/MockBroker/FutuBroker/RetryingBroker) —
    the backtest engine must never be able to place a real order."""

    def test_only_value_types_imported(self):
        violations = []
        for path in _iter_py_files("engine"):
            tree = _parse(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module == "broker":
                    for alias in node.names:
                        if alias.name not in _BROKER_VALUE_TYPES:
                            rel = path.relative_to(ROOT).as_posix()
                            violations.append(f"{rel}:{node.lineno} imports broker.{alias.name}")
        assert not violations, (
            f"engine/ may only import broker value types {_BROKER_VALUE_TYPES}: {violations}"
        )


class TestTypeCheckingGuardsIgnored:
    """Type-only imports (`if TYPE_CHECKING:`) are not runtime layer
    dependencies — a ``from live import ...`` that only feeds an annotation
    must not trip the boundary check."""

    def test_bare_guard_skipped(self):
        src = (
            "if TYPE_CHECKING:\n"
            "    from live.order_manager import OrderManager\n"
            "from data import provider\n"
        )
        mods = [m for m, _ in _top_level_import_modules(ast.parse(src))]
        assert mods == ["data"]  # the live import is type-only

    def test_typing_qualified_guard_skipped(self):
        src = (
            "if typing.TYPE_CHECKING:\n"
            "    from broker import Broker\n"
        )
        mods = [m for m, _ in _top_level_import_modules(ast.parse(src))]
        assert mods == []


class TestSubmitOrderCallSites:
    """.submit_order() is the one call that actually places a live/paper
    order — restrict where it can be invoked from to the daemon order
    path, the Kill Switch emergency path, and the RetryingBroker
    passthrough (tests/ excluded entirely — fixtures legitimately call
    it against MockBroker)."""

    def test_only_called_from_allowed_files(self):
        violations = []
        for path in _iter_all_py_files():
            rel = path.relative_to(ROOT).as_posix()
            tree = _parse(path)
            has_call = any(
                isinstance(node, ast.Attribute) and node.attr == "submit_order"
                for node in _iter_code_nodes(tree)
            )
            if has_call and rel not in _SUBMIT_ORDER_ALLOWED_FILES:
                violations.append(rel)
        assert not violations, (
            f".submit_order may only be referenced from {sorted(_SUBMIT_ORDER_ALLOWED_FILES)}: "
            f"{violations}"
        )


# Production dependencies only. Scripts and the daemon compose these layers.
_ALLOWED = {
    "utils": set(),
    "data": {"utils"},
    "broker": {"utils"},
    "strategy": {"utils", "data"},
    "engine": {"utils", "data", "strategy"},
    "analysis": {"utils", "data", "strategy", "engine"},
    "live": {"utils", "data", "strategy", "analysis", "broker"},
    "api": {"utils", "data", "strategy", "engine", "analysis"},
}
_LEGACY_SIGNALS = {"utils.signal_scanner", "utils.signal_gate"}


def _imports(tree, package):
    for node in _iter_code_nodes(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                yield f"{source}.{alias.name}", node.lineno


def test_imports_include_runtime_else_and_relative_imports():
    src = "if TYPE_CHECKING:\n    import live\nelse:\n    from ..routes import accounts"
    assert list(_imports(ast.parse(src), "api.services")) == [("api.routes.accounts", 4)]


def test_production_dependency_directions():
    violations = []
    internal = {*_ALLOWED, "scripts", "live_trader"}
    broker_values = {f"broker.{name}" for name in _BROKER_VALUE_TYPES}
    graph = TopologicalSorter()
    modules = {
        ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"): path
        for path in _iter_py_files(*_ALLOWED)
    }
    for module, path in modules.items():
        rel = path.relative_to(ROOT)
        package = ".".join(rel.parent.parts)
        layer = rel.parts[0]
        for target, line in _imports(_parse(path), package):
            root = target.split(".")[0]
            if module in _LEGACY_SIGNALS and target.startswith("strategy." + rel.stem + "."):
                continue  # Old import paths may only re-export the corresponding implementation.
            if layer == "engine" and target in broker_values:
                continue
            if target in _LEGACY_SIGNALS or any(target.startswith(m + ".") for m in _LEGACY_SIGNALS):
                violations.append(f"{rel}:{line} uses compatibility module {target}")
            if root in internal and root != layer and root not in _ALLOWED[layer]:
                violations.append(f"{rel}:{line} imports {target}")
            if (package.startswith("api.schemas") and target.startswith("api.")
                    and not target.startswith("api.schemas.")):
                violations.append(f"{rel}:{line} imports {target}")
            if (package.startswith("api.services")
                    and target.startswith(("api.routes", "api.main", "api.dependencies"))):
                violations.append(f"{rel}:{line} imports {target}")
            dependency = target if target in modules else target.rpartition(".")[0]
            if dependency in modules and dependency != module:
                graph.add(module, dependency)
    assert not violations, "\n".join(violations)
    graph.prepare()  # Raises CycleError with the participating modules.
