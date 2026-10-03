"""Atlas plates across the date line show the whole sheet, both sides of it.

A plate window is a run of grid columns. One across the date line used to be
clipped to -180..180 -- so a realm astride the line got a plate of its larger
side only, and a continent astride it got the whole width of the world. The
window now runs on past the grid's last column and continues from column 0
(``world.atlas_stages.PlateWindow``), and every stage counts columns that way.

The strongest check is the rolled world: turn the same world round by some
columns so its land straddles the line, and a plate across the line must be
the very plate the unturned world draws off the line -- every coast, river,
road, frontier, symbol and name in the same pixel. Only the meridian labels
may differ, because they are the longitudes the sheet now lies at.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import atlas
from world.atlas import plate_window
from world.atlas_stages import PlateWindow
from world.plates import _bbox_window, _smallest_arc, _window_from_km, choose_plates
from world.sphere import Grid

from test_atlas_stage_parity import _rich_plate_inputs


def _old_plate_window(grid, region):
    """The window arithmetic before plates could cross the date line."""
    if region is None:
        return 0, grid.h, 0, grid.w
    lat_min, lat_max, lon_min, lon_max = region
    r0 = int(np.clip((90 - lat_max) / 180 * grid.h, 0, grid.h - 2))
    r1 = int(np.clip((90 - lat_min) / 180 * grid.h, r0 + 2, grid.h))
    c0 = int(np.clip((lon_min + 180) / 360 * grid.w, 0, grid.w - 2))
    c1 = int(np.clip((lon_max + 180) / 360 * grid.w, c0 + 2, grid.w))
    return r0, r1, c0, c1


# ---------------------------------------------------------------------------
# Window arithmetic
# ---------------------------------------------------------------------------

def test_a_window_inside_the_map_is_the_run_of_columns_it_always_was():
    grid = Grid(720, 360, 6371.0)
    rng = np.random.default_rng(5)
    regions = [None, (-90, 90, -180, 180), (-30, 40, -180, -120), (10, 20, 170, 180),
               (-86, 86, -180, 180)]
    for _ in range(400):
        lon0 = float(rng.uniform(-180, 179))
        lon1 = float(rng.uniform(lon0, 180))
        lat0 = float(rng.uniform(-90, 89))
        regions.append((lat0, float(rng.uniform(lat0, 90)), lon0, lon1))
    for region in regions:
        assert plate_window(grid, region) == _old_plate_window(grid, region), region


def test_a_window_across_the_line_runs_on_past_the_last_column():
    grid = Grid(720, 360, 6371.0)
    # 170E to 170W, written either way round the line.
    windows = {plate_window(grid, region) for region in (
        (-10, 10, 170, 190), (-10, 10, 170, -170), (-10, 10, -190, -170))}
    assert len(windows) == 1
    r0, r1, c0, c1 = windows.pop()
    # 739, not 740: the same truncation every window has always had.
    assert (r0, r1, c0) == (160, 200, 700) and c1 in (739, 740)
    # Never more than once round.
    r0, r1, c0, c1 = plate_window(grid, (-10, 10, 170, 600))
    assert c1 == c0 + grid.w


def test_the_window_counts_columns_on_past_the_line_and_crops_both_sides():
    world = np.arange(6 * 10).reshape(6, 10)
    inside = PlateWindow(1, 4, 2, 6, 10)
    assert not inside.wraps
    np.testing.assert_array_equal(inside.crop(world), world[1:4, 2:6])
    assert inside.col(3) == 3 and inside.contains(2, 5) and not inside.contains(2, 6)

    across = PlateWindow(1, 4, 7, 13, 10)        # columns 7, 8, 9, 0, 1, 2
    assert across.wraps and across.ncol == 6
    np.testing.assert_array_equal(
        across.crop(world), world[1:4][:, [7, 8, 9, 0, 1, 2]])
    assert [across.col(c) for c in (7, 9, 0, 2, 3, 6)] == [7, 9, 10, 12, 13, 16]
    assert [across.contains(2, c) for c in (6, 7, 9, 0, 2, 3)] == [
        False, True, True, True, True, False]
    np.testing.assert_array_equal(across.col(np.array([8, 1])), [8, 11])
    assert tuple(across) == (1, 4, 7, 13)


def test_cells_either_side_of_the_line_are_held_by_the_short_arc_over_it():
    assert _smallest_arc([160.0, 175.0, -175.0, -170.0]) == (160.0, 190.0)
    assert _smallest_arc([-40.0, 10.0, 30.0]) == (-40.0, 30.0)
    # A landmass all the way round has no short arc to turn to.
    ring = -179.75 + 0.5 * np.arange(720)
    assert _smallest_arc(ring) == (float(ring[0]), float(ring[-1]))


def test_a_bounding_window_crosses_the_line_only_when_its_cells_do():
    grid = Grid(720, 360, 6371.0)
    cells = np.array([(r, c) for r in range(150, 200) for c in list(range(690, 720))
                      + list(range(0, 30))])
    lat0, lat1, lon0, lon1 = _bbox_window(grid, cells)
    assert 160 < lon0 < 180 < lon1 < 200, (lon0, lon1)
    r0, r1, c0, c1 = plate_window(grid, (lat0, lat1, lon0, lon1))
    assert c0 < 690 and 750 < c1 < 780
    # Cells near the line on one side only: slid inside the map as before.
    near = np.array([(r, c) for r in range(150, 200) for c in range(700, 720)])
    assert _bbox_window(grid, near)[3] == 180.0
    # A point window over the line slides unless its subject crosses it.
    assert _window_from_km(grid, 0.0, 179.0, 2000.0)[3] == 180.0
    lat0, lat1, lon0, lon1 = _window_from_km(grid, 0.0, 179.0, 2000.0, wrap=True)
    assert lon0 < 179.0 < 180.0 < lon1 and lon1 - lon0 == pytest.approx(
        _window_from_km(grid, 0.0, 0.0, 2000.0)[3] * 2)


def _hearth_by_the_line(shift=0):
    """An island astride the date line, its hearth three degrees east of it."""
    grid = Grid(720, 360, 6371.0)
    centre = grid.xyz[249, 0] + grid.xyz[249, -1]
    land = grid.great_circle_km(grid.xyz, centre / np.linalg.norm(centre)) < 900.0
    elev = np.where(land, 300.0, -3000.0)
    row, col = 249, 5                         # 34.75 S, 177.25 W
    assert land[row, col]
    civ = SimpleNamespace(cradles=[{"row": row, "col": (col + shift) % grid.w}])
    land, elev = np.roll(land, shift, axis=1), np.roll(elev, shift, axis=1)
    from world.config import PlanetConfig
    cfg = PlanetConfig()
    region = [p for p in choose_plates(
        grid, cfg, land, elev, SimpleNamespace(), civ, None, None, {})
        if p["kind"] == "region"]
    assert len(region) == 1
    return grid, land, civ.cradles[0], region[0]["region"]


def test_a_hearth_by_the_line_is_framed_on_its_own_coast_not_the_ocean():
    # The pull toward nearby coast averaged longitudes as numbers: coast at
    # +178 and -178 came out near 0, and Ljosgardr's Dominion of Nigh'Karak
    # was framed 43 degrees east of its hearth, on open ocean -- a plate with
    # no shore at all, which the coast stage then could not draw.
    grid, land, hearth, region = _hearth_by_the_line()
    r0, r1, c0, c1 = plate_window(grid, region)
    assert r0 <= hearth["row"] < r1 and c0 <= hearth["col"] < c1, (region, hearth)
    assert land[r0:r1, c0:c1].mean() > 0.3, region

    # The pull is the one the same island gets away from the line: turned 90
    # degrees east, its frame is this one turned 90 degrees -- slid back off
    # the line here, as a regional sheet whose hearth is on the map always is.
    _, _, _, off = _hearth_by_the_line(shift=180)
    assert (region[0], region[1]) == pytest.approx((off[0], off[1]))
    west, east = off[2] - 90.0, off[3] - 90.0
    assert west < -180.0 < east
    assert (region[2], region[3]) == pytest.approx((-180.0, east + (-180.0 - west)))


def test_the_legend_and_the_rebuild_key_read_a_window_across_the_line():
    from world.atlas_legend import _in, _line_in, _path_in, _window
    shape = (720, 360, 6371.0)
    window = _window(shape, (-10, 10, 170, 190))
    assert tuple(window) == (160, 200, 700, 739) and window.wraps
    assert _in({"row": 180, "col": 5}, window) and _in({"row": 180, "col": 715}, window)
    assert not _in({"row": 180, "col": 25}, window)
    assert _path_in([(180, 718), (180, 719), (180, 0)], window)
    assert _line_in([(0.0, 179.0), (0.0, -179.5), (0.0, -178.0)], window, shape)

    from world.stage_checkpoint import plate_fingerprint
    grid = Grid(720, 360, 6371.0)
    names = {"powers": {"P1": "Far Gyre"}}

    def print_for(lon):
        fantasy = SimpleNamespace(regions=[{"lat": 0.0, "lon": lon, "fantasy_id": 3,
                                            "area_km2": 1.0e6}])
        return plate_fingerprint({"mode": "region", "region": (-10, 10, 170, 190)},
                                 grid, names, fantasy)

    # A place of power just over the line is on the sheet, so the key reads it.
    assert print_for(-175.0) != print_for(-150.0)
    assert print_for(-150.0) == print_for(-140.0)


def test_a_fog_veil_is_read_across_the_line():
    from PIL import Image
    from world.player_atlas import fog_veil
    grid = Grid(72, 36, 6371.0)
    mask = np.zeros((36, 72), np.float32)
    mask[:, :6] = 1.0                       # the party has seen just east of the line
    art = Image.new("RGB", (240, 120), (200, 180, 140))
    veiled = np.asarray(fog_veil(mask)(art, PlateWindow(10, 26, 62, 78, 72), grid),
                        np.float32)
    # Columns 62..71 are fogged, 72..77 (0..5) are clear.
    np.testing.assert_allclose(veiled[60, 225], (200, 180, 140), atol=2)
    assert np.abs(veiled[60, 20] - (200, 180, 140)).max() > 10


# ---------------------------------------------------------------------------
# A rendered plate across the line
# ---------------------------------------------------------------------------

def _rolled(inputs, shift):
    """The same world turned east by ``shift`` columns."""
    (grid, cfg, elevation, land, hydrology, biome, canopy, civ, settle, fantasy,
     tectonics, names) = inputs
    W = grid.w

    def roll(a):
        return np.roll(np.asarray(a), shift, axis=1)

    def cell(rec):
        return dict(rec, col=(int(rec["col"]) + shift) % W)

    def lon(value):
        return (float(value) + shift * 360.0 / W + 180.0) % 360.0 - 180.0

    hydro = SimpleNamespace(**vars(hydrology))
    for key in ("is_river", "drainage_km2", "lake", "salt_pan"):
        setattr(hydro, key, roll(getattr(hydrology, key)))
    hydro.rivers = [dict(river, path=[(f // W) * W + (f % W + shift) % W
                                      for f in river["path"]])
                    for river in hydrology.rivers]
    hydro.deltas = [cell(delta) for delta in hydrology.deltas]
    civ = SimpleNamespace(**{key: [cell(rec) for rec in getattr(civ, key)]
                             for key in ("cradles", "secondary", "towns")})

    def path(rows):
        rows = np.array(rows)
        rows[:, 1] = (rows[:, 1] + shift) % W
        return rows

    settle = SimpleNamespace(**dict(vars(settle), realm=roll(settle.realm),
                                    roads=[path(r) for r in settle.roads],
                                    sea_lanes=[path(r) for r in settle.sea_lanes],
                                    forts=[cell(f) for f in settle.forts]))
    fantasy = SimpleNamespace(
        id_map=roll(fantasy.id_map), intensity=roll(fantasy.intensity),
        regions=[dict(cell(r), lon=lon(r["lon"])) for r in fantasy.regions],
        leylines=[[(lat, lon(lo)) for lat, lo in line] for line in fantasy.leylines])
    tectonics = SimpleNamespace(btype=roll(tectonics.btype), hotspot_mask=None)
    return (grid, cfg, roll(elevation), roll(land), hydro, roll(biome), roll(canopy),
            civ, settle, fantasy, tectonics, names)


def _render(inputs, path, region, mode="region"):
    (grid, cfg, elevation, land, hydrology, biome, canopy, civ, settle, fantasy,
     tectonics, names) = inputs
    # No margin band: the locator inset is the one piece of the sheet that
    # rightly shows where on the planet the window lies.
    cfg = replace(cfg, atlas_margin=False)
    atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy, str(path),
        civ=civ, fantasy=fantasy, settle=settle, tec=tectonics, names=names,
        region=region, width_px=480, title="Seam plate", seed=23, mode=mode,
        label_mode="full")
    from PIL import Image
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB")).copy(), dict(atlas.PLATE_AUDITS[str(path)])


@pytest.mark.parametrize("mode", ["region", "continent"])
def test_a_plate_across_the_line_is_the_plate_of_the_same_ground_off_it(tmp_path, mode):
    inputs = _rich_plate_inputs()
    grid = inputs[0]
    # Columns 24..40 hold the mainland's middle; turned 40 columns east they
    # are 64..71 and 0..7, astride the date line.
    shift = 40
    flat = (-10.0, 40.0, -60.0, 20.0)
    across = (-10.0, 40.0, 140.0, 220.0)
    assert plate_window(grid, flat)[2:] == (24, 40)
    assert plate_window(grid, across)[2:] == (64, 80)

    before, audit_before = _render(inputs, tmp_path / "flat.png", flat, mode)
    after, audit_after = _render(_rolled(inputs, shift), tmp_path / "across.png",
                                 across, mode)
    assert before.shape == after.shape
    # The names: the same ones, set in the same places.
    for key in ("placed", "dropped_count", "clipped", "overlaps", "misplaced"):
        assert audit_before[key] == audit_after[key], key
    assert audit_before["placed"] >= 2

    # The meridian labels sit along the foot of the sheet; they are the only
    # thing that may differ, because they name the longitudes the sheet is at.
    H = before.shape[0]
    foot = H - 36
    differs = np.any(before != after, axis=2)
    assert not differs[:foot].any(), np.argwhere(differs[:foot])[:10]
    assert differs[foot:].any(), "the meridians should be lettered differently"


def test_the_meridians_across_the_line_read_east_then_west(tmp_path, monkeypatch):
    seen = []
    from PIL import ImageDraw
    real_text = ImageDraw.ImageDraw.text

    def text(self, xy, string, *args, **kwargs):
        if kwargs.get("anchor") == "mb":
            seen.append((round(xy[0]), string))
        return real_text(self, xy, string, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", text)
    from PIL import Image
    img = Image.new("RGB", (800, 400), (240, 230, 210))
    grid = Grid(720, 360, 6371.0)
    atlas._graticule(img, grid, 800, 400, *plate_window(grid, (-30, 30, 150, 230)))
    labels = [label for _x, label in sorted(seen)]
    assert labels == ["160°E", "170°E", "180°", "170°W", "160°W", "150°W", "140°W"], labels
