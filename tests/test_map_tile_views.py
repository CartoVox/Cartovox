"""The political, culture, ice, storm and planet-flow views as viewport tiles
(world/map_tile_views.py): sharp at every zoom, drawn from saved cells,
and nothing saved with the world changes."""
import hashlib
import json

import numpy as np
from PIL import Image
import pytest

from world import map_tile_views, map_tiles


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "world_views"
    root.mkdir()
    yy, xx = np.mgrid[:48, :96]
    elevation = (1000 * np.sin(xx * 2 * np.pi / 96) + 400 * np.cos(yy * np.pi / 48)).astype(np.float32)
    land = elevation > 0
    # Two realms split on a slanted line, and some land no realm holds.
    realm = np.where(land, np.where(xx + yy // 2 < 30, 0, 1), -1).astype(np.int16)
    realm[land & (xx > 40)] = -1
    season = {}
    for name in ("midwinter", "spring", "midsummer", "autumn"):
        sy, sx = np.mgrid[:24, :48]
        season[f"season_{name}_pressure"] = (8 * np.sin(sy / 4.0)).astype(np.float16)
        season[f"season_{name}_wind_u"] = (5 * np.cos(sy / 4.0)).astype(np.float16)
        season[f"season_{name}_wind_v"] = np.full((24, 48), 1.0, dtype=np.float16)
    np.savez_compressed(
        root / "world_data.npz", elevation=elevation, land=land,
        lake=np.zeros_like(land), salt_pan=np.zeros_like(land), is_river=np.zeros_like(land),
        biome_id=np.where(land, 12, 0), canopy=np.zeros_like(elevation), realm=realm,
        drainage_km2=np.ones_like(elevation),
        precip_annual=(600 + 500 * np.sin(yy * np.pi / 48)).astype(np.float32),
        current_u=np.where(land, 0.0, 0.3).astype(np.float32),
        current_v=np.zeros_like(elevation), sst_anomaly=np.zeros_like(elevation), **season)
    (root / "world_config.json").write_text(json.dumps({"width": 96, "height": 48,
                                                        "lake_display_profile": "scientific"}))
    (root / "world_summary.json").write_text("{}")
    (root / "hydrology_graph.json").write_text(json.dumps({"river_reaches": []}))
    return root


def _saved(world):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in world.iterdir() if path.is_file()}


@pytest.mark.parametrize("projection", ["equirectangular", "equal-earth"])
def test_settlement_fit_tiles_keep_the_same_places_routes_and_saved_fields(tmp_path, projection):
    from tests.professionalization_world import build_professionalization_world
    from world.presentation import forward_fraction

    world = build_professionalization_world(tmp_path)
    saved = _saved(world)
    assert map_tiles.capability("w", str(world), "civilization")
    summary = json.loads((world / "world_summary.json").read_text())
    west = summary["cradles"][0]
    fx, fy = forward_fraction(projection, west["lon"], west["lat"])
    column = int(fx * 2)
    path = map_tiles.render_tile(str(world), "civilization", 0, column, 0,
                                 geography=True, projection=projection)
    ink = json.loads(path.read_text())
    marks = [row for row in ink["places"] if row["name"] == "Westhaven"]
    assert len(marks) == 1 and marks[0]["mark"] == "capital"
    assert abs(marks[0]["x"] - (fx * 1024 - column * 512)) < .001
    assert abs(marks[0]["y"] - fy * 512) < .001
    assert any(row["kind"] == "roads" for row in ink["paths"])
    assert _saved(world) == saved
    # Editing transport invalidates Settlement without expiring the physical map.
    relief = map_tiles.revision(str(world), "relief")
    stamp = map_tiles.revision(str(world), "civilization")
    (world / "walls.json").write_text('{"schema_version":1,"walls":[]}')
    assert map_tiles.revision(str(world), "civilization") != stamp
    assert map_tiles.revision(str(world), "relief") == relief


def test_deep_settlement_tile_draws_only_its_share_of_a_long_wall():
    from world.route_kinds import wall_ticks

    window = (0, 0, 512, 512)
    # Same wall, extended by complete repetitions of its 3.9 px teeth.
    short = wall_ticks([(-39, 87), (550, 87)], "great_wall", 1.5, window=window)
    long = wall_ticks([(-39_000_000, 87), (39_000_000, 87)], "great_wall", 1.5, window=window)
    assert 100 < len(short) == len(long) < 150
    np.testing.assert_allclose(short, long, atol=1e-7)


def test_realm_and_wind_tiles_are_drawn_and_nothing_saved_changes(world):
    before = _saved(world)
    for view in ("realms", "wind_midwinter", "currents"):
        capability = map_tiles.capability("w", str(world), view)
        assert capability and not capability["terrain"], view
        path = map_tiles.render_tile(str(world), view, 4, 9, 6,
                                     expected_revision=capability["revision"])
        with Image.open(path) as image:
            assert image.size == (512 + 2 * map_tiles.BLEED,) * 2
    assert map_tiles.capability("w", str(world), "relief")["terrain"]
    assert _saved(world) == before


def test_a_view_the_world_cannot_draw_has_no_tiles(world):
    # No provinces were saved: the States map has nothing to draw.
    assert map_tiles.capability("w", str(world), "states") is None


def test_wind_tiles_carry_arrows_on_one_lattice_across_a_seam(world):
    def arrows(x):
        body = json.loads(map_tiles.render_tile(str(world), "wind_spring", 5, x, 10,
                                                geography=True).read_text())
        starts = set()
        for path in body["paths"]:
            if path["kind"] != "winds":
                continue
            first = path["d"].split()[0][1:].split(",")
            # In the level's own pixels, so neighbours compare.
            starts.add((round(float(first[0]) + 512 * x, 1), round(float(first[1]), 1)))
        return starts
    left, right = arrows(20), arrows(21)
    assert left and right
    # The arrows either side of the seam start on the same seeds.
    shared = {point for point in left if 512 * 21 - 60 < point[0] < 512 * 21 + 60}
    assert shared and shared <= right


def test_a_projected_flow_tile_draws_the_sheets_streamlines(world):
    # A projected World map showed the flow's field with nothing flowing on
    # it; it now draws the published sheet's own streamlines, projected.
    from world.presentation import PROJECTIONS
    projection = next(key for key in PROJECTIONS if key != "equirectangular")
    for view, kind in (("currents", "currents"), ("wind_spring", "winds")):
        body = json.loads(map_tiles.render_tile(str(world), view, 0, 0, 0, geography=True,
                                                projection=projection).read_text())
        lines = [path for path in body["paths"] if path["kind"] == kind]
        assert lines, view
        # Long lines, each ending in a head: not the arrow lattice.
        assert max(len(path["d"].split(" M")[0].split()) for path in lines) > 20, view


@pytest.mark.parametrize("view", ["currents", "wind_midsummer"])
def test_projected_neighbours_identify_the_same_streamlines(world, view):
    def lines(x):
        path = map_tiles.render_tile(str(world), view, 1, x, 0,
                                    geography=True, projection="equal-earth")
        return {row["flow_id"]: row for row in json.loads(path.read_text())["paths"]
                if row["kind"] in {"winds", "currents"}}

    left, right = lines(2), lines(3)
    shared = left.keys() & right.keys()
    assert shared
    for identity in shared:
        a, b = left[identity], right[identity]
        assert (a["width"], a["opacity"], a["colour"]) == (b["width"], b["opacity"], b["colour"])
        local_a = np.array([token[1:].split(",") for token in a["d"].split()], dtype=float)
        local_b = np.array([token[1:].split(",") for token in b["d"].split()], dtype=float)
        np.testing.assert_allclose(local_a - local_b, np.repeat([[512, 0]], len(local_a), axis=0),
                                   atol=.011, rtol=0)


def test_a_flow_views_tiles_drawn_side_by_side_trace_its_streamlines_once(world, monkeypatch):
    # Round 3: the World map asks for a view's tiles at once, and each
    # traced the same streamlines; the first view of the currents took 4 s.
    import threading
    from concurrent.futures import ThreadPoolExecutor
    traced = []
    real = map_tile_views._projected_lines

    def counted(*args):
        traced.append(threading.get_ident())
        return real(*args)
    monkeypatch.setattr(map_tile_views, "_projected_lines", counted)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: map_tiles.render_tile(str(world), "currents", 1, x, 0, geography=True,
                                                      projection="equal-earth"), range(4)))
    assert len(traced) == 1


def test_winds_at_fit_rule_fewer_isobars_than_zoomed_in():
    from world.sheet_style import ISOBAR_FINE_FROM_PX, ISOBAR_FINE_STEP_HPA, ISOBAR_STEP_HPA
    from world.map_tiles import TILE_PX_PER_SCREEN_PX
    assert ISOBAR_STEP_HPA == 2 * ISOBAR_FINE_STEP_HPA
    # A fit World map is a screen or so across; the fine step waits for zoom.
    assert ISOBAR_FINE_FROM_PX > 2560 and ISOBAR_FINE_FROM_PX * TILE_PX_PER_SCREEN_PX < 2 ** 13


def test_the_point_reader_reads_what_sample_points_reads():
    rng = np.random.default_rng(3)
    field = rng.random((40, 80)).astype(np.float32)
    flags = rng.random((40, 80)) > 0.5
    sx = rng.uniform(-3, 85, (30, 30))
    sy = rng.uniform(-2, 42, (30, 30))
    points = map_tiles._PointReader(sx, sy)
    original = map_tiles._sample_points(field, sx, sy)
    assert np.array_equal(points(field), original)
    assert np.array_equal(points(field, bounded=True), map_tiles._within_cells(original, field, sx, sy))
    assert np.array_equal(points(flags, nearest=True),
                          map_tiles._sample_points(flags, sx, sy, nearest=True))
    # A second field of the same shape reuses the plan.
    assert np.array_equal(points(field * 2), map_tiles._sample_points(field * 2, sx, sy))


def test_held_heights_do_not_jump_at_a_cell_centre():
    # Heights round a Gulf of Uraba cell (CZ3): read bicubic, the tall cell
    # west of it rings the value below every cell round the pixel, so the
    # four cells' bound clipped it on one side of the row of centres only:
    # a 6 m step, a 1 px line in the zoomed relief.
    from world.coastline import sample_cubic
    field = np.full((6, 6), 120.0, np.float32)
    field[1:4, 1:5] = [[202.0, 21.0, 54.4, 73.5],
                       [349.8, 65.0, 146.0, 86.4],
                       [168.7, 97.0, 380.2, 366.2]]
    sy = np.linspace(1.8, 2.2, 401)[:, None]
    sx = np.full_like(sy, 2.13)
    values = sample_cubic(field, sx, sy)
    held = map_tiles._within_cells(values, field, sx, sy)
    assert np.abs(np.diff(held[:, 0])).max() < .2
    # Still within the cells about the pixel: above the datum here.
    assert held.min() >= 21.0 and held.max() <= 380.2


def test_traced_fill_meets_the_rounded_border_and_keeps_every_cell_centre():
    yy, xx = np.mgrid[:20, :20]
    field = np.where(xx + yy // 2 < 12, 3, 7)
    land = np.ones(field.shape, dtype=bool)
    lines = map_tile_views.borders(field, land)
    assert {(a, b) for a, b, *_rest in lines} == {(3, 7)}
    scale = 16.0
    size = 20 * 16
    px = (np.arange(size) + 0.5) / scale - 0.5
    sx, sy = np.meshgrid(px, px)
    nearest = field[np.clip(np.floor(sy + 0.5).astype(int), 0, 19), np.floor(sx + 0.5).astype(int) % 20]
    ground = {"bounds": {"x": 0, "y": 0, "width": size, "height": size}, "halo": 0,
              "projection": "equirectangular", "scale": scale, "columns": 20, "source": None}
    traced = map_tile_views.traced_classes(nearest, lines, ground)
    # Every cell's centre keeps its saved class, and no class is invented.
    centres = traced[8::16, 8::16]
    assert np.array_equal(centres, field)
    assert set(np.unique(traced)) == {3, 7}
    # The fill changed where the rounded line cut the staircase's corners.
    assert (traced != nearest).sum() > 0
    # And it follows the line: a pixel's class is the side of the rounded
    # line it lies on, away from the line itself.
    from matplotlib.path import Path
    # The slanted border (the other runs down the seam, where the map wraps).
    slanted = [row for row in lines if np.ptp(row[2][:, 0]) > 0]
    assert len(slanted) == 1
    rounded = slanted[0][3]
    top_first = rounded[0][1] < rounded[-1][1]
    west = Path(np.concatenate([rounded, [[0, 20], [0, 0]] if top_first else [[0, 0], [0, 20]]]))
    corners = np.column_stack([(sx.ravel() + 0.5), (sy.ravel() + 0.5)])
    inside = west.contains_points(corners).reshape(traced.shape)
    a, b = rounded[:-1], rounded[1:]
    gaps = np.full(len(corners), np.inf)
    for start, end in zip(a, b):
        span = end - start
        t = np.clip(((corners - start) @ span) / max(span @ span, 1e-12), 0, 1)
        gaps = np.minimum(gaps, np.hypot(*(corners - (start + t[:, None] * span)).T))
    away = (gaps * scale > 1.5).reshape(traced.shape)
    assert np.array_equal(traced[away & inside], np.full((away & inside).sum(), 3))
    assert np.array_equal(traced[away & ~inside], np.full((away & ~inside).sum(), 7))


def test_smoothed_classes_keep_cell_centres_for_any_number_of_classes():
    rng = np.random.default_rng(3)
    field = rng.integers(0, 9, size=(12, 24))
    cells = np.ones(field.shape, dtype=bool)
    scale = 8
    px = (np.arange(24 * scale) + 0.5) / scale - 0.5
    py = (np.arange(12 * scale) + 0.5) / scale - 0.5
    sx, sy = np.meshgrid(px, py)
    nearest = field[np.clip(np.floor(sy + 0.5).astype(int), 0, 11), np.floor(sx + 0.5).astype(int) % 24]
    land = np.ones(nearest.shape, dtype=bool)
    smoothed = map_tile_views.smooth_classes(field, cells, nearest, land, sx, sy)
    assert np.array_equal(smoothed[scale // 2::scale, scale // 2::scale], field)
    assert set(np.unique(smoothed)) <= set(np.unique(field))
    # A projected tile gives its places as a column and a row: the same.
    apart = map_tile_views.smooth_classes(field, cells, nearest, land, px[None, :], py[:, None])
    assert np.array_equal(apart, smoothed)


def test_the_grounds_class_maps_are_tiles_with_smooth_edges():
    """Köppen, soils and the other class maps of the ground are drawn as
    tiles, their class edges smooth between cell centres, as the realms
    are; a class map that sets marks or names on its picture is not."""
    for view in ("koppen", "soils", "vegetation_types", "bedrock"):
        assert view in map_tile_views.PAINTED_VIEWS and view in map_tile_views.CLASS_EDGE_VIEWS
        assert view not in map_tile_views.TRACED_VIEWS
    for view in ("geological_survey", "rock_types", "volcanoes", "seismic_hazard", "dune_fields"):
        assert view not in map_tile_views.VIEWS


def test_a_painted_views_own_files_move_only_its_tiles(world):
    relief, realms = (map_tiles.revision(str(world), view) for view in ("relief", "realms"))
    (world / "lore_overrides.json").write_text(json.dumps({"realm_colours": {"0": "#112233"}}))
    assert map_tiles.revision(str(world), "relief") == relief
    assert map_tiles.revision(str(world), "realms") != realms


def test_a_painted_views_spec_is_made_once_for_its_revision(monkeypatch, tmp_path):
    """Every tile asked for the view's spec again; given the tile revision it
    is made once for it, handed out as a copy, and made again for another."""
    from world import dynamic_map_controls, map_tile_views
    calls = []

    def spec(world_dir, view):
        calls.append(view)
        return {"categories": [{"key": "realm_1", "default": True}], "overlays": []}

    monkeypatch.setattr(dynamic_map_controls, "dynamic_map_spec", spec)
    monkeypatch.setattr(map_tile_views, "_SPECS", type(map_tile_views._SPECS)())
    first = map_tile_views.tile_spec(str(tmp_path), "realms", "rev-a")
    first["categories"].append({"key": "changed"})
    again = map_tile_views.tile_spec(str(tmp_path), "realms", "rev-a")
    assert again == {"categories": [{"key": "realm_1", "default": True}], "overlays": []}
    assert len(calls) == 1
    map_tile_views.tile_spec(str(tmp_path), "realms", "rev-b")
    map_tile_views.tile_spec(str(tmp_path), "realms")
    assert len(calls) == 3
    assert map_tile_views.options(str(tmp_path), "realms", stamp="rev-a")["include"] == ["realm_1"]
    assert len(calls) == 3


def test_the_rainfall_natural_colour_and_measures_are_tiles(world):
    """The rainfall and natural colour are drawn as tiles (upscaled from a
    1,440-pixel picture they were the world's squares at 4x), each season
    of the natural colour its own; a measure whose only choice is its
    gradient is a tile too. Nothing saved changes."""
    for view in ("precipitation", "natural_colour", "temperature", "aridity", "bathymetry"):
        assert view in map_tile_views.PAINTED_VIEWS
    assert map_tile_views.SEASON_VIEWS <= map_tile_views.PAINTED_VIEWS
    before = _saved(world)
    for view in ("precipitation", "natural_colour"):
        capability = map_tiles.capability("w", str(world), view)
        assert capability, view
        path = map_tiles.render_tile(str(world), view, 3, 5, 3,
                                     expected_revision=capability["revision"])
        with Image.open(path) as image:
            assert image.size == (512 + 2 * map_tiles.BLEED,) * 2
    options = map_tile_views.options(str(world), "natural_colour")
    assert options["season"] == "annual" and options["rivers"] and options["lakes"]
    with pytest.raises(ValueError):
        map_tile_views.options(str(world), "natural_colour", season="monsoon")
    assert map_tile_views.options(str(world), "precipitation", season="spring")["season"] == ""
    assert _saved(world) == before


def test_the_rainfall_tile_keeps_the_maps_own_sea(world):
    """The rainfall's picture painted its sea one flat pale colour; its tile
    leaves the map's sea under the bands on the land."""
    from world.dynamic_map_paint import PRECIPITATION_OCEAN_COLOR, ImageColor_getrgb
    path = map_tiles.render_tile(str(world), "precipitation", 2, 3, 1)
    with Image.open(path) as image:
        rgb = np.asarray(image.convert("RGB"), dtype=float)
    pale = np.asarray(ImageColor_getrgb(PRECIPITATION_OCEAN_COLOR), dtype=float)
    assert np.mean(np.all(np.abs(rgb - pale) < 6, axis=-1)) < 0.01


def test_the_shelf_is_one_tone_to_a_crisp_edge_and_quiet_under_a_data_map():
    """Under Shelf glow the shelf's edge is an isobath of the drawn floor,
    a pixel or two wide: inside it the floor is held above the shelf's
    break, outside below it; under a data map the shelf is one calm tone
    and the open sea no paler than QUIET_SEA_M. Other shallows draw no
    shelf, and nothing is changed but the colour."""
    from world.map_appearance import SHELF_BREAK_M
    floor = np.tile(np.linspace(-20.0, -1500.0, 200, dtype=np.float32), (3, 1))
    assert map_tiles._sea_tone(floor, floor, "soft") is None
    assert map_tiles._sea_tone(floor, floor, "flat") is None
    kept = floor.copy()
    tone = map_tiles._sea_tone(floor, floor, "glow")
    assert np.array_equal(floor, kept)
    shelf = tone >= -SHELF_BREAK_M[0]
    deep = tone <= -SHELF_BREAK_M[1]
    # Every pixel is one side or the other but for the edge's one or two.
    assert np.all((~shelf & ~deep).sum(axis=1) <= 2)
    assert np.all(shelf[:, 0]) and np.all(deep[:, -1])
    quiet = map_tiles._sea_tone(floor, floor, "glow", quiet=True)
    assert np.allclose(quiet[:, :5], map_tiles.QUIET_SHELF_M)
    assert np.all(quiet[:, -5:] <= map_tiles.QUIET_SEA_M)


def test_the_shelf_fades_offshore_and_meets_across_the_longitude_seam():
    land = np.zeros((8, 720), dtype=bool)
    land[4, 0] = True
    distance = map_tiles._shelf_reach(land)
    assert np.allclose(distance[4, [0, 1, -1, 2, -2]], [-.5, .5, .5, 1.5, 1.5])
    assert np.isclose(distance[3, -1], np.sqrt(2) - .5)
    assert np.all(distance[:, 10:-10] == 4)
    assert np.all(map_tiles._shelf_reach(np.zeros_like(land)) == 4)
    floor = np.full((3, 3), -40., dtype=np.float32)
    weight = np.broadcast_to([1., .5, 0.], floor.shape)
    tone = map_tiles._sea_tone(floor, floor, "glow", shore_weight=weight)
    assert np.all(tone[:, 0] > tone[:, 1]) and np.all(tone[:, 1] > tone[:, 2])


def test_languages_are_traced_tiles_in_the_active_projection(world):
    from world.culture_maps import language_regions

    (world / "world_summary.json").write_text(json.dumps({"names": {
        "languages": {"C1": "norse", "C2": "celtic"}}}))
    fields = language_regions(str(world))
    assert fields is not None and len(fields["categories"]) == 2
    original_classes = fields["family_grid"].tobytes()
    before = _saved(world)
    assert "languages" in map_tile_views.TRACED_VIEWS
    cap = map_tiles.capability("w", str(world), "languages")
    assert cap and not cap["terrain"]
    kwargs = {"expected_revision": cap["revision"], "projection": "equal-earth"}
    picture = map_tiles.render_tile(str(world), "languages", 1, 2, 0, **kwargs)
    geography = map_tiles.render_tile(str(world), "languages", 1, 2, 0, geography=True, **kwargs)
    with Image.open(picture) as image:
        assert image.mode == "RGBA" and image.width == 512 + 2 * map_tiles.BLEED
    assert "class_edges" in json.loads(geography.read_bytes())
    assert language_regions(str(world))["family_grid"].tobytes() == original_classes
    assert _saved(world) == before
