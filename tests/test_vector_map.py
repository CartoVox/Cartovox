"""The layered vector map: a file an artist can open, edit and trust.

What is worth holding here is not "an SVG appears" but the promises the file
makes to the editor that opens it and to the author who asked for it:

* every layer is a real layer in Inkscape (and a named group elsewhere), with
  presentation attributes rather than a stylesheet and SVG 1.1 links;
* names are text, escaped, not markup;
* a point lands where the projection says it does, and nothing drawn crosses
  the sheet's seam, the double disk's equator or Mercator's edge;
* the PDF is paths and text, not a picture of the map;
* a projection that cannot be followed is named as such, not faked.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from world import vector_map as vm
from world.presentation import forward_fraction

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE = "http://www.inkscape.org/namespaces/inkscape"
XLINK = "http://www.w3.org/1999/xlink"
COLUMNS, ROWS = 144, 72


def _fields():
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False) + np.pi / COLUMNS
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    # A continent across the date line, a second one, a high range in each.
    elevation = (2600.0 * np.cos(lat2d * 1.6) * np.cos(lon2d - np.pi)
                 + 1800.0 * np.exp(-((lon2d + 0.8) ** 2 + (lat2d + 0.3) ** 2) * 6.0)
                 - 700.0).astype(np.float32)
    land = elevation > 0.0
    biome = np.where(land, ((np.abs(lat2d) * 5.0).astype(np.int16) % 6) + 3, 0).astype(np.int16)
    realm = np.where(land, (lon2d > 0).astype(np.int16), -1).astype(np.int16)
    lake = land & (np.hypot(lon2d - np.pi * 0.95, lat2d - 0.2) < 0.08)
    return {"elevation": elevation, "biome_id": biome, "realm": realm,
            "lake": lake, "salt_pan": np.zeros_like(lake),
            "drainage_km2": np.zeros_like(elevation), "is_river": np.zeros_like(lake)}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("vector_world")
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **_fields())
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "robinson", "map_style": "natural"}))
    (directory / "world_lore.json").write_text(json.dumps({"realms": [
        {"id": "realm_1", "name": "The <West> & Co"}, {"id": "realm_2", "name": "Eastmarch"}]}))
    (directory / "world_summary.json").write_text(json.dumps({
        "cradles": [{"row": 30, "col": 70, "suitability": 1.0},
                    {"row": 34, "col": 4, "suitability": 0.9}],
        "secondary_centres": [{"row": 26, "col": 100, "suitability": 0.8}],
        "towns": [{"row": 30 + i % 5, "col": 60 + 3 * i, "suitability": 0.5} for i in range(10)],
        "places_of_power": [{"lat": 10.0, "lon": 175.0, "name": "Well"}],
        "names": {
            "world": "Rock & <Roll>",
            "cities": {"C1": "Harrow & Moot", "C2": "Seamward <Gate>", "s1": "Quill\"s End",
                       **{f"t{i + 1}": f"Town {i + 1}" for i in range(10)}},
            "powers": {"P1": "The Well of <Echoes>"},
            "ocean_sites": [{"row": 60, "col": 30, "name": "Grey & Deep"}],
        },
    }))
    return str(directory)


def _svg(world, **options):
    document = vm.build_vector_map(world, **options)
    text = vm.to_svg(document)
    return document, text, ET.fromstring(text.encode("utf-8"))


def test_layers_are_inkscape_layers_with_plain_attributes_and_svg11_links(world):
    _document, text, root = _svg(world, layers=list(vm.LAYER_IDS))
    assert root.get("version") == "1.1"
    assert re.fullmatch(r"[0-9.]+mm", root.get("width")) and root.get("viewBox").startswith("0 0 ")
    for prefix in ('xmlns:inkscape=', 'xmlns:sodipodi=', 'xmlns:xlink='):
        assert prefix in text
    assert "<style" not in text and "class=" not in text
    layers = [g for g in root if g.tag == f"{{{SVG_NS}}}g"]
    names = [g.get(f"{{{INKSCAPE}}}label") for g in layers]
    assert all(g.get(f"{{{INKSCAPE}}}groupmode") == "layer" for g in layers)
    for expected in ("Ocean", "Sea depths", "Land by elevation", "Coastline",
                     "Realm borders", "Graticule", "Settlements", "Labels", "Frame"):
        assert expected in names
    # Bottom to top in the order the layers are listed.
    order = [layer_id for layer_id in vm.LAYER_IDS]
    assert names.index("Ocean") < names.index("Land by elevation") < names.index("Labels")
    assert len(order) == len(set(order))
    ids = [node.get("id") for node in root.iter() if node.get("id")]
    assert len(ids) == len(set(ids)), "every id is unique"
    assert all(re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", ident) for ident in ids)
    # Filled shapes carry their paint on the element, not in CSS.
    paths = [p for p in root.iter(f"{{{SVG_NS}}}path") if p.get("fill") not in (None, "none")]
    assert paths and all(p.get("fill").startswith("#") for p in paths)
    # A name set along a line links with both xlink:href and href.
    text_paths = list(root.iter(f"{{{SVG_NS}}}textPath"))
    for element in text_paths:
        assert element.get(f"{{{XLINK}}}href") == element.get("href")
    settlement = next(g for g in layers if g.get(f"{{{INKSCAPE}}}label") == "Settlements")
    sublayers = [g.get(f"{{{INKSCAPE}}}label") for g in settlement if g.tag == f"{{{SVG_NS}}}g"]
    assert sublayers[:2] == ["Capitals", "Cities"]


def test_vector_preview_reads_the_sheet_without_writing_a_file(world):
    from studio_routes.world_exports import get_vector_map_plan
    folder = Path(world) / "exports"
    before = set(folder.glob("*"))
    preview = get_vector_map_plan("w", str(world), {"preview": ["1"]}, {})
    assert preview.status == 200 and b"<svg" in preview.body
    assert preview.content_type == "application/octet-stream"
    assert set(folder.glob("*")) == before


def test_names_are_escaped_text(world):
    _document, text, root = _svg(world)
    words = {"".join(node.itertext()) for node in root.iter(f"{{{SVG_NS}}}text")}
    assert "Rock & <Roll>" in words
    assert "Harrow & Moot" in words and "Seamward <Gate>" in words
    assert "Rock &amp; &lt;Roll&gt;" in text
    assert root.find(f"{{{SVG_NS}}}title").text.startswith("Rock & <Roll>")


def test_a_place_lands_where_the_projection_says(world):
    for projection in ("equirectangular", "equal-earth", "robinson", "mollweide", "mercator", "gott"):
        builder = vm._Builder(world, vm.clean_options(projection=projection))
        left, top, width, height = builder.box
        for lon, lat in ((0.0, 0.0), (120.0, 35.0), (-150.0, -50.0)):
            fx, fy = forward_fraction(projection, lon, lat)
            x, y = builder.lens.point(lon, lat)
            assert math.isclose(x, left + float(fx) * width, abs_tol=1e-6)
            assert math.isclose(y, top + float(fy) * height, abs_tol=1e-6)


def test_a_turned_sheet_moves_the_seam_and_splits_lines_on_it():
    lens = vm.Lens("equirectangular", 0.0, (0.0, 0.0, 360.0, 180.0), 0.0)
    line = np.array([[170.0, 10.0], [-170.0, 12.0]])       # crosses the date line
    pieces = lens.cut_line(line)
    assert len(pieces) == 2
    assert {round(abs(float(piece[:, 0][np.argmax(np.abs(piece[:, 0]))])), 6) for piece in pieces} == {180.0}
    # Turned so 90°E is the centre: the same line is whole, and one crossing
    # the new seam at -90° is cut.
    turned = vm.Lens("equirectangular", 90.0, (0.0, 0.0, 360.0, 180.0), 0.0)
    assert len(turned.cut_line(line)) == 1
    assert len(turned.cut_line(np.array([[-100.0, 0.0], [-80.0, 0.0]]))) == 2
    for piece in turned.cut_line(np.array([[-100.0, 0.0], [-80.0, 0.0]])):
        sheet = turned.to_sheet(piece)
        assert sheet[:, 0].min() >= -1e-6 and sheet[:, 0].max() <= 360.0 + 1e-6


def test_a_ring_across_the_seam_is_cut_without_losing_area():
    ring = np.array([[160.0, -10.0], [200.0, -10.0], [200.0, 10.0], [160.0, 10.0]])
    lens = vm.Lens("equirectangular", 0.0, (0.0, 0.0, 360.0, 180.0), 0.0)
    pieces = lens.cut_ring(ring)
    assert len(pieces) == 2
    areas = sorted(abs(vm.signed_area(piece)) for piece in pieces)
    assert areas == pytest.approx([400.0, 400.0])
    assert all(-180.0 <= piece[:, 0].min() and piece[:, 0].max() <= 180.0 for piece in pieces)


def test_nothing_crosses_the_double_disk_or_leaves_mercator(world):
    document = vm.build_vector_map(world, projection="gott", layers=["land", "coastline", "graticule"])
    left, top, width, height = vm._Builder(world, vm.clean_options(projection="gott")).box
    middle = left + width / 2
    for layer in document.layers:
        for item in layer.items:
            for points in getattr(item, "rings", []) + getattr(item, "lines", []):
                assert points[:, 0].max() <= middle + 0.5 or points[:, 0].min() >= middle - 0.5
    document = vm.build_vector_map(world, projection="mercator", layers=["land", "rivers", "graticule"])
    builder = vm._Builder(world, vm.clean_options(
        projection="mercator", layers=["land", "rivers", "graticule"]))
    left, top, width, height = builder.box
    for layer in document.layers:
        for item in layer.items:
            for points in getattr(item, "rings", []) + getattr(item, "lines", []):
                assert points[:, 1].min() >= top - 0.5 and points[:, 1].max() <= top + height + 0.5


def test_land_can_be_bands_biomes_or_flat(world):
    def land_layer(mode):
        document = vm.build_vector_map(world, land=mode, layers=["land"])
        return document.layers[0]
    bands = land_layer("bands")
    assert len(bands.items) >= 3 and bands.items[0].label == "Land"
    assert all(item.label.startswith("Land above") for item in bands.items[1:])
    biomes = land_layer("biomes")
    assert biomes.sublayers and biomes.sublayers[0].label == "Biomes"
    assert len(biomes.sublayers[0].items) >= 2
    flat = land_layer("flat")
    assert len(flat.items) == 1 and not flat.sublayers


@pytest.mark.parametrize("projection,face_count", [("cahill", 8), ("waterman", 32)])
def test_butterfly_rings_and_lines_stay_on_the_viewers_net(world, projection, face_count):
    builder = vm._Builder(world, vm.clean_options(
        projection=projection, layers=["ocean", "land", "coastline", "graticule"]))
    document = builder.build()
    assert document.projection == projection and not document.fallback
    assert "butterfly" in document.description
    lens = builder.lens
    assert len(lens.outline_rings()) == face_count
    left, top, width, height = lens.box
    for lon, lat in ((5, 4), (-81, 28), (125, -29), (5, 82)):
        x, y = lens.point(lon, lat)
        fx, fy = forward_fraction(projection, lon, lat)
        assert ((x - left) / width, (y - top) / height) == pytest.approx((float(fx), float(fy)))
    assert {layer.label for layer in document.layers} == {
        "Ocean", "Land by elevation", "Coastline", "Graticule",
    }
    outlines = lens.outline_rings()
    assert 0 < len(lens.butterfly_edges()) < sum(len(outline) for outline in outlines)

    def inside_face(path, outline):
        edge = np.roll(outline, -1, axis=0) - outline
        delta = path[:, None, :] - outline
        distance = (edge[:, 0] * delta[..., 1] - edge[:, 1] * delta[..., 0])
        distance /= np.linalg.norm(edge, axis=1)
        # OpenCV's polyline simplifier rounds vertices to float32.
        return (distance >= -1e-4).all() or (distance <= 1e-4).all()

    for layer in document.layers:
        for item in layer.items:
            for path in getattr(item, "rings", []) + getattr(item, "lines", []):
                assert any(inside_face(path, outline) for outline in outlines), (projection, layer.label)


def test_the_sea_chart_keeps_the_waterman_view_and_uses_saved_sounding_depths(world, monkeypatch):
    from world import feature_routes
    from world.pdf_preflight import inspect_pdf
    from world.pdf_cmyk import available

    def routes(*_args):
        return [
            {"kind": "road", "roles": ["C1", "t1"], "path": [[30, 70], [30, 64]]},
            {"kind": "sea_lane", "roles": ["C1", "C2"], "path": [[38, 75], [38, 90], [35, 100]]},
        ]

    monkeypatch.setattr(feature_routes, "saved_routes", routes)
    assert vm.sheet_projection(world, vm.clean_options(style="sea-chart"))["projection"] == "cahill"
    options = {"size": "poster-24x36", "style": "sea-chart", "projection": "waterman", "lang": "fr"}
    assert vm.clean_options(**options)["layers"] == list(vm.SEA_CHART_LAYERS)
    builder = vm._Builder(world, vm.clean_options(**options))
    document = builder.build()
    assert document.projection == "waterman"
    layers = {layer.label: layer for layer in document.layers}
    assert "Land" in layers and "Settlements" not in layers
    assert len(layers["Routes maritimes"].items) == 1
    assert "Harrow & Moot" in {item.label for item in layers["Ports"].items if isinstance(item, vm.Mark)}
    assert any(item.text.startswith("Carte marine de ") for item in layers["Labels"].items)
    assert any("Rose des vents" in layer.label for layer in layers["Key"].sublayers)
    soundings = layers["Sondes"].items
    assert soundings
    left, top, width, height = builder.box
    for item in soundings:
        lon, lat, valid = builder.lens.inverse(np.array([(item.x - left) / width]),
                                               np.array([(item.y - top) / height]))
        assert valid[0]
        r, c = int((90 - lat[0]) * ROWS / 180), int((lon[0] + 180) * COLUMNS / 360) % COLUMNS
        assert not builder.source.lake[r, c] and builder.source.land_elevation[r, c] <= 0
        assert int(item.text) == max(1, round(-float(builder.source.elevation[r, c])))
    if available():
        result = vm.export_vector_map(world, **options, fmt="pdf", colour="cmyk")
        facts = inspect_pdf(result["path"])
        assert facts["page_in"] == [36.0, 24.0]
        assert facts["pages"] == 1 and facts["colour"] == "cmyk" and facts["fonts_embedded"]
        assert facts["output_intent"]["components"] == 4


def test_the_world_projection_is_the_default(world):
    document = vm.build_vector_map(world, layers=["land"])
    assert document.projection == "robinson"


def test_the_pdf_is_paths_and_text_not_a_picture(world):
    pypdf = pytest.importorskip("pypdf")
    document = vm.build_vector_map(world, layers=list(vm.DEFAULT_LAYERS))
    data = vm.to_pdf(document)
    reader = pypdf.PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1
    page = reader.pages[0]
    resources = page.get("/Resources") or {}
    xobjects = resources.get("/XObject") or {}
    images = [name for name, ref in xobjects.items() if ref.get_object().get("/Subtype") == "/Image"]
    assert images == [], "the map is drawn, not placed as an image"
    content = page.get_contents().get_data()
    assert re.search(rb"\sf\*?\s|\sf\s", content), "filled paths"
    assert b" l\n" in content or b" l " in content
    assert b"BT" in content, "text objects"
    fonts = resources.get("/Font") or {}
    assert fonts, "names are set in an embedded font"
    assert "Rock" in page.extract_text()
    width = float(page.mediabox.width)
    assert width == pytest.approx(document.width_pt, abs=1.0)


def test_a_print_pdf_sits_its_sheet_in_bleed_with_crop_marks_and_press_boxes(world):
    pypdf = pytest.importorskip("pypdf")
    from world.pdf_atlas import BLEED_MM, SLUG_MM
    result = vm.export_vector_map(world, fmt="pdf", layers="land,frame", edges="bleed")
    assert result["path"].endswith("vector_map-print.pdf") and result["edges"] == "bleed"
    page = pypdf.PdfReader(result["path"]).pages[0]
    document = vm.build_vector_map(world, layers=["land", "frame"])
    mm = 72.0 / 25.4
    slug, bleed = SLUG_MM * mm, BLEED_MM * mm
    # The page is the sheet grown on every side; the trim is the sheet itself.
    assert float(page.mediabox.width) == pytest.approx(document.width_pt + 2 * slug, abs=0.5)
    trim = [float(value) for value in page.trimbox]
    assert trim == pytest.approx([slug, slug, slug + document.width_pt, slug + document.height_pt], abs=0.5)
    assert [float(value) for value in page.bleedbox] == pytest.approx(
        [trim[0] - bleed, trim[1] - bleed, trim[2] + bleed, trim[3] + bleed], abs=0.5)
    # The crop marks are hairlines, as the bound atlas draws them.
    content = page.get_contents().get_data()
    assert content.count(b"0.25 w") >= 1
    # An SVG is a drawing: it has no bleed, and asking for one changes nothing.
    assert vm.clean_options(fmt="svg", edges="bleed")["edges"] == "margins"
    with pytest.raises(ValueError, match="margins or bleed"):
        vm.clean_options(fmt="pdf", edges="crop")


def test_sizes_and_options_are_checked():
    with pytest.raises(ValueError, match="SVG or PDF"):
        vm.clean_options(fmt="png")
    with pytest.raises(ValueError, match="elevation bands"):
        vm.clean_options(land="texture")
    with pytest.raises(ValueError, match="Unknown vector layers"):
        vm.clean_options(layers="land,heraldry")
    with pytest.raises(ValueError, match="A4"):
        vm.clean_options(size="b5")
    with pytest.raises(ValueError, match="Unknown projection"):
        vm.clean_options(projection="no-such-projection")
    cleaned = vm.clean_options(layers="labels,land", centre_lon=370)
    assert cleaned["layers"] == ["land", "labels"], "layers keep the drawing order"
    assert cleaned["centre_lon"] == pytest.approx(10.0)


def test_the_sheet_is_sized_to_the_paper_and_stays_small(world):
    small = vm.build_vector_map(world, size="a4", layers=list(vm.LAYER_IDS))
    large = vm.build_vector_map(world, size="a1", layers=list(vm.LAYER_IDS))
    assert small.width_mm == pytest.approx(297.0) and large.width_mm == pytest.approx(841.0)
    assert small.height_mm < small.width_mm
    for document in (small, large):
        size = len(vm.to_svg(document).encode("utf-8"))
        assert size < 1_500_000, size


def test_export_writes_the_file_under_exports(world):
    result = vm.export_vector_map(world, fmt="svg", layers="land,coastline")
    assert result["path"].endswith(os.path.join("exports", "vector_map.svg"))
    assert result["content_type"] == "image/svg+xml"
    assert os.path.getsize(result["path"]) == result["bytes"]
    result = vm.export_vector_map(world, fmt="pdf", layers="land")
    assert result["path"].endswith("vector_map.pdf")
    with open(result["path"], "rb") as handle:
        assert handle.read(5) == b"%PDF-"


def test_the_flat_sheet_escapes_names_and_keeps_places_when_redrawn(world):
    """The generation-time sheet (vectors/world_map.svg) wrote city, power and
    world names raw, so one ampersand made the file unreadable, and a redraw
    from saved fields dropped every capital, road and place of power."""
    from world.upsample import render_saved_svg
    path = render_saved_svg(world)
    text = open(path, encoding="utf-8").read()
    root = ET.fromstring(text.encode("utf-8"))
    words = {"".join(node.itertext()) for node in root.iter(f"{{{SVG_NS}}}text")}
    assert "Harrow & Moot" in words and "The Well of <Echoes>" in words
    assert "— ROCK & <ROLL> —" in words
    settlements = root.findall(f".//{{{SVG_NS}}}g[@id='layer-settlements']/{{{SVG_NS}}}circle")
    powers = root.findall(f".//{{{SVG_NS}}}g[@id='layer-places-of-power']/{{{SVG_NS}}}polygon")
    assert len(settlements) == 2 and len(powers) == 1
    assert 'xmlns:xlink="http://www.w3.org/1999/xlink"' in text


def test_the_pdf_embeds_only_a_font_that_ships_with_cartovox(world):
    """A system font's embedding terms are its vendor's; the PDF carries DejaVu only."""
    import re
    import zlib
    data = vm.to_pdf(vm.build_vector_map(world))
    fonts = set(re.findall(rb"/BaseFont /([A-Za-z0-9+\-]+)", data))
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            fonts |= set(re.findall(rb"/BaseFont /([A-Za-z0-9+\-]+)", zlib.decompress(stream)))
        except zlib.error:
            pass
    names = {name.split(b"+", 1)[-1] for name in fonts}
    assert names and all(name.startswith(b"DejaVu") for name in names), names


def test_a_road_the_author_drew_is_on_the_vector_map_under_its_name(world, tmp_path):
    """The Sculptor's Road tool: a drawn road is a route like any other."""
    import shutil
    copy = tmp_path / "drawn_world"
    shutil.copytree(world, copy)
    (copy / "atlas_source.json").write_text(json.dumps({
        "schema_version": 2,
        "civilization": {"cradles": [{"row": 30, "col": 70}, {"row": 34, "col": 4}],
                         "secondary": [{"row": 26, "col": 100}]},
        "settlement": {
            "roads": [[[30, 70], [28, 85], [26, 100]], [[30, 70], [31, 80], [30, 90]]],
            "road_class": ["spur", "trunk"], "road_ends": [["C1", "s1"], ["C1", ""]],
            "road_drawn": [None, "edit_road_kingsway"], "road_names": [None, None],
            "sea_lanes": []}}))
    document, text, _root = _svg(str(copy), layers=["routes"])

    def labels(layer):
        return [item.label for item in layer.items] + [
            label for sub in layer.sublayers for label in labels(sub)]

    routes = [label for layer in document.layers for label in labels(layer)]
    assert "Road: Harrow & Moot – Quill\"s End" in routes
    # Unnamed, it is called after the town it leaves.
    assert "Road: Road from Harrow & Moot" in routes
    assert "Road from Harrow &amp; Moot" in text


def test_railways_are_their_own_layer_with_ties_and_a_kind_has_its_own_symbol(world, tmp_path):
    """A railway is a line and its ties; a causeway is not drawn as a road."""
    import shutil
    copy = tmp_path / "rail_world"
    shutil.copytree(world, copy)
    (copy / "atlas_source.json").write_text(json.dumps({
        "schema_version": 2,
        "civilization": {"cradles": [{"row": 30, "col": 70}, {"row": 34, "col": 4}],
                         "secondary": [{"row": 26, "col": 100}]},
        "settlement": {
            "roads": [[[30, 70], [28, 85], [26, 100]], [[30, 70], [31, 80], [30, 90]]],
            "road_class": ["spur", "spur"], "road_kind": ["spur", "causeway"],
            "road_ends": [["C1", "s1"], ["C1", ""]],
            "road_drawn": [None, "edit_road_dyke"], "road_names": [None, "The Dyke"],
            "railways": [[[30, 70], [29, 85], [26, 100]]], "railway_class": ["mainline"],
            "railway_ends": [["C1", "s1"]], "railway_drawn": ["edit_rail_1"],
            "railway_names": ["Iron Way"], "sea_lanes": []}}))
    document, text, _root = _svg(str(copy), layers=["routes", "railways"])
    by_label = {layer.label: layer for layer in document.layers}
    rails = by_label["Railways"]
    lines = [item for item in rails.items if isinstance(item, vm.Lines)]
    assert [item.label for item in lines] == ["Railway: Iron Way", "Railway: Iron Way ties"]
    ties = lines[1]
    assert ties.cap == "butt" and ties.dash and ties.width > lines[0].width * 2
    causeway = next(item for item in by_label["Roads and sea lanes"].items
                    if item.label == "Road: The Dyke")
    assert causeway.stroke == vm.VECTOR_STYLE["causeway"][2]
    # Both layers carry a key naming what is on the sheet.
    assert 'stroke-linecap="butt"' in text and "Main line" in text and "Causeway" in text
    assert bytes(vm.to_pdf(document)[:5]) == b"%PDF-"


def test_a_world_without_railways_has_no_railway_layer(world):
    document, _text, _root = _svg(world)
    assert "Railways" not in [layer.label for layer in document.layers]


def _river_world(directory, through_lake=True):
    """A world with one named river along row 36: a lower stretch west of a
    lake, and the stretch above the lake east of it."""
    directory.mkdir()
    fields = _fields()
    fields["elevation"][20:52, :] = 400.0
    fields["lake"] = np.zeros_like(fields["lake"])
    fields["lake"][34:39, 44:56] = True
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **fields)
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "equirectangular", "map_style": "natural"}))
    (directory / "world_summary.json").write_text(json.dumps(
        {"names": {"world": "River World", "rivers": {"R1": "Long Water"}}}))

    def reach(identifier, first, last):
        return {"id": identifier, "start": {"column": first, "row": 36},
                "end": {"column": last, "row": 36}, "upstream_reaches": [], "downstream_reach": -1,
                "stream_order": 3, "length_km": 900.0, "mean_discharge_m3s": 400.0,
                "cells": [36 * COLUMNS + col for col in range(first, last - 1, -1)]}

    reaches = [reach(0, 43, 4), reach(1, 120, 57)]
    mains = [{"head": 36 * COLUMNS + 43, "mouth": 36 * COLUMNS + 4, "drainage_km2": 9e5},
             {"head": 36 * COLUMNS + 120, "mouth": 36 * COLUMNS + 57, "drainage_km2": 6e5}]
    courses = ([{"rank": 1, "main_rivers": [1, 0]}] if through_lake else
               [{"rank": 1, "main_rivers": [0]}, {"rank": 2, "main_rivers": [1]}])
    (directory / "hydrology_graph.json").write_text(json.dumps(
        {"river_reaches": reaches, "main_rivers": mains, "river_courses": courses}))
    return str(directory)


def _river_labels(world):
    builder = vm._Builder(world, vm.clean_options(projection="equirectangular"))
    layer = vm.Layer("river-names", "River names")
    builder._river_labels(layer)
    return builder, [item for item in layer.items if isinstance(item, vm.Label)]


def test_a_river_through_a_lake_is_named_above_and_below_it(tmp_path):
    joined = _river_world(tmp_path / "joined", through_lake=True)
    builder, labels = _river_labels(joined)
    assert [label.text for label in labels] == ["Long Water", "Long Water"]
    lake_x = builder.lens.point(-180.0 + 50.5 * 360.0 / COLUMNS, 0.0)[0]
    assert labels[0].x < lake_x < labels[1].x
    assert len({label.id for label in labels}) == 2
    # The stretch above the lake, a river of its own, is not named for it.
    _builder, labels = _river_labels(_river_world(tmp_path / "apart", through_lake=False))
    assert [label.text for label in labels] == ["Long Water"]


def test_the_saved_river_courses_are_read_once_per_graph_file(tmp_path):
    """The vector sheet reads the graph's river courses once per saved file,
    not once per sheet, and again once the file is replaced."""
    from world import hydrology_export
    joined = _river_world(tmp_path / "joined", through_lake=True)
    hydrology_export._course_reaches_at.cache_clear()
    for _ in range(3):
        _river_labels(joined)
    assert hydrology_export._course_reaches_at.cache_info().misses == 1
    graph = json.loads((tmp_path / "joined" / "hydrology_graph.json").read_text())
    graph["river_courses"] = [{"rank": 1, "main_rivers": [0]}, {"rank": 2, "main_rivers": [1]}]
    (tmp_path / "joined" / "hydrology_graph.json").write_text(json.dumps(graph))
    _builder, labels = _river_labels(joined)
    assert hydrology_export._course_reaches_at.cache_info().misses == 2
    assert [label.text for label in labels] == ["Long Water"]


def test_a_river_cut_to_the_papers_scale_is_drawn(tmp_path, monkeypatch):
    """drawn_reaches hands back a reach it cut to the paper's scale with its
    course as an array; the Rivers layer read it as a list (``or []``) and
    every vector export of a world with such a river failed."""
    from world import river_display
    world = _river_world(tmp_path / "cut")
    builder = vm._Builder(world, vm.clean_options(projection="equirectangular"))
    course = np.column_stack([np.arange(120.0, 57.0, -1.0), np.full(63, 36.0)])
    builder._reaches = [{"id": 1, "stream_order": 3, "geometry_xy": course,
                         "upstream_reaches": [], "downstream_reach": -1}]
    monkeypatch.setattr(river_display, "drawn_reaches", lambda reaches, *a, **k: list(reaches))
    assert builder.rivers().items


def test_story_pins_are_drawn_with_their_icons_in_the_svg_and_the_pdf(world, tmp_path):
    import shutil
    from world.pin_icons import path as icon_path
    copy = tmp_path / "pinned_world"
    shutil.copytree(world, copy)
    (copy / "overrides.json").write_text(json.dumps({"custom_pois": [
        {"id": "keep", "name": "Drowned <Keep>", "lat": 20.0, "lon": -60.0,
         "icon": "castle", "colour": "#6CC4FF"},
        {"id": "plain", "name": "Plain", "lat": -10.0, "lon": 40.0},
        {"id": "broken", "name": "Nowhere", "lat": "north"}]}))
    document, text, root = _svg(str(copy), projection="equirectangular")
    layer = next(item for item in document.layers if item.label == "Story pins")
    pins = [item for item in layer.items if isinstance(item, vm.Pin)]
    assert [(pin.icon, pin.fill) for pin in pins] == [("castle", "#6cc4ff"),
                                                      (vm.PIN_ICON, vm.PIN_COLOUR)]
    assert icon_path("castle") in text and 'fill="#6cc4ff"' in text
    assert "Drowned &lt;Keep&gt;" in text
    # The PDF draws the icon as paths: the glyph strokes add drawing operators.
    without = vm.to_pdf(vm.build_vector_map(str(copy), projection="equirectangular",
                                            layers=["ocean", "land"]))
    plain = vm.to_pdf(vm.build_vector_map(str(copy), projection="equirectangular",
                                          layers=["ocean", "land", "pins"]))
    assert len(plain) > len(without)
    # Unticked, nothing of the pins is drawn.
    _doc, text, _root = _svg(str(copy), projection="equirectangular", layers=["ocean", "land"])
    assert "Story pins" not in text


def test_the_key_names_the_symbols_on_and_the_scale_bar_is_true_at_the_equator(world):
    document = vm.build_vector_map(world, projection="equirectangular")
    key = next(layer for layer in document.layers if layer.label == "Key")
    rows = [item.text for sub in key.sublayers for item in sub.items if isinstance(item, vm.Label)]
    assert {"Capital", "City", "Town", "Place of power", "Coast"} <= set(rows)
    # The bar: four alternating pieces whose length is the round number it is labelled.
    pieces = [item for item in key.items if isinstance(item, vm.Area) and item.label == "Scale bar"]
    assert len(pieces) == 4
    start = min(float(piece.rings[0][:, 0].min()) for piece in pieces)
    end = max(float(piece.rings[0][:, 0].max()) for piece in pieces)
    label = next(item.text for item in key.items if isinstance(item, vm.Label) and item.text.endswith(" km"))
    km = float(label.removesuffix(" km").replace(",", ""))
    width = document.width_pt - 2 * round(document.width_pt * 0.035, 2)
    equator_km = 2 * math.pi * 6100.0
    assert (end - start) / width * equator_km == pytest.approx(km, rel=0.02)
    assert str(km)[0] in "125"
    # Off, neither the key nor the bar is drawn; the sheet is no taller than the map.
    bare = vm.build_vector_map(world, projection="equirectangular",
                               layers=[layer for layer in vm.DEFAULT_LAYERS if layer != "key"])
    assert "Key" not in [layer.label for layer in bare.layers]
    assert bare.height_pt < document.height_pt


@pytest.mark.parametrize("projection", ["equirectangular", "robinson"])
def test_the_key_carries_a_north_arrow_up_the_central_meridian(world, projection):
    document = vm.build_vector_map(world, projection=projection)
    key = next(layer for layer in document.layers if layer.label == "Key")
    halves = [item for item in key.items if isinstance(item, vm.Area) and item.label == "North arrow"]
    assert len(halves) == 2
    tip = halves[0].rings[0][0]
    tail_y = max(float(half.rings[0][:, 1].max()) for half in halves)
    # Sheet y runs down: the tip is above the tail, straight up, with its N above it.
    assert tip[1] < tail_y
    assert all(half.rings[0][0][0] == pytest.approx(tip[0]) for half in halves)
    letter = next(item for item in key.items if isinstance(item, vm.Label) and item.text == "N")
    assert letter.y < tip[1] and letter.x == pytest.approx(tip[0])
    # In the map's upper right corner.
    assert tip[0] > document.width_pt * 0.8 and tip[1] < document.height_pt * 0.3
    assert 'id="north-letter"' in vm.to_svg(document) or ">N<" in vm.to_svg(document)


@pytest.mark.parametrize("size, width_mm", [("letter", 279.4), ("tabloid", 431.8),
                                            ("poster-24", 609.6), ("poster-36", 914.4)])
def test_us_paper_and_poster_widths(size, width_mm):
    assert vm.clean_options(size=size)["size"] == size
    assert vm.PAPER_MM[size] == width_mm


def test_every_pin_icon_flattens_inside_its_box():
    from world.pin_icons import ICONS
    from world.svg_path import polylines
    for icon, _label, data in ICONS:
        runs = polylines(data)
        assert runs, icon
        assert max(float(np.abs(points).max()) for points, _closed in runs) < 6.2, icon
    # A closed subpath is reported closed, and an arc ends exactly where it says.
    (points, closed), = polylines("M0 0a2 2 0 0 1 4 0Z")
    assert closed and tuple(points[-1]) == (4.0, 0.0)
    with pytest.raises(ValueError):
        polylines("M0")


def test_vector_name_style_changes_the_names_without_rebuilding_the_coast(world):
    from studio_routes.world_exports import get_svg
    from world.presentation import load_presentation, save_presentation

    previous = load_presentation(world).get("map_names", {})
    sheet = Path(world) / "vectors" / "world_map.svg"
    get_svg("fixture", world, {}, {})
    base = sheet.read_bytes()
    try:
        save_presentation(world, {"map_names": {"scale": 125, "font": "sans",
                          "outline": "none", "background": "on", "opacity": 40}})
        result = get_svg("fixture", world, {}, {})
        assert result.content_type == "image/svg+xml"
        assert b".city-label { font-size: 17.5px; }" in result.body
        assert b"font-family: Archivo" in result.body
        assert b'flood-opacity="0.4"' in result.body
        assert sheet.read_bytes() == base

        document, _text, root = _svg(world)
        names = [node for node in root.iter(f"{{{SVG_NS}}}text")
                 if "Archivo" in node.get("font-family", "")]
        assert names and all(node.get("stroke") is None for node in names)
        assert any(node.get("fill-opacity") == "0.4" for node in root.iter(f"{{{SVG_NS}}}rect"))
        assert vm.to_pdf(document).startswith(b"%PDF")
    finally:
        save_presentation(world, {"map_names": previous})
