"""Child maps near the poles (world/regional_refinement*.py).

Poleward of about 60 degrees a fine cell is much narrower east-west than it
is tall, and noise drawn cell by cell gave the refined ground a north-south
grain of ridges a few kilometres apart that turned the world's rivers out of
their courses. The generated detail is laid out on the ground there instead
(`ground_spread`, `on_ground`); away from the poles it is the grid's own and
a child map is the same bytes as before. Roads the world saved cut at the
date line are joined again, so a polar child map across the seam routes each
road as one path.

The synthetic planet is a Sketch-sized (360 x 180) one with one round dome
near a pole whose rivers were routed on the coarse grid with the
refinement's own tools, so the parent's channels, receivers and catchments
agree with each other exactly.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from world import regional_refinement as rr
from world import regional_refinement_geometry as geometry
from world import regional_refinement_hydrology as hydrology
from world import regional_refinement_places as places
from world import regional_refinement_simulation as simulation
from world.biomes import BIOME_INDEX
from world.line_geometry import split_longitude
from world.regional_projects import _bounds

HEIGHT, WIDTH = 180, 360
RADIUS_KM = 6100.0


def _polar_fields(lat0: float, lon0: float = 0.0):
    lat = 90.0 - (np.arange(HEIGHT) + 0.5) * 180.0 / HEIGHT
    lon = -180.0 + (np.arange(WIDTH) + 0.5) * 360.0 / WIDTH
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    # Degrees on the ground from the dome's centre, so it is round on the
    # sphere rather than in degrees of longitude.
    y = lat2 - lat0
    x = ((lon2 - lon0 + 180.0) % 360.0 - 180.0) * np.cos(np.deg2rad(lat2))
    r2 = (y / 9.0) ** 2 + (x / 9.0) ** 2
    ridge = 700.0 * np.exp(-((x - 0.4 * y) / 2.0) ** 2)
    rough = 120.0 * np.sin(y * 1.9) * np.cos(x * 1.7)
    elevation = 1900.0 * (1.0 - r2) - 250.0 + ridge * (r2 < 1) + rough
    elevation = np.where(r2 < 1.35, elevation, -3200.0)
    land = elevation > 0.0
    seeds = land & ~geometry._neighbourhood(land, np.min)
    filled, parent, order = hydrology.priority_flood(elevation, land, seeds)
    step = math.pi * RADIUS_KM / HEIGHT
    dx = 2.0 * math.pi * RADIUS_KM / WIDTH * np.cos(np.deg2rad(lat))
    steps = hydrology._steps_km(elevation.shape, step, dx)
    routing = hydrology.breach(elevation, land, filled, parent, seeds)
    receiver = hydrology.receivers(routing, land, parent, np.zeros_like(land), steps, 0.0)
    area = np.broadcast_to((step * dx)[:, None], elevation.shape)
    drainage = hydrology.accumulate(np.where(land, area, 0.0), receiver,
                                    hydrology._downstream_order(routing, order), land)
    is_river = land & (drainage >= 3.0 * step * step)
    temperature = 28.0 - 0.5 * np.abs(lat2) - 6.2 * np.maximum(elevation, 0.0) / 1000.0
    precip = np.clip(1300.0 - 10.0 * np.abs(lat2) + 200.0 * np.sin(lon2 / 6.0), 150.0, None)
    biome = np.full(elevation.shape, BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["tundra"]
    return {
        "elevation": elevation.astype(np.float32), "land": land,
        "is_river": is_river, "lake": np.zeros(land.shape, bool),
        "drainage_km2": drainage.astype(np.float32),
        "discharge_mean_m3s": (drainage * 0.012).astype(np.float32),
        "flow_receiver_a": receiver.astype(np.int32),
        "flow_receiver_b": receiver.astype(np.int32),
        "flow_fraction_a": np.ones(land.shape, np.float32),
        "flow_fraction_b": np.zeros(land.shape, np.float32),
        "temp_annual": temperature.astype(np.float32),
        "temp_warmest": (temperature + 6.0).astype(np.float32),
        "temp_coldest": (temperature - 6.0).astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "runoff_annual_mm": (precip * 0.35).astype(np.float32),
        "wind_u": np.full(land.shape, 6.0, np.float32),
        "wind_v": np.zeros(land.shape, np.float32),
        "biome_id": biome,
    }


def _save_world(folder, fields):
    folder.mkdir(parents=True)
    np.savez_compressed(folder / "world_data.npz", **fields)
    step = math.pi * RADIUS_KM / HEIGHT
    (folder / "world_config.json").write_text(json.dumps({
        "seed": 991, "width": WIDTH, "height": HEIGHT, "radius_km": RADIUS_KM,
        "sea_level_m": 0.0, "lapse_rate_c_per_km": 6.2,
        "river_threshold_km2": 3.0 * step * step, "river_min_mean_discharge_m3s": 6.0}))
    (folder / "world_summary.json").write_text(json.dumps({
        "cradles": [], "secondary_centres": [], "towns": [], "names": {}}))
    (folder / "world.json").write_text(json.dumps({"id": folder.name, "name": "Polar"}))
    return folder


@pytest.fixture(scope="module")
def polar_world(tmp_path_factory):
    return _save_world(tmp_path_factory.mktemp("worlds") / "world_polar", _polar_fields(84.0))


def test_generated_detail_is_the_grids_own_away_from_the_poles():
    dy_km = 26.0
    aspects = np.array([1.0, 0.86, 0.7, 0.5])
    spread = geometry.ground_spread(dy_km, aspects * dy_km)
    assert np.array_equal(spread, np.ones(4))
    noise = np.random.default_rng(1).normal(size=(4, 9))
    assert geometry.on_ground(noise, spread) is noise
    # Poleward the shape on the ground grows continuously from the grid's
    # 2:1 to round, and stays round to the pole.
    just_past = geometry.ground_spread(dy_km, np.array([0.5 - 1e-9]) * dy_km)
    assert just_past[0] == pytest.approx(1.0, abs=1e-6)
    polar = np.array([0.25, 0.1, 0.02])
    assert np.allclose(polar / geometry.ground_spread(dy_km, polar * dy_km), 1.0)
    between = np.linspace(0.49, 0.26, 12)
    shape_on_ground = between / geometry.ground_spread(dy_km, between * dy_km)
    assert np.all(np.diff(shape_on_ground) > 0)
    # Spread noise reads the drawn noise across the window's middle.
    spread_noise = geometry.on_ground(noise, np.array([1.0, 0.5, 0.25, 0.25]))
    assert np.array_equal(spread_noise[0], noise[0])
    assert spread_noise[1, 4] == noise[1, 4]
    assert spread_noise[1, 0] == pytest.approx(noise[1, 2])


def test_a_mid_latitude_child_map_is_untouched(tmp_path, monkeypatch):
    world = _save_world(tmp_path / "world_mid", _polar_fields(40.0))
    bounds = _bounds(40.0, 0.0, 600)
    result = rr.run(str(world), bounds, 4)
    assert result["measurements"]["rivers"]["parent_river_cells"] > 0
    # The polar layout is never consulted: with it switched off the child
    # map is the same arrays.
    monkeypatch.setattr(simulation, "on_ground", lambda noise, spread: noise)
    monkeypatch.setattr(hydrology, "on_ground", lambda noise, spread: noise)
    plain = rr.run(str(world), bounds, 4)
    for name in rr.SAVED_ARRAYS:
        if result.get(name) is not None:
            assert np.array_equal(result[name], plain[name]), name


def test_a_polar_child_map_keeps_its_parents_rivers(polar_world):
    result = rr.run(str(polar_world), _bounds(84.0, 0.0, 350), 2)
    rivers = result["measurements"]["rivers"]
    # Before the detail was laid out on the ground this 2x child map kept
    # 9 of its parent's 14 river cells, 0.21 of them with a refined channel
    # of their own size, at a median catchment of 0.16 of the parent's.
    # Measured since: 13 of 14, 1.0 and 0.66.
    assert rivers["parent_river_cells"] >= 10
    assert rivers["reproduced_share"] >= 0.9
    assert rivers["catchment_matched_share"] >= 0.4
    assert rivers["catchment_ratio_median"] >= 0.5
    # Where the parent's rivers cross the child map's edge, refined rivers
    # of their size run there: the water entering comes in with them.
    assert rivers["edge_crossings"] > 0
    assert rivers["edge_crossings_matched"] >= rivers["edge_crossings"] - 1


def _flat_window(lat, lon, radius_km=350, factor=2):
    bounds = _bounds(lat, lon, radius_km)
    window = geometry._window(bounds, HEIGHT, WIDTH, factor)
    dy_km, dx_km, _lat = geometry._grid_geometry(window, RADIUS_KM, HEIGHT)
    shape = window["shape"]
    ground = np.full(shape, 200.0)
    land = np.ones(shape, dtype=bool)
    water = np.zeros(shape, dtype=bool)
    return window, ground, land, water, dy_km, dx_km


def test_a_road_cut_at_the_date_line_is_routed_whole():
    line = [[166.5 + k, 79.5 + 0.08 * k] for k in range(28)]   # 166.5 E to 166.5 W
    lines = split_longitude(line)
    assert len(lines) == 2
    road = {"id": "road_1", "name": "Ice road", "kind": "road", "category": "roads",
            "endpoints": [], "lines": lines}
    window, ground, land, water, dy_km, dx_km = _flat_window(80.0, 180.0)
    routed = places.refine_roads([road], window, ground, land, water, water, dy_km, dx_km, {})
    assert len(routed) == 1
    path = [places._to_fine(window, lon, lat) for lon, lat in routed[0]["coordinates"]]
    # One path running east across the seam in the child map's frame, with
    # no jump back across the frame where the world's line was cut.
    columns = [col for _row, col in path]
    assert all(b >= a for a, b in zip(columns[:-1], columns[1:]))
    assert routed[0]["from"] == routed[0]["to"] == "line"
    assert routed[0]["coordinates"][0][0] == pytest.approx(166.5, abs=0.6)
    assert routed[0]["coordinates"][-1][0] == pytest.approx(-166.5, abs=0.6)


def test_roads_away_from_the_date_line_are_read_as_before():
    lines = [[[10.0, 40.0], [10.5, 40.2], [11.0, 40.1]], [[12.0, 41.0], [12.5, 41.2]]]
    assert places._joined_at_seam(lines) == lines
    window = geometry._window(_bounds(40.5, 11.0, 300), HEIGHT, WIDTH, 4)
    for line in lines:
        assert places._line_to_fine(window, line) == [
            places._to_fine(window, lon, lat) for lon, lat in line]
    # Joined only where one line ends on the seam where the next begins.
    cut = [[[170.0, 70.0], [180.0, 70.5]], [[-180.0, 70.5], [-170.0, 71.0]]]
    assert places._joined_at_seam(cut) == [[[170.0, 70.0], [180.0, 70.5], [-170.0, 71.0]]]
    apart = [[[170.0, 70.0], [180.0, 70.5]], [[-180.0, 72.0], [-170.0, 71.0]]]
    assert places._joined_at_seam(apart) == apart


def test_a_lake_lets_its_water_out_at_its_outlet(tmp_path):
    """Glacial lakes are common near the poles. The world's flow stops at
    standing water and the lake's water leaves again at its outlet; the
    refinement releases it there too, so the river below keeps its
    catchment (it used to end at the lake, and the river below ran dry)."""
    fields = _polar_fields(78.0)
    rivers = np.argwhere(fields["is_river"] & (fields["drainage_km2"] > 60000))
    receiver = fields["flow_receiver_a"]
    lake_row, lake_col = (int(value) for value in rivers[len(rivers) // 2])
    outlet = divmod(int(receiver[lake_row, lake_col]), WIDTH)
    assert fields["is_river"][outlet] and fields["land"][outlet]
    lake = np.zeros_like(fields["land"])
    lake[lake_row, lake_col] = True
    fields["lake"] = lake
    fields["lake_outlet"] = np.zeros_like(lake)
    fields["lake_outlet"][outlet] = True
    for name in ("flow_receiver_a", "flow_receiver_b"):
        fields[name] = fields[name].copy()
        fields[name][lake_row, lake_col] = -1
    step = math.pi * RADIUS_KM / HEIGHT
    area = step * 2.0 * math.pi * RADIUS_KM / WIDTH * math.cos(math.radians(90.0 - outlet[0] - 0.5))
    released = hydrology.lake_release(fields, *outlet, area)
    assert released == pytest.approx(float(fields["drainage_km2"][outlet]) - area, rel=1e-3)
    # A cell whose water all arrives by its neighbours' receivers releases nothing.
    below = divmod(int(receiver[outlet]), WIDTH)
    assert hydrology.lake_release(fields, *below, area) < 0.05 * fields["drainage_km2"][below]

    world = _save_world(tmp_path / "world_lake", fields)
    lat, lon = 90.0 - (outlet[0] + 0.5), -180.0 + (outlet[1] + 0.5)
    result = rr.run(str(world), _bounds(lat, lon, 250), 2)
    window, factor = result["window"], result["factor"]
    local_row, local_col = outlet[0] - window["row0"], (outlet[1] - window["col0"]) % WIDTH
    block = result["drainage_km2"][local_row * factor:(local_row + 1) * factor,
                                   local_col * factor:(local_col + 1) * factor]
    assert block.max() >= 0.67 * fields["drainage_km2"][outlet]
    centre = (int((local_row + 0.5) * factor), int((local_col + 0.5) * factor))
    assert result["boundary"]["inflow_area"][centre] == pytest.approx(released, rel=0.02)


# ---------------------------------------------------------------------------
# The pole row: the world's water crosses a pole from the first row to the
# same row half way round (world/sphere.py, neighbors8).
# ---------------------------------------------------------------------------

def test_the_worlds_neighbours_cross_the_pole_half_way_round():
    north = set(hydrology.world_neighbours(0, 5, HEIGHT, WIDTH))
    assert {(0, 184), (0, 185), (0, 186), (0, 4), (0, 6), (1, 4), (1, 5), (1, 6)} == north
    south = set(hydrology.world_neighbours(HEIGHT - 1, 359, HEIGHT, WIDTH))
    assert {(HEIGHT - 1, 178), (HEIGHT - 1, 179), (HEIGHT - 1, 180)} <= south
    assert set(hydrology.world_neighbours(90, 0, HEIGHT, WIDTH)) == {
        (89, 359), (89, 0), (89, 1), (90, 359), (90, 1), (91, 359), (91, 0), (91, 1)}
    assert hydrology.crosses_pole(5, 185, WIDTH, HEIGHT)
    assert hydrology.crosses_pole((HEIGHT - 1) * WIDTH + 2, (HEIGHT - 1) * WIDTH + 181, WIDTH, HEIGHT)
    # Along the row, or off it, is not over the pole; the seam is not either.
    assert not hydrology.crosses_pole(5, 6, WIDTH, HEIGHT)
    assert not hydrology.crosses_pole(0, 359, WIDTH, HEIGHT)
    assert not hydrology.crosses_pole(WIDTH + 5, WIDTH + 185, WIDTH, HEIGHT)


def _over_the_pole():
    """A polar cap whose river runs north along 0 E, over the pole, and down
    180 E: the channel receivers a generated world's routing gives it."""
    fields = _polar_fields(84.0)
    land = np.zeros((HEIGHT, WIDTH), bool)
    land[:12] = True
    receiver = np.full((HEIGHT, WIDTH), -1, np.int64)
    rows, cols = np.indices((HEIGHT, WIDTH))
    receiver[:12] = (rows[:12] - 1) * WIDTH + cols[:12]          # north, up the meridian
    receiver[0] = (cols[0] + WIDTH // 2) % WIDTH                # over the pole
    far = (cols < 90) | (cols >= 270)               # the far side, round 180 E
    receiver[:12][far[:12]] = ((rows[:12] + 1) * WIDTH + cols[:12])[far[:12]]   # south, down the far side
    receiver[11][far[11]] = -1
    drainage = np.zeros((HEIGHT, WIDTH))
    step = math.pi * RADIUS_KM / HEIGHT
    area = step * 2 * math.pi * RADIUS_KM / WIDTH * np.cos(np.deg2rad(90.0 - (rows + 0.5)))
    order = sorted(((r, c) for r in range(12) for c in range(WIDTH)),
                   key=lambda rc: (1, rc[0]) if far[rc] else (0, -rc[0]))   # upstream first
    for r, c in order:
        drainage[r, c] += area[r, c]
        t = int(receiver[r, c])
        if t >= 0:
            drainage[divmod(t, WIDTH)] += drainage[r, c]
    elevation = np.where(land, 600.0 + 40.0 * rows - 30.0 * far, -3000.0)
    fields.update(elevation=elevation.astype(np.float32), land=land, channel_receiver=receiver.astype(np.int32),
                  drainage_km2=drainage.astype(np.float32), is_river=land & (drainage > 3 * step * step),
                  discharge_mean_m3s=(drainage * 0.01).astype(np.float32))
    return fields


def test_water_over_the_pole_leaves_at_the_pole_edge_and_comes_back_where_it_lands():
    fields = _over_the_pole()
    width = WIDTH
    near = geometry._window(_bounds(86.0, 0.5, 300), HEIGHT, WIDTH, 2)
    assert near["row0"] == 0
    coarse_land = geometry._take(fields, "land", near, bool)
    cell = (2 * math.pi * RADIUS_KM / WIDTH) * np.cos(np.deg2rad(90 - (near["rows"] + 0.5))) * math.pi * RADIUS_KM / HEIGHT
    boundary = hydrology.parent_boundary(fields, near, coarse_land, cell)
    exits = boundary["exits"]
    # Every land cell of the first row hands its water over the pole: an exit
    # on the pole edge above it, and none on the rims beside it.
    columns = np.flatnonzero(exits[0])
    assert len(columns) == near["col1"] - near["col0"]
    assert not exits[1:, 0].any() and not exits[1:, -1].any()
    # No corridor is laid across the map to the cell half way round the world.
    for (ay, ax), (by, bx), _weight in boundary["segments"]:
        assert min(ay, by) >= 0.0 and abs(ax - bx) <= 2.0 * near["factor"]
    # On the far side, the water comes back in with its whole catchment.
    far = geometry._window(_bounds(86.0, 180.5, 300), HEIGHT, WIDTH, 2)
    coarse_land = geometry._take(fields, "land", far, bool)
    boundary = hydrology.parent_boundary(fields, far, coarse_land, cell)
    factor = far["factor"]
    for local_col, global_col in enumerate(far["cols"]):
        source = (int(global_col) + width // 2) % width
        block = boundary["inflow_area"][:factor, local_col * factor:(local_col + 1) * factor]
        assert block.sum() == pytest.approx(float(fields["drainage_km2"][0, source]), rel=1e-6)


def test_a_lake_outlet_on_the_pole_row_counts_what_crosses_to_it():
    fields = _over_the_pole()
    # A far-side cell of the first row (3 = 178.5 W) gets its water from 2.5 E,
    # over the pole, and from nowhere else: as a lake outlet it releases only
    # what that cell does not bring, which is nothing.
    own = math.pi * RADIUS_KM / HEIGHT * 2 * math.pi * RADIUS_KM / WIDTH * math.cos(math.radians(89.5))
    assert fields["drainage_km2"][0, 3] > 100.0 * own
    assert hydrology.lake_release(fields, 0, 3, own) == pytest.approx(0.0, abs=1e-3 * own)


def test_the_cells_round_a_pole_hold_their_parents_area():
    for factor in (2, 4, 8):
        window = geometry._window(_bounds(88.0, 0.0, 200), HEIGHT, WIDTH, factor)
        dy_km, dx_km, lat = geometry._grid_geometry(window, RADIUS_KM, HEIGHT)
        fine = geometry.fine_cell_area_km2(window, dy_km, dx_km, lat)
        parent = math.pi * RADIUS_KM / HEIGHT * 2 * math.pi * RADIUS_KM / WIDTH * np.cos(
            np.deg2rad(90.0 - (np.arange(window["row0"], window["row1"]) + 0.5)))
        blocks = fine.reshape(-1, factor).sum(axis=1) * factor
        assert np.allclose(blocks, parent, rtol=2e-3)
        # Away from the pole the area is the slope geometry's own, to the bit.
        held = dx_km > dy_km * 0.02
        assert np.array_equal(fine[held], dy_km * dx_km[held])
