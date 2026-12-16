"""Lightweight deferred symbol loader for breaking cross-plane static import cycles."""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any


def load_module(module_path: str) -> ModuleType:
    """Import *module_path* on demand and return the module object."""
    return importlib.import_module(module_path)


def load_symbol(module_path: str, attr_name: str) -> Any:
    """Import *module_path* on demand and return *attr_name*."""
    module = importlib.import_module(module_path)
    return getattr(module, attr_name)


def load_symbols(module_path: str, *attr_names: str) -> tuple[Any, ...]:
    """Import *module_path* on demand and return each requested attribute."""
    module = importlib.import_module(module_path)
    return tuple(getattr(module, name) for name in attr_names)


__all__ = ["load_module", "load_symbol", "load_symbols"]
