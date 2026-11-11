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
    assert {str(p.relative_to(world)) for p in after - before} == {saved["path"]}


def test_the_window_holds_the_land_at_the_maps_shape(world):
    w = bm._World(world)
    view = bm.window(w, "world", 0.7)
    k = view["k"]
    shape = (view["east"] - view["west"]) * k / ((view["north"] - view["south"]) / view["height_share"])
    assert abs(shape - 0.7) < 1e-6
    assert -bm.LAT_LIMIT <= view["south"] < view["north"] <= bm.LAT_LIMIT
    # The land of build_world spans longitudes -90..120 and stays inside.
    assert view["west"] <= -90.0 and view["east"] >= 120.0


def test_the_route_answers_files_and_saves(world):
    from studio_routes.book_map import get_book_map
    png = get_book_map("w1", world, {"trim": ["5x8"]}, {})
    assert png.status == 200 and png.content_type == "image/png"
    saved = get_book_map("w1", world, {"trim": ["5x8"], "save": ["1"]}, {})
    assert saved.status == 200 and saved.body["path"].endswith(".png")
    assert get_book_map("w1", world, {"trim": ["huge"]}, {}).status == 400
    os.remove(os.path.join(world, "world_data.npz"))
    assert get_book_map("w1", world, {}, {}).status == 404
