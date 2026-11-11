"""The plates, bound as a book.

CartoVox already draws the expensive artefact and then left it as a folder of
loose PNGs. These hold the properties that make the bound version worth
printing: real paper, the plate's own pixels rather than a resampled copy,
selectable text, and a colophon that does not claim more than was produced.
"""

from __future__ import annotations

import json
import os

import numpy as np
import pytest
from PIL import Image
from atlas_helpers import stamp_atlas

from world.pdf_atlas import (
    MARGIN_MM, MAX_PAGE_DPI, PAGE_SIZES_MM, atlas_plan, build_pdf_atlas,
    export_pdf_atlas, plate_sequence,
)

pypdf = pytest.importorskip("pypdf")


def _plate(path, width, height, seed=0):
    rng = np.random.default_rng(seed)
    pixels = rng.integers(40, 210, size=(height, width, 3), dtype=np.uint8)
    Image.fromarray(pixels).save(path)


def _world(tmp_path, *, plates=True):
    root = tmp_path / "world_book"
    (root / "plates").mkdir(parents=True)
    if plates:
        _plate(root / "plates" / "00-world.png", 900, 450, 1)
        _plate(root / "plates" / "00-world-unlabelled.png", 900, 450, 1)
        _plate(root / "plates" / "01-karesato.png", 600, 700, 2)
        _plate(root / "plates" / "12-empire-of-tonoshima.png", 700, 500, 3)
    (root / "world.json").write_text(json.dumps({
        "name": "Hanahara", "seed": 720464741, "preset": "inland_sea",
    }), encoding="utf-8")
    (root / "world_brief.json").write_text(json.dumps({
        "thesis": "Rival shores, and a sea that decides who eats."}), encoding="utf-8")
    (root / "world_config.json").write_text(
        json.dumps({"width": 1440, "height": 720, "seed": 720464741}),
        encoding="utf-8")
    (root / "world_summary.json").write_text(
        json.dumps({"names": {"world": "Hanahara"}}), encoding="utf-8")
    stamp_atlas(root)
    return str(root)


# --- what goes in the book --------------------------------------------------

def test_the_sequence_is_the_world_then_continents_then_regions(tmp_path):
    sequence = plate_sequence(_world(tmp_path))
    assert [row["kind"] for row in sequence] == ["world", "continent", "region"]
    assert [row["title"] for row in sequence] == [
        "World", "Karesato", "Empire of Tonoshima"]


def test_an_atlas_takes_the_lettered_plates_or_the_bare_ones_never_both(tmp_path):
    world = _world(tmp_path)
    assert len(plate_sequence(world, labelled=True)) == 3
    bare = plate_sequence(world, labelled=False)
    assert [row["file"] for row in bare] == ["00-world-unlabelled.png"]


def test_a_world_with_no_plates_says_so_instead_of_binding_nothing(tmp_path):
    world = _world(tmp_path, plates=False)
    plan = atlas_plan(world)
    assert plan["ready"] is False and plan["pages"] == 0
    with pytest.raises(FileNotFoundError, match="no illustrated plates"):
        build_pdf_atlas(world, str(tmp_path / "out.pdf"))


def test_the_plan_reports_the_cost_before_anyone_waits(tmp_path):
    plan = atlas_plan(_world(tmp_path), page="a3")
    assert plan["plates"] == 3
    # Title, contents, colophon and a page each.
    assert plan["pages"] == 6
    assert plan["counts"] == {"world": 1, "continent": 1, "region": 1}
    assert plan["estimated_bytes"] > plan["source_bytes"] * 0.5
    assert plan["page_mm"] == list(PAGE_SIZES_MM["a3"])
    assert plan["density"]["minimum_dpi"] > 0
    assert plan["density"]["maximum_dpi"] >= plan["density"]["minimum_dpi"]
    assert plan["density"]["ceiling_dpi"] == MAX_PAGE_DPI
    assert len(plan["density"]["plates"]) == 3
    assert "sRGB" in " ".join(plan["limitations"])


def test_an_unknown_paper_size_is_refused_by_name(tmp_path):
    with pytest.raises(ValueError, match="Choose a page size"):
        atlas_plan(_world(tmp_path), page="poster")


# --- what the file actually is ----------------------------------------------

def _built(tmp_path, **options):
    target = str(tmp_path / "atlas.pdf")
    result = build_pdf_atlas(_world(tmp_path), target, **options)
    return result, pypdf.PdfReader(target)


def test_the_pages_are_real_paper_in_millimetres(tmp_path):
    _result, reader = _built(tmp_path, page="a4")
    short_mm, long_mm = PAGE_SIZES_MM["a4"]
    for page in reader.pages:
        width = float(page.mediabox.width) / 72 * 25.4
        height = float(page.mediabox.height) / 72 * 25.4
        assert {round(width), round(height)} == {
            round(short_mm), round(long_mm)}


def test_a_wide_plate_turns_the_page_rather_than_shrinking_to_fit(tmp_path):
    _result, reader = _built(tmp_path, page="a4")
    # Title, contents and colophon are portrait; the 900x450 world plate is not.
    shapes = [float(page.mediabox.width) > float(page.mediabox.height)
              for page in reader.pages]
    assert shapes[0] is False and shapes[1] is False
    assert shapes[2] is True, "the world plate is wider than it is tall"
    assert shapes[3] is False, "a tall continent keeps the page upright"
    assert shapes[-1] is False


def test_every_plate_is_embedded_at_its_own_resolution(tmp_path):
    """The bug this pins: matplotlib resamples an image to the *figure's*
    resolution, so at the default 100 dpi a 4,800-pixel plate embedded as
    1,560 while the file still claimed 308 dpi."""
    result, reader = _built(tmp_path, page="a4")

    embedded = set()
    for page in reader.pages:
        resources = page.get("/Resources") or {}
        for _name, ref in (resources.get("/XObject") or {}).items():
            obj = ref.get_object()
            if obj.get("/Subtype") == "/Image":
                embedded.add((int(obj["/Width"]), int(obj["/Height"])))

    for row in result["effective_dpi"]:
        assert tuple(row["pixels"]) in embedded, row["file"]
        assert row["reduced"] is False
        assert row["dpi"] == row["native_dpi"]


def test_a_page_never_renders_past_its_density_ceiling(tmp_path):
    """A plate dense enough to ask for more than the ceiling is held there and
    says so, rather than allocating a page buffer nobody asked for."""
    world = _world(tmp_path)
    _plate(os.path.join(world, "plates", "02-dense.png"), 8000, 4000, 9)
    stamp_atlas(world)
    result = build_pdf_atlas(world, str(tmp_path / "dense.pdf"), page="a5")
    dense = next(row for row in result["effective_dpi"]
                 if row["file"] == "02-dense.png")
    assert dense["dpi"] == MAX_PAGE_DPI
    assert dense["native_dpi"] > MAX_PAGE_DPI
    assert dense["reduced"] is True


def test_the_text_is_text_rather_than_a_picture_of_text(tmp_path):
    """A printer asks for the fonts, and a reader expects to search the
    contents page."""
    _result, reader = _built(tmp_path, page="a4")
    title = reader.pages[0].extract_text()
    contents = reader.pages[1].extract_text()
    assert "Hanahara" in title
    assert "AN ATLAS" in title
    assert "Rival shores" in title, "the author's own thesis is on the title page"
    assert "Contents" in contents
    for name in ("World", "Karesato", "Empire of Tonoshima"):
        assert name in contents


def test_each_plate_page_carries_its_title_and_number(tmp_path):
    result, reader = _built(tmp_path, page="a4")
    for entry in result["contents"]:
        text = reader.pages[entry["page"] - 1].extract_text()
        assert entry["title"] in text
        assert str(entry["page"]) in text


def test_the_contents_page_numbers_match_the_pages_they_name(tmp_path):
    result, _reader = _built(tmp_path, page="a4")
    printed = [row["page"] for row in result["effective_dpi"]]
    assert [row["page"] for row in result["contents"]] == printed
    assert printed == list(range(3, 3 + len(printed)))


def test_the_colophon_states_what_the_file_is_not(tmp_path):
    """The honesty apparatus is the product's strongest asset; a print export
    is exactly where it would be easiest to overclaim."""
    _result, reader = _built(tmp_path, page="a4")
    colophon = reader.pages[-1].extract_text()
    assert "sRGB" in colophon
    assert "no crop marks" in colophon or "crop marks" in colophon
    assert "720464741" in colophon, "the seed, so the world can be rebuilt"


def test_the_document_names_itself_for_a_library(tmp_path):
    _result, reader = _built(tmp_path, page="a4")
    assert reader.metadata.get("/Title") == "Hanahara — an atlas"
    assert reader.metadata.get("/Creator") == "CartoVox"


# --- writing it out ---------------------------------------------------------

def test_the_export_lands_atomically_and_names_its_paper(tmp_path):
    world = _world(tmp_path)
    a4 = export_pdf_atlas(world, page="a4")
    a3 = export_pdf_atlas(world, page="a3")
    assert a4["path"].endswith("atlas-a4.pdf")
    assert a3["path"].endswith("atlas-a3.pdf")
    assert os.path.isfile(a4["path"]) and os.path.isfile(a3["path"])
    # No temporary left behind for either.
    leftovers = [name for name in os.listdir(os.path.join(world, "exports"))
                 if name.endswith(".tmp")]
    assert leftovers == []


def test_progress_is_reported_for_a_book_that_takes_a_while(tmp_path):
    seen = []
    build_pdf_atlas(_world(tmp_path), str(tmp_path / "p.pdf"),
                    progress=lambda fraction, label: seen.append((fraction, label)))
    assert len(seen) == 3
    assert all(0 < fraction <= 1 for fraction, _label in seen)
    assert "Karesato" in " ".join(label for _fraction, label in seen)


def test_the_route_offers_a_plan_and_a_file_and_defaults_to_named_plates():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "studio_routes"
              / "world_exports.py").read_text(encoding="utf-8")
    assert "export/atlas_pdf" in source
    assert "export/atlas_pdf/plan" in source
    assert '_query_value(query, "labels", "named") != "unlabelled"' in source
    assert 'content_type="application/pdf"' in source


# --- the print-shop edition -------------------------------------------------

def _boxes(page):
    return {name: [round(float(v), 2) for v in getattr(page, name)]
            for name in ("mediabox", "trimbox", "bleedbox")}


def test_a_print_shop_binding_carries_trim_bleed_and_room_for_marks(tmp_path):
    from world.pdf_atlas import BLEED_MM, SLUG_MM
    world = _world(tmp_path)
    out = tmp_path / "print.pdf"
    result = build_pdf_atlas(world, str(out), page="a4", edges="bleed")
    reader = pypdf.PdfReader(str(out))
    assert len(reader.pages) == result["pages"] == 6
    pt = 72 / 25.4
    for index, page in enumerate(reader.pages):
        boxes = _boxes(page)
        x0, y0, x1, y1 = boxes["trimbox"]
        trim = sorted([round((x1 - x0) / pt, 1), round((y1 - y0) / pt, 1)])
        assert trim == [210.0, 297.0], (index, trim)
        assert round(x0 / pt, 2) == pytest.approx(SLUG_MM, abs=0.01)
        bx0, by0, bx1, by1 = boxes["bleedbox"]
        assert (x0 - bx0) / pt == pytest.approx(BLEED_MM, abs=0.01)
        assert (bx1 - x1) / pt == pytest.approx(BLEED_MM, abs=0.01)
        mx0, my0, mx1, my1 = boxes["mediabox"]
        assert (mx1 - mx0) / pt == pytest.approx((x1 - x0) / pt + 2 * SLUG_MM, abs=0.05)
    # The world plate is wide, so its page turns; the text pages do not.
    x0, y0, x1, y1 = _boxes(reader.pages[2])["trimbox"]
    assert x1 - x0 > y1 - y0
    assert result["edges"] == "bleed" and result["bleed_mm"] == BLEED_MM
    assert result["media_mm"] == [210.0 + 2 * SLUG_MM, 297.0 + 2 * SLUG_MM]


def test_the_margins_edition_stays_a_plain_page(tmp_path):
    out = tmp_path / "home.pdf"
    build_pdf_atlas(_world(tmp_path), str(out), page="a4")
    page = pypdf.PdfReader(str(out)).pages[0]
    boxes = _boxes(page)
    # No boxes were written, so a reader falls back to the media box.
    assert boxes["trimbox"] == boxes["mediabox"] == boxes["bleedbox"]


def test_a_plate_prints_the_same_size_and_density_in_both_editions(tmp_path):
    from world.pdf_atlas import _plate_placement
    world = _world(tmp_path)
    home = build_pdf_atlas(world, str(tmp_path / "a.pdf"), page="a4")
    shop = build_pdf_atlas(world, str(tmp_path / "b.pdf"), page="a4", edges="bleed")
    assert home["effective_dpi"] == shop["effective_dpi"]
    # Wholly inside the trim, clear of the margin a knife could reach.
    placement = _plate_placement("a4", 900, 450)
    width, height = placement["page_inches"]
    drawn_w, drawn_h = placement["printed_inches"]
    margin = MARGIN_MM / 25.4
    assert drawn_w <= width - 2 * margin + 1e-9
    assert drawn_h <= height - 2 * margin + 1e-9


def test_crop_marks_sit_on_the_trim_lines_outside_the_bleed():
    from world.pdf_atlas import BLEED_MM, CROP_MARK_MM, _crop_marks, _sheet

    class Axes:
        def __init__(self):
            self.lines = []

        def plot(self, xs, ys, **_style):
            self.lines.append((tuple(xs), tuple(ys)))

    sheet = _sheet("a5", False, "bleed")
    axes = Axes()
    _crop_marks(axes, sheet)
    assert len(axes.lines) == 8
    off, bleed = sheet["offset"], sheet["bleed"]
    trim_x = {round(off, 6), round(off + sheet["trim_w"], 6)}
    trim_y = {round(off, 6), round(off + sheet["trim_h"], 6)}
    length = CROP_MARK_MM / 25.4
    for xs, ys in axes.lines:
        horizontal = ys[0] == ys[1]
        along, across = (xs, ys[0]) if horizontal else (ys, xs[0])
        assert round(across, 6) in (trim_y if horizontal else trim_x)
        edges = trim_x if horizontal else trim_y
        nearest = min(edges, key=lambda edge: abs(edge - along[0]))
        gaps = sorted(abs(value - nearest) for value in along)
        assert gaps[0] == pytest.approx(bleed, abs=1e-5)
        assert gaps[1] == pytest.approx(bleed + length, abs=1e-5)
        # Every mark stays on the sheet.
        assert min(along) >= 0 and max(along) <= (sheet["sheet_w"] if horizontal else sheet["sheet_h"])
    assert BLEED_MM == pytest.approx(bleed * 25.4)


def test_the_print_colophon_names_trim_and_bleed_and_still_says_srgb(tmp_path):
    out = tmp_path / "print.pdf"
    build_pdf_atlas(_world(tmp_path), str(out), page="a4", edges="bleed")
    colophon = pypdf.PdfReader(str(out)).pages[-1].extract_text()
    flat = " ".join(colophon.split())
    assert "3 mm of bleed" in flat and "crop marks" in flat
    assert "sRGB" in flat and "no CMYK separation" in flat


def test_the_print_edition_is_its_own_file_and_unknown_edges_are_refused(tmp_path):
    world = _world(tmp_path)
    shop = export_pdf_atlas(world, page="a4", edges="bleed")
    home = export_pdf_atlas(world, page="a4")
    assert os.path.basename(shop["path"]) == "atlas-a4-print.pdf"
    assert os.path.basename(home["path"]) == "atlas-a4.pdf"
    with pytest.raises(ValueError, match="margins or bleed"):
        atlas_plan(world, edges="full")
    plan = atlas_plan(world, edges="bleed")
    assert "3 mm of parchment bleed" in " ".join(plan["limitations"])


# --- the gazetteer ----------------------------------------------------------

def _atlas_world(tmp_path):
    """A world whose plates record their windows and whose summary names
    places on each, at the date line and off every plate."""
    world = _world(tmp_path)
    summary = {
        "names": {
            "world": "Hanahara",
            "cities": {"C1": "Tonoshima", "C2": "Ærendal", "s1": "Dul'Gund",
                       "t1": "Karesport", "t2": "Edgewater"},
            "rivers": {"R1": "The Xal'Ulhu"},
            "ocean_sites": [{"name": "The Cold Deep", "row": 715, "col": 10}],
        },
        "cradles": [{"lat": 10.0, "lon": 20.0}, {"lat": -40.0, "lon": 100.0}],
        "secondary_centres": [{"lat": 12.0, "lon": 21.0}],
        "towns": [{"lat": 5.0, "lon": 179.5},
                  # On the region plate's edge: cut by its frame, so the
                  # continent plate is cited instead.
                  {"lat": 14.99, "lon": 22.0}],
        "rivers": [{"mouth": {"lat": 11.0, "lon": 19.0}, "length_km": 300}],
        "atlas_plates": [
            {"file": "00-world", "kind": "world", "region": [-62.0, 90.0, -180.0, 180.0]},
            {"file": "01-karesato", "kind": "continent", "region": [0.0, 30.0, 0.0, 40.0]},
            {"file": "12-empire-of-tonoshima", "kind": "region", "region": [8.0, 15.0, 15.0, 25.0]},
        ],
    }
    (tmp_path / "world_book" / "world_summary.json").write_text(
        json.dumps(summary), encoding="utf-8")
    stamp_atlas(world)
    return world


def test_a_window_holds_its_places_round_the_date_line_and_clear_of_its_frame():
    from world.pdf_atlas import place_on_plate
    assert place_on_plate(10, 20, (0, 30, 0, 40))
    assert not place_on_plate(10, 41, (0, 30, 0, 40))
    # A window crossing the date line, as a western edge east of the eastern.
    across = (-10, 10, 170, -170)
    assert place_on_plate(0, 179.5, across) and place_on_plate(0, -175, across)
    assert place_on_plate(0, 185, across), "longitude is read round the circle"
    assert not place_on_plate(0, 160, across) and not place_on_plate(0, -160, across)
    # The whole circle and the poles are not edges a frame cuts.
    assert place_on_plate(0, 180, (-90, 90, -180, 180))
    assert place_on_plate(-90, 0, (-90, 90, -180, 180))
    # Within a hundredth of the span of a cut edge is on the frame, not the plate.
    assert not place_on_plate(29.9, 20, (0, 30, 0, 40))
    assert not place_on_plate(10, 0.2, (0, 30, 0, 40))


def test_each_place_is_cited_on_the_closest_plates_that_hold_it(tmp_path):
    from world.pdf_atlas import _plan
    plan, typeset = _plan(_atlas_world(tmp_path), page="a4", labelled=True,
                          edges="margins", plates_dir=None, facts=None,
                          places=None, plate_regions=None)
    gazetteer = typeset["gazetteer"]
    cited = {(row["name"], row["kind"]): row["plates"] for row in gazetteer["entries"]}
    pages = {(row["name"], row["kind"]): row["pages"] for row in gazetteer["entries"]}
    # Plates: I the world (page 4, after the legend), II Karesato (5), III
    # Empire of Tonoshima (6).
    assert cited[("Tonoshima", "capital")] == [2, 3]
    assert pages[("Tonoshima", "capital")] == [5, 6]
    assert cited[("Dul'Gund", "city")] == [2, 3]
    assert cited[("Xal'Ulhu, The", "river")] == [2, 3]
    # Only the world plate holds these, so only it is cited.
    assert cited[("Ærendal", "capital")] == [1]
    assert pages[("Ærendal", "capital")] == [4]
    assert cited[("Karesport", "town")] == [1]
    assert cited[("Edgewater", "town")] == [2]
    # An ocean named below the band the world plate was cropped to is on no
    # plate, so it is left out rather than sent to a page that lacks it.
    assert not any(name.startswith("Cold Deep") for name, _kind in cited)
    assert plan["gazetteer"]["unplotted"] == 1
    assert plan["gazetteer"]["entries"] == len(cited) == 6


def test_entries_are_alphabetical_folded_and_grouped_under_their_letter(tmp_path):
    from world.pdf_atlas import _fold, _index_name, _plan
    assert _index_name("The Xal'Ulhu") == ("Xal'Ulhu, The", "xalulhu the")
    assert _index_name("Theodmark")[0] == "Theodmark"
    assert _fold("Ærendal") == "aerendal" and _fold("Ébrel-Ôst") == "ebrel ost"
    _plan_record, typeset = _plan(_atlas_world(tmp_path), page="a4", labelled=True,
                                  edges="margins", plates_dir=None, facts=None,
                                  places=None, plate_regions=None)
    gazetteer = typeset["gazetteer"]
    names = [row["name"] for row in gazetteer["entries"]]
    # Ærendal files as Aerendal, before the Ds; the river under X, not T.
    assert names == ["Ærendal", "Dul'Gund", "Edgewater",
                     "Karesport", "Tonoshima", "Xal'Ulhu, The"]
    blocks = [block for page in gazetteer["pages"] for column in page["columns"]
              for block in column]
    heads = [block["letter"] for block in blocks if block["type"] == "head"]
    assert heads == ["A", "D", "E", "K", "T", "X"]
    # Every heading is followed by an entry under the same letter.
    for index, block in enumerate(blocks):
        if block["type"] == "head":
            assert blocks[index + 1]["type"] == "entry"
            assert blocks[index + 1]["letter"] == block["letter"]


def _gazetteer_text(reader, record):
    first = record["first_page"]
    return "\n".join(reader.pages[number - 1].extract_text()
                     for number in range(first, first + record["pages"]))


@pytest.mark.parametrize("page", sorted(PAGE_SIZES_MM))
@pytest.mark.parametrize("edges", ["margins", "bleed"])
def test_the_gazetteer_is_bound_between_the_plates_and_the_colophon(tmp_path, page, edges):
    world = _atlas_world(tmp_path)
    plan = atlas_plan(world, page=page, edges=edges)
    target = str(tmp_path / "book.pdf")
    result = build_pdf_atlas(world, target, page=page, edges=edges)
    reader = pypdf.PdfReader(target)
    record = result["gazetteer"]
    assert record == plan["gazetteer"]
    # Cover, contents, legend, three plates, the gazetteer, the colophon.
    assert record["pages"] == 1 and record["first_page"] == 7
    assert len(reader.pages) == plan["pages"] == result["pages"] == 3 + 1 + 3 + 1
    text = _gazetteer_text(reader, record)
    assert "Gazetteer" in text and "Tonoshima" in text and "Xal'Ulhu, The" in text
    assert "Cold Deep" not in text
    # The contents page names it, at its page, after the plates.
    assert result["contents"][-1] == {"title": "Gazetteer", "kind": "gazetteer",
                                      "numeral": "", "page": 7}
    assert "Gazetteer" in reader.pages[1].extract_text()
    assert "Colophon" in reader.pages[-1].extract_text()
    assert "gazetteer indexes 6 named places" in " ".join(
        reader.pages[-1].extract_text().split())


def test_a_long_gazetteer_runs_on_numbered_pages_and_the_plan_counts_them(tmp_path):
    world = _atlas_world(tmp_path)
    places = [{"name": f"Place {index:04d} of the Long Valley", "kind": "town",
               "source": "cities", "lat": 10.0, "lon": 20.0}
              for index in range(600)]
    for page in ("a5", "a3"):
        plan = atlas_plan(world, page=page, places=places)
        target = str(tmp_path / f"long-{page}.pdf")
        result = build_pdf_atlas(world, target, page=page, places=places)
        reader = pypdf.PdfReader(target)
        record = result["gazetteer"]
        assert record["pages"] > 1 and record["entries"] == 600
        assert len(reader.pages) == plan["pages"] == 3 + 1 + 3 + record["pages"]
        for offset in range(record["pages"]):
            number = record["first_page"] + offset
            lines = reader.pages[number - 1].extract_text().split("\n")
            assert str(number) in [line.strip() for line in lines], (page, number)
        text = _gazetteer_text(reader, record)
        assert all(f"Place {index:04d}" in text for index in range(600))


def test_the_columns_stay_inside_the_page_and_end_level(tmp_path):
    from world.pdf_atlas import (_font_properties, _gazetteer_style, _measurer,
                                 gazetteer_entries, plate_sequence, _plate_windows)
    world = _atlas_world(tmp_path)
    places = [{"name": f"{'Long ' * (index % 7)}Name {index}", "kind": "arid mountains",
               "source": "lands", "lat": 10.0, "lon": 20.0} for index in range(500)]
    plates = plate_sequence(world)
    entries, stats = gazetteer_entries(places, plates, _plate_windows(world, plates, None, None))
    from world.pdf_atlas import _typeset
    for page in PAGE_SIZES_MM:
        layout = _typeset(entries, stats, page, _font_properties())
        style = _gazetteer_style(page)
        measure = _measurer(_font_properties())
        col_pt = style["col_w"] * 72
        assert style["side"] * 2 + style["text_w"] == pytest.approx(style["width"])
        for laid in layout["pages"]:
            heights = []
            for blocks in laid["columns"]:
                used = sum(block["height"] for block in blocks)
                assert laid["top"] - used >= style["bottom"] - 1e-9, page
                heights.append(used)
                for block in blocks:
                    if block["type"] != "entry":
                        continue
                    room = col_pt - measure(block["pages"], "body", style["size"])
                    for runs in block["lines"]:
                        text, face, size, x = runs[-1]
                        assert x + measure(text, face, size) <= room, (page, text)
        last = [sum(block["height"] for block in blocks)
                for blocks in layout["pages"][-1]["columns"] if blocks]
        assert max(last) - min(last) <= 4 * style["line"], (page, last)


def test_the_cap_keeps_the_places_readers_look_up_and_says_what_it_left(tmp_path, monkeypatch):
    import world.pdf_atlas as pdf_atlas
    world = _atlas_world(tmp_path)
    monkeypatch.setattr(pdf_atlas, "GAZETTEER_CAP", 4)
    plan = atlas_plan(world)
    record = plan["gazetteer"]
    assert record["capped"] and record["entries"] == 4 and record["omitted"] == 2
    target = str(tmp_path / "capped.pdf")
    result = build_pdf_atlas(world, target)
    reader = pypdf.PdfReader(target)
    text = " ".join(_gazetteer_text(reader, result["gazetteer"]).split())
    # The river and the capitals and the city before towns: the towns are cut.
    for name in ("Xal'Ulhu", "Tonoshima", "Ærendal", "Dul'Gund"):
        assert name in text
    assert "Karesport" not in text and "Edgewater" not in text
    assert "stops at 4 places" in text
    assert "4 of 6 named places" in " ".join(reader.pages[-1].extract_text().split())


def test_an_unlabelled_book_has_no_gazetteer_because_its_plates_name_nothing(tmp_path):
    world = _atlas_world(tmp_path)
    plan = atlas_plan(world, labelled=False)
    assert plan["gazetteer"]["pages"] == 0 and "no names" in plan["gazetteer"]["reason"]
    # Cover, contents, the legend (its scales hold unlettered), plates, colophon.
    assert plan["legend"]["pages"] == 1
    assert plan["pages"] == 4 + 1


def test_plates_without_saved_windows_are_bound_without_an_index(tmp_path):
    # The fixture world above records no plate windows.
    plan = atlas_plan(_world(tmp_path))
    assert plan["gazetteer"]["pages"] == 0 and plan["pages"] == 6
    assert plan["gazetteer"]["reason"]


@pytest.mark.parametrize("edges", ["margins", "bleed"])
@pytest.mark.parametrize("page", sorted(PAGE_SIZES_MM))
def test_the_colophon_stays_between_its_margins(page, edges):
    # Matplotlib's own wrap broke lines at the figure's edge, not the margin,
    # so the colour paragraph ran to the edge of an A4 page.
    from world.pdf_atlas import (COLOPHON_GAP, COLOPHON_LEADING, COLOPHON_SIDE,
                                 COLOPHON_SIZE, _font_properties, _measurer,
                                 colophon_layout, colophon_lines)
    faces = _font_properties()
    measure = _measurer(faces)
    width_mm, height_mm = PAGE_SIZES_MM[page]
    width_in, height_in = width_mm / 25.4, height_mm / 25.4
    facts = {"seed": 60613, "preset": "balanced", "grid": (2880, 1440)}
    plan = {"page_mm": [width_mm, height_mm], "page": page, "plates": 12,
            "gazetteer": {"pages": 3, "first_page": 15, "entries": 564, "places": 564,
                          "cap": 2000, "capped": False, "omitted": 0, "unplotted": 0}}
    rows = colophon_layout(colophon_lines(facts, plan, [{"dpi": 300}], edges),
                           faces, width_in, height_in)
    room = (1 - 2 * COLOPHON_SIDE) * width_in * 72
    printed = [row for row in rows if row]
    assert all(measure(row, "body", COLOPHON_SIZE) <= room for row in printed), page
    assert "sRGB" in " ".join(printed) and "Colour" in " ".join(printed)
    drop = sum(COLOPHON_GAP if row is None else COLOPHON_LEADING for row in rows)
    bottom = 0.78 - drop * COLOPHON_SIZE / 72 / height_in
    assert bottom >= MARGIN_MM / height_mm, (page, bottom)


def test_the_cover_shows_the_world_plate_and_keeps_every_page_number(tmp_path):
    result, reader = _built(tmp_path, page="a4")
    cover = reader.pages[0]
    # Matplotlib shares one resource dictionary across the pages, so ask the
    # cover's own content stream whether it draws an image.
    assert b" Do" in cover.get_contents().get_data(), "the world plate is on the cover"
    second = reader.pages[1].get_contents().get_data()
    assert b" Do" not in second, "the contents page draws no picture"
    # The cover is page one in place of the title page: the contents still
    # cite the first plate on page three.
    assert result["contents"][0]["page"] == 3
    text = cover.extract_text()
    assert "AN ATLAS" in text and "drawn by CartoVox" in text


def test_the_cover_picks_the_world_plate_and_fits_any_name():
    from world.pdf_atlas import (COVER_NAME_MIN_PT, COVER_NAME_PT, _fit_size, _font_properties,
                                 _measurer, _wrap_words, cover_plate)
    plates = [{"kind": "continent", "file": "02.png"}, {"kind": "world", "file": "01.png"}]
    assert cover_plate(plates)["file"] == "01.png"
    assert cover_plate(plates[:1])["file"] == "02.png" and cover_plate([]) is None
    measure = _measurer(_font_properties())
    room = 5 * 72.0
    assert _fit_size("Ulnrond", "display", room, measure, COVER_NAME_PT, COVER_NAME_MIN_PT) == COVER_NAME_PT
    long = "The Sundered Thalassocracy of Vael'Ostrimmenar"
    size = _fit_size(long, "display", room, measure, COVER_NAME_PT, COVER_NAME_MIN_PT)
    assert size < COVER_NAME_PT and (measure(long, "display", size) <= room or size == COVER_NAME_MIN_PT)
    lines = _wrap_words("word " * 400, "italic", 11.0, room, measure, 4)
    assert len(lines) == 4 and lines[-1].endswith("…")
    assert all(measure(line, "italic", 11.0) <= room for line in lines)


# --- print colour (CMYK) ------------------------------------------------------

def _colour_operators(reader):
    from pypdf.generic import ContentStream
    found = set()
    for page in reader.pages:
        contents = page.get_contents()
        if contents is not None:
            found |= {operator for _operands, operator in ContentStream(contents, reader).operations}
    return found


def _images(reader):
    rows = []
    for page in reader.pages:
        for _name, reference in (page["/Resources"].get("/XObject") or {}).items():
            image = reference.get_object()
            if image.get("/Subtype") == "/Image":
                rows.append(image)
    return rows


def test_a_print_colour_atlas_is_cmyk_with_its_output_intent(tmp_path):
    """E-1: every image and every fill or stroke separated for coated paper,
    and the profile it was separated for embedded as the output intent."""
    from world import pdf_cmyk
    assert pdf_cmyk.available()
    world = _world(tmp_path)
    out = tmp_path / "cmyk.pdf"
    result = build_pdf_atlas(world, str(out), page="a4", colour="cmyk")
    assert result["colour"] == "cmyk" and result["bytes"] == os.path.getsize(out)
    reader = pypdf.PdfReader(str(out))
    images = _images(reader)
    assert images and {image["/ColorSpace"] for image in images} == {"/DeviceCMYK"}
    for image in images:
        pixels = int(image["/Width"]) * int(image["/Height"]) * 4
        assert len(image.get_data()) == pixels and len(image._data) < pixels
    operators = _colour_operators(reader)
    assert not operators & {b"rg", b"RG", b"g", b"G"} and operators & {b"k", b"K"}
    (intent,) = reader.trailer["/Root"]["/OutputIntents"]
    intent = intent.get_object()
    assert (intent["/S"], intent["/OutputConditionIdentifier"]) == ("/GTS_PDFX", "FOGRA39")
    profile = intent["/DestOutputProfile"].get_object()
    assert profile["/N"] == 4 and profile.get_data() == pdf_cmyk.profile_path().read_bytes()
    colophon = " ".join(reader.pages[-1].extract_text().split())
    assert "CMYK for offset printing on coated paper" in colophon
    assert "not a certified PDF/X file" in colophon
    # The screen edition is untouched sRGB.
    screen = tmp_path / "screen.pdf"
    build_pdf_atlas(world, str(screen), page="a4")
    reader = pypdf.PdfReader(str(screen))
    assert {image["/ColorSpace"] for image in _images(reader)} == {"/DeviceRGB"}
    assert "/OutputIntents" not in reader.trailer["/Root"]


def test_print_colour_is_its_own_file_and_a_copy_without_the_profile_refuses_it(tmp_path, monkeypatch):
    from world import pdf_cmyk
    from world.pdf_atlas import atlas_file_suffix
    world = _world(tmp_path)
    assert atlas_file_suffix(True, "bleed", "cmyk") == "-print-cmyk"
    printed = export_pdf_atlas(world, page="a4", colour="cmyk")
    assert os.path.basename(printed["path"]) == "atlas-a4-cmyk.pdf"
    with pytest.raises(ValueError, match="screen colour"):
        atlas_plan(world, colour="rgb")
    plan = atlas_plan(world, colour="cmyk")
    assert plan["cmyk_available"] and "FOGRA39" in " ".join(plan["limitations"])
    monkeypatch.setattr(pdf_cmyk, "profile_path", lambda: tmp_path / "missing.icc")
    pdf_cmyk._transform.cache_clear()
    try:
        assert not pdf_cmyk.available()
        assert atlas_plan(world, colour="cmyk")["cmyk_available"] is False
        with pytest.raises(FileNotFoundError, match="not installed"):
            build_pdf_atlas(world, str(tmp_path / "refused.pdf"), page="a4", colour="cmyk")
        assert not (tmp_path / "refused.pdf").exists()
    finally:
        pdf_cmyk._transform.cache_clear()


def test_a_few_colour_image_keeps_its_indices_and_takes_a_cmyk_palette(tmp_path):
    """Matplotlib writes an image of few colours as an indexed one over RGB."""
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt
    from pypdf.generic import ArrayObject
    from world.pdf_cmyk import convert_pdf
    path = tmp_path / "indexed.pdf"
    figure = plt.figure(figsize=(2, 1))
    figure.figimage(np.array([[[200, 30, 40], [40, 120, 200]]] * 8, dtype=np.uint8))
    figure.savefig(path)
    plt.close(figure)
    (before,) = _images(pypdf.PdfReader(str(path)))
    assert isinstance(before["/ColorSpace"], ArrayObject) and before["/ColorSpace"][1] == "/DeviceRGB"
    indices = before.get_data()
    convert_pdf(str(path))
    (after,) = _images(pypdf.PdfReader(str(path)))
    space = after["/ColorSpace"]
    assert (space[0], space[1]) == ("/Indexed", "/DeviceCMYK")
    palette = space[3]
    assert len(getattr(palette, "original_bytes", None) or bytes(palette)) == 4 * (int(space[2]) + 1)
    assert after.get_data() == indices


def test_the_print_colour_profile_ships_with_its_licence_in_every_build():
    from pathlib import Path
    from scripts.verify_installer import BUNDLED_PROFILES
    root = Path(__file__).resolve().parents[1]
    assert {path.name for path in (root / "assets" / "icc").iterdir()} == set(BUNDLED_PROFILES)
    assert "zlib/libpng" in (root / "assets" / "icc" / "LICENSE-FOGRA39L.txt").read_text()
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text()
    assert '(str(ROOT / "assets" / "icc"), "assets/icc")' in spec
    assert "FOGRA39L_coated.icc" in (root / "THIRD-PARTY-NOTICES.md").read_text()
