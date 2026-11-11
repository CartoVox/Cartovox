"""How a book is set on the page: title headings, openings, breaks and matter."""

from __future__ import annotations

import json
import shutil
import subprocess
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
