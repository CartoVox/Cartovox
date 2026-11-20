"""Render Studio: large output that stays honest about what it knows.

The properties worth testing here are not "does a PNG appear". They are:

* a tiled render is *identical* to the same render done in one piece, so the
  tiles are windows on one resampling rather than separate drawings;
* a categorical field never acquires a value the simulation did not produce;
* the two resolutions are always reported side by side; and
* a texture is named, never pathed.
"""

import json
import math
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import render_studio as rs

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
RENDER_UI = (ROOT / "web" / "render-studio.js").read_text(encoding="utf-8")
STUDIO = (ROOT / "studio.py").read_text(encoding="utf-8")
WORLD_TOOLS = (ROOT / "studio_routes" / "world_tools.py").read_text(
    encoding="utf-8")
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# A small synthetic world, so the suite does not depend on a generated one
# ---------------------------------------------------------------------------

COLUMNS, ROWS = 96, 48


def _synthetic_fields(seed: int = 3):
    rng = np.random.default_rng(seed)
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False)
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    elevation = (2200.0 * np.cos(lat2d * 2.0) * np.sin(lon2d * 3.0)
                 + 900.0 * np.sin(lat2d * 5.0 + lon2d)
                 - 300.0).astype(np.float32)
    land = elevation > 0.0
    biome = ((np.abs(lat2d) * 6.0).astype(np.int16) % 12) + 1
    biome = np.where(land, biome, 0).astype(np.int16)
    realm = np.where(land, ((lon2d + np.pi) / (2 * np.pi) * 5).astype(np.int16) + 1,
                     0).astype(np.int16)
    drainage = np.where(land, rng.uniform(10.0, 90000.0, land.shape), 0.0)
    is_river = land & (drainage > 40000.0)
    lake = land & (drainage > 88000.0)
    return {
        "elevation": elevation,
        "biome_id": biome,
        "realm": realm,
        "canopy": np.clip(rng.random(land.shape), 0, 1).astype(np.float32),
        "drainage_km2": drainage.astype(np.float32),
        "is_river": is_river,
        "lake": lake,
        "salt_pan": np.zeros_like(lake),
    }


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("world")
    fields = _synthetic_fields()
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **fields)
    with open(os.path.join(str(directory), "world_config.json"),
              "w", encoding="utf-8") as handle:
        json.dump({"seed": 11, "radius_km": 6100.0,
                   "river_threshold_km2": 20000.0}, handle)
    with open(os.path.join(str(directory), "world_summary.json"),
              "w", encoding="utf-8") as handle:
        json.dump({
            "cradles": [{"row": 12, "col": 20, "suitability": 1.0},
                        {"row": 30, "col": 60, "suitability": 0.9}],
            "towns": [{"row": 14 + i, "col": 22 + i, "suitability": 0.5 + i / 100.0}
                      for i in range(12)],
            "names": {
                "cities": {"C1": "Harrowmoot", "C2": "Vellsgate",
                           **{f"t{i + 1}": f"Town {i + 1}" for i in range(12)}},
                "lake_sites": [{"row": 20, "col": 40, "name": "The Still Water"}],
            },
        }, handle)
    return str(directory)


# ---------------------------------------------------------------------------
# Resampling rules
# ---------------------------------------------------------------------------

def test_categorical_resampling_invents_no_class():
    field = np.array([[9, 10], [10, 9]], dtype=np.int64)
    out = rs.sample_categorical(field, (0, 0, 2, 2), (64, 64))
    assert set(np.unique(out)).issubset({9, 10}), (
        "interpolating a class index would produce 9.5, which is not a biome")
    assert out.dtype == field.dtype


def test_continuous_resampling_stays_within_the_source_range():
    field = np.array([[0.0, 100.0], [100.0, 0.0]], dtype=np.float32)
    out = rs.sample_continuous(field, (0, 0, 2, 2), (32, 32))
    # Bicubic overshoots slightly at a step; it must not invent a new plateau.
    assert out.min() > -25.0 and out.max() < 125.0


def test_mask_resampling_keeps_two_classes():
    mask = np.array([[True, False], [False, True]])
    out = rs.sample_mask(mask, (0, 0, 2, 2), (32, 32))
    assert out.dtype == bool
    assert out.any() and not out.all()


def test_longitude_wraps_and_latitude_does_not(world):
    source = rs.Source(world)
    whole = rs.sample_continuous(
        source.elevation, (0, 0, source.columns, source.rows), (384, 192))
    adjacent = np.abs(np.diff(whole, axis=1))
    seam = np.abs(whole[:, 0] - whole[:, -1])
    assert np.median(seam) <= np.median(adjacent) * 3.0, (
        "the seam must be no more discontinuous than any other column pair")


# ---------------------------------------------------------------------------
# The property that makes tiling legitimate
# ---------------------------------------------------------------------------

ALL_LAYERS = ["ocean", "land", "biomes", "relief", "lakes", "rivers",
              "coastline", "borders", "graticule", "labels"]


def test_a_tiled_render_is_identical_to_a_single_piece_render(world, tmp_path):
    """The whole point of tiles: they are windows, not separate drawings.

    This is the test that caught the two real seam faults — a hillshade that
    read its own opposite edge through `np.roll`, and ink clipped at the canvas
    boundary. Both produced joins that were invisible in a thumbnail and
    obvious at full size.
    """
    whole = rs.render(world, str(tmp_path / "whole"), plan=rs.plan(
        world, resolution=512, layers=ALL_LAYERS, tile=512))
    tiled = rs.render(world, str(tmp_path / "tiled"), plan=rs.plan(
        world, resolution=512, layers=ALL_LAYERS, tile=64))
    assert len(rs.tile_grid(512, 64)) == 32

    for one, many in zip(whole["layers"], tiled["layers"]):
        a = np.asarray(Image.open(str(tmp_path / "whole" / one["file"])))
        b = np.asarray(Image.open(str(tmp_path / "tiled" / many["file"])))
        assert np.array_equal(a, b), f"tile seam in the {one['id']} layer"


def test_seafloor_detail_stays_in_open_ocean_and_keeps_depth_bands(world, monkeypatch):
    from world import seafloor_detail

    plan_data = rs.plan(world, resolution=2048, layers=["ocean", "relief"])
    bands_plan = rs.plan(world, resolution=2048, layers=["ocean"],
                         appearance={"ocean_bands": 8})
    tile = {"x": 660, "y": 360, "width": 768, "height": 384}

    def layers(source):
        window = rs._Window(source, plan_data, tile, noise=None)
        banded = rs._Window(source, bands_plan, tile, noise=None)
        return (window, rs._layer_ocean(window), rs._layer_relief(window), rs._layer_ocean(banded))

    with monkeypatch.context() as plain:
        plain.setattr(seafloor_detail, "shows", lambda _scale: False)
        before, ocean_before, relief_before, bands_before = layers(rs.Source(world))
    after, ocean_after, relief_after, bands_after = layers(rs.Source(world))
    open_ocean = (after.land_cover == 0) & ~after.lake
    assert open_ocean.any() and not open_ocean.all()
    for earlier, later in ((ocean_before, ocean_after), (relief_before, relief_after)):
        assert np.any(earlier[open_ocean, :3] != later[open_ocean, :3])
        np.testing.assert_array_equal(earlier[~open_ocean], later[~open_ocean])
        np.testing.assert_array_equal(earlier[..., 3], later[..., 3])
    np.testing.assert_array_equal(bands_before, bands_after)
    for field in ("elevation", "surface", "coast", "lake_sign"):
        np.testing.assert_array_equal(getattr(before, field), getattr(after, field))


def test_preview_does_not_cache_a_draw_if_saved_inputs_change(tmp_path, monkeypatch):
    from world import render_cache

    directory = tmp_path / "world"
    directory.mkdir()
    source = directory / "author.json"
    source.write_text("{}")
    plan = {"resolution": {"width": 1, "height": 1}, "honesty": {},
            "layers": [], "empty_layers": []}
    monkeypatch.setattr(rs, "plan", lambda *_args, **_options: plan)
    draws = []

    def draw(world_dir, scratch, *, plan):
        draws.append(world_dir)
        if len(draws) == 1:
            source.write_text('{"modified":true}')
        return {}

    monkeypatch.setattr(rs, "render", draw)
    monkeypatch.setattr(rs, "flatten", lambda *_: Image.new("RGBA", (1, 1)))
    out = tmp_path / "preview.png"
    original_key = rs.preview_key(str(directory), plan)
    rs.preview(str(directory), str(out))
    assert render_cache.lookup(str(directory), original_key) is None
    with Image.open(out) as image:
        assert image.size == (1, 1)

    updated_key = rs.preview_key(str(directory), plan)
    assert updated_key != original_key
    rs.preview(str(directory), str(out))
    assert render_cache.lookup(str(directory), updated_key) == out.read_bytes()
    rs.preview(str(directory), str(out))
    assert draws == [str(directory)] * 2


def test_small_studio_edit_preview_skips_seafloor_detail(world, monkeypatch):
    from world import seafloor_detail

    plan_data = rs.plan(world, resolution=1024, layers=["ocean", "relief"])
    tile = {"x": 0, "y": 0, "width": 512, "height": 256}
    window = rs._Window(rs.Source(world), plan_data, tile, noise=None)
    assert seafloor_detail.shows(window.cell_px)

    def fail(*args, **kwargs):
        pytest.fail("1024 edit preview asked for sea-floor detail")

    monkeypatch.setattr(seafloor_detail, "draw", fail)
    rs._layer_ocean(window)
    rs._layer_relief(window)
    assert not hasattr(window._read_ground(), "sea")


def test_tiles_cover_the_sheet_exactly():
    tiles = rs.tile_grid(8192, 2048)
    assert len(tiles) == 4 * 2
    covered = np.zeros((4096, 8192), dtype=np.int8)
    for tile in tiles:
        covered[tile["y"]:tile["y"] + tile["height"],
                tile["x"]:tile["x"] + tile["width"]] += 1
    assert covered.min() == 1 and covered.max() == 1


def test_tile_bounds_span_the_whole_globe():
    tiles = rs.tile_grid(4096, 1024)
    assert min(t["west_deg"] for t in tiles) == -180.0
    assert max(t["east_deg"] for t in tiles) == 180.0
    assert max(t["north_deg"] for t in tiles) == 90.0
    assert min(t["south_deg"] for t in tiles) == -90.0


# ---------------------------------------------------------------------------
# Honesty
# ---------------------------------------------------------------------------

def test_honesty_reports_both_resolutions_and_never_only_the_render():
    report = rs.honesty(1440, 720, 6100.0, 16384)
    assert report["simulation"]["columns"] == 1440
    assert report["render"]["width"] == 16384
    statement = report["statement"]
    assert "16384" in statement and "1440" in statement
    assert "Nothing below one cell was simulated." in statement
    # 16384 px over a 38,327 km circumference is about 2.3 km per pixel.
    assert report["render"]["km_per_pixel"] == pytest.approx(2.34, abs=0.05)
    assert report["simulation"]["km_per_cell"] == pytest.approx(26.6, abs=0.1)
    assert report["render"]["pixels_per_cell"] == pytest.approx(11.38, abs=0.05)


def test_honesty_says_when_the_render_is_smaller_than_the_model():
    report = rs.honesty(1440, 720, 6100.0, 512)
    assert "smaller than the model" in report["statement"]


def test_decorative_detail_is_declared_as_invented():
    plain = rs.honesty(1440, 720, 6100.0, 8192)
    assert plain["invented_detail"] is None

    grained = rs.honesty(1440, 720, 6100.0, 8192, detail=0.6)
    assert grained["invented_detail"] is not None
    assert "invented" in grained["invented_detail"]["note"]
    assert "invented, not measured" in grained["statement"]
    assert grained["invented_detail"]["wavelength_km"] > 0


def test_every_layer_and_the_statement_reach_the_manifest_and_the_png(world, tmp_path):
    out = str(tmp_path / "bundle")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, layers=["ocean", "land", "coastline"], detail=0.4))
    assert manifest["composite_order"] == ["ocean", "land", "coastline"]
    statement = manifest["honesty"]["statement"]

    with Image.open(os.path.join(out, manifest["layers"][0]["file"])) as image:
        assert image.text["Description"] == statement
        embedded = json.loads(image.text["Comment"])
    assert embedded["simulation"]["columns"] == COLUMNS
    assert embedded["render"]["width"] == 512
    assert embedded["invented_detail"] is not None

    with open(os.path.join(out, "README.txt"), encoding="utf-8") as handle:
        readme = handle.read()
    assert statement in readme
    assert "nearest — categorical" in readme


def test_the_plan_reports_layers_that_will_come_out_empty(world, tmp_path):
    """A blank transparent sheet with no explanation is a silent failure."""
    empty = str(tmp_path / "bare")
    os.makedirs(empty)
    fields = _synthetic_fields()
    fields["realm"] = np.full_like(fields["realm"], -1)
    np.savez_compressed(os.path.join(empty, "world_data.npz"), **fields)
    with open(os.path.join(empty, "world_config.json"), "w", encoding="utf-8") as h:
        json.dump({"seed": 1, "radius_km": 6100.0}, h)

    plan = rs.plan(empty, resolution=512, layers=["land", "borders", "labels"])
    by_id = {entry["id"]: entry for entry in plan["layers"]}
    assert by_id["borders"]["available"] is False
    assert "no realm territories" in by_id["borders"]["reason"]
    assert by_id["labels"]["available"] is False
    assert "Realm borders" in plan["empty_layers"]


def test_dropped_rivers_and_labels_are_counted_not_swallowed(world):
    plan = rs.plan(world, resolution=512, layers=["rivers", "labels"])
    by_id = {entry["id"]: entry for entry in plan["layers"]}
    assert by_id["labels"]["source"], "the label layer must say what it drew"
    assert by_id["rivers"]["source"], "the river layer must say what it drew"


# ---------------------------------------------------------------------------
# Bases
# ---------------------------------------------------------------------------

def test_the_coastline_base_refuses_to_carry_a_fill(world):
    with pytest.raises(ValueError, match="carries no fills"):
        rs.plan(world, resolution=512, base="coastline",
                layers=["coastline", "land"])


def test_the_monochrome_base_refuses_shading(world):
    with pytest.raises(ValueError, match="no shading"):
        rs.plan(world, resolution=512, base="mono",
                layers=["ocean", "land", "relief"])


def test_the_monochrome_base_is_two_tones(world, tmp_path):
    out = str(tmp_path / "mono")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, base="mono", layers=["ocean", "land"]))
    land = np.asarray(Image.open(os.path.join(out, manifest["layers"][1]["file"])))
    opaque = land[..., 3] > 0
    assert opaque.any()
    assert np.array_equal(np.unique(land[opaque][:, :3]), np.array([255]))


def test_the_coastline_base_leaves_the_sheet_transparent(world, tmp_path):
    out = str(tmp_path / "coast")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, base="coastline"))
    assert manifest["composite_order"] == ["coastline"]
    pixels = np.asarray(Image.open(os.path.join(out, manifest["layers"][0]["file"])))
    covered = float((pixels[..., 3] > 0).mean())
    assert 0.0 < covered < 0.2, "a coastline sheet is a line, not a fill"


def test_the_coastline_is_inked_on_the_edge_of_the_land_fill(world, tmp_path):
    # A straight north-south coast exactly on a cell edge: land from column 32.
    # The drawn coast runs half way between the two sides' centres, at sheet
    # x = 32 cells, wandering along the world's fractal edge by under half a
    # cell; the ink is that same line, so it sits on the fill's edge whatever
    # the edge does. (Inked from the cells' own contour, the coast once fell
    # half a cell west of the land it outlines, and later a pale rim apart.)
    directory = tmp_path / "edge"
    directory.mkdir()
    for name in ("world_config.json", "world_summary.json"):
        (directory / name).write_bytes((Path(world) / name).read_bytes())
    fields = _synthetic_fields()
    elevation = np.full((ROWS, COLUMNS), -500.0, dtype=np.float32)
    elevation[:, 32:64] = 500.0
    fields.update(elevation=elevation, land=elevation > 0.0,
                  is_river=np.zeros_like(fields["is_river"]),
                  lake=np.zeros_like(fields["lake"]))
    np.savez_compressed(str(directory / "world_data.npz"), **fields)
    width = COLUMNS * 16
    source = rs.Source(str(directory))
    plan_data = rs.plan(str(directory), resolution=width, layers=["land", "coastline"])
    tile = {"x": 0, "y": 0, "width": width, "height": width // 2}
    land = rs._Window(source, plan_data, tile, None).land
    ink = rs.render_tile(source, plan_data, "coastline", tile, cache={})[..., 3] > 0
    for row in range(width // 8, width // 2 - width // 8, 37):
        edge = np.flatnonzero(land[row])[0]
        # Never past either side's cell centre: under half a cell either way.
        assert abs(edge - 32 * 16) <= 0.45 * 16 * math.sqrt(2.0) + 1
        inked = np.flatnonzero(ink[row, : width // 2])
        # Pixel k spans [k, k + 1): a line on the fill's edge inks the
        # pixels either side of it.
        assert abs((inked.min() + inked.max() + 1) / 2.0 - edge) <= 1.0, (edge, inked)


# ---------------------------------------------------------------------------
# Textures
# ---------------------------------------------------------------------------

@pytest.fixture()
def texture_root(tmp_path):
    root = tmp_path / "data"
    (root / "textures").mkdir(parents=True)
    Image.fromarray(
        (np.random.default_rng(1).random((32, 32, 3)) * 255).astype(np.uint8)
    ).save(str(root / "textures" / "paper.png"))
    return str(root)


def test_a_texture_is_named_never_pathed(texture_root):
    assert rs.resolve_texture("paper.png", texture_root)
    for attempt in ("../paper.png", "/etc/passwd", "sub/paper.png",
                    "..", "."):
        with pytest.raises(ValueError):
            rs.resolve_texture(attempt, texture_root)
    with pytest.raises(FileNotFoundError):
        rs.resolve_texture("absent.png", texture_root)
    with pytest.raises(ValueError):
        rs.resolve_texture("paper.exe", texture_root)


def test_a_texture_repeats_across_tiles_rather_than_restarting(world, tmp_path,
                                                               texture_root):
    options = dict(resolution=512, layers=["ocean", "land"],
                   textures={"land": {"name": "paper.png", "strength": 0.6}},
                   texture_root=texture_root)
    whole = rs.render(world, str(tmp_path / "w"),
                      plan=rs.plan(world, tile=512, **options))
    tiled = rs.render(world, str(tmp_path / "t"),
                      plan=rs.plan(world, tile=64, **options))
    a = np.asarray(Image.open(str(tmp_path / "w" / whole["layers"][1]["file"])))
    b = np.asarray(Image.open(str(tmp_path / "t" / tiled["layers"][1]["file"])))
    assert np.array_equal(a, b)


def test_a_texture_actually_changes_the_fill(world, tmp_path, texture_root):
    plain = rs.render(world, str(tmp_path / "p"), plan=rs.plan(
        world, resolution=512, layers=["land"]))
    painted = rs.render(world, str(tmp_path / "q"), plan=rs.plan(
        world, resolution=512, layers=["land"],
        textures={"land": {"name": "paper.png", "strength": 0.8}},
        texture_root=texture_root))
    a = np.asarray(Image.open(str(tmp_path / "p" / plain["layers"][0]["file"])))
    b = np.asarray(Image.open(str(tmp_path / "q" / painted["layers"][0]["file"])))
    assert not np.array_equal(a, b)
    # The land mask itself must be untouched: a texture paints, it does not
    # move the coast.
    assert np.array_equal(a[..., 3], b[..., 3])


def test_an_unknown_texture_slot_is_refused(world, texture_root):
    with pytest.raises(ValueError, match="no texture slot"):
        rs.plan(world, resolution=512, layers=["land"],
                textures={"rivers": "paper.png"}, texture_root=texture_root)


# ---------------------------------------------------------------------------
# Decorative detail
# ---------------------------------------------------------------------------

def test_decorative_detail_is_reproducible_and_tile_independent(world, tmp_path):
    options = dict(resolution=512, layers=["land"], detail=0.9)
    one = rs.render(world, str(tmp_path / "a"), plan=rs.plan(world, tile=512, **options))
    two = rs.render(world, str(tmp_path / "b"), plan=rs.plan(world, tile=512, **options))
    tiled = rs.render(world, str(tmp_path / "c"), plan=rs.plan(world, tile=64, **options))
    plain = rs.render(world, str(tmp_path / "d"), plan=rs.plan(
        world, resolution=512, layers=["land"]))

    def pixels(root, manifest):
        return np.asarray(Image.open(str(tmp_path / root / manifest["layers"][0]["file"])))

    assert np.array_equal(pixels("a", one), pixels("b", two))
    assert np.array_equal(pixels("a", one), pixels("c", tiled))
    assert not np.array_equal(pixels("a", one), pixels("d", plain))


# ---------------------------------------------------------------------------
# Georeferencing and the bundle
# ---------------------------------------------------------------------------

def test_the_world_file_places_the_sheet_on_the_globe():
    lines = rs.world_file_text(4096, 2048).strip().splitlines()
    x_size, rot_a, rot_b, y_size, west, north = (float(v) for v in lines)
    assert x_size == pytest.approx(360.0 / 4096)
    assert y_size == pytest.approx(-180.0 / 2048)
    assert rot_a == 0.0 and rot_b == 0.0
    # The world file names the *centre* of the top-left pixel, not its corner.
    assert west == pytest.approx(-180.0 + x_size / 2)
    assert north == pytest.approx(90.0 - abs(y_size) / 2)


def test_a_bundle_writes_a_world_file_beside_every_single_image_layer(world, tmp_path):
    out = str(tmp_path / "bundle")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, layers=["ocean", "land"]))
    for layer in manifest["layers"]:
        assert os.path.isfile(os.path.join(out, layer["file"]))
        assert os.path.isfile(os.path.join(out, layer["world_file"]))


def test_a_finished_bundle_can_supply_one_viewable_composite(world, tmp_path):
    name = f"viewable-{tmp_path.name}"
    out = os.path.join(rs.renders_dir(world), name)
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, layers=["ocean", "land", "relief"]))

    target = rs.ensure_composite(out)
    expected = np.asarray(rs.flatten(manifest, out).convert("RGB"))
    actual = np.asarray(Image.open(target).convert("RGB"))

    assert np.array_equal(actual, expected)
    assert rs.ensure_composite(out) == target
    listed = next(entry for entry in rs.list_renders(world)
                  if entry["name"] == name)
    assert listed["viewable"] is True
    assert listed["resolution"] == {"width": 512, "height": 256}
    assert listed["simulation"]["columns"] == COLUMNS


def test_flattening_is_the_same_sheet_whatever_band_it_is_worked_out_in(
        world, tmp_path, monkeypatch):
    """The property that lets an 8K sheet flatten in under a gigabyte.

    `flatten` composites a band of rows at a time so it never holds the whole
    sheet in float. That is only legitimate because no pixel in the blend
    depends on another one, and a blend that quietly acquired a neighbour —
    a blur, a normalisation, an edge-aware pass — would show up here as a
    sheet that changes when the band size does.
    """
    out = str(tmp_path / "bundle")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512,
        layers=["ocean", "land", "relief", "lakes", "coastline"]))
    assert any(layer.get("blend") == "multiply" for layer in manifest["layers"]), (
        "the multiply branch has to be one of the bands being compared")

    whole = np.asarray(rs.flatten(manifest, out))
    for rows in (1, 7, 128, 256, manifest["resolution"]["height"] * 2):
        monkeypatch.setattr(rs, "BLEND_BAND_ROWS", rows)
        assert np.array_equal(np.asarray(rs.flatten(manifest, out)), whole), (
            f"a {rows}-row band flattened to a different sheet")


def test_a_layer_blends_as_its_style_says_and_the_bundle_says_so(world, tmp_path):
    """An author picks how a map layer meets the ones under it. The flattened
    sheet, the manifest and the README all agree, so an editor that imports
    the layers with the written modes gets the same picture."""
    styles = {"land": {"blend": "overlay"}, "relief": {"blend": "normal"}}
    out = str(tmp_path / "blended")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, layers=["ocean", "land", "relief"],
        appearance={"layer_styles": styles}))
    modes = {layer["id"]: layer.get("blend", "normal") for layer in manifest["layers"]}
    assert modes == {"ocean": "normal", "land": "overlay", "relief": "normal"}
    assert "(Overlay)" in open(os.path.join(out, "README.txt"), encoding="utf-8").read()

    # The overlay by hand over the ocean, where both layers are opaque.
    ocean = np.asarray(Image.open(os.path.join(out, manifest["layers"][0]["file"])).convert("RGBA"),
                       dtype=np.float64) / 255
    land = np.asarray(Image.open(os.path.join(out, manifest["layers"][1]["file"])).convert("RGBA"),
                      dtype=np.float64) / 255
    sheet = np.asarray(rs.flatten({**manifest, "layers": manifest["layers"][:2]}, out),
                       dtype=np.float64) / 255
    both = (ocean[..., 3] == 1) & (land[..., 3] == 1)
    assert both.any()
    base, top = ocean[both][:, :3], land[both][:, :3]
    expected = np.where(base <= .5, 2 * base * top, 1 - 2 * (1 - base) * (1 - top))
    assert np.abs(sheet[both][:, :3] - expected).max() < 2.5 / 255


@pytest.mark.parametrize("mode", ["multiply", "screen", "soft-light", "darken", "lighten", "color-burn"])
def test_every_blend_mode_keeps_colours_in_range_and_white_or_black_as_the_rules_say(mode):
    backdrop = np.linspace(0, 1, 11)[:, None] * np.ones((1, 11))
    source = backdrop.T
    out = rs.blend_colours(backdrop, source, mode)
    assert np.all((out >= 0) & (out <= 1))
    if mode in ("multiply", "darken"):
        assert np.allclose(rs.blend_colours(backdrop, np.ones_like(backdrop), mode), backdrop)
    if mode in ("screen", "lighten"):
        assert np.allclose(rs.blend_colours(backdrop, np.zeros_like(backdrop), mode), backdrop)


def test_an_unknown_blend_mode_is_refused(world):
    with pytest.raises(ValueError, match="blend"):
        rs.plan(world, resolution=512, layers=["land"],
                appearance={"layer_styles": {"land": {"blend": "dissolve"}}})


def test_flattening_refuses_a_bundle_whose_layers_are_not_one_size(world, tmp_path):
    out = str(tmp_path / "ragged")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, layers=["ocean", "land"]))
    path = os.path.join(out, manifest["layers"][1]["file"])
    Image.open(path).crop((0, 0, 256, 128)).save(path)

    with pytest.raises(ValueError, match="not all one size"):
        rs.flatten(manifest, out)


def test_a_tiled_bundle_stays_tile_only_when_asked_for_a_view(world, tmp_path):
    name = f"tile-only-{tmp_path.name}"
    out = os.path.join(rs.renders_dir(world), name)
    render_plan = rs.plan(world, resolution=512, layers=["land"], tile=128)
    render_plan["writes_single_images"] = False
    rs.render(world, out, plan=render_plan)

    with pytest.raises(ValueError, match="tiled render"):
        rs.ensure_composite(out)
    listed = next(entry for entry in rs.list_renders(world)
                  if entry["name"] == name)
    assert listed["viewable"] is False


def test_finished_render_ui_can_view_the_composite_on_the_map_stage():
    assert '"/api/worlds/{world_id}/render-studio/view"' in WORLD_TOOLS
    listing = RENDER_UI[
        RENDER_UI.index("async function loadList"):
        RENDER_UI.index("function handleListClick")
    ]
    assert "view.textContent = t('View')" in listing
    assert "view.dataset.renderView = entry.name" in listing
    viewer = RENDER_UI[
        RENDER_UI.index("function viewOutput"):
        RENDER_UI.index("async function open")
    ]
    assert "group: 'cartography'" in viewer
    assert "inspectable: false" in viewer
    assert "selectMapView(viewId)" in viewer
    assert "render_studio_composite" in viewer


def test_a_newly_completed_render_opens_automatically_when_viewable():
    poller = RENDER_UI[
        RENDER_UI.index("function pollJob"):
        RENDER_UI.index("async function loadList")
    ]
    assert "job.status === 'completed'" in poller
    assert "viewOutput(finished)" in poller


def test_render_studio_offers_map_detail_before_the_controls():
    panel = INDEX[
        INDEX.index('<details class="render-studio"'):
        INDEX.index('id="map-resolution-badge"')
    ]
    scope = panel[
        panel.index('class="render-scope"'):
        panel.index('id="render-honesty"')
    ]
    # The scope essay was cut (2026-10-02); the way to Map detail stays.
    assert 'id="btn-render-map-detail"' in scope
    assert "Use Map detail" in scope


def test_render_studio_names_layers_as_export_ingredients_and_summarises_output():
    assert "Included export layers" in INDEX
    assert "Layers are ingredients in this one composition" in INDEX
    assert 'id="render-output-summary"' in INDEX
    planner = RENDER_UI[
        RENDER_UI.index("async function refreshPlan"):
        RENDER_UI.index("function note")
    ]
    assert "one viewable {width} × {height} whole-world composition" in planner
    assert "one viewable {width} × {height} scene composition" in planner
    assert "plan.layers.some(layer => ['scene', 'scene_grid'].includes(layer.id)) ? 'scene' : 'whole-world'" in planner
    assert "Every checked layer uses those dimensions" in planner
    assert "no single flattened PNG" in planner
    assert "plan.writes_single_images" in planner


def test_a_sheet_too_large_for_one_image_is_written_as_tiles(world):
    big = rs.plan(world, resolution="16k", layers=["land"])
    assert big["writes_single_images"] is False
    assert big["single_image_note"]
    small = rs.plan(world, resolution="8k", layers=["land"])
    assert small["writes_single_images"] is True
    assert small["single_image_note"] == ""


def test_tiled_bundles_name_their_tiles(world, tmp_path):
    out = str(tmp_path / "tiles")
    plan = rs.plan(world, resolution=512, layers=["land"], tile=128)
    plan["writes_single_images"] = False
    manifest = rs.render(world, out, plan=plan)
    assert manifest["tiled"] is True
    files = manifest["layers"][0]["tiles"]
    assert len(files) == len(rs.tile_grid(512, 128))
    for name in files:
        assert os.path.isfile(os.path.join(out, name))


# ---------------------------------------------------------------------------
# Sizes and the catalog
# ---------------------------------------------------------------------------

def test_named_resolutions_are_two_to_one():
    for entry in rs.RESOLUTIONS:
        width = rs.resolution_width(entry["id"])
        assert width % 2 == 0
        assert width // 2 * 2 == width


def test_an_absurd_resolution_is_refused(world):
    with pytest.raises(ValueError):
        rs.resolution_width("64k")
    with pytest.raises(ValueError):
        rs.resolution_width(64)


def test_the_catalog_offers_only_declared_options(texture_root):
    catalog = rs.catalog(texture_root)
    assert [entry["id"] for entry in catalog["bases"]] == list(rs.BASE_IDS)
    assert [entry["id"] for entry in catalog["layers"]] == list(rs.LAYER_IDS)
    assert [entry["name"] for entry in catalog["textures"]] == ["paper.png"]
    assert catalog["textures"][0]["width"] == 32


def test_an_unknown_layer_or_base_is_refused(world):
    with pytest.raises(ValueError, match="unknown layers"):
        rs.plan(world, resolution=512, layers=["land", "dragons"])
    with pytest.raises(ValueError, match="unknown base"):
        rs.plan(world, resolution=512, base="watercolour")


def test_a_world_without_a_numeric_archive_says_so(tmp_path):
    with pytest.raises(FileNotFoundError, match="world_data.npz"):
        rs.plan(str(tmp_path), resolution=512)


# ---------------------------------------------------------------------------
# Rivers
# ---------------------------------------------------------------------------

def test_channels_are_traced_when_the_flow_routing_was_saved(world, tmp_path):
    """A traced channel follows the cells the water was routed through.

    The hydrology graph keeps only each reach's endpoints, so drawing from it
    gives a straight line across whatever the river actually did. At 8K that
    turns a river system into a starburst of needles.
    """
    routed = str(tmp_path / "routed")
    os.makedirs(routed)
    fields = _synthetic_fields()
    # A single deterministic channel running east along one row.
    row, width = 20, COLUMNS
    fields["is_river"][:] = False
    fields["lake"][:] = False
    fields["elevation"][row] = np.linspace(900.0, 50.0, width).astype(np.float32)
    fields["is_river"][row, : width - 1] = True
    receiver = np.full(fields["elevation"].shape, -1, dtype=np.int32)
    for column in range(width - 1):
        receiver[row, column] = row * width + column + 1
    fields["channel_receiver"] = receiver
    fields["drainage_km2"][row, :] = np.linspace(
        100.0, 400000.0, width).astype(np.float32)
    np.savez_compressed(os.path.join(routed, "world_data.npz"), **fields)
    with open(os.path.join(routed, "world_config.json"), "w", encoding="utf-8") as h:
        json.dump({"seed": 2, "radius_km": 6100.0,
                   "river_threshold_km2": 20000.0}, h)

    source = rs.Source(routed)
    chains = rs.trace_channels(source)
    assert len(chains) == 1
    points = chains[0]["points"]
    assert len(points) >= width - 1, "the whole channel, not just its ends"
    assert np.all(points[:, 1] == row)
    assert np.all(np.diff(points[:, 0]) == 1), "cell by cell, in order"

    plan = rs.plan(routed, resolution=512, layers=["rivers"])
    assert "drawn along their saved courses" in plan["layers"][0]["source"]


def test_channels_follow_the_drawn_channel_not_the_split_flow(tmp_path):
    """The split flow's first receiver can point beside the river; the trace
    follows the channel the rivers are drawn on."""
    directory = str(tmp_path / "split")
    os.makedirs(directory)
    fields = _synthetic_fields()
    row, width = 20, COLUMNS
    fields["is_river"][:] = False
    fields["lake"][:] = False
    fields["elevation"][row] = np.linspace(900.0, 50.0, width).astype(np.float32)
    fields["is_river"][row, : width - 1] = True
    channel = np.full(fields["elevation"].shape, -1, dtype=np.int32)
    split = np.full(fields["elevation"].shape, -1, dtype=np.int32)
    for column in range(width - 1):
        channel[row, column] = row * width + column + 1
        split[row, column] = (row + 1) * width + column + 1
    fields["channel_receiver"], fields["flow_receiver_a"] = channel, split
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as h:
        json.dump({"seed": 2, "radius_km": 6100.0}, h)

    (chain,) = rs.trace_channels(rs.Source(directory))
    assert len(chain["points"]) >= width - 1 and np.all(chain["points"][:, 1] == row)


def test_a_world_without_flow_routing_falls_back_and_says_so(world):
    plan = rs.plan(world, resolution=512, layers=["rivers"])
    assert "where the water gathers" in plan["layers"][0]["source"]
    assert "made before river courses were saved" in plan["layers"][0]["source"]


def test_channels_do_not_cross_standing_water(tmp_path):
    directory = str(tmp_path / "laked")
    os.makedirs(directory)
    fields = _synthetic_fields()
    row, width = 20, COLUMNS
    fields["is_river"][:] = False
    fields["lake"][:] = False
    fields["elevation"][row] = np.linspace(900.0, 50.0, width).astype(np.float32)
    fields["is_river"][row, : width - 1] = True
    fields["lake"][row, 40:46] = True
    receiver = np.full(fields["elevation"].shape, -1, dtype=np.int32)
    for column in range(width - 1):
        receiver[row, column] = row * width + column + 1
    fields["channel_receiver"] = receiver
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as h:
        json.dump({"seed": 2, "radius_km": 6100.0}, h)

    chains = rs.trace_channels(rs.Source(directory))
    columns = np.concatenate([chain["points"][:, 0] for chain in chains])
    # The channel may touch the lake's first cell — that is its mouth — but it
    # must not be inked straight across the water and out the other side.
    inside = ((columns > 40) & (columns < 45)).sum()
    assert inside == 0, "a river drawn over a lake is a river on top of a lake"


def test_thinning_the_network_reports_what_it_dropped():
    chains = [{"points": np.zeros((3, 2)),
               "drainage": np.array([float(index)])}
              for index in range(200)]
    kept, dropped = rs.visible_channels(chains, 1.0)
    assert dropped > 0
    assert len(kept) + dropped == len(chains)
    # A sheet with room for everything drops nothing.
    _all, none = rs.visible_channels(chains, 64.0)
    assert none == 0


# ---------------------------------------------------------------------------
# Borders and labels
# ---------------------------------------------------------------------------

def test_a_realm_border_is_not_drawn_along_its_coast(world, tmp_path):
    """A coast is a frontier with the sea, and drawing it as a border says
    something about politics that the simulation never claimed."""
    out = str(tmp_path / "borders")
    manifest = rs.render(world, out, plan=rs.plan(
        world, resolution=512, layers=["borders"]))
    ink = np.asarray(Image.open(os.path.join(out, manifest["layers"][0]["file"])))

    source = rs.Source(world)
    land = rs.sample_mask((source.elevation > 0).astype(np.float32),
                          (0, 0, source.columns, source.rows), (512, 256))
    drawn = ink[..., 3] > 0
    assert drawn.any(), "this world has realms, so it has borders"
    off_land = float((drawn & ~land).sum()) / float(drawn.sum())
    assert off_land < 0.2, (
        f"{off_land:.0%} of the border ink is over water — the coast is being "
        "drawn as a frontier")


def test_labels_are_placed_once_for_the_sheet_not_once_per_tile(world):
    source = rs.Source(world)
    records, _dropped = _labels_of(source)
    placed, _collided = rs.place_labels(
        records, {}, columns=source.columns, rows=source.rows,
        sheet_width=1024, sheet_height=512)
    names = [entry["name"] for entry in placed]
    assert len(names) == len(set(names)), "a place is lettered once"


def test_colliding_labels_drop_the_less_important_one(world):
    source = rs.Source(world)
    records, _ = _labels_of(source)
    # A tiny sheet cannot letter everything; the capitals must survive.
    placed, collided = rs.place_labels(
        records, {}, columns=source.columns, rows=source.rows,
        sheet_width=256, sheet_height=128)
    assert collided > 0
    kept = {entry["name"] for entry in placed}
    assert "Harrowmoot" in kept and "Vellsgate" in kept


def test_a_town_keeps_its_name_when_the_list_is_trimmed(world):
    """Trimming must not renumber: names key on position in the full list."""
    source = rs.Source(world)
    everything, _ = _labels_of(source, limit=None)
    trimmed, dropped = _labels_of(source, limit=3)
    assert dropped == 9
    by_name = {entry["name"]: (entry["row"], entry["column"])
               for entry in everything}
    for entry in trimmed:
        assert by_name[entry["name"]] == (entry["row"], entry["column"])


def _labels_of(source, limit=200):
    return rs._label_records(source, limit)


# ---------------------------------------------------------------------------
# Renders are derived output, and must not ride along in a project backup
# ---------------------------------------------------------------------------

def test_render_bundles_are_left_out_of_a_project_backup(tmp_path):
    """A 16K bundle is hundreds of megabytes across three hundred files.

    Sweeping it into every backup would quietly multiply the size of a shared
    project by an order of magnitude, for output the manifest already records
    how to rebuild.
    """
    from world.project_backup import _world_files

    world = tmp_path / "world_x"
    (world / "renders" / "full-8192px" / "layers").mkdir(parents=True)
    (world / "vectors").mkdir()
    (world / "world_summary.json").write_text("{}", encoding="utf-8")
    (world / "vectors" / "world_map.svg").write_text("<svg/>", encoding="utf-8")
    (world / "renders" / "full-8192px" / "render_manifest.json").write_text(
        "{}", encoding="utf-8")
    (world / "renders" / "full-8192px" / "layers" / "00_ocean.png").write_bytes(b"x")

    packed = {relative for _source, relative in _world_files(str(world))}
    assert "world_summary.json" in packed
    assert "vectors/world_map.svg" in packed
    assert not any(name.startswith("renders/") for name in packed), packed


def test_the_decorative_grain_stays_below_one_simulation_cell():
    """The whole justification for inventing it.

    Decoration below the cell fills in what the model could not resolve. Put
    its strongest component *above* a cell and it becomes a second, invented
    terrain arguing with the real one at a scale the simulation does have
    something to say about. The first version of this ran at 1.6 cells while
    the manifest called it sub-cell.
    """
    assert rs.DETAIL_WAVELENGTH_CELLS < 1.0

    report = rs.honesty(1440, 720, 6100.0, 8192, detail=0.5)
    invented = report["invented_detail"]
    km_per_cell = report["simulation"]["km_per_cell"]
    assert invented["wavelength_km"] < km_per_cell
    assert invented["finest_wavelength_km"] < invented["wavelength_km"]
    assert "below the" in invented["note"]


def test_the_grain_is_actually_at_the_scale_it_claims():
    """Measured, not asserted: the noise's own autocorrelation length."""
    field = rs.detail_field(17, (256, 512))
    assert field.shape == (256, 512)
    row = field[128] - field[128].mean()
    energy = float(np.dot(row, row))
    # Correlation should fall away within a few pixels of the declared
    # coarsest octave, and must not still be strong at four times it.
    far = int(rs.DETAIL_COARSEST_PIXELS * 4)
    correlation = float(np.dot(row[:-far], row[far:])) / max(energy, 1e-9)
    assert abs(correlation) < 0.35, (
        f"the grain is still correlated at {far} px, so it is coarser than "
        "the wavelength the manifest declares")


def test_render_studio_uses_and_records_the_world_palette(world):
    from world.presentation import save_presentation
    save_presentation(world, {'map_style': 'dusk'})
    plan = rs.plan(world, resolution=1024, layers=['land', 'ocean', 'biomes'])
    assert plan['map_style'] == 'dusk'
    source = rs.Source(world)
    tile = rs.tile_grid(1024, 256)[0]
    dusk = rs.render_tile(source, plan, 'land', tile)
    save_presentation(world, {'map_style': 'natural'})
    natural_plan = rs.plan(world, resolution=1024, layers=['land', 'ocean', 'biomes'])
    natural = rs.render_tile(source, natural_plan, 'land', tile)
    assert not np.array_equal(dusk, natural)
    assert np.array_equal(dusk[..., 3], natural[..., 3])


def test_a_settlement_stands_at_its_cells_centre(world):
    # Harrowmoot is saved at row 12, column 20. The fills put that cell across
    # [20, 21) x [12, 13), so its symbol is centred at (20.5, 12.5) cells --
    # not on the cell's north-west corner, which on a coast is in the sea.
    width = COLUMNS * 16
    source = rs.Source(world)
    plan_data = rs.plan(world, resolution=width, layers=["settlements"])
    tile = {"x": 0, "y": 0, "width": width, "height": width // 2}
    alpha = rs.render_tile(source, plan_data, "settlements", tile, cache={})[..., 3]
    # Town 1 stands two cells south-east; this window reaches neither way.
    top, left = 12 * 16 - 8, 20 * 16 - 8
    ys, xs = np.nonzero(alpha[top:top + 32, left:left + 32] > 0)
    assert len(xs)
    centre = (left + (xs.min() + xs.max() + 1) / 2.0, top + (ys.min() + ys.max() + 1) / 2.0)
    assert centre == pytest.approx((20.5 * 16, 12.5 * 16), abs=1.0)


def test_a_regional_sheet_puts_its_settlements_in_its_own_window(world):
    # Centred on Harrowmoot's cell centre; the symbols used to be laid out as
    # if the sheet were the whole world.
    lon, lat = -180 + 20.5 * 360 / COLUMNS, 90 - 12.5 * 180 / ROWS
    plan_data = rs.plan(world, resolution=1024, layers=["settlements"], window={
        "west": lon - 7.5, "east": lon + 7.5, "north": lat + 3.75, "south": lat - 3.75})
    width, height = plan_data["resolution"]["width"], plan_data["resolution"]["height"]
    tile = {"x": 0, "y": 0, "width": width, "height": height}
    alpha = rs.render_tile(rs.Source(world), plan_data, "settlements", tile, cache={})[..., 3]
    ys, xs = np.nonzero(alpha[height // 2 - 16:height // 2 + 16, width // 2 - 16:width // 2 + 16] > 0)
    assert len(xs)
    assert ((xs.min() + xs.max() + 1) / 2.0, (ys.min() + ys.max() + 1) / 2.0) == pytest.approx(
        (16.0, 16.0), abs=1.0)


def test_a_tilted_view_can_stand_under_a_sky_with_haze_over_its_far_ground():
    """Transparent sky becomes a gradient to the horizon's colour, the far
    ground fades towards it, the near ground keeps its own colours."""
    image = np.zeros((100, 40, 4), dtype=np.uint8)
    image[30:, :, :3] = (40, 90, 30)
    image[30:, :, 3] = 255
    dressed = rs.dress_sky(image, "day")
    overhead, horizon = rs.OBLIQUE_SKIES["day"]
    assert dressed[..., 3].min() == 255
    assert tuple(dressed[0, 0, :3]) == overhead
    assert np.abs(dressed[29, 0, :3].astype(int) - horizon).max() <= 8
    far, near = dressed[30, 0, :3].astype(int), dressed[99, 0, :3].astype(int)
    assert tuple(near) == (40, 90, 30)
    assert far.sum() > near.sum(), "the far ground fades into the bright horizon"
    assert rs.dress_sky(image, "clear") is image


def test_water_names_take_their_own_colour(world):
    """Seas and lakes are named in their own ink, which the author may choose,
    while the land's names keep the layer's colour."""
    plan = rs.plan(world, resolution=512, layers=["labels"],
                   appearance={"layer_styles": {"labels": {"color": "#112233",
                                                           "water_color": "#3355aa"}}})
    assert rs.label_ink(plan, {"water": True}) == (0x33, 0x55, 0xaa, 255)
    assert rs.label_ink(plan, {"water": False}) == (0x11, 0x22, 0x33, 255)
    plain = rs.plan(world, resolution=512, layers=["labels"])
    assert rs.label_ink(plain, {"water": True}) == rs.WATER_INK
    with pytest.raises(ValueError, match="water names"):
        rs.plan(world, resolution=512, layers=["rivers"],
                appearance={"layer_styles": {"rivers": {"water_color": "#3355aa"}}})
