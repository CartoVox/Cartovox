"""Listing a world does not divide it; opening it does, once.

The political layers are divided on first *use*. Listing the library
(`manager.list_worlds`, behind GET /api/worlds) reads the index and each
world's summary and is not that use, so it must not write: dividing there would
move the mtime of every world a library had not divided yet, churn a synced or
backed-up library pays for merely being looked at.

Opening one world (`manager.get_world`, behind GET /api/worlds/<id>) is that
use. The lore it returns is what the province editor starts from, so the world
must open carrying its divisions; dividing only later, when the lore map is
asked for, left the editor saying the world had not been divided while the
provinces were already on disk.
"""
from __future__ import annotations

import json

import pytest

from tests.test_divisions import _saved_world
from world import divisions, manager, political_maps, provinces
from world.lore_override import save_lore_overrides

#: What dividing a world writes beside it, and therefore what a listing must not.
DIVISION_FILES = (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A private library root with one undivided world in it."""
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


def _stamps(world):
    return {p.name: p.stat().st_mtime_ns for p in world.iterdir()}


def test_listing_the_library_leaves_its_worlds_alone(library):
    """The Library's list reads; it never divides a world it shows."""
    before = _stamps(library)
    listed = manager.list_worlds()
    assert [row["id"] for row in listed] == [library.name]
    assert _stamps(library) == before, "listing the library changed a world's folder"
    for name in DIVISION_FILES:
        assert not (library / name).exists(), f"listing the library wrote {name}"


def test_opening_a_world_carries_its_divisions(library):
    """The open world's lore holds the provinces that are on disk."""
    world = manager.get_world(library.name)
    assert world is not None and world.get("id") == library.name
    on_disk = json.loads((library / "world_lore.json").read_text(encoding="utf-8"))
    assert on_disk.get("provinces"), "opening the world did not divide it"
    assert (library / divisions.FILE).is_file()
    held = [row["id"] for row in (world.get("lore") or {}).get("provinces") or []]
    assert held == [row["id"] for row in on_disk["provinces"]], (
        "the world opened without the provinces its lore now holds")


def test_a_second_open_writes_nothing(library):
    """Dividing is once: reopening a divided world leaves it byte for byte."""
    manager.get_world(library.name)
    before = _stamps(library)
    manager.get_world(library.name)
    assert _stamps(library) == before, "reopening a divided world wrote to it"


def test_asking_for_the_layers_through_the_reader_divides_once(library):
    """`ensure_saved` itself keeps its contract, wherever it is called."""
    political_maps.ensure_saved(str(library))
    assert (library / divisions.FILE).is_file()
    stamp = (library / divisions.FILE).stat().st_mtime_ns
    political_maps.ensure_saved(str(library))
    assert (library / divisions.FILE).stat().st_mtime_ns == stamp
