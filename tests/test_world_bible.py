import hashlib
import io
import json
import re
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image
from pypdf import PdfReader
import pytest

from world import calendar_designer, campaign, world_bible


def test_world_bible_pdf_contents_and_epub_index_share_the_player_boundary(tmp_path, monkeypatch):
    from PIL import Image
    import io

    raw = io.BytesIO()
    Image.new("RGB", (64, 32), "tan").save(raw, "JPEG")
    campaign = {"id": "known", "player_title": "Player Coast", "clock_label": "Day 4"}
    monkeypatch.setattr(world_bible, "_campaign", lambda *_: campaign)
    monkeypatch.setattr(world_bible, "_places", lambda *_: ([{"name": "Revealed Point", "kind_label": "Port"}], 6371))
    monkeypatch.setattr(world_bible, "_timeline", lambda *_: [{"title": "The public ferry left"}])
    monkeypatch.setattr(world_bible, "_atlas", lambda *_: [("Physical relief", raw.getvalue())])
    (tmp_path / "world_lore.json").write_text('{"timeline":[{"event":"GM Fortress"}]}')

    preview = world_bible.contents(str(tmp_path), players=True)
    assert "Revealed Point" in str(preview)
    assert "GM Fortress" not in str(preview)
    for format in ("pdf", "epub"):
        path = Path(world_bible.build(str(tmp_path), format=format, players=True))
        try:
            if format == "pdf":
                reader = PdfReader(path)
                text = "\n".join(page.extract_text() for page in reader.pages)
                assert [item.title for item in reader.outline] == ["Atlas plates", "Compendium", "Timeline", "Calendars", "Index"]
                assert len(reader.pages[1]["/Annots"]) == 5
            else:
                with ZipFile(path) as book:
                    assert book.namelist()[0] == "mimetype"
                    assert b'href="atlas.xhtml"' in book.read("OEBPS/nav.xhtml")
                    assert b'href="section-0.xhtml#entry-0"' in book.read("OEBPS/index.xhtml")
                    assert b'id="entry-0"' in book.read("OEBPS/section-0.xhtml")
                    text = "\n".join(book.read(name).decode() for name in book.namelist() if name.endswith(".xhtml"))
            assert "Player Coast" in text and "Revealed Point" in text and "The public ferry left" in text
            assert "GM Fortress" not in text
        finally:
            path.unlink()


@pytest.mark.parametrize("format", ["pdf", "epub"])
def test_saved_calendars_are_tables_with_player_visible_festivals(tmp_path, monkeypatch, format):
    config = {"year_length_days": 365.25, "day_length_hours": 24.0, "moon_mass_lunar": 0.0}
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    (tmp_path / "world_summary.json").write_text('{"planet":{"seed":7},"names":{"cultures":{"C1":"Westhaven"}}}')
    world = str(tmp_path)
    design = {
        "id": "C1", "name": "Westhaven & Coast", "months": [{"name": "Aube"}],
        "intercalation": {"rule": "outside_days", "name": "Hollow Days"},
        "festivals": [
            {"id": "fair", "name": "Harbour Fair", "day_of_year": 4, "notes": "GM's private planning"},
            {"id": "private", "name": "Secret Vigil", "day_of_year": 34, "player_visible": False},
            {"id": "festival_founding_hidden", "name": "Unrevealed Founding", "day_of_year": 48},
        ],
    }
    for row in (design, {"id": "C2", "name": "Other Court", "months": [{"name": "Other Moon"}]}):
        calendar_designer.update_calendars(world, {"action": "save", "calendar": row})
    campaign.save_campaigns(world, {"active_id": "known", "campaigns": [
        {"id": "known", "name": "GM Archive", "player_title": "Player Coast", "calendar": "C1"},
    ]})
    # Use real saved calendar/campaign readers and renderers; no generation
    # or map caching is needed to exercise the two book formats.
    monkeypatch.setattr(world_bible, "_atlas", lambda *_: [])
    monkeypatch.setattr(world_bible, "_places", lambda *_: ([], 6371))
    monkeypatch.setattr(world_bible, "_timeline", lambda *_: [])
    sources = [tmp_path / name for name in ("world_config.json", "world_summary.json", "calendars.json", "campaigns.json")]
    before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in sources]

    for players in (False, True):
        path = Path(world_bible.build(world, format=format, players=players, campaign_id="known", language="fr"))
        try:
            if format == "pdf":
                pdf = PdfReader(path)
                text = "\n".join(page.extract_text() for page in pdf.pages)
                assert "Mois" in text and "Jours" in text and "Fêtes" in text
                assert re.search(r"(?m)^Aube\s+30$", text)
                assert re.search(r"(?m)^5 Aube\s+Harbour Fair$", text)
            else:
                with ZipFile(path) as archive:
                    xhtml = [archive.read(name) for name in archive.namelist() if name.endswith(".xhtml")]
                docs = [ElementTree.fromstring(page) for page in xhtml]
                ns = {"x": "http://www.w3.org/1999/xhtml"}
                tables = [table for doc in docs for table in doc.findall(".//x:table", ns)]
                headings = [[cell.text for cell in table.findall("x:thead/x:tr/x:th[@scope='col']", ns)]
                            for table in tables]
                assert ["Mois", "Jours"] in headings and ["Date", "Fêtes"] in headings
                rows = [(row[0].text, row[1].text) for table in tables for row in table.findall("x:tbody/x:tr", ns)]
                assert ("Aube", "30") in rows
                assert ("Hollow Days", "5") in rows
                assert ("5 Aube", "Harbour Fair") in rows
                text = "\n".join(" ".join(doc.itertext()) for doc in docs)
            assert "Westhaven & Coast" in text and "Aube" in text and "Harbour Fair" in text
            assert "Hollow Days" in text
            assert not re.search(r'\[\s*[\'"]A day is|[\'"],\s+[\'"]A year is', text)
            assert ("A day is 24.0 hours" in text) is not players
            for private in ("Other Court", "Secret Vigil", "Unrevealed Founding"):
                assert (private in text) is not players
            assert "GM's private planning" not in text and "GM Archive" not in text
        finally:
            path.unlink()
    assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in sources] == before


def test_a_player_atlas_draws_the_globe_and_blacks_out_what_the_party_has_not_seen(tmp_path, monkeypatch):
    from world import map_tiles

    size = map_tiles.TILE_SIZE
    tile = tmp_path / "tile.png"
    Image.new("RGB", (size + 8, size + 8), (200, 60, 20)).save(tile)
    monkeypatch.setattr(world_bible, "_layers", lambda *_: {"relief": "r1"})
    monkeypatch.setattr(map_tiles, "render_tile", lambda *_args, **_kwargs: str(tile))

    def drawn(fog):
        [(_label, data)] = world_bible._atlas(str(tmp_path), {"fog": fog}, 6371.0)
        return Image.open(io.BytesIO(data)).convert("RGB")

    seen = drawn({"enabled": False})
    assert seen.size == (2 * size, size) and seen.getpixel((size, size // 2))[0] > 180
    hidden = drawn({"enabled": True, "reveals": []})
    assert max(channel[1] for channel in hidden.getextrema()) < 60
