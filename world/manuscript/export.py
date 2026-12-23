"""Ordered exports: Word, Markdown, a web page, EPUB and a Scrivener bundle."""

from __future__ import annotations

import html
import io
import itertools
import json
import os
import re
import time
import zipfile
from typing import Any, Iterable
from .base import (
    ALSO_BY_HEADING,
    DOCX_FIGURE_MAX_PX,
    DOCX_FONTS,
    EXPORT_DIR,
    EXPORT_FORMATS,
    HEADING_ART_PERCENT,
    HEADING_ART_TALL,
    MATTER_PAGES,
    ManuscriptError,
    PAGE_GUTTERS_TWIPS,
    PAGE_MARGINS_TWIPS,
    PAGE_SIZES_TWIPS,
    PRINT_BLEED_TWIPS,
    SCENE_BREAK_MARKS,
    SCHEMA_VERSION,
    W_NS,
)
from ..inline_text import html_line, join_breaks, pieces
from ..writing_interchange import LIST_ITEM_RE, docx_run, inline_markdown, list_level, numbered_name
from .figures import figure_file, figure_label, figure_options, is_figure_path
from .book_language import book_language, book_parts, chapter_heading, chapter_numbers, copyright_text, words
from . import storage
from .scenes import split_scenes
from .suggestions import as_written
from .storage import _book_dir, _inside, _load_manifest, _novels_root


def _furniture_text(text: str, manifest: dict[str, Any], chapter: str = "") -> str:
    replacements = {"title": manifest["title"], "author": manifest["style"].get("author", ""), "chapter": chapter}
    return re.sub(r"\{(title|author|chapter)\}", lambda match: replacements[match[1]], text)


_NOTE_RE = re.compile(r"<!-- /?atlas:note(?: id=[A-Za-z0-9_-]+)? -->")
#: A markdown footnote, as an import writes it: `[^1]` where the reference
#: stands and `[^1]: …` on a line of its own. Word gets a real footnote back.
_FOOTNOTE_DEF_RE = re.compile(r"^\s*\[\^([^\]\s]+)\]:\s*(.*)$")

#: The editor writes a block of code between lines of backticks. ``~~~`` is a
#: writer's scene break, not one of Markdown's fences.
_FENCE_RE = re.compile(r"^\s*(`{3,})")
LAYOUT_RE = re.compile(r"<!-- atlas:layout align=(left|center|right|justify|inherit) indent=([0-4])(?: style=(plain|first|verse|letter|epigraph))? -->")


def _code_lines(lines: list[str]) -> dict[int, str]:
    """The lines of a chapter's code blocks by number: ``open``, ``code`` or
    ``close``. A block that is never closed is prose, or the rest
    of the chapter would be printed as code."""
    out: dict[int, str] = {}
    at = 0
    while at < len(lines):
        opened = _FENCE_RE.match(lines[at])
        end = next((index for index in range(at + 1, len(lines)) if (closing := _FENCE_RE.match(lines[index]))
                    and closing[1].startswith(opened[1])), None) if opened else None
        if end is not None:
            out.update(dict.fromkeys(range(at + 1, end), "code"))
            out[at], out[end] = "open", "close"
            at = end
        at += 1
    return out


def _portable(text: str) -> str:
    from ..writing_interchange import _portable_markdown
    # A scene marker is CartoVox's own; other tools see the ornament. Notes are
    # private and leave with their anchors.
    text = re.sub(r"^[ \t]*<!-- atlas:scene id=[A-Za-z0-9_-]+ -->[ \t]*$", "* * *", text, flags=re.M)
    text = _NOTE_RE.sub("", text)
    parts, start = [], 0
    for match in re.finditer(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", text):
        parts.append(_portable_markdown(text[start:match.start()]))
        if is_figure_path(match[1]):
            options = figure_options(match[2] or "")
            caption = options["caption"].replace("[", "(").replace("]", ")")
            parts.append(f"![{caption}](../../{match[1]})")
        else:
            parts.append(_portable_markdown(match[0]))
        start = match.end()
    parts.append(_portable_markdown(text[start:]))
    return "".join(parts)


_FIRST_HEADING_RE = re.compile(r"^\s*#{1,6}[ \t]+([^\n]*?)[ \t#]*(?:\n|$)")


def _heading_key(text: str) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"[*_`]", "", str(text or "")))
    return re.sub(r"[\s.:;,!?\u2014\u2013-]+$", "", text).strip().casefold()


def without_title_heading(markdown: str, titles: Iterable[str]) -> str:
    """The chapter's text without a first heading that repeats its title.

    Every export prints the chapter's title above its text; a chapter that
    also opens with that title as a heading (typed with H1, or kept from an
    import) used to show it twice. The chapter file keeps it. The Read view
    applies the same rule (web/manuscript-text.js `withoutTitleHeading`).
    """
    keys = {_heading_key(title) for title in titles} - {""}
    match = _FIRST_HEADING_RE.match(markdown)
    if not match or _heading_key(match[1]) not in keys:
        return markdown
    return re.sub(r"^\s*\n", "", markdown[match.end():], count=1)


def _book_pages(book_dir: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    pages = []
    parts = book_parts(manifest["chapters"], book_language(manifest["style"]))
    numbers = chapter_numbers([row["title"] for row in manifest["chapters"]])
    for index, row in enumerate(manifest["chapters"], 1):
        path = os.path.join(book_dir, row["file"] + ".md")
        # Pending suggestions are proposals: an export is the text as written.
        text = as_written(storage._read_text(path))
        title = row["title"]
        if manifest["style"].get("chapter_numbers"):
            title = chapter_heading(title, numbers[index - 1], book_language(manifest["style"]))
        text = without_title_heading(storage._printable(text).strip(), (row["title"], title))
        page = {"source": f"{row['file']}.md", "title": title, "markdown": text.strip() + "\n",
                "file": row["file"], "scene_ids": [segment["id"] for segment in split_scenes(text)]}
        # A chapter that opens a Part carries it: every export prints the
        # Part's title page before the chapter, and lists it in Contents.
        if parts[index - 1]:
            page["part"] = dict(parts[index - 1])
            art = storage.heading_image_path(book_dir, row.get("part_image"))
            if art:
                page["part"]["image"] = art
        # The chapter's heading picture, world-relative, when it is still there.
        art = storage.heading_image_path(book_dir, row.get("heading_image"))
        if art:
            page["image"] = art
        pages.append(page)
    return pages


def _part_line(part: dict[str, str]) -> str:
    """A Part as one line, for a contents list: "Part II: The Road"."""
    return part.get("line") or part["label"]


def _docx_runs(text: str) -> str:
    """Bold, italic and code from the Markdown line, as Word runs.

    The line is read by `inline_text` so the book export and the two world
    transfers all read it the same way; they used to disagree, and the
    transfers simply typed the asterisks out.
    """
    return "".join(docx_run(*run) for run in inline_markdown(text))


def _docx_ornament(mark: str = "* * *") -> str:
    """A centred scene break as one literal run, never emphasis.

    `mark` is the book's chosen ornament; an empty one ("space") is a blank
    line, kept as an empty paragraph so Word does not fold it away.
    """
    return ('<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
            + (f'<w:r><w:t xml:space="preserve">{html.escape(mark, quote=False)}</w:t></w:r>' if mark else '')
            + '</w:p>')


def _matter(style: dict[str, Any], where: str) -> list[tuple[str, str, str]]:
    """The book's front or back matter pages that have text, in print order:
    (field, heading, text), the headings in the book's language. The front
    pages carry no heading; the copyright page may carry the standard notice."""
    code = book_language(style)
    rows = []
    # The cast as the book ends comes first after the chapters, when the
    # export was given one (export_book reads it from the character facts).
    if where == "back" and style.get("_dramatis"):
        rows.append(("dramatis", words("Dramatis personae", code), style["_dramatis"]))
    # Then the world the chapters link, when the export was given it.
    if where == "back" and style.get("_glossary"):
        rows.append(("glossary", words("Glossary", code), style["_glossary"]))
    for key, heading, place in MATTER_PAGES:
        if place != where:
            continue
        text = copyright_text(style, code) if key == "copyright" else str(style.get(key) or "").strip()
        if not text:
            continue
        author = str(style.get("author") or "").strip()
        if key == "also_by" and author:
            rows.append((key, words(ALSO_BY_HEADING, code, author=author), text))
        else:
            rows.append((key, words(heading, code) if heading else "", text))
    return rows


def _matter_blocks(text: str) -> list[list[str]]:
    """A matter page's paragraphs, each a list of its lines."""
    return [block.split("\n") for block in re.split(r"\n\s*\n", text) if block.strip()]


def _matter_html(key: str, heading: str, text: str) -> str:
    """One matter page's body as XHTML, its line breaks kept."""
    body = "".join("<p>" + "<br/>".join(_inline_html(line) for line in block) + "</p>"
                   for block in _matter_blocks(text))
    title = f"<h2>{html.escape(heading, quote=False)}</h2>" if heading else ""
    return f'<section class="matter matter-{key.replace("_", "-")}">{title}{body}</section>'


def _contents_html(pages: list[dict[str, Any]], href, code: str = "en") -> str:
    rows = "".join((f'<li class="part">{html.escape(_part_line(page["part"]), quote=False)}</li>'
                    if page.get("part") else "")
                   + f'<li><a href="{href(index)}">{html.escape(page["title"], quote=False)}</a></li>'
                   for index, page in enumerate(pages, 1))
    heading = html.escape(words("Contents", code), quote=False)
    return f'<nav class="matter matter-contents"><h2>{heading}</h2><ol>{rows}</ol></nav>'


#: A chapter's first words: optional opening quotes, then up to four words
#: of plain text (no emphasis, link or footnote markup among them).
_OPENING_RE = re.compile(r"^([\"'\u201c\u2018\u00ab]*)([^\W\d_])([^\s*_`\[\]]*(?:\s+[^\s*_`\[\]]+){0,3})(\s|$)")


#: Each Word face's line (ascent + descent, in ems), the share of that line
#: below the baseline, and the height of its capitals in ems, from the
#: fonts' own tables. A face not listed reads as a typical book serif.
_DOCX_FACE_METRICS: dict[str, tuple[float, float, float]] = {
    "Georgia": (1.136, 0.193, 0.692),
    "Palatino Linotype": (1.108, 0.237, 0.692),
    "Baskerville": (1.140, 0.215, 0.650),
    "Times New Roman": (1.107, 0.195, 0.662),
    "Charter": (1.210, 0.200, 0.672),
    "Archivo": (1.210, 0.180, 0.700),
    "Courier Prime": (1.133, 0.200, 0.600),
    "Atkinson Hyperlegible": (1.236, 0.194, 0.668),
    "OpenDyslexic": (1.470, 0.230, 0.700),
}


def _docx_drop_cap(font: str, size: int, line: float) -> tuple[int, int, int]:
    """A three-line drop cap's size (half-points), its paragraph's exact
    height (twips) and how far it is lowered (half-points), for body text
    of `size` half-points at `line` times the face's own line.

    The capital reaches from the top of the first line's capitals down to
    the third line's baseline, the way Word sizes its own: two body lines
    plus one capital. The frame is three body lines tall; Word sets an
    exact line's baseline at the face's ascent share of it, which would
    leave the letter two lines' descent too high, so it is lowered by that.
    The old fixed 3.3x size reached about two lines at the default 1.65
    spacing and floated above the third.
    """
    extent, below, cap = _DOCX_FACE_METRICS.get(font, (1.15, 0.2, 0.68))
    body = size / 2
    leading = body * line * extent
    letter = body + 2 * leading / cap
    return round(letter * 2), round(3 * leading * 20), round(2 * leading * below * 2)


def _docx_opening(text: str, opening: str, font: str, size: int, line: float) -> tuple[str, str]:
    """Word runs for a chapter's opening and the text left after them.

    A drop cap is Word's own: the first letter in a framed paragraph three
    lines tall. Small caps cover the first few words, Word having no
    "first line" to set. Text that opens with markup is left as it is.
    """
    match = _OPENING_RE.match(text)
    if not match or opening == "plain":
        return "", text
    quotes, letter, words = match[1], match[2], match[3]
    lead = ""
    if opening in ("drop-cap", "both"):
        cap_size, exact, lowered = _docx_drop_cap(font, size, line)
        lead = ('<w:p><w:pPr><w:keepNext/><w:framePr w:dropCap="drop" w:lines="3" w:wrap="around" '
                'w:vAnchor="text" w:hAnchor="text" w:hSpace="72"/>'
                f'<w:spacing w:before="0" w:after="0" w:line="{exact}" w:lineRule="exact"/>'
                '<w:ind w:firstLine="0"/><w:textAlignment w:val="baseline"/></w:pPr>'
                f'<w:r><w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}"/><w:position w:val="-{lowered}"/>'
                f'<w:sz w:val="{cap_size}"/></w:rPr>'
                f'<w:t xml:space="preserve">{html.escape(quotes + letter, quote=False)}</w:t></w:r></w:p>')
        caps = words
    else:
        caps = quotes + letter + words
    runs = ""
    if caps and opening in ("small-caps", "both"):
        runs = (f'<w:r><w:rPr><w:smallCaps/></w:rPr>'
                f'<w:t xml:space="preserve">{html.escape(caps, quote=False)}</w:t></w:r>')
    elif caps:
        runs = f'<w:r><w:t xml:space="preserve">{html.escape(caps, quote=False)}</w:t></w:r>'
    return lead + "\x00" + runs, text[match.end(3):]


#: The order Word's schema gives a paragraph's properties. A file that
#: breaks it opens in some programs and is called damaged by others.
_PPR_ORDER = {name: at for at, name in enumerate((
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr", "spacing", "ind", "jc",
    "rPr", "sectPr"))}
_PPR_RE = re.compile(r"<w:pPr>(.+?)</w:pPr>", re.S)
_PROPERTY_RE = re.compile(r"<w:(\w+)(?:\s[^>]*)?(?:/>|(?<!/)>.*?</w:\1>)", re.S)


def _in_word_order(xml: str) -> str:
    def ordered(match: re.Match) -> str:
        rows = [(_PPR_ORDER.get(row[1], 7), row[0]) for row in _PROPERTY_RE.finditer(match[1])]
        return "<w:pPr>" + "".join(row for _at, row in sorted(rows, key=lambda row: row[0])) + "</w:pPr>"
    return _PPR_RE.sub(ordered, xml)


def _docx_numbering(numbered: list[tuple[int, int]]) -> str:
    """Word's list definitions: list 1 is every list of bullets; each numbered
    list after it starts at its own number, on its own level."""
    def levels(row):
        return "".join(
            f'<w:lvl w:ilvl="{level}"><w:start w:val="1"/>{row(level)}<w:lvlJc w:val="left"/>'
            f'<w:pPr><w:ind w:left="{720 * (level + 1)}" w:hanging="360"/></w:pPr></w:lvl>' for level in range(9))
    bullets = levels(lambda level: '<w:numFmt w:val="bullet"/><w:lvlText w:val="%s"/>' % "\u2022\u25e6\u25aa"[level % 3])
    numbers = levels(lambda level: f'<w:numFmt w:val="decimal"/><w:lvlText w:val="%{level + 1}."/>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:numbering xmlns:w="{W_NS}">'
            f'<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{bullets}</w:abstractNum>'
            f'<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>{numbers}</w:abstractNum>'
            '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
            + "".join(f'<w:num w:numId="{at}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="{level}">'
                      f'<w:startOverride w:val="{start}"/></w:lvlOverride></w:num>'
                      for at, (level, start) in enumerate(numbered, 2))
            + "</w:numbering>")


def _docx_para(text: str, style: str = "", extra: str = "") -> str:
    props = ""
    if style or extra:
        props = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + extra + "</w:pPr>"
    return f"<w:p>{props}{_docx_runs(text)}</w:p>"


def _book_docx(manifest: dict[str, Any], pages: Iterable[dict[str, Any]], world_dir: str | None = None,
               appendix: dict[str, Any] | None = None) -> bytes:
    from .. import author_fonts
    style = manifest["style"]
    pages = list(pages)
    body_choice = style.get("font", "georgia")
    if author_fonts.is_author_font(body_choice):
        entry = author_fonts.get(body_choice)
        font = (entry["family"] if entry else "Georgia")
    else:
        font = DOCX_FONTS.get(body_choice, "Georgia")
    heading_choice = style.get("heading_font", "display")
    if author_fonts.is_author_font(heading_choice):
        h_entry = author_fonts.get(heading_choice)
        heading_font = (h_entry["family"] if h_entry else "Cinzel")
    else:
        heading_font = {"display": "Cinzel", "serif": font, "sans": "Archivo"}.get(heading_choice, "Cinzel")
    # CSS pixels become Word half-points; Word line spacing uses 240ths.
    font_size = round(style["font_size"] * 1.5)
    line_spacing = round(float(style["line_height"]) * 240)
    width, height = PAGE_SIZES_TWIPS.get(style["page_size"], PAGE_SIZES_TWIPS["a4"])
    margin = PAGE_MARGINS_TWIPS.get(style.get("page_margin"), PAGE_MARGINS_TWIPS["normal"])
    # A gutter widens the bound edge; mirrored margins (settings.xml) put it
    # on the left of odd pages and the right of even ones, as a book binds.
    gutter = PAGE_GUTTERS_TWIPS.get(style.get("page_gutter"), 0)
    # A bleed is the way print-on-demand printers ask for it in a Word file:
    # the page grows by the bleed on its outer edge, top and bottom (never
    # the bound edge), and the margins grow with it so the text stays where
    # it was on the trimmed page. The outer edge is a mirrored margin, so
    # mirrored margins are on whenever there is a bleed. Word has no crop
    # marks; those stay Print / PDF only.
    bleed = PRINT_BLEED_TWIPS.get(style.get("print_bleed"), 0)
    # Pictures are sized to the trimmed page's text block.
    trim_width, trim_height = width, height
    width, height = width + bleed, height + 2 * bleed
    mirrored = bool(gutter or bleed)
    page_margins = (f'<w:pgMar w:top="{margin + bleed}" w:right="{margin + bleed}" w:bottom="{margin + bleed}" '
                    f'w:left="{margin}" w:header="{margin // 2 + bleed}" w:footer="{margin // 2 + bleed}" '
                    f'w:gutter="{gutter}"/>')
    # Word keeps two lines of a paragraph together at a page break when
    # widow control is on; it has no setting for three.
    widows = '<w:widowControl w:val="0"/>' if style.get("keep_lines") == "off" else '<w:widowControl/>'
    media = []
    links = []
    # Footnotes, gathered per chapter before anything is written. A chapter
    # numbers its own notes from one, so the ids are made unique across the
    # book here; Word renumbers them for the reader anyway.
    footnotes: list[str] = []
    note_ids: list[dict[str, int]] = []
    for page in pages:
        found: dict[str, int] = {}
        for line in join_breaks(page.get("markdown")).splitlines():
            definition = _FOOTNOTE_DEF_RE.match(line)
            if definition and definition[2].strip():
                found[definition[1]] = len(footnotes) + 1
                footnotes.append(definition[2].strip())
        note_ids.append(found)

    def image_paragraph(path, caption="", percent=100, align="center", tall=.65, art=False):
        # A heading picture may be one on the research shelf, not a figure.
        if not world_dir or not (art or is_figure_path(path)):
            return _docx_para(caption or path)
        full = os.path.realpath(os.path.join(world_dir, path) if art else figure_file(world_dir, path))
        if not _inside(world_dir, full) or not os.path.isfile(full):
            return _docx_para(f"[Missing map: {caption or path}]")
        from PIL import Image
        with Image.open(full) as image:
            image.load()
            figure = image.convert("RGB")
            # A page is at most ~6.5 in wide; 2400 px is already 370 dpi
            # there. Embedding an 8K plate would only bloat the document.
            if max(figure.size) > DOCX_FIGURE_MAX_PX:
                ratio = DOCX_FIGURE_MAX_PX / max(figure.size)
                figure = figure.resize((max(1, round(figure.width * ratio)),
                                        max(1, round(figure.height * ratio))),
                                       Image.Resampling.LANCZOS)
            iw, ih = figure.size
            buffer = io.BytesIO()
            figure.save(buffer, format="PNG", optimize=True)
        media.append(buffer.getvalue())
        number = len(media)
        twips = (trim_width - 2 * margin) * percent / 100
        scale = min(twips / iw, (trim_height - 2 * margin) * tall / ih)
        cx, cy = round(iw * scale * 635), round(ih * scale * 635)
        pic = (f'<w:p><w:pPr><w:jc w:val="{align}"/><w:keepNext/></w:pPr><w:r><w:drawing>'
               f'<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0">'
               f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{number}" name="Map {number}" descr="{html.escape(caption, quote=True)}"/>'
               '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
               '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:nvPicPr>'
               f'<pic:cNvPr id="{number}" name="Map {number}"/><pic:cNvPicPr/></pic:nvPicPr>'
               f'<pic:blipFill><a:blip r:embed="rIdImage{number}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
               f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
               '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
        if caption:
            pic += _docx_para(caption, "Caption", f'<w:jc w:val="{align}"/>')
        return pic

    def paragraph(text, paragraph_style="", extra="", notes=None, italic=False):
        # Keep website/email links clickable while retaining their visible
        # text, and turn a markdown footnote marker into a footnote Word knows
        # is one, rather than leaving `[^1]` sitting in the prose.
        parts = []
        for href, group in itertools.groupby(pieces(text, links=True, notes=notes or ()), key=lambda piece: piece.href):
            runs = "".join(
                '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
                f'<w:footnoteReference w:id="{notes[piece.note]}"/></w:r>' if piece.note else
                docx_run(piece.text, piece.bold, piece.italic or italic, piece.code) for piece in group)
            if href:
                links.append(href)
                runs = f'<w:hyperlink r:id="rIdLink{len(links)}">{runs}</w:hyperlink>'
            parts.append(runs)
        props = f'<w:pStyle w:val="{paragraph_style}"/>' if paragraph_style else ''
        return f'<w:p><w:pPr>{props}{extra}</w:pPr>{"".join(parts)}</w:p>'

    # A list is a list in Word, not typed bullets: every list of bullets
    # shares one definition; each numbered list has its own, so it counts
    # from where the author's does.
    numbered: list[tuple[int, int]] = []
    indents: list[int] = []

    def list_paragraph(item, open_lists, notes):
        level = list_level(item, indents)
        kind = "bullet" if item["bullet"] else "number"
        for deeper in [key for key in open_lists if key > level]:
            del open_lists[deeper]
        if open_lists.get(level, ("",))[0] != kind:
            if kind == "number":
                numbered.append((level, int(item["number"])))
            open_lists[level] = (kind, 1 if kind == "bullet" else len(numbered) + 1)
        return paragraph(item["text"], "", f'<w:numPr><w:ilvl w:val="{level}"/>'
                         f'<w:numId w:val="{open_lists[level][1]}"/></w:numPr>', notes)

    body: list[str] = []
    if style.get("cover_enabled", True):
        align = style.get("cover_align", "center")
        spacing = {"top": 240, "center": 2400, "bottom": 4800}[style.get("cover_position", "center")]
        if style.get("cover_image"):
            body.append(image_paragraph(style["cover_image"]))
            spacing = 240
        body.append(_docx_para(style.get("cover_title") or manifest["title"], "Title", f'<w:jc w:val="{align}"/><w:spacing w:before="{spacing}"/>'))
        if style.get("subtitle"):
            body.append(_docx_para(style["subtitle"], "Subtitle", f'<w:jc w:val="{align}"/>'))
        if style.get("author"):
            body.append(_docx_para(style["author"], "", f'<w:jc w:val="{align}"/><w:spacing w:before="600"/>'))
    # The cover, the front matter and the contents are one section of their
    # own: its furniture stays empty and the first chapter restarts the page
    # numbers at the book's "start at" number, however many pages come first.
    front_section = (f'<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/>'
                     f'<w:pgSz w:w="{width}" w:h="{height}"/>{page_margins}'
                     '</w:sectPr></w:pPr></w:p>')

    def matter_paragraphs(text, extra, italic=False):
        # One Word paragraph per blank-line block, its lines joined by breaks.
        for block in _matter_blocks(text):
            runs = '<w:r><w:br/></w:r>'.join(_docx_runs(line) for line in block)
            if italic:
                runs = (runs.replace("<w:r><w:rPr>", "<w:r><w:rPr><w:i/>")
                        .replace("<w:r><w:t", "<w:r><w:rPr><w:i/></w:rPr><w:t"))
            body.append(f'<w:p><w:pPr>{extra}</w:pPr>{runs}</w:p>')

    page_break = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
    front_pages = []
    for key, _heading, text in _matter(style, "front"):
        front_pages.append(len(body))
        if key == "dedication":
            matter_paragraphs(text, '<w:jc w:val="center"/><w:spacing w:before="2400" w:after="240"/>', italic=True)
        else:
            matter_paragraphs(text, '<w:spacing w:after="160"/>')
    if style.get("contents_page") and pages:
        front_pages.append(len(body))
        body.append(_docx_para(words("Contents", book_language(style)), "Heading1", f'<w:jc w:val="{style.get("heading_align", "center")}"/>'))
        for page in pages:
            if page.get("part"):
                body.append(_docx_para(_part_line(page["part"]), "", '<w:spacing w:before="240" w:after="120"/>'))
            body.append(_docx_para(page["title"], "", '<w:spacing w:after="120"/>'))
    # Each front page after the cover (or after the first, with no cover)
    # starts a new page; the section break then ends the last of them.
    for at in reversed(front_pages[0 if style.get("cover_enabled", True) else 1:]):
        body.insert(at, page_break)
    if style.get("cover_enabled", True) or front_pages:
        body.append(front_section)
    indent = style.get("paragraphs") in ("indent", "both")
    spaced = style.get("paragraphs") in ("spaced", "both")
    mark = SCENE_BREAK_MARKS.get(style.get("scene_break"), "* * *")
    opening = style.get("opening", "plain")
    for index, page in enumerate(pages):
        notes = note_ids[index]
        opened = opening == "plain"
        if index:
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        if page.get("part"):
            # A Part's title page: its label and title alone on the page.
            part = page["part"]
            if part.get("image"):
                body.append(image_paragraph(part["image"], "", HEADING_ART_PERCENT, "center", HEADING_ART_TALL, art=True))
            body.append(_docx_para(part["label"], "Title", '<w:jc w:val="center"/><w:spacing w:before="%d"/>'
                                   % (720 if part.get("image") else 3600)))
            if part.get("title"):
                body.append(_docx_para(part["title"], "Subtitle", '<w:jc w:val="center"/>'))
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        if page.get("image"):
            body.append(image_paragraph(page["image"], "", HEADING_ART_PERCENT, style.get("heading_align", "center"),
                                        HEADING_ART_TALL, art=True))
        body.append(_docx_para(page["title"], "Heading1", f'<w:jc w:val="{style.get("heading_align", "center")}"/>'))
        first = True
        layout = None
        # Put figures on their own paragraphs before handling ordinary Markdown.
        source = re.sub(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", lambda m: "\n" + m[0] + "\n",
                        join_breaks(page["markdown"]))
        open_lists: dict[int, tuple[str, int]] = {}
        lines = source.splitlines()
        coded = _code_lines(lines)
        for number, line in enumerate(lines):
            if number in coded:
                if coded[number] == "code":
                    body.append(f'<w:p><w:pPr><w:ind w:left="480"/></w:pPr>{docx_run(line, code=True)}</w:p>')
                continue
            hint = LAYOUT_RE.fullmatch(line.strip())
            if hint:
                layout = hint[1], int(hint[2]), hint[3] or ""; continue
            if line == "<!-- atlas:pagebreak -->":
                body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>'); first = True; continue
            if re.fullmatch(r"\s*<!-- atlas:scene id=[A-Za-z0-9_-]+ -->\s*", line):
                if not first:
                    body.append(_docx_ornament(mark))
                first = True; continue
            figure = re.fullmatch(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", line.strip())
            if figure and is_figure_path(figure[1]):
                opts = figure_options(figure[2] or "")
                body.append(image_paragraph(figure[1], opts["caption"], opts["width"], opts["align"])); continue
            line = _portable(line)
            # Its text is the footnote now; printing it again would put the
            # note in the body as well as at the foot of the page.
            if _FOOTNOTE_DEF_RE.match(line) and notes.get(
                    _FOOTNOTE_DEF_RE.match(line)[1]):
                continue
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)
            alignment = (layout[0] if layout and layout[0] != "inherit" else style.get("text_align", "left"))
            alignment = "both" if alignment == "justify" else alignment
            extra = f'<w:jc w:val="{alignment}"/>'
            if layout and layout[1]:
                extra += f'<w:ind w:left="{layout[1] * 480}"/>'
            style_name = layout[2] if layout and len(layout) > 2 else ""
            item = LIST_ITEM_RE.match(line)
            if line.strip() and not item:
                open_lists.clear()
                indents.clear()
            if style_name == "epigraph":
                extra = '<w:jc w:val="center"/><w:ind w:left="1440" w:right="1440"/>'
            elif style_name == "letter":
                extra = f'<w:jc w:val="{alignment}"/><w:ind w:left="1080" w:right="1080"/>'
            elif style_name == "verse":
                extra = f'<w:jc w:val="{alignment}"/><w:ind w:left="1080"/>'
            if heading:
                body.append(paragraph(heading[2], f"Heading{min(len(heading[1]) + 1, 3)}", extra, notes)); first = True
            elif re.fullmatch(r"\s*(?:---|\*\*\*|\* \* \*)\s*", line):
                body.append(_docx_ornament(mark)); first = True
            elif item:
                body.append(list_paragraph(item, open_lists, notes)); first = False
            elif line.startswith(">"):
                body.append(paragraph(line.lstrip("> "), "Quote", "", notes))
            elif line.strip():
                if not first and indent and not (layout and layout[1]) and style_name in ("", "plain"): extra += '<w:ind w:firstLine="480"/>'
                if spaced: extra += '<w:spacing w:after="240"/>'
                lead = ""
                if not opened and style_name in ("", "plain"):
                    lead, line = _docx_opening(line, opening, font, font_size, float(style["line_height"]))
                    opened = True
                made = paragraph(line, "", extra, notes, italic=style_name == "epigraph")
                if lead:
                    frame, runs = lead.split("\x00")
                    made = frame + made.replace("</w:pPr>", "</w:pPr>" + runs, 1)
                body.append(made); first = False
            if line.strip(): layout = None
    for _key, heading, text in _matter(style, "back"):
        body.append(page_break)
        body.append(_docx_para(heading, "Heading1", f'<w:jc w:val="{style.get("heading_align", "center")}"/>'))
        matter_paragraphs(text, '<w:spacing w:after="240"/>')
    if appendix:
        from .report_files import docx_appendix
        body.append(docx_appendix(appendix, lambda text, level: _docx_para(text, f"Heading{level}"),
                                  lambda text: _docx_para(text)))
    header_text = {
        "author-title": " · ".join(part for part in (style.get("author"), manifest["title"]) if part),
        "author": style.get("author") or "",
        "title": manifest["title"],
        "chapter": manifest["title"],
        "custom": _furniture_text(style.get("header_text", ""), manifest, "{chapter}"),
        "paperback-title": manifest["title"],
        "paperback-chapter": "",
        "none": "",
    }.get(style.get("header"), manifest["title"])
    # A paperback's running heads: the author on the left-hand (even) page,
    # the title or the chapter on the right-hand one.
    paperback = str(style.get("header") or "").startswith("paperback-")
    footer_kind = style.get("footer", "page")
    page_field = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                  '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
                  '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
                  '<w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>')
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:hdr xmlns:w="{W_NS}"><w:p><w:pPr><w:jc w:val="{style.get("header_align", "center")}"/></w:pPr>'
        f'<w:r><w:t xml:space="preserve">{html.escape(header_text, quote=False)}</w:t></w:r></w:p></w:hdr>')
    if style.get("header") in ("chapter", "paperback-chapter"):
        # STYLEREF follows the current chapter heading on every Word page.
        # The cached value also makes the first header readable before an
        # importing editor updates fields.
        chapter_title = html.escape(pages[0]["title"] if pages else "", quote=False)
        header_xml = header_xml.replace(
            '</w:p></w:hdr>',
            ('' if paperback else '<w:r><w:t xml:space="preserve"> · </w:t></w:r>')
            + '<w:fldSimple w:instr=" STYLEREF &quot;Heading 1&quot; " w:dirty="true">'
            f'<w:r><w:t>{chapter_title}</w:t></w:r></w:fldSimple></w:p></w:hdr>')
    even_header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:hdr xmlns:w="{W_NS}"><w:p><w:pPr><w:jc w:val="{style.get("header_align", "center")}"/></w:pPr>'
        f'<w:r><w:t xml:space="preserve">{html.escape(style.get("author") or manifest["title"], quote=False)}'
        '</w:t></w:r></w:p></w:hdr>')
    def custom_runs(template):
        runs = []
        for part in re.split(r"(\{page\}|\{chapter\})", _furniture_text(template, manifest, "{chapter}")):
            if part == "{page}": runs.append(page_field)
            elif part == "{chapter}":
                title = html.escape(pages[0]["title"] if pages else "", quote=False)
                runs.append('<w:fldSimple w:instr=" STYLEREF &quot;Heading 1&quot; " w:dirty="true">'
                            f'<w:r><w:t>{title}</w:t></w:r></w:fldSimple>')
            else: runs.append(_docx_runs(part))
        return "".join(runs)
    if style.get("header") == "custom":
        header_xml = (f'<w:hdr xmlns:w="{W_NS}"><w:p><w:pPr><w:jc w:val="{style.get("header_align", "center")}"/></w:pPr>'
                      + custom_runs(style.get("header_text", "")) + '</w:p></w:hdr>')
    footer_runs = ""
    if footer_kind in ("page", "page-title"):
        prefix = (html.escape(manifest["title"], quote=False) + " · ") if footer_kind == "page-title" else ""
        footer_runs = (f'<w:r><w:t xml:space="preserve">{prefix}</w:t></w:r>' if prefix else "") + page_field
    if footer_kind == "custom":
        footer_runs = custom_runs(style.get("footer_text", ""))
    footer_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:ftr xmlns:w="{W_NS}"><w:p><w:pPr><w:jc w:val="{style.get("footer_align", "center")}"/></w:pPr>{footer_runs}</w:p></w:ftr>')
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    refs = ""
    if style.get("header") != "none":
        refs += f'<w:headerReference xmlns:r="{rel_ns}" w:type="default" r:id="rIdHeader"/>'
    if footer_kind != "none":
        refs += f'<w:footerReference xmlns:r="{rel_ns}" w:type="default" r:id="rIdFooter"/>'
    if paperback:
        # With even and odd headers on, an even page shows only the even
        # parts, so the footer is given there too.
        refs += f'<w:headerReference xmlns:r="{rel_ns}" w:type="even" r:id="rIdHeaderEven"/>'
        if footer_kind != "none":
            refs += f'<w:footerReference xmlns:r="{rel_ns}" w:type="even" r:id="rIdFooterEven"/>'
    columns = '<w:cols w:num="2" w:space="360"/>' if style.get("page_layout") == "rulebook" else ''
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" xmlns:r="{rel_ns}"><w:body>'
        + _in_word_order("".join(body))
        + f'<w:sectPr>{refs}<w:pgSz w:w="{width}" w:h="{height}"/>{page_margins}'
          f'<w:pgNumType w:start="{style.get("page_start", 1)}"/>{columns}</w:sectPr></w:body></w:document>')
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W_NS}">'
        f'<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}"/>'
        f'<w:sz w:val="{font_size}"/></w:rPr></w:rPrDefault>'
        f'<w:pPrDefault><w:pPr>{widows}<w:spacing w:line="{line_spacing}" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/><w:rPr><w:i/><w:sz w:val="20"/></w:rPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:rPr><w:rFonts w:ascii="{heading_font}" w:hAnsi="{heading_font}"/><w:b/><w:sz w:val="56"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:rPr><w:i/><w:sz w:val="32"/></w:rPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:pPr><w:keepNext/><w:spacing w:before="480" w:after="360"/></w:pPr><w:rPr><w:rFonts w:ascii="{heading_font}" w:hAnsi="{heading_font}"/><w:b/><w:sz w:val="40"/></w:rPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:pPr><w:keepNext/><w:spacing w:before="360" w:after="200"/></w:pPr><w:rPr><w:rFonts w:ascii="{heading_font}" w:hAnsi="{heading_font}"/><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:pPr><w:keepNext/></w:pPr><w:rPr><w:rFonts w:ascii="{heading_font}" w:hAnsi="{heading_font}"/><w:b/><w:i/><w:sz w:val="28"/></w:rPr></w:style>'
        + '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:ind w:left="720" w:right="720"/></w:pPr></w:style>'
        + ('<w:style w:type="paragraph" w:styleId="FootnoteText"><w:name w:val="footnote text"/>'
           '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'
           f'<w:rPr><w:sz w:val="{max(12, font_size - 6)}"/></w:rPr></w:style>'
           '<w:style w:type="character" w:styleId="FootnoteReference"><w:name w:val="footnote reference"/>'
           '<w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>' if footnotes else '')
        + '</w:styles>')
    # Word keeps its notes in a part of their own, with two entries of
    # machinery at the top -- the rule drawn above the notes, and the one
    # drawn when a note runs on to the next page. Without those two Word
    # opens the file and reports it as damaged.
    footnotes_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:footnotes xmlns:w="{W_NS}">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:pPr>'
        '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
        '<w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:pPr>'
        '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
        '<w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
        + "".join(
            f'<w:footnote w:id="{number}"><w:p>'
            '<w:pPr><w:pStyle w:val="FootnoteText"/></w:pPr>'
            '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
            '<w:footnoteRef/></w:r>'
            '<w:r><w:t xml:space="preserve"> </w:t></w:r>'
            f'{_docx_runs(_portable(text))}</w:p></w:footnote>'
            for number, text in enumerate(footnotes, 1))
        + '</w:footnotes>')
    settings_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:settings xmlns:w="{W_NS}">' + ('<w:mirrorMargins/>' if mirrored else '')
        + '<w:defaultTabStop w:val="720"/>' + ('<w:evenAndOddHeaders/>' if paperback else '')
        + '<w:compat><w:compatSetting w:name="compatibilityMode" '
        'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
    has_lists = any("<w:numPr>" in part for part in body)
    ctype = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
        f'<Override PartName="/word/document.xml" ContentType="{ctype}.document.main+xml"/>'
        f'<Override PartName="/word/styles.xml" ContentType="{ctype}.styles+xml"/>'
        f'<Override PartName="/word/settings.xml" ContentType="{ctype}.settings+xml"/>'
        f'<Override PartName="/word/header1.xml" ContentType="{ctype}.header+xml"/>'
        f'<Override PartName="/word/footer1.xml" ContentType="{ctype}.footer+xml"/>'
        + (f'<Override PartName="/word/header2.xml" ContentType="{ctype}.header+xml"/>'
           f'<Override PartName="/word/footer2.xml" ContentType="{ctype}.footer+xml"/>' if paperback else '')
        + (f'<Override PartName="/word/footnotes.xml" ContentType="{ctype}.footnotes+xml"/>'
           if footnotes else '')
        + (f'<Override PartName="/word/numbering.xml" ContentType="{ctype}.numbering+xml"/>' if has_lists else '')
        + '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '</Types>')
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        '</Relationships>')
    document_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rIdStyles" Type="{rel_ns}/styles" Target="styles.xml"/>'
        f'<Relationship Id="rIdSettings" Type="{rel_ns}/settings" Target="settings.xml"/>'
        f'<Relationship Id="rIdHeader" Type="{rel_ns}/header" Target="header1.xml"/>'
        f'<Relationship Id="rIdFooter" Type="{rel_ns}/footer" Target="footer1.xml"/>'
        + (f'<Relationship Id="rIdHeaderEven" Type="{rel_ns}/header" Target="header2.xml"/>'
           f'<Relationship Id="rIdFooterEven" Type="{rel_ns}/footer" Target="footer2.xml"/>' if paperback else '')
        + (f'<Relationship Id="rIdFootnotes" Type="{rel_ns}/footnotes" Target="footnotes.xml"/>'
           if footnotes else '')
        + (f'<Relationship Id="rIdNumbering" Type="{rel_ns}/numbering" Target="numbering.xml"/>' if has_lists else '')
        + '</Relationships>')
    additions = ''.join(f'<Relationship Id="rIdImage{i}" Type="{rel_ns}/image" Target="media/map{i}.png"/>' for i in range(1, len(media) + 1))
    additions += ''.join(f'<Relationship Id="rIdLink{i}" Type="{rel_ns}/hyperlink" Target="{html.escape(url, quote=True)}" TargetMode="External"/>' for i, url in enumerate(links, 1))
    document_rels = document_rels.replace('</Relationships>', additions + '</Relationships>')
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for i, data in enumerate(media, 1):
            archive.writestr(f"word/media/map{i}.png", data)
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", styles_xml)
        archive.writestr("word/settings.xml", settings_xml)
        archive.writestr("word/header1.xml", header_xml)
        archive.writestr("word/footer1.xml", footer_xml)
        if paperback:
            archive.writestr("word/header2.xml", even_header_xml)
            archive.writestr("word/footer2.xml", footer_xml)
        if footnotes:
            archive.writestr("word/footnotes.xml", footnotes_xml)
        if has_lists:
            archive.writestr("word/numbering.xml", _docx_numbering(numbered))
        archive.writestr("docProps/core.xml", (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:title>{html.escape(manifest["title"], quote=False)}</dc:title>'
            f'<dc:creator>{html.escape(style.get("author") or "", quote=False)}</dc:creator>'
            f'<dc:language>{html.escape(book_language(style), quote=False)}</dc:language></cp:coreProperties>'))
        archive.writestr("word/_rels/document.xml.rels", document_rels)
    return output.getvalue()


def _book_markdown(manifest: dict[str, Any], pages: Iterable[dict[str, Any]]) -> str:
    style = manifest["style"]
    parts = [f"# {manifest['title']}"]
    if style.get("subtitle"):
        parts.append(f"*{style['subtitle']}*")
    code = book_language(style)
    if style.get("author"):
        parts.append(words("by {author}", code, author=style["author"]))
    for _key, _heading, text in _matter(style, "front"):
        parts.extend(["", text])
    if style.get("contents_page") and pages:
        parts.extend(["", "## " + words("Contents", code), ""])
        for index, page in enumerate(pages, 1):
            if page.get("part"):
                parts.append(f"**{_part_line(page['part'])}**")
            parts.append(f"{index}. {page['title']}")
    for page in pages:
        if page.get("part"):
            parts.append("")
            if page["part"].get("image"):
                parts.extend([_markdown_art(page["part"]["image"]), ""])
            parts.append(f"# {_part_line(page['part'])}")
        parts.append("")
        if page.get("image"):
            parts.extend([_markdown_art(page["image"]), ""])
        parts.append(f"## {page['title']}")
        parts.append("")
        # Chapters are `##`, so a chapter's own headings sit two levels down.
        parts.append(re.sub(r"^(#{1,6})\s", lambda m: "#" * min(len(m.group(1)) + 2, 6) + " ",
                            _portable(page["markdown"]).rstrip(), flags=re.M))
    for _key, heading, text in _matter(style, "back"):
        parts.extend(["", f"## {heading}", "", text])
    parts.extend(_arcs_markdown(manifest, pages, code))
    parts.extend(_ratings_markdown(manifest, pages, code))
    return "\n".join(parts).rstrip() + "\n"


def _markdown_art(path: str) -> str:
    """A heading picture as a Markdown image, relative to the export's folder
    (renders/manuscript/), in angle brackets so a book folder's spaces hold."""
    return f"![](<../../{path}>)"


#: An arc beat's kind as the Markdown export names it.
_ARC_KIND_WORDS = {"want": "Want", "need": "Need", "turn": "Turning point", "state": "Where they stand"}


def _arcs_markdown(manifest: dict[str, Any], pages: list[dict[str, Any]], code: str) -> list[str]:
    """The book's character arcs after its last page: a heading per
    character, then their beats in chapter order, each naming its chapter
    and scene. The Markdown export is the author's working copy, so the
    plan travels with the text; the printed formats leave it out."""
    order = {page.get("file"): index for index, page in enumerate(pages)}
    people: dict[str, list[tuple[int, int, dict[str, Any]]]] = {}
    for position, beat in enumerate(manifest.get("character_arcs") or []):
        if beat.get("chapter") in order:
            people.setdefault(beat["character"], []).append((order[beat["chapter"]], position, beat))
    if not people:
        return []
    lines = ["", "## " + words("Character arcs", code)]
    for name, rows in people.items():
        lines.extend(["", f"### {name}", ""])
        for at, _position, beat in sorted(rows, key=lambda row: row[:2]):
            page = pages[at]
            where = page["title"]
            if beat.get("scene") in page["scene_ids"]:
                number = page["scene_ids"].index(beat["scene"]) + 1
                where = f"{where}, {words('Scene {number}', code, number=number)}"
            kind = words(_ARC_KIND_WORDS[beat["kind"]], code)
            lines.append(f"- **{kind}** ({where}): {beat['text']}")
    return lines


def scene_rating(value: Any) -> int | None:
    """A scene field's value as a 1-10 rating, or None (the Outline's rule)."""
    text = str(value if value is not None else "").strip()
    return int(text) if text.isdigit() and 1 <= int(text) <= 10 else None


def _ratings_markdown(manifest: dict[str, Any], pages: list[dict[str, Any]], code: str) -> list[str]:
    """The book's scene ratings after its arcs: a table with a row per
    rated scene in reading order and a column per 1-10 scene field, as the
    Outline's Ratings view draws them; nothing when no scene is rated."""
    scales = [row for row in manifest.get("scene_fields") or [] if row.get("scale")]
    if not scales:
        return []
    by_file = {row.get("file"): row for row in manifest.get("chapters") or []}
    rows = []
    for number, page in enumerate(pages, 1):
        saved = {row.get("id"): row for row in (by_file.get(page.get("file")) or {}).get("scenes") or []}
        for index, scene_id in enumerate(page.get("scene_ids") or [], 1):
            scene = saved.get(scene_id) or {}
            values = [scene_rating((scene.get("fields") or {}).get(field.get("id"))) for field in scales]
            if any(value is not None for value in values):
                title = str(scene.get("title") or "").replace("|", "\\|")
                rows.append([str(number), str(index), title, *("" if value is None else str(value) for value in values)])
    if not rows:
        return []
    head = [words("Chapter", code), words("Scene", code), words("Title", code),
            *(str(field["name"]).replace("|", "\\|") for field in scales)]
    lines = ["", "## " + words("Scene ratings", code), "", "| " + " | ".join(head) + " |",
             "|" + "|".join(" --- " for _ in head) + "|"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return lines


# --------------------------------------------------------------------------
# HTML and EPUB
# --------------------------------------------------------------------------

#: Any of CartoVox's own markers left in a line (a comment's anchors, a
#: suggestion's hint): private to the editor, never printed.
_MARKER_RE = re.compile(r"<!-- /?atlas:[^>]*-->")


def _inline_html(text: str, notes: Iterable[str] = (), reference=None) -> str:
    """Emphasis, code, web links and wiki links as XHTML, everything else
    escaped; ``reference`` writes the mark of a footnote named in ``notes``."""
    text = _MARKER_RE.sub("", _NOTE_RE.sub("", text))
    text = re.sub(r"\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", lambda m: (m.group(2) or m.group(1).rsplit("/", 1)[-1]).strip(), text)

    return html_line(text, set(notes), reference)


def _opening_html(text: str, opening: str, notes: Iterable[str] = (), reference=None) -> str:
    """A chapter's first paragraph with its opening as spans: the drop
    capital floated in ``span.drop`` and the first words in ``span.lead``.

    The e-books set the opening this way because Kindle, and several other
    reading apps, ignore ``::first-letter`` and ``::first-line``. A
    paragraph that opens with markup is left as it is, as in Word.
    """
    match = _OPENING_RE.match(text)
    if not match or opening == "plain":
        return _inline_html(text, notes, reference)
    quotes, letter, rest = match[1], match[2], match[3]
    lead = ""
    if opening in ("drop-cap", "both"):
        lead = f'<span class="drop">{html.escape(quotes + letter, quote=False)}</span>'
    else:
        rest = quotes + letter + rest
    if rest:
        lead += f'<span class="lead">{html.escape(rest, quote=False)}</span>'
    return lead + _inline_html(text[match.end(3):], notes, reference)


def _chapter_html(markdown: str, image_prefix: str,
                  key: str = "c1", scene_break: str = "* * *", *, notes_as: str = "end",
                  opening: str = "", alt=None) -> tuple[str, list[str]]:
    """One chapter's Markdown as XHTML blocks; returns the figure paths used.

    Footnotes become what a reader expects of them: a superscript link where
    the reference stood, and the notes themselves under a rule at the end of
    the chapter, each linking back. `key` keeps the anchors unique across a
    book, since every chapter numbers its own notes from one. ``notes_as``
    "epub" marks them as EPUB 3 pop-up notes instead, and "omit" leaves
    them out with their references. ``opening`` (the book's opening, for the
    e-books) sets the first paragraph's opening as spans; ``alt`` names a
    figure for a reader who cannot see it, from its path.
    """
    alt = alt or (lambda path: figure_label(path))
    markdown = join_breaks(markdown)
    notes: dict[str, str] = {}
    for line in markdown.splitlines():
        definition = _FOOTNOTE_DEF_RE.match(line)
        if definition and definition[2].strip():
            notes[definition[1]] = definition[2].strip()

    def reference(name: str) -> str:
        if notes_as == "omit":
            return ""
        anchor = html.escape(f"{key}-{name}", quote=True)
        number = list(notes).index(name) + 1
        kind = ' epub:type="noteref" role="doc-noteref"' if notes_as == "epub" else ""
        return (f'<sup class="fn"><a id="fnref-{anchor}" href="#fn-{anchor}"{kind}>'
                f"{number}</a></sup>")

    def inline(text: str) -> str:
        return _inline_html(text, notes, reference)

    figures: list[str] = []
    parts: list[str] = []
    layout: tuple[str, int, str] | None = None
    in_list: str | None = None
    paragraph: list[str] = []
    first = True
    # The chapter's first plain paragraph carries the book's opening (a drop
    # cap or small capitals, from BOOK_CSS and the section's class).
    opened = False
    ornament = (f'<p class="scene-break">{html.escape(scene_break, quote=False)}</p>' if scene_break
                else '<p class="scene-break scene-space">\u00a0</p>')

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            parts.append(f"</{in_list}>")
            in_list = None

    def flush_paragraph() -> None:
        nonlocal paragraph, layout, first, opened
        if not paragraph:
            return
        text = " ".join(paragraph).strip()
        paragraph = []
        if not text:
            return
        classes = []
        style = ""
        if layout:
            if layout[0] != "inherit":
                style += f"text-align:{layout[0]};"
            if layout[1]:
                style += f"margin-left:{layout[1] * 2}em;"
            if layout[2] and layout[2] != "plain":
                classes.append(f"ms-style-{layout[2]}")
        if first:
            classes.append("first")
        content = None
        if not opened and not any(name.startswith("ms-style-") for name in classes):
            classes.append("opening")
            if opening:
                content = _opening_html(text, opening, notes, reference)
        opened = True
        attrs = (f' class="{" ".join(classes)}"' if classes else "") + (f' style="{style}"' if style else "")
        parts.append(f"<p{attrs}>{content if content is not None else inline(text)}</p>")
        layout = None
        first = False

    source = re.sub(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", lambda m: "\n" + m[0] + "\n", markdown)
    lines = source.splitlines()
    coded, code = _code_lines(lines), []
    for number, raw in enumerate(lines):
        line = raw.rstrip()
        stripped = line.strip()
        if number in coded:
            flush_paragraph(); close_list()
            if coded[number] == "code":
                code.append(raw)
            elif coded[number] == "close":
                parts.append("<pre><code>" + html.escape("\n".join(code), quote=False) + "</code></pre>")
                code = []
            continue
        hint = LAYOUT_RE.fullmatch(stripped)
        if hint:
            flush_paragraph()
            layout = (hint[1], int(hint[2]), hint[3] or "")
            continue
        if stripped == "<!-- atlas:pagebreak -->":
            flush_paragraph(); close_list()
            parts.append('<div class="page-break"></div>'); first = True
            continue
        if re.fullmatch(r"<!-- atlas:scene id=[A-Za-z0-9_-]+ -->", stripped):
            flush_paragraph(); close_list()
            if parts:
                parts.append(ornament)
            first = True
            continue
        if not stripped:
            flush_paragraph(); close_list()
            continue
        if _FOOTNOTE_DEF_RE.match(stripped) and notes.get(
                _FOOTNOTE_DEF_RE.match(stripped)[1]):
            flush_paragraph(); close_list()
            continue          # printed under the rule at the end instead
        figure = re.fullmatch(r"!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]", stripped)
        if figure and is_figure_path(figure[1]):
            flush_paragraph(); close_list()
            opts = figure_options(figure[2] or "")
            figures.append(figure[1])
            name = html.escape(image_prefix + figure[1], quote=True)
            caption = f"<figcaption>{_inline_html(opts['caption'])}</figcaption>" if opts["caption"] else ""
            parts.append(f'<figure class="align-{opts["align"]}" style="width:{opts["width"]}%"><img src="{name}" alt="{html.escape(opts["caption"] or alt(figure[1]), quote=True)}"/>{caption}</figure>')
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if heading:
            flush_paragraph(); close_list()
            level = min(len(heading[1]) + 1, 6)
            parts.append(f"<h{level}>{inline(heading[2])}</h{level}>"); first = True
            continue
        if re.fullmatch(r"(?:---+|\*\*\*+|\* \* \*)", stripped):
            flush_paragraph(); close_list()
            parts.append(ornament); first = True
            continue
        if stripped.startswith(">"):
            flush_paragraph(); close_list()
            parts.append(f"<blockquote><p>{inline(stripped.lstrip('> '))}</p></blockquote>")
            continue
        item = re.match(r"^(?:([-*+])|(\d+)[.)])\s+(.*)$", stripped)
        if item:
            flush_paragraph()
            kind = "ul" if item[1] else "ol"
            if in_list != kind:
                close_list()
                start = f' start="{int(item[2])}"' if item[2] and int(item[2]) != 1 else ""
                parts.append(f"<{kind}{start}>"); in_list = kind
            parts.append(f"<li>{inline(item[3])}</li>")
            continue
        if in_list:
            close_list()
        paragraph.append(stripped)
    flush_paragraph(); close_list()
    if notes and notes_as == "epub":
        # One aside per note: a reading app shows it as a pop-up from its
        # reference and leaves it out of the running text.
        rows = []
        for name, text in notes.items():
            anchor = html.escape(f"{key}-{name}", quote=True)
            rows.append(f'<aside epub:type="footnote" role="doc-footnote" id="fn-{anchor}"><p>{_inline_html(text)} '
                        f'<a class="fn-back" href="#fnref-{anchor}" role="doc-backlink">\u21a9</a></p></aside>')
        parts.append('<section class="footnotes" epub:type="footnotes"><hr/>' + "".join(rows) + "</section>")
    elif notes and notes_as != "omit":
        rows = []
        for number, (name, text) in enumerate(notes.items(), 1):
            anchor = html.escape(f"{key}-{name}", quote=True)
            rows.append(f'<li id="fn-{anchor}">{_inline_html(text)} '
                        f'<a class="fn-back" href="#fnref-{anchor}">\u21a9</a></li>')
        parts.append('<aside class="footnotes"><hr/><ol>'
                     + "".join(rows) + "</ol></aside>")
    return "\n".join(parts), figures


BOOK_CSS = """body { font-family: Georgia, 'Times New Roman', serif; line-height: 1.6; max-width: 38em; margin: 2em auto; padding: 0 1em; color: #1a1a1a; }
h1, h2, h3 { font-weight: 600; line-height: 1.25; }
h1.book { text-align: center; margin-top: 3em; } p.author { text-align: center; font-style: italic; }
section.chapter { margin-top: 4em; } section.chapter > h2 { text-align: center; margin-bottom: 2em; }
p { margin: 0 0 0.9em; text-indent: 1.5em; } p.first, p.scene-break, p.ms-style-epigraph, p.ms-style-verse, p.ms-style-letter, blockquote p { text-indent: 0; }
p.scene-break { text-align: center; letter-spacing: 0.4em; margin: 1.5em 0; }
p.ms-style-epigraph { text-align: center; font-style: italic; margin: 1.5em 3em; }
p.ms-style-letter { font-style: italic; margin: 1em 2em; } p.ms-style-verse { margin-left: 2em; white-space: pre-line; }
figure { margin: 1.5em auto; } figure img { width: 100%; height: auto; } figcaption { font-size: 0.85em; text-align: center; color: #555; }
figure.align-left { margin-left: 0; } figure.align-right { margin-left: auto; margin-right: 0; }
sup.fn a { text-decoration: none; } aside.footnotes { margin-top: 3em; font-size: 0.88em; }
aside.footnotes hr { border: 0; border-top: 1px solid #ccc; width: 30%; margin: 0 0 1em; }
aside.footnotes li { margin-bottom: 0.5em; text-indent: 0; } a.fn-back { text-decoration: none; }
.page-break { page-break-after: always; }
p.scene-space { margin: 0.75em 0; }
section.part { text-align: center; margin: 30vh 0 0; page-break-before: always; page-break-after: always; }
figure.heading-art { margin: 0 auto 1.5em; text-align: center; } figure.heading-art img { width: auto; max-width: 60%; max-height: 30vh; }
section.part figure.heading-art { margin-top: -20vh; }
section.part h1 { font-size: 1.6em; letter-spacing: 0.08em; } section.part p.part-title { text-indent: 0; font-size: 1.3em; font-style: italic; }
nav.matter-contents li.part { font-weight: 600; margin-top: 1em; }
section.cover { margin: 0; text-align: center; } section.cover img { max-width: 100%; max-height: 100vh; }
section.matter, nav.matter { margin-top: 4em; } section.matter p, nav.matter li { text-indent: 0; }
section.matter-copyright p { font-size: 0.85em; margin-bottom: 0.6em; }
section.matter-dedication p { text-align: center; font-style: italic; margin-top: 3em; }
section.matter > h2, nav.matter > h2 { text-align: center; margin-bottom: 2em; }
nav.matter-contents ol { list-style: none; padding: 0; } nav.matter-contents li { margin: 0 0 0.5em; } nav.matter-contents a { text-decoration: none; color: inherit; }
section.opening-drop-cap p.opening::first-letter, section.opening-both p.opening::first-letter { float: left; font-size: 3.4em; line-height: 0.85; margin: 0.06em 0.08em 0 0; }
section.opening-small-caps p.opening::first-line, section.opening-both p.opening::first-line { font-variant: small-caps; letter-spacing: 0.04em; }
"""


def _art_html(src: str, alt: str = "") -> str:
    """A heading picture above a chapter's or a Part's title."""
    return (f'<figure class="heading-art"><img src="{html.escape(src, quote=True)}" '
            f'alt="{html.escape(alt, quote=True)}"/></figure>' if src else "")


def _part_html(part: dict[str, str], epub: bool = False, art: str = "", alt: str = "") -> str:
    """A Part's title page as XHTML, under its heading picture's ``art`` src."""
    kind = ' epub:type="part"' if epub else ""
    title = f'<p class="part-title">{html.escape(part["title"], quote=False)}</p>' if part.get("title") else ""
    return f'<section class="part"{kind}>{_art_html(art, alt)}<h1>{html.escape(part["label"], quote=False)}</h1>{title}</section>'


def _book_html(manifest: dict[str, Any], pages: Iterable[dict[str, Any]], image_prefix: str = "../../") -> tuple[str, list[str]]:
    style = manifest["style"]
    title = html.escape(manifest["title"], quote=False)
    head = [f'<h1 class="book">{title}</h1>']
    if style.get("subtitle"):
        head.append(f'<p class="author">{html.escape(style["subtitle"], quote=False)}</p>')
    code = book_language(style)
    if style.get("author"):
        byline = words("by {author}", code, author=style["author"])
        head.append(f'<p class="author">{html.escape(byline, quote=False)}</p>')
    sections = []
    figures: list[str] = []
    mark = SCENE_BREAK_MARKS.get(style.get("scene_break"), "* * *")
    opening = html.escape(style.get("opening", "plain"), quote=True)
    pages = list(pages)
    head.extend(_matter_html(*row) for row in _matter(style, "front"))
    if style.get("contents_page") and pages:
        head.append(_contents_html(pages, lambda index: f"#chapter-{index}", code))
    numbers = chapter_numbers([page["title"] for page in pages])
    for index, page in enumerate(pages, 1):
        body, used = _chapter_html(page["markdown"], image_prefix, f"c{index}", mark)
        figures.extend(used)
        chapter_title = page["title"]
        if style.get("chapter_numbers", True):
            chapter_title = chapter_heading(chapter_title, numbers[index - 1], code)
        chapter_title = html.escape(chapter_title, quote=False)
        if page.get("part"):
            part_art = page["part"].get("image")
            sections.append(_part_html(page["part"], art=image_prefix + part_art if part_art else "",
                                       alt=figure_label(part_art or "")))
        art = _art_html(image_prefix + page["image"], figure_label(page["image"])) if page.get("image") else ""
        sections.append(f'<section class="chapter opening-{opening}" id="chapter-{index}">{art}<h2>{chapter_title}</h2>\n{body}\n</section>')
    from .. import author_fonts
    style_css = BOOK_CSS
    author_specs: dict[str, list[str]] = {}
    all_text = "\n".join(head + sections)
    body_choice = style.get("font", "georgia")
    heading_choice = style.get("heading_font", "display")
    extra_rules: list[str] = []
    if author_fonts.is_author_font(body_choice):
        css_fam = author_fonts.css_family_name(body_choice)
        if css_fam:
            author_specs.setdefault(body_choice, []).append(all_text)
            extra_rules.append(f'body {{ font-family: "{css_fam}", Georgia, serif; }}')
    if author_fonts.is_author_font(heading_choice):
        h_fam = author_fonts.css_family_name(heading_choice)
        if h_fam:
            author_specs.setdefault(heading_choice, []).append(all_text)
            extra_rules.append(f'h1, h2, h3, h4, h5, h6 {{ font-family: "{h_fam}", Georgia, serif; }}')
    if author_specs:
        face_css = author_fonts.svg_font_face_css({k: "".join(v) for k, v in author_specs.items()})
        style_css = (face_css + "\n" if face_css else "") + style_css + "\n" + "\n".join(extra_rules)
    document = (f'<!DOCTYPE html>\n<html lang="{code}"><head><meta charset="utf-8"/>'
                f'<title>{title}</title><style>{style_css}</style></head><body>\n'
                + "\n".join(head) + "\n" + "\n".join(sections)
                + "".join("\n" + _matter_html(*row) for row in _matter(style, "back"))
                + "\n</body></html>\n")
    return document, figures


def _book_epub(manifest: dict[str, Any], pages: list[dict[str, Any]], world_dir: str,
               kindle: bool = False) -> bytes:
    """The book as an EPUB 3 (ebook.py); with ``kindle``, held to KDP's rules."""
    from .ebook import book_epub
    return book_epub(manifest, pages, world_dir, kindle)


def dramatis(book_dir: str, manifest: dict[str, Any], inherited: Any = None) -> str:
    """The Dramatis personae page's text when the book prints one: each
    character's facts as they hold at the book's end, over what earlier
    books of its series left standing (or ``inherited``, for an omnibus)."""
    if not manifest["style"].get("dramatis_personae"):
        return ""
    from .planning import dramatis_text, facts_at_end
    from .storage import book_series_facts
    earlier = book_series_facts(book_dir, manifest) if inherited is None else inherited
    return dramatis_text(facts_at_end(manifest, earlier))


def export_book(world_dir: str, book: Any, fmt: Any, preset: Any = None,
                lang: Any = None) -> dict[str, Any]:
    """The book in chapter order as one document, kept under renders/.

    With a `preset` (presets.py) the book is set by the preset's style laid
    over its own, in the preset's format, and the file is named for it; the
    book's saved style is not touched. `lang` is the interface language the
    author exports from: the book's own words follow it unless the book
    names a language of its own.
    """
    from ..writing_interchange import _combined_rtf, _opml

    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    stem = os.path.basename(book_dir)
    if preset not in (None, ""):
        from .presets import find_preset, slug
        from .storage import normalise_style
        chosen = find_preset(manifest, preset)
        if chosen["format"] == "pdf":
            raise ManuscriptError("A PDF preset prints from Read book: choose it there, or in Export, to print")
        fmt = fmt or chosen["format"]
        manifest["style"] = normalise_style(chosen["style"], base=manifest["style"])
        stem = f"{stem}-{slug(chosen['name'])}"
    from .glossary import book_glossary
    code = book_language(manifest["style"], lang)
    manifest["style"] = {**manifest["style"], "language": code,
                         "_dramatis": dramatis(book_dir, manifest),
                         "_glossary": book_glossary(world_dir, book_dir, manifest, code),
                         # The e-book's own cover, world-relative (a shelf
                         # picture lives in the book's folder).
                         "_ebook_cover": storage.heading_image_path(book_dir, manifest["style"].get("ebook_cover"))}
    form = str(fmt or "").strip().lower()
    if form not in EXPORT_FORMATS:
        raise ManuscriptError("Export format must be one of " + ", ".join(EXPORT_FORMATS))
    pages = _book_pages(book_dir, manifest)
    if not pages:
        raise ManuscriptError("This book has no chapters to export yet")
    out_dir = os.path.join(world_dir, EXPORT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    if form in ("docx", "docx-insights"):
        appendix = None
        if form == "docx-insights":
            from .report_files import latest_report, read_report
            saved = latest_report(book_dir)
            if saved is None:
                raise ManuscriptError("Save an Insights report for this book first: Book → Insights, "
                                      "then Save report. The Word export adds the latest one as an appendix.")
            appendix = read_report(saved)
        path = os.path.join(out_dir, stem + ("-insights" if appendix else "") + ".docx")
        data = _book_docx(manifest, pages, world_dir, appendix)
        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif form == "markdown":
        path = os.path.join(out_dir, stem + ".md")
        data = _book_markdown(manifest, pages).encode("utf-8")
        content_type = "text/markdown; charset=utf-8"
    elif form == "html":
        path = os.path.join(out_dir, stem + ".html")
        data = _book_html(manifest, pages)[0].encode("utf-8")
        content_type = "text/html; charset=utf-8"
    elif form in ("epub", "kindle"):
        # A Kindle file says so in its name (the Kindle preset's already does).
        if form == "kindle" and not stem.endswith("-kindle"):
            stem += "-kindle"
        path = os.path.join(out_dir, stem + ".epub")
        data = _book_epub(manifest, pages, world_dir, kindle=form == "kindle")
        content_type = "application/epub+zip"
    else:
        path = os.path.join(out_dir, stem + "_scrivener.zip")
        buffer = io.BytesIO()
        from .transfer import TRANSFER_FORMAT, TRANSFER_VERSION, world_reference
        scene_metadata = []
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for index, page in enumerate(pages, 1):
                archive.writestr("chapters/" + numbered_name(index, page["source"]), _portable(page["markdown"]))
            for index, page in enumerate(pages, 1):
                chapter = manifest['chapters'][index - 1]
                raw_path = f"cartovox/chapters/{index:03d}.md"
                archive.writestr(raw_path, _NOTE_RE.sub('', page['markdown']))
                scene_metadata.append({'path':raw_path, 'title':chapter['title'],
                                       'part':chapter.get('part') or '',
                                       'scenes':chapter.get('scenes') or []})
            archive.writestr(f"{stem}.rtf", _combined_rtf(
                [{**page, "markdown": _portable(page["markdown"])} for page in pages]))
            archive.writestr(f"{stem} Binder.opml", _opml(
                [{**page, "source": page["source"], "markdown": _portable(page["markdown"])} for page in pages],
                title=manifest["title"]))
            archive.writestr("atlas-manuscript-manifest.json", json.dumps({
                "schema_version": SCHEMA_VERSION, "book": manifest["title"],
                "style": {key: value for key, value in manifest["style"].items() if not key.startswith("_")}, "created_at": int(time.time()),
                "chapters": [page["source"] for page in pages],
                "transfer_format": TRANSFER_FORMAT, "transfer_schema_version": TRANSFER_VERSION,
                "world_reference": world_reference(world_dir), "scene_metadata": scene_metadata,
            }, indent=2, ensure_ascii=False) + "\n")
        data = buffer.getvalue()
        content_type = "application/zip"
    with open(path, "wb") as handle:
        handle.write(data)
    return {"path": path, "download_name": os.path.basename(path), "format": form,
            "content_type": content_type, "chapters": len(pages)}


def manuscript_relative_paths(world_dir: str) -> list[str]:
    """Every file the manuscript owns, relative to the world folder."""
    root = _novels_root(world_dir)
    rows = []
    if not os.path.isdir(root):
        return rows
    for folder, _dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(folder, name)
            rows.append(os.path.relpath(full, world_dir).replace(os.sep, "/"))
    return sorted(rows)
