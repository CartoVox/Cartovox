"""The vector map as a print shop takes a wall poster (board item DM1).

A tester printing her world at a print shop pinned its requirements: one flat
PDF with no layers, every picture at least 300 DPI at the printed size, CMYK,
fonts embedded, and the PDF at the exact poster size she picks. Each promise
is read back from the file here, with pypdf, never from the choices that made
it, and the shaded relief is checked to land on the land it shades.
"""
from __future__ import annotations

import io
import json
import os
import zlib

import numpy as np
import pytest

from world import vector_map as vm
from world.pdf_preflight import _placements, inspect_pdf

pypdf = pytest.importorskip("pypdf")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from tests.test_vector_map import _fields
    directory = tmp_path_factory.mktemp("poster_world")
    np.savez_compressed(os.path.join(str(directory), "world_data.npz"), **_fields())
    (directory / "world_config.json").write_text(json.dumps({"seed": 5, "radius_km": 6100.0}))
    (directory / "presentation.json").write_text(json.dumps(
        {"schema_version": 2, "projection": "robinson", "map_style": "natural"}))
    (directory / "world_summary.json").write_text(json.dumps({"names": {"world": "Poster World"}}))
    return str(directory)


RELIEF = list(vm.DEFAULT_LAYERS) + ["shaded-relief"]


def _images(page):
    xobjects = page["/Resources"].get("/XObject") or {}
    return {name: ref.get_object() for name, ref in xobjects.items()
            if ref.get_object().get("/Subtype") == "/Image"}


# -- sizes -------------------------------------------------------------------

def test_exact_posters_and_custom_sizes_are_checked_and_every_width_stays():
    for size in vm.PAPER_MM:
        assert vm.clean_options(size=size)["page_mm"] is None
    assert vm.clean_options(size="poster-24x36")["page_mm"] == (609.6, 914.4)
    assert vm.clean_options(size="poster-18x24")["page_unit"] == "in"
    custom = vm.clean_options(size="custom", page_width="500", page_height="700", page_unit="mm")
    assert custom["page_mm"] == (500.0, 700.0) and custom["page_unit"] == "mm"
    assert vm.clean_options(size="custom", page_width=20, page_height=30)["page_mm"] == (508.0, 762.0)
    for width, height, unit in ((50, 300, "mm"), (300, 2500, "mm"), (3, 10, "in"), (80, 10, "in")):
        with pytest.raises(ValueError, match="100 to 2,000 mm"):
            vm.clean_options(size="custom", page_width=width, page_height=height, page_unit=unit)
    with pytest.raises(ValueError, match="width and a height"):
        vm.clean_options(size="custom", page_width="wide")
    with pytest.raises(ValueError, match="inches or millimetres"):
        vm.clean_options(size="custom", page_width=10, page_height=10, page_unit="cubits")
    with pytest.raises(ValueError, match="CMYK"):
        vm.clean_options(fmt="pdf", colour="pantone")
    # Print colour is a PDF's; an SVG stays in screen colour.
    assert vm.clean_options(fmt="svg", colour="cmyk")["colour"] == "srgb"
    assert vm.clean_options(fmt="pdf", colour="cmyk")["colour"] == "cmyk"


def test_a_sheet_turns_to_hold_the_largest_map():
    options = vm.clean_options(size="poster-24x36")
    wide = vm.sheet_layout(options, 2.0, True)
    assert wide["orientation"] == "landscape"
    assert (wide["width"], wide["height"]) == pytest.approx((36 * 72, 24 * 72))
    # A tall map (a polar sheet, say) stands the same poster up.
    tall = vm.sheet_layout(options, 0.6, True)
    assert tall["orientation"] == "portrait"
    assert (tall["width"], tall["height"]) == pytest.approx((24 * 72, 36 * 72))
    for layout in (wide, tall):
        left, top, width, height = layout["box"]
        assert left == pytest.approx(layout["width"] - left - width, abs=0.02), "centred across"
        assert top + height + layout["margin"] <= layout["height"] + 0.01
        # The map fills one way or the other: no small map in a big page.
        assert (width >= layout["width"] - 2 * layout["margin"] - 0.01
                or top + height + layout["margin"] >= layout["height"] - 0.01)
    square = vm.sheet_layout(vm.clean_options(size="custom", page_width=20, page_height=20), 2.0, True)
    assert square["orientation"] == "square"


def test_an_exact_poster_is_built_at_its_size_with_everything_on_the_page(world):
    document = vm.build_vector_map(world, size="poster-18x24", layers=list(vm.LAYER_IDS))
    assert document.exact and document.orientation == "landscape"
    assert (document.width_pt, document.height_pt) == pytest.approx((24 * 72, 18 * 72))
    small = vm.build_vector_map(world, size="a3", layers=["land", "labels"])
    large = vm.build_vector_map(world, size="poster-18x24", layers=["land", "labels"])
    title = lambda doc: max(item.size for item in vm.walk_items(doc.layers)
                            if isinstance(item, vm.Label))
    # Type is set for the sheet it is on, not an A3 scaled up.
    assert title(large) > 1.4 * title(small)
    for item in vm.walk_items(document.layers):
        points = []
        if isinstance(item, vm.Area):
            points = item.rings
        elif isinstance(item, vm.Lines):
            points = item.lines
        elif hasattr(item, "x"):
            points = [np.array([[item.x, item.y]])]
        for path in points:
            assert path[:, 0].min() >= -0.5 and path[:, 0].max() <= document.width_pt + 0.5
            assert path[:, 1].min() >= -0.5 and path[:, 1].max() <= document.height_pt + 0.5


# -- the print file ----------------------------------------------------------

@pytest.fixture(scope="module")
def poster(world):
    from world import pdf_cmyk
    if not pdf_cmyk.available():
        pytest.skip(pdf_cmyk.UNAVAILABLE)
    result = vm.export_vector_map(world, fmt="pdf", size="poster-18x24", colour="cmyk",
                                  layers=",".join(RELIEF))
    return result


def test_the_poster_pdf_is_the_exact_size_flat_and_in_print_colour(poster):
    assert poster["path"].endswith("vector_map-cmyk.pdf")
    reader = pypdf.PdfReader(poster["path"])
    assert len(reader.pages) == 1
    page = reader.pages[0]
    assert [float(v) for v in page.mediabox] == pytest.approx([0, 0, 24 * 72, 18 * 72], abs=0.01)
    root = reader.trailer["/Root"]
    assert "/OCProperties" not in root, "no optional-content layers"
    intent = root["/OutputIntents"][0].get_object()
    assert intent["/OutputConditionIdentifier"] == "FOGRA39"
    assert int(intent["/DestOutputProfile"].get_object()["/N"]) == 4
    facts = poster["preflight"]
    assert facts["colour"] == "cmyk" and not facts["optional_content"] and facts["pages"] == 1
    assert facts["page_in"] == [24.0, 18.0] and facts["orientation"] == "landscape"


def test_every_font_in_the_poster_is_embedded(poster):
    page = pypdf.PdfReader(poster["path"]).pages[0]
    fonts = page["/Resources"]["/Font"]
    assert fonts
    for _name, reference in fonts.items():
        font = reference.get_object()
        # No base-14 font named and left to the printer's own copy.
        assert font["/Subtype"] in ("/Type0", "/TrueType", "/Type1", "/Type3")
        if font["/Subtype"] == "/Type3":
            continue  # glyphs drawn in the file: outlined
        if font["/Subtype"] == "/Type0":
            descriptor = font["/DescendantFonts"][0].get_object()["/FontDescriptor"].get_object()
        else:
            descriptor = font["/FontDescriptor"].get_object()
        assert "/FontFile2" in descriptor or "/FontFile3" in descriptor or "/FontFile" in descriptor
    assert poster["preflight"]["fonts_embedded"]


def test_the_relief_is_300_dpi_at_its_printed_size_and_lands_on_the_land(world, poster):
    page = pypdf.PdfReader(poster["path"]).pages[0]
    images = _images(page)
    assert len(images) == 1
    (name, image), = images.items()
    placed = dict(_placements(page.get_contents().get_data())[0])
    a, b, c, d, _e, _f = placed[name]
    columns, rows = int(image["/Width"]), int(image["/Height"])
    assert columns / (abs(a) / 72.0) >= 300.0 and rows / (abs(d) / 72.0) >= 300.0
    assert poster["preflight"]["min_image_dpi"] >= 300.0
    # The strengths in the file, turned as the page draws them (a matrix
    # whose height is negative puts the file's first row at the bottom).
    mask = image["/SMask"].get_object()
    assert (int(mask["/Width"]), int(mask["/Height"])) == (columns, rows)
    strength = np.frombuffer(zlib.decompress(mask._data), np.uint8).reshape(rows, columns)
    if d < 0:
        strength = strength[::-1]
    if a < 0:
        strength = strength[:, ::-1]
    # The same shade painted top row first, as the sheet reads.
    document = vm.build_vector_map(world, size="poster-18x24", layers=RELIEF)
    shade, = [item for item in vm.walk_items(document.layers) if isinstance(item, vm.Shade)]
    expected = np.vstack([band for _top, band, _lit in shade.bands(columns, rows)])
    assert np.array_equal(strength, expected)
    # Shaded where there is land, clear over the sea and off the world.
    assert expected.any() and (expected == 0).mean() > 0.2
    assert expected[0, 0] == expected[-1, -1] == 0, "Robinson's corners are off the world"


def test_a_picture_keeps_print_resolution_in_a_pdf():
    from PIL import Image

    def sheet(pixels):
        buffer = io.BytesIO()
        Image.new("RGB", pixels, (120, 160, 90)).save(buffer, format="PNG")
        picture = vm.Picture("p", "Picture", buffer.getvalue(), 36.0, 36.0, 288.0, 144.0)
        return vm.VectorMap("t", "d", 360.0, 216.0, 127.0, 76.2, "equirectangular",
                            "equirectangular", 0.0, "bands", "a3", [vm.Layer("l", "L", [picture])])

    for pixels, wanted in (((300, 150), 300.0), ((1600, 800), 400.0)):
        page = pypdf.PdfReader(io.BytesIO(vm.to_pdf(sheet(pixels)))).pages[0]
        (name, image), = _images(page).items()
        a = dict(_placements(page.get_contents().get_data())[0])[name][0]
        dpi = int(image["/Width"]) / (abs(a) / 72.0)
        # A coarse picture is resampled up to 300 DPI (not down to 72); a
        # fine one goes in with its own pixels.
        assert dpi == pytest.approx(wanted, rel=0.01), (pixels, dpi)
        if wanted > 300:
            assert (int(image["/Width"]), int(image["/Height"])) == pixels


def test_the_shaded_relief_is_a_layer_in_the_svg_too(world):
    document = vm.build_vector_map(world, size="a4", layers=["ocean", "land", "shaded-relief"])
    text = vm.to_svg(document)
    assert 'inkscape:label="Shaded relief"' in text
    shade, = [item for item in vm.walk_items(document.layers) if isinstance(item, vm.Shade)]
    from PIL import Image
    import base64
    import re
    data = re.search(r'id="relief"[^>]*xlink:href="data:image/png;base64,([^"]+)"', text)
    with Image.open(io.BytesIO(base64.b64decode(data.group(1)))) as picture:
        assert picture.size == shade.pixels()
        assert picture.size[0] / (shade.width / 72.0) >= 300.0


def test_the_plan_predicts_the_sheet_and_reports_only_the_file_it_measured(world, poster):
    plan = vm.vector_map_plan(world, fmt="pdf", size="poster-18x24", colour="cmyk",
                              layers=",".join(RELIEF))
    predicted = plan["predicted"]
    assert predicted["exact"] and predicted["orientation"] == "landscape"
    assert (predicted["width_in"], predicted["height_in"]) == (24.0, 18.0)
    assert predicted["relief_dpi"] == 300.0 and predicted["colour"] == "cmyk"
    assert plan["cmyk_available"] is True
    measured = plan["measured"]
    assert measured and measured["fonts_embedded"] and measured["min_image_dpi"] >= 300
    # Other choices are another file: nothing measured for them yet.
    other = vm.vector_map_plan(world, fmt="pdf", size="poster-27x40", colour="cmyk",
                               layers=",".join(RELIEF))
    assert other["measured"] is None
    assert vm.vector_map_plan(world, size="a3")["predicted"]["height_in"] is None
