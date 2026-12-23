"""A book's own words -- Contents, chapter labels, back-page headings, the
standard copyright notice and its date -- print in the book's language."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, set_book_style
from world.manuscript.base import ManuscriptError
from world.manuscript.book_language import book_language, chapter_heading, copyright_text, long_date
from world.manuscript.omnibus import export_omnibus

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DAY = time.strptime("2026-11-11", "%Y-%m-%d")


def _book(tmp_path: Path, **style) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "The Ford", markdown="The road ran north.\n")
    create_chapter(str(world), "Book", "Prolog", markdown="Morning came grey.\n")
    set_book_style(str(world), "Book", {"chapter_numbers": True, "contents_page": True, "author": "Ana Vel",
                                        "acknowledgements": "Thanks.", "about_author": "Ana writes.", **style})
    return str(world)


def test_auto_follows_the_interface_and_a_chosen_language_wins():
    assert book_language({"language": "auto"}, "de") == "de"
    assert book_language({"language": "auto"}, "xx") == "en"
    assert book_language({"language": "pl"}, "de") == "pl"
    from world.manuscript.storage import normalise_style
    with pytest.raises(ManuscriptError):
        normalise_style({"language": "klingon"})


def test_chapter_labels_and_dates_in_each_language():
    assert chapter_heading("The Ford", 3, "de") == "Kapitel 3: The Ford"
    assert chapter_heading("The Ford", 3, "fr") == "Chapitre 3\u00a0: The Ford"
    assert chapter_heading("Rozdział pierwszy", 1, "pl") == "Rozdział pierwszy"
    assert long_date(DAY, "de") == "11. November 2026"
    assert long_date(DAY, "es") == "11 de noviembre de 2026"
    assert long_date(DAY, "pl") == "11 listopada 2026"
    notice = copyright_text({"copyright_notice": True, "author": "Ana Vel", "copyright": "ISBN 1"}, "fr", DAY)
    assert notice.startswith("© Ana Vel, 2026\nTous droits réservés.")
    assert "Cette édition\u00a0: 11 novembre 2026" in notice and notice.endswith("ISBN 1")
    assert copyright_text({"copyright": "Mine"}, "de", DAY) == "Mine"


def test_every_export_prints_the_book_words_in_its_language(tmp_path):
    world = _book(tmp_path, language="de", copyright_notice=True)
    with zipfile.ZipFile(export_book(world, "Book", "docx", lang="fr")["path"]) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert ">Inhalt<" in document and "Kapitel 1: The Ford" in document
    assert ">Prolog<" in document and "Kapitel 2" not in document
    assert "Alle Rechte vorbehalten." in document and ">Danksagung<" in document and "Über den Autor" in document
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert "von Ana Vel" in markdown and "## Inhalt" in markdown and "## Kapitel 1: The Ford" in markdown
    page = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert '<html lang="de">' in page and "<h2>Inhalt</h2>" in page
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        opf = bundle.read("OEBPS/content.opf").decode("utf-8")
        chapter = bundle.read("OEBPS/chapter-001.xhtml").decode("utf-8")
    assert "<dc:language>de</dc:language>" in opf and 'xml:lang="de"' in chapter
    assert "Kapitel 1: The Ford" in chapter


def test_the_app_language_is_the_default(tmp_path):
    world = _book(tmp_path)
    markdown = Path(export_book(world, "Book", "markdown", lang="es")["path"]).read_text(encoding="utf-8")
    assert "## Índice" in markdown and "Capítulo 1: The Ford" in markdown and "## Agradecimientos" in markdown
    english = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert "## Contents" in english and "## Chapter 1: The Ford" in english


def test_an_omnibus_labels_its_books_in_the_first_book_language(tmp_path):
    world = _book(tmp_path, language="pt")
    from world.manuscript import list_manuscript
    book_id = list_manuscript(world)["books"][0]["id"]
    path = export_omnibus(world, [book_id], "markdown", "Saga", lang="de")["path"]
    text = Path(path).read_text(encoding="utf-8")
    assert "Livro 1: Book" in text and "Capítulo 1: The Ford" in text


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_read_view_words_match_the_exports():
    catalogue = json.loads((ROOT / "web" / "locales" / "pl.json").read_text(encoding="utf-8"))["messages"]
    wanted = ("Chapter {number}: {title}", "All rights reserved.", "This edition: {date}", "{day} November {year}")
    messages = json.dumps({key: catalogue[key] for key in wanted})
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const messages = {messages};
        const say = (key, values = {{}}) => (messages[key] || key).replace(/\\{{(\\w+)\\}}/g, (m, n) => String(values[n]));
        const style = {{ chapter_numbers: true, copyright_notice: true, author: 'Ana', language: 'pl' }};
        console.log(JSON.stringify({{
          code: T.bookLanguage(style, 'de'), auto: T.bookLanguage({{ language: 'auto' }}, 'fr'),
          heading: T.chapterHeading({{ title: 'Brod' }}, 2, style, say),
          named: T.chapterHeading({{ title: 'Epilog' }}, 2, style, say),
          notice: T.copyrightText(style, say, new Date(2026, 10, 11)),
        }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["code"] == "pl" and out["auto"] == "fr"
    assert out["heading"] == "Rozdział 3: Brod" and out["named"] == "Epilog"
    assert "Wszelkie prawa zastrzeżone." in out["notice"] and "11 listopada 2026" in out["notice"]


def test_a_prologue_or_front_matter_takes_no_chapter_number(tmp_path):
    """A Prologue took number 1, so the first chapter printed "Chapter 2";
    an imported "Front matter" printed as "Chapter 1: Front matter" beside
    the book's own Chapter 1 (QA116S turn 4). Every export and the Read view
    count only the chapters that take a number."""
    from world.manuscript.book_language import chapter_numbers
    assert chapter_numbers(["Prologue", "The Ford", "The Bell", "Epilogue", "The Sea"]) == [1, 1, 2, 2, 3]
    assert chapter_numbers(["Front matter", "The Ford"]) == [1, 1]
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    create_book(str(world), "Book")
    for title in ("Front matter", "Prologue", "The Ford", "The Bell"):
        create_chapter(str(world), "Book", title, markdown=f"{title} text.\n")
    set_book_style(str(world), "Book", {"chapter_numbers": True, "language": "en"})
    for fmt in ("html", "epub", "docx"):
        path = export_book(str(world), "Book", fmt)["path"]
        if fmt == "html":
            said = Path(path).read_text(encoding="utf-8")
        else:
            with zipfile.ZipFile(path) as archive:
                said = " ".join(archive.read(name).decode("utf-8", "replace")
                                for name in archive.namelist() if name.endswith((".xml", ".xhtml")))
        assert "Chapter 1: The Ford" in said and "Chapter 2: The Bell" in said, fmt
        assert "Chapter 1: Front matter" not in said and "Chapter 3" not in said, fmt
    if NODE:
        script = f"""
            const T = require({json.dumps(str(ROOT / 'web' / 'manuscript-text.js'))});
            const rows = ['Front matter', 'Prologue', 'The Ford', 'The Bell'].map(title => ({{ title }}));
            console.log(JSON.stringify(rows.map((row, index) =>
              T.chapterHeading(row, index, {{ chapter_numbers: true }}, undefined, rows))));
        """
        out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                        check=True).stdout)
        assert out == ["Front matter", "Prologue", "Chapter 1: The Ford", "Chapter 2: The Bell"]


@pytest.mark.parametrize("form", ["docx", "epub"])
def test_a_control_character_from_an_old_text_file_leaves_the_book_readable(tmp_path, form):
    """An escape or a printer's code in an imported text made a Word file
    Word called damaged, and an e-book no reader opened."""
    import xml.etree.ElementTree as ET
    world = _book(tmp_path, dedication="For \x01you,\x0bas Word breaks a line.\x0cAnd a page.")
    create_chapter(world, "Book", "Old", markdown="The \x1bold\x02 road.\n")
    with zipfile.ZipFile(export_book(world, "Book", form)["path"]) as bundle:
        parts = {name: bundle.read(name) for name in bundle.namelist()
                 if name.endswith((".xml", ".xhtml", ".opf", ".ncx"))}
    for name, data in parts.items():
        ET.fromstring(data)
    assert any("The old road." in data.decode("utf-8") for data in parts.values())


def test_a_control_character_leaves_a_beta_readers_and_a_transferred_word_file_readable():
    import io
    import xml.etree.ElementTree as ET
    from world.manuscript.docx_roundtrip import build_beta_docx_bytes
    from world.writing_interchange import _combined_docx
    words = "The \x1bold road."
    for data in (build_beta_docx_bytes("One", words), _combined_docx([{"title": "One", "markdown": words}])):
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            ET.fromstring(bundle.read("word/document.xml"))
            assert "The old road." in bundle.read("word/document.xml").decode("utf-8")
