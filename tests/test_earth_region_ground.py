"""A Real Earth region's small islands and lakes are Earth's
(world/earth_region_ground.py)."""
from types import SimpleNamespace

import numpy as np
import pytest

from world import earth_coast
from world import earth_region_ground as eg

pytestmark = pytest.mark.skipif(earth_coast.bitmap() is None, reason="Earth's coast is not bundled")

ROWS, COLS = 360, 720


def _cell(lat, lon):
    return int((90 - lat) * ROWS / 180), int((lon + 180) * COLS / 360)


def _earth(tmp_path):
    cells = np.ones((ROWS, COLS), dtype=bool)
    path = tmp_path / "earth-ground.npz"
    np.savez(path, digest="d", shape=np.array(cells.shape), cells=np.packbits(cells))
    return {"earth": True, "path": str(path), "digest": "d", "heights": None}


def test_small_islands_take_the_shores_climate_and_open_sea_keeps_its_own(tmp_path):
    # Aero (88 km2) and Laeso (118 km2) in cells the globe holds as sea.
    islands = [_cell(54.87, 10.3), _cell(57.27, 11.0)]
    sea = _cell(56.6, 6.0)
    rows = np.arange(_cell(58.5, 0)[0], _cell(54.0, 0)[0])
    cols = np.arange(_cell(0, 5.5)[1], _cell(0, 13.5)[1])
    land = np.zeros((rows.size, cols.size), dtype=bool)
    jutland = _cell(56.2, 9.2)
    land[jutland[0] - rows[0] - 3:jutland[0] - rows[0] + 4, jutland[1] - cols[0]] = True

    class Crop(SimpleNamespace):
        def with_fields(self, fields):
            return Crop(**{**self.__dict__, "fields": fields})

    crop = Crop(rows=rows, cols=cols, height=ROWS, width=COLS, fields={
        "land": land, "elevation": np.where(land, 20.0, -30.0),
        "temp_warmest": np.where(land, 5.0, -2.0)})
    warm = eg.shore_climate(crop, _earth(tmp_path), SimpleNamespace(sea_level_m=0.0)).fields["temp_warmest"]
    for row, col in islands:
        assert warm[row - rows[0], col - cols[0]] == pytest.approx(5.124)
    assert warm[sea[0] - rows[0], sea[1] - cols[0]] == -2.0
    assert np.array_equal(warm[land], np.full(land.sum(), 5.0))


def test_ponds_may_stand_on_surveyed_lakes_and_off_earths_own_ground(tmp_path):
    earth = _earth(tmp_path)
    # The middle of Vanern, and dry Smaland beside no lake.
    window = SimpleNamespace(lat=np.array([[58.9, 57.62]]), lon=np.array([[13.4, 15.72]]), cell_km=0.4)
    assert eg.pond_ground(window, earth).tolist() == [[True, False]]
    none = {**earth, "digest": "e", "path": str(tmp_path / "none.npz")}
    np.savez(none["path"], digest="e", shape=np.array((ROWS, COLS)),
             cells=np.packbits(np.zeros((ROWS, COLS), dtype=bool)))
    assert eg.pond_ground(window, none).all()
    assert eg.pond_ground(window, {"drawing": True}) is None


def test_the_packs_sea_floor_eases_into_the_worlds_where_it_has_no_block(tmp_path, monkeypatch):
    """A pack leaves out the blocks of open sea: the North Sea off Norway
    stepped 130 m along the sixth meridian."""
    from world import earth_heights as eh
    block = eh.encode_block(np.full((30, 30), -150, dtype=np.int16))
    eh.write_pack(tmp_path / "p.cvxh", {"samples_per_degree": 30}, {
        (90 - 58, 180 + east): block for east in range(6, 9)})
    pack = eh.Pack(tmp_path / "p.cvxh")
    monkeypatch.setattr(eh, "finest", lambda: pack)
    monkeypatch.setattr(eh, "identity", lambda: "p")
    lon = np.linspace(5.0, 7.5, 251)[None, :].repeat(3, axis=0)
    window = SimpleNamespace(lat=np.full(lon.shape, 57.5), lon=lon, cell_km=0.6, factor=1,
                             reached=np.ones(lon.shape, dtype=bool))
    z = np.full(lon.shape, -20.0)
    held, land, moved = eg.hold(z, np.zeros(lon.shape, dtype=bool), window,
                                {**_earth(tmp_path), "heights": "p"}, sea_level=0.0)
    assert not land.any() and not moved.any()
    assert held[1, 0] == -20.0 and held[1, -1] == pytest.approx(-150.0)
    assert np.abs(np.diff(held[1])).max() < 6.0
