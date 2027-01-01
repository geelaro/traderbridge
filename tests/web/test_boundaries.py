import ast
from pathlib import Path

from api.main import app


def test_only_explicit_non_trading_writes():
    from fastapi.routing import iter_route_contexts

    account_actions = (
        "", "/setup", "/assign", "/{account}/preview", "/{account}/confirm", "/{account}/undo",
        "/{account}/cycles", "/{account}/intraday", "/funds/preview", "/funds/confirm", "/funds/undo",
        "/wealth/vix/simulate", "/wealth/preview", "/wealth/confirm", "/wealth/exposure", "/wealth/risk-contribution/exposure", "/wealth/stress/preview",
        "/wealth/stress/confirm", "/budget/preview", "/budget/confirm", "/decisions/size", "/decisions/continuous",
        "/decisions/continuous/confirm",
        "/decisions/preview", "/decisions/confirm", "/opportunity-reviews/preview",
        "/opportunity-reviews/confirm", "/sim-orders/preview", "/sim-orders/confirm",
        "/sim-plans/preview", "/sim-plans/confirm", "/sim-plans/{plan_id}/check",
        "/journal/preview", "/journal/confirm",
    )
    assert {(route.path, method) for route in iter_route_contexts(app.routes)
            if (route.path or "").startswith("/api/v1/")
            for method in route.original_route.methods - {"GET", "HEAD"}} == {
        *(("/api/v1/accounts" + action, "POST") for action in account_actions),
        ("/api/v1/config/watchlist", "POST"),
        ("/api/v1/config/briefing-sync", "POST"),
        ("/api/v1/config/r18", "POST"),
        ("/api/v1/config/r18/preview", "POST"),
        ("/api/v1/config/r18/confirm", "POST"),
        ("/api/v1/holdings", "POST"),
        ("/api/v1/holdings/correct", "POST"),
        ("/api/v1/holdings/intraday", "POST"),
        ("/api/v1/decision-cards", "POST"),
        ("/api/v1/research/briefings/preview", "POST"),
        ("/api/v1/research/briefings/confirm", "POST"),
        ("/api/v1/research/briefings/review/preview", "POST"),
        ("/api/v1/research/briefings/review/confirm", "POST"),
        ("/api/v1/research/evidence/preview", "POST"),
        ("/api/v1/research/evidence/confirm", "POST"),
        ("/api/v1/research/studies/preview", "POST"),
        ("/api/v1/research/studies/confirm", "POST"),
        ("/api/v1/research/opportunities/preview", "POST"),
        ("/api/v1/research/opportunities/confirm", "POST"),
        ("/api/v1/risk-report/send", "POST"),
        ("/api/v1/decision-summary/snapshot", "POST"),
    }


def test_r18_writes_require_local_owner_and_confirmation_header():
    from fastapi.routing import iter_route_contexts
    from api.routes.settings import local_owner
    from api.services.local_actions import require_local

    for route in iter_route_contexts(app.routes):
        if (route.path or "").startswith("/api/v1/config/r18") and "POST" in route.original_route.methods:
            guards = {dep.call for dep in route.original_route.dependant.dependencies}
            assert {local_owner, require_local} <= guards, route.path


def test_api_does_not_import_ui_or_trading_layers():
    api_dir = Path(__file__).resolve().parents[2] / "api"
    for path in api_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(
                    ("live", "broker")
                ), path
            elif isinstance(node, ast.Import):
                assert all(not alias.name.startswith(
                    ("live", "broker")
                ) for alias in node.names), path
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr != "submit_order", path


def test_account_routes_require_owner_except_local_setup():
    from fastapi.routing import iter_route_contexts

    from api.dependencies import owner_book
    from api.services.local_actions import require_local

    for route in iter_route_contexts(app.routes):
        if not (route.path or "").startswith("/api/v1/accounts"):
            continue
        endpoint = route.original_route
        guards = {dep.call for dep in endpoint.dependant.dependencies}
        if "POST" in endpoint.methods:
            assert require_local in guards, route.path
        if route.path != "/api/v1/accounts/setup":
            assert owner_book in guards, route.path


def test_fixed_account_actions_precede_dynamic_import_routes():
    from fastapi.routing import iter_route_contexts

    prefix = "/api/v1/accounts/"
    paths = [route.path for route in iter_route_contexts(app.routes)
             if (route.path or "").startswith(prefix) and "POST" in route.original_route.methods]
    for action in ("preview", "confirm", "undo"):
        generic = paths.index(prefix + "{account}/" + action)
        for index, path in enumerate(paths):
            if "{" not in path and path.endswith("/" + action) and path.count("/") == 5:
                assert index < generic, path


def test_service_module_calls_use_public_interfaces():
    services = Path(__file__).resolve().parents[2] / "api" / "services"
    for path in services.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.module == "api.services" or (node.level == 1 and node.module is None):
                    aliases.update(alias.asname or alias.name for alias in node.names)
                elif (node.module or "").startswith("api.services.") or node.level == 1:
                    assert all(not alias.name.startswith("_") for alias in node.names), (path, node.lineno)
            elif isinstance(node, ast.Import):
                aliases.update(alias.asname or alias.name for alias in node.names
                               if alias.name.startswith("api.services."))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
                if ast.unparse(node.value) in aliases:
                    raise AssertionError(f"{path}:{node.lineno} calls private service API {ast.unparse(node)}")
