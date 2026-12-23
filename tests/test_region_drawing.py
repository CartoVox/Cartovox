"""A region world from an imported or drawn map (world/region_drawing.py):
the sheet's scale and position on the region's plane, land and sea kept
within a cell at every step, the author's heights and rivers, the versions,
and the plain words where a guide fights the host's climate."""
from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import region_drawing as rd

WIDTH_KM, HEIGHT_KM = 80.0, 60.0


def _island(rows=192, cols=256, centre=(0.3, 0.6), radius=0.18):
    """A round island off the middle of a sea, with a lake in it."""
    v, u = np.mgrid[0:rows, 0:cols]
    u = (u + 0.5) / cols
    v = (v + 0.5) / rows
    du, dv = (u - centre[0]) * WIDTH_KM, (v - centre[1]) * HEIGHT_KM
    land = np.hypot(du, dv) < radius * WIDTH_KM
    lake = np.hypot(du - 2.0, dv + 1.0) < 2.5
    return land & ~lake


def _sheet(land, **extra):
    sheet = {"land": land, "relative": None, "metres": None, "classes": None,
             "class_ids": None, "rivers": [], "cities": [], "source_shape": list(land.shape)}
    sheet.update(extra)
    sheet["digest"] = rd.digest(sheet)
    return rd.variant(sheet, 1, width_km=WIDTH_KM, height_km=HEIGHT_KM, peak_m=800.0)


def _window(cell_km, factor=4, size=(96, 128), origin=(-30.0, 25.0)):
    """A tile window on the region's plane: rows at ``y_km``, columns at ``x_km``."""
    rows, cols = size
    x = origin[0] + (np.arange(cols) + 0.5) * cell_km
    y = origin[1] - (np.arange(rows) + 0.5) * cell_km
    return SimpleNamespace(x_km=x, y_km=y, cell_km=cell_km, factor=factor)


def _drawn_at(land, window):
    """The drawing's own pixel under each cell centre."""
    rows, cols = land.shape
    u, _ = rd.sheet_of(window.x_km, 0.0, WIDTH_KM, HEIGHT_KM)
    _, v = rd.sheet_of(0.0, window.y_km, WIDTH_KM, HEIGHT_KM)
    r = np.clip(np.floor(v * rows).astype(int), 0, rows - 1)
    c = np.clip(np.floor(u * cols).astype(int), 0, cols - 1)
    return land[r[:, None], c[None, :]]


def _near_coast(land, window, cells_px):
    """Cells within ``cells_px`` pixels of the drawn coast."""
    sdf = rd.signed_distance(land)
    rows, cols = land.shape
    u, _ = rd.sheet_of(window.x_km, 0.0, WIDTH_KM, HEIGHT_KM)
    _, v = rd.sheet_of(0.0, window.y_km, WIDTH_KM, HEIGHT_KM)
    r = np.clip(np.floor(v * rows).astype(int), 0, rows - 1)
    c = np.clip(np.floor(u * cols).astype(int), 0, cols - 1)
    return np.abs(sdf[r[:, None], c[None, :]]) <= cells_px


def test_the_sheet_is_the_region_at_its_scale_and_place():
    x, y = rd.plane_of([0.0, 0.5, 1.0], [0.0, 0.5, 1.0], WIDTH_KM, HEIGHT_KM)
    assert x.tolist() == [-40.0, 0.0, 40.0]
    assert y.tolist() == [30.0, 0.0, -30.0]
    u, v = rd.sheet_of(x, y, WIDTH_KM, HEIGHT_KM)
    assert np.allclose(u, [0.0, 0.5, 1.0]) and np.allclose(v, [0.0, 0.5, 1.0])
    # A drawn point's degrees are those of a whole-planet sheet.
    assert rd.sheet_of_lonlat(-180.0, 90.0) == (0.0, 0.0)
    assert rd.sheet_of_lonlat(0.0, 0.0) == (0.5, 0.5)


@pytest.mark.parametrize("cell_km", [0.05, 0.2])
def test_fine_cells_keep_the_drawn_land_and_sea_within_a_cell(cell_km):
    land = _island()
    sheet = _sheet(land)
    window = _window(cell_km, size=(int(54 / cell_km) // 4 * 4, int(76 / cell_km) // 4 * 4),
                     origin=(-38.0, 28.0))
    found, on = rd.drawn_land(sheet, window.y_km, window.x_km, cell_km)
    assert on.all()
    drawn = _drawn_at(land, window)
    px_km = WIDTH_KM / land.shape[1]
    # Away from the drawn coast every cell is what was drawn.
    band = _near_coast(land, window, 1.0 + rd.COAST_WANDER_PX + cell_km / px_km)
    assert np.array_equal(found[~band], drawn[~band])
    # The lake inside the island stays water, and the island's middle is
    # where it was drawn: the scale and position are the region's.
    rows, cols = np.nonzero(found)
    x_mid = window.x_km[cols].mean()
    y_mid = window.y_km[rows].mean()
    r_draw, c_draw = np.nonzero(land)
    x_draw, y_draw = rd.plane_of((c_draw + 0.5) / land.shape[1], (r_draw + 0.5) / land.shape[0],
                                 WIDTH_KM, HEIGHT_KM)
    assert abs(x_mid - x_draw.mean()) < max(cell_km, px_km)
    assert abs(y_mid - y_draw.mean()) < max(cell_km, px_km)
    # Its area too: within a cell's width round the coast.
    area = found.sum() * cell_km ** 2
    drawn_area = land.sum() * px_km * (HEIGHT_KM / land.shape[0])
    assert abs(area - drawn_area) / drawn_area < 0.05


def test_coarse_cells_take_the_share_of_drawn_land_under_them():
    land = _island()
    sheet = _sheet(land)
    cell_km = 2.5
    window = _window(cell_km, size=(24, 32), origin=(-40.0, 30.0))
    found, on = rd.drawn_land(sheet, window.y_km, window.x_km, cell_km)
    assert on.all()
    rows, cols = land.shape
    per = int(round(cell_km / (WIDTH_KM / cols)))
    shares = land[:24 * per, :32 * per].reshape(24, per, 32, per).mean(axis=(1, 3))
    clear = np.abs(shares - 0.5) > 0.1
    assert np.array_equal(found[clear], shares[clear] > 0.5)


def test_a_tile_holds_the_drawing_and_keeps_its_own_detail():
    land = _island()
    sheet = _sheet(land)
    window = _window(0.25, factor=4, size=(96, 128), origin=(-38.0, 28.0))
    rng = np.random.default_rng(3)
    host = 200.0 + 50.0 * rng.standard_normal((96, 128))
    rd._CACHE.clear()
    rd._CACHE[("memory", "d")] = sheet
    z, out, moved = rd.hold_tile(host, host > 0, window, {"path": "memory", "digest": "d"},
                                 sea_level=0.0)
    found, _on = rd.drawn_land(sheet, window.y_km, window.x_km, 0.25)
    assert np.array_equal(out, found)
    assert (z[out] > 0.0).all() and (z[~out] < 0.0).all()
    assert moved.sum() == (~found).sum()
    # The step's own detail rides on the drawn heights.
    assert np.std(z[out]) > 0.0
    rd._CACHE.clear()


def test_author_heights_are_kept_and_versions_raise_their_own():
    land = _island()
    base = {"land": land, "relative": None, "metres": None, "classes": None, "class_ids": None,
            "rivers": [], "cities": [], "source_shape": list(land.shape)}
    base["digest"] = rd.digest(base)
    one = rd.variant(base, 0, width_km=WIDTH_KM, height_km=HEIGHT_KM, peak_m=500.0)
    two = rd.variant(base, 2, width_km=WIDTH_KM, height_km=HEIGHT_KM, peak_m=500.0)
    assert one["digest"] != two["digest"]
    assert np.corrcoef(one["height_m"][land], two["height_m"][land])[0, 1] < 0.95
    assert one["height_m"][~land].max() == 0.0
    relative = np.where(land, np.linspace(0, 1, land.size).reshape(land.shape), 0.0)
    given = {**base, "relative": relative.astype(np.float32)}
    given["digest"] = rd.digest(given)
    kept = rd.variant(given, 0, width_km=WIDTH_KM, height_km=HEIGHT_KM, peak_m=1000.0)
    assert np.allclose(kept["height_m"][land], 1000.0 * relative[land], atol=1e-3)
    assert rd.versions(9, rd.heights_given(given)) == (9, (0,))
    assert rd.versions(9, rd.heights_given(base)) == (3, (0, 1, 2))


def test_a_drawn_river_is_cut_as_a_valley_falling_to_the_sea():
    land = _island()
    rows, cols = land.shape
    river = [[0.3, 0.68], [0.3 + 0.17, 0.68]]
    base = {"land": land, "relative": np.where(land, 1.0, 0.0).astype(np.float32),
            "metres": None, "classes": None, "class_ids": None, "rivers": [river],
            "cities": [], "source_shape": [rows, cols]}
    base["digest"] = rd.digest(base)
    sheet = rd.variant(base, 0, width_km=WIDTH_KM, height_km=HEIGHT_KM, peak_m=1000.0)
    r = int(0.68 * rows)
    along = sheet["height_m"][r, int(0.32 * cols):int(0.44 * cols)]
    assert (np.diff(along) <= 1e-3).all() and along[-1] < along[0] < 1000.0
    away = sheet["height_m"][r + 20, int(0.3 * cols)]
    assert away > along[0]
    window = _window(1.0, size=(60, 80), origin=(-40.0, 30.0))
    rd._CACHE.clear()
    rd._CACHE[("memory", "r")] = sheet
    cells = rd.tile_rivers({"path": "memory", "digest": "r"}, window)
    rd._CACHE.clear()
    assert cells is not None and cells.sum() >= 12


def test_a_river_drawn_as_a_dot_is_left_out_and_does_not_stop_the_build():
    """A double click with the river tool leaves a river of one place."""
    land = _island()
    sheet = _sheet(land, rivers=[[[0.3, 0.68], [0.3, 0.68]], [[0.3, 0.68], [0.47, 0.68]]])
    window = _window(1.0, size=(60, 80), origin=(-40.0, 30.0))
    rd._CACHE.clear()
    rd._CACHE[("memory", "dot")] = sheet
    cells = rd.tile_rivers({"path": "memory", "digest": "dot"}, window)
    rd._CACHE.clear()
    assert len(sheet["river_beds"]) == 1
    assert cells is not None and cells.sum() >= 12


def _prepared(land, cities=(), rivers=(), classes=None):
    image = Image.fromarray(np.where(land[..., None], 255, 30).astype(np.uint8)
                            .repeat(3, axis=2), "RGB")
    out = io.BytesIO()
    image.save(out, format="PNG")
    return {"preparation": {
        "data": out.getvalue(), "extension": ".png", "terrain_image_mode": "land-water",
        "class_index": classes, "class_ids": None,
        "class_flags": {"follow_biomes": classes is not None},
        "report": {"world_completion": {"enabled": False},
                   "drawn_canvas": {"cities": list(cities), "rivers": list(rivers)}}}}


def test_an_import_becomes_the_region_sheet_with_its_towns_and_rivers():
    land = _island(rows=300, cols=600)
    terrain = _prepared(land, cities=[{"name": "Harrowmere", "kind": "capital",
                                       "lon": -72.0, "lat": -18.0}],
                        rivers=[{"points": [[-72.0, -18.0], [-50.0, -18.0]]}])
    sheet = rd.from_terrain(terrain)
    assert sheet["land"].shape == (300, 600), "every pixel the bench kept"
    assert abs(sheet["land"].mean() - land.mean()) < 0.01
    assert sheet["cities"] == [{"name": "Harrowmere", "kind": "capital", "u": 0.3, "v": 0.6}]
    assert sheet["rivers"] == [[[0.3, 0.6], [0.361111, 0.6]]]
    placed = _prepared(land)
    placed["preparation"]["report"]["world_completion"]["enabled"] = True
    with pytest.raises(rd.DrawingError):
        rd.from_terrain(placed)


def _heightmap(tones, bits, **report):
    out = io.BytesIO()
    top = 2 ** bits - 1
    Image.fromarray(np.rint(tones * top).astype(np.uint16 if bits == 16 else np.uint8)).save(out, "PNG")
    return {"preparation": {
        "data": out.getvalue(), "extension": ".png", "terrain_image_mode": "heightfield",
        "terrain_sea_level_fraction": 0.4, "report": {"world_completion": {"enabled": False}, **report}}}


@pytest.mark.parametrize("bits", [8, 16])
def test_a_heightmap_keeps_its_coast_and_heights_at_either_depth(bits):
    """A 16-bit sheet was clipped to 8 bits: everything above a two hundred
    and fifty-sixth of the scale became the summit, and the sea became land."""
    rows, cols = np.mgrid[:200, :400]
    tones = np.clip(0.95 - np.hypot((cols - 200) / 190, (rows - 100) / 95), 0.02, 1.0)
    sheet = rd.from_terrain(_heightmap(tones, bits))
    land = tones > 0.4
    assert abs(sheet["land"].mean() - land.mean()) < 0.005
    inland = tones > 0.45
    expected = (tones - 0.4) / 0.6
    assert np.abs(sheet["relative"][inland] - expected[inland]).max() < 0.01


def test_the_height_the_author_gave_is_the_peak():
    rows, cols = np.mgrid[:100, :200]
    tones = np.clip(1.0 - np.hypot((cols - 100) / 95, (rows - 50) / 48), 0.02, 1.0)
    answered = lambda **settings: rd.from_terrain(_heightmap(tones, 16, interview={"settings": settings}))
    assert rd.peak_for(900.0, 0, answered()) == 900.0
    assert rd.peak_for(900.0, 0, answered(terrain_land_max_m=5200.0)) == 5200.0
    metres = answered(terrain_height_range="metres", terrain_height_low_m=-1000.0,
                      terrain_height_high_m=3000.0)["metres"]
    assert abs(float(metres.max()) - 3000.0) < 60.0
    assert answered(terrain_land_heights="generated")["relative"] is None


def test_the_cards_are_drawn_small_from_the_sheet_the_region_is_built_to():
    sheet = rd.from_terrain(_prepared(_island(rows=700, cols=1400)))
    small = rd.for_cards(sheet)
    assert small["land"].shape == (256, 512) and sheet["land"].shape == (700, 1400)
    asked = dict(width_km=200.0, height_km=100.0, peak_m=800.0)
    assert rd.variant(small, 1, **asked)["seed"] == rd.variant(sheet, 1, **asked)["seed"]


def test_what_a_region_does_not_keep_is_counted():
    terrain = _prepared(_island())
    terrain["preparation"]["report"]["drawn_canvas"].update(roads=[{}, {}], realms=[{}], labels=[])
    assert rd.from_terrain(terrain)["not_carried"] == {"roads": 2, "realms": 1}


def test_towns_read_off_the_picture_come_too():
    terrain = _prepared(_island(), cities=[{"name": "Harrowmere", "kind": "capital", "lon": -72.0, "lat": -18.0}])
    terrain["preparation"]["report"]["map_labels"] = {"cities": [
        {"name": "Harrowmere", "kind": "town", "lon": 1.0, "lat": 1.0},
        {"name": "Low Wick", "kind": "town", "lon": 36.0, "lat": 18.0}]}
    towns = {city["name"]: (city["kind"], city["u"]) for city in rd.from_terrain(terrain)["cities"]}
    assert towns == {"Harrowmere": ("capital", 0.3), "Low Wick": ("town", 0.6)}


def test_a_guide_that_fights_the_host_climate_is_said_plainly():
    land = _island()
    from world.map_reading import CLASS_IDS
    classes = np.where(land, CLASS_IDS.index("desert"), 255).astype(np.uint8)
    sheet = {"land": land, "classes": classes, "class_ids": list(CLASS_IDS)}
    shares = rd.class_shares(sheet)
    assert shares == {"desert": 1.0}
    wet = rd.guide_conflicts(shares, 14.0, 1600.0)
    assert len(wet) == 1 and "1,600 mm" in wet[0] and "desert" in wet[0]
    assert rd.guide_conflicts(shares, 24.0, 150.0) == []


def test_the_sheet_edges_ask_the_host_for_open_sea_round_an_island():
    assert rd.edge_aim(_island()) == "islands"
    coast = np.zeros((40, 40), dtype=bool)
    coast[:, :25] = True
    assert rd.edge_aim(coast) == "coast"
    assert rd.edge_aim(np.ones((40, 40), dtype=bool)) == "interior"
