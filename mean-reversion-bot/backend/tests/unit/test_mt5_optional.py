"""Stage 1 regression: MetaTrader5 must not be imported at module level (P2).

The MetaTrader5 package is Windows-only. A top-level import in a route module
prevented the API from starting on Linux. With MT5 blocked at the import
system level, the research_lab module must still import cleanly, the app must
still build, and _require_mt5 must fail with a controlled, explanatory error
instead of a bare ImportError.
"""
import importlib
import sys
from types import SimpleNamespace

import pytest


class _BlockMetaTrader5:
    """MetaPathFinder that makes 'import MetaTrader5' raise ImportError,
    simulating a Linux environment without the package installed."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "MetaTrader5":
            raise ImportError("MetaTrader5 blocked for test (simulated Linux)")
        return None


def test_research_lab_imports_without_metatrader5(monkeypatch):
    import app.api.routes.research_lab as research_lab

    blocked = _BlockMetaTrader5()
    monkeypatch.syspath_prepend("")  # no-op, keeps monkeypatch context tidy
    sys.meta_path.insert(0, blocked)
    # drop any cached MT5 module so the finder is actually consulted
    saved = sys.modules.pop("MetaTrader5", None)
    try:
        importlib.reload(research_lab)  # would raise ImportError before the fix
        from app.api.routes.research_lab import _require_mt5
        try:
            _require_mt5()
            raise AssertionError("_require_mt5 should have raised")
        except RuntimeError as exc:
            assert "MetaTrader5" in str(exc)
    finally:
        sys.meta_path.remove(blocked)
        if saved is not None:
            sys.modules["MetaTrader5"] = saved
        importlib.reload(research_lab)


def test_app_creates_routes_without_metatrader5(monkeypatch):
    import app.main as main_module

    blocked = _BlockMetaTrader5()
    sys.meta_path.insert(0, blocked)
    saved = sys.modules.pop("MetaTrader5", None)
    try:
        app = main_module.create_app()
        routes = {getattr(r, "path", "") for r in app.routes}
        assert any("/api/research-lab" in p for p in routes), routes
    finally:
        sys.meta_path.remove(blocked)
        if saved is not None:
            sys.modules["MetaTrader5"] = saved
