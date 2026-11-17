"""Finer ground under a World atlas plate's closer look
(world/plate_zoom_finer.py): which ground a look is drawn from, where the
saved cells' places land on its lattice, and that the atlas renderer draws
a look from it."""

from types import SimpleNamespace

import numpy as np
import pytest

from world import plate_zoom_finer as pf


def test_the_lattice_refines_while_a_fine_cell_keeps_its_pixels():
    # Under 12 px a saved cell a fine cell would be under 6 px: no finer ground.
    assert pf.lattice_k(11.0) == 1
    assert pf.lattice_k(12.0) == 2
    assert pf.lattice_k(100.0) == 16
    assert pf.lattice_k(5000.0) == pf.MAX_FINE
    # No finer than the first power of two that holds the source's cells.
    assert pf.lattice_k(500.0, 5.3) == 8
    assert pf.lattice_k(500.0, 4.0) == 4
    assert pf.lattice_k(500.0, 1.2) == 2


def test_lattice_cells_lie_on_their_saved_cells():
    height, width = 180, 360
    whole = (40, 44, 100, 103)
    lat, lon = pf.lattice_lat_lon(whole, 4, height, width)
    assert lat.shape == (16,) and lon.shape == (12,)
    lon2, lat2 = np.meshgrid(lon, lat)
    cells = pf.to_cells(lat2, lon2, whole, height, width)
    # Each fine cell's centre a quarter cell apart inside its saved cell.
    assert cells[0, 0] == pytest.approx((100.125, 40.125))
    assert cells[-1, -1] == pytest.approx((102.875, 43.875))
    lattice = pf.on_lattice(cells, whole, 4)
    assert lattice[2, 3] == pytest.approx((3.5, 2.5))
    assert pf.whole_bounds(whole, height, width) == pytest.approx((50.0, 46.0, -80.0, -77.0))


def test_a_window_across_the_date_line_counts_on_past_the_last_column():
    height, width = 180, 360
    whole = (80, 82, 358, 362)
    north, south, west, east = pf.whole_bounds(whole, height, width)
    assert (west, east) == pytest.approx((178.0, 182.0))
    lat, lon = pf.lattice_lat_lon(whole, 2, height, width)
    assert lon[-1] == pytest.approx(-178.25)
    lon2, lat2 = np.meshgrid(lon, lat)
    cells = pf.to_cells(lat2, lon2, whole, height, width)
    assert cells[0, -1, 0] == pytest.approx(361.75)
    # A point a little west of the window stays west of it.
    assert pf.to_cells(10.0, 177.5, whole, height, width)[0] == pytest.approx(357.5)


def test_a_resimulated_window_is_cut_to_the_looks_cells():
    height, width = 180, 360
    # A raster over saved rows 38.. and columns 97.. at 4 fine cells a cell.
    origin = pf.window_origin((52.0, 40.0, -83.0, -70.0), height, width)
    assert origin == (38, 97)
    rows, cols = pf.window_cut((40, 44, 100, 103), origin, 4, (48, 52), width)
    assert (rows.start, rows.stop, cols.start, cols.stop) == (8, 24, 12, 24)
    # A raster that does not hold the cells is not cut.
    assert pf.window_cut((40, 60, 100, 103), origin, 4, (48, 52), width) is None
    # Across the date line the raster's columns run on round the world.
    rows, cols = pf.window_cut((80, 82, 358, 362), (78, 355), 2, (8, 20), width)
    assert (cols.start, cols.stop) == (6, 14)


def _ground(land=None, k=4, whole=(10, 13, 20, 24), reaches=None):
    shape = ((whole[1] - whole[0]) * k, (whole[3] - whole[2]) * k)
    land = np.ones(shape, bool) if land is None else land
    return pf.FinerGround(whole, k, "sharpened", 360, np.where(land, 200.0, -100.0),
                          land, np.zeros(shape, np.int16), np.zeros(shape, np.float32),
                          np.zeros(shape, bool), reaches)


def test_a_settlement_the_finer_coast_leaves_at_sea_moves_onto_its_land():
    land = np.ones((12, 16), bool)
    land[:, :7] = False                         # the finer coast runs further east
    ground = _ground(land)
    coastal = {"row": 11, "col": 21, "port": True}
    inland = {"row": 12, "col": 23}
    away = {"row": 30, "col": 21}
    civ = SimpleNamespace(cradles=[coastal], secondary=[inland], towns=[away])
    placed = ground.placed(civ)
    moved = placed.cradles[0]
    # Onto the nearest finer land, within a saved cell, its cell kept.
    assert (moved["row"], moved["col"]) == (11, 21)
    assert moved["site_col"] == pytest.approx(20 + 7.5 / 4 - 0.5)
    assert moved["site_row"] == pytest.approx(10 + 6.5 / 4 - 0.5)
    assert placed.secondary[0] is inland and placed.towns[0] is away
    # The saved records are left as they are.
    assert "site_col" not in coastal and civ.cradles[0] is coastal


def test_a_settlement_with_no_finer_land_nearby_stays_put():
    ground = _ground(np.zeros((12, 16), bool))
    record = {"row": 11, "col": 21}
    assert ground.placed(SimpleNamespace(cradles=[record], secondary=[], towns=[])).cradles[0] is record


def test_rivers_are_laid_on_the_lattice_off_the_lakes():
    reach = {"geometry_xy": np.array([[20.1, 10.1], [23.9, 12.9]])}
    ground = _ground(reaches=[reach])
    assert ground.rivers[0, 0] and ground.rivers[-1, -1]
    assert ground.rivers.sum() >= 15
    assert pf.expand(np.array([[1, 2]]), 2).tolist() == [[1, 1, 2, 2], [1, 1, 2, 2]]
    with pytest.raises(ValueError):
        pf.FinerGround((0, 2, 0, 2), 4, "sharpened", 360, *(np.zeros((4, 4)),) * 5)


def test_a_built_map_is_preferred_and_the_saved_cells_stand_where_neither_helps(monkeypatch):
    calls = []
    built, sharpened = object(), object()
    monkeypatch.setattr(pf, "built_ground", lambda *a: calls.append("built") or built)
    monkeypatch.setattr(pf, "sharpened_ground", lambda *a: calls.append("sharp") or sharpened)
    assert pf.ground_for("w", {}, (0, 2, 0, 2), 64.0, 1.0) is built
    assert calls == ["built"]
    monkeypatch.setattr(pf, "built_ground", lambda *a: None)
    assert pf.ground_for("w", {}, (0, 2, 0, 2), 64.0, 1.0) is sharpened
    # A map that cannot be read leaves the look to the next source.
    def unreadable(*args):
        raise OSError("tile missing")
    monkeypatch.setattr(pf, "built_ground", unreadable)
    assert pf.ground_for("w", {}, (0, 2, 0, 2), 64.0, 1.0) is sharpened
    # Not yet past the saved cells: neither is asked.
    calls.clear()
    assert pf.ground_for("w", {}, (0, 2, 0, 2), 8.0, 1.0) is None
    assert calls == []


def test_a_world_with_saved_heights_has_closer_levels_past_its_cells(tmp_path):
    from world.plate_zoom import ATLAS_CELL_PX
    assert pf.finest_cell_px(str(tmp_path)) == ATLAS_CELL_PX
    np.savez(tmp_path / "world_data.npz", elevation=np.zeros((2, 4)), land=np.zeros((2, 4), bool))
    assert pf.finest_cell_px(str(tmp_path)) == ATLAS_CELL_PX * pf.MAX_FINE
    assert pf.revision(str(tmp_path)) == ()


def test_the_renderer_draws_a_closer_look_from_finer_ground():
    from tests.test_atlas_stage_parity import _rich_plate_inputs
    from world import atlas

    (grid, cfg, elevation, land, hydrology, biome, canopy, civ, settle, fantasy,
     tectonics, names) = _rich_plate_inputs()
    whole = (14, 22, 16, 28)
    k = 4
    lat, lon = pf.lattice_lat_lon(whole, k, grid.h, grid.w)
    inputs = {"grid": grid, "elevation": elevation, "land": land, "biome_id": biome,
              "canopy": canopy, "hydrology": hydrology}
    fill = pf._world_fill(inputs, whole, k)
    # A finer coast: a bay cut into the saved land.
    fine_land = fill["land"].copy()
    fine_land[8:20, 10:22] = False
    reach = {"geometry_xy": np.array([[18.0, 15.0], [22.0, 18.0], [26.0, 20.0]]),
             "mean_discharge_m3s": 400.0, "drainage_km2": 40000.0, "stream_order": 4}
    ground = pf.FinerGround(whole, k, "sharpened", grid.w,
                            np.where(fine_land, fill["elevation"], -80.0).astype(np.float32),
                            fine_land, fill["biome_id"], fill["canopy"], fill["lake"], [reach])
    from dataclasses import replace
    from world.plate_zoom import _cells_region
    cfg = replace(cfg, atlas_margin=False)

    def draw(with_ground):
        return atlas.render_atlas(
            grid, cfg, elevation, land, hydrology, biome, canopy, "zoom:test",
            civ=civ, fantasy=fantasy, settle=settle, tec=tectonics, names=names,
            region=_cells_region(grid, whole), width_px=12 * 48, seed=3,
            source_grid_limit=False, furniture=False,
            ground=ground if with_ground else None)

    finer, saved = np.asarray(draw(True)), np.asarray(draw(False))
    assert finer.shape == saved.shape == (8 * 48, 12 * 48, 3)
    # The bay is drawn as sea, where the saved cells drew land.
    bay = (slice(2 * 48 + 8, 5 * 48 - 8), slice(int(2.5 * 48) + 8, int(5.5 * 48) - 8))
    sea_blue = lambda part: float((part[..., 2].astype(int) - part[..., 0]).mean())
    assert sea_blue(finer[bay]) > sea_blue(saved[bay]) + 20
    # Another window's ground is refused.
    with pytest.raises(ValueError):
        atlas.render_atlas(grid, cfg, elevation, land, hydrology, biome, canopy, "zoom:x",
                           region=_cells_region(grid, (0, 8, 0, 12)), width_px=200,
                           source_grid_limit=False, furniture=False, ground=ground)


class _Frame:
    """A frame over latitudes and longitudes, linear in both, ``per`` cells
    to a saved cell of a 48 by 24 world."""

    def __init__(self, north, south, west, east, per):
        self.north, self.south, self.west, self.east = north, south, west, east
        self.w = int(round((east - west) / 7.5 * per))
        self.h = int(round((north - south) / 7.5 * per))
        self.cell_km = 834.0 / per

    def fractions(self, lat, lon):
        lat, lon = np.asarray(lat, float), np.asarray(lon, float)
        return ((lon - self.west) / (self.east - self.west),
                (self.north - lat) / (self.north - self.south))


def _built(monkeypatch, frame, land):
    from world import sharpen_window
    elevation = np.where(land, 300.0, -200.0)
    subject = SimpleNamespace(
        kind="region", frame=frame, available={"elevation", "land", "biome_id"},
        cells=lambda names, window: {
            name: {"elevation": elevation, "land": land,
                   "biome_id": np.full(land.shape, 7, np.int16)}[name][
                window[0]:window[1], window[2]:window[3]] for name in names})
    monkeypatch.setattr(sharpen_window, "built_cover", lambda world_dir, bounds: subject)
    monkeypatch.setattr(sharpen_window, "_reaches", lambda subject: None)


def _saved(height=24, width=48):
    from world.sphere import Grid
    return {"grid": Grid(width, height, 6371.0), "elevation": np.full((height, width), -500.0),
            "land": np.zeros((height, width), bool),
            "biome_id": np.zeros((height, width), np.int16),
            "canopy": np.zeros((height, width)),
            "hydrology": SimpleNamespace(lake=np.zeros((height, width), bool))}


def test_a_built_maps_ground_is_read_onto_the_lattice_where_its_frame_holds(monkeypatch):
    # Saved cells 8..12 by 10..14: 30 to 0 degrees north, 105 to 75 west.
    whole = (8, 12, 10, 14)
    # The map's frame holds the window's western half, at four cells a saved cell.
    frame = _Frame(30.0, 0.0, -105.0, -90.0, 4)
    land = np.zeros((frame.h, frame.w), bool)
    land[:, 3:] = True
    _built(monkeypatch, frame, land)
    ground = pf.built_ground("w", _saved(), whole, 64.0, 13.0)
    # Eight fine cells would leave 8 px; the map holds four a saved cell.
    assert (ground.k, ground.source, ground.land.shape) == (4, "region", (16, 16))
    # Its coast, where the frame holds the window; the saved sea beyond it.
    assert not ground.land[:, :2].any() and ground.land[:, 4:7].all()
    assert not ground.land[:, 9:].any()
    assert (ground.biome_id[:, 4:7] == 7).all() and (ground.biome_id[:, 9:] == 0).all()
    assert ground.reaches is None


def test_a_built_map_no_finer_than_the_saved_cells_is_not_finer_ground(monkeypatch):
    frame = _Frame(30.0, 0.0, -105.0, -75.0, 1)
    _built(monkeypatch, frame, np.ones((frame.h, frame.w), bool))
    assert pf.built_ground("w", _saved(), (8, 12, 10, 14), 64.0, 13.0) is None


def test_the_sharpened_ground_lies_on_the_saved_cells_it_refines(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world import downscale as ds
    from world.sphere import Grid

    world = build_professionalization_world(tmp_path)
    with np.load(world / "world_data.npz") as data:
        saved = {name: np.asarray(data[name]) for name in
                 ("elevation", "land", "biome_id", "canopy", "lake")}
    land = saved["land"].astype(bool)
    grid = Grid(land.shape[1], land.shape[0], 6371.0)
    inputs = {"grid": grid, "elevation": saved["elevation"], "land": land,
              "biome_id": saved["biome_id"], "canopy": saved["canopy"],
              "hydrology": SimpleNamespace(lake=saved["lake"], river_reaches=[])}
    ds._RECENT.clear()
    # Across the continent's western coast.
    whole = (8, 13, 0, 6)
    ground = pf.sharpened_ground(str(world), inputs, whole, 64.0, grid.dlat_km / 64.0)
    assert (ground.source, ground.k) == ("sharpened", 8)
    share = ground.land.reshape(5, 8, 6, 8).mean(axis=(1, 3))
    window = land[8:13, 0:6]
    # The finer coast keeps each saved cell's side of it.
    assert (share[window] > 0.5).all() and (share[~window] < 0.5).all()
    # A window wider than Sharpen as I zoom re-simulates has none.
    assert pf.sharpened_ground(str(world), inputs, (0, 24, 0, 48), 64.0, 1.0) is None


def test_a_river_name_moves_onto_the_finer_river_it_names():
    # The saved course runs along row 11's centres; the finer river a little
    # south of them, with a small tributary just north.
    trunk = {"geometry_xy": np.array([[20.0, 12.2], [24.0, 12.2]]), "drainage_km2": 9000.0}
    creek = {"geometry_xy": np.array([[20.0, 11.1], [24.0, 11.1]]), "drainage_km2": 400.0}
    ground = _ground(reaches=[trunk, creek])
    run = [(11, col) for col in range(20, 24)]
    snapped = ground.snap_course(run)
    # On the trunk, not the nearer creek: row 12.2 is index 11.7.
    assert len(snapped) == 4
    assert all(row == pytest.approx(11.7) for row, _col in snapped)
    assert [col for _row, col in snapped] == pytest.approx([20.0, 21.0, 22.0, 23.0], abs=0.13)
    # Far from any finer river the saved course stands.
    far = [(2, col) for col in range(20, 24)]
    assert ground.snap_course(far) == far
    assert _ground().snap_course(run) == run


def test_a_river_name_across_the_date_line_snaps_on_the_counted_on_columns():
    reach = {"geometry_xy": np.array([[358.0, 11.0], [362.0, 11.0]]), "drainage_km2": 500.0}
    ground = _ground(whole=(10, 13, 358, 362), reaches=[reach])
    snapped = ground.snap_course([(10, 359), (10, 0), (10, 1)])
    # Column 0 is column 360 on a window that starts at 358.
    assert [col for _row, col in snapped] == pytest.approx([359.0, 360.0, 361.0], abs=0.13)
    assert all(row == pytest.approx(10.5) for row, _col in snapped)


def test_lakes_too_small_to_read_at_the_looks_scale_are_left_out():
    lake = np.zeros((12, 16), bool)
    lake[1:7, 1:7] = True          # 36 fine cells
    lake[9, 12] = True             # one fine cell
    lake[10, 2] = True             # one fine cell, over a lake the plate shows
    lake[4, 12:14] = True          # two fine cells
    shown = np.zeros((3, 4), bool)
    shown[2, 0] = True
    whole, k = (10, 13, 20, 24), 4
    ground = pf.FinerGround(whole, k, "sharpened", 360, np.full((12, 16), 200.0),
                            np.ones((12, 16), bool), np.zeros((12, 16), np.int16),
                            np.zeros((12, 16), np.float32), lake,
                            [{"geometry_xy": np.array([[20.1, 12.6], [23.9, 12.6]])}])
    # 16 px a saved cell: a fine cell is 4 px, 16 square pixels; a lake
    # needs 30, so two fine cells.
    ground.keep_legible_lakes(16.0, shown)
    assert ground.lake[1:7, 1:7].all() and ground.lake[4, 12:14].all()
    assert not ground.lake[9, 12]
    assert ground.lake[10, 2]
    # Without the plate's own lakes the small one goes too.
    ground.keep_legible_lakes(16.0)
    assert not ground.lake[10, 2] and ground.lake[1:7, 1:7].all()
    # Closer in, the single cell would have stayed.
    small = pf.FinerGround(whole, k, "sharpened", 360, np.full((12, 16), 200.0),
                           np.ones((12, 16), bool), np.zeros((12, 16), np.int16),
                           np.zeros((12, 16), np.float32), lake)
    small.keep_legible_lakes(64.0)
    assert small.lake[9, 12]


def _saved_rivers():
    drainage = np.zeros((24, 48))
    drainage[10, 5:15] = np.linspace(1000.0, 10000.0, 10)
    path = np.ravel_multi_index((np.full(10, 10), np.arange(5, 15)), (24, 48))
    hydro = SimpleNamespace(drainage_km2=drainage, river_reaches=[
        {"path": path, "end_mean_discharge_m3s": 200.0, "mean_discharge_m3s": 210.0}])
    return hydro, drainage


def test_a_sharpened_river_takes_the_flow_of_the_saved_river_it_follows():
    hydro, drainage = _saved_rivers()
    runoff = pf.saved_runoff(hydro, (24, 48))
    assert runoff[10, 7] == pytest.approx(0.02) and np.isnan(runoff[0, 0])
    # A finer course a little off the saved one, draining about as much.
    course = np.array([[8.2, 11.4], [10.5, 11.3], [12.8, 11.2]])
    assert pf.matched_runoff(course, 6000.0, runoff, drainage) == pytest.approx(0.02)
    # A creek beside it draining far less is not that river.
    assert pf.matched_runoff(course, 100.0, runoff, drainage) is None
    # Nor is a course nowhere near a saved river.
    assert pf.matched_runoff(np.array([[30.0, 3.0], [31.0, 3.0]]), 6000.0,
                             runoff, drainage) is None
    assert pf.saved_runoff(SimpleNamespace(river_reaches=[]), (24, 48)) is None


def test_sharpened_rivers_carry_the_matched_flow_or_the_median_runoff(monkeypatch):
    from world import downscale as ds
    hydro, drainage = _saved_rivers()
    runoff = pf.saved_runoff(hydro, (24, 48))
    # A window from saved cell (8, 4) at four fine cells to a saved cell.
    lines = [{"points": np.array([[16.0, 13.0], [26.0, 13.0], [36.0, 13.0]]), "flow_km2": 5000.0},
             {"points": np.array([[40.0, 24.0], [44.0, 26.0]]), "flow_km2": 300.0}]
    monkeypatch.setattr(ds, "river_lines", lambda result, threshold: lines)
    result = {"scale": 4, "extent": (30.0, -30.0, -150.0, -105.0)}
    reaches = pf.sharpened_reaches(result, (8, 16, 4, 16), 24, 48, 5.0, 0.005,
                                   (runoff, drainage))
    assert [round(row["mean_discharge_m3s"], 3) for row in reaches] == [100.0, 1.5]
