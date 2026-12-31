"""Check the cold import path in a new interpreter, independent of pytest collection."""
import ast
from importlib import import_module
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("package", ["analysis", "data", "utils", "broker", "engine"])
def test_public_exports_match_type_checking_imports(package):
    module = import_module(package)
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    expected = {
        alias.asname or alias.name: (node.module, alias.name)
        for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level == 1
        for alias in node.names
    }
    assert expected and set(module.__all__) == expected.keys()
    assert expected.keys() <= set(dir(module))
    for name, (source, attribute) in expected.items():
        value = getattr(module, name)
        assert value is getattr(import_module(f"{package}.{source}"), attribute)
        assert vars(module)[name] is value
    with pytest.raises(AttributeError):
        getattr(module, "unknown_public_export")


def test_offline_briefing_does_not_initialize_market_or_plotting_modules():
    code = """
import sys
import analysis
import data
assert 'DataProvider' in dir(data) and 'monte_carlo_run' in dir(analysis)
from api.services.briefing_preview import preview
from data import briefing_reviews, research_evidence
unneeded = {'matplotlib', 'pandas', 'scipy', 'statsmodels', 'data.provider', 'analysis.monte_carlo'}
assert not unneeded.intersection(sys.modules), sorted(unneeded.intersection(sys.modules))
"""
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                   check=True, timeout=30)


def test_low_layer_imports_do_not_initialize_optional_dependencies():
    code = """
import sys
from utils import setup_runtime
from broker import Order, OrderSide
from data import briefings
unneeded = {"analysis", "utils.notify", "requests", "pandas", "broker.mock", "broker.futu", "futu"}
assert not unneeded.intersection(sys.modules), sorted(unneeded.intersection(sys.modules))
"""
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                   check=True, timeout=30)


def test_signal_imports_do_not_construct_the_market_data_stack():
    code = """
import sys
from utils.market_state import MarketStateClassifier
assert "strategy" not in sys.modules
from strategy.signal_scanner import SignalScanner
from strategy.signal_gate import SignalGate
unneeded = {"data.provider", "data.cache", "data.sources", "utils.notify", "broker"}
assert not unneeded.intersection(sys.modules), sorted(unneeded.intersection(sys.modules))
"""
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                   check=True, timeout=30)


def test_execution_import_skips_research_and_plotting_stack():
    code = """
import sys
from engine import ExecutionModel
from engine.execution import ExecutionModel as Model
assert ExecutionModel is Model
unneeded = {"engine.trader", "engine.portfolio", "engine.optimize", "matplotlib", "data.provider"}
assert not unneeded.intersection(sys.modules), sorted(unneeded.intersection(sys.modules))
from engine import PortfolioBacktest, BacktestEngine, grid_search
assert "matplotlib.pyplot" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                   check=True, timeout=30)
