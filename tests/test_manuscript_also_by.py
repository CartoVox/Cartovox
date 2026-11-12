"""The Also by page: an author's other books after the chapters, headed with
the author's name in the book's language, in Read and every export."""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, set_book_style
from world.manuscript.export import _matter

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    return str(world)


def test_the_also_by_page_is_headed_with_the_author_in_the_books_language():
    style = {"also_by": "The Salt Road\nThe Ninth Ford", "author": "Ilse Varn", "language": "de"}
    [(key, heading, text)] = _matter(style, "back")
    assert (key, text) == ("also_by", "The Salt Road\nThe Ninth Ford")
    assert heading == "Von Ilse Varn außerdem erschienen"
    # A book with no author named keeps a heading of its own.
    assert _matter({"also_by": "The Salt Road", "language": "en"}, "back")[0][1] == "Also by the author"
    assert _matter({"also_by": "  ", "author": "Ilse Varn"}, "back") == []


def test_the_also_by_page_prints_after_about_the_author_in_word_epub_and_markdown(tmp_path):
    world = _world(tmp_path)
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown="The ford was cold.\n")
    set_book_style(world, "Book", {"author": "Ilse Varn", "about_author": "She lives by a river.",
                                   "also_by": "The Salt Road\nThe Ninth Ford", "language": "en"})
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    assert markdown.index("She lives by a river.") < markdown.index("Also by Ilse Varn") < markdown.index("The Ninth Ford")
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        assert "Also by Ilse Varn" in bundle.read("word/document.xml").decode("utf-8")
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        page = bundle.read("OEBPS/also-by.xhtml").decode("utf-8")
    assert "The Salt Road<br/>The Ninth Ford" in page and 'epub:type="appendix"' in page


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_list_my_other_books_follows_each_series_and_the_author():
    script = f"""
        const Text = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const books = [
          {{ id: 'c', title: 'Three', series_follows: 'b', style: {{ author: 'Ilse' }} }},
          {{ id: 'here', title: 'This one', style: {{ author: 'Ilse' }} }},
          {{ id: 'b', title: 'Two', series_follows: 'a', style: {{ author: 'ilse ' }} }},
          {{ id: 'x', title: 'Stranger', style: {{ author: 'Someone else' }} }},
          {{ id: 'a', title: 'One', style: {{}} }},
          {{ id: 'loop1', title: 'Loop', series_follows: 'loop2', style: {{}} }},
          {{ id: 'loop2', title: 'Pool', series_follows: 'loop1', style: {{}} }},
        ];
        process.stdout.write(JSON.stringify([
          Text.alsoByTitles(books, books[1]),
          Text.alsoByTitles(books, {{ id: 'here', style: {{}} }}).length,
        ]));
    """
    titles, every = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                              check=True).stdout)
    # A series in reading order, another author's book left out, a loop listed once each.
    assert titles == ["One", "Two", "Three", "Loop", "Pool"]
    assert every == 6
