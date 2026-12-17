"""Continent maps on screen (docs/continent-maps.md, C7-lite and C10): the
continent's field source over its tiles, the browser's LAEA against the
server's, and the views, coasts, readings and overlays drawn from them."""

import io
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import continent_generation as gen
from world import continent_views as cv
from world import continents as cn
from world.field_source import ContinentFieldSource, WorldFieldSource
from world.frames import LAEAFrame

from test_continent_generation import RADIUS, _hashes, _saved_world, small_tiles  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# LAEA: the browser projects overlays as the server frames the continent
# ---------------------------------------------------------------------------

CENTRES = ((50.2, -79.8), (-39.9, -141.5), (89.5, 12.0), (-88.8, 170.0), (0.0, 179.9))


def _points():
    rng = np.random.default_rng(11)
    out = []
    for lat0, lon0 in CENTRES:
        # Up to ~60 degrees away: farther than any continent frame reaches.
        lat = np.clip(lat0 + rng.uniform(-50, 50, 40), -89.9, 89.9)
        lon = lon0 + rng.uniform(-60, 60, 40)
        out.append({"lat0": lat0, "lon0": lon0, "lat": lat.tolist(), "lon": lon.tolist()})
    return out


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_laea_in_the_browser_agrees_with_the_frame_and_round_trips():
    cases = _points()
    script = """
      const laea = require(process.argv[1]);
      const cases = JSON.parse(process.argv[2]);
      const radius = Number(process.argv[3]);
      const out = cases.map(c => c.lat.map((lat, i) => {
        const p = laea.forward(lat, c.lon[i], c.lat0, c.lon0, radius);
        const back = laea.inverse(p.x, p.y, c.lat0, c.lon0, radius);
        return [p.x, p.y, back.lat, back.lon];
      }));
      process.stdout.write(JSON.stringify(out));
    """
    result = subprocess.run(
        ["node", "-e", script, str(ROOT / "web" / "map-projection-laea.js"),
         json.dumps(cases), str(RADIUS)],
        check=True, capture_output=True, text=True)
    browser = json.loads(result.stdout)
    for case, rows in zip(cases, browser):
        frame = LAEAFrame(case["lat0"], case["lon0"], 10.0, 100, 100, RADIUS)
        x, y = frame.forward_km(np.array(case["lat"]), np.array(case["lon"]))
        rows = np.array(rows)
        # The same plane point to a millimetre.
        assert np.abs(rows[:, 0] - x).max() < 1e-6
        assert np.abs(rows[:, 1] - y).max() < 1e-6
        # And back to the same place on the sphere.
        lat, lon = frame.inverse_km(rows[:, 0], rows[:, 1])
        assert np.abs(rows[:, 2] - lat).max() < 1e-9
        assert np.abs(rows[:, 2] - np.array(case["lat"])).max() < 1e-9
        turn = (rows[:, 3] - np.array(case["lon"]) + 180.0) % 360.0 - 180.0
        assert np.abs(turn).max() < 1e-9
        turn = (rows[:, 3] - lon + 180.0) % 360.0 - 180.0
        assert np.abs(turn).max() < 1e-9


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_frame_fractions_in_the_browser_are_the_frames_own():
    frame = LAEAFrame(-39.9, -141.5, 13.3, 522, 559, RADIUS, x_min_km=-3500.0, y_max_km=3700.0)
    description = {"lat0": frame.lat0, "lon0": frame.lon0, "radius_km": frame.radius_km,
                   "cell_km": frame.cell_km, "width": frame.w, "height": frame.h,
                   "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km}
    lat = np.linspace(-60, -20, 9)
    lon = np.linspace(-170, -110, 9)
    script = """
      const laea = require(process.argv[1]);
      const frame = JSON.parse(process.argv[2]);
      const points = JSON.parse(process.argv[3]);
      process.stdout.write(JSON.stringify(points.map(([lat, lon]) => {
        const f = laea.toFraction(frame, lat, lon);
        const back = laea.fromFraction(frame, f.fx, f.fy);
        return [f.fx, f.fy, back.lat, back.lon];
      })));
    """
    result = subprocess.run(
        ["node", "-e", script, str(ROOT / "web" / "map-projection-laea.js"),
         json.dumps(description), json.dumps(list(zip(lat.tolist(), lon.tolist())))],
        check=True, capture_output=True, text=True)
    rows = np.array(json.loads(result.stdout))
    fx, fy = frame.fractions(lat, lon)
    assert np.abs(rows[:, 0] - fx).max() < 1e-12
    assert np.abs(rows[:, 1] - fy).max() < 1e-12
    assert np.abs(rows[:, 2] - lat).max() < 1e-9
    assert np.abs(rows[:, 3] - lon).max() < 1e-9


# ---------------------------------------------------------------------------
# The continent's field source and its views
# ---------------------------------------------------------------------------

@pytest.fixture
def generated(tmp_path, small_tiles):  # noqa: F811
    world = _saved_world(tmp_path)
    source = ContinentFieldSource(WorldFieldSource(str(world)), 1)
    # Nothing is on offer before the continent is generated.
    assert source.available() == frozenset()
    gen.generate(str(world), 1, workers=1)
    cv._ARRAYS.clear()
    cv._TILES.clear()
    yield world
    cv._ARRAYS.clear()
    cv._TILES.clear()


def test_relief_stays_readable_while_the_continent_awaits_an_update(generated):
    world = str(generated)
    path = Path(cn.record_path(world, 1))
    record = json.loads(path.read_text())
    expected = cv.render_tile(world, 1, "relief", 0, 0, 0)
    record["world"]["generation_digest"] = "previous-generation"
    path.write_text(json.dumps(record))
    assert cn.continent_record(world, 1)["status"] == "out_of_date"
    assert cv.render_tile(world, 1, "relief", 0, 0, 0) == expected


def test_continent_field_source_reads_the_tiles_and_resamples_the_world_between(generated):
    world = generated
    source = ContinentFieldSource(WorldFieldSource(str(world)), 1)
    assert {"elevation", "land", "temp_annual", "lithology_id"} <= source.available()
    cf = cn.frame_continent(str(world), 1)
    fields = source.fields(["elevation", "land", "plate_id"])
    assert fields.frame.same_grid(cf.frame)
    elevation = np.asarray(fields["elevation"])
    # Every cell a tile stores is that tile's own value.
    covered = np.zeros(cf.frame.shape, dtype=bool)
    for tile in cf.tiles:
        arrays = gen.read_tile(gen.tile_path(str(world), 1, tile["id"]), ["elevation"])
        r0, r1, c0, c1, _factor = (int(v) for v in arrays["window"])
        rr0, cc0, rr1, cc1 = max(r0, 0), max(c0, 0), min(r1, cf.frame.h), min(c1, cf.frame.w)
        owned = arrays["owned"][rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]
        here = elevation[rr0:rr1, cc0:cc1]
        # The heights the views read are the carved ones the water pass keeps.
        carved = gen.read_tile(gen.water_path(str(world), 1, tile["id"]), ["elevation"])
        stored = carved["elevation"][rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]
        assert np.array_equal(here[owned], stored[owned])
        covered[rr0:rr1, cc0:cc1] |= owned
    # Elsewhere, the world's own value smoothly resampled: the open sea of
    # this world is 2,500 m deep everywhere.
    assert (~covered).any()
    sea = ~covered & ~np.asarray(fields["land"])
    assert sea.any() and np.allclose(elevation[sea], -2500.0, atol=1e-3)
    assert np.issubdtype(np.asarray(fields["plate_id"]).dtype, np.integer)
    # A window is the same cells.
    window = source.fields(["elevation"], window=(slice(10, 40), slice(5, 25)))
    assert np.array_equal(window["elevation"], elevation[10:40, 5:25])
    assert window.frame.shape == (30, 20)


def test_views_draw_tiles_coasts_readings_and_overlays_and_leave_the_world_alone(generated):
    world = generated
    before = _hashes(world)
    info = cv.describe(str(world), 1)
    assert info["name"] == "Ostmark" and info["status"] == "generated"
    # Its own views, then every catalogue view the world can draw (C7).
    assert set(cv.VIEWS) <= {view["id"] for view in info["views"]}
    assert info["catalog_views"]["tectonics"] == {"view": "plates", "season": None}
    # The surface and life the tiles keep since C5 are on offer; views
    # whose inputs they do not keep are not.
    assert info["catalog_views"]["natural_colour"] == {"view": "natural_colour", "season": None}
    assert info["catalog_views"]["biomes"] == {"view": "biomes", "season": None}
    assert "species_ranges" not in info["catalog_views"]
    frame = info["frame"]
    # Level 0 holds the whole frame in one tile; the deepest shows a fine
    # cell at no more than MAX_PIXELS_PER_CELL pixels.
    assert max(frame["width"], frame["height"]) * info["base_pixels_per_cell"] == pytest.approx(cv.TILE_SIZE)
    deepest = info["base_pixels_per_cell"] * 2 ** info["max_level"]
    assert cv.MAX_PIXELS_PER_CELL <= deepest < 2 * cv.MAX_PIXELS_PER_CELL
    pictures = {}
    for view in cv.VIEWS:
        body = cv.render_tile(str(world), 1, view, 0, 0, 0)
        image = Image.open(io.BytesIO(body))
        assert image.size == (cv.TILE_SIZE, cv.TILE_SIZE) and image.mode == "RGBA"
        pictures[view] = np.asarray(image)
    # Each view is its own picture.
    assert not np.array_equal(pictures["relief"], pictures["temperature"])
    assert not np.array_equal(pictures["bedrock"], pictures["rock_types"])
    winter = np.asarray(Image.open(io.BytesIO(
        cv.render_tile(str(world), 1, "temperature", 0, 0, 0, season="midwinter"))))
    assert not np.array_equal(winter, pictures["temperature"])
    with pytest.raises(ValueError):
        cv.render_tile(str(world), 1, "species_ranges", 0, 0, 0)
    with pytest.raises(ValueError):
        cv.render_tile(str(world), 1, "relief", 0, 0, 0, season="midwinter")
    with pytest.raises(ValueError):
        cv.render_tile(str(world), 1, "relief", info["max_level"] + info["screen_levels"] + 1,
                       0, 0)
    # A deep tile is drawn as finely, from the same fields.
    window = cv.tile_window(frame["width"], frame["height"], info["max_level"], 0, 0)
    deep = Image.open(io.BytesIO(cv.render_tile(
        str(world), 1, "koppen", info["max_level"], window["columns"] // 2, window["rows"] // 2)))
    assert deep.size == (cv.TILE_SIZE, cv.TILE_SIZE)
    # The coast is vector paths in tile pixels.
    coast = json.loads(cv.render_geography(str(world), 1, 0, 0, 0))
    assert coast["paths"] and all(path["d"].startswith("M") for path in coast["paths"])
    # A reading of the fine cell at the frame's centre, on the continent.
    cell = cv.read_cell(str(world), 1, 0.5, 0.5)
    assert cell["land"] is True and cell["koppen"]["code"]
    assert {"elevation_m", "temperature_c", "precipitation_mm", "rock", "bedrock"} <= set(cell)
    assert {"row", "col", "elevation_m"} <= set(cell["world_cell"])
    assert 24 <= cell["world_cell"]["row"] < 44
    with pytest.raises(ValueError):
        cv.read_cell(str(world), 1, 1.5, 0.5)
    lines = cv.overlays(str(world), 1)
    assert set(lines) == {"number", "rivers", "borders", "settled"}
    # The continent's own borders, routes (C6) and rivers stand in for the
    # world's; its great rivers are drawn seen whole, the rest as it zooms.
    assert lines["borders"] == []
    assert lines["rivers"] == []
    assert set(lines["settled"]) == {"borders", "routes", "crossings", "rivers"}
    own = lines["settled"]["rivers"]
    assert own and all(river["zoom"] in cv.OWN_RIVER_ZOOMS for river in own)
    assert any(river["zoom"] == 1 for river in own)
    assert all(0.62 <= river["weight"] <= 2.8 and len(river["points"]) >= 2 for river in own)
    # Viewing writes nothing of the world's.
    assert _hashes(world) == before


def test_class_edges_are_smooth_when_zoomed_and_keep_each_cells_centre():
    field = np.zeros((6, 6), dtype=np.int16)
    field[2:4, 2:4] = 5
    rows = np.linspace(-0.5, 5.5, 97)
    smooth = cv.sample_classes(field, rows, rows, 16.0)
    blocky = cv.sample_classes(field, rows, rows, 1.0)
    # Centres keep their class.
    centres = np.searchsorted(rows, np.arange(6))
    assert np.array_equal(smooth[np.ix_(centres, centres)], field)
    # Zoomed in, the square patch is drawn with rounded corners.
    assert (smooth == 5).sum() < (blocky == 5).sum()


def test_a_continents_own_streams_are_eased_not_drawn_as_stairs_of_cells():
    # Two reaches through fine cell centres: a stream crossing the cells at
    # a slant (east, east, north-east...) and the river it joins. Eased,
    # the stair's steps are gone, every end stays put (the confluence the
    # two share), and no point leaves its cell.
    cols = np.arange(12, dtype=float)
    stair = np.column_stack((cols, np.floor(cols / 3.0)))
    trunk = np.column_stack((np.full(5, 11.0), 3.0 + np.arange(5)))
    points = np.vstack((stair, trunk))
    eased = cv._eased(points, [0, 12], [12, 5])
    assert np.array_equal(eased[[0, 11, 12, 16]], points[[0, 11, 12, 16]])
    assert np.abs(eased - points).max() < 0.5
    # The stair's rows rose in jumps of a cell; eased, they rise evenly.
    rise = np.diff(eased[2:10, 1])
    assert rise.max() - rise.min() < 0.3 * (np.diff(stair[2:10, 1]).max())
    assert np.allclose(eased[13:16, 0], 11.0)


def test_the_viewers_trace_lakes_from_their_water_s_level_not_cell_by_cell():
    # Sampled as a class, a lake was its cells: its shore ran along their
    # edges, a staircase. Traced from the level its water stands at
    # (continent_views.lake_sign), the shore leaves the cell edges, a lake is
    # drawn about as large as its cells, and every cell keeps its side at
    # its centre.
    from world.continent_views import lake_sign, sample, sample_classes
    n = 40
    rows, cols = np.indices((n, n))
    # A lake stepping two cells along for each cell across, and a one-cell pool.
    lake = (rows > 8) & (rows < 30) & (cols > 6) & (2 * (cols - 6) < 3 * (rows - 6) + 20)
    lake[34, 34] = True
    ids = np.where(lake, 0, -1)
    ids[34, 34] = 1
    z = np.where(lake, 100.0, 104.0 + 0.1 * (rows + cols))
    depth = np.where(lake, 3.0, 0.0)
    sign = lake_sign(z, lake, depth, ids)
    assert np.all((sign > 0) == lake)
    px = 8.0
    at = (np.arange(int(n * px)) + 0.5) / px - 0.5
    traced = sample(sign, at, at) > 0.0
    blocks = sample_classes(lake.astype(np.int8), at, at, px).astype(bool)

    def on_cell_edges(mask):
        across = mask[:, 1:] != mask[:, :-1]
        edge = np.floor(at[1:] + 0.5) != np.floor(at[:-1] + 0.5)
        return across[:, edge].sum() / max(across.sum(), 1)

    assert on_cell_edges(traced) < 0.6 * on_cell_edges(blocks)
    # About as large as their cells: the big lake and the one-cell pool.
    big = traced[:int(32 * px), :int(32 * px)].sum() / px ** 2
    pool = traced[int(32 * px):, int(32 * px):].sum() / px ** 2
    assert 0.75 * lake[:32, :32].sum() <= big <= 1.25 * lake[:32, :32].sum()
    assert 0.6 <= pool <= 1.3
    # No lake, no water.
    assert np.all(lake_sign(z, np.zeros_like(lake)) < 0)


# ---------------------------------------------------------------------------
# The World map's Shallows choice on continent and region maps
# ---------------------------------------------------------------------------

def _island_signed(halo):
    size = cv.TILE_SIZE + 2 * halo
    gy, gx = np.mgrid[0:size, 0:size] - (size - 1) / 2.0
    return (150.0 - np.hypot(gx, gy)).astype(np.float32)


def test_ripple_lines_follow_a_continent_coast_and_the_coast_is_unchanged():
    """Ripple lines: water lines offshore, each fainter, in tile pixels;
    the coastline is the one a plain look traces, and other looks draw no
    lines at all."""
    plain_halo = cv.shore_halo("glow", "natural")
    assert plain_halo == cv.COAST_HALO
    plain = cv.shore_paths(_island_signed(plain_halo), plain_halo, "glow", "natural")
    assert plain and all(path["kind"] == "coastline" for path in plain)
    halo = cv.shore_halo("ripples", "natural")
    assert halo > cv.COAST_HALO
    paths = cv.shore_paths(_island_signed(halo), halo, "ripples", "natural")
    coast = [path for path in paths if path["kind"] == "coastline"]
    assert [path["d"] for path in coast] == [path["d"] for path in plain]
    ripples = [path for path in paths if path["kind"] == "ripples"]
    opacities = sorted({path["opacity"] for path in ripples}, reverse=True)
    assert len(opacities) == 4 and all(a > b for a, b in zip(opacities, opacities[1:]))
    first = [path for path in ripples if path["opacity"] == opacities[0]][0]
    points = np.array([[float(v) for v in token[1:].split(",")] for token in first["d"].split()])
    radius = np.hypot(points[:, 0] - cv.TILE_SIZE / 2, points[:, 1] - cv.TILE_SIZE / 2)
    assert abs(float(np.median(radius)) - (150.0 + 4.5)) < 1.0
    # The Satellite look draws water as water: no lines.
    assert cv.shore_halo("ripples", "satellite") == cv.COAST_HALO


def test_continent_relief_paints_its_sea_in_the_shallows_choice():
    z = np.linspace(-5000.0, -10.0, 64, dtype=np.float32).reshape(8, 8)
    land = np.zeros(z.shape, dtype=bool)
    shade = np.full(z.shape, 0.6, dtype=np.float32)
    glow = cv.colour("relief", {"elevation": z}, land, shade, style="natural")
    flat = cv.colour("relief", {"elevation": z}, land, shade, style="natural", shallows="flat")
    soft = cv.colour("relief", {"elevation": z}, land, shade, style="natural", shallows="soft")
    assert np.ptp(flat.reshape(-1, 3), axis=0).max() < 1e-6
    assert np.ptp(glow.reshape(-1, 3), axis=0).max() > 40
    # Soft shallows: the shallow sea no paler than the sea at 2,000 m.
    assert soft[-1, -1].sum() < glow[-1, -1].sum()
    # A softened sea floor colours the water where the caller gives one.
    floor = np.full(z.shape, -3000.0, dtype=np.float32)
    even = cv.colour("relief", {"elevation": z, "_sea_floor": floor}, land, shade, style="natural")
    assert np.ptp(even.reshape(-1, 3), axis=0).max() < 1e-6


def test_the_relief_key_paints_its_sea_as_the_shallows_choice_does():
    """The World map's relief key (and a continent's or region's) colours
    its sea as the sheet does: with the shelf glow from the palest shallows,
    with Soft shallows no paler than 2,000 m, and a flat sea in one colour."""
    from world.map_catalog import relief_scale_for
    elevation = np.linspace(-6000.0, 3000.0, 400).reshape(20, 20)
    land = elevation > 0

    def sea(shallows):
        scale = relief_scale_for(elevation, land, "natural", shallows)
        return [stop.split()[0] for stop in scale["gradient"]
                if float(stop.split()[1].rstrip("%")) < 66.0]

    glow, soft, flat = sea("glow"), sea("soft"), sea("flat")
    assert len(set(glow)) > len(set(soft)) > 1
    assert len(set(flat)) == 1
    assert glow == sea("glow") and relief_scale_for(elevation, land, "natural")["gradient"] \
        == relief_scale_for(elevation, land, "natural", "glow")["gradient"]


def test_a_close_tile_and_its_coast_share_one_relief_and_draw_the_same(generated, monkeypatch):
    """GPU1 (6 Dec 2026): the coast request worked the picture's close-up
    relief out again. Shared on the coast's wider grid, the picture must be
    the same to the bit, at the frame's edges as in its middle."""
    world = str(generated)
    # The drawn-tile disk cache (FK-5, world/tile_disk.py) would hand the
    # second draw back without working anything out; this asks about the
    # relief a draw shares, so every draw here is drawn.
    from world import tile_disk
    monkeypatch.setattr(tile_disk, "load", lambda key: None)
    monkeypatch.setattr(tile_disk, "store", lambda key, body: None)
    info = cv.describe(world, 1)
    frame = info["frame"]
    calls = []
    real = cv.refined_relief
    monkeypatch.setattr(cv, "refined_relief",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    checked = 0
    for level in range(info["max_level"] + info["screen_levels"] + 1):
        window = cv.tile_window(frame["width"], frame["height"], level, 0, 0)
        if window["scale"] < cv.REFINE_FROM:
            continue
        cols, rows = window["columns"], window["rows"]
        for x, y in {(0, 0), (cols - 1, rows - 1), (cols // 2, rows // 2)}:
            for view in ("relief", "temperature"):
                monkeypatch.setattr(cv, "SHARE_RELIEF", False)
                cv._TILES.clear()
                cv._REFINED.clear()
                alone = cv.render_tile(world, 1, view, level, x, y)
                coast_alone = cv.render_geography(world, 1, level, x, y)
                monkeypatch.setattr(cv, "SHARE_RELIEF", True)
                cv._TILES.clear()
                cv._REFINED.clear()
                calls.clear()
                assert cv.render_tile(world, 1, view, level, x, y) == alone
                assert cv.render_geography(world, 1, level, x, y) == coast_alone
                assert len(calls) == 1
                checked += 1
    assert checked >= 6
    cv._REFINED.clear()
