"""What leaves the Write tab in a Word, RTF, web or e-book file is what the
author saw: no stray asterisk or backslash, no badly nested tag."""
import io
import re
import time
import xml.etree.ElementTree as ET
import zipfile

import pytest

from world import inline_text
from world.manuscript import export
from world.writing_interchange import (
    _combined_docx, _combined_rtf, _docx_to_markdown, _rtf_to_markdown, numbered_name)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: As web/vendor/atlas-editor.min.js writes these lines.
CHAPTER = """First *it* **bo** ***both*** and 5 \\* 3 \\[sic\\] C:\\\\temp \\_x\\_ snake_case.

A [site *it*](https://e.org/a_b) and **[bold link](https://e.org)**.

* apples
* pears
  * green
* plums

7. seven
8. eight

Roses are red\\
Violets are blue.[^1]

\\- not a list 🗡️

* * *

After.

[^1]: The *note* 2 \\* 2.
"""
MANIFEST = {"title": "Гора & Sons", "chapters": [{"title": "One", "file": "One"}],
            "style": {"font_size": 17, "line_height": "1.65", "page_size": "a4", "cover_enabled": False,
                      "language": "en", "author": "Ana"}}


def _page(markdown=CHAPTER):
    return {"title": "One", "file": "One", "source": "One.md", "markdown": markdown, "scene_ids": []}


def test_a_line_reads_as_the_editor_reads_it():
    def flat(text):
        return [(p.text, p.bold, p.italic, p.code) for p in inline_text.pieces(text)]
    assert flat("***both*** x") == [("both", True, True, False), (" x", False, False, False)]
    assert flat("***a** b*") == [("a", True, True, False), (" b", False, True, False)]
    assert flat("5 * 3 = 15; snake_case_word") == [("5 * 3 = 15; snake_case_word", False, False, False)]
    assert flat("5 \\* 3 \\[sic\\] C:\\\\t") == [("5 * 3 [sic] C:\\t", False, False, False)]
    assert flat("`a*b` **open") == [("a*b", False, False, True), (" **open", False, False, False)]
    # Each character knows where it stands in the Markdown.
    text = "x **bo\\*ld** y"
    for piece in inline_text.pieces(text):
        assert "".join(text[at] for at in piece.at) == piece.text
    started = time.time()
    inline_text.pieces("*a " * 40000 + "a* *b_ " * 20000)
    assert time.time() - started < 15


def test_a_web_page_and_an_e_book_are_well_formed_and_keep_every_word():
    body, _figures = export._chapter_html(CHAPTER + "\n```\na < b\n  *c*\n```\n", "../")
    root = ET.fromstring(f"<div>{body}</div>")
    assert "<strong><em>both</em></strong>" in body
    assert "5 * 3 [sic] C:\\temp _x_ snake_case." in body
    assert '<a href="https://e.org/a_b">site <em>it</em></a>' in body
    assert '<a href="https://e.org"><strong>bold link</strong></a>' in body
    assert "Roses are red<br/>Violets are blue." in body and '<ol start="7">' in body
    assert root.find("pre/code").text == "a < b\n  *c*"
    assert "\\" not in "".join(root.itertext()).replace("C:\\temp", "")


def test_a_word_file_has_real_lists_breaks_and_links_and_comes_back_the_same():
    raw = export._book_docx(MANIFEST, [_page()])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        parts = {name: archive.read(name).decode() for name in archive.namelist()}
    document = ET.fromstring(parts["word/document.xml"])
    texts = ["".join(t.text or "" for t in p.iter(W + "t")) for p in document.iter(W + "p")]
    assert "First it bo both and 5 * 3 [sic] C:\\temp _x_ snake_case." in texts
    assert "apples" in texts and "seven" in texts and "- not a list 🗡️" in texts
    assert sum(1 for _ in document.iter(W + "numPr")) == 6
    assert '<w:startOverride w:val="7"/>' in parts["word/numbering.xml"]
    assert "<dc:title>Гора &amp; Sons</dc:title><dc:creator>Ana</dc:creator>" in parts["docProps/core.xml"]
    # Word's schema gives an order: defaults before styles, page size before
    # page numbers, a paragraph's alignment after its spacing.
    assert parts["word/styles.xml"].index("docDefaults") < parts["word/styles.xml"].index("<w:style ")
    assert re.search(r"<w:pgSz [^>]*/><w:pgMar [^>]*/><w:pgNumType ", parts["word/document.xml"])
    for block in re.findall(r"<w:pPr>(.*?)</w:pPr>", parts["word/document.xml"]):
        names = [name for name in re.findall(r"<w:(\w+)", block) if name in export._PPR_ORDER]
        assert names == sorted(names, key=export._PPR_ORDER.get)
    back = _docx_to_markdown(raw)
    for line in ("First *it* **bo** ***both*** and 5 \\* 3 [sic] C:\\\\temp \\_x\\_ snake_case.",
                 "A [site *it*](https://e.org/a_b) and [**bold link**](https://e.org).",
                 "- apples\n- pears\n   - green\n- plums\n\n7. seven\n8. eight\n",
                 "Roses are red\\\nViolets are blue.[^1]", "\\- not a list 🗡️", "\n* * *\n",
                 "[^1]: The *note* 2 \\* 2."):
        assert line in back, line


def test_transfers_keep_words_scripts_and_emoji():
    rtf = _rtf_to_markdown(_combined_rtf([_page()]))
    assert "First *it* **bo** ***both*** and 5 \\* 3 [sic]" in rtf
    assert "Roses are red\\\nViolets are blue." in rtf and "🗡️" in rtf and "•\tapples" in rtf
    with zipfile.ZipFile(io.BytesIO(_combined_docx([_page()]))) as archive:
        assert "Heading1" in archive.read("word/styles.xml").decode()
        assert "First " in archive.read("word/document.xml").decode()
    assert numbered_name(3, "Долгая дорога.md") == "003-Долгая-дорога.md"
    assert numbered_name(4, "....md") == "004-page.md"


def _quote_docx(paragraphs, styles):
    """A Word file whose paragraphs name the given styles."""
    body = "".join(
        f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
        f'<w:r><w:t>{text}</w:t></w:r></w:p>'
        for style, text in paragraphs)
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W[1:-1]}"><w:body>{body}</w:body></w:document>')
    style_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W[1:-1]}">'
        + "".join(styles) + "</w:styles>")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml",
                         '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                         '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                         "</Types>")
        archive.writestr("_rels/.rels",
                         '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                         "</Relationships>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", style_xml)
        archive.writestr("word/_rels/document.xml.rels",
                         '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                         "</Relationships>")
    return output.getvalue()


def test_a_word_quote_style_comes_back_as_a_markdown_quote():
    """Word's Quote and Intense Quote, including a style based on Quote and
    a shown name in another language, arrive as Markdown quotes. Exporting
    the chapter to Word and importing it again keeps the quote."""
    raw = export._book_docx(MANIFEST, [_page("He said:\n\n> Stay here.\n\nThen left.\n")])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        document = archive.read("word/document.xml").decode()
        styles = archive.read("word/styles.xml").decode()
    assert 'w:styleId="Quote"' in styles
    assert 'w:val="Quote"' in document
    back = _docx_to_markdown(raw)
    assert "> Stay here." in back
    german = _quote_docx(
        [("Quote", "Bleib hier."), ("IntenseQuote", "Geh."),
         ("MeinZitat", "Warte."), ("Normal", "Dann ging er.")],
        ['<w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>',
         '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Zitat"/>'
         '<w:basedOn w:val="Normal"/></w:style>',
         '<w:style w:type="paragraph" w:styleId="IntenseQuote"><w:name w:val="Intensives Zitat"/>'
         '<w:basedOn w:val="Normal"/></w:style>',
         '<w:style w:type="paragraph" w:styleId="MeinZitat"><w:name w:val="Mein Zitat"/>'
         '<w:basedOn w:val="Quote"/></w:style>'])
    imported = _docx_to_markdown(german)
    assert "> Bleib hier." in imported
    assert "> Geh." in imported
    assert "> Warte." in imported
    assert "Dann ging er." in imported
    assert "> Dann ging er." not in imported


@pytest.mark.parametrize("typed", ["* * *", "***", "#", "~"])
def test_an_ornament_from_word_stays_a_scene_break(typed):
    assert inline_text.escape(typed) == typed


def test_a_writers_tildes_break_a_scene_and_never_turn_the_chapter_into_code():
    """``~~~`` opened a block of code: the rest of the chapter was printed in
    a typewriter face, with the author's private marks showing."""
    chapter = ("He left.\n\n~~~\n\nShe <!-- atlas:note id=n1 -->stayed<!-- /atlas:note --> *all* night.\n\n"
               "<!-- atlas:scene id=s2 -->\n\nThe end.\n\n```\nnever closed\n")
    body, _figures = export._chapter_html(chapter, "../")
    assert "<pre>" not in body and "atlas:" not in body
    assert "stayed <em>all</em> night." in body and "never closed" in body
    raw = export._book_docx(MANIFEST, [{**_page(), "markdown": chapter}])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        document = archive.read("word/document.xml").decode()
    assert "Courier" not in document and "atlas:" not in document

    from world.manuscript.scenes import marked_scene_breaks, split_scenes
    for line in ("~~~", "~ ~ ~", "~~~~~~", "\\~\\~\\~"):
        assert len(split_scenes(marked_scene_breaks(f"He left.\n\n{line}\n\nShe stayed.\n"))) == 2, line


@pytest.mark.parametrize("typed", [
    "__init__", "a __b__ c", "___", "x __y", "snake_case_name", "__\u00e9__",
    "See <https://example.org/a_b> there", "<mailto:a@b.org>"])
def test_words_from_word_read_back_as_the_same_words(typed):
    """A doubled underscore kept one of the two, and an address in angle
    brackets lost them."""
    line = f"{typed} said"
    assert inline_text.plain_text(inline_text.escape(line, words=True)) == line


def test_a_long_run_of_spaces_is_read_at_once():
    """Every space of the run was tried as the start of a line break: a
    pasted line of 30,000 took seconds, and ten times that minutes."""
    import time
    started = time.perf_counter()
    text = "a" + " " * 200_000 + "b"
    assert inline_text.join_breaks(text) == text
    assert time.perf_counter() - started < 2.0
    assert inline_text.join_breaks("one   \n  two\\\nthree") == f"one{inline_text.BREAK}two{inline_text.BREAK}three"
