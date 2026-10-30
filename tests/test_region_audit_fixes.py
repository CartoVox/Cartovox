"""The contradictions the continent and region audit found, each held
(docs/scientific-evidence/region-audit-2026-10-29/README.md)."""

from types import SimpleNamespace

import numpy as np

from world import continent_climate as cc
from world import region_gazetteer as rgz
from world import region_steps as rs

FACTOR = 4


class BlockCrop:
    """A world crop whose cells are ``FACTOR`` fine cells square, read by
    nearest cell (the fine window's ``lat``/``lon`` are its row and column)."""

    def __init__(self, fields):
        self.fields = fields
        self.shape = np.shape(next(iter(fields.values())))

    def cell_of(self, lat, lon):
        return (np.asarray(lat, dtype=int) // FACTOR, np.asarray(lon, dtype=int) // FACTOR)

    def local(self, lat, lon):
        return np.asarray(lat, dtype=float) / FACTOR, np.asarray(lon, dtype=float) / FACTOR

    def bilinear(self, values, fy, fx):
        r = np.clip(np.asarray(fy, dtype=int), 0, self.shape[0] - 1)
        c = np.clip(np.asarray(fx, dtype=int), 0, self.shape[1] - 1)
        return np.asarray(values)[r, c]


def _window(blocks=(2, 2)):
    rows, cols = np.indices((blocks[0] * FACTOR, blocks[1] * FACTOR))
    return SimpleNamespace(lat=rows.astype(float), lon=cols.astype(float),
                           reached=np.ones(rows.shape, dtype=bool))


def _block_means(values, mask):
    h, w = values.shape
    v = np.where(mask, values, 0.0).reshape(h // FACTOR, FACTOR, w // FACTOR, FACTOR)
    n = mask.reshape(h // FACTOR, FACTOR, w // FACTOR, FACTOR).sum(axis=(1, 3))
    return v.sum(axis=(1, 3)) / np.maximum(n, 1)


def _coast():
    """Four world cells: three land (one with half its fine cells at sea),
    one sea with a fine island."""
    window = _window()
    land = np.ones((8, 8), dtype=bool)
    land[0:4, 0:2] = False          # half of world cell (0, 0) is sea on the fine map
    land[4:8, 4:8] = False          # world cell (1, 1) is sea ...
    land[5:7, 5:7] = True           # ... with a fine island
    crop = BlockCrop({"runoff_annual_mm": np.array([[600.0, 300.0], [300.0, 0.0]]),
                      "land": np.array([[True, True], [True, False]])})
    precip = np.full((8, 8), 1000.0)
    pet = np.full((8, 8), 950.0)
    # The soil puts nearly all of world cell (0, 0)'s runoff on one cell.
    soil = np.where(land, 50.0, 0.0)
    soil[0, 3] = 900.0
    return window, crop, land, precip, pet, soil


def test_a_world_cells_runoff_is_kept_over_its_fine_land_within_each_cells_rain():
    window, crop, land, precip, pet, soil = _coast()
    seasons = np.stack([soil / 4.0] * 4)
    rain = np.stack([precip / 4.0] * 4)
    kept, by_season = cc.keep_runoff(soil, seasons, precip, pet, land, rain, window, crop)
    means = _block_means(kept, land)
    # The land's mean is the world's: 600 mm over the half of the cell that
    # is land, not 600 mm over the whole cell (1,200 mm on its land).
    assert abs(means[0, 0] - 600.0) < 1e-6
    assert abs(means[0, 1] - 300.0) < 1e-6 and abs(means[1, 0] - 300.0) < 1e-6
    # No cell runs off more than its rain, nor less than rain less demand.
    assert (kept[land] <= precip[land] + 1e-9).all()
    assert (kept[land] >= precip[land] - pet[land] - 1e-9).all()
    assert (kept[~land] == 0.0).all()
    # The world's sea cell has no runoff to keep: its island keeps the soil's.
    assert np.allclose(kept[5:7, 5:7], 50.0)
    assert np.allclose(by_season.sum(axis=0), kept)


def test_a_world_cell_its_land_cannot_hold_keeps_as_much_as_the_rain_allows():
    window, crop, land, precip, pet, soil = _coast()
    crop.fields["runoff_annual_mm"] = np.array([[1500.0, 300.0], [300.0, 0.0]])
    kept, _ = cc.keep_runoff(soil, np.stack([soil / 4.0] * 4), precip, pet, land,
                             np.stack([precip / 4.0] * 4), window, crop)
    assert np.allclose(kept[0:4, 0:4][land[0:4, 0:4]], 1000.0)


def test_the_tiles_water_year_closes_once_the_runoff_is_kept():
    """tile_climate's evaporation is the rain the kept runoff leaves."""
    window, crop, land, precip, pet, soil = _coast()
    kept, _ = cc.keep_runoff(soil, np.stack([soil / 4.0] * 4), precip, pet, land,
                             np.stack([precip / 4.0] * 4), window, crop)
    evaporation = np.where(land, np.maximum(precip - kept, 0.0), 0.0)
    assert (evaporation[land] <= pet[land] + 1e-9).all()
    assert np.allclose((precip - evaporation - kept)[land], 0.0)


def test_a_fine_river_beside_the_river_above_takes_that_rivers_flow_per_km2():
    rivers = np.zeros((5, 5), dtype=bool)
    rivers[2, :] = True
    fields = {"discharge_mean_m3s": np.where(rivers, 50.0, 0.0),
              "drainage_km2": np.where(rivers, 1000.0, 0.0)}
    fields["discharge_mean_m3s"][1, 1] = 0.3      # a slope's own runoff above
    fields["drainage_km2"][1, 1] = 40.0
    per_km2 = rs.river_flow_per_km2(fields, rivers)
    assert np.allclose(per_km2[rivers], 0.05)
    # Off the river (where a bend cuts a corner) the river's, not zero and
    # not the slope's.
    assert per_km2[3, 4] == 0.05 and per_km2[1, 1] == 0.05


def test_a_divisions_outline_is_placed_on_a_coarser_step_through_the_plane():
    finest = SimpleNamespace(x_min_km=-40.0, y_max_km=40.0, cell_km=0.5, w=160, h=160)
    work = SimpleNamespace(x_min_km=-50.0, y_max_km=50.0, cell_km=1.0, w=100, h=100)
    # The square from x = -20 to 0 km, y = 20 to 0 km, in fractions of the finest frame.
    ring = [[0.25, 0.25], [0.5, 0.25], [0.5, 0.5], [0.25, 0.5]]
    mask = rgz._division_cells({"outline": [ring]}, finest, work)
    rows, cols = np.nonzero(mask)
    # On the working step (1 km cells from -50 km) that is columns 30-50 and
    # rows 30-50, not a quarter to a half of the step's own frame (25-50).
    assert cols.min() == 30 and cols.max() == 50
    assert rows.min() == 30 and rows.max() == 50
