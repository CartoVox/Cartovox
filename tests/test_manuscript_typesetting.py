"""How a book is set on the page: title headings, openings, breaks and matter."""

from __future__ import annotations

import json
import shutil
import subprocess
import io
import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book
from world.manuscript.export import without_title_heading

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return str(world)


def test_a_first_heading_that_repeats_the_title_is_printed_once():
    titles = ("The Ferry", "Chapter 1: The Ferry")
    assert without_title_heading("# The Ferry\n\nShe walked.\n", titles) == "She walked.\n"
    assert without_title_heading("## *the ferry.*\nShe walked.", titles) == "She walked."
    assert without_title_heading("# Chapter 1: The Ferry\n\nText", titles) == "Text"
    # A different heading, or a heading that is not first, is the author's.
    assert without_title_heading("# Before the Ferry\n\nText", titles).startswith("# Before")
    assert without_title_heading("Text\n\n# The Ferry\n", titles).endswith("# The Ferry\n")


def test_exports_print_the_chapter_title_once(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "The Ferry", markdown="# The Ferry\n\nShe walked to the river.\n")
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert markdown.count("The Ferry") == 1, markdown
    html = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert html.count("The Ferry</h") == 1
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        assert bundle.read("word/document.xml").decode("utf-8").count(">Chapter 1: The Ferry<") == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_read_view_uses_the_same_title_rule():
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const titles = ['The Ferry', 'Chapter 1: The Ferry'];
        process.stdout.write(JSON.stringify([
          T.withoutTitleHeading('# The Ferry\\n\\nShe walked.\\n', titles),
          T.withoutTitleHeading('## *the ferry.*\\nShe walked.', titles),
          T.withoutTitleHeading('# Before the Ferry\\n\\nText', titles),
          T.withoutTitleHeading('Text\\n\\n# The Ferry\\n', titles),
        ]));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out == ["She walked.\n", "She walked.", "# Before the Ferry\n\nText",
                   "Text\n\n# The Ferry\n"]


# --------------------------------------------------------------------------
# Book target and finish date
# --------------------------------------------------------------------------

def test_book_target_and_finish_date_save_one_field_at_a_time(tmp_path):
    from world.manuscript import update_manuscript
    from world.manuscript.base import ManuscriptError
    world = _world(tmp_path)
    create_book(world, "Book")

    def goals(listing):
        return listing["book"]["goals"]

    update_manuscript(world, {"action": "set_goal", "book": "Book", "daily_words": 500})
    update_manuscript(world, {"action": "set_goal", "book": "Book", "book_words": 90000})
    saved = goals(update_manuscript(
        world, {"action": "set_goal", "book": "Book", "deadline": "2027-03-01"}))
    assert (saved["daily_words"], saved["book_words"], saved["deadline"]) == (500, 90000, "2027-03-01")
    assert goals(update_manuscript(
        world, {"action": "set_goal", "book": "Book", "deadline": ""}))["deadline"] == ""
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "set_goal", "book": "Book", "deadline": "March"})


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_book_pace_counts_the_days_left_including_today():
    script = f"""
        const Text = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        globalThis.AtlasManuscriptText = Text;
        const Tools = require({json.dumps((ROOT / 'web' / 'manuscript-tools.js').as_posix())});
        process.stdout.write(JSON.stringify([
          Tools.bookPace({{ words: 10000, target: 40000, deadline: '2027-01-10', today: '2027-01-01' }}),
          Tools.bookPace({{ words: 10000, target: 40000, deadline: '2026-12-31', today: '2027-01-01' }}),
          Tools.bookPace({{ words: 50000, target: 40000, deadline: '2027-01-10', today: '2027-01-01' }}),
          Tools.bookPace({{ words: 10, target: 0 }}),
          Tools.historyDays({{ '2027-01-01': 300, '2026-12-30': 50 }}, '2027-01-01', 3),
        ]));
    """
    pace, late, done, none, days = json.loads(subprocess.run(
        [NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert (pace["days"], pace["perDay"], pace["share"], pace["left"]) == (10, 3000, 25, 30000)
    assert late["late"] and late["perDay"] is None
    assert done["left"] == 0 and done["share"] == 100
    assert none is None
    assert days == [{"date": "2026-12-30", "words": 50}, {"date": "2026-12-31", "words": 0},
                    {"date": "2027-01-01", "words": 300}]


# --------------------------------------------------------------------------
# Chapter openings and scene breaks
# --------------------------------------------------------------------------

SCENED = ("The road ran north. She walked it alone that night.\n\n"
          "<!-- atlas:scene id=s2 -->\n\nMorning came grey.\n")


def test_openings_and_ornaments_reach_word_html_and_epub(tmp_path):
    from world.manuscript import set_book_style
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=SCENED)
    set_book_style(world, "Book", {"opening": "both", "scene_break": "fleuron"})
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert 'w:dropCap="drop"' in document and ">T</w:t>" in document
    assert '<w:smallCaps/></w:rPr><w:t xml:space="preserve">he road ran north.' in document
    assert "❦" in document and "* * *" not in document
    html = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert 'class="chapter opening-both"' in html and 'class="first opening"' in html
    assert '<p class="scene-break">❦</p>' in html and html.count('opening"') == 1
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        chapter = bundle.read("OEBPS/chapter-001.xhtml").decode("utf-8")
    assert "opening-both" in chapter and "❦" in chapter


def test_a_plain_book_keeps_its_stars_and_no_drop_cap(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=SCENED)
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert "dropCap" not in document and "smallCaps" not in document
    assert document.count("* * *") == 1


# --------------------------------------------------------------------------
# Front and back matter
# --------------------------------------------------------------------------

MATTER = {
    "copyright": "© 2026 A. Writer\nAll rights reserved.",
    "dedication": "For the ferryman",
    "acknowledgements": "Thanks to the river.",
    "about_author": "A. Writer lives by the sea.",
    "contents_page": True,
}


def _in_order(text, parts):
    places = [text.index(part) for part in parts]
    return places == sorted(places)


def test_matter_pages_wrap_the_chapters_in_every_export(tmp_path):
    from world.manuscript import set_book_style
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="The road ran north.\n")
    create_chapter(world, "Book", "Two", markdown="Morning came grey.\n")
    set_book_style(world, "Book", MATTER)

    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert _in_order(markdown, (
        "All rights reserved.", "For the ferryman", "## Contents", "1. Chapter 1: One",
        "## Chapter 1: One", "## Chapter 2: Two", "## Acknowledgements", "## About the author"))

    html = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert "A. Writer<br/>All rights reserved." in html
    assert '<a href="#chapter-2">Chapter 2: Two</a>' in html
    assert _in_order(html, ("matter-dedication", 'id="chapter-1"', "matter-about-author"))

    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert _in_order(document, ("For the ferryman", ">Contents<", "The road ran north",
                                "Morning came grey", ">About the author<"))
    assert "A. Writer</w:t></w:r><w:r><w:br/></w:r>" in document

    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        names = set(bundle.namelist())
        opf = bundle.read("OEBPS/content.opf").decode("utf-8")
        assert 'epub:type="dedication"' in bundle.read("OEBPS/dedication.xhtml").decode("utf-8")
    assert {"OEBPS/title.xhtml", "OEBPS/copyright.xhtml", "OEBPS/about-author.xhtml"} <= names
    spine = opf[opf.index("<spine"):]
    assert _in_order(spine, [f'idref="{ident}"' for ident in (
        "title", "copyright", "dedication", "nav", "c1", "acknowledgements")])


def test_an_epub_carries_the_cover_picture_as_its_cover(tmp_path):
    from PIL import Image
    from world.manuscript import set_book_style
    world = _world(tmp_path)
    Image.new("RGB", (40, 60), "teal").save(Path(world) / "01_relief.png")
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="The road ran north.\n")
    set_book_style(world, "Book", {"cover_image": "01_relief.png"})
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        opf = bundle.read("OEBPS/content.opf").decode("utf-8")
        cover = bundle.read("OEBPS/images/cover.jpg")
    # The picture is drawn into a cover at the shops' 1:1.6, the title over it.
    assert cover.startswith(b"\xff\xd8")
    with Image.open(io.BytesIO(cover)) as image:
        assert image.size == (1600, 2560)
    assert 'properties="cover-image"' in opf
    spine = opf[opf.index("<spine"):]
    assert _in_order(spine, ['idref="cover"', 'idref="title"', 'idref="c1"'])


def test_ideas_are_kept_with_the_book_and_never_exported(tmp_path):
    from world.manuscript import update_manuscript
    from world.manuscript.base import ManuscriptError, ManuscriptNotFound
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="The road ran north.\n")

    def ideas(command):
        return update_manuscript(world, {"book": "Book", **command})["book"]["ideas"]

    ideas({"action": "add_idea", "text": "The ferryman lied."})
    rows = ideas({"action": "add_idea", "text": "  A storm at Brimwic \n"})
    assert [(row["id"], row["text"]) for row in rows] == [
        ("i2", "A storm at Brimwic"), ("i1", "The ferryman lied.")]
    rows = ideas({"action": "set_idea", "idea": "i1", "text": "The ferryman knew."})
    assert rows[1]["text"] == "The ferryman knew."
    assert [row["id"] for row in ideas({"action": "delete_idea", "idea": "i2"})] == ["i1"]
    with pytest.raises(ManuscriptError):
        ideas({"action": "add_idea", "text": "   "})
    with pytest.raises(ManuscriptNotFound):
        ideas({"action": "set_idea", "idea": "i9", "text": "Gone"})
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert "ferryman" not in markdown


def test_a_book_without_matter_prints_no_extra_pages(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="The road ran north.\n")
    html = Path(export_book(world, "Book", "html")["path"]).read_text(encoding="utf-8")
    assert "matter" not in html.split("<body>", 1)[1]
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        opf = bundle.read("OEBPS/content.opf").decode("utf-8")
    assert 'idref="nav"' not in opf and 'idref="title"' in opf


def test_a_structure_adds_empty_outline_chapters_with_unique_titles(tmp_path):
    from world.manuscript import update_manuscript
    from world.manuscript.base import ManuscriptError
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "Midpoint", markdown="Kept as written.\n")
    book = update_manuscript(world, {"action": "add_structure", "book": "Book",
                                     "structure": "three-acts"})["book"]
    titles = [row["title"] for row in book["chapters"]]
    assert titles[0] == "Midpoint" and titles[1] == "Setup" and "Midpoint 2" in titles
    added = book["chapters"][1:]
    assert len(added) == 8 and {row["status"] for row in added} == {"outline"}
    assert all(row["synopsis"] and row["words"] == 0 for row in added)
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "add_structure", "book": "Book", "structure": "nine-acts"})
