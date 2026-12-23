"""A smaller simulation grid that also reaches a build in its own process.

Builds run in a spawned interpreter (world/build_process.py). A monkeypatch in
the test's process never got there, so the page previewed 180 x 90 and the
build, at its full size, rightly refused the edits made on another grid.
"""
from __future__ import annotations

from dataclasses import replace
import os

WORKSHOP = "ATLAS_TEST_WORKSHOP_GRID"
REGION = "ATLAS_TEST_REGION_CELLS"
NO_REBUILD = "ATLAS_TEST_NO_REBUILD"


def _shrink(setattr_, width):
    from world import generation_quality
    full = generation_quality.enforce_studio_quality

    def diagnostic(cfg, *, tier):
        cfg, changes = full(cfg, tier=tier)
        return replace(cfg, width=width, height=width // 2,
                       moisture_iterations=12, current_iterations=24), changes

    setattr_(generation_quality, "enforce_studio_quality", diagnostic)


def _skip_rebuild(setattr_):
    from world import override
    setattr_(override, "resimulate_with_overrides", lambda *a, **k: None)


def build(*args):
    """What the spawned interpreter runs: the same changes, then the real build."""
    from world.build_process import _build
    if os.environ.get(NO_REBUILD):
        _skip_rebuild(setattr)
    if os.environ.get(WORKSHOP):
        _shrink(setattr, int(os.environ[WORKSHOP]))
    if os.environ.get(REGION):
        from world.region_maps import DETAIL_LEVELS
        DETAIL_LEVELS["standard"] = int(os.environ[REGION])
    _build(*args)


def install(monkeypatch, width=180):
    from world import build_process
    monkeypatch.setenv(WORKSHOP, str(width))
    _shrink(monkeypatch.setattr, width)
    monkeypatch.setattr(build_process, "_build", build)


def install_region(monkeypatch, cells):
    """Beside `install`: region and disc maps of `cells` across."""
    from world import region_maps
    monkeypatch.setenv(REGION, str(cells))
    monkeypatch.setitem(region_maps.DETAIL_LEVELS, "standard", cells)


def install_no_rebuild(monkeypatch):
    """The simulation after an edit or a restore is left out."""
    from world import build_process
    monkeypatch.setenv(NO_REBUILD, "1")
    _skip_rebuild(monkeypatch.setattr)
    monkeypatch.setattr(build_process, "_build", build)
