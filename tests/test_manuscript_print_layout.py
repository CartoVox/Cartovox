"""Print layout: page numbers that skip the front matter, trims, gutters,
widow control and the Word drop cap."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, set_book_style
from world.manuscript.base import ManuscriptError
from world.manuscript.export import _docx_drop_cap

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return str(world)


def _document(world: str) -> tuple[str, str]:
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        return (bundle.read("word/document.xml").decode("utf-8"),
                bundle.read("word/settings.xml").decode("utf-8"))


def _book(tmp_path: Path, **style) -> str:
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="The road ran north.\n")
    create_chapter(world, "Book", "Two", markdown="Morning came grey.\n")
    if style:
        set_book_style(world, "Book", style)
    return world


@pytest.mark.parametrize("cover", [True, False])
def test_word_numbers_the_chapters_from_the_start_number_after_the_front_matter(tmp_path, cover):
    world = _book(tmp_path, cover_enabled=cover, dedication="For the ferryman",
                  copyright="© 2026", contents_page=True, page_start=1)
    document, _settings = _document(world)
    sections = document.split("<w:sectPr>")
    # One section for the cover and front pages, one for the chapters.
    assert len(sections) == 3
    front, chapters = sections[1], sections[2]
    assert "For the ferryman" in sections[0] and ">Contents<" in sections[0]
    assert "headerReference" not in front and "footerReference" not in front
    assert '<w:pgNumType w:start="1"/>' in chapters and "The road ran north" not in sections[0]
    # Each front page is its own page, and the section break ends the last.
    assert sections[0].count('<w:br w:type="page"/>') == (3 if cover else 2)


def test_a_book_with_neither_cover_nor_matter_has_one_section(tmp_path):
    document, _settings = _document(_book(tmp_path, cover_enabled=False))
    assert document.count("<w:sectPr>") == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_print_pages_skip_the_front_matter_and_bind_the_gutter():
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const book = {{ title: 'B', chapters: [{{ title: 'One' }}] }};
        const style = {{ cover_enabled: false, dedication: 'For you', contents_page: true,
                         page_start: 5, page_size: '5x8', page_gutter: 'normal', keep_lines: '3' }};
        process.stdout.write(JSON.stringify({{
          names: T.frontPageNames(book, style),
          covered: T.frontPageNames(book, {{ ...style, cover_enabled: true }}),
          css: T.printStyles(book, style),
          plain: T.printStyles(book, {{ cover_enabled: false }}),
        }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out["names"] == ["atlas-ms-title", "atlas-ms-matter"]
    assert out["covered"] == ["atlas-ms-matter", "atlas-ms-matter"]
    css = out["css"]
    assert "size: 480px 768px" in css and "counter-increment: page 4;" in css
    assert re.search(r"@page atlas-ms-matter \{[^}]*counter-increment: page 0;", css)
    assert "atlas-ms-0:first" not in css
    assert "@page atlas-ms-0:right { margin-left: 96px; }" in css
    assert "widows: 3; orphans: 3;" in css
    assert "atlas-ms-0:first { counter-increment: page 1; }" in out["plain"]
    assert ":right" not in out["plain"]


def test_trim_gutter_and_widow_control_reach_word(tmp_path):
    world = _book(tmp_path, page_size="5.5x8.5", page_gutter="wide", keep_lines="off")
    document, settings = _document(world)
    assert '<w:pgSz w:w="7920" w:h="12240"/>' in document
    assert 'w:gutter="540"' in document and "<w:mirrorMargins/>" in settings
    set_book_style(world, "Book", {"page_gutter": "none", "keep_lines": "2"})
    document, settings = _document(world)
    assert 'w:gutter="0"' in document and "mirrorMargins" not in settings
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        assert "<w:widowControl/>" in bundle.read("word/styles.xml").decode("utf-8")
    with pytest.raises(ManuscriptError):
        set_book_style(world, "Book", {"page_size": "7x10"})


def test_a_bleed_grows_the_word_page_on_its_outer_edge_top_and_bottom(tmp_path):
    world = _book(tmp_path, page_size="5.5x8.5", page_margin="normal", print_bleed="0.125in")
    document, settings = _document(world)
    # The trim plus one bleed across, two down; the bound edge has none.
    assert '<w:pgSz w:w="8100" w:h="12600"/>' in document
    assert 'w:top="1260" w:right="1260" w:bottom="1260" w:left="1080"' in document
    assert "<w:mirrorMargins/>" in settings


def test_the_word_drop_cap_spans_three_lines_at_any_spacing():
    # Georgia at the default 17 px (12.75 pt) and 1.65 line spacing.
    size, exact, lowered = _docx_drop_cap("Georgia", 26, 1.65)
    leading = 13 * 1.65 * 1.136
    # Two body lines plus one capital, measured in capitals.
    assert abs(size / 2 * 0.692 - (2 * leading + 13 * 0.692)) < 0.5
    assert exact == round(3 * leading * 20) and 0 < lowered < size
    # Tighter spacing makes a smaller letter; every face gets a size.
    assert _docx_drop_cap("Georgia", 26, 1.5)[0] < size
    assert _docx_drop_cap("Unknown Face", 26, 1.65)[0] > 26 * 3


@pytest.mark.parametrize("kind", ["paperback-title", "paperback-chapter"])
def test_paperback_heads_put_the_author_on_left_hand_pages_in_word(tmp_path, kind):
    world = _book(tmp_path, header=kind, author="Ana Vel")
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        names = bundle.namelist()
        document = bundle.read("word/document.xml").decode("utf-8")
        settings = bundle.read("word/settings.xml").decode("utf-8")
        recto = bundle.read("word/header1.xml").decode("utf-8")
        verso = bundle.read("word/header2.xml").decode("utf-8")
        rels = bundle.read("word/_rels/document.xml.rels").decode("utf-8")
    assert "<w:evenAndOddHeaders/>" in settings and "word/footer2.xml" in names
    assert 'w:type="even" r:id="rIdHeaderEven"' in document and 'w:type="even" r:id="rIdFooterEven"' in document
    assert "header2.xml" in rels and ">Ana Vel<" in verso
    if kind == "paperback-title":
        assert ">Book<" in recto and "STYLEREF" not in recto
    else:
        assert "STYLEREF" in recto and " · " not in recto
    set_book_style(world, "Book", {"header": "title"})
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        assert "word/header2.xml" not in bundle.namelist()
        assert "evenAndOddHeaders" not in bundle.read("word/settings.xml").decode("utf-8")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_print_paperback_heads_change_on_left_hand_pages():
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const book = {{ title: 'B', chapters: [{{ title: 'One' }}] }};
        const style = {{ header: 'paperback-chapter', author: 'Ana', chapter_numbers: true }};
        console.log(JSON.stringify({{ css: T.printStyles(book, style),
          plain: T.printStyles(book, {{ header: 'title' }}) }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert '@page atlas-ms-0:left { @top-center { content: "Ana";' in out["css"]
    assert 'content: "Chapter 1: One"' in out["css"]
    assert "atlas-ms-0:left" not in out["plain"]
