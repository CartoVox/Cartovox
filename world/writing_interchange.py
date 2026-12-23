"""Portable writing interchange for Scrivener and Ellipsus.

CartoVox never edits a native writing-app project.  It exports documented import
formats and converts supported documents into author-owned Compendium pages while
retaining the original upload for recovery.
"""

from __future__ import annotations

import base64
import bisect
from collections import Counter
import html
import io
import json
import os
import re
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence
from xml.etree import ElementTree as ET

from . import scrivener_project
from .inline_text import BREAK, Piece, escape, join_breaks, pieces, plain_text
from .manifest import atomic_write_json, read_json

try:
    from pypdf import PdfReader
except ImportError:  # A stale source checkout should still open non-PDF worlds.
    PdfReader = None


SCHEMA_VERSION = 1

# --- what an import is allowed to be ---------------------------------------
#
# These bounds exist to stop a malicious file exhausting the machine, and that
# is all they are for. They had drifted into refusing ordinary books.
#
# The one that bit hardest measured the wrong thing entirely: a flat ceiling on
# the size of a DOCX's `document.xml`. That number is not how long a book is,
# it is how much editing churn Word has left in it. A manuscript worked on for
# a year comes back with every word in its own `<w:r>` element carrying a font,
# a language and two revision ids, so 85,000 words -- a normal novel -- weighs
# 19 MB of XML inside a 1.35 MB file. It was refused as "too large" while a
# 250,000-word draft that had never been edited sailed through. The ceiling is
# gone: the body is parsed incrementally now, one paragraph at a time, so the
# memory it costs no longer depends on the document's length at all.
#
# What is left is bounded on the two things that can actually hurt: the bytes
# the machine has to hold, and the ratio a zip claims to expand by, which is
# what a decompression bomb is and what an author's novel never is.
MAX_IMPORT_BYTES = 128 * 1024 * 1024
MAX_DOCX_ENTRIES = 4_096
MAX_DOCX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
#: A real DOCX compresses about fifteen to one. A bomb claims thousands.
MAX_DOCX_EXPANSION_RATIO = 400
MAX_PDF_PAGES = 20_000
#: Roughly five million words -- eight times the longest novel ever published.
MAX_WRITING_CHARS = 32 * 1024 * 1024
MAX_PDF_TEXT_CHARS = MAX_WRITING_CHARS
MAX_IMPORTED_CHAPTERS = 5_000
TARGET_EXTENSIONS = {
    # ".zip" is a whole Scrivener project (.scriv), read from its binder.
    "scrivener": {".docx", ".md", ".markdown", ".opml", ".pdf", ".rtf", ".txt", ".zip"},
    "ellipsus": {".docx", ".md", ".markdown", ".txt"},
}
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
# "Part" and "Book" divide a manuscript exactly as "Chapter" does, and some
# novels use nothing else. Reading only "Chapter" left those books as one
# section per named piece of front matter and a single enormous middle.
_CHAPTER_RE = re.compile(
    r"^(?P<title>(?:prologue|epilogue|foreword|afterword|introduction|"
    r"interlude(?:\s+[\w'’.-]+){0,6}|(?:chapter|part|book)\s+(?:\d+|[ivxlcdm]+|"
    r"[a-z][\w'’.-]*)(?:\s*(?::|[-–—])\s*.+|(?:\s+[\w'’.-]+){1,12})?))$",
    re.IGNORECASE,
)


def _target(value: str) -> str:
    target = str(value or "").strip().lower()
    if target not in TARGET_EXTENSIONS:
        raise ValueError("Writing target must be Scrivener or Ellipsus")
    return target


def _safe_stem(value: str, fallback: str = "Imported writing") -> str:
    stem = Path(os.path.basename(str(value or ""))).stem
    stem = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "-", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .-")
    return (stem or fallback)[:100]


def _unique_path(folder: str, stem: str, suffix: str) -> str:
    os.makedirs(folder, exist_ok=True)
    candidate = os.path.join(folder, stem + suffix)
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{stem} {index}{suffix}")
        index += 1
    return candidate


def _portable_markdown(text: str) -> str:
    """Remove Obsidian-only link syntax without discarding its visible text."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")

    def embed(match: re.Match) -> str:
        target = match.group(1).strip()
        return f"[Embedded CartoVox reference: {target}]"

    def wiki(match: re.Match) -> str:
        target = match.group(1).strip()
        label = (match.group(2) or target).strip()
        return label

    text = re.sub(r"!\[\[([^\]]+)\]\]", embed, text)
    return re.sub(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", wiki, text)


def _page_title(relative: str, markdown: str) -> str:
    heading = re.search(r"^#\s+(.+?)\s*$", markdown, re.MULTILINE)
    return (heading.group(1).strip() if heading else Path(relative).stem)


def _collect_pages(world_dir: str) -> list[dict]:
    root = os.path.realpath(world_dir)
    candidates: list[tuple[str, str]] = []
    worldbook = os.path.join(root, "WORLDBOOK.md")
    if os.path.isfile(worldbook):
        candidates.append(("WORLDBOOK.md", worldbook))
    codex = os.path.join(root, "codex")
    if os.path.isdir(codex):
        for folder, dirs, files in os.walk(codex):
            dirs[:] = sorted(name for name in dirs if not name.startswith("."))
            for name in sorted(files):
                if name.lower().endswith((".md", ".markdown")):
                    full = os.path.realpath(os.path.join(folder, name))
                    if full.startswith(codex + os.sep):
                        candidates.append((os.path.relpath(full, root), full))
    pages = []
    seen = set()
    for relative, path in candidates:
        if relative.casefold() in seen:
            continue
        seen.add(relative.casefold())
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            markdown = _portable_markdown(handle.read())
        pages.append({
            "source": relative.replace(os.sep, "/"),
            "title": _page_title(relative, markdown),
            "markdown": markdown.strip() + "\n",
        })
    if not pages:
        raise FileNotFoundError("This world does not have writing to export yet")
    return pages


def _shown_source(page: dict) -> str:
    """A page's path as the author sees it: the world keeps its pages in
    ``codex/``, and the author knows that folder as the Compendium."""
    return re.sub(r"^codex/", "Compendium/", page["source"])


def _archive_name(index: int, page: dict) -> str:
    return "pages/" + numbered_name(index, _shown_source(page))


def numbered_name(index: int, source: str) -> str:
    """A page's file name in a transfer: its place in the order, then its own
    name in whatever script it is written."""
    stem = re.sub(r"\.(?:md|markdown)$", "", str(source), flags=re.I)
    stem = re.sub(r"[^\w.-]+", "-", unicodedata.normalize("NFC", stem)).strip(".-")
    return f"{index:03d}-{stem or 'page'}.md"


#: A bullet or a numbered item, on one line of Markdown.
LIST_ITEM_RE = re.compile(r"^(?P<indent>[ \t]*)(?!(?:[-*_][ \t]*){3,}$)(?:(?P<bullet>[-*+])|(?P<number>\d{1,9})[.)])[ \t]+(?P<text>\S.*)$")


def list_level(item: re.Match, indents: list[int]) -> int:
    """How deep a list item sits. ``indents`` holds the indents of the items
    it may sit under, and is kept for the next one; clear it when a list ends."""
    indent = len(item["indent"].expandtabs(4))
    while indents and indent < indents[-1] + 2:
        indents.pop()
    indents.append(indent)
    return min(8, len(indents) - 1)


def inline_markdown(text: str) -> list[tuple[str, bool, bool, bool]]:
    """A markdown line as `(text, bold, italic, code)` pieces.

    One definition (world/inline_text.py), used by everything that writes a
    word-processor file. The book export had its own and the two world
    transfers had none at all, so a page of notes left CartoVox with `*its
    emphasis*` spelled out in asterisks -- the same loss the import used to
    inflict, in the other direction.
    """
    return [(piece.text, piece.bold, piece.italic, piece.code) for piece in pieces(text)]


def _rtf_escape(text: str) -> str:
    parts = []
    for char in text:
        code = ord(char)
        if char in "\\{}":
            parts.append("\\" + char)
        elif char == "\n":
            parts.append("\\par\n")
        elif char == BREAK:
            parts.append("\\line ")
        elif 32 <= code < 127:
            parts.append(char)
        else:
            # RTF counts in signed 16-bit units: an emoji is two of them.
            units = char.encode("utf-16-le")
            for at in range(0, len(units), 2):
                parts.append(f"\\u{int.from_bytes(units[at:at + 2], 'little', signed=True)}?")
    return "".join(parts)


def _rtf_inline(text: str) -> str:
    """One markdown line as RTF, with its emphasis carried rather than typed."""
    out = []
    for piece, bold, italic, code, href, _note, _at in pieces(text, links=True):
        opening = ("\\b " if bold else "") + ("\\i " if italic else "") \
            + ("\\f1 " if code else "")
        closing = ("\\b0 " if bold else "") + ("\\i0 " if italic else "") \
            + ("\\f0 " if code else "")
        words = opening + _rtf_escape(piece) + closing
        out.append(r'{\field{\*\fldinst HYPERLINK "%s"}{\fldrslt %s}}' % (_rtf_escape(href), words) if href else words)
    return "".join(out)


def _combined_rtf(pages: Iterable[dict]) -> bytes:
    body = [r"{\rtf1\ansi\deff0{\fonttbl{\f0 Georgia;}{\f1 Menlo;}}"]
    for page in pages:
        part = page.get("part")
        if part:
            # A chapter that opens a Part follows the Part's own title page.
            body.append(r"\page\qc\f0\fs48\b " + _rtf_escape(part["label"]) + r"\b0\par ")
            if part.get("title"):
                body.append(r"\fs36\i " + _rtf_escape(part["title"]) + r"\i0\par ")
            body.append(r"\ql\fs24 ")
        body.append(r"\page\f0\fs36\b " + _rtf_escape(page["title"]) + r"\b0\fs24\par ")
        indents: list[int] = []
        for line in join_breaks(page["markdown"]).splitlines():
            heading = re.match(r"^#{1,6}\s+(.*)$", line)
            item = LIST_ITEM_RE.match(line)
            if line.strip() and not item:
                indents.clear()
            if heading:
                body.append(r"\b " + _rtf_escape(plain_text(heading[1])) + r"\b0\par ")
            elif item:
                body.append(rf"\li{360 * (list_level(item, indents) + 1)} " + (r"\u8226?" if item["bullet"] else item["number"] + ".")
                            + r"\tab " + _rtf_inline(item["text"]) + r"\par\li0 ")
            elif line.startswith(">"):
                body.append(r"\li720 " + _rtf_inline(line.lstrip("> ")) + r"\par\li0 ")
            else:
                body.append(_rtf_inline(line) + r"\par ")
    body.append("}")
    return "".join(body).encode("ascii", errors="strict")


def _opml(pages: Iterable[dict], title: str = "CartoVox Compendium") -> bytes:
    root = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = title
    body = ET.SubElement(root, "body")
    groups: dict[str, ET.Element] = {}
    # A book's Parts are the binder's folders: each chapter from the one
    # that opens a Part to the next sits inside it, as Scrivener keeps them.
    shelf = body
    for page in pages:
        part = page.get("part")
        if part:
            shelf = ET.SubElement(body, "outline", {"text": part.get("line") or part["label"]})
        parts = _shown_source(page).split("/")
        parent = shelf
        if len(parts) > 1:
            group = "/".join(parts[:-1])
            parent = groups.get(group)
            if parent is None:
                parent = ET.SubElement(shelf, "outline", {"text": group})
                groups[group] = parent
        ET.SubElement(parent, "outline", {
            "text": page["title"],
            "_note": page["markdown"][:12000],
        })
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


#: Control characters an imported text file can carry; one makes Word call the
#: whole file damaged.
_NOT_IN_WORD_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def docx_run(text: str, bold: bool = False, italic: bool = False, code: bool = False) -> str:
    """One stretch of words as a Word run, its line breaks as Word's own."""
    props = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
    if code:
        props = '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/>' + props
    props = f"<w:rPr>{props}</w:rPr>" if props else ""
    body = "<w:br/>".join(
        f'<w:t xml:space="preserve">{html.escape(part, quote=False)}</w:t>' if part else ""
        for part in re.split(f"[\n{BREAK}]", _NOT_IN_WORD_RE.sub("", text)))
    return f"<w:r>{props}{body}</w:r>"


def _docx_paragraph(text: str, style: str = "", *, emphasis: bool = True) -> str:
    props = (f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else "")
    runs = []
    for piece in pieces(text, links=True) if emphasis else [Piece(str(text))]:
        run = docx_run(piece.text, piece.bold, piece.italic, piece.code)
        runs.append(f'<w:fldSimple w:instr=" HYPERLINK &quot;{html.escape(piece.href, quote=True)}&quot; ">{run}</w:fldSimple>'
                    if piece.href else run)
    return f"<w:p>{props}{''.join(runs)}</w:p>"


#: The look of the headings the world transfers use: Word shows a style a file
#: never describes as ordinary text.
_DOCX_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<w:styles xmlns:w="{W_NS}">'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/><w:sz w:val="24"/></w:rPr></w:style>'
    + "".join(
        f'<w:style w:type="paragraph" w:styleId="{key}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/>'
        f'<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/></w:pPr>'
        f'<w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr></w:style>'
        for key, name, size in (("Title", "Title", 48), ("Heading1", "heading 1", 36),
                                ("Heading2", "heading 2", 30), ("Heading3", "heading 3", 26)))
    + "</w:styles>")


def _combined_docx(pages: Iterable[dict]) -> bytes:
    paragraphs = []
    for page_index, page in enumerate(pages):
        if page_index:
            paragraphs.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        paragraphs.append(_docx_paragraph(page["title"], "Title", emphasis=False))
        for line in join_breaks(page["markdown"]).splitlines():
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)
            if heading:
                paragraphs.append(_docx_paragraph(
                    heading.group(2), f"Heading{min(len(heading.group(1)), 3)}"))
            elif line.strip():
                paragraphs.append(_docx_paragraph(line))
            else:
                paragraphs.append("<w:p/>")
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}"><w:body>'
        + "".join(paragraphs)
        + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
          '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
          '</w:sectPr></w:body></w:document>')
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '</Types>')
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>')
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", _DOCX_STYLES)
        archive.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>')
    return output.getvalue()


def export_writing_bundle(world_dir: str, target: str) -> str:
    target = _target(target)
    pages = _collect_pages(world_dir)
    filename = f"atlas_{target}_transfer.zip"
    output_path = os.path.join(world_dir, filename)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "target": target,
        "created_at": int(time.time()),
        "page_count": len(pages),
        "sources": [page["source"] for page in pages],
        "ownership": "Portable copies only; CartoVox did not modify a writing-app project.",
    }
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, page in enumerate(pages, 1):
            archive.writestr(_archive_name(index, page), page["markdown"])
        archive.writestr("atlas-transfer-manifest.json", json.dumps(
            manifest, indent=2, ensure_ascii=False) + "\n")
        if target == "scrivener":
            archive.writestr("CartoVox Compendium.rtf", _combined_rtf(pages))
            archive.writestr("CartoVox Binder.opml", _opml(pages))
            archive.writestr("README.txt", (
                "CARTOVOX -> SCRIVENER\n\n"
                "Unzip this package. In Scrivener, use File > Import > Files to "
                "import CartoVox Compendium.rtf or the individual Markdown pages. "
                "CartoVox Binder.opml is included as an optional outline/binder "
                "starting point. This package is not a native .scriv project and "
                "does not modify one.\n"))
        else:
            archive.writestr("CartoVox Compendium.docx", _combined_docx(pages))
            archive.writestr("README.txt", (
                "CARTOVOX -> ELLIPSUS\n\n"
                "Unzip this package, then import CartoVox Compendium.docx or select the "
                "individual Markdown pages in Ellipsus. Markdown is text-only; "
                "use the DOCX when document formatting matters.\n"))
    return output_path


def _validate_docx(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    if len(entries) > MAX_DOCX_ENTRIES:
        raise ValueError("DOCX contains too many files")
    total = 0
    compressed = 0
    for entry in entries:
        normalized = entry.filename.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            raise ValueError("DOCX contains an unsafe file path")
        total += entry.file_size
        compressed += entry.compress_size
        if total > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise ValueError("DOCX expands beyond the safe import limit")
    # A decompression bomb is defined by its ratio, not its size. Judging by
    # size alone is what refused real manuscripts: Word's markup compresses
    # about fifteen to one, so the biggest honest books look enormous unpacked
    # while staying small on disk.
    if compressed and total / compressed > MAX_DOCX_EXPANSION_RATIO:
        raise ValueError("DOCX expands beyond the safe import limit")
    if "word/document.xml" not in archive.namelist():
        raise ValueError("DOCX does not contain a document body")


#: Word character styles that mean emphasis without setting the toggle.
_DOCX_ITALIC_STYLES = {"emphasis", "intenseemphasis", "quote", "intensequote",
                       "booktitle"}
_DOCX_BOLD_STYLES = {"strong", "intensereference"}


def _docx_toggle(properties: Any, name: str) -> bool:
    """Whether a run property toggle is on. `w:val="0"` means it is off."""
    node = properties.find(f"{{{W_NS}}}{name}")
    if node is None:
        return False
    value = node.get(f"{{{W_NS}}}val")
    return value is None or value.lower() not in {"0", "false", "off"}


def _docx_run_emphasis(run: Any) -> str:
    """The markdown markers a run's own formatting asks for."""
    properties = run.find(f"{{{W_NS}}}rPr")
    if properties is None:
        return ""
    style_node = properties.find(f"{{{W_NS}}}rStyle")
    style = (style_node.get(f"{{{W_NS}}}val", "") or "").lower() \
        if style_node is not None else ""
    italic = (_docx_toggle(properties, "i") or _docx_toggle(properties, "iCs")
              or style in _DOCX_ITALIC_STYLES)
    bold = (_docx_toggle(properties, "b") or _docx_toggle(properties, "bCs")
            or style in _DOCX_BOLD_STYLES)
    return ("**" if bold else "") + ("*" if italic else "")


#: Word's own separator notes, which are rules and spacing rather than writing.
_DOCX_NOTE_MACHINERY = {"separator", "continuationSeparator", "continuationNotice"}


def _new_notes() -> dict[str, Any]:
    """State for gathering a document's footnotes as it is read.

    Notes arrive as markdown footnotes -- `[^1]` where the reference stood and
    `[^1]: …` in its own paragraph straight after the one that referred to it.
    Keeping the definition beside its reference rather than collecting them at
    the end of the document is what lets a note survive being split into
    chapters: gathered at the end, every note in the book would have landed in
    the last chapter, a long way from the sentence that raised it.

    They are not turned into CartoVox notes. A CartoVox note is private and appears
    in no export; a footnote in a novel is part of the published text, and
    filing one as the other would lose it just as completely as dropping it.
    """
    return {"texts": {}, "numbers": {}, "pending": []}


def _note_marker(notes: dict, kind: str, identifier: Any) -> str:
    """The `[^n]` for one reference, numbering notes in the order they appear."""
    key = (kind, str(identifier))
    text = notes["texts"].get(key)
    if text is None:
        return ""
    number = notes["numbers"].get(key)
    if number is None:
        number = len(notes["numbers"]) + 1
        notes["numbers"][key] = number
    notes["pending"].append(f"[^{number}]: {text}")
    return _Markdown(f"[^{number}]")


class _Markdown(str):
    """Text an import has already written as Markdown: a note's mark, a link."""


class _ListLine(str):
    """A line of a list: the items of one list stand on neighbouring lines."""


def _hard_breaks(text: str) -> str:
    """A paragraph's line breaks as Markdown's, so a poem or an address keeps
    its lines; a chapter's label over its title stays two plain lines, as
    the chapter detector reads them."""
    text = re.sub(f"[ \\t]*{BREAK}(?:[ \\t]*{BREAK})*[ \\t]*", BREAK, text).strip(BREAK)
    lines = text.split(BREAK)
    if len(lines) == 1:
        return text
    return ("\n" if any(_chapter_title(line) for line in lines) else "\\\n").join(lines)


def _not_a_list(text: str) -> str:
    """A paragraph that opens with a typed dash, as speech does in Spanish or
    Polish, is a paragraph, not an item of a list."""
    return re.sub(r"^([ \t]*)([-+>])(?=[ \t]+\S*\w)", r"\1\\\2", text)


def _same_list(before: str, line: str) -> bool:
    """Whether two list lines stand together: a number other than one cannot
    follow a bullet's text without a blank line between."""
    old, new = LIST_ITEM_RE.match(before), LIST_ITEM_RE.match(line)
    return bool(old and new and (new["bullet"] or old["number"] or int(new["number"]) == 1))


def _emphasised(pieces: Sequence[tuple[str, str]]) -> str:
    """Markdown for a sequence of `(markers, text)` pieces.

    Neighbours carrying the same formatting are joined before they are
    marked, because a word processor splits a sentence into runs wherever it
    likes and marking each one gives `*I* *will* *not*` where the author
    wrote one emphasised clause. The markers also move outside any
    surrounding spaces: markdown does not read `* text *` as emphasis at all.
    """
    merged: list[list[str]] = []
    words = any(character.isalnum() for _markers, text in pieces for character in text)
    for markers, text in pieces:
        if not text:
            continue
        # The words' own asterisks, underscores and backslashes stay words.
        if not isinstance(text, _Markdown):
            text = escape(text, words=words and "\n" not in text)
        if merged and merged[-1][0] == markers:
            merged[-1][1] += text
        else:
            merged.append([markers, text])
    out = []
    for markers, text in merged:
        if not markers or not text.strip():
            out.append(text)
            continue
        lead = text[:len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        out.append(f"{lead}{markers}{text.strip()}{markers[::-1]}{trail}")
    return "".join(out)


def _markers(bold: bool, italic: bool) -> str:
    return ("**" if bold else "") + ("*" if italic else "")


#: Revision wrappers whose contents are not part of the manuscript. A
#: deletion's words are the ones the author took out, and `moveFrom` is a
#: passage's old position -- keeping it printed the passage twice, once where
#: it used to be and once where it now is.
_DOCX_REVISION_DROPPED = frozenset({
    f"{{{W_NS}}}del", f"{{{W_NS}}}moveFrom", f"{{{W_NS}}}pPrChange",
    f"{{{W_NS}}}rPrChange", f"{{{W_NS}}}sectPrChange",
})


def _docx_paragraph_text(paragraph: Any, *, emphasis: bool,
                         notes: Optional[dict] = None,
                         links: Optional[Mapping[str, str]] = None) -> str:
    """One paragraph's text, keeping the emphasis a novelist wrote into it.

    Only the words used to survive this. Every italic in an imported
    manuscript was thrown away in silence -- interior thought, a ship's name,
    the stress that tells a line of dialogue which way to read -- and because
    the prose all arrived intact, nothing looked wrong until an author read
    their own book back and found it flattened.

    The walk is recursive rather than a flat sweep of every `w:r` in the
    paragraph, because what a run is *inside* decides whether it belongs to
    the book. Tracked insertions and moved-to passages are the manuscript and
    are read; deletions and moved-from passages are not, and a flat sweep has
    no way to tell.

    See `_emphasised` for how the runs are stitched back together.
    """
    text_tag = f"{{{W_NS}}}t"
    break_tag = f"{{{W_NS}}}br"
    tab_tag = f"{{{W_NS}}}tab"
    run_tag = f"{{{W_NS}}}r"
    reference_tags = {f"{{{W_NS}}}footnoteReference": "footnote",
                      f"{{{W_NS}}}endnoteReference": "endnote"}
    pieces: list[tuple[str, str]] = []          # (markers, text)

    def walk(node: Any) -> None:
        for child in node:
            if child.tag in _DOCX_REVISION_DROPPED:
                continue
            if child.tag == f"{{{W_NS}}}hyperlink" and emphasis:
                url = (links or {}).get(child.get(f"{{{R_NS}}}id") or "", "")
                label = _docx_paragraph_text(child, emphasis=True)
                if url and label.strip():
                    pieces.append(("", _Markdown(label.strip() and f"[{label.strip()}]({url})")))
                    continue
            if child.tag != run_tag:
                walk(child)
                continue
            markers = _docx_run_emphasis(child) if emphasis else ""
            parts = []
            for item in child:
                if item.tag == text_tag:
                    parts.append(item.text or "")
                elif item.tag == break_tag:
                    parts.append(BREAK if emphasis and item.get(f"{{{W_NS}}}type") in (None, "textWrapping")
                                 else "\n")
                elif item.tag == tab_tag:
                    parts.append("\t")
                elif item.tag in reference_tags and notes is not None:
                    marker = _note_marker(
                        notes, reference_tags[item.tag],
                        item.get(f"{{{W_NS}}}id"))
                    if marker:
                        pieces.append(("", marker))
            text = "".join(parts)
            if text:
                pieces.append((markers, text))

    walk(paragraph)
    text = _emphasised(pieces) if emphasis else "".join(text for _none, text in pieces)
    return _hard_breaks(text)


def _docx_note_texts(archive: zipfile.ZipFile) -> dict:
    """Every footnote and endnote in a DOCX, by the id the body refers to.

    They live in their own parts, which the reader never opened, so a note in
    an imported manuscript was simply gone -- and in fiction a note is not
    apparatus, it is the joke, the aside, the translator speaking.

    Small by nature and read whole for that reason: the notes of a novel are a
    page or two even when the novel is a trilogy.
    """
    notes = _new_notes()
    for part, kind in (("word/footnotes.xml", "footnote"),
                       ("word/endnotes.xml", "endnote")):
        if part not in archive.namelist():
            continue
        try:
            root = ET.fromstring(archive.read(part))
        except (ET.ParseError, KeyError, OSError):
            continue
        for element in root:
            if element.get(f"{{{W_NS}}}type") in _DOCX_NOTE_MACHINERY:
                continue
            identifier = element.get(f"{{{W_NS}}}id")
            if identifier is None:
                continue
            body = " ".join(
                part_text for paragraph in element.iter(f"{{{W_NS}}}p")
                for part_text in [_docx_paragraph_text(paragraph, emphasis=True)]
                if part_text.strip())
            body = re.sub(r"\s+", " ", body).strip()
            if body:
                notes["texts"][(kind, str(identifier))] = body
    return notes


def _docx_links(archive: zipfile.ZipFile) -> dict[str, str]:
    """The web and mail addresses a DOCX's links lead to, by relationship."""
    try:
        root = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
    except (ET.ParseError, KeyError, OSError):
        return {}
    return {str(row.get("Id")): str(row.get("Target")) for row in root
            if re.match(r"(?:https?://|mailto:)[^\s()<>]+$", str(row.get("Target") or ""))}


class _DocxLists:
    """Which paragraphs of a DOCX are list items, and what stands before them.

    Word keeps a list's bullets and numbers in a part of their own; read
    without it, a list arrived as loose paragraphs."""

    def __init__(self, archive: zipfile.ZipFile) -> None:
        self.kinds: dict[tuple[str, int], tuple[str, int]] = {}
        self.styles: dict[str, tuple[str, int]] = {}
        self.counts: dict[tuple[str, int], int] = {}
        w = f"{{{W_NS}}}"

        def value(node: Any, name: str, fallback: str = "") -> str:
            found = node.find(w + name) if node is not None else None
            return str(found.get(w + "val", fallback)) if found is not None else fallback

        def number(text: str, fallback: int = 0) -> int:
            return int(text) if text.isdigit() else fallback

        try:
            root = ET.fromstring(archive.read("word/numbering.xml"))
        except (ET.ParseError, KeyError, OSError):
            return
        shapes = {row.get(w + "abstractNumId"): {
            number(level.get(w + "ilvl", "0")): (value(level, "numFmt", "decimal"), number(value(level, "start"), 1))
            for level in row.findall(w + "lvl")} for row in root.findall(w + "abstractNum")}
        for row in root.findall(w + "num"):
            levels = dict(shapes.get(value(row, "abstractNumId"), {}))
            for change in row.findall(w + "lvlOverride"):
                level = number(change.get(w + "ilvl", "0"))
                kind, start = levels.get(level, ("decimal", 1))
                levels[level] = kind, number(value(change, "startOverride"), start)
            for level, shape in levels.items():
                self.kinds[str(row.get(w + "numId")), level] = shape
        try:
            root = ET.fromstring(archive.read("word/styles.xml"))
        except (ET.ParseError, KeyError, OSError):
            return
        for row in root.findall(w + "style"):
            props = row.find(f"{w}pPr/{w}numPr")
            if props is not None:
                self.styles[str(row.get(w + "styleId"))] = (value(props, "numId"), number(value(props, "ilvl")))

    def marker(self, paragraph: Any, style: str) -> str:
        """``- `` or ``3. `` with its indent, or nothing for a plain paragraph."""
        w = f"{{{W_NS}}}"
        props = paragraph.find(f"{w}pPr/{w}numPr")
        name, level = self.styles.get(style, ("", 0))
        if props is not None:
            found = props.find(w + "numId")
            name = str(found.get(w + "val", "")) if found is not None else name
            found = props.find(w + "ilvl")
            level = int(found.get(w + "val", "0") or 0) if found is not None else level
        kind, start = self.kinds.get((name, level), ("none", 1))
        if kind == "none":
            return ""
        for key in [key for key in self.counts if key[0] == name and key[1] > level]:
            del self.counts[key]
        count = self.counts[name, level] = self.counts.get((name, level), start - 1) + 1
        return "   " * level + ("- " if kind == "bullet" else f"{count}. ")


def _style_token(value: Any) -> str:
    """A Word style id or shown name, folded so Quote and Intense Quote match
    in any of Word's languages."""
    return re.sub(r"[\s_\-]+", "", str(value or "")).casefold()


#: Built-in Quote and Intense Quote, by style id and by the names Word shows.
_DOCX_QUOTE_STYLES = frozenset({
    "quote", "intensequote",
    "zitat", "intensiveszitat",
    "citation", "citationintense",
    "cita", "citaintensa",
    "citacao", "citação", "citacaointensa", "citaçãointensa", "citaçãodestacada",
    "cytat", "cytatintensywny",
    "citazione", "citazioneintensa",
    "引用", "強調引用", "强调引用", "明显引用", "明顯引用",
    "인용", "강한인용",
})


class _DocxQuotes:
    """Whether a paragraph is in Word's Quote or Intense Quote style.

    The shown name follows Word's language; the style id and the style it
    is based on do not. A custom style based on Quote is a quote too."""

    def __init__(self, archive: zipfile.ZipFile) -> None:
        self.styles: dict[str, tuple[str, str]] = {}
        w = f"{{{W_NS}}}"
        try:
            root = ET.fromstring(archive.read("word/styles.xml"))
        except (ET.ParseError, KeyError, OSError):
            return
        for row in root.findall(w + "style"):
            style_id = str(row.get(w + "styleId") or "")
            name_node = row.find(w + "name")
            based = row.find(w + "basedOn")
            name = str(name_node.get(w + "val") or "") if name_node is not None else ""
            parent = str(based.get(w + "val") or "") if based is not None else ""
            self.styles[style_id] = (name, parent)
            self.styles.setdefault(style_id.casefold(), (name, parent))

    def is_quote(self, style: str) -> bool:
        seen = set()
        current = str(style or "")
        if _style_token(current) in _DOCX_QUOTE_STYLES:
            return True
        while current and current not in seen:
            seen.add(current)
            found = self.styles.get(current) or self.styles.get(current.casefold())
            if not found:
                return _style_token(current) in _DOCX_QUOTE_STYLES
            name, parent = found
            if (_style_token(current) in _DOCX_QUOTE_STYLES
                    or _style_token(name) in _DOCX_QUOTE_STYLES):
                return True
            current = parent
        return False


def _docx_paragraph_lines(stream: Any, notes: Optional[dict] = None,
                          titles: Optional[list] = None, lists: Optional[_DocxLists] = None,
                          links: Optional[Mapping[str, str]] = None,
                          quotes: Optional[_DocxQuotes] = None) -> Iterable[str]:
    """Markdown lines from a DOCX body, one paragraph at a time.

    Incremental on purpose. Reading the body whole and calling `fromstring`
    costs memory in proportion to the manuscript, which is what forced a
    ceiling on the manuscript; parsing paragraph by paragraph and dropping
    each one costs the same for a short story and for a trilogy, so there is
    nothing left for a ceiling to protect.
    """
    parser = ET.XMLPullParser(("start", "end"))
    paragraph_tag = f"{{{W_NS}}}p"
    body_tag = f"{{{W_NS}}}body"
    style_tag = f"{{{W_NS}}}pStyle"
    value_attribute = f"{{{W_NS}}}val"
    body = None
    characters = 0
    while True:
        chunk = stream.read(1 << 20)
        if not chunk:
            break
        try:
            parser.feed(chunk)
        except ET.ParseError as exc:
            raise ValueError("DOCX document XML is not readable") from exc
        for event, element in parser.read_events():
            if event == "start":
                if body is None and element.tag == body_tag:
                    body = element
                continue
            if element.tag != paragraph_tag:
                continue
            style_node = element.find(f".//{style_tag}")
            style = (style_node.get(value_attribute, "")
                     if style_node is not None else "")
            heading = re.match(r"Heading\s*([1-6])", style, re.IGNORECASE)
            is_heading = bool(heading) or style.lower() == "title"
            # A chapter heading keeps no emphasis markers. They would say
            # nothing a reader of the binder wants, and an italic `*Nazar I*`
            # is a heading the chapter detector no longer recognises.
            text = _docx_paragraph_text(element, emphasis=not is_heading,
                                        notes=notes, links=links)
            if style.lower() == "title":
                if titles is not None and text.strip():
                    titles.append(text.strip())
                yield "# " + text
            elif heading:
                yield "#" * int(heading.group(1)) + " " + text
            elif quotes is not None and quotes.is_quote(style) and text.strip():
                yield "> " + text
            else:
                marker = lists.marker(element, style) if lists is not None and text.strip() else ""
                yield _ListLine(marker + text) if marker else _not_a_list(text)
            # A note's text follows the paragraph that raised it, so it stays
            # in that chapter when the book is split.
            if notes is not None and notes["pending"]:
                for definition in notes["pending"]:
                    yield definition
                notes["pending"].clear()
            characters += len(text)
            if characters > MAX_WRITING_CHARS:
                raise ValueError(
                    "That document holds more writing than one import can carry")
            element.clear()
            # Detach the finished paragraph so the tree never grows. Anything
            # still open keeps its own children, so no text is lost.
            if body is not None:
                body.clear()
    try:
        parser.close()
    except ET.ParseError as exc:
        raise ValueError("DOCX document XML is not readable") from exc


def _docx_to_markdown(raw: bytes, titles: Optional[list] = None) -> str:
    """The document as markdown. ``titles`` collects the text of its
    paragraphs in Word's Title style, the book's own title page."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _validate_docx(archive)
            notes = _docx_note_texts(archive)
            with archive.open("word/document.xml") as stream:
                lines = [line for line in _docx_paragraph_lines(
                             stream, notes, titles, _DocxLists(archive), _docx_links(archive),
                             _DocxQuotes(archive))
                         if line.strip()]
    except zipfile.BadZipFile as exc:
        raise ValueError("That DOCX file is damaged or incomplete") from exc
    text = "".join(("" if not index else "\n" if isinstance(line, _ListLine) and isinstance(lines[index - 1], _ListLine)
                    and _same_list(lines[index - 1], line) else "\n\n") + line for index, line in enumerate(lines))
    return text.strip() + "\n"


#: RTF groups holding machinery rather than writing. Anything marked `\*`
#: joins them: that is RTF's own way of saying "skip this if you do not
#: understand it", and a reader that ignores it reads a stylesheet aloud.
_RTF_MACHINERY = frozenset({
    "fonttbl", "colortbl", "stylesheet", "info", "listtable", "filetbl",
    "listoverridetable", "revtbl", "rsidtbl", "pgdsctbl", "generator",
    "themedata", "colorschememapping", "latentstyles", "datastore",
    "xmlnstbl", "fldinst", "pict", "objdata", "header", "headerl", "headerr",
    "headerf", "footer", "footerl", "footerr", "footerf", "xe", "tc", "bkmkstart",
})
_RTF_CONTROL = re.compile(r"\\([a-zA-Z]+)(-?\d+)?[ ]?")


def _rtf_to_markdown(raw: bytes) -> str:
    """RTF as markdown, keeping the writing and leaving the machinery behind.

    Scrivener's own export is RTF, so this is the door a lot of manuscripts
    come through. It used to strip every control word with one regular
    expression and then delete the braces, which had two consequences. The
    font table, the colour table and the document properties arrived as prose
    at the top of the book -- `Garamond;Helvetica;;;H. Author` -- and every
    italic in it was thrown away along with the markup that carried it.

    Formatting in RTF is a stack: a group inherits its parent's state and
    hands it back when it closes. That is small enough to read properly, and
    reading it properly is the only way to tell a brace holding a chapter
    from a brace holding a colour -- or a footnote from a font.

    Two things ride on that stack besides emphasis. `\\deleted` marks text a
    tracked change has taken out, which was arriving in the manuscript as
    though the author had never cut it. And a footnote is a group of its own,
    which the blanket `\\*` rule threw away entire; it is captured instead and
    written out as a markdown footnote beside the paragraph that raised it.
    """
    source = raw.decode("latin-1", errors="replace")
    pieces: list[tuple[str, str]] = []
    buffer: list[str] = []
    notes = _new_notes()
    note_buffer: list[tuple[str, str]] = []
    bold = italic = deleted = False
    skip_from: int | None = None
    note_from: int | None = None
    stack: list[tuple[bool, bool, bool, int | None, int | None]] = []
    depth = 0
    note_count = 0
    skip_characters = 0          # unicode fallbacks still to swallow
    unicode_skip = 1
    index = 0
    length = len(source)

    def flush() -> None:
        if buffer:
            if note_from is not None:
                note_buffer.append((_markers(bold, italic), _utf16_pairs("".join(buffer))))
            elif skip_from is None and not deleted:
                pieces.append((_markers(bold, italic), _utf16_pairs("".join(buffer))))
            buffer.clear()

    def take(character: str) -> None:
        nonlocal skip_characters
        if skip_characters > 0:
            skip_characters -= 1
            return
        buffer.append(character)

    while index < length:
        character = source[index]
        if character == "{":
            flush()
            stack.append((bold, italic, deleted, skip_from, note_from))
            depth += 1
            index += 1
        elif character == "}":
            flush()
            closing_note = note_from is not None and note_from == depth
            if stack:
                bold, italic, deleted, skip_from, note_from = stack.pop()
            depth -= 1
            index += 1
            if closing_note:
                text = re.sub(r"\s+", " ", _emphasised(note_buffer)).strip()
                note_buffer.clear()
                if text:
                    key = ("footnote", str(note_count))
                    notes["texts"][key] = text
                    marker = _note_marker(notes, *key)
                    if marker:
                        pieces.append(("", marker))
        elif character == "\\":
            following = source[index + 1: index + 2]
            if following == "*":
                skip_from = depth
                index += 2
                continue
            if following == "'":
                byte = source[index + 2: index + 4]
                index += 4
                try:
                    take(bytes.fromhex(byte).decode("cp1252", errors="replace"))
                except ValueError:
                    pass
                continue
            if following in {"\\", "{", "}"}:
                take(following)
                index += 2
                continue
            match = _RTF_CONTROL.match(source, index)
            if not match:
                index += 2 if following else 1
                continue
            word, number = match.group(1), match.group(2)
            index = match.end()
            if word == "footnote":
                # Captured, not skipped: the note is writing.
                note_count += 1
                note_from = depth
                skip_from = None
                note_buffer.clear()
            elif word in _RTF_MACHINERY:
                skip_from = depth
            elif word == "deleted":
                flush()
                deleted = number not in {"0"}
            elif word in {"par", "sect", "page"}:
                # A paragraph break, not a line break. Joining paragraphs with
                # one newline ran a whole chapter together as a single block
                # of markdown the moment anything rendered it.
                take("\n\n")
            elif word == "line":
                take(BREAK)
            elif word == "tab":
                take("\t")
            elif word in {"i", "b"}:
                flush()
                on = number not in {"0"}
                if word == "i":
                    italic = on
                else:
                    bold = on
            elif word == "plain":
                flush()
                bold = italic = False
            elif word == "uc":
                unicode_skip = max(0, int(number or 1))
            elif word == "u":
                # A signed 16-bit UTF-16 unit: a character outside the basic
                # plane (an emoji) comes as two, a surrogate pair, joined in
                # flush(); the fallback after each is swallowed.
                value = int(number or 0) % 65536
                take(chr(value))
                skip_characters = unicode_skip
        else:
            if character not in "\r\n":
                take(character)
            index += 1
    flush()
    text = "\n\n".join(_not_a_list(_hard_breaks(part)) for part in _emphasised(pieces).split("\n\n"))
    # A note's definition follows the paragraph that raised it, so it stays in
    # that chapter when the book is split.
    if notes["pending"]:
        lines = []
        pending = list(notes["pending"])
        for paragraph in text.split("\n\n"):
            lines.append(paragraph)
            for _ in range(paragraph.count("[^")):
                if pending:
                    lines.append(pending.pop(0))
        lines.extend(pending)
        text = "\n\n".join(lines)
    text = _utf16_pairs(re.sub(r"\n{3,}", "\n\n", text).strip())
    return text + "\n"


def _utf16_pairs(text: str) -> str:
    """Surrogate pairs joined into the characters they spell; a surrogate
    with no partner is U+FFFD, since it cannot be written as UTF-8."""
    if not any("\ud800" <= character <= "\udfff" for character in text):
        return text
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _opml_to_markdown(raw: bytes) -> str:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("OPML outline is not readable") from exc
    lines = []

    def visit(node: ET.Element, depth: int = 1) -> None:
        title = node.get("text") or node.get("title") or "Untitled"
        lines.append("#" * min(depth, 6) + " " + title)
        note = node.get("_note") or node.get("note")
        if note:
            lines.extend(("", note.strip(), ""))
        for child in node.findall("outline"):
            visit(child, depth + 1)

    body = root.find("body")
    if body is not None:
        for outline in body.findall("outline"):
            visit(outline)
    if not lines:
        raise ValueError("OPML outline has no writing to import")
    return "\n".join(lines).strip() + "\n"


_PDF_CONTROL_RE = re.compile(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _furniture_key(line: str) -> str:
    """A header or footer with its page number and glyph noise removed.

    ``Dracula 7``, ``7Free eBooks at Planet eBook.com`` and ``Free eBooks at
    Planet eBook.com`` must all count as the same repeated line.
    """
    return re.sub(r"\s+", " ", re.sub(r"[\d\W_]+", " ", str(line or "").casefold())).strip()


def _pdf_boundary_line(lines: list[str], *, first: bool) -> str:
    values = [line.strip() for line in lines if line.strip()]
    if not values:
        return ""
    value = values[0] if first else values[-1]
    return value if len(value) <= 120 else ""


def _pdf_outline_pages(reader: Any) -> dict[int, str]:
    """Use top-level bookmarks as chapter titles when a PDF supplies them."""
    try:
        outline = reader.outline
    except Exception:
        return {}
    rows: list[tuple[int, str]] = []
    for item in outline if isinstance(outline, list) else []:
        if isinstance(item, list):  # Nested scene and subsection bookmarks.
            continue
        title = re.sub(r"\s+", " ", str(getattr(item, "title", ""))).strip()
        if (not title or len(title) > 120
                or title.casefold() in {"contents", "table of contents"}):
            continue
        try:
            page_number = int(reader.get_destination_page_number(item))
        except Exception:
            continue
        if page_number >= 0:
            rows.append((page_number, title))
    if len(rows) < 2:
        return {}
    return dict(rows)


def _pdf_to_markdown(raw: bytes) -> str:
    """Extract a text PDF without pretending that image-only pages are prose."""
    if PdfReader is None:
        raise ValueError(
            "PDF import is unavailable in this build. Reinstall CartoVox "
            "or install its pypdf dependency.")
    try:
        reader = PdfReader(io.BytesIO(raw), strict=False)
    except Exception as exc:
        raise ValueError("PDF file is not readable") from exc
    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception as exc:
            raise ValueError("Password-protected PDF files cannot be imported") from exc
        if not unlocked:
            raise ValueError("Password-protected PDF files cannot be imported")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise ValueError(f"PDF has more than {MAX_PDF_PAGES:,} pages")
    outline_pages = _pdf_outline_pages(reader)

    pages: list[list[str]] = []
    extracted_chars = 0
    for page_number, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            raise ValueError(f"PDF page {page_number} could not be read") from exc
        text = _PDF_CONTROL_RE.sub("", text.replace("\x00", "")).replace("\r\n", "\n").replace("\r", "\n")
        extracted_chars += len(text)
        if extracted_chars > MAX_PDF_TEXT_CHARS:
            raise ValueError("PDF expands to more than 32 MB of text")
        pages.append(text.splitlines())
    if not any(line.strip() for page in pages for line in page):
        raise ValueError(
            "This PDF has no selectable text. CartoVox cannot import scanned "
            "pages until the file has been OCRed.")

    # Page furniture is useful in the source PDF and poisonous in a chapter.
    # Remove only a short first/last line repeated on most pages, plus isolated
    # page numbers at those boundaries. Body text is otherwise left intact.
    threshold = max(3, (len(pages) * 3 + 4) // 5)
    first_counts = Counter(_furniture_key(_pdf_boundary_line(page, first=True))
                           for page in pages)
    last_counts = Counter(_furniture_key(_pdf_boundary_line(page, first=False))
                          for page in pages)
    repeated_first = {line for line, count in first_counts.items()
                      if line and count >= threshold}
    repeated_last = {line for line, count in last_counts.items()
                     if line and count >= threshold}
    # Facing pages often swap header and footer, and extraction can drop a
    # running title anywhere in the page's text. A short line that repeats
    # at either edge on a third of the pages is furniture wherever it sits.
    edge_counts = Counter()
    for page in pages:
        keys = {_furniture_key(_pdf_boundary_line(page, first=True)),
                _furniture_key(_pdf_boundary_line(page, first=False))}
        edge_counts.update(key for key in keys if key)
    furniture = {line for line, count in edge_counts.items()
                 if len(pages) >= 8 and count >= max(3, len(pages) // 3)}
    cleaned_pages: list[str] = []
    for lines in pages:
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        for _ in range(2):
            if lines and (_furniture_key(_pdf_boundary_line(lines, first=True)) in repeated_first
                          or re.fullmatch(r"(?:page\s+)?\d+", lines[0].strip(), re.IGNORECASE)):
                lines.pop(0)
        for _ in range(2):
            if lines and (_furniture_key(_pdf_boundary_line(lines, first=False)) in repeated_last
                          or re.fullmatch(r"(?:page\s+)?\d+", lines[-1].strip(), re.IGNORECASE)):
                lines.pop()
        if furniture:
            lines = [line for line in lines
                     if not (len(line.strip()) <= 60 and _furniture_key(line) in furniture)]
        cleaned_pages.append("\n".join(lines).strip())
    for page_number, title in outline_pages.items():
        if page_number >= len(cleaned_pages):
            continue
        text = cleaned_pages[page_number]
        lines = text.splitlines()
        first = next((index for index, line in enumerate(lines) if line.strip()), None)
        if first is not None:
            visible = re.sub(r"^#{1,6}\s+", "", lines[first].strip()).strip()
            if _chapter_title(visible):
                continue
            if visible.casefold() == title.casefold():
                lines[first] = f"# {title}"
                cleaned_pages[page_number] = "\n".join(lines)
                continue
        cleaned_pages[page_number] = f"# {title}\n\n{text}".strip()
    return _reflow_pdf_pages(cleaned_pages)


_TERMINAL_RE = re.compile(r"[.!?…:;]['’”\")\]]*$|['’”\"]$")
# "D.", "Ph.D.", "Co." end a title line without ending a sentence.
_ABBREVIATION_RE = re.compile(r"(?:\b[A-Z]|\b(?i:Co|Ltd|Inc|St|Mr|Mrs|Dr|Hon|Messrs|Etc|Ph\.D))\.$")
_SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "s"}
# A title line ending in one of these has not finished; a line opening
# with one of these carries on the title before it.
_JOINING_STARTS = {"and", "to", "of", "from", "in", "at", "by", "with", "on", "for", "or"}
_JOINING_ENDS = _JOINING_STARTS | {"a", "an", "the"}


def _ends_sentence(text: str) -> bool:
    return bool(_TERMINAL_RE.search(text)) and not _ABBREVIATION_RE.search(text)


def _caps(text: str) -> bool:
    """Set in capitals, allowing for a parenthetical such as ``(by hand)``."""
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and sum(ch.isupper() for ch in letters) >= 0.75 * len(letters)


def _looks_like_heading(line: str, typical: float) -> bool:
    """A short line of capitalised words without a sentence's ending."""
    text = line.strip()
    if not text or len(text) > max(60, typical * 0.6) or _ends_sentence(text) or text.startswith("#"):
        return False
    words = text.rstrip(" -").split()
    if _caps(text):
        return len(words) <= 8
    if len(words) > 6 or any(ch.isdigit() for ch in text):
        return False
    # A lone capitalised word is a signature or a name, not a title.
    if len(words) < 2 and typical <= 200:
        return False
    for word in words:
        core = word.strip("’'\"()")
        if not core or (core.lower() in _SMALL_WORDS and word is not words[0]):
            continue
        if not core[0].isupper():
            return False
    return True


def _title_word(word: str) -> str:
    letters = re.sub(r"[^A-Za-z]", "", word)
    if not letters.isupper():
        return word
    if any(ch.isdigit() for ch in word):
        return re.sub(r"(?<=\d)(ST|ND|RD|TH)\b", lambda m: m.group(1).lower(), word)
    # MD, MRC, SLK: a short run of capitals with no vowel and no full stop
    # is an initialism; ST., DR., BY are words.
    if len(letters) <= 4 and "." not in word and not re.search(r"[AEIOUY]", letters):
        return word
    return word.title()


def _heading_text(line: str) -> str:
    text = line.strip()
    if _caps(text):
        text = " ".join(_title_word(word) for word in text.split())
        text = re.sub(r"(?<=[A-Za-z])([’'])S\b", lambda m: m.group(1) + "s", text)
    return text


def _unfinished(previous: str) -> bool:
    """A title line that plainly continues: a dangling hyphen, ampersand,
    comma, abbreviation or joining word."""
    if re.search(r"[-&,]$", previous) or _ABBREVIATION_RE.search(previous):
        return True
    last = previous.split()[-1].strip("’'\"()").lower() if previous.split() else ""
    return last in _JOINING_ENDS


def _heading_continues(previous: str, previous_width: int, line: str, typical: float) -> bool:
    """Does this printed line finish the title on the line before it?

    A wrapped title continues mid-word after a hyphen, after a dangling
    ampersand, comma, abbreviation or joining word, or with a joining
    word of its own; otherwise a few more words may follow a line that
    ran most of the way across the page. The last line of a title set in
    capitals may end with a full stop.
    """
    if not previous.startswith("## ") or _ends_sentence(previous):
        return False
    words = line.split()
    if not words:
        return False
    if _unfinished(previous) or words[0].strip("’'\"(").lower() in _JOINING_STARTS:
        limit = 10
    elif previous_width >= 0.55 * typical:
        limit = 6
    else:
        return False
    if len(words) > limit:
        return False
    candidate = line.rstrip(".") if _caps(line) else line
    return _looks_like_heading(candidate, 999)


def _signature(line: str, following: str) -> bool:
    """``John Seward`` on its own line before a title set in capitals, or at
    the very end, is a sign-off rather than a title."""
    if _caps(line) or len(line.split()) > 3:
        return False
    return not following or (_caps(following) and _looks_like_heading(following, 999))


def _reflow_pdf_pages(cleaned_pages: list[str]) -> str:
    """Lines that were wrapped by the page become paragraphs again.

    A text PDF gives one line per printed line. In justified prose every
    line of a paragraph but the last runs to the same width, so a line that
    is noticeably shorter than the page's typical line and ends with a
    sentence's punctuation ends the paragraph. A line ending in a hyphen
    continues the word on the next line; a lone capital is a drop cap; a
    short line of capitalised words is a heading. Very short documents (a
    few lines a page) are left as they came.
    """
    lines: list[str] = []
    for page in cleaned_pages:
        if not page:
            continue
        lines.extend(page.splitlines())
        lines.append("")
    body = [len(line.strip()) for line in lines if line.strip() and not _chapter_title(line) and not line.startswith("#")]
    if len(body) < 20:
        return "\n\n".join(page for page in cleaned_pages if page).strip() + "\n"
    ordered = sorted(body)
    typical = float(ordered[int(len(ordered) * 0.75)])
    paragraphs: list[str] = []
    current: list[str] = []
    drop_cap = ""
    heading_width = 0

    def flush() -> None:
        if current:
            paragraphs.append(" ".join(current).strip())
            current.clear()

    stripped = [raw.strip() for raw in lines]
    for index, line in enumerate(stripped):
        if not line:
            # A blank line inside a page is a real break; a page end is not.
            continue
        following = next((item for item in stripped[index + 1:index + 3] if item), "")
        if _chapter_title(line) or line.startswith("#"):
            flush()
            drop_cap = ""
            paragraphs.append(line)
            continue
        if re.fullmatch(r"[A-Z]", line) and not current:
            drop_cap = line
            continue
        if drop_cap:
            line = drop_cap + line
            drop_cap = ""
            if _looks_like_heading(line, typical) and not current:
                paragraphs.append("## " + _heading_text(line))
                heading_width = len(line)
                continue
        elif not current and paragraphs and _heading_continues(paragraphs[-1], heading_width, line, typical):
            # A title that wrapped onto another printed line, perhaps mid-word.
            previous = paragraphs[-1]
            tail = _heading_text(line).rstrip(".")
            if re.search(r"\s?-$", previous):
                # PORTMAN- / TEAU mends to Portmanteau; MRC- / SLK stays an initialism.
                head = tail if tail[:2].isupper() else tail[:1].lower() + tail[1:]
                paragraphs[-1] = re.sub(r"\s?-$", "", previous) + head
            else:
                paragraphs[-1] = previous + " " + tail
            heading_width = len(line)
            continue
        elif _looks_like_heading(line, typical) and not _signature(line, following) \
                and (not current or (_caps(line) and len(line.split()) >= 2)):
            # A title starts here. Prose is never set in capitals, so a
            # title in capitals ends the paragraph before it even when
            # that paragraph's last line ran the full measure.
            flush()
            paragraphs.append("## " + _heading_text(line))
            heading_width = len(line)
            continue
        if current and re.search(r"\s?-$", current[-1]):
            previous = current[-1]
            if line[:1].islower():
                current[-1] = re.sub(r"\s?-$", "", previous) + line
            else:
                current[-1] = previous.rstrip()[:-1].rstrip() + "-" + line
            piece = current[-1]
        else:
            current.append(line)
            piece = line
        # Justified lines differ by a few characters; a last line falls
        # clearly short of the measure.
        short = len(line) <= typical - 6
        if short and _TERMINAL_RE.search(piece):
            flush()
    flush()
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph).strip() + "\n"


#: A drop cap arrives from a word processor as its own paragraph: the letter
#: is one block and the rest of the word is the next one.
_DROP_CAP_RE = re.compile(r"[*_]{0,3}([A-Za-z])[*_]{0,3}")


def _join_drop_caps(markdown: str) -> str:
    """Put the first letter back on the word it was lifted out of.

    Word sets a drop cap in its own frame, and every converter turns that
    into a paragraph holding one letter. Imported, the chapter opened with a
    lonely "N" and then "azar beat at his chest" — which breaks the sentence,
    the word count and every search for the character's name. A single letter
    followed by a paragraph that starts lower-case is that letter, so it goes
    back where it came from; its decorative emphasis does not follow it.
    """
    lines = str(markdown or "").split("\n")
    # A novel that numbers its chapters in roman also has a chapter called
    # "I", above prose that starts lower-case. Whatever the chapter reader
    # calls a boundary is a boundary, not a letter that fell off a word.
    protected = {index for index, _title in
                 _ordinal_markers(lines) + _heading_markers(lines) + _label_markers(lines)}
    joined: list[str] = []
    index = 0
    while index < len(lines):
        match = None if index in protected else _DROP_CAP_RE.fullmatch(lines[index].strip())
        if match:
            ahead = index + 1
            while ahead < len(lines) and not lines[ahead].strip():
                ahead += 1
            follower = lines[ahead].lstrip() if ahead < len(lines) else ""
            # What follows a drop cap is the rest of an opening paragraph,
            # never a fragment; the length is what keeps a stray "I" above a
            # two-word line from swallowing it.
            if follower[:1].islower() and len(follower) >= 24:
                joined.append(match.group(1) + follower)
                index = ahead + 1
                continue
        joined.append(lines[index])
        index += 1
    return "\n".join(joined)


def _chapter_title(line: str) -> str | None:
    value = re.sub(r"^#{1,6}\s+", "", str(line or "").strip())
    value = re.sub(r"\s+#+\s*$", "", value).strip()
    # PDF extraction can space out a number's digits: "Chapter 1 3".
    value = re.sub(r"^((?:chapter|part|book)\s+)(\d(?:\s\d)+)$",
                   lambda m: m.group(1) + m.group(2).replace(" ", ""), value, flags=re.IGNORECASE)
    if not value or len(value) > 120 or re.search(r"\.{3,}\s*\d+\s*$", value):
        return None
    # A contents line such as "Chapter One 17" is an index entry, not a
    # second copy of the chapter. A bare "Chapter 17" still remains valid.
    chapter_tail = re.fullmatch(r"(?:chapter|part|book)\s+\S+(.*)", value,
                                re.IGNORECASE)
    if (chapter_tail and chapter_tail.group(1).strip()
            and re.search(r"\s\d+\s*$", value)
            and not re.search(r"[:–—-]", chapter_tail.group(1))):
        return None
    match = _CHAPTER_RE.fullmatch(value)
    if not match:
        return None
    title = re.sub(r"\s+", " ", match.group("title")).strip()
    numbered = re.fullmatch(r"(chapter|part|book)\s+([^\s:–—-]+)(.*)", title,
                            re.IGNORECASE)
    if numbered:
        word = numbered.group(1).title()
        number = numbered.group(2)
        if re.fullmatch(r"[ivxlcdm]+", number, re.IGNORECASE):
            number = number.upper()
        elif number.isalpha():
            number = number.title()
        title = f"{word} {number}{numbered.group(3)}"
    if title.isupper():
        title = title.title()
        title = re.sub(r"\b[ivxlcdm]+\b", lambda row: row.group(0).upper(),
                       title, flags=re.IGNORECASE)
    return title


#: Words a chapter number can be spelled as. Novels number chapters up into
#: the forties and occasionally past a hundred; beyond that they use figures.
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}

#: A chapter is thousands of words; a page number is a page apart. An ordinal
#: run only counts as a chapter scheme when its markers are at least this far
#: apart, which is what keeps a PDF's page numbers, a numbered list and verse
#: numbering from each cutting a book into hundreds of pieces.
MIN_ORDINAL_MARKERS = 3
MIN_ORDINAL_GAP_WORDS = 200

#: Markers packed this close together, near the top of a document, and
#: repeated later on, are a table of contents rather than the chapters.
CONTENTS_GAP_LINES = 4
CONTENTS_HEAD_SHARE = 0.15


def _roman_value(text: str) -> int | None:
    if not text or not re.fullmatch(r"[ivxlcdm]+", text, re.IGNORECASE):
        return None
    values = [_ROMAN_VALUES[character] for character in text.lower()]
    total = 0
    for position, value in enumerate(values):
        total += -value if any(later > value for later in values[position + 1:]) else value
    return total or None


def _ordinal_value(text: str) -> int | None:
    """The chapter number a bare heading carries: 7, VII, Seven, or "7.".

    Bare is the point. Novels number chapters with nothing but the number far
    more often than they write the word "Chapter", and a line reading `12` was
    invisible to a detector that only looked for the word.
    """
    value = re.sub(r"^#{1,6}\s+", "", str(text or "").strip())
    value = value.strip(" \t.·—–-*#").strip()
    if not value or len(value) > 24:
        return None
    if value.isdigit():
        number = int(value)
        return number if 0 < number <= 999 else None
    roman = _roman_value(value)
    if roman is not None:
        return roman if roman <= 999 else None
    words = re.split(r"[\s-]+", value.lower())
    if not words or len(words) > 2 or any(word not in _NUMBER_WORDS for word in words):
        return None
    total = sum(_NUMBER_WORDS[word] for word in words)
    if len(words) == 2 and (_NUMBER_WORDS[words[0]] < 20
                            or _NUMBER_WORDS[words[0]] % 10):
        return None                      # "one two" is not a number
    return total or None


def _heading_markers(lines: Sequence[str]) -> list[tuple[int, str]]:
    """Boundaries the document itself declares, at its own chapter level.

    A Word manuscript styled with Heading 1, a Scrivener export, an outline —
    all of them arrive here as markdown headings, and an author who has told
    their word processor where the chapters are has already answered the
    question this module otherwise has to guess at. The shallowest level with
    more than one heading is that answer: a deeper level is scenes inside
    chapters, and a lone heading is the title page.
    """
    by_level: dict[int, list[tuple[int, str]]] = {}
    for index, line in enumerate(lines):
        match = re.fullmatch(r"(#{1,6})\s+(.+?)\s*#*", line.strip())
        if not match:
            continue
        title = match.group(2).strip()
        if title and len(title) <= 120:
            by_level.setdefault(len(match.group(1)), []).append((index, title))
    for level in sorted(by_level):
        if len(by_level[level]) >= 2:
            return by_level[level]
    return []


def _ordinal_markers(lines: Sequence[str]) -> list[tuple[int, str]]:
    """The longest ascending run of bare chapter numbers, if it is a scheme.

    One line reading `4` proves nothing. Twenty of them, ascending, thousands
    of words apart, is how most novels mark their chapters — and telling the
    two apart is the whole job, because the same test run loosely turns every
    page number in a PDF into a chapter.
    """
    candidates = [(index, value, line.strip())
                  for index, line in enumerate(lines)
                  for value in [_ordinal_value(line)] if value is not None]
    best: list[tuple[int, int, str]] = []
    run: list[tuple[int, int, str]] = []
    for candidate in candidates:
        if run and candidate[1] != run[-1][1] + 1:
            run = []
        run.append(candidate)
        if len(run) > len(best):
            best = list(run)
    if len(best) < MIN_ORDINAL_MARKERS or best[0][1] > 2:
        return []
    # Far enough apart to be chapters rather than pages or list items.
    gaps = [sum(len(lines[row].split())
                for row in range(best[position][0], best[position + 1][0]))
            for position in range(len(best) - 1)]
    if not gaps or sorted(gaps)[len(gaps) // 2] < MIN_ORDINAL_GAP_WORDS:
        return []
    return [(index, text) for index, _value, text in best]


def _label_parts(line: str) -> tuple[str, int] | None:
    """A heading of the form `Nazar I` split into its name and its number."""
    text = re.sub(r"^#{1,6}\s+", "", str(line or "").strip()).strip("*_ ")
    if not text or len(text) > 48 or _TERMINAL_RE.search(text):
        return None
    words = text.split()
    if not 2 <= len(words) <= 5:
        return None
    ordinal = _ordinal_value(words[-1])
    if ordinal is None:
        return None
    stem = " ".join(words[:-1])
    # A name, not a sentence: every word starts a word, none of them is a
    # lower-case connective dragged in from prose.
    if not all(word[:1].isupper() for word in stem.split()):
        return None
    return stem.casefold(), ordinal


def _rising_length(numbers: Sequence[int]) -> int:
    """Length of the longest rising run that can be read out of `numbers`.

    Not a run of neighbours: the longest increasing subsequence, so one line
    out of order costs one line rather than the whole sequence after it.
    """
    tails: list[int] = []
    for number in numbers:
        position = bisect.bisect_left(tails, number)
        if position == len(tails):
            tails.append(number)
        else:
            tails[position] = number
    return len(tails)


def _label_markers(lines: Sequence[str]) -> list[tuple[int, str]]:
    """Chapters titled for their point of view: `Nazar I`, `Cherri I`.

    Modern fantasy names chapters after whoever is telling them and numbers
    each viewpoint separately. Nothing that looks for the word "chapter" or
    for a bare numeral reaches those, so a manuscript written that way came
    back as one section per named piece of front matter with the entire book
    sitting between them.

    The words can be anything, so the shape is what identifies them: short
    lines, no sentence ending, a number at the end, and a name that comes
    round again -- a name used once is a line of dialogue, a name used eight
    times with a rising number is a viewpoint.
    """
    candidates = [(index, *parts) for index, line in enumerate(lines)
                  for parts in [_label_parts(line)] if parts is not None]
    if len(candidates) < MIN_ORDINAL_MARKERS:
        return []
    counts = Counter(stem for _index, stem, _ordinal in candidates)
    repeated = [row for row in candidates if counts[row[1]] >= 2]
    # A name that comes round again is the clearest signal, but a book can
    # also give every viewpoint its own name and one shared sequence -- so a
    # run whose numbers simply count up across the whole book qualifies too.
    numbers = [ordinal for _index, _stem, ordinal in candidates]
    ascending = numbers == sorted(numbers) and len(set(numbers)) == len(numbers)
    kept = repeated if len(repeated) >= MIN_ORDINAL_MARKERS else (
        candidates if ascending else [])
    if len(kept) < MIN_ORDINAL_MARKERS:
        return []
    # Each viewpoint counts up, and that rising count is what tells a scheme
    # from a coincidence of short lines. A count is allowed to stumble,
    # though: a book whose siege chapters restart at `Day II` after `Day
    # XLIX` is still a book numbering its days, and the old all-or-nothing
    # test threw away seventy-five real boundaries over that one line. So a
    # name qualifies when most of its numbers rise, and then every line it
    # marks is a boundary; a name whose numbers wander keeps none.
    scheme: list[tuple[int, str, int]] = []
    for stem in {row[1] for row in kept}:
        rows = [row for row in kept if row[1] == stem]
        numbers = [ordinal for _index, _name, ordinal in rows]
        if _rising_length(numbers) * 3 >= len(numbers) * 2:
            scheme.extend(rows)
    kept = sorted(scheme)
    if len(kept) < MIN_ORDINAL_MARKERS:
        return []
    gaps = [sum(len(lines[row].split())
                for row in range(kept[position][0], kept[position + 1][0]))
            for position in range(len(kept) - 1)]
    if not gaps or sorted(gaps)[len(gaps) // 2] < MIN_ORDINAL_GAP_WORDS:
        return []
    return [(index, re.sub(r"^#{1,6}\s+", "", lines[index].strip()).strip("*_ "))
            for index, _stem, _ordinal in kept]


def _merge_adjacent(markers: list[tuple[int, str, bool]],
                    lines: Sequence[str]) -> list[tuple[int, str]]:
    """Two headings with nothing between them are one chapter, not two.

    Books announce a chapter on more than one line all the time: a number, a
    blank, then the chapter's name. So do PDFs, which is where this surfaced
    -- `Chapter 1` followed by `Jonathan Harker's Journal` was read as two
    boundaries and produced a chapter with no text in it at all.

    Where a pair collides, the one that names itself a chapter wins over a
    plain heading. That rule settles both ways the collision happens: a
    running title after a chapter number keeps the number, and a book's title
    styled as a heading above its prologue keeps the prologue.
    """
    merged: list[tuple[int, str, bool]] = []
    for index, title, is_named in markers:
        if merged and not any(lines[row].strip()
                              for row in range(merged[-1][0] + 1, index)):
            if is_named and not merged[-1][2]:
                merged[-1] = (merged[-1][0], title, True)
            continue
        merged.append((index, title, is_named))
    return [(index, title) for index, title, _named in merged]


def _drop_contents_block(markers: list[tuple[int, str]],
                         line_count: int) -> list[tuple[int, str]]:
    """Remove a table of contents without losing a repeated chapter title.

    Preferring the last occurrence of every title -- which is what this used
    to do -- silently deleted real boundaries from any book whose chapters
    share names, and books do: "Mara", "Mara", "Mara" is an ordinary scheme.
    A contents page is recognisable by its shape instead: several entries a
    line or two apart, near the front, every one of them said again later.
    """
    if len(markers) < 4:
        return markers
    head = max(1, int(line_count * CONTENTS_HEAD_SHARE))
    block: list[tuple[int, str]] = []
    for index, title in markers:
        if index >= head:
            break
        if block and index - block[-1][0] > CONTENTS_GAP_LINES:
            block = []
        block.append((index, title))
    if len(block) < 2:
        return markers
    later = {title.casefold() for index, title in markers
             if index > block[-1][0]}
    if not all(title.casefold() in later for _index, title in block):
        return markers
    return [row for row in markers if row not in block]


def split_writing_chapters(markdown: str, default_title: str) -> list[dict[str, str]]:
    """Return ordered manuscript chapters from however this book marks them.

    Three schemes are read, and the answer is their union rather than the
    first one that matched. That is the whole correction here. A novel with a
    prologue, thirty chapters numbered `1`..`30`, and an epilogue used to come
    back as three sections, because the named-section pattern matched two
    lines, `markers` was therefore not empty, and the branch that would have
    found the other thirty was an `else`. An eighty-five-thousand-word
    prologue is the shape that bug makes.
    """
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    lines = text.splitlines()

    named = [(index, title, True) for index, line in enumerate(lines)
             for title in [_chapter_title(line)] if title]
    found = {index for index, _title, _named in named}
    for index, title in (_heading_markers(lines) + _ordinal_markers(lines)
                         + _label_markers(lines)):
        if index not in found:
            found.add(index)
            named.append((index, title, False))
    markers = _merge_adjacent(sorted(named), lines)
    markers = _drop_contents_block(markers, len(lines))

    if not markers:
        return [{"title": _safe_stem(default_title), "markdown": text + "\n"}]
    if len(markers) > MAX_IMPORTED_CHAPTERS:
        raise ValueError(f"Writing file contains more than {MAX_IMPORTED_CHAPTERS} chapters")

    sections: list[dict[str, str]] = []
    preamble = "\n".join(lines[:markers[0][0]]).strip()
    if preamble:
        sections.append({"title": "Front matter", "markdown": preamble + "\n"})
    for marker_index, (line_index, title) in enumerate(markers):
        next_index = markers[marker_index + 1][0] if marker_index + 1 < len(markers) else len(lines)
        body_start = line_index + 1
        body = "\n".join(lines[body_start:next_index]).strip()
        sections.append({"title": title, "markdown": body + ("\n" if body else "")})
    return sections


def _decode_writing(raw: bytes, extension: str) -> str:
    if extension == ".docx":
        return _docx_to_markdown(raw)
    if extension == ".rtf":
        return _rtf_to_markdown(raw)
    if extension == ".opml":
        return _opml_to_markdown(raw)
    if extension == ".pdf":
        return _pdf_to_markdown(raw)
    return raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")


def _without_scene_markers(markdown: str) -> str:
    from .manuscript.scenes import SCENE_MARKER_RE

    return SCENE_MARKER_RE.sub("* * *", markdown).strip()


def section_words(markdown: str) -> int:
    """Words in a chapter, not counting its scene markers."""
    from .manuscript.scenes import SCENE_MARKER_RE

    return len(SCENE_MARKER_RE.sub("", markdown).split())


def scrivener_sections(files: Mapping[str, bytes]) -> list[dict[str, Any]]:
    """A Scrivener project's Draft as manuscript chapters (see scrivener_project)."""
    from .manuscript.scenes import scene_marker

    sections = scrivener_project.read_project(
        files,
        rtf_to_markdown=lambda raw: _join_drop_caps(_portable_markdown(_rtf_to_markdown(raw))),
        scene_marker=scene_marker)
    if len(sections) > MAX_IMPORTED_CHAPTERS:
        raise ValueError(f"Writing file contains more than {MAX_IMPORTED_CHAPTERS} chapters")
    return sections


def scrivener_folder_upload(rows: Any) -> tuple[bytes, str]:
    """A project picked as a folder: its files zipped as one original.

    Returns the zip and a ``<Project>.scriv.zip`` name for it, so the rest of
    the import treats it exactly as a zipped project.
    """
    files, folder = scrivener_project.files_from_list(rows, decode_data_url)
    if not folder.lower().endswith(".scriv"):
        folder = f"{folder}.scriv"
    return scrivener_project.zip_files(files, folder), f"{folder}.zip"


def _docx_core_title(raw: bytes) -> str:
    """The Title in a .docx file's properties (File > Info), if one was set."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if "docProps/core.xml" not in archive.namelist():
                return ""
            info = archive.getinfo("docProps/core.xml")
            if info.file_size > 1 << 20:
                return ""
            root = ET.fromstring(archive.read("docProps/core.xml"))
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError):
        return ""
    node = root.find("{http://purl.org/dc/elements/1.1/}title")
    text = re.sub(r"\s+", " ", (node.text or "") if node is not None else "").strip()
    # Word's "Microsoft Word - name.docx" is the file name, not a title.
    if re.match(r"(?i)^microsoft word\s*-", text) or re.search(r"(?i)\.docx?$", text):
        return ""
    return text[:200]


def _book_title_line(markdown: str, styled: Sequence[str]) -> tuple:
    """The book's title and the markdown without its title line.

    A book's title opens it as a lone top-level heading: ``# Title`` in
    Markdown, or a paragraph in Word's Title style. It named nothing before:
    the book took its file's name and the heading became a "Front matter"
    chapter of one line (QA116S turn 5). The heading must come before any
    writing, and be the only heading at its level unless Word styled it as
    the Title, so a first chapter's heading is never taken for the title."""
    lines = markdown.split("\n")
    first = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first is None:
        return "", markdown
    match = re.fullmatch(r"(#{1,6})\s+(.+?)\s*#*", lines[first].strip())
    if not match:
        return "", markdown
    level, title = len(match.group(1)), match.group(2).strip()
    same_level = sum(1 for line in lines
                     if re.fullmatch(r"#{%d}\s+.+" % level, line.strip()))
    if not (styled and title == styled[0]) and (level != 1 or same_level != 1):
        return "", markdown
    if _chapter_title(lines[first].strip()) or len(title) > 200:
        return "", markdown
    return title, "\n".join(lines[:first] + lines[first + 1:]).strip() + "\n"


def prepare_writing_file(raw: bytes, filename: str, source: str) -> dict[str, Any]:
    """Validate and decode once so storage and manuscript creation agree."""
    source = _target(source)
    if not isinstance(raw, bytes) or not raw:
        raise ValueError("Choose a writing file to import")
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValueError(
            f"Writing file is larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB")
    original_name = os.path.basename(str(filename or ""))
    extension = Path(original_name).suffix.lower()
    if extension not in TARGET_EXTENSIONS[source]:
        accepted = ", ".join(sorted(TARGET_EXTENSIONS[source]))
        raise ValueError(f"{source.title()} import accepts {accepted}")
    stem = _safe_stem(original_name)
    book_title = ""
    transfer = None
    research: list[dict[str, Any]] = []
    if extension == ".zip":
        # A Scrivener project: its binder already says where every chapter
        # begins, so nothing is guessed from headings.
        stem = _safe_stem(re.sub(r"\.scriv$", "", Path(original_name).stem, flags=re.I))
        from .manuscript.transfer import read_transfer
        transfer = read_transfer(raw)
        project = None if transfer else scrivener_project.files_from_zip(raw)
        sections = transfer['sections'] if transfer else scrivener_sections(project)
        # The project's Research folder, for the book's research shelf.
        research = [] if transfer else scrivener_project.read_research(
            project, rtf_to_markdown=lambda raw: _portable_markdown(_rtf_to_markdown(raw)))
        markdown = "\n\n".join(
            f"# {section['title']}\n\n{_without_scene_markers(section['markdown'])}"
            for section in sections).strip()
    else:
        styled: list[str] = []
        decoded = (_docx_to_markdown(raw, styled) if extension == ".docx"
                   else _decode_writing(raw, extension))
        markdown = _join_drop_caps(_portable_markdown(decoded)).strip()
        if not markdown:
            raise ValueError("The selected file does not contain readable writing")
        from .manuscript.scenes import marked_scene_breaks
        split = split_writing_chapters(markdown, stem)
        # A book's title heading names the book and is no chapter of it; a
        # single piece of writing keeps its heading as its own first line.
        if extension in (".md", ".markdown", ".txt", ".docx"):
            book_title, rest = _book_title_line(markdown, styled)
            without = split_writing_chapters(rest, stem) if book_title and rest.strip() else []
            if len(without) >= 2:
                split = without
            else:
                book_title = ""
        if extension == ".docx" and len(split) >= 2:
            book_title = _docx_core_title(raw) or book_title
        sections = [{**section, "markdown": marked_scene_breaks(section["markdown"])}
                    for section in split]
    return {
        "source": source,
        "raw": raw,
        "original_name": original_name,
        "extension": extension,
        "stem": stem,
        **({"book_title": book_title} if book_title else {}),
        "markdown": markdown,
        "sections": sections,
        **({'world_reference':transfer['world_reference']} if transfer else {}),
        **({"research": research} if extension == ".zip" and research else {}),
    }


def store_prepared_writing(world_dir: str, prepared: Mapping[str, Any], *,
                          create_author_page: bool = True) -> dict:
    """Keep the original; create an author page only for a Compendium import.

    Manuscript imports already have editable chapters. A second converted
    copy in the vault would diverge from them and duplicate writing exports.
    """
    source = _target(str(prepared.get("source") or ""))
    raw = prepared.get("raw")
    if not isinstance(raw, bytes):
        raise TypeError("Prepared writing is missing its original bytes")
    original_name = os.path.basename(str(prepared.get("original_name") or ""))
    extension = str(prepared.get("extension") or "").lower()
    stem = _safe_stem(str(prepared.get("stem") or original_name))
    markdown = str(prepared.get("markdown") or "").strip()
    sections = prepared.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValueError("The selected file does not contain readable writing")

    # Encoded before anything is written: a page that cannot be written
    # leaves neither a stray original nor an empty page behind.
    page_bytes = (markdown + "\n").encode("utf-8") if create_author_page else b""

    written: list[str] = []
    try:
        originals_dir = os.path.join(world_dir, "writing_imports", "originals")
        original_path = _unique_path(originals_dir, stem, extension)
        with open(original_path, "xb") as handle:
            written.append(original_path)
            handle.write(raw)

        relative_page = None
        if create_author_page:
            author_dir = os.path.join(world_dir, "codex", "Author imports")
            page_path = _unique_path(author_dir, stem, ".md")
            with open(page_path, "xb") as handle:
                written.append(page_path)
                handle.write(page_bytes)
            relative_page = os.path.relpath(page_path, world_dir).replace(os.sep, "/")

        manifest_path = os.path.join(world_dir, "writing_imports", "manifest.json")
        manifest = read_json(manifest_path, {})
        if not isinstance(manifest, dict):
            manifest = {}
        imports = manifest.get("imports")
        if not isinstance(imports, list):
            imports = []
        relative_original = os.path.relpath(original_path, world_dir).replace(os.sep, "/")
        entry = {
            "source": source,
            "imported_at": int(time.time()),
            "original_name": original_name,
            "original_file": relative_original,
            "codex_page": relative_page,
            "bytes": len(raw),
            "detected_chapters": len(sections),
        }
        imports.append(entry)
        atomic_write_json(manifest_path, {
            "schema_version": SCHEMA_VERSION,
            "imports": imports,
        })
    except BaseException:
        for path in written:
            try:
                os.remove(path)
            except OSError:
                pass
        raise
    return {**entry, "title": _page_title(relative_page or stem, markdown)}


def import_writing_file(world_dir: str, raw: bytes, filename: str,
                        source: str) -> dict:
    return store_prepared_writing(
        world_dir, prepare_writing_file(raw, filename, source))


def decode_data_url(value: str) -> bytes:
    header, separator, encoded = str(value or "").partition(",")
    if not separator or not header.lower().endswith(";base64"):
        raise ValueError("Writing upload must use base64 file data")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Writing upload could not be decoded") from exc
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValueError(
            f"Writing file is larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB")
    return raw
