"""The Tree canopy view (world/tree_canopy.py, FK-7): crowns placed by
position on the frame and seeded by the world, seamless between tiles, thin
on steep ground and along rivers, fading to an even tint zoomed out, drawn
at the reader's opacity, and no other view or saved file changed."""

import io
import math

import numpy as np
import pytest
from PIL import Image

from world import continent_views as cv
from world import tree_canopy as tc
from world.biomes import BIOME_INDEX

from test_continent_generation import _hashes, small_tiles  # noqa: F401
from test_continent_views import generated  # noqa: F401


def _block(trees=0.7, shrubs=0.2, grass=0.5, shape=(96, 160)):
    h, w = shape
    cover = np.zeros((h, w, 3), dtype=np.float32)
    cover[..., 0], cover[..., 1], cover[..., 2] = trees, shrubs, grass
    return {"_canopy": cover,
            "_canopy_ground": np.full((h, w, 3), (170.0, 150.0, 120.0), dtype=np.float32),
            "biome_id": np.full((h, w), BIOME_INDEX["temperate_forest"], dtype=np.int16)}


def _paint(values, rows, cols, scale, seed=4242, opacity=100):
    h, w = len(rows), len(cols)
    values = dict(values, _canopy_at=(rows, cols, scale, seed))
    return tc.paint(values, np.ones((h, w), dtype=bool), np.full((h, w), 0.6, np.float32),
                    opacity=opacity)


def _positions(start, count, scale):
    return start + (np.arange(count) + 0.5) / scale


def test_the_crowns_are_the_same_for_the_same_place_and_seed():
    rows, cols = _positions(40.0, 96, 12.0), _positions(70.0, 160, 12.0)
    first = _paint(_block(), rows, cols, 12.0)
    assert np.array_equal(first, _paint(_block(), rows, cols, 12.0))
    # Another world's seed grows other crowns over the same cover.
    other = _paint(_block(), rows, cols, 12.0, seed=4243)
    assert not np.array_equal(first, other)
    assert abs(float(first.mean()) - float(other.mean())) < 3.0


def test_two_tiles_side_by_side_draw_the_block_drawn_whole():
    """No crown is cut where tiles meet: a block drawn whole is the two
    halves drawn apart, to the pixel, at a crown size and between two."""
    for scale in (16.0, 5.3):
        rows = _positions(31.0, 96, scale)
        whole_cols = _positions(57.0, 160, scale)
        values = _block(shape=(96, 160))
        # The cover changes across the block, as a wood's edge does.
        values["_canopy"][..., 0] = np.linspace(0.0, 1.0, 160, dtype=np.float32)[None, :]
        whole = _paint(values, rows, whole_cols, scale)
        left = {k: v[:, :80] for k, v in values.items()}
        right = {k: v[:, 80:] for k, v in values.items()}
        # Each half's columns worked out from its own corner, as a tile's are.
        left_cols = 57.0 + (np.arange(80) + 0.5) / scale
        right_cols = (57.0 + 80 / scale) + (np.arange(80) + 0.5) / scale
        apart = np.concatenate([_paint(left, rows, left_cols, scale),
                                _paint(right, rows, right_cols, scale)], axis=1)
        assert np.abs(np.round(apart) - np.round(whole)).max() <= 1.0, scale


def test_close_up_shows_crowns_and_zoomed_out_an_even_tint():
    values = _block(trees=0.8, shrubs=0.0, grass=0.0)
    close = _paint(values, _positions(10.0, 96, 16.0), _positions(10.0, 160, 16.0), 16.0)
    far = _paint(values, _positions(10.0, 96, 1.0), _positions(10.0, 160, 1.0), 1.0)
    even = tc.paint(values, np.ones((96, 160), bool), np.full((96, 160), 0.6, np.float32),
                    opacity=100)
    # Clumps: light crowns and shadowed gaps close up; nothing but the
    # even tint when a crown would be under a few pixels.
    assert close[..., 1].std() > 12.0
    assert np.array_equal(far, even)
    assert far[..., 1].std() < 1e-3
    # The tint is what the crowns average to, so zooming neither lightens
    # nor darkens the wood.
    assert np.abs(close.reshape(-1, 3).mean(0) - even.reshape(-1, 3).mean(0)).max() < 4.0
    # Between, the crowns fade in.
    k, shown = tc.lattice_log2(4.0)
    assert 0.0 < shown < 1.0 and tc.lattice_log2(16.0)[1] == 1.0 and tc.lattice_log2(1.0)[1] == 0.0


def test_the_opacity_is_held_to_ten_to_a_hundred_and_lays_the_canopy_over_the_ground():
    assert tc.parse_opacity(None) == tc.parse_opacity("") == tc.OPACITY_DEFAULT == 70
    assert tc.parse_opacity("5") == 10 and tc.parse_opacity("250") == 100
    assert tc.parse_opacity("45") == 45 and tc.parse_opacity("junk") == 70
    values = _block(trees=1.0, shrubs=0.0, grass=0.0)
    rows, cols = _positions(3.0, 96, 12.0), _positions(3.0, 160, 12.0)
    ground = values["_canopy_ground"] * (0.78 + 0.30 * 0.6)
    away = [float(np.abs(_paint(values, rows, cols, 12.0, opacity=o) - ground).mean())
            for o in (10, 40, 70, 100)]
    assert away == sorted(away) and away[0] < 0.15 * away[-1]
    # The sea is never covered.
    land = np.ones((96, 160), dtype=bool)
    land[:, :40] = False
    values["_canopy_at"] = (rows, cols, 12.0, 1)
    out = tc.paint(values, land, np.full((96, 160), 0.6, np.float32), opacity=100)
    assert np.allclose(out[:, :40], values["_canopy_ground"][:, :40])


def test_steep_ground_rivers_and_lakes_thin_the_trees():
    h, w = 40, 60
    rows, cols = np.indices((h, w))
    land = np.ones((h, w), dtype=bool)
    flat = np.full((h, w), 400.0, dtype=np.float32)
    fields = {"land": land, "canopy": np.full((h, w), 0.9, np.float32), "elevation": flat,
              "biome_id": np.full((h, w), BIOME_INDEX["temperate_forest"], np.int16),
              "lake": np.zeros((h, w), bool), "is_river": np.zeros((h, w), bool)}
    plain = tc.cover(fields, 3.0)
    assert np.allclose(plain[..., 0], 0.9)
    # A cliff band: 1.5 km over each 3 km cell is far past the trees' hold.
    steep = dict(fields, elevation=(flat + 1500.0 * np.where((cols > 20) & (cols < 30), cols, 20)
                                    ).astype(np.float32))
    cliff = tc.cover(steep, 3.0)
    assert cliff[10:30, 23:27, 0].max() < 0.05 < plain[10:30, 23:27, 0].min()
    # Shrubs and grass hold on steeper ground than trees do.
    assert cliff[10:30, 23:27, 2].mean() >= cliff[10:30, 23:27, 0].mean()
    # A stream's cell keeps a fifth of its trees; a lake none.
    river = np.zeros((h, w), bool)
    river[20, :] = True
    lake = np.zeros((h, w), bool)
    lake[5:8, 5:8] = True
    wet = tc.cover(dict(fields, is_river=river, lake=lake), 3.0)
    assert np.allclose(wet[20, :, 0], 0.9 * tc.RIVER_TREES)
    assert np.allclose(wet[5:8, 5:8], 0.0)
    assert np.allclose(wet[25, :, 0], 0.9)
    # Steepness is judged at the crowns' scale: the same cell slope is
    # steeper on coarse cells, whose slope averages the ground away.
    ramp = {km: (0.1 * cols * km * 1000.0).astype(np.float32) for km in (0.5, 8.0)}
    assert tc.crown_slope(ramp[8.0], 8.0)[15, 25] > tc.crown_slope(ramp[0.5], 0.5)[15, 25] > 5.7
    assert tc.crown_slope(flat, 3.0).max() == 0.0
    # The sea has no cover.
    sea = tc.cover(dict(fields, land=np.zeros((h, w), bool)), 3.0)
    assert not sea.any()


def test_a_stream_shows_through_a_gap_in_the_crowns():
    h, w = 24, 40
    fields = {"land": np.ones((h, w), bool), "canopy": np.full((h, w), 0.95, np.float32),
              "elevation": np.full((h, w), 300.0, np.float32),
              "biome_id": np.full((h, w), BIOME_INDEX["temperate_forest"], np.int16),
              "lake": np.zeros((h, w), bool), "is_river": np.zeros((h, w), bool)}
    fields["is_river"][12, :] = True
    cover = tc.cover(fields, 2.0)
    scale = 16.0
    rows = (np.arange(h * 16) + 0.5) / scale - 0.5
    cols = (np.arange(w * 16) + 0.5) / scale - 0.5
    sampled = {"_canopy": np.stack([cv.sample(cover[..., k], rows, cols) for k in range(3)], -1),
               "_canopy_ground": np.full((len(rows), len(cols), 3), 160.0, np.float32),
               "biome_id": np.full((len(rows), len(cols)), BIOME_INDEX["temperate_forest"])}
    out = _paint(sampled, rows, cols, scale)
    crowns = out[..., 0] < 130.0
    # The stream's cell centre (row 12) is pixel 199.5.
    along = crowns[196:204].mean()
    away = crowns[4 * 16:8 * 16].mean()
    assert along < 0.5 * away


def test_the_view_is_offered_and_drawn_on_a_continent_and_leaves_the_world_alone(generated):  # noqa: F811
    world = str(generated)
    before = _hashes(generated)
    info = cv.describe(world, 1)
    row = next(view for view in info["views"] if view["id"] == "tree_canopy")
    assert row["title"] == "Tree canopy" and row["group"] == "life_society" and row["own"]
    # The World map has no such view (its cells are far wider than a wood's
    # crowns): the closer map offers it in its own panel.
    assert "tree_canopy" not in info["catalog_views"]
    key = cv.continent_key(world, 1, "tree_canopy")
    assert [label for _colour, label in key["entries"]][-2:] == ["Shrubs", "Grass"]
    frame = info["frame"]
    level = info["max_level"]
    window = cv.tile_window(frame["width"], frame["height"], level, 0, 0)
    # A tile in the continent's middle and the one east of it.
    y, x = window["rows"] // 2, window["columns"] // 2
    left = cv.render_tile(world, 1, "tree_canopy", level, x, y)
    right = cv.render_tile(world, 1, "tree_canopy", level, x + 1, y)
    natural = cv.render_tile(world, 1, "natural_colour", level, x, y)
    assert left != natural
    # Drawn again from nothing, the same bytes.
    cv._TILES.clear()
    cv._ARRAYS.clear()
    again = cv.render_tile(world, 1, "tree_canopy", level, x, y)
    assert again == left
    # The opacity is the tile's own: another is another picture, kept apart.
    faint = cv.render_tile(world, 1, "tree_canopy", level, x, y, canopy_opacity="10")
    assert faint != left
    assert cv.render_tile(world, 1, "tree_canopy", level, x, y, canopy_opacity="70") == left
    # Across the tiles' edge the picture runs on: the step from one tile's
    # last column to the next tile's first is no larger than steps inside.
    a = np.asarray(Image.open(io.BytesIO(left)).convert("RGB"), dtype=float)
    b = np.asarray(Image.open(io.BytesIO(right)).convert("RGB"), dtype=float)
    seam = np.abs(a[:, -1] - b[:, 0]).mean()
    inside = np.abs(np.diff(a, axis=1)).mean(axis=(0, 2))
    assert seam <= 2.0 * float(np.median(inside)) + 1.0
    # Zoomed out the continent is its even tint, drawn whole.
    whole = np.asarray(Image.open(io.BytesIO(cv.render_tile(world, 1, "tree_canopy", 0, 0, 0))))
    assert whole.shape == (cv.TILE_SIZE, cv.TILE_SIZE, 4)
    # Another view's tile never reads the canopy's opacity.
    relief = cv.render_tile(world, 1, "relief", level, x, y)
    cv._TILES.clear()
    assert cv.render_tile(world, 1, "relief", level, x, y, canopy_opacity="15") == relief
    assert _hashes(generated) == before


def test_the_seed_is_the_worlds_and_the_maps(tmp_path):
    (tmp_path / "world_config.json").write_text('{"seed": 11}')
    one = tc.seed(str(tmp_path), ("continent", 1))
    assert one == tc.seed(str(tmp_path), ("continent", 1))
    assert one != tc.seed(str(tmp_path), ("continent", 2))
    (tmp_path / "world_config.json").write_text('{"seed": 12}')
    assert one != tc.seed(str(tmp_path), ("continent", 1))


def test_fine_detail_draws_the_same_crowns_by_place_and_meets_standard_without_a_seam(
        tmp_path, small_tiles):  # noqa: F811
    """Where Fine is built, its cover is drawn with the crowns Standard's
    lattice places (crowns are placed on the map's frame, not a level's), so
    the picture runs on across the edge of what is built."""
    from test_continent_generation import _saved_world
    from world import continent_detail as cd
    from world import continent_generation as gen
    world = _saved_world(tmp_path)
    gen.generate(str(world), 1, workers=1)
    cv._ARRAYS.clear()
    cv._TILES.clear()
    info = cv.describe(str(world), 1)
    frame = info["frame"]
    h, w = frame["height"], frame["width"]
    deep = info["max_level"]
    scale = info["base_pixels_per_cell"] * 2 ** deep
    y = int((h / 2) * scale // cv.TILE_SIZE)
    xs = range(int(math.ceil(w * scale / cv.TILE_SIZE)))
    plain = [cv.render_tile(str(world), 1, "tree_canopy", deep, x, y) for x in xs]
    cd.generate(str(world), 1, "fine", [h * 0.4, h * 0.6, w * 0.4, w * 0.6], workers=1)
    cv._TILES.clear()
    assert cv.describe(str(world), 1)["detail"]["status"] == "current"
    finer = [cv.render_tile(str(world), 1, "tree_canopy", deep, x, y) for x in xs]
    assert finer != plain
    images = [np.asarray(Image.open(io.BytesIO(body)).convert("RGB"), dtype=float)
              for body in finer]
    for a, b in zip(images, images[1:]):
        inside = float(np.median(np.abs(np.diff(a, axis=1)).mean(axis=(0, 2))))
        assert np.abs(a[:, -1] - b[:, 0]).mean() <= 2.0 * inside + 2.0


def test_a_region_map_offers_and_draws_the_canopy(tmp_path, monkeypatch):
    from test_continent_surface import _surface_world
    from world import continent_tiles as ct
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    from world import region_views as rv
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    cn._ANALYSES.clear()
    room = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1024 ** 4,
            "memory_available_bytes": 32 * 1024 ** 3, "cpus": 4}
    world = _surface_world(tmp_path)
    rid = rm.create_region(str(world), {"kind": "centre", "lat": 2.0, "lon": 179.0,
                                        "width": 140, "height": 120}, "Kerrow", room=room)["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=room)
    before = _hashes(world)
    info = rv.describe(str(world), rid, "standard")
    assert any(row["id"] == "tree_canopy" for row in info["views"])
    z = info["max_level"]
    window = rv.tile_window(info["frame"]["width"], info["frame"]["height"], z, 0, 0)
    x, y = window["columns"] // 2, window["rows"] // 2
    body = rv.render_tile(str(world), rid, "standard", "tree_canopy", z, x, y)
    rv._TILES.clear()
    assert rv.render_tile(str(world), rid, "standard", "tree_canopy", z, x, y) == body
    assert rv.render_tile(str(world), rid, "standard", "tree_canopy", z, x, y,
                          canopy_opacity="20") != body
    image = np.asarray(Image.open(io.BytesIO(body)).convert("RGB"), dtype=float)
    assert image.std() > 2.0
    assert rv.region_key(str(world), rid, "standard", "tree_canopy")["entries"]
    # Nothing saved changes; only the drawn tiles' disk cache is new.
    assert {k: v for k, v in _hashes(world).items() if ".tile_cache" not in k} == \
        {k: v for k, v in before.items() if ".tile_cache" not in k}
    cn._ANALYSES.clear()
