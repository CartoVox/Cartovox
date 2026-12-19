"""The Shaded atlas on the World map (FK-9, world/shaded_atlas.py
``world_pack``): the World carved whole and round the date line, its tiles
lit by the look's own sun and meeting without a seam, flat sheets alike,
and a cache key that names the look's version."""

import hashlib
import io
import json
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import map_tiles
from world import shaded_atlas as sa
from world.presentation import save_presentation


@pytest.fixture(autouse=True)
def _exact_tile_pixels(monkeypatch):
    """Tiles compared pixel for pixel are kept losslessly here (the app
    keeps lossy WebP, world/map_tiles.py WEBP_QUALITY)."""
    from world import map_tiles as tiles
    monkeypatch.setattr(tiles, "WEBP_QUALITY", None)


def _rough(h=72, w=160, seed=5):
    """Ranges, a plateau and sea, rough at the cell as a World's heights are."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    z = (3200 * np.exp(-((x - 60) ** 2 / 900.0 + (y - 36) ** 2 / 300.0))
         + 2400 * np.exp(-((x - 130) ** 2 / 200.0 + (y - 20) ** 2 / 600.0))
         + 300 + rng.normal(0, 260, (h, w))).astype(np.float32)
    z[:, 90:100] = -3000.0 - 400 * np.sin(y[:, 90:100] / 5)
    z[50:, :] -= 3500.0
    return z


def test_the_world_is_carved_round_the_date_line_and_in_bands_as_one():
    z = _rough()
    whole = sa.world_pack(z, 28.0, 28.0, band=10_000)
    banded = sa.world_pack(z, 28.0, 28.0, band=17)
    for name in ("height", "curv", "deep"):
        assert np.array_equal(whole[name], banded[name]), name
    # Rolled across the date line the carving rolls with the World.
    rolled = sa.world_pack(np.roll(z, 37, axis=1), 28.0, 28.0)
    for name in ("height", "curv", "deep"):
        assert np.array_equal(np.roll(whole[name], 37, axis=1), rolled[name]), name
    delta = whole["height"] - z
    assert delta.min() < -5.0                       # valleys are cut where the ranges are
    assert np.array_equal(whole["height"][z <= 15], z[z <= 15])   # the sea and shore stay


def test_a_torus_is_carved_round_both_ways_and_an_ice_sheet_not_at_all():
    z = _rough(64, 96)
    whole = sa.world_pack(z, 20.0, 20.0, wrap_rows=True)
    rolled = sa.world_pack(np.roll(z, 23, axis=0), 20.0, 20.0, wrap_rows=True)
    assert np.array_equal(np.roll(whole["height"], 23, axis=0), rolled["height"])
    ice = np.zeros(z.shape, bool)
    ice[25:45, 45:75] = True
    held = sa.world_pack(z, 20.0, 20.0, keep=ice)
    assert np.array_equal(held["height"][ice], z[ice])
    assert np.all(held["curv"][ice] == 0.0)


def test_coarse_cells_carve_gently_and_a_continent_carves_as_it_did():
    assert sa.world_carving(sa._CONTINENT_CELL_KM) == (1.0, 1.0)
    strength, relief = sa.world_carving(28.0)
    assert strength < 0.5 and relief > 1.5
    z = _rough()
    plain = sa.carve(z, 6.65)
    named = sa.carve(z, 6.65, strength=1.0, relief_scale=1.0)
    for name in plain:
        assert np.array_equal(plain[name], named[name]), name
    # The light is raised on coarse cells zoomed out and is a continent's close up.
    world = sa.world_exaggeration(28.0)
    assert sa.EXAGGERATION < world <= sa.EXAGGERATION * 2.2
    assert sa.tile_exaggeration(world, 1.0) == world
    assert sa.tile_exaggeration(world, 16.0) == sa.EXAGGERATION
    steps = [sa.tile_exaggeration(world, px) for px in (1, 2, 3, 4, 6, 8, 12)]
    assert all(a >= b for a, b in zip(steps, steps[1:]))


def test_a_tile_s_own_slopes_are_lit_from_the_north_west_as_the_sheet_s():
    """terrain_slopes hold the rise toward the east and toward the south
    (world/render.py's hillshade); read as the rise toward the north, a
    tile was lit from the south-west."""
    east, south = np.full((4, 4), 0.02, np.float32), np.full((4, 4), 0.03, np.float32)
    tile = SimpleNamespace(terrain_slopes=(east, south))
    got_east, got_south = sa._world_slopes(tile, np.zeros((4, 4)))
    assert np.array_equal(got_east, east) and np.array_equal(got_south, south)
    # Ground rising to the south faces the north-west sun.
    assert sa.light(got_east, got_south)[0, 0] > 0


def test_a_fine_sheet_is_carved_on_the_world_s_cells():
    from world.sphere import Grid
    z = _rough(40, 80)
    cfg = SimpleNamespace(width=80)
    native = sa.sheet_fields(Grid(80, 40, 6371.0), cfg, z)
    fine_z = np.repeat(np.repeat(z, 2, axis=0), 2, axis=1)
    fine = sa.sheet_fields(Grid(160, 80, 6371.0), cfg, fine_z)
    assert fine["height"].shape == (80, 160)
    assert fine["exaggeration"] == native["exaggeration"]
    # The same valleys: the fine sheet's carving, read back to the cells.
    cut = (fine["height"] - fine_z).reshape(40, 2, 80, 2).mean(axis=(1, 3))
    want = native["height"] - z
    assert np.corrcoef(cut.ravel(), want.ravel())[0, 1] > 0.8


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "world_atlas"
    root.mkdir()
    elevation = _rough(48, 96)
    land = elevation > 0
    np.savez_compressed(root / "world_data.npz", elevation=elevation, land=land,
                        lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
                        is_river=np.zeros_like(land), biome_id=np.where(land, 12, 0),
                        canopy=np.zeros_like(elevation))
    (root / "world_config.json").write_text(json.dumps({"width": 96, "height": 48,
                                                        "lake_display_profile": "scientific"}))
    (root / "world_summary.json").write_text("{}")
    (root / "hydrology_graph.json").write_text(json.dumps({"river_reaches": []}))
    return root


def _tile(world, level, x, y):
    return np.asarray(Image.open(map_tiles.render_tile(str(world), "relief", level, x, y))
                      .convert("RGB")).astype(int)


def test_world_tiles_in_the_look_meet_without_a_seam_and_leave_the_world_as_saved(world):
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in world.iterdir()}
    save_presentation(str(world), {"map_style": "shaded_atlas"})
    saved = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in world.iterdir() if p.is_file()}
    edge, size = map_tiles.BLEED, map_tiles.TILE_SIZE
    for level in (1, 3):
        columns, _ = map_tiles.tile_counts(level)
        for x in (1, columns - 1):
            left, right = _tile(world, level, x, 0), _tile(world, level, (x + 1) % columns, 0)
            # A tile's bleed past its eastern edge is its neighbour's own
            # pixels, across the date line too.
            assert np.array_equal(left[:, size + edge:], right[:, edge:2 * edge])
            below = _tile(world, level, x, 1)
            assert np.array_equal(left[size + edge:], below[edge:2 * edge])
    paths = json.loads(map_tiles.render_tile(str(world), "relief", 1, 1, 0, geography=True)
                       .read_text())["paths"]
    ink = "#%02x%02x%02x" % tuple(int(v) for v in sa.RIM_INK)
    assert {p["colour"] for p in paths if p["kind"] == "coastline"} == {ink}
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in world.iterdir() if p.is_file()}
    assert after == saved and set(before) <= set(after) | {".map-tiles"}


def test_world_tiles_in_the_look_are_lit_by_its_sun_on_the_carved_world(world, monkeypatch):
    save_presentation(str(world), {"map_style": "shaded_atlas"})
    with map_tiles._LOCK:
        source = map_tiles._source(str(world), map_tiles.revision(str(world)))
    pack = map_tiles._atlas_world(source)
    assert pack is map_tiles._atlas_world(source)            # once a source
    assert not np.array_equal(pack.land_side, source.land_side)
    options = {"include": None, "rivers": True, "lakes": True, "graticule": False,
               "projection": "equirectangular"}
    bounds = map_tiles.tile_bounds(3, 3, 2)
    lit, _ = map_tiles._draw(source, "relief", bounds, options)
    # The map's shared light is not laid over the look's own.
    monkeypatch.setattr(map_tiles, "_lit", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    source.tile_ground.clear()
    again, _ = map_tiles._draw(source, "relief", bounds, options)
    assert again == lit


def test_the_look_s_version_names_its_tiles_and_no_other_look_s(world, monkeypatch):
    natural = map_tiles.revision(str(world))
    save_presentation(str(world), {"map_style": "shaded_atlas"})
    atlas = map_tiles.revision(str(world))
    monkeypatch.setattr(sa, "WORLD_VERSION", sa.WORLD_VERSION + 1)
    assert map_tiles.revision(str(world)) != atlas
    save_presentation(str(world), {"map_style": "natural"})
    assert map_tiles.revision(str(world)) == natural


def _sheet(folder, edge):
    rows, cols = 24, 48
    land = np.ones((rows, cols), bool)
    land[:6] = False
    elevation = _rough(rows, cols, seed=9)
    elevation = np.where(land, np.abs(elevation) + 20.0, -np.abs(elevation) - 20.0).astype("f")
    np.savez(folder / "world_data.npz", elevation=elevation, flat_inside=np.ones_like(land),
             land=land, lake=np.zeros_like(land))
    for name, data in {
        "world_config": {"world_shape": "flat", "flat_edge": edge,
                         "flat_width_km": 4800, "flat_height_km": 2400},
        "flat_world": {"edge": edge, "grid": {"width": cols, "height": rows}},
        "atlas_source": {"hydrology": {"river_reaches": []}},
    }.items():
        (folder / f"{name}.json").write_text(json.dumps(data))


@pytest.mark.parametrize("edge", ["ring", "torus"])
def test_flat_sheets_take_the_look_and_meet_round_their_wraps(tmp_path, edge):
    _sheet(tmp_path, edge)
    from world.flat_relief_tiles import level_offsets
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}

    def tile(level, x, y):
        return np.asarray(Image.open(map_tiles.render_tile(
            str(tmp_path), "flat_relief", level, x, y)).convert("RGB")).astype(int)

    plain = tile(1, 1, 0)
    natural = map_tiles.revision(str(tmp_path), "flat_relief")
    save_presentation(str(tmp_path), {"map_style": "shaded_atlas"})
    assert map_tiles.revision(str(tmp_path), "flat_relief") != natural
    drawn = tile(1, 1, 0)
    assert not np.array_equal(plain, drawn)
    edge_px, size = map_tiles.BLEED, map_tiles.TILE_SIZE
    columns, rows = map_tiles.tile_counts(1, level_offsets(str(tmp_path)))
    last = tile(1, columns - 1, 0)
    first = tile(1, 0, 0)
    assert np.array_equal(last[:, size + edge_px:], first[:, edge_px:2 * edge_px])
    if edge == "torus":
        top, bottom = tile(1, 1, 0), tile(1, 1, rows - 1)
        assert np.array_equal(bottom[size + edge_px:], top[edge_px:2 * edge_px])
    paths = json.loads(map_tiles.render_tile(str(tmp_path), "flat_relief", 1, 1, 0,
                                             geography=True).read_text())["paths"]
    ink = "#%02x%02x%02x" % tuple(int(v) for v in sa.RIM_INK)
    assert {p["colour"] for p in paths if p["kind"] == "coastline"} <= {ink}
    for p in tmp_path.iterdir():
        if p.is_file() and p.name in before and p.name != "presentation.json":
            assert hashlib.sha256(p.read_bytes()).hexdigest() == before[p.name], p.name
