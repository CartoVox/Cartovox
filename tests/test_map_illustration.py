"""Illustrated terrain art must be deterministic, tile-safe and read-only."""
import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import cartography as cart, map_illustration as art, render_studio as rs
from test_render_studio import world  # shared small saved-world fixture

LAYERS = ("paint", "mountains", "forests", "clouds")


def _tile_pixels(source, plan, layer, tile_size, noise, cache=None):
    sheet = np.zeros((256, 512, 4), dtype=np.uint8)
    cache = {} if cache is None else cache
    for tile in rs.tile_grid(512, tile_size):
        pixels = rs.render_tile(source, plan, layer, tile, cache=cache, noise=noise)
        sheet[tile["y"]:tile["y"] + tile["height"], tile["x"]:tile["x"] + tile["width"]] = pixels
    return sheet


@pytest.mark.parametrize("layer", LAYERS)
def test_illustrated_layers_are_identical_across_tiles_and_renders(world, layer):
    appearance = {"layer_styles": {layer: {"size": 1.5, "density": 1.25}}}
    plan = rs.plan(world, resolution=512, layers=[layer], appearance=appearance, detail=0.5)
    source = rs.Source(world)
    noise = rs.detail_field(source.seed, (source.rows * 4, source.columns * 4))
    whole = _tile_pixels(source, plan, layer, 512, noise)
    tiled = _tile_pixels(source, plan, layer, 128, noise)
    assert np.array_equal(whole, tiled)
    assert whole[..., 3].max() > 0
    # A second render with a fresh cache reproduces the same artwork exactly.
    assert np.array_equal(whole, _tile_pixels(rs.Source(world), plan, layer, 128, noise))


def test_adventure_softens_offshore_reef_without_changing_land_or_tiles(world):
    source = rs.Source(world)
    source.biome_id = np.where(source.elevation < 0, art.BIOME_INDEX["reef"], source.biome_id)
    plain = rs.plan(world, resolution=512, layers=["paint"], appearance={"map_style": "illustrated"})
    adventure = {**plain, "appearance": {**plain["appearance"], "art_direction": "adventure"}}
    before = _tile_pixels(source, plain, "paint", 512, None)
    after = _tile_pixels(source, adventure, "paint", 512, None)
    np.testing.assert_array_equal(after, _tile_pixels(source, adventure, "paint", 128, None))
    land = before[..., 3] == 255
    assert land.any()
    np.testing.assert_array_equal(after[land], before[land])
    reef = (before[..., 3] > 50) & (before[..., 3] < 120) & (after[..., 3] + 25 < before[..., 3])
    assert np.count_nonzero(reef) > 100
    assert after[reef, :3].mean() < before[reef, :3].mean()


def test_illustrated_recipe_renders_without_touching_the_world(world, tmp_path):
    data = Path(world) / "world_data.npz"
    before = hashlib.sha256(data.read_bytes()).digest()
    recipe = next(entry for entry in cart.RECIPES if entry["id"] == "illustrated")
    manifest = rs.render(world, str(tmp_path / "bundle"), resolution=512, base=recipe["base"],
                         layers=recipe["layers"], appearance=recipe["appearance"])
    assert manifest["map_style"] == "illustrated"
    for layer in LAYERS:
        assert layer in manifest["composite_order"]
    sheet = np.asarray(rs.flatten(manifest, str(tmp_path / "bundle")))
    assert sheet.shape == (256, 512, 4)
    assert hashlib.sha256(data.read_bytes()).digest() == before


def test_placements_are_sheet_fractions_so_previews_match_exports(world):
    source = rs.Source(world)
    small = art.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"]), {})
    large = art.tree_placements(source, rs.plan(world, resolution=4096, layers=["forests"]), {})
    assert len(small["x"]) == len(large["x"]) > 0
    assert np.allclose(small["x"] * 4, large["x"]) and np.allclose(small["y"] * 4, large["y"])
    assert large["height"].mean() > small["height"].mean() * 3
    relief = art.relief_placements(source, rs.plan(world, resolution=512, layers=["mountains"]), {})
    assert len(relief["x"]) > 0 and set(np.unique(relief["kind"])) <= {0, 1}


def test_glyphs_stand_only_on_land_where_the_saved_fields_allow(world):
    source = rs.Source(world)
    plan = rs.plan(world, resolution=1024, layers=["forests", "mountains"])
    for placed in (art.tree_placements(source, plan, {}), art.relief_placements(source, plan, {})):
        col = (placed["x"] / 1024 * source.columns).astype(int) % source.columns
        row = np.clip((placed["y"] / 512 * source.rows).astype(int), 0, source.rows - 1)
        assert np.all(source.elevation[row, col] > 0)
        assert not np.any(source.lake[row, col])
    trees = art.tree_placements(source, plan, {})
    live = trees["kind"] < 3  # dead trees and reeds stand where the canopy is thin
    col = (trees["x"][live] / 1024 * source.columns).astype(int) % source.columns
    row = np.clip((trees["y"][live] / 512 * source.rows).astype(int), 0, source.rows - 1)
    assert np.all(source.canopy[row, col] > 0.1)


def test_a_regional_sheets_glyphs_stand_on_the_ground_it_shows(world):
    """A regional window's stamps were placed for the whole world and squeezed
    into the window, so its trees and peaks stood in the open sea."""
    source = rs.Source(world)
    columns, rows = source.columns, source.rows
    box = {"north": 60.0, "south": 0.0, "west": -60.0, "east": 30.0}
    plan = rs.plan(world, resolution=1024, layers=["forests", "mountains"], window=box)
    x0, y0, x1, y1 = plan["window"]["cells"]
    width, height = plan["resolution"]["width"], plan["resolution"]["height"]
    drawn = 0
    for placed in (art.tree_placements(source, plan, {}), art.relief_placements(source, plan, {})):
        col = np.floor(x0 + placed["x"] / width * (x1 - x0)).astype(int) % columns
        row = np.clip(np.floor(y0 + placed["y"] / height * (y1 - y0)).astype(int), 0, rows - 1)
        assert np.all(source.elevation[row, col] > 0)
        assert not np.any(source.lake[row, col])
        drawn += len(placed["x"])
    assert drawn


def test_density_and_size_change_the_count_and_the_glyphs(world):
    source = rs.Source(world)
    base = art.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"]), {})
    dense = art.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"],
        appearance={"layer_styles": {"forests": {"density": 2}}}), {})
    big = art.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"],
        appearance={"layer_styles": {"forests": {"size": 2}}}), {})
    assert len(dense["x"]) > len(base["x"]) * 2.5
    assert big["height"].mean() > base["height"].mean() * 1.8
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, appearance={"layer_styles": {"forests": {"density": 9}}})


def test_no_canopy_means_no_forest_and_the_plan_says_so(world, tmp_path):
    import json, os, shutil
    bare = tmp_path / "bare"
    shutil.copytree(world, bare)
    with np.load(bare / "world_data.npz") as data:
        fields = {name: data[name] for name in data.files}
    fields["canopy"] = np.zeros_like(fields["canopy"])
    fields["elevation"] = np.minimum(fields["elevation"], 900.0).astype(np.float32)
    np.savez_compressed(bare / "world_data.npz", **fields)
    plan = rs.plan(str(bare), resolution=512, layers=["forests", "clouds", "mountains"])
    by_id = {entry["id"]: entry for entry in plan["layers"]}
    assert not by_id["forests"]["available"] and "canopy" in by_id["forests"]["reason"]
    assert not by_id["clouds"]["available"]
    assert by_id["mountains"]["available"]
    assert "Forests" in plan["empty_layers"]


def test_stamps_are_smooth_original_sprites():
    stamps = art.Stamps(seed=7)
    for kind in range(len(art.TREE_KINDS)):
        image, ax, ay = stamps.tree(kind, 1, 24, False)
        alpha = np.asarray(image)[..., 3]
        assert image.mode == "RGBA" and 0 <= ax < image.width and 0 <= ay < image.height
        # Anti-aliased edges: alpha values between fully clear and fully opaque.
        assert ((alpha > 0) & (alpha < 255)).sum() > 20
    mirrored = stamps.tree(0, 1, 24, True)[0]
    assert np.array_equal(np.asarray(mirrored), np.asarray(stamps.tree(0, 1, 24, False)[0])[:, ::-1])
    bare, capped = (np.asarray(stamps.mountain(2, 60, snow, False)[0]) for snow in (0, 3))
    assert capped[..., :3][capped[..., 3] > 200].mean() > bare[..., :3][bare[..., 3] > 200].mean() + 20
    assert stamps.hill(0, 30, False)[0].size[0] > 20
    again = art.Stamps(seed=7).mountain(2, 60, 3, False)[0]
    assert np.array_equal(np.asarray(again), capped)


def test_snow_and_local_relief_follow_the_saved_fields():
    elevation = np.zeros((16, 32), dtype=np.float32)
    elevation[8, 16] = 3000.0
    rise = art.local_relief(elevation)
    assert rise[8, 16] > 2000.0 and rise[0, 0] < 1.0
    biome = np.full(elevation.shape, art.BIOME_INDEX["tropical_rain"], dtype=np.int16)
    assert art.snow_cover(elevation, biome)[8, 16] == 0.0
    biome[:] = art.BIOME_INDEX["tundra"]
    assert art.snow_cover(elevation, biome)[8, 16] == 1.0


def test_illustrated_palette_colours_lakes_and_rivers():
    inks = rs.water_inks("illustrated")
    assert inks["lake"] == (63, 216, 214) and inks["river_casing"] != inks["river"]
    assert rs.water_inks("natural")["lake"] == (64, 118, 176)
    catalog = rs.catalog()
    assert "illustrated" in {entry["id"] for entry in catalog["map_styles"]}
    assert "illustrated" in {entry["id"] for entry in catalog["recipes"]}


def test_volcanoes_dead_trees_and_reeds_follow_saved_ground(world, tmp_path):
    import json, shutil
    from world.biomes import BIOME_INDEX
    marked = tmp_path / "marked"
    shutil.copytree(world, marked)
    with np.load(marked / "world_data.npz") as data:
        fields = {name: data[name] for name in data.files}
    land = fields["elevation"] > 0
    rows, columns = land.shape
    # A volcanic arc down one meridian, a wetland belt and a desert belt.
    boundary = np.zeros(land.shape, dtype=np.int8)
    boundary[:, columns // 2 - 1: columns // 2 + 2] = 3
    fields["boundary_type"] = boundary
    fields["igneous_province_intensity"] = np.zeros(land.shape, dtype=np.float32)
    biome = fields["biome_id"].copy()
    biome[rows // 4: rows // 4 + 4] = BIOME_INDEX["marsh"]
    biome[rows // 2: rows // 2 + 4] = BIOME_INDEX["hot_desert"]
    fields["biome_id"] = np.where(land, biome, 0).astype(np.int16)
    canopy = fields["canopy"].copy()
    canopy[rows // 4: rows // 4 + 4] = 0.2
    canopy[rows // 2: rows // 2 + 4] = 0.0
    fields["canopy"] = canopy
    np.savez_compressed(marked / "world_data.npz", **fields)
    source = rs.Source(str(marked))
    plan = rs.plan(str(marked), resolution=2048, layers=["mountains", "forests"])
    relief = art.relief_placements(source, plan, {})
    volcano = relief["kind"] == 2
    assert volcano.any()
    columns_of = (relief["x"][volcano] / 2048 * columns).astype(int)
    assert np.all(np.abs(columns_of - columns // 2) <= 6), "volcanoes belong on the arc"
    trees = art.tree_placements(source, plan, {})
    dead = trees["kind"] == 3
    reeds = trees["kind"] == 4
    assert dead.any() and reeds.any()
    reed_rows = (trees["y"][reeds] / 1024 * rows).astype(int)
    assert np.all((reed_rows >= rows // 4) & (reed_rows < rows // 4 + 4))
    # The stamps exist, are anti-aliased and reproduce.
    stamps = art.Stamps(seed=3)
    cone = np.asarray(stamps.volcano(1, 80, False)[0])
    assert ((cone[..., 0] > 200) & (cone[..., 1] < 140) & (cone[..., 3] > 200)).any(), "a glowing crater"
    assert np.array_equal(cone, np.asarray(art.Stamps(seed=3).volcano(1, 80, False)[0]))
    for kind in (3, 4):
        image = np.asarray(stamps.tree(kind, 0, 24, False)[0])
        assert ((image[..., 3] > 0) & (image[..., 3] < 255)).sum() > 20


def test_crack_network_is_continuous_across_the_seam_and_has_thin_gaps():
    gap = art.crack_gap(seed=5, shape=(40, 96))
    assert gap.shape == (40, 96) and gap.min() >= 0
    cracks = gap < art.CRACK_WIDTH * art.CRACK_CELL
    share = cracks.mean()
    assert 0.02 < share < 0.3
    # Wrapping in longitude: the last and first columns are as alike as neighbours.
    seam = np.abs(gap[:, 0] - gap[:, -1]).mean()
    neighbour = np.abs(np.diff(gap, axis=1)).mean()
    assert seam <= neighbour * 3


def test_volcanic_ground_reads_seams_hotspots_and_firelands(world):
    source = rs.Source(world)
    assert not art.volcanic_ground(source).any()
    source.igneous = np.zeros_like(source.elevation)
    source.igneous[5, 5] = 1.0
    ground = art.volcanic_ground(source)
    assert ground[5, 5] > 0.9 and ground[40, 80] == 0
    source.fantasy_id = np.zeros(source.elevation.shape, dtype=np.int16)
    source.fantasy_id[20, 20] = art.FANTASY_FIRELANDS
    assert art.volcanic_ground(source)[20, 20] == 1.0


def test_the_native_look_keeps_the_artworks_own_colours():
    # The Illustrated look is what the artwork was painted for: the constants
    # themselves, so an Illustrated realm sheet stays byte for byte the same.
    assert art.look_colours({"map_style": "illustrated", "appearance": {}}) is art.DEFAULT_COLOURS
    assert art.Stamps(seed=7).colours is art.DEFAULT_COLOURS


def test_shifted_colours_land_on_the_chosen_ramp_and_stay_in_bounds():
    from world.map_appearance import ramp_stops, shift_colors
    source = np.array([color for _, color in ramp_stops("illustrated")[0]], dtype=float)
    target = np.array([color for _, color in ramp_stops("blueprint")[0]], dtype=float)
    moved = shift_colors(source, source, target)
    # Each stop lands near its counterpart; nothing leaves the gamut.
    assert np.abs(moved - target).max() < 40 and np.abs(moved - target).mean() < 12
    assert shift_colors(source, source, source) == pytest.approx(source, abs=1e-6)
    lava = shift_colors(np.array([[255.0, 0.0, 255.0]]), source, target)
    assert lava.min() >= 0 and lava.max() <= 255


@pytest.mark.parametrize("look", ["blueprint", "paper", "dusk"])
def test_another_look_carries_into_paint_stamps_and_mist(look):
    from world.map_appearance import ramp_stops
    colours = art.look_colours({"map_style": look, "appearance": {}})
    land = np.array([color for _, color in ramp_stops(look)[0]], dtype=float)
    native = np.array([color for _, color in ramp_stops("illustrated")[0]], dtype=float)
    # The painted land sits nearer the chosen look's land colours than it did.
    # Over the generated biomes: an author's own slots paint in their colour.
    generated = art.BIOME_INDEX["built_ground"] + 1

    def distance(paint, ramp):
        paint = np.asarray(paint)[:generated]
        return np.min(np.linalg.norm(paint[:, None, :] - ramp[None], axis=-1), axis=1).mean()
    assert distance(colours["paint"], land) < distance(art.PAINT_COLORS, land) - 10
    assert distance(art.PAINT_COLORS, native) < distance(colours["paint"], native)
    for key in ("rock_lit", "snow_lit", "rock_ink", "cloud", "shore_glow"):
        assert colours[key] != art.DEFAULT_COLOURS[key]
        assert type(colours[key]) is type(art.DEFAULT_COLOURS[key])
    assert set(colours["trees"]) == set(art.TREE_PALETTES)
    assert colours["trees"]["pine"] != art.TREE_PALETTES["pine"]


def test_colours_by_height_move_the_artwork_even_under_the_native_look():
    custom = {"land": [[0, "#aa3322"], [9000, "#ffeecc"]], "sea": [[-11000, "#001122"], [0, "#335577"]]}
    colours = art.look_colours({"map_style": "illustrated", "appearance": {"custom_ramp": custom}})
    assert colours is not art.DEFAULT_COLOURS
    # A red lowland ramp reddens the forests.
    fill = colours["trees"]["broadleaf"][0]
    assert fill[0] > art.TREE_PALETTES["broadleaf"][0][0] + 20


def test_a_chosen_look_repaints_every_illustrated_layer_and_stays_tile_safe(world):
    source = rs.Source(world)
    noise = rs.detail_field(source.seed, (source.rows * 4, source.columns * 4))
    for layer in LAYERS:
        native = rs.plan(world, resolution=512, layers=[layer], appearance={"map_style": "illustrated"})
        chosen = rs.plan(world, resolution=512, layers=[layer], appearance={"map_style": "blueprint"})
        whole = _tile_pixels(source, chosen, layer, 512, noise)
        assert np.array_equal(whole, _tile_pixels(source, chosen, layer, 128, noise))
        before = _tile_pixels(source, native, layer, 512, noise)
        assert np.array_equal(whole[..., 3], before[..., 3])
        drawn = whole[..., 3] > 0
        if drawn.any():
            assert not np.array_equal(whole[drawn], before[drawn])


# --- the recipe's ink and rivers follow the look (C-27 follow-up) -----------

RECIPE = next(row for row in cart.RECIPES if row["id"] == "illustrated")


def _sheet(look, layers=RECIPE["layers"], **styles):
    appearance = {"layer_styles": {**RECIPE["appearance"]["layer_styles"], **styles}, "custom_ramp": None}
    return {"map_style": look, "appearance": appearance, "layer_ids": list(layers)}


def _lightness(colour):
    from PIL import ImageColor
    from world.map_appearance import _to_oklab
    rgb = ImageColor.getrgb(colour) if isinstance(colour, str) else colour
    return float(_to_oklab(np.array(rgb[:3], dtype=float))[0])


def test_under_the_illustrated_look_the_recipe_ink_is_untouched():
    plan = _sheet("illustrated")
    for layer in ("coastline", "labels", "settlements"):
        assert cart.style(plan, layer) is plan["appearance"]["layer_styles"][layer]
    assert art.look_water(plan) is None
    assert rs.water_inks("illustrated", plan) == rs.water_inks("illustrated")


@pytest.mark.parametrize("look", ["natural", "dusk", "paper", "blueprint", "fantasy"])
def test_under_another_look_the_ink_and_rivers_move_and_stay_legible(look):
    from world.map_appearance import ramp_stops
    plan = _sheet(look)
    coast, labels = cart.style(plan, "coastline"), cart.style(plan, "labels")
    native = RECIPE["appearance"]["layer_styles"]
    assert coast["color"] != native["coastline"]["color"] and coast["width"] == native["coastline"]["width"]
    assert labels["color"] != native["labels"]["color"] or labels["halo_color"] != native["labels"]["halo_color"]
    # Dark names in a pale halo, on every look.
    assert _lightness(labels["halo_color"]) - _lightness(labels["color"]) > 0.35
    water = rs.water_inks(look, plan)
    assert water != rs.water_inks(look) and water != rs.water_inks("illustrated")
    # A river stands off the lowlands and its casing off the river.
    ground = art._lowland_lightness(ramp_stops(look)[0])
    assert abs(_lightness(water["river"]) - ground) >= art._STAND_OFF - 0.01
    assert abs(_lightness(water["river_casing"]) - _lightness(water["river"])) >= art._STAND_OFF - 0.01
    # The stored plan is not rewritten: the move is made as the sheet is drawn.
    assert plan["appearance"]["layer_styles"]["coastline"]["color"] == native["coastline"]["color"]


def test_the_authors_own_ink_and_a_sheet_without_artwork_keep_their_colours():
    plan = _sheet("dusk", coastline={"color": "#123456", "width": 1.0},
                  labels={"color": "#2b2a24", "halo_color": "#ffffff"})
    assert cart.style(plan, "coastline")["color"] == "#123456"
    labels = cart.style(plan, "labels")
    assert labels["halo_color"] == "#ffffff" and labels["color"] != "#2b2a24"
    bare = _sheet("dusk", layers=("ocean", "land", "coastline", "labels"))
    assert cart.style(bare, "coastline") is bare["appearance"]["layer_styles"]["coastline"]
    assert rs.water_inks("dusk", bare) == rs.water_inks("dusk")


def test_an_authors_own_ramp_moves_the_ink_too():
    plan = _sheet("illustrated")
    plan["appearance"]["custom_ramp"] = {"land": [[0, "#303030"], [9000, "#f0f0f0"]],
                                         "sea": [[-11000, "#000010"], [0, "#404060"]]}
    assert cart.style(plan, "coastline")["color"] != RECIPE["appearance"]["layer_styles"]["coastline"]["color"]
    assert art.look_water(plan) is not None


def test_the_coastline_and_rivers_render_in_the_moved_ink(world):
    layers = ["ocean", "land", "rivers", "coastline", "paint"]
    appearance = {"map_style": "dusk", "layer_styles": RECIPE["appearance"]["layer_styles"]}
    plan = rs.plan(world, resolution=512, layers=layers, appearance=appearance)
    source = rs.Source(world)
    coast = rs.render_tile(source, plan, "coastline", rs.tile_grid(512, 512)[0], cache={})
    coast = cart.finish_layer(coast, plan, "coastline")
    drawn = coast[coast[..., 3] > 0][:, :3]
    from PIL import ImageColor
    assert drawn.size and (drawn == ImageColor.getrgb(cart.style(plan, "coastline")["color"])).all()
    rivers = rs.render_tile(source, plan, "rivers", rs.tile_grid(512, 512)[0], cache={})
    colours = {tuple(row) for row in rivers[rivers[..., 3] == 255][:, :3]}
    assert tuple(art.look_water(plan)["river"]) in colours or not colours
