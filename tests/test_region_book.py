"""A region world's bound atlas and its players' copy (world/region_book.py):
the region's own sheets, places and climate, and nothing the party has not
seen, pixel by pixel."""

import json
import os
import re

import numpy as np
import pytest
from PIL import Image

from tests.test_region_atlas import _region_world
from tests.test_region_maps import small_levels  # noqa: F401
from tests.test_region_peoples import settled  # noqa: F401
from world import large_maps as lm
from world import pdf_atlas, player_atlas
from world import region_atlas as ra
from world import region_book as rb


@pytest.fixture
def home(settled, monkeypatch):  # noqa: F811
    world, rid, record, _before = settled
    _region_world(world, rid)
    monkeypatch.setattr(ra, "PLATE_PX", 1024)
    return str(world), rid, record


def _campaign(monkeypatch, **changes):
    row = {"id": "table", "name": "Table", "player_title": "The Low Fells", "player_summary": "What we know.",
           "visible_lore_categories": ["capitals", "ports", "settlements", "roads", "provinces"],
           "revealed_feature_ids": [], "fog": {"enabled": False, "steps": []}, **changes}
    monkeypatch.setattr(player_atlas, "_campaign", lambda *_a: row)
    return row


def _fog(record, share=0.18):
    """The fog lifted around the first town only."""
    place = record["places"][0]
    frame = record["frame"]
    return {"enabled": True, "steps": [{
        "op": "reveal", "kind": "circle", "points": [[place["lon"], place["lat"]]],
        "radius_km": share * frame["width"] * frame["cell_km"]}]}


def _text(path):
    pypdf = pytest.importorskip("pypdf")
    return " ".join(" ".join(page.extract_text() for page in pypdf.PdfReader(path).pages).split())


def test_a_region_worlds_atlas_is_its_regions_own_sheets(home):
    world, _rid, record = home
    plan = pdf_atlas.atlas_plan(world)
    book = plan["region_book"]
    sheets = pdf_atlas.plate_sequence(world)
    kinds = [row["kind"] for row in sheets]
    assert kinds.count("home") == 1 and kinds.count("division") == len(record["divisions"])
    assert kinds.count("climate") >= len(rb.CLIMATE) and book["to_draw"] == plan["plates"]
    # In the reader's own language.
    assert f"{len(record['divisions'])} division" in book["sheets"] and book["message"].message()["key"]
    kinds = [row["kind"] for row in sheets]
    assert kinds[0] == "home" and "world" not in kinds and "continent" not in kinds
    # The gazetteer is the region's: every entry stands on it.
    places = rb.author_book(world).places()
    names = {row["name"] for row in places}
    assert {row["name"] for row in record["places"]} <= names
    sheet = rb.author_book(world).sheet
    assert all(sheet.holds(row["lon"], row["lat"]) for row in places)


def test_the_bound_atlas_draws_what_is_missing_and_keeps_it(home):
    world, rid, record = home
    first = pdf_atlas.export_pdf_atlas(world)
    text = _text(first["path"])
    assert record["places"][0]["name"] in text and "Gazetteer" in text
    assert not rb.author_book(world).missing()
    before = {row["path"]: os.stat(row["path"]).st_mtime_ns for row in rb.author_book(world).sheets()}
    pdf_atlas.export_pdf_atlas(world)
    assert before == {path: os.stat(path).st_mtime_ns for path in before}
    # Its own plates are the ones on the World tab, drawn once for both.
    division = next(row for row in rb.author_book(world).sheets() if row["kind"] == "division")
    assert ra.plate_png(world, rid, "standard", division["id"]) == division["path"]


def test_a_planet_world_keeps_its_own_atlas(settled):  # noqa: F811
    world, *_rest = settled
    assert rb.author_book(str(world)) is None and rb.player_book(str(world), {}, "x") is None


def test_players_sheets_hide_every_pixel_under_the_fog(home, monkeypatch):
    world, _rid, record = home
    campaign = _campaign(monkeypatch, fog=_fog(record))
    done = player_atlas.render_plates(world)
    assert done["state"] == "complete" and done["fogged"]
    book = rb.player_book(world, campaign, done["plates_dir"])
    assert not book.missing()
    maps = 0
    for row in book._sheets:
        if row["id"] == "climate-year":
            continue
        with Image.open(row["path"]) as opened:
            image = np.asarray(opened.convert("RGB"))
        covered, box = _covered(book, row)
        height, width = covered.shape[:2]
        seen = book.seen_pixels(box, width, height)
        if row["kind"] == "climate":
            assert 0 < seen.mean() < 1
        # Under the fog the sheet is the one drawn with all of its ground
        # covered: paper, its cartouche, and the names of places they know.
        assert (image[:height][~seen] == covered[~seen]).all(), row["id"]
        assert seen.all() or (covered[~seen] == np.array(rb.PAPER)).all(axis=-1).mean() > 0.6
        maps += 1
    assert maps >= 1 + len(rb.CLIMATE)


def test_the_players_sheets_are_framed_on_the_ground_they_know(home, monkeypatch):
    world, _rid, record = home
    book = rb.player_book(world, _campaign(monkeypatch, fog=_fog(record)), "x")
    tall, wide = book.shape
    first = next(row for row in book._sheets if row["kind"] == "home")
    r0, r1, c0, c1 = first["window"]
    assert 0 <= r0 < r1 <= tall and 0 <= c0 < c1 <= wide and r1 - r0 == c1 - c0 < 0.8 * min(tall, wide)
    assert all(row["window"] == first["window"] for row in book._sheets if row["kind"] == "climate")
    assert first["subtitle"] == "The ground the party knows"
    # Nothing they know is off the sheet.
    seen = book.seen_pixels((0.0, 1.0, 0.0, 1.0), wide, tall)
    inside = seen[r0:r1, c0:c1].sum()
    assert inside == seen.sum() > 0
    # Without fog, and for the author, the whole region.
    for other in (rb.player_book(world, _campaign(monkeypatch), "x"), rb.author_book(world)):
        assert next(row for row in other._sheets if row["kind"] == "home")["window"] == [0, tall, 0, wide]


def _covered(book, row):
    """A players' sheet with every pixel of its ground covered."""
    climate = row["kind"] == "climate"
    plate = {**row, "kind": "region" if row["kind"] in ("home", "climate") else row["kind"]}
    subject = rb._Subject(book, plate, climate=climate)
    path = os.path.join(book.folder, "covered.png")
    ra._draw(book.world_dir, book.sheet.rid, book.sheet.level, book.record, plate, path, lambda *_a: None,
             subject=subject, view=row.get("view"), layers=rb.CLIMATE_LAYERS if climate else rb.PLAYER_LAYERS,
             veil=lambda band, _y, _layout: band.__setitem__(slice(None), rb.PAPER))
    with Image.open(path) as opened:
        image = np.asarray(opened.convert("RGB"))
    os.remove(path)
    return image, subject.window_fractions


def test_the_players_book_names_nothing_the_party_does_not_know(home, monkeypatch):
    world, _rid, record = home
    campaign = _campaign(monkeypatch, fog=_fog(record), visible_lore_categories=["capitals"])
    player_atlas.render_plates(world)
    text = _text(player_atlas.export(world)["path"])
    book = rb.player_book(world, campaign, "unused")
    known = {row["name"] for row in book.places()} | {book.title}
    author = {row["name"] for row in rb.author_book(world).places()}
    assert author - known
    for name in author - known:
        if not any(name in other for other in known):
            assert not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text), name
    assert "The Low Fells" in text
    # Roads and borders are off until their categories are shown.
    assert not book.record["roads"] and not book.record["divisions"] and not book.record["own_regions"]
    assert all(row["kind"] != "division" for row in book.sheets())


def test_the_players_book_is_drawn_again_when_the_rules_change(home, monkeypatch):
    world, _rid, _record = home
    campaign = _campaign(monkeypatch)
    with pytest.raises(player_atlas.NotDrawn):
        player_atlas.export(world)
    # Stopped after the first sheet, it goes on where it left off.
    drawn = []
    monkeypatch.setattr(rb.Book, "_draw", _counted(rb.Book._draw, drawn))
    state = {"stop": False}
    result = player_atlas.render_plates(world, stop=lambda: bool(drawn) and not state["stop"])
    assert result["stopped"] and result["state"] == "stopped" and len(result["plates"]) == 1
    with pytest.raises(player_atlas.NotDrawn):
        player_atlas.export(world)
    state["stop"] = True
    assert player_atlas.render_plates(world)["state"] == "complete"
    assert len(drawn) == len(set(drawn))
    assert player_atlas.render_plates(world)["reused"]
    campaign["visible_lore_categories"] = ["capitals"]
    assert player_atlas.current_record(world, campaign)["state"] == "stale"


def _counted(original, drawn):
    def draw(self, row, progress, stop):
        original(self, row, progress, lambda: False)
        drawn.append(row["id"])
    return draw


def test_a_climate_keys_ticks_are_round():
    assert rb._ticks(-8, 6) == [-8, -6, -4, -2, 0, 2, 4, 6]
    assert rb._ticks(-1.3, 30) == [0, 5, 10, 15, 20, 25, 30]


def test_the_key_of_a_fogged_climate_sheet_lists_only_seen_ground(home, monkeypatch):
    world, _rid, record = home
    campaign = _campaign(monkeypatch, fog=_fog(record, 0.05))
    book = rb.player_book(world, campaign, "unused")
    whole = {words for _c, words in rb.key_rows(rb.author_book(world).key("biomes"))}
    seen = {words for _c, words in rb.key_rows(book.key("biomes"))}
    assert seen and seen <= whole
    # And a rainfall sheet's, only the amounts that fall there.
    rain = {"legend": "precipitation"}
    assert [words for _c, words in rb.key_rows({**rain, "rain_mm": [500.0, 900.0]})] == [
        "475–725 mm", "725–975 mm"]
    assert len(rb.key_rows(book.key("precipitation"))) < len(rb.key_rows(rain))


def test_the_colophon_says_what_an_earth_regions_coast_is():
    base = {"seed": 1, "preset": "", "grid": (2, 2), "name": "x"}
    plan = {"page_mm": (210, 297), "plates": 1, "page": "a4"}
    assert "Earth's own" in " ".join(pdf_atlas.colophon_lines({**base, "measured": True}, plan, []))
    assert "consequence" in " ".join(pdf_atlas.colophon_lines(base, plan, []))


def test_a_stored_sheet_name_outside_the_book_is_refused(home):
    world, _rid, _record = home
    assert rb.sheet_path(world, "../world.json") is None
    assert json.loads(json.dumps(rb.freshness(rb.author_book(world).sheets())))["not_drawn"]
