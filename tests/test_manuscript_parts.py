"""Parts of a book: a chapter may open a Part, which prints as its own title
page in every export and in Read, labelled in the book's language; and a
book's fixed publication date dates its copyright notice."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from world.manuscript import (create_book, create_chapter, export_book, list_manuscript,
                              set_book_style, set_chapter_details)
from world.manuscript.base import ManuscriptError
from world.manuscript.book_language import book_parts, copyright_text, roman
from world.manuscript.omnibus import export_omnibus
from world.manuscript.storage import normalise_style

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _book(tmp_path: Path, **style) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    for title in ("The Ford", "The Hill", "The Sea"):
        create_chapter(str(world), "Book", title, markdown=f"{title} text.\n")
    set_chapter_details(str(world), "Book", "The Ford", {"part": "The Road North"})
    set_chapter_details(str(world), "Book", "The Sea", {"part": "  The   Coast "})
    set_book_style(str(world), "Book", {"contents_page": True, **style})
    return str(world)


def test_a_part_is_kept_on_the_chapter_that_opens_it(tmp_path):
    world = _book(tmp_path)
    rows = list_manuscript(world)["books"][0]["chapters"]
    assert [row["part"] for row in rows] == ["The Road North", "", "The Coast"]
    assert roman(4) == "IV" and roman(1999) == "MCMXCIX"
    assert book_parts(rows, "de") == [
        {"label": "Teil I", "title": "The Road North", "line": "Teil I: The Road North"}, None,
        {"label": "Teil II", "title": "The Coast", "line": "Teil II: The Coast"}]
    assert book_parts(rows, "fr")[2]["line"] == "Partie II\u00a0: The Coast"


def test_every_export_prints_part_pages_and_lists_them(tmp_path):
    world = _book(tmp_path, language="es")
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert document.count(">Parte I<") == 1 and ">Parte I: The Road North<" in document
    assert document.index(">Parte II<") < document.index("The Sea text.")
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert "**Parte II: The Coast**" in markdown and "\n# Parte I: The Road North\n" in markdown
    page = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert '<section class="part"><h1>Parte II</h1><p class="part-title">The Coast</p></section>' in page
    assert '<li class="part">Parte I: The Road North</li>' in page
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        names = bundle.namelist()
        nav = bundle.read("OEBPS/nav.xhtml").decode("utf-8")
        opf = bundle.read("OEBPS/content.opf").decode("utf-8")
    assert "OEBPS/part-001.xhtml" in names and "OEBPS/part-003.xhtml" in names
    assert opf.index('idref="part-003"') < opf.index('idref="c3"')
    assert ">Parte II: The Coast</a>" in nav


def test_the_scrivener_bundle_carries_parts_and_brings_them_back(tmp_path):
    import base64
    from xml.etree import ElementTree as ET

    from studio_routes.world_actions import post_writing_import

    world = _book(tmp_path)
    raw = Path(export_book(world, "Book", "scrivener")["path"]).read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
        rtf = bundle.read("Book.rtf").decode("ascii")
        opml = ET.fromstring(bundle.read("Book Binder.opml"))
        meta = json.loads(bundle.read("atlas-manuscript-manifest.json"))
    # The RTF prints each Part's title page before the chapter opening it.
    assert rtf.index(r"\b Part II\b0") < rtf.index("The Sea text.")
    assert r"\i The Road North\i0" in rtf
    # In the binder, chapters sit inside their Part as in a Scrivener Draft.
    shelf = opml.find("body")
    assert [node.get("text") for node in shelf] == ["Part I: The Road North", "Part II: The Coast"]
    assert [node.get("text") for node in shelf[0]] == ["Chapter 1: The Ford", "Chapter 2: The Hill"]
    assert opml.findtext("head/title") == "Book"
    assert [row["part"] for row in meta["scene_metadata"]] == ["The Road North", "", "The Coast"]

    data_url = "data:application/zip;base64," + base64.b64encode(raw).decode()
    response = post_writing_import("w", world, {
        "source": "scrivener", "filename": "Book_scrivener.zip", "data_url": data_url,
        "create_book": True, "book_title": "Again"}, {})
    assert response.status == 201, response.body
    again = next(book for book in list_manuscript(world)["books"] if book["id"] == "Again")
    assert [row["part"] for row in again["chapters"]] == ["The Road North", "", "The Coast"]


def test_an_omnibus_keeps_each_book_parts(tmp_path):
    world = _book(tmp_path)
    book_id = list_manuscript(world)["books"][0]["id"]
    text = Path(export_omnibus(world, [book_id], "markdown", "Saga", lang="de")["path"]).read_text(encoding="utf-8")
    assert "# Teil I: The Road North" in text and "# Teil II: The Coast" in text


def test_a_fixed_publication_date_dates_the_notice():
    style = normalise_style({"copyright_notice": True, "author": "Ana", "publication_date": "2024-03-05"})
    notice = copyright_text(style, "en")
    assert notice.startswith("Copyright © 2024 Ana") and "This edition: 5 March 2024" in notice
    assert normalise_style({"publication_date": ""})["publication_date"] == ""
    with pytest.raises(ManuscriptError):
        normalise_style({"publication_date": "2024-02-30"})


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_read_view_parts_and_date_match_the_exports():
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const say = (key, values = {{}}) => ({{'Part {{number}}': 'Teil {{number}}'}}[key] || key)
          .replace(/\\{{(\\w+)\\}}/g, (m, n) => String(values[n]));
        console.log(JSON.stringify({{
          parts: T.bookParts([{{ part: 'A' }}, {{}}, {{ part: 'B' }}], say).map(p => p && T.partLine(p)),
          notice: T.copyrightText({{ copyright_notice: true, publication_date: '2024-03-05' }}),
        }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["parts"] == ["Teil I: A", None, "Teil II: B"]
    assert "Copyright © 2024" in out["notice"] and "5 March 2024" in out["notice"]
