"""Heading pictures: an optional picture above a chapter's title, or above
the title of the Part it opens, from the research shelf or the world's
maps, printed in Read, Print / PDF, EPUB and Word."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from world.manuscript import (ManuscriptError, create_book, create_chapter, export_book, read_chapter,
                              update_manuscript)

ROOT = Path(__file__).resolve().parents[1]


def _png(colour=(180, 40, 40)) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), colour).save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    Image.new("RGB", (60, 30), (20, 90, 160)).save(world / "01_relief.png")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="Ilse woke.\n")
    create_chapter(str(world), "Book", "Two", markdown="The ferry.\n")
    update_manuscript(str(world), {"action": "add_research", "book": "Book", "name": "Crest.png", "data": _png()})
    return str(world)


def _details(world: str, chapter: str, **details) -> dict:
    return update_manuscript(world, {"action": "set_details", "book": "Book", "chapter": chapter,
                                     "details": details})["book"]


def test_a_chapter_keeps_a_shelf_picture_or_a_world_figure_and_says_it_when_opened(tmp_path):
    world = _world(tmp_path)
    _details(world, "One", heading_image="research/Crest.png")
    book = _details(world, "Two", part="The Road", part_image="01_relief.png", heading_image="01_relief.png")
    rows = {row["file"]: row for row in book["chapters"]}
    assert rows["One"]["heading_image"] == "research/Crest.png"
    assert rows["Two"]["part_image"] == "01_relief.png"
    # The opened chapter carries its card, Part and pictures included, so a
    # plan saved from the Plan tab never clears them.
    opened = read_chapter(world, "Book", "Two")
    assert (opened["part"], opened["heading_image"], opened["part_image"]) == ("The Road", "01_relief.png", "01_relief.png")
    with pytest.raises(ManuscriptError):
        _details(world, "One", heading_image="../../etc/passwd.png")
    _details(world, "One", heading_image="")
    assert read_chapter(world, "Book", "One")["heading_image"] == ""


def test_epub_word_and_html_print_the_pictures_above_their_titles(tmp_path):
    world = _world(tmp_path)
    _details(world, "One", heading_image="research/Crest.png")
    _details(world, "Two", part="The Road", part_image="01_relief.png")
    epub = zipfile.ZipFile(export_book(world, "Book", "epub")["path"])
    names = epub.namelist()
    assert "OEBPS/images/art-chapter-001.png" in names and "OEBPS/images/art-part-002.png" in names
    chapter = epub.read("OEBPS/chapter-001.xhtml").decode()
    assert chapter.index('class="heading-art"') < chapter.index("<h2>")
    assert '<img src="images/art-part-002.png"' in epub.read("OEBPS/part-002.xhtml").decode()
    assert 'href="images/art-chapter-001.png" media-type="image/png"' in epub.read("OEBPS/content.opf").decode()
    docx = zipfile.ZipFile(export_book(world, "Book", "docx")["path"])
    document = docx.read("word/document.xml").decode()
    assert sum(name.startswith("word/media/") for name in docx.namelist()) == 2
    # The picture comes before the chapter's title.
    assert document.index("<w:drawing>") < document.index("Chapter 1: One")
    page = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert '<figure class="heading-art"><img src="../../codex/novels/Book/research/Crest.png"' in page


def test_a_picture_taken_off_the_shelf_is_left_out_not_broken(tmp_path):
    world = _world(tmp_path)
    _details(world, "One", heading_image="research/Crest.png")
    update_manuscript(world, {"action": "delete_research", "book": "Book", "file": "Crest.png"})
    epub = zipfile.ZipFile(export_book(world, "Book", "epub")["path"])
    assert not any("art-" in name for name in epub.namelist())
    assert "heading-art" not in epub.read("OEBPS/chapter-001.xhtml").decode()


def test_renaming_a_shelf_picture_keeps_every_heading_on_it_and_removing_it_says_who_lost_it(tmp_path):
    world = _world(tmp_path)
    _details(world, "One", heading_image="research/Crest.png")
    _details(world, "Two", part="The Road", part_image="research/Crest.png", heading_image="01_relief.png")
    renamed = update_manuscript(world, {"action": "rename_research", "book": "Book", "file": "Crest.png",
                                        "title": "House crest"})
    assert renamed["research"]["file"] == "House crest.png"
    rows = {row["file"]: row for row in renamed["manuscript"]["books"][0]["chapters"]}
    assert rows["One"]["heading_image"] == "research/House crest.png"
    assert (rows["Two"]["part_image"], rows["Two"]["heading_image"]) == ("research/House crest.png", "01_relief.png")
    assert read_chapter(world, "Book", "One")["heading_image"] == "research/House crest.png"
    epub = zipfile.ZipFile(export_book(world, "Book", "epub")["path"])
    assert {"OEBPS/images/art-chapter-001.png", "OEBPS/images/art-part-002.png"} <= set(epub.namelist())
    removed = update_manuscript(world, {"action": "delete_research", "book": "Book", "file": "House crest.png"})
    assert removed["research"]["lost_pictures"] == [
        {"chapter": "One", "title": "One", "which": "heading"},
        {"chapter": "Two", "title": "Two", "which": "part"}]
    rows = {row["file"]: row for row in removed["manuscript"]["books"][0]["chapters"]}
    assert (rows["One"]["heading_image"], rows["Two"]["part_image"], rows["Two"]["heading_image"]) == (
        "", "", "01_relief.png")
    # A picture with no chapter under it goes quietly.
    update_manuscript(world, {"action": "add_research", "book": "Book", "name": "Loose.png", "data": _png()})
    assert update_manuscript(world, {"action": "delete_research", "book": "Book",
                                     "file": "Loose.png"})["research"]["lost_pictures"] == []


def test_the_markdown_export_carries_the_pictures_and_the_character_arcs(tmp_path):
    world = _world(tmp_path)
    create_chapter(world, "Book", "Three", markdown="Dawn.\n\n<!-- atlas:scene id=s1 -->\n\nThe ford.\n")
    _details(world, "One", heading_image="research/Crest.png")
    _details(world, "Two", part="The Road", part_image="01_relief.png")
    update_manuscript(world, {"action": "set_planning", "book": "Book", "planning": {"character_arcs": [
        {"character": "Ilse", "kind": "turn", "text": "She crosses", "chapter": "Three", "scene": "s1"},
        {"character": "Ilse", "kind": "want", "text": "To find the ferry", "chapter": "One"},
        {"character": "Oren", "kind": "need", "text": "A home", "chapter": "Two"},
    ]}})
    text = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    # Pictures sit above their titles, relative to renders/manuscript/.
    assert text.index("![](<../../codex/novels/Book/research/Crest.png>)") < text.index("## Chapter 1: One")
    assert text.index("![](<../../01_relief.png>)") < text.index("# Part I: The Road")
    # Arcs follow the book, a character at a time, beats in chapter order.
    arcs = text[text.index("## Character arcs"):]
    assert arcs.index("### Ilse") < arcs.index("### Oren")
    assert arcs.index("**Want** (Chapter 1: One): To find the ferry") < arcs.index(
        "**Turning point** (Chapter 3: Three, Scene 2): She crosses")
    assert "**Need** (Chapter 2: Two): A home" in arcs
    # A book without arcs prints no empty section; a picture taken off the shelf is left out.
    update_manuscript(world, {"action": "set_planning", "book": "Book", "planning": {"character_arcs": []}})
    update_manuscript(world, {"action": "delete_research", "book": "Book", "file": "Crest.png"})
    text = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert "Character arcs" not in text and "Crest.png" not in text


def test_read_and_the_plan_tab_offer_the_pictures():
    read = (ROOT / "web" / "manuscript-read.js").read_text(encoding="utf-8")
    panels = (ROOT / "web" / "manuscript-panels.js").read_text(encoding="utf-8")
    assert "partPage(parts[index], row.part_image)" in read and "headingArt(row.heading_image)" in read
    for needle in ("manuscript-plan-heading-art", "manuscript-plan-part-art", "addResearchPicture",
                   "details: { [key]: String(value || '') }"):
        assert needle in panels
