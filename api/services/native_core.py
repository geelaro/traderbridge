"""Lazy compatibility gate shared by the web API and offline previews."""
from importlib import import_module
from types import ModuleType
from typing import Callable


class CoreUnavailable(ImportError):
    """The installed extension cannot provide the requested contract."""


def require_core(method: str, *others: str, versioned: bool = False,
                 loader: Callable[[str], ModuleType] | None = None) -> ModuleType:
    """Validate just the requested features. Callers own calculation and HTTP errors."""
    try:
        core = (loader or import_module)("pios_core")
        api = getattr(core, "API_VERSION", None)
        if type(api) is not int or api != 1:
            raise CoreUnavailable("unsupported pios_core API")
        for name in (method, *others):
            if not callable(getattr(core, name, None)):
                raise CoreUnavailable(f"missing pios_core.{name}")
        if versioned:
            version = getattr(core, "__version__", None)
            if not isinstance(version, str) or not version.strip():
                raise CoreUnavailable("missing pios_core version")
    except CoreUnavailable:
        raise
    except (ImportError, OSError, AttributeError) as exc:
        raise CoreUnavailable("cannot load pios_core") from exc
    return core
