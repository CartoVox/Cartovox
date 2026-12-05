"""The vector map's wall-map recipe (board item DM2).

A tester printing her world as a 24 x 36 inch poster held it to a national
wall map: shaded relief over height tints, dense ranked names, roads and
rail, a legend, a graticule and insets. The promises held here are the ones
a print would show: one choice sets the whole look and leaves every layer
the author's; the relief is strong enough to read on paper whatever the
world's own relief; places are ranked by type and weight; a bigger sheet
holds more names without any two touching; the key carries a tint scale and
globes at print resolution, with nothing cut off.
"""
from __future__ import annotations

import io
import json
import os

import numpy as np
import pytest

from world import vector_map as vm

COLUMNS, ROWS = 288, 144


def _fields(relief: float = 1.0):
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False) + np.pi / COLUMNS
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    # One broad continent with a sharp range down its middle and a plain
    # round it; the sea floor deepening away from the coast.
    plain = 900.0 * np.cos(lat2d * 1.4) * np.cos((lon2d - 0.3) * 0.8) - 250.0
    ridge = 4200.0 * np.exp(-((lon2d - 0.3) / 0.06) ** 2) * np.exp(-(lat2d / 0.7) ** 2)
    elevation = np.where(plain > 0, plain * relief + ridge * relief, plain * 4.0).astype(np.float32)
    land = elevation > 0.0
    realm = np.where(land, (lon2d > 0.3).astype(np.int16), -1).astype(np.int16)
    lake = np.zeros_like(land)
    return {"elevation": elevation, "biome_id": np.where(land, 5, 0).astype(np.int16),
            "realm": realm, "land": land, "lake": lake, "salt_pan": np.zeros_like(lake),
            "drainage_km2": np.zeros_like(elevation), "is_river": np.zeros_like(lake)}


def _make_world(directory, relief: float = 1.0):
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **_fields(relief))
    (directory / "world_config.json").write_text(json.dumps({"seed": 3, "radius_km": 6100.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "equirectangular", "map_style": "natural"}))
    (directory / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": "realm_1", "name": "Westreach"}, {"id": "realm_2", "name": "Eastmarch"}]}))
    rng = np.random.default_rng(4)
    land = _fields(relief)["elevation"] > 0
    rows, cols = np.nonzero(land)
    picks = rng.choice(len(rows), 260, replace=False)
    towns = [{"row": int(rows[i]), "col": int(cols[i]), "suitability": float(rng.random())}
             for i in picks]
    (directory / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 60, "col": 140, "suitability": 1.0},
                    {"row": 80, "col": 170, "suitability": 0.9}],
        "secondary_centres": [{"row": 70, "col": 120, "suitability": 0.8},
                              {"row": 66, "col": 180, "suitability": 0.7}],
        "towns": towns,
        "mountain_ranges": [{"rank": 1, "max_elev_m": 4500.0, "summit": {"row": 72, "col": 150}}],
        "names": {
            "world": "Wallmark",
            "cities": {"C1": "Highseat", "C2": "Lowseat", "s1": "Midford", "s2": "Eastford",
                       **{f"t{i + 1}": f"Town{i + 1:03d}" for i in range(len(towns))}},
            "ocean_sites": [{"row": 110, "col": 40, "name": "Great Deep"}],
            "peak_sites": [{"id": "S1", "row": 40, "col": 150, "name": "Ironhorn", "height_m": 4100}],
        },
    }))
    return str(directory)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return _make_world(tmp_path_factory.mktemp("wall_world"))


def _labels(document, under=None):
    found = []

    def walk(layer, inside):
        inside = inside or under is None or layer.label == under
        if inside:
            found.extend(item for item in layer.items if isinstance(item, vm.Label))
        for sub in layer.sublayers:
            walk(sub, inside)
    for layer in document.layers:
        walk(layer, False)
    return found


# -- the recipe --------------------------------------------------------------

def test_one_choice_sets_the_wall_map_and_leaves_every_layer_to_the_author():
    wall = vm.clean_options(style="wall", fmt="pdf")
    assert wall["style"] == "wall" and wall["layers"] == list(vm.WALL_LAYERS)
    for layer in ("land", "sea-depths", "shaded-relief", "lakes", "rivers", "coastline", "routes",
                  "railways", "realm-borders", "settlements", "labels", "graticule", "key", "frame"):
        assert layer in wall["layers"], layer
    assert wall["graticule_step"] == vm.WALL_GRATICULE_STEP
    # The author's own layers and spacing win; nothing is taken away.
    chosen = vm.clean_options(style="wall", layers="land,labels", graticule_step=5)
    assert chosen["layers"] == ["land", "labels"] and chosen["graticule_step"] == 5.0
    assert set(vm.WALL_LAYERS) <= set(vm.LAYER_IDS)
    # The standard sheet is as it was.
    standard = vm.clean_options()
    assert standard["style"] == "standard" and standard["layers"] == list(vm.DEFAULT_LAYERS)
    assert standard["graticule_step"] == vm.GRATICULE_STEP
    with pytest.raises(ValueError, match="wall map"):
        vm.clean_options(style="mural")


def test_the_setup_offers_the_recipe_with_the_same_layers():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="vector-map-style"' in html and 'value="wall"' in html
    script = (root / "web" / "map-exports.js").read_text(encoding="utf-8")
    start = script.index("const VECTOR_WALL_LAYERS = [")
    listed = script[start:script.index("];", start)]
    mirrored = [part.strip().strip("'") for part in listed.split("[", 1)[1].split(",") if part.strip()]
    assert mirrored == list(vm.WALL_LAYERS)


# -- relief ------------------------------------------------------------------

def _relief_strengths(directory, dpi=40.0):
    builder = vm._Builder(directory, vm.clean_options(size="poster-24x36", layers=["land", "shaded-relief"]))
    shade = builder.shaded_relief().items[0]
    columns, rows = shade.pixels(dpi)
    bands = list(shade.bands(columns, rows))
    strength = np.vstack([band[1] for band in bands])
    lit = np.vstack([band[2] for band in bands])
    return builder, strength, lit


def test_the_relief_reads_on_a_wall_poster_and_leaves_the_plains_clear(world):
    builder, strength, lit = _relief_strengths(world)
    land = strength > 0
    assert land.mean() > 0.05
    values = strength[land]
    # DM2 measured a saved world's relief at median 4, p90 19, p99 48 of 255:
    # gone on paper. Mountains now carry a strong shadow and a clear light.
    assert np.percentile(values, 99) >= 150
    assert values.max() >= 0.9 * vm.RELIEF_SHADOW_MAX * 255
    assert (~lit & land).any() and (lit & land).any()
    # The shadow falls away from the north-west light: on the range's
    # south-east faces, the light on its north-west ones.
    tone = builder.relief_tone()
    ridge_row = ROWS // 2
    crest = int(np.argmax(builder.source.elevation[ridge_row]))
    assert tone[ridge_row, crest + 2] < -0.3 and tone[ridge_row, crest - 2] > 0.15
    # The plain far from the range stays near clear.
    plain = builder.source.elevation[ridge_row, crest + 40]
    assert 0 < plain < 1000 and abs(float(tone[ridge_row, crest + 40])) < 0.1


def test_the_relief_is_as_strong_on_a_world_of_low_hills(world, tmp_path):
    gentle = _make_world(tmp_path, relief=0.2)
    _builder, strong, _lit = _relief_strengths(world)
    _builder, soft, _lit = _relief_strengths(gentle)
    for q in (90, 99):
        a, b = np.percentile(strong[strong > 0], q), np.percentile(soft[soft > 0], q)
        assert abs(a - b) <= 0.15 * a, (q, a, b)


# -- tints, names and key ----------------------------------------------------

@pytest.fixture(scope="module")
def poster(world):
    return vm.build_vector_map(world, size="poster-24x36", style="wall", fmt="pdf")


def test_height_tints_are_the_wall_maps_and_keyed_as_a_scale(poster):
    fills = {item.fill for item in vm.walk_items(poster.layers) if isinstance(item, vm.Area)}
    assert {colour for _low, colour in vm.WALL_LAND_BANDS[:4]} <= fills
    assert {colour for _low, colour in vm.WALL_SEA_BANDS[-2:]} <= fills
    texts = {label.text for label in _labels(poster)}
    assert {"Height and depth", vm.SEA_CAPTION, vm.LAND_CAPTION, "0", "1\u2009000"} <= texts
    sea, land = [label for label in _labels(poster) if label.text in (vm.SEA_CAPTION, vm.LAND_CAPTION)]
    builder = vm._Builder.__new__(vm._Builder)
    builder.wall = True
    sea_end = sea.x + builder._text_width(sea.text, sea.size)
    land_start = land.x - builder._text_width(land.text, land.size)
    assert sea_end < land_start, "the two captions never overlap"


def test_places_are_ranked_by_size_and_weight_and_every_name_has_its_edge(poster):
    names = {label.text: label for label in _labels(poster, "Settlement names")}
    capital, city, town = names["Highseat"], names["Midford"], next(
        label for text, label in names.items() if text.startswith("Town"))
    assert capital.bold and not city.bold and not town.bold
    assert capital.size > city.size > town.size >= 6.0
    for label in _labels(poster, "Labels"):
        if label.text != "WALLMARK":
            assert label.halo == vm.WALL_TEXT_HALO
    summits = [label.text for label in _labels(poster, "Summits")]
    assert f"Ironhorn {vm._format_metres(4100)}" in summits and vm._format_metres(4500) in summits


def _boxes(world, size):
    """Every point name the wall map set, as the boxes it was placed in."""
    builder = vm._Builder(world, vm.clean_options(size=size, style="wall", fmt="pdf"))
    document = builder.build()
    names = [label for label in _labels(document, "Settlement names")]
    boxes = []
    for label in names:
        width = builder._text_width(label.text, label.size, bold=label.bold)
        left = {"start": label.x, "end": label.x - width}.get(label.anchor, label.x - width / 2)
        boxes.append((left, label.y - label.size * 0.72, left + width, label.y + label.size * 0.25))
    return document, boxes


def test_a_bigger_sheet_holds_more_names_and_none_touch(world):
    small, small_boxes = _boxes(world, "a3")
    large, large_boxes = _boxes(world, "poster-24x36")
    assert len(large_boxes) >= 1.5 * len(small_boxes) > 0
    for boxes in (small_boxes, large_boxes):
        boxes = np.array(boxes)
        for index, (x0, y0, x1, y1) in enumerate(boxes):
            others = np.delete(boxes, index, axis=0)
            overlap = ((others[:, 0] < x1 - 0.01) & (others[:, 2] > x0 + 0.01)
                       & (others[:, 1] < y1 - 0.01) & (others[:, 3] > y0 + 0.01))
            assert not overlap.any()
    # A town whose name found no room is not left as an anonymous dot.
    marks = [item for layer in large.layers if layer.label == "Settlements"
             for sub in layer.sublayers if sub.label == "Towns" for item in sub.items]
    named = {label.text for label in _labels(large, "Settlement names")}
    assert marks and all(mark.label in named for mark in marks)


def test_the_graticule_is_numbered_round_the_edge_inside_the_frame(poster, world):
    builder = vm._Builder(world, vm.clean_options(size="poster-24x36", style="wall", fmt="pdf"))
    edge = [label for label in _labels(poster, "Graticule labels")]
    texts = {label.text for label in edge}
    assert {"15°E", "15°W", "0°", "30°N", "60°S"} <= texts
    left, top, width, height = builder.box
    pad = builder.frame_pad()
    assert poster.height_pt == pytest.approx(builder.height)  # an exact sheet is never grown
    for label in edge:
        assert left - pad < label.x < left + width + pad
        assert not (left < label.x < left + width and top < label.y < top + height) or label.anchor in ("start", "end")


def test_globe_insets_are_print_resolution_discs_and_nothing_in_the_key_is_cut(poster):
    from PIL import Image
    globes = [item for item in vm.walk_items(poster.layers) if isinstance(item, vm.Picture)]
    assert [globe.label for globe in globes] == [
        "Globe: North pole", "Globe: Facing the sheet's centre", "Globe: South pole"]
    for globe in globes:
        assert globe.width == globe.height
        with Image.open(io.BytesIO(globe.png)) as picture:
            assert picture.size[0] == picture.size[1]
            assert picture.size[0] / (globe.width / 72.0) >= vm.PRINT_DPI
            pixels = np.asarray(picture.convert("RGBA"))
        n = pixels.shape[0]
        assert pixels[0, 0, 3] == 0 and pixels[n // 2, n // 2, 3] == 255
        assert globe.y + globe.height <= poster.height_pt and globe.x + globe.width <= poster.width_pt
    # Every name of the sheet lies on it whole.
    builder = vm._Builder.__new__(vm._Builder)
    builder.wall = True
    for label in _labels(poster):
        if label.path is not None:
            continue
        width = builder._text_width(label.text, label.size, bold=label.bold)
        left = {"start": label.x, "end": label.x - width}.get(label.anchor, label.x - width / 2)
        assert left >= 0 and left + width <= poster.width_pt, label.text
        assert label.y - label.size >= 0 and label.y + label.size * 0.3 <= poster.height_pt, label.text
    keys = {label.text for label in _labels(poster)}
    assert {"Realm capital", "City", "Town", "Summit, height in metres", "Realm border",
            "The world as a globe"} <= keys


def test_the_svg_keeps_the_halos_and_the_summit_marks(world):
    document = vm.build_vector_map(world, size="a3", style="wall")
    text = vm.to_svg(document)
    assert 'paint-order="stroke"' in text and f'stroke="{vm.WALL_TEXT_HALO}"' in text
    assert 'inkscape:label="Summits"' in text and 'inkscape:label="Graticule labels"' in text


def test_the_wall_poster_pdf_passes_the_print_shops_checks(world):
    from world import pdf_cmyk
    if not pdf_cmyk.available():
        pytest.skip(pdf_cmyk.UNAVAILABLE)
    result = vm.export_vector_map(world, fmt="pdf", size="poster-18x24", colour="cmyk", style="wall")
    facts = result["preflight"]
    assert facts["pages"] == 1 and facts["colour"] == "cmyk" and facts["fonts_embedded"]
    assert facts["style"] == "wall" and facts["relief"]
    assert facts["min_image_dpi"] >= vm.PRINT_DPI
    assert len(facts["images"]) == 4, "the relief and three globes"
    plan = vm.vector_map_plan(world, fmt="pdf", size="poster-18x24", colour="cmyk", style="wall")
    assert plan["predicted"]["style"] == "wall" and plan["measured"]["style"] == "wall"
    assert vm.vector_map_plan(world, fmt="pdf", size="poster-18x24", colour="cmyk")["measured"] is None
