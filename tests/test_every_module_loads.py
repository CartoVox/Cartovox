"""Every module of the app loads: a name moved out of one module and still
asked for by another is an error the author meets, and only a test of that
one feature would have seen it."""

from __future__ import annotations

import importlib
import pkgutil

import studio_routes
import world


def test_every_module_loads():
    failed = []
    for package in (world, studio_routes):
        for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
            try:
                importlib.import_module(module.name)
            except Exception as error:  # noqa: BLE001 - each one is listed
                failed.append(f"{module.name}: {error}")
    assert not failed, failed
