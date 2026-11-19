"""The Library leads with a world's drawn art (1.0 polish, item 25).

A world whose atlas has drawn its whole-world plate shows that plate on its
card and in the Continue band (world/title_picture.py ``cover_art`` and
``cover``, ``GET /api/worlds/<id>/cover``); the listing says so with
``cover``. A region or disc world's whole plate is its host planet's, so it
keeps its region's picture.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from world import title_picture as tp


def _plate_world(folder: Path, *, unlabelled=True, width=400, height=200, band=20):
    """A world folder with a whole-world plate: a blue map above a pale
    title and key band ``band`` pixels tall, and the plate's record."""
    plates = folder / "plates"
    plates.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (width, height), (40, 80, 140))
    image.paste((230, 220, 190), (0, height - band, width, height))
    for stem in ("00-world",) + (("00-world-unlabelled",) if unlabelled else ()):
        image.save(plates / f"{stem}.webp", lossless=True)
    border = 4
    (folder / "world_summary.json").write_text(json.dumps({"atlas_plates": [{
        "file": "00-world", "width_px": width,
        "label_audit": {"budget": {"usable_map": {
            "width_px": width - 2 * border, "height_px": height - band - 2 * border}}},
    }]}))
    return folder


def test_the_whole_world_plate_is_the_art_unlabelled_first(tmp_path):
    world = _plate_world(tmp_path / "w")
    assert tp.cover_art(str(world)) == "plates/00-world-unlabelled.webp"
    named = _plate_world(tmp_path / "named", unlabelled=False)
    assert tp.cover_art(str(named)) == "plates/00-world.webp"
    assert tp.cover_art(str(tmp_path / "nothing")) is None


def test_a_region_world_and_a_removed_plate_have_no_art(tmp_path):
    region = _plate_world(tmp_path / "region")
    (region / "world.json").write_text(json.dumps({"region_world": {"region": "r1"}}))
    assert tp.cover_art(str(region)) is None
    removed = _plate_world(tmp_path / "removed")
    from world import atlas_plate_edits
    doc = atlas_plate_edits.load(str(removed))
    doc["removed"] = ["00-world"]
    atlas_plate_edits.save(str(removed), doc)
    assert tp.cover_art(str(removed)) is None


def test_the_cover_drops_the_key_band_and_is_never_enlarged(tmp_path):
    world = _plate_world(tmp_path / "w")
    image = Image.open(io.BytesIO(tp.cover(str(world), 720)))
    assert image.format == "WEBP"
    # 200 tall less the 20-pixel band: the map and its frame, 180 of 400,
    # set on its own edge colour in the card's 2:1, so the card's cover
    # crop cuts nothing.
    assert image.size == (400, 200)
    assert image.getpixel((200, 185))[2] > 100, "the band is gone, the sea stays"
    tall = _plate_world(tmp_path / "tall", width=300, height=200)
    picture = Image.open(io.BytesIO(tp.cover(str(tall), 720)))
    assert picture.size == (360, 180), "a taller map is set in the card's shape whole"
    with pytest.raises(ValueError):
        tp.cover(str(world), 999)
    with pytest.raises(tp.NotPictured):
        tp.cover(str(tmp_path / "nothing"), 720)


def test_the_listing_and_the_route_serve_the_cover(tmp_path, monkeypatch):
    from studio_routes import library
    world = _plate_world(tmp_path / "w")
    entry = library._with_cover({"id": "w", "name": "W"}, str(tmp_path))
    assert entry["cover"]["kind"] == "plate" and entry["cover"]["v"].isdigit()
    assert "cover" not in library._with_cover({"id": "none"}, str(tmp_path))
    answer = library.get_cover("w", str(world), {"size": ["720"]}, {}, {})
    assert answer.content_type == "image/webp" and answer.body[:4] == b"RIFF"
    assert library.get_cover("w", str(world), {"size": ["13"]}, {}, {}).status == 400
    (tmp_path / "bare").mkdir()
    assert library.get_cover("bare", str(tmp_path / "bare"), {}, {}, {}).status == 404
    assert any(route.pattern == "/api/worlds/{world_id}/cover" for route in library.LIBRARY_ROUTES)
