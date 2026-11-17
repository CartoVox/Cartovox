"""E-books: the EPUB 3 and the Kindle variant of a book, and the structural
check they pass before they are downloaded (world/manuscript/ebook.py,
world/manuscript/ebook_check.py)."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image

from world.manuscript import ManuscriptError, create_book, create_chapter, export_book, set_book_style, update_manuscript
from world.manuscript.ebook_check import check_epub, ebook_report
from world.manuscript.presets import preset_rows
from world.manuscript.storage import clean_isbn
from world.ui_text import say

OPF = "{http://www.idpf.org/2007/opf}"
DC = "{http://purl.org/dc/elements/1.1/}"

CHAPTER = (
    "The road ran *north* to the ford.[^1]\n\n"
    "Out of Harrowgate ran the rain, with <!-- atlas:note id=n1 -->a private note<!-- /atlas:note --> inside, "
    "and <!-- atlas:ins id=s1 -->a proposal<!-- /atlas:ins --> unaccepted.\n\n"
    "<!-- atlas:scene id=s2 -->\n\nMorning came grey.\n\n"
    "![[01_relief.png]]\n\n"
    "[^1]: The ford is older than the road.\n")


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"names": {"world": "Erebor"}}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    Image.new("RGB", (300, 200), "teal").save(world / "01_relief.png")
    return str(world)


def _book(tmp_path: Path, **style) -> str:
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=CHAPTER)
    create_chapter(world, "Book", "Two", markdown="Second chapter.\n")
    update_manuscript(world, {"action": "set_details", "book": "Book", "chapter": "Two",
                              "details": {"part": "The Coast"}})
    set_book_style(world, "Book", {"author": "A. Writer", "dedication": "For the ferryman", **style})
    return world


def _read(path: str) -> zipfile.ZipFile:
    return zipfile.ZipFile(path)


def test_an_epub_is_a_sound_epub_3_with_its_metadata(tmp_path):
    world = _book(tmp_path, series="The Salt Road", series_number="2", isbn="978-0-306-40615-7",
                  description="A ferryman's year.", subjects="Fantasy, Rivers", language="fr",
                  publication_date="2026-11-11", cover_image="01_relief.png")
    result = export_book(world, "Book", "epub")
    data = Path(result["path"]).read_bytes()
    assert check_epub(data) == []
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        first = book.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
        opf = ET.fromstring(book.read("OEBPS/content.opf"))
        names = set(book.namelist())
        nav = book.read("OEBPS/nav.xhtml").decode()
        ncx = book.read("OEBPS/toc.ncx").decode()
    metadata = opf.find(f"{OPF}metadata")
    assert metadata.find(f"{DC}identifier").text == "urn:isbn:9780306406157"
    assert metadata.find(f"{DC}language").text == "fr"
    assert metadata.find(f"{DC}creator").text == "A. Writer"
    assert [row.text for row in metadata.iter(f"{DC}subject")] == ["Fantasy", "Rivers"]
    assert metadata.find(f"{DC}description").text == "A ferryman's year."
    metas = {row.get("property"): row.text for row in metadata.iter(f"{OPF}meta") if row.get("property")}
    assert metas["belongs-to-collection"] == "The Salt Road" and metas["group-position"] == "2"
    # Manifest and spine agree: every spine entry is a manifest page, every
    # file in the book is in the manifest, and the NCX is the spine's toc.
    items = {row.get("id"): row for row in opf.iter(f"{OPF}item")}
    spine = opf.find(f"{OPF}spine")
    assert spine.get("toc") == "ncx" and items["ncx"].get("href") == "toc.ncx"
    refs = [row.get("idref") for row in spine]
    assert refs[:3] == ["cover", "title", "dedication"] and refs.index("part-002") < refs.index("c2")
    assert {f"OEBPS/{row.get('href')}" for row in items.values()} == names - {"mimetype", "META-INF/container.xml",
                                                                                  "OEBPS/content.opf"}
    assert [row.get("id") for row in items.values() if "nav" in (row.get("properties") or "")] == ["nav"]
    # The Part holds its chapter in both contents lists.
    assert 'class="part"><a href="part-002.xhtml">' in nav and 'epub:type="landmarks"' in nav
    assert ncx.index("part-002.xhtml") < ncx.index("chapter-002.xhtml")
    assert ncx.count("<navPoint") == 3


def test_the_chapter_text_is_the_text_as_written_without_comments_or_notes(tmp_path):
    world = _book(tmp_path, opening="drop-cap")
    with _read(export_book(world, "Book", "epub")["path"]) as book:
        chapter = book.read("OEBPS/chapter-001.xhtml").decode()
        names = book.namelist()
    ET.fromstring(chapter.encode())
    assert "<em>north</em>" in chapter and 'class="scene-break"' in chapter
    assert "atlas:" not in chapter and "a private note" in chapter and "a proposal" not in chapter
    # Footnotes are kept as pop-up notes unless the book leaves them out.
    assert 'epub:type="noteref"' in chapter and 'epub:type="footnote"' in chapter
    # The opening is a floated span, which Kindle draws; the map has its alt text.
    assert '<span class="drop">T</span>' in chapter
    assert '<img src="images/01_relief.png" alt="Relief"/>' in chapter and "OEBPS/images/01_relief.png" in names
    set_book_style(world, "Book", {"ebook_footnotes": False})
    with _read(export_book(world, "Book", "epub")["path"]) as book:
        chapter = book.read("OEBPS/chapter-001.xhtml").decode()
    assert "older than the road" not in chapter and "[^1]" not in chapter
    assert check_epub(Path(export_book(world, "Book", "epub")["path"]).read_bytes()) == []


def test_the_kindle_variant_holds_to_kdp_rules(tmp_path):
    world = _book(tmp_path, cover_image="01_relief.png", font="inter", heading_font="display")
    result = export_book(world, "Book", "kindle")
    assert result["download_name"] == "Book-kindle.epub"
    data = Path(result["path"]).read_bytes()
    assert check_epub(data, kindle=True) == []
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        names = book.namelist()
        opf = book.read("OEBPS/content.opf").decode()
        css = book.read("OEBPS/style.css").decode()
        with Image.open(io.BytesIO(book.read("OEBPS/images/cover.jpg"))) as cover:
            assert cover.size == (1600, 2560)
    # Kindle puts the cover first itself, and wants the contents in the book.
    assert "OEBPS/cover.xhtml" not in names and 'idref="nav"' in opf
    assert "first-letter" not in css and "vh" not in css
    assert not any("Variable" in name for name in names)
    # The EPUB embeds the shipped faces, variable ones too.
    with _read(export_book(world, "Book", "epub")["path"]) as book:
        assert {"OEBPS/fonts/Archivo-Variable.ttf", "OEBPS/fonts/Cinzel-Variable.ttf"} <= set(book.namelist())


def test_book_maps_and_an_uploaded_cover_reach_the_book(tmp_path):
    world = _book(tmp_path, ebook_maps=True, contents_page=True)
    figures = Path(world) / "renders" / "manuscript" / "figures"
    figures.mkdir(parents=True)
    Image.new("RGB", (120, 180), "white").save(figures / "book-map-5x8-single.png")
    buffer = io.BytesIO()
    Image.new("RGB", (500, 800), "navy").save(buffer, "PNG")
    update_manuscript(world, {"action": "add_research", "book": "Book", "name": "Art.png",
                              "data": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()})
    set_book_style(world, "Book", {"ebook_cover": "research/Art.png"})
    data = Path(export_book(world, "Book", "epub")["path"]).read_bytes()
    assert check_epub(data) == []
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        maps = book.read("OEBPS/maps.xhtml").decode()
        with Image.open(io.BytesIO(book.read("OEBPS/images/cover.jpg"))) as cover:
            assert cover.size == (500, 800)   # finished art is kept as drawn
    assert 'alt="Map of Erebor"' in maps


def test_the_check_finds_broken_structure():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", (
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'))
        book.writestr("OEBPS/content.opf", (
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title></metadata>'
            '<manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="a" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="a"/><itemref idref="z"/></spine></package>'))
        book.writestr("OEBPS/a.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body><p id="x"/><p id="x"><b></p></body></html>')
        book.writestr("OEBPS/stray.css", "p {}")
    messages = [say(row["message"], "en") for row in check_epub(buffer.getvalue())]
    for expected in ("must be stored without compression", "unique identifier is missing", "has no language",
                     "modified date", "share the id a", "b.xhtml, which is not in the e-book",
                     "stray.css is in the e-book but not in its manifest", "exactly one navigation document",
                     "names z, which is not in the manifest", "not well-formed XML"):
        assert any(expected in message for message in messages), expected


def test_the_report_and_presets(tmp_path):
    world = _book(tmp_path)
    report = ebook_report(world, "Book", "kindle", lang="de")
    assert report["format"] == "kindle" and report["errors"] == 0
    assert report["epubcheck"] in ("unavailable", "passed", "failed", "error") and report["epubcheck_note"]
    with pytest.raises(ManuscriptError):
        ebook_report(world, "Book", "docx")
    rows = {row["id"]: row for row in preset_rows({"export_presets": []})}
    assert (rows["ebook"]["name"], rows["ebook"]["format"]) == ("Ebook (EPUB)", "epub")
    assert (rows["kindle"]["name"], rows["kindle"]["format"]) == ("Kindle", "kindle")
    assert export_book(world, "Book", None, "kindle")["download_name"] == "Book-kindle.epub"


def test_isbns_must_hold_their_check_digit():
    assert clean_isbn("978-0-306-40615-7") == "9780306406157"
    assert clean_isbn("0-306-40615-2") == "0306406152"
    assert clean_isbn("") == ""
    with pytest.raises(ManuscriptError):
        clean_isbn("978-0-306-40615-8")
