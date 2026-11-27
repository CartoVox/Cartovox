"""A book map at the manuscript's trim (world/book_map.py)."""
import io
import json
import os
import re
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from test_weather_year import build_world
from world import book_map as bm

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / "w"
    folder.mkdir()
    return build_world(str(folder))


def test_requests_are_checked():
    request = bm.clean_request({})
    assert request["trim"] == "6x9" and request["dpi"] == 300 and request["ink"] == "black"
    # The book's own page size names a trim.
    assert bm.clean_request({"trim": "trade"})["trim"] == "6x9"
    assert bm.clean_request({"labels": "0"})["labels"] is False
    for bad in ({"trim": "7x7"}, {"dpi": "150"}, {"ink": "red"}, {"page": "triple"}, {"format": "gif"}):
        with pytest.raises(bm.BookMapError):
            bm.clean_request(bad)


def test_the_write_tab_offers_exactly_the_trims_the_server_draws():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    block = html[html.index('id="book-map-trim"'):]
    block = block[:block.index("</select>")]
    offered = set(re.findall(r'value="([^"]+)"', block)) - {"book"}
    assert offered == set(bm.TRIMS)
    design = (ROOT / "web" / "manuscript-design.js").read_text(encoding="utf-8")
    listed = set(re.findall(r"'([^']+)'", design[design.index("BOOK_MAP_TRIMS"):].split("]")[0]))
    assert listed == set(bm.TRIMS)


def test_a_single_page_is_the_trim_at_its_dpi_in_one_bit(world):
    body = bm.render(world, bm.clean_request({"trim": "5x8", "dpi": 300}))
    image = Image.open(io.BytesIO(body))
    assert image.size == (1500, 2400) and image.mode == "1"
    assert round(image.info["dpi"][0]) == 300
    pixels = np.asarray(image.convert("L"))
    # Black ink on white paper: the margin outside the neatline is blank.
    margin = int(bm.SAFE_IN * 300) - 10
    assert pixels[:margin].min() == 255 and pixels[:, :margin].min() == 255
    assert (pixels == 0).mean() > 0.002


def test_a_spread_is_two_pages_wide_and_its_pdf_has_two_pages(world):
    request = bm.clean_request({"trim": "6x9", "page": "spread", "ink": "grey"})
    image = Image.open(io.BytesIO(bm.render(world, request)))
    assert image.size == (3600, 2700) and image.mode == "L"
    pdf = bm.render(world, dict(request, format="pdf"))
    assert pdf.startswith(b"%PDF") and len(re.findall(rb"/Type /Page\b", pdf)) == 2


def test_tiff_is_compressed_line_art(world):
    body = bm.render(world, bm.clean_request({"trim": "a5", "format": "tiff"}))
    image = Image.open(io.BytesIO(body))
    assert image.format == "TIFF" and image.mode == "1"


def test_a_figure_is_saved_for_the_chapter(world):
    before = {p for p in Path(world).rglob("*") if p.is_file()}
    saved = bm.save_figure(world, bm.clean_request({"trim": "a5", "title": "The Long Road"}))
    assert saved["path"] == "renders/manuscript/figures/book-map-a5-single.png"
    assert saved["caption"] == "Map of The Long Road"
    after = {p for p in Path(world).rglob("*") if p.is_file()}
    # Beside the picture, only how it was made (world/manuscript/figure_refresh.py);
    # the display cache is the render's own.
    assert {str(p.relative_to(world)) for p in after - before
            if not str(p.relative_to(world)).startswith(".render-cache")} == {
        saved["path"], "renders/manuscript/figure_recipes.json"}


def test_the_window_holds_the_land_at_the_maps_shape(world):
    w = bm._World(world)
    view = bm.window(w, "world", 0.7)
    k = view["k"]
    shape = (view["east"] - view["west"]) * k / ((view["north"] - view["south"]) / view["height_share"])
    assert abs(shape - 0.7) < 1e-6
    assert -bm.LAT_LIMIT <= view["south"] < view["north"] <= bm.LAT_LIMIT
    # The land of build_world spans longitudes -90..120 and stays inside.
    assert view["west"] <= -90.0 and view["east"] >= 120.0


def _ring(columns, rows=(30, 60), thin=None, height=90, width=180):
    """A landmass over ``columns`` of a world 2 degrees a cell, one cell tall
    in the ``thin`` columns."""
    from types import SimpleNamespace
    land = np.zeros((height, width), dtype=bool)
    land[rows[0]:rows[1], columns] = True
    if thin is not None:
        land[rows[0] + 1:rows[1], thin] = False
    return SimpleNamespace(land=land, landmass=np.where(land, 1, 0), height=height, width=width,
                           summary={"landmasses": [{"label": 1, "rank": 0}]})


def test_a_continent_round_the_world_is_framed_whole_cut_where_it_is_thinnest():
    # Round every column, thin about 60 degrees east: the frame is the world
    # round, cut there rather than at the date line.
    ring = _ring(np.arange(180), thin=np.arange(116, 124))
    view = bm.window(ring, "continent", 0.7)
    assert abs((view["east"] - view["west"]) - 360.0) < 1e-6
    assert abs(((view["west"] + 180.0) % 360.0) - 240.0) < 6.0
    # Round all but ten degrees: padded only into that sea, no coast twice.
    gap = np.concatenate([np.arange(0, 85), np.arange(90, 180)])
    view = bm.window(_ring(gap), "continent", 0.7)
    assert view["east"] - view["west"] <= 360.0 + 1e-6
    assert view["west"] <= 0.0 and view["east"] >= 350.0
    # Too tall for a wide page even at the world round: paper either side,
    # and the map keeps its shape.
    tall = bm.window(_ring(np.arange(180), rows=(5, 85)), "continent", 3.0)
    assert tall["east"] - tall["west"] <= 360.0 + 1e-6 and tall["width_share"] < 1.0
    shape = ((tall["east"] - tall["west"]) * tall["k"] / tall["width_share"]
             / ((tall["north"] - tall["south"]) / tall["height_share"]))
    assert abs(shape - 3.0) < 1e-6


def test_a_continent_of_the_authors_choosing_and_borders_and_roads(world, monkeypatch):
    request = bm.clean_request({"focus": "L3", "roads": "1"})
    assert request["focus"] == "L3" and request["borders"] is True and request["roads"] is True
    assert bm.clean_request({"borders": "0"})["borders"] is False and bm.clean_request({})["roads"] is False
    with pytest.raises(bm.BookMapError):
        bm.clean_request({"focus": "Lx"})
    summary_path = os.path.join(world, "world_summary.json")
    summary = json.load(open(summary_path, encoding="utf-8")) if os.path.isfile(summary_path) else {}
    summary["landmasses"] = [{"label": 2, "rank": 1, "area_km2": 9e6}, {"label": 5, "rank": 2, "area_km2": 3e6},
                             {"label": 7, "rank": 3, "area_km2": 1e3}]
    summary.setdefault("names", {})["continents"] = {"L2": "Westmark", "L5": "Isles", "L7": "Speck"}
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle)
    # Named, large enough for a page, largest first.
    assert [row["id"] for row in bm.continent_choices(world)] == ["L2", "L5"]
    from studio_routes.book_map import get_book_map
    assert get_book_map("w1", world, {"continents": ["1"]}, {}).body["continents"][0]["name"] == "Westmark"
    # A line across the date line is cut there, not drawn back across the map.
    view = {"west": 150.0, "east": 210.0, "south": -10.0, "north": 10.0, "lon0": 180.0, "k": 1.0}
    pieces = bm._view_lines([[[170.0, 0.0], [179.0, 0.0], [-179.0, 0.0], [-170.0, 0.0]]], view)
    assert len(pieces) == 1 and pieces[0][:, 0].tolist() == [-10.0, -1.0, 1.0, 10.0]
    # The borders and roads are drawn when asked, and left off when not.
    across = [[[float(lon), lon / 6.0] for lon in range(-80, 111, 10)]]
    monkeypatch.setattr(bm, "border_lines", lambda _world: across)
    monkeypatch.setattr(bm, "road_lines", lambda _world: across)
    plain = bm.render(world, bm.clean_request({"focus": "world", "labels": "0", "borders": "0"}))
    bordered = bm.render(world, bm.clean_request({"focus": "world", "labels": "0"}))
    roads = bm.render(world, bm.clean_request({"focus": "world", "labels": "0", "borders": "0", "roads": "1"}))
    assert len({plain, bordered, roads}) == 3


def test_the_route_answers_files_and_saves(world):
    from studio_routes.book_map import get_book_map
    png = get_book_map("w1", world, {"trim": ["5x8"]}, {})
    assert png.status == 200 and png.content_type == "image/png"
    saved = get_book_map("w1", world, {"trim": ["5x8"], "save": ["1"]}, {})
    assert saved.status == 200 and saved.body["path"].endswith(".png")
    assert get_book_map("w1", world, {"trim": ["huge"]}, {}).status == 400
    os.remove(os.path.join(world, "world_data.npz"))
    assert get_book_map("w1", world, {}, {}).status == 404
