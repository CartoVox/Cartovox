"""Looking at a world does not divide it.

The political layers are divided on first *use*: opening a world's lore map
asks for them. Reading a world through the Library's own accessor is not that
use, so it must not write. Dividing there moved the mtime of every world a
library had not divided yet, which is churn a synced or backed-up library pays
for merely being looked at.
"""
from __future__ import annotations

import os

import pytest

from tests.test_divisions import _saved_world
from world import divisions, manager, political_maps, provinces
from world.lore_override import save_lore_overrides

#: What dividing a world writes beside it, and therefore what a read must not.
DIVISION_FILES = (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A private library root with one world in it."""
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "data" / "worlds"
    root.mkdir(parents=True)
    world = _saved_world(root)
    # Ask for two levels so a first use would really divide.
    save_lore_overrides(str(world), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    for name in DIVISION_FILES:
        (world / name).unlink(missing_ok=True)
    manager.rebuild_index()
    return world


def test_reading_a_world_leaves_its_divisions_alone(library):
    """The regression this file exists for: a read wrote, and moved mtimes."""
    before = {p.name: p.stat().st_mtime_ns for p in library.iterdir()}
    world = manager.get_world(library.name)
    assert world is not None and world.get("id") == library.name
    after = {p.name: p.stat().st_mtime_ns for p in library.iterdir()}
    assert after == before, "reading a world changed its folder"
    for name in DIVISION_FILES:
        assert not (library / name).exists(), f"reading a world wrote {name}"


def test_the_first_use_still_divides(library):
    """The deliberate first-open fill is untouched; it happens on use."""
    from world.lore_map import build_lore_overlay
    build_lore_overlay(str(library))
    assert (library / provinces.FILE).is_file()
    assert (library / divisions.FILE).is_file()


def test_asking_for_the_layers_through_the_reader_divides_once(library):
    """`ensure_saved` itself keeps its contract, wherever it is called."""
    political_maps.ensure_saved(str(library))
    assert (library / divisions.FILE).is_file()
    stamp = (library / divisions.FILE).stat().st_mtime_ns
    political_maps.ensure_saved(str(library))
    assert (library / divisions.FILE).stat().st_mtime_ns == stamp
