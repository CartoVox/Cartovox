"""A world that cannot be written is read, not failed.

Divisions are a cache of an answer the reader asked for: the geometry is
computed in memory and then written beside the world. A read-only library, a
full disk or a denied permission must cost the cache and never the read: the
divisions are held in memory and every reader gets them. Only a real refusal
(permission denied, a read-only file system) is waited out, and only while the
folder still refuses; the held divisions are saved once it takes writes.
"""
from __future__ import annotations

import json
import os
import stat

import pytest

from tests.test_divisions import _saved_world
from world import divisions, political_maps, provinces
from world.lore_override import save_lore_overrides

DIVISION_FILES = (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)


def _read_only(path):
    """Take the write bit off the folder itself, and put it back afterwards."""
    original = stat.S_IMODE(os.stat(path).st_mode)
    os.chmod(path, original & ~0o222)
    return original


@pytest.fixture(autouse=True)
def _forget_what_was_held():
    """Each case starts with nothing held and no folder known to refuse."""
    def forget():
        for store in (political_maps._UNSAVED, political_maps._HELD_LORE,
                      provinces.HELD, divisions.HELD, political_maps._ATTEMPTED):
            store.clear()
        divisions._CURRENT.clear()
    forget()
    yield
    forget()


@pytest.fixture
def undivided(tmp_path):
    """A saved world asking for two levels, with no division files yet."""
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    for name in DIVISION_FILES:
        (path / name).unlink(missing_ok=True)
    return path


def _political_routes(overlay):
    counts = {}
    for route in overlay.get("routes", []):
        category = route["category"]
        if category == "provinces" or category.startswith("divisions_"):
            counts[category] = counts.get(category, 0) + 1
    return counts


def test_a_read_only_world_is_divided_in_memory_and_every_reader_gets_it(undivided):
    """The whole point: opening a read-only world returns its divisions."""
    from world.lore_map import build_lore_overlay
    before = sorted(p.name for p in undivided.iterdir())
    original = _read_only(undivided)
    try:
        political_maps.ensure_saved(str(undivided))   # raised OSError before the guard
        assert sorted(p.name for p in undivided.iterdir()) == before, "a read-only world gained files"
        assert (provinces.read(str(undivided)) or {}).get("provinces"), "no provinces in memory"
        assert provinces.read_raster(str(undivided)) is not None
        assert divisions.named_rows(str(undivided)), "no counties in memory"
        routes = _political_routes(build_lore_overlay(str(undivided)))
        assert routes.get("provinces") and routes.get("divisions_2"), routes
        # The lore a reader sees carries the provinces its folder would not keep.
        disk = json.loads((undivided / "world_lore.json").read_text(encoding="utf-8"))
        seen = political_maps.held_lore(str(undivided), disk)
        assert not disk.get("provinces") and seen.get("provinces")
    finally:
        os.chmod(undivided, original)


def test_the_reader_still_gets_its_provinces_from_a_read_only_world(undivided):
    """`_divide` answers with what it computed, not None."""
    root = os.path.realpath(str(undivided))
    original = _read_only(undivided)
    try:
        geometry = political_maps._divide(
            root, provinces.geometry_for, provinces.read, str(undivided),
            json.loads((undivided / "world_lore.json").read_text(encoding="utf-8")),
            {"depth": 2})
        assert geometry and geometry.get("provinces"), "the computed provinces were thrown away"
        assert political_maps._refuses(root)
    finally:
        os.chmod(undivided, original)


def test_a_refusing_world_is_not_divided_again(undivided, monkeypatch):
    """One refusal is remembered; the next read is answered from memory."""
    original = _read_only(undivided)
    try:
        political_maps.ensure_saved(str(undivided))
        calls = []
        real = provinces.divide_saved_world
        monkeypatch.setattr(provinces, "divide_saved_world",
                            lambda *a, **k: calls.append(1) or real(*a, **k))
        political_maps._ATTEMPTED.clear()    # even past the attempt stamp
        political_maps.ensure_saved(str(undivided))
        assert calls == [], "a refusing world was divided again"
    finally:
        os.chmod(undivided, original)


def test_the_held_divisions_are_saved_once_the_folder_takes_writes(undivided):
    """The mark does not outlive the refusal: nothing stays unsaved."""
    original = _read_only(undivided)
    try:
        political_maps.ensure_saved(str(undivided))
    finally:
        os.chmod(undivided, original)
    political_maps.ensure_saved(str(undivided))
    for name in DIVISION_FILES:
        assert (undivided / name).is_file(), f"{name} was never saved"
    lore = json.loads((undivided / "world_lore.json").read_text(encoding="utf-8"))
    assert lore.get("provinces"), "the lore never gained its provinces"
    assert not political_maps._UNSAVED and not provinces.HELD and not divisions.HELD


def test_a_failure_that_is_not_a_refusal_marks_nothing(undivided, monkeypatch):
    """A Compendium build that trips over a missing file does not make the
    world read-only for the session: removed divisions come back."""
    import world.codex as codex

    def missing(*_args, **_kwargs):
        raise FileNotFoundError("an optional asset is missing")

    monkeypatch.setattr(codex, "build_codex_vault", missing)
    political_maps.ensure_saved(str(undivided))
    root = os.path.realpath(str(undivided))
    assert not political_maps._refuses(root)
    for name in (divisions.FILE, divisions.RASTER):
        (undivided / name).unlink()
    political_maps.ensure_saved(str(undivided))
    assert (undivided / divisions.FILE).is_file(), "the divisions were not made again"


def test_a_writable_world_is_unaffected(undivided):
    """The guard must not change the ordinary, writable case."""
    political_maps.ensure_saved(str(undivided))
    assert (undivided / divisions.FILE).is_file()
    assert not political_maps._UNSAVED and not provinces.HELD and not divisions.HELD
    assert provinces.read(str(undivided))["provinces"]
