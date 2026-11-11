"""Map furniture: every design draws, tiles agree, the SVG matches the sheet."""
import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from world import map_furniture as mf, render_studio as rs
from test_render_studio import world  # shared small saved-world fixture

NORTH = {"north": 70, "south": 40, "west": -20, "east": 40}


def _tiled_equals_whole(world_dir, layer, style, window=None, layers=()):
    plan = rs.plan(world_dir, resolution=512, layers=[*layers, layer], window=window,
                   appearance={"layer_styles": {layer: style}})
    source = rs.Source(world_dir)
    height = plan["resolution"]["height"]
    whole = rs.render_tile(source, plan, layer, rs.tile_grid(512, 512, height=height)[0])
    tiled = np.zeros_like(whole)
    cache = {}
    for tile in rs.tile_grid(512, 128, height=height):
        pixels = rs.render_tile(source, plan, layer, tile, cache=cache)
        tiled[tile["y"]:tile["y"] + tile["height"], tile["x"]:tile["x"] + tile["width"]] = pixels
    assert np.array_equal(whole, tiled), (layer, style)
    assert whole[..., 3].max() > 0, (layer, style)
    return whole


@pytest.mark.parametrize("layer,design", [(layer, design) for layer, designs in mf.DESIGNS.items()
                                          for design in designs])
def test_every_design_draws_the_same_whole_or_tiled(world, layer, design):
    style = {"design": design, "size": 1.5, "x": 50, "y": 50}
    if layer == "border":
        style = {"design": design, "inset": 3}
    _tiled_equals_whole(world, layer, style, NORTH if layer in ("border", "inset") else None,
                        layers=("rivers", "lakes", "biomes") if layer == "legend" else ())


def test_designs_differ(world):
    source = rs.Source(world)
    tile = rs.tile_grid(512)[0]
    for layer, designs in mf.DESIGNS.items():
        seen = set()
        for design in designs:
            plan = rs.plan(world, resolution=512, layers=["rivers", "biomes", layer],
                           appearance={"layer_styles": {layer: {"design": design}}})
            seen.add(rs.render_tile(source, plan, layer, tile).tobytes())
        assert len(seen) == len(designs), layer


def test_scale_is_true_at_the_sheet_centre_latitude(world):
    whole = rs.plan(world, resolution=1024, layers=["scale_bar"])
    north = rs.plan(world, resolution=1024, layers=["scale_bar"], window=NORTH)
    radius = rs.Source(world).radius_km
    assert mf.centre_latitude(whole) == 0
    assert mf.centre_latitude(north) == 55
    expected = 2 * math.pi * radius * 60 / 360 * math.cos(math.radians(55)) / 1024
    assert mf.km_per_pixel(north, radius) == pytest.approx(expected)
    distance, pixels = mf.scale_length(north, radius, "km", 300)
    assert pixels * mf.km_per_pixel(north, radius) == pytest.approx(distance)
    words = [op["text"] for op in mf.operations(north, rs.Source(world), "scale_bar", {})
             if op["kind"] == "text"]
    assert "Scale true at 55°N" in words


def test_legend_lists_only_what_the_sheet_shows(world):
    source = rs.Source(world)
    bare = rs.plan(world, resolution=512, layers=["ocean", "legend"])
    assert not bare["layers"][-1]["available"]
    shown = rs.plan(world, resolution=512, layers=["ocean", "rivers", "contours", "legend"])
    labels = [entry["label"] for entry in mf.legend_entries(shown, source)]
    assert "River" in labels and any(label.startswith("Contour every") for label in labels)
    assert "Road" not in labels and "Lake" not in labels
    # Only what falls inside the sheet's own window is keyed.
    towns = rs.plan(world, resolution=512, layers=["ocean", "settlements", "legend"])
    assert {"Capital", "Town"} <= {entry["label"] for entry in mf.legend_entries(towns, source)}
    empty = rs.plan(world, resolution=512, layers=["ocean", "settlements", "legend"],
                    window={"north": -10, "south": -60, "west": 100, "east": 170})
    assert not {"Capital", "Town"} & {entry["label"] for entry in mf.legend_entries(empty, source)}


@pytest.mark.parametrize("design", mf.DESIGNS["inset"])
def test_inset_outlines_the_sheet_only_when_it_shows_part_of_the_world(world, design):
    source = rs.Source(world)

    def marked(window):
        plan = rs.plan(world, resolution=512, layers=["inset"], window=window,
                       appearance={"layer_styles": {"inset": {"design": design}}})
        return any(op.get("stroke") == mf.LOCATOR_INK for op in mf.operations(plan, source, "inset", {}))

    assert not marked(None)
    assert marked(NORTH)
    assert marked({"north": 51, "south": 50, "west": 10, "east": 11})


def test_cartouche_takes_the_world_name_and_the_authors_words(world):
    source = rs.Source(world)
    plan = rs.plan(world, resolution=512, layers=["cartouche"], appearance={"layer_styles": {
        "cartouche": {"subtitle": "  A  survey ", "author": "Me", "date": "Year 9"}}})
    words = [op["text"] for op in mf.operations(plan, source, "cartouche", {}) if op["kind"] == "text"]
    assert words[0] == mf.world_title(source)
    assert words[1:] == ["A survey", "Me", "Year 9"]


@pytest.mark.parametrize("style", [
    {"compass": {"design": "rococo"}}, {"labels": {"design": "simple"}},
    {"scale_bar": {"title": "x"}}, {"cartouche": {"title": "a" * 121}},
    {"cartouche": {"title": "line\nbreak"}}, {"legend": {"columns": 3}},
    {"border": {"inset": 40}}, {"legend": {"inset": 2}},
])
def test_furniture_styles_are_bounded(world, style):
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, appearance={"layer_styles": style})


def test_bundle_carries_furniture_svg_matching_its_layers(world, tmp_path):
    layers = ["ocean", "land", "rivers", "border", "scale_bar", "compass", "inset", "legend", "cartouche"]
    manifest = rs.render(world, str(tmp_path / "bundle"), resolution=512, layers=layers,
                         appearance={"layer_styles": {"cartouche": {"title": "The <Isles> & Seas"}}})
    assert manifest["furniture_svg"] == "furniture.svg"
    root = ET.parse(tmp_path / "bundle" / "furniture.svg").getroot()
    groups = [group.get("data-layer") for group in root if group.tag.endswith("g")]
    assert groups == ["border", "scale_bar", "compass", "inset", "legend", "cartouche"]
    texts = [node.text for node in root.iter() if node.tag.endswith("text")]
    assert "The <Isles> & Seas" in texts
    assert "furniture.svg" in (tmp_path / "bundle" / "README.txt").read_text()


def test_bundle_sheet_pdf_keeps_furniture_text_selectable(world, tmp_path):
    from pypdf import PdfReader
    layers = ["ocean", "land", "scale_bar", "cartouche", "vignette"]
    manifest = rs.render(world, str(tmp_path / "bundle"), resolution=512, layers=layers,
                         appearance={"layer_styles": {"cartouche": {"title": "Northmarch"}}})
    assert manifest["sheet_pdf"] == "sheet.pdf"
    page = PdfReader(str(tmp_path / "bundle" / "sheet.pdf")).pages[0]
    assert float(page.mediabox.width) == pytest.approx(512 * 72 / 300, abs=.5)
    words = page.extract_text()
    assert "Northmarch" in words and "Scale true at" in words
    bare = rs.render(world, str(tmp_path / "bare"), resolution=512, layers=["ocean", "land"])
    assert "sheet_pdf" not in bare


def test_the_plan_says_where_each_placed_piece_stands_for_dragging(world):
    """The preview's drag frames come from the plan: each piece's box and the
    anchor its position names, after the frame kept it inside the sheet."""
    plan = rs.plan(world, resolution=512, layers=["land", "compass", "legend", "border"],
                   appearance={"layer_styles": {"compass": {"x": 100, "y": 50}}})
    extents = plan["furniture_extents"]
    assert "border" not in extents, "the border is the frame, not a piece"
    compass = extents["compass"]
    left, top, right, bottom = compass["box"]
    assert 0 <= left < right <= 100 and 0 <= top < bottom <= 100
    # Asked for the very edge, it settled inside: the drag starts from there.
    assert compass["anchor"][0] < 100 and left <= compass["anchor"][0] <= right
    assert compass["anchor"][1] == pytest.approx(50, abs=.1)
    # The drawn compass covers the box the plan reported.
    pixels = rs.render_tile(rs.Source(world), plan, "compass",
                            rs.tile_grid(512, 512, height=plan["resolution"]["height"])[0])
    ys, xs = np.nonzero(pixels[..., 3])
    width, height = plan["resolution"]["width"], plan["resolution"]["height"]
    assert xs.min() / width * 100 >= left - 1 and xs.max() / width * 100 <= right + 1
    assert ys.min() / height * 100 >= top - 1 and ys.max() / height * 100 <= bottom + 1


def test_the_sheet_letters_its_own_words_in_the_interface_language(world):
    """Legend, the scale's note, its figures and the compass points follow the
    language the author reads CartoVox in; English when none is named."""
    layers = ["land", "rivers", "legend", "scale_bar", "compass"]

    def words(language):
        plan = rs.plan(world, resolution=2048, layers=layers, language=language)
        cache = {}
        return {op["text"] for layer in ("legend", "scale_bar", "compass")
                for op in mf.operations(plan, rs.Source(world), layer, cache) if op["kind"] == "text"}

    english, german = words(None), words("de")
    assert {"Legend", "River"} <= english
    assert any(word.startswith("Scale true at") for word in english)
    assert {"Legende", "Fluss"} <= german
    assert any(word.startswith("Maßstab gilt für") for word in german)
    grouped = [word for word in english if "," in word and word.replace(",", "").isdigit()]
    assert grouped, "a scale this wide has a figure in the thousands"
    assert {word.replace(",", ".") for word in grouped} <= german
    assert words("xx") == english, "an unknown language letters the sheet in English"


def test_a_legend_takes_the_authors_own_heading(world):
    plan = rs.plan(world, resolution=1024, layers=["land", "rivers", "legend"],
                   appearance={"layer_styles": {"legend": {"title": "Key to the  Map"}}})
    words = {op["text"] for op in mf.operations(plan, rs.Source(world), "legend", {})
             if op["kind"] == "text"}
    assert "Key to the Map" in words and "Legend" not in words
    with pytest.raises(ValueError, match="cartouche"):
        rs.plan(world, resolution=1024, layers=["legend"],
                appearance={"layer_styles": {"legend": {"subtitle": "No"}}})


def test_a_legend_leaves_out_the_rows_the_author_chose(world):
    source = rs.Source(world)
    layers = ["ocean", "rivers", "contours", "settlements", "legend"]
    whole = rs.plan(world, resolution=512, layers=layers)
    keys = [entry["key"] for entry in mf.legend_entries(whole, source)]
    assert {"rivers", "contours", "capital"} <= set(keys)
    assert set(keys) <= set(mf.LEGEND_ROWS)
    trimmed = rs.plan(world, resolution=512, layers=layers,
                      appearance={"layer_styles": {"legend": {"omit": ["contours", "rivers"]}}})
    assert trimmed["appearance"]["layer_styles"]["legend"]["omit"] == ["rivers", "contours"]
    left = [entry["key"] for entry in mf.legend_entries(trimmed, source)]
    assert left == [key for key in keys if key not in ("rivers", "contours")]
    words = {op["text"] for op in mf.operations(trimmed, source, "legend", {}) if op["kind"] == "text"}
    assert "River" not in words and "Capital" in words
    # Every row it can show is offered, each with the layer that draws it.
    rows = mf.catalog()["legend_rows"]
    assert [row["id"] for row in rows] == list(mf.LEGEND_ROWS)
    assert {row["layer"] for row in rows} <= {layer["id"] for layer in rs.LAYERS}
    with pytest.raises(ValueError, match="leaves out"):
        rs.plan(world, resolution=512, layers=layers,
                appearance={"layer_styles": {"legend": {"omit": ["dragons"]}}})
    with pytest.raises(ValueError, match="leaves out"):
        rs.plan(world, resolution=512, layers=layers,
                appearance={"layer_styles": {"rivers": {"omit": ["rivers"]}}})
