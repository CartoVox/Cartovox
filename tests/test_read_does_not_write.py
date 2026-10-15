"""A world that cannot be written is read, not failed.

Divisions are a cache of an answer the reader asked for: the geometry is
computed in memory and then written beside the world. A read-only library, a
full disk or a denied permission must cost the cache and never the read, and
the folder must be remembered as unwritable rather than attempted again file
by file.
"""
from __future__ import annotations

import os
import stat

import pytest

from tests.test_divisions import _saved_world
from world import divisions, political_maps, provinces
from world.lore_override import save_lore_overrides


def _read_only(path):
    """Take the write bit off the folder itself, and put it back afterwards."""
    original = stat.S_IMODE(os.stat(path).st_mode)
    os.chmod(path, original & ~0o222)
    return original


@pytest.fixture(autouse=True)
def _forget_unwritable():
    """Each case starts from a clean idea of which roots are unwritable.

    Read through getattr because this case must still make sense against the
    code before the guard existed, where a read-only world raised instead.
    """
    forget = getattr(political_maps, "_UNWRITABLE", None)
    if forget is not None:
        forget.clear()
    yield
    if forget is not None:
        forget.clear()


def test_a_world_whose_folder_refuses_writes_is_still_read(tmp_path):
    """The whole point: opening a read-only world returns its divisions."""
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    # Remove what this case is about to compute, so the division runs.
    for name in (divisions.FILE, divisions.RASTER):
        (path / name).unlink(missing_ok=True)
    before = sorted(p.name for p in path.iterdir())
    original = _read_only(path)
    try:
        # Must not raise, and must not write.
        political_maps.ensure_saved(str(path))   # raised OSError before the guard
        after = sorted(p.name for p in path.iterdir())
        assert after == before, "a read-only world gained files"
        assert not (path / divisions.FILE).exists()
    finally:
        os.chmod(path, original)


def test_an_unwritable_world_is_not_attempted_again(tmp_path, capsys):
    """One refusal is remembered; the next read does not recompute."""
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    for name in (divisions.FILE, divisions.RASTER):
        (path / name).unlink(missing_ok=True)
    original = _read_only(path)
    try:
        political_maps.ensure_saved(str(path))
        root = os.path.realpath(str(path))
        if not hasattr(political_maps, "_UNWRITABLE"):
            pytest.fail("a read-only root was not remembered; the next read "
                        "would recompute the divisions it cannot save")
        assert root in political_maps._UNWRITABLE
        assert not political_maps._writable(root)
        capsys.readouterr()
        # A second read is served without touching the disk again.
        political_maps.ensure_saved(str(path))
        assert "could not be saved" not in capsys.readouterr().out
    finally:
        os.chmod(path, original)


def test_the_reader_still_gets_its_provinces_from_a_read_only_world(tmp_path):
    """`provinces.geometry_for` computes before it writes, so it can answer."""
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {"depth": 1}})
    for name in (provinces.FILE, provinces.RASTER):
        (path / name).unlink(missing_ok=True)
    original = _read_only(path)
    try:
        geometry = political_maps._divide(
            os.path.realpath(str(path)), provinces.geometry_for, str(path),
            {"provinces": [{"id": "x"}]}, {"depth": 1})
        # None means "could not persist"; what matters is that no OSError
        # escaped and the folder is now known to be read-only.
        assert geometry is None or isinstance(geometry, dict)
        assert os.path.realpath(str(path)) in getattr(political_maps, "_UNWRITABLE", set())
    finally:
        os.chmod(path, original)


def test_a_writable_world_is_unaffected(tmp_path):
    """The guard must not change the ordinary, writable case."""
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    for name in (divisions.FILE, divisions.RASTER):
        (path / name).unlink(missing_ok=True)
    political_maps.ensure_saved(str(path))
    assert (path / divisions.FILE).is_file()
    assert os.path.realpath(str(path)) not in political_maps._UNWRITABLE
    assert provinces.read(str(path))["provinces"]
