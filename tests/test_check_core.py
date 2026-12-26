"""Keep the operator preflight aligned with the Python extension's public bindings."""
from pathlib import Path
import re
import sys
from types import SimpleNamespace

from scripts import check_core


def test_check_covers_all_registered_functions_once():
    source = Path(__file__).resolve().parents[1] / "native/bindings/python/src/lib.rs"
    registered = re.findall(r"wrap_pyfunction!\(\s*(\w+)\s*,", source.read_text(encoding="utf-8"))
    methods = [method for group in check_core.FEATURES.values() for method in group]
    assert registered and sorted(registered) == sorted(methods)
    assert len(set(methods)) == len(methods)


def test_preflight_reports_all_incompatible_groups(monkeypatch, capsys):
    module = SimpleNamespace(API_VERSION=1, __version__="test")
    for group in check_core.FEATURES.values():
        for method in group:
            setattr(module, method, lambda: None)
    monkeypatch.setitem(sys.modules, "pios_core", module)
    assert check_core.main() == 0
    assert not capsys.readouterr().err
    module.API_VERSION = 2
    module.sum_amounts = None
    del module.currency_assets
    assert check_core.main() == 1
    errors = capsys.readouterr().err
    assert "API_VERSION=1" in errors
    assert "券商资产" in errors and "currency_assets" in errors
    assert "估值与绩效" in errors and "sum_amounts" in errors
    monkeypatch.setitem(sys.modules, "pios_core", None)
    assert check_core.main() == 1
    assert "无法加载" in capsys.readouterr().err
