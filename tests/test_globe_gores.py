"""Paper globe gores (world/globe_gores.py): the geometry closes into a
sphere, the sheets hold every gore whole, and the files are what they say."""
from __future__ import annotations

import io
import json
import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from world import globe_gores as gg


def _length(points: np.ndarray) -> float:
    return float(np.hypot(*np.diff(points, axis=0).T).sum())


@pytest.mark.parametrize("gores", gg.GORE_COUNTS)
def test_a_gore_is_a_nth_of_the_circumference_wide_at_the_equator(gores):
    half = gg.half_width(gores)
    x, y = gg.gore_forward(np.zeros(2), np.array([-half, half]))
    assert np.allclose(y, 0.0)
    # Unit radius: the circumference is 2 pi.
    assert x[1] - x[0] == pytest.approx(2.0 * math.pi / gores, rel=1e-12)
    layout = gg.plan_layout(gores=gores)
    width_mm = (x[1] - x[0]) * layout.radius_mm
    assert width_mm * gores == pytest.approx(math.pi * layout.diameter_mm, rel=1e-9)


@pytest.mark.parametrize("gores", gg.GORE_COUNTS)
@pytest.mark.parametrize("caps", [False, True])
def test_neighbouring_meridian_edges_are_the_same_curve(gores, caps):
    top = gg.gore_top(caps)
    lats = np.linspace(-top, top, 721)
    east = gg.gore_edge(gores, lats, 1)
    west = gg.gore_edge(gores, lats, -1)
    # The next gore's western edge is this gore's eastern edge mirrored, so
    # the two glued edges are the same length point for point.
    assert np.allclose(west[:, 0], -east[:, 0])
    assert np.allclose(west[:, 1], east[:, 1])
    assert _length(east) == pytest.approx(_length(west), rel=1e-12)
    # The edges meet at the equator's ends and, without caps, in the pole.
    if not caps:
        assert np.allclose(east[[0, -1]], [[0.0, -math.pi / 2.0], [0.0, math.pi / 2.0]], atol=1e-9)


@pytest.mark.parametrize("gores", gg.GORE_COUNTS)
def test_every_parallel_keeps_its_true_length_so_the_gores_close_round(gores):
    half = gg.half_width(gores)
    for lat in np.radians([-80.0, -45.0, -10.0, 0.0, 30.0, 60.0, 70.0, 85.0]):
        lons = np.linspace(-half, half, 2001)
        arc = np.column_stack(gg.gore_forward(np.full_like(lons, lat), lons))
        # n gores' arcs of a parallel add up to the parallel round the sphere.
        assert _length(arc) * gores == pytest.approx(2.0 * math.pi * math.cos(lat), rel=1e-6)


def test_points_round_trip_through_their_gore_without_gaps():
    rng = np.random.default_rng(7)
    for gores in gg.GORE_COUNTS:
        lat = np.radians(rng.uniform(-89.5, 89.5, 50000))
        lon = np.radians(rng.uniform(-180.0, 180.0, 50000))
        # Each point lies in exactly one gore.
        index = np.floor((np.degrees(lon) + 180.0) / (360.0 / gores)).astype(int) % gores
        centre = np.radians([gg.gore_centre_lon(i, gores) for i in range(gores)])[index]
        dlon = lon - centre
        assert np.all(np.abs(dlon) <= gg.half_width(gores) + 1e-12)
        x, y = gg.gore_forward(lat, dlon)
        back_lat, back_dlon, found = gg.gore_inverse(x, y)
        assert found.all()
        assert np.abs(back_lat - lat).max() < 1e-9
        assert np.abs(back_dlon - dlon).max() < 1e-9
        # A point on a seam is the same place read from either gore.
        seam = np.radians(rng.uniform(-89.0, 89.0, 2000))
        half = gg.half_width(gores)
        ex, ey = gg.gore_forward(seam, np.full_like(seam, half))
        wx, wy = gg.gore_forward(seam, np.full_like(seam, -half))
        a_lat, a_dlon, _ = gg.gore_inverse(ex, ey)
        b_lat, b_dlon, _ = gg.gore_inverse(wx, wy)
        assert np.allclose(a_lat, b_lat, atol=1e-9)
        assert np.allclose(np.degrees(a_dlon - b_dlon), 360.0 / gores, atol=1e-6)


def test_a_point_past_the_pole_belongs_to_no_gore():
    _lat, _dlon, found = gg.gore_inverse(np.array([0.0, 0.0]), np.array([math.pi / 2.0 + 0.05, 1.0]))
    assert found.tolist() == [False, True]


@pytest.mark.parametrize("gores", gg.GORE_COUNTS)
def test_a_cap_rim_is_the_length_of_the_gores_tops(gores):
    top = gg.gore_top(True)
    half = gg.half_width(gores)
    lons = np.linspace(-half, half, 2001)
    arc = np.column_stack(gg.gore_forward(np.full_like(lons, top), lons))
    rim = 2.0 * math.pi * gg.cap_radius()
    assert _length(arc) * gores == pytest.approx(rim, rel=1e-6)
    ring = gg.cap_point(True, np.linspace(-180.0, 180.0, 4001), gg.cap_radius())
    assert _length(ring) == pytest.approx(rim, rel=1e-5)


def _boxes_overlap(a, b) -> bool:
    return (a.x < b.x + b.width - 1e-6 and b.x < a.x + a.width - 1e-6
            and a.y < b.y + b.height - 1e-6 and b.y < a.y + a.height - 1e-6)


@pytest.mark.parametrize("options", [
    {}, {"orientation": "landscape"}, {"fit": "one-page"}, {"gores": 24, "caps": True, "paper": "a3"},
    {"paper": "letter", "caps": True}, {"paper": "tabloid", "gores": 24, "orientation": "portrait"},
])
def test_every_gore_fits_whole_on_a_sheet(options):
    layout = gg.plan_layout(**options)
    avail_w, avail_h = gg._available(layout.page_mm)
    gores = [item.index for sheet in layout.sheets for item in sheet if item.kind == "gore"]
    assert sorted(gores) == list(range(layout.gores))
    caps = [item for sheet in layout.sheets for item in sheet if item.kind == "caps"]
    assert bool(caps) == layout.caps
    for sheet in layout.sheets:
        assert sheet
        for item in sheet:
            assert item.x >= -1e-9 and item.y >= -1e-9
            assert item.x + item.width <= avail_w + 1e-6
            assert item.y + item.height <= avail_h + 1e-6
        for first, second in zip(sheet, sheet[1:]):
            assert not _boxes_overlap(first, second)
    assert layout.diameter_mm == int(layout.diameter_mm)
    if options.get("fit") == "one-page":
        assert len(layout.sheets) == 1


def test_auto_picks_the_turn_with_the_larger_globe():
    auto = gg.plan_layout(paper="a4")
    portrait = gg.plan_layout(paper="a4", orientation="portrait")
    landscape = gg.plan_layout(paper="a4", orientation="landscape")
    assert auto.diameter_mm == max(portrait.diameter_mm, landscape.diameter_mm)
    # Larger paper, larger globe.
    assert gg.plan_layout(paper="a3").diameter_mm > auto.diameter_mm
    assert gg.plan_layout(paper="a4", fit="one-page").diameter_mm < auto.diameter_mm


def test_options_are_checked():
    for bad in ({"gores": 16}, {"paper": "a0"}, {"fmt": "png"}, {"orientation": "sideways"}, {"fit": "x"}):
        with pytest.raises(ValueError):
            gg.clean_options(**bad)


@pytest.fixture()
def world(tmp_path):
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"world": "Testmark"}}))
    # A sheet whose colour says where it is: red with longitude, green with latitude.
    lon = np.linspace(0, 255, 360)
    lat = np.linspace(255, 0, 180)
    pixels = np.zeros((180, 360, 3), dtype=np.uint8)
    pixels[..., 0] = lon[None, :]
    pixels[..., 1] = lat[:, None]
    pixels[..., 2] = 90
    picture = tmp_path / "source.png"
    Image.fromarray(pixels).save(picture)
    return tmp_path, picture


def test_the_gore_picture_is_at_least_300_dpi_and_shows_its_own_longitudes(world):
    _world_dir, picture = world
    layout = gg.plan_layout(fit="one-page")
    source = np.asarray(Image.open(picture).convert("RGBA"), dtype=np.float32)
    png, width_mm, height_mm = gg.gore_picture(source, layout, 0)
    image = Image.open(io.BytesIO(png))
    assert image.width / (width_mm / 25.4) >= 299.9
    assert image.height / (height_mm / 25.4) >= 299.9
    pixels = np.asarray(image)
    middle = pixels[image.height // 2, image.width // 2]
    # Gore 1 is 180 W to 150 W: its middle meridian, 165 W, is red ~ 10.
    assert middle[3] == 255
    assert abs(int(middle[0]) - 255 * 15 / 360) < 4
    # Outside the gore's corners there is nothing.
    assert pixels[0, 0, 3] == 0


def test_the_pdf_has_a_page_per_sheet_at_the_paper_size(world):
    from pypdf import PdfReader

    world_dir, picture = world
    payload, layout = gg.build_globe_gores(str(world_dir), str(picture), fmt="pdf", gores=12,
                                           caps=True, paper="a4", fit="one-page")
    assert payload.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(payload))
    assert len(reader.pages) == len(layout.sheets) == 1
    page = reader.pages[0]
    width_mm = float(page.mediabox.width) / 72.0 * 25.4
    height_mm = float(page.mediabox.height) / 72.0 * 25.4
    assert (round(width_mm, 1), round(height_mm, 1)) == tuple(round(v, 1) for v in layout.page_mm)
    text = page.extract_text()
    # The title's kerning may read back as "T estmark".
    assert "Testmark" in text.replace(" ", "") and "How to assemble" in text
    assert f"{layout.diameter_mm:.0f} mm across" in text
    # Twelve gores and two caps, each its own picture at its own resolution.
    source = np.asarray(Image.open(picture).convert("RGBA"), dtype=np.float32)
    expected, _w, _h = gg.gore_picture(source, layout, 0)
    sizes = sorted(image.image.size for image in page.images)
    assert len(sizes) == 14
    assert Image.open(io.BytesIO(expected)).size in sizes


def test_the_svg_stacks_the_sheets_with_cut_and_fold_layers(world):
    world_dir, picture = world
    payload, layout = gg.build_globe_gores(str(world_dir), str(picture), fmt="svg", gores=24,
                                           paper="a4", orientation="portrait")
    root = ET.fromstring(payload)
    ns = {"svg": "http://www.w3.org/2000/svg", "ink": "http://www.inkscape.org/namespaces/inkscape"}
    label = "{http://www.inkscape.org/namespaces/inkscape}label"
    sheets = [g for g in root.findall("svg:g", ns) if (g.get(label) or "").startswith("Sheet ")
              and g.get(label) != "Sheet edges"]
    assert len(sheets) == len(layout.sheets) >= 2
    cuts = [path for path in root.iter("{http://www.w3.org/2000/svg}path")
            if (path.get(label) or "").endswith(" cut")]
    assert len(cuts) == 24
    assert len(list(root.iter("{http://www.w3.org/2000/svg}image"))) == 24
    height = float(root.get("height").removesuffix("mm"))
    count = len(layout.sheets)
    assert height == pytest.approx(count * layout.page_mm[1] + (count - 1) * gg.SVG_SHEET_GAP_MM, abs=0.05)


def test_the_plan_route_answers_the_globe_size(tmp_path):
    from studio_routes.world_exports import get_globe_gores_plan

    response = get_globe_gores_plan("w", str(tmp_path), {"paper": ["a3"], "gores": ["24"]}, {})
    body = response.body
    assert body["diameter_mm"] == gg.plan_layout(paper="a3", gores=24).diameter_mm
    assert body["gores"] == 24 and body["sheets"] >= 1
    bad = get_globe_gores_plan("w", str(tmp_path), {"gores": ["7"]}, {})
    assert bad.status == 400
