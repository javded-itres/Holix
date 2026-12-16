"""Public import names for the Holix packages.

``holix.core`` is the same module object as ``core``. Existing code keeps
``from core...``. A separate package imports ``from holix.core...``.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import sys

_ALIASES = {
    "core": "core",
    "cli": "cli",
    "api": "api",
    "integrations": "integrations",
    "media": "holix_media",
}


def _real_name(fullname: str) -> str | None:
    if not fullname.startswith("holix."):
        return None
    rest = fullname.removeprefix("holix.")
    head, dot, tail = rest.partition(".")
    real_head = _ALIASES.get(head)
    if real_head is None:
        return None
    return real_head + dot + tail


class _AliasLoader:
    """Expose an already installed Holix module under a ``holix.*`` name."""

    def __init__(self, real: str) -> None:
        self.real = real

    def create_module(self, spec: importlib.machinery.ModuleSpec):
        module = importlib.import_module(self.real)
        sys.modules[spec.name] = module
        return module

    def exec_module(self, module) -> None:
        del module


class _HolixAliasFinder:
    def find_spec(self, fullname: str, path, target=None):
        del path, target
        real = _real_name(fullname)
        if real is None:
            return None
        try:
            real_spec = importlib.util.find_spec(real)
        except (ImportError, ValueError):
            return None
        if real_spec is None:
            return None
        locations = real_spec.submodule_search_locations
        spec = importlib.machinery.ModuleSpec(
            fullname,
            _AliasLoader(real),
            is_package=locations is not None,
        )
        if locations is not None:
            spec.submodule_search_locations = list(locations)
        return spec


def _install() -> None:
    if any(isinstance(finder, _HolixAliasFinder) for finder in sys.meta_path):
        return
    sys.meta_path.insert(0, _HolixAliasFinder())


_install()
