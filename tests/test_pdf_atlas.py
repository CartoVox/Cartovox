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
        "brief": {"thesis": "Rival shores, and a sea that decides who eats."},
    }), encoding="utf-8")
    (root / "world_config.json").write_text(
        json.dumps({"width": 1440, "height": 720, "seed": 720464741}),
        encoding="utf-8")
    (root / "world_summary.json").write_text(
        json.dumps({"names": {"world": "Hanahara"}}), encoding="utf-8")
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
