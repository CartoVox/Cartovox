from pathlib import Path
from zipfile import ZipFile

from pypdf import PdfReader

from world import world_bible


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
