"""Beta-reader DOCX round trip using standard-library ZIP and XML.

Exports a chapter as a clean Word (.docx) document for beta readers and
re-imports returned .docx files, translating Word tracked insertions (w:ins),
tracked deletions (w:del / w:delText), and review comments (word/comments.xml)
directly into CartoVox's inline suggestion review markers
(``<!-- atlas:ins ... -->`` / ``<!-- atlas:del ... -->``) and chapter
annotations so the author can accept, reject, or reply in Manuscript.

The reader sees prose: italics, headings and lists, never Markdown's marks.
Every character sent out knows where it stands in the chapter
(:func:`beta_paragraphs`), so what comes back is laid over the chapter as it
is: scenes, private notes, layout, footnotes, pictures and formatting stay,
and only the reader's own changes and comments are added. A change typed
without Word's tracking is found by comparison and becomes a suggestion too.
"""
from __future__ import annotations

import base64
import difflib
import html
import io
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Set, Tuple

from . import books
from .base import ManuscriptError, W_NS
from .figures import figure_label, figure_options
from .suggestions import SUGGESTION_RE, count as suggestion_count
from ..inline_text import BREAK, escape, pieces
from ..writing_interchange import LIST_ITEM_RE, docx_run, list_level

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_DOCX_BYTES = 20 * 1024 * 1024
MAX_XML_BYTES = 16 * 1024 * 1024

_W = f"{{{W_NS}}}"
_SAFE_ATTR_RE = re.compile(r'["<>\r\n]+')
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")
_ISO_STAMP_RE = re.compile(r"[^0-9TZ:.-]+")


def _clean_author(value: Any, fallback: str = "Beta reader") -> str:
    cleaned = _SAFE_ATTR_RE.sub(" ", str(value or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)[:60]
    return cleaned or fallback


def _clean_stamp(value: Any) -> str:
    raw = _ISO_STAMP_RE.sub("", str(value or "").strip())[:24]
    if raw:
        return raw
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_id(prefix: str, raw: Any, seq: int) -> str:
    slug = _SAFE_ID_RE.sub("_", str(raw or "")).strip("_")
    cand = f"{prefix}_{slug or seq}"
    return cand[:40]


def _free_id(ident: str, used: Set[str]) -> str:
    """``ident``, or the next one free: every returned file counts its
    changes and comments from the start, so two readers' ids meet."""
    free, number = ident, 1
    while free in used:
        number += 1
        free = f"{ident[:35]}_{number}"
    used.add(free)
    return free


def _slug(name: str) -> str:
    s = re.sub(r"[^\w.-]+", "_", str(name or "").strip()).strip("._-")
    return s[:64] or "chapter"


_SCENE_RE = re.compile(r"^[ \t]*<!-- atlas:scene id=[A-Za-z0-9_-]+ -->[ \t]*$", re.M)
_ORNAMENT = "\ue101"


class BetaParagraph(NamedTuple):
    """One paragraph a reader is sent: its words, its runs (text, bold,
    italic, code), its Word style, its list level or None, and where each
    character stands in the chapter (None for a bullet or an ornament)."""
    text: str
    runs: List[Tuple[str, bool, bool, bool]]
    style: str
    level: Optional[int]
    at: List[Optional[int]]


def _seen(markdown: str) -> Tuple[str, List[int]]:
    """The chapter as a reader sees its characters, with each one's place:
    no private marks, a pending suggestion as it was written, a scene's
    marker as its ornament, and a line break inside a paragraph as one."""
    hidden = bytearray(len(markdown))
    swap: Dict[int, str] = {}
    for match in _SCENE_RE.finditer(markdown):
        swap[match.start()] = _ORNAMENT
        hidden[match.start() + 1:match.end()] = b"\1" * (match.end() - match.start() - 1)
    for match in SUGGESTION_RE.finditer(markdown):
        if match[1] == "ins":
            hidden[match.start():match.end()] = b"\1" * (match.end() - match.start())
    for match in re.finditer(r"<!--.*?-->", markdown, flags=re.S):
        if match.start() not in swap:
            hidden[match.start():match.end()] = b"\1" * (match.end() - match.start())
    for match in re.finditer(r"(?<!\\)(?:\\\\)*(\\)\n[ \t]*(?:>[ \t]?)*(?=\S)", markdown):
        swap[match.start(1)] = BREAK
        hidden[match.start(1) + 1:match.end()] = b"\1" * (match.end() - match.start(1) - 1)
    places = [at for at in range(len(markdown)) if not hidden[at]]
    return "".join(swap.get(at, markdown[at]) for at in places), places


def beta_paragraphs(markdown: str) -> List[BetaParagraph]:
    """The chapter's paragraphs as a beta reader is sent them."""
    seen, places = _seen(str(markdown or ""))
    out: List[BetaParagraph] = []
    indents: List[int] = []
    start = 0
    for line in seen.split("\n"):
        first, start = start, start + len(line) + 1
        if not line.strip():
            continue
        if line.strip() == _ORNAMENT:
            out.append(BetaParagraph("* * *", [("* * *", False, False, False)], "", None, [None] * 5))
            continue
        picture = re.fullmatch(r"\s*!\[\[([^\]|]+)(?:\|([^\]]*))?\]\]\s*", line)
        if picture:
            text = f"[{figure_options(picture[2] or '')['caption'] or figure_label(picture[1])}]"
            out.append(BetaParagraph(text, [(text, False, True, False)], "", None, [None] * len(text)))
            continue
        heading = re.match(r"^[ \t]*(#{1,6})[ \t]+(?=\S)", line)
        item = LIST_ITEM_RE.match(line)
        quote = re.match(r"^[ \t]*(?:>[ \t]?)+", line)
        lead, skip, style, level = "", len(line) - len(line.lstrip()), "", None
        if not item:
            indents.clear()
        if heading:
            skip, style = heading.end(), f"Heading{min(len(heading[1]) + 1, 3)}"
        elif item:
            skip, level = item.start("text"), list_level(item, indents)
            lead = "\u2022\t" if item["bullet"] else item["number"] + ".\t"
        elif quote:
            skip, style = quote.end(), "Quote"
        elif re.fullmatch(r"\s*(?:[-*_][ \t]*){3,}", line):
            out.append(BetaParagraph(line.strip(), [(line.strip(), False, False, False)], "", None, [None] * len(line.strip())))
            continue
        runs = [(lead, False, False, False)] if lead else []
        at: List[Optional[int]] = [None] * len(lead)
        for piece in pieces(line[skip:], links=True):
            runs.append((piece.text.replace(BREAK, "\n"), piece.bold, piece.italic, piece.code))
            at.extend(places[first + skip + spot] for spot in piece.at)
        text = "".join(run[0] for run in runs)
        if text.strip():
            out.append(BetaParagraph(text, runs, style, level, at))
    return out


def _paragraph_xml(row: BetaParagraph) -> str:
    props = f'<w:pStyle w:val="{row.style}"/>' if row.style else ""
    if row.level is not None:
        props += f'<w:ind w:left="{360 * (row.level + 1)}" w:hanging="360"/>'
    if set(row.at) == {None} and row.level is None:
        props += '<w:jc w:val="center"/>'
    ppr = f"<w:pPr>{props}</w:pPr>" if props else ""
    return f"<w:p>{ppr}{''.join(docx_run(*run) for run in row.runs)}</w:p>"


def build_beta_docx_bytes(chapter_title: str, markdown: str, *,
                          book_id: str = "", chapter_file: str = "") -> bytes:
    """Create a clean OOXML .docx archive for one chapter using stdlib only."""
    title = str(chapter_title or "Chapter").strip() or "Chapter"
    body_parts = [_paragraph_xml(BetaParagraph(title, [(title, False, False, False)], "Heading1", None, [0]))]
    body_parts.extend(_paragraph_xml(row) for row in beta_paragraphs(markdown))

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}">'
        "<w:body>"
        + "".join(body_parts)
        + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
          '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
          "</w:sectPr>"
        "</w:body></w:document>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W_NS}">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/><w:sz w:val="24"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
        '<w:rPr><w:b/><w:sz w:val="36"/></w:rPr>'
        "</w:style>"
        + "".join(f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/>'
                  f'<w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr></w:style>'
                  for level, size in ((2, 30), (3, 26))) +
        '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:ind w:left="720" w:right="720"/></w:pPr></w:style>'
        "</w:styles>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    ident = f"cartovox:book={book_id}:chapter={chapter_file}"
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{html.escape(title)}</dc:title>"
        f"<dc:identifier>{html.escape(ident)}</dc:identifier>"
        "</cp:coreProperties>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/styles.xml", styles_xml)
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("docProps/core.xml", core_xml)
    return buf.getvalue()


def export_beta_docx(world_dir: str, book: Any, chapter: Any, *, preview: bool = False) -> Dict[str, Any]:
    """Export one manuscript chapter as a beta-reader .docx file."""
    data = books.read_chapter(world_dir, book, chapter)
    title = str(data.get("title") or data.get("file") or "Chapter")
    chapter_file = str(data.get("file") or chapter or "chapter")
    if preview:
        return {"title": title, "paragraphs": [row.text for row in beta_paragraphs(data.get("markdown") or "")]}
    raw_bytes = build_beta_docx_bytes(title, data.get("markdown") or "",
                                      book_id=str(book or ""), chapter_file=chapter_file)
    return {
        "bytes": raw_bytes,
        "download_name": f"{_slug(title)}_beta_review.docx",
        "content_type": DOCX_MIME,
        "book": str(book or ""),
        "chapter": chapter_file,
    }


def _read_zip_xml(zf: zipfile.ZipFile, member: str) -> Optional[ET.Element]:
    try:
        info = zf.getinfo(member)
    except KeyError:
        return None
    if info.file_size > MAX_XML_BYTES:
        raise ManuscriptError("The uploaded Word document is too large to parse safely.")
    raw = zf.read(member)
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ManuscriptError(f"Could not read {member} inside the Word file.") from exc


def _extract_run_text(elem: ET.Element, *, deleted: bool = False) -> str:
    out: List[str] = []
    for node in elem.iter():
        tag = node.tag
        if deleted and tag == f"{_W}delText":
            out.append(node.text or "")
        elif not deleted and tag == f"{_W}t":
            out.append(node.text or "")
        elif tag == f"{_W}tab":
            out.append("\t")
        elif tag in (f"{_W}br", f"{_W}cr"):
            out.append("\n")
    if deleted and not out:
        # Some editors emit w:t inside w:del instead of w:delText.
        for node in elem.iter(f"{_W}t"):
            out.append(node.text or "")
    return "".join(out)


class _Returned(NamedTuple):
    """One paragraph as it came back: (kind, text, author, stamp, id) parts
    in order, kind ``keep``, ``ins``, ``del``, ``open`` or ``close``."""
    parts: List[Tuple[str, str, str, str, str]]
    style: str

    def text(self, *kinds: str) -> str:
        return "".join(part[1] for part in self.parts if part[0] in kinds)


def _returned_paragraph(p: ET.Element, comments: Mapping[str, Any], default_author: str,
                        used: List[str], counts: Dict[str, int]) -> _Returned:
    parts: List[Tuple[str, str, str, str, str]] = []
    opened: List[str] = []
    alone: List[str] = []

    def note(cid: str) -> None:
        if cid not in used:
            used.append(cid)

    def walk(node: ET.Element) -> None:
        for child in node:
            tag = child.tag
            cid = str(child.attrib.get(f"{_W}id") or "").strip()
            if tag == f"{_W}commentRangeStart":
                if cid in comments and cid not in opened:
                    parts.append(("open", "", "", "", cid))
                    opened.append(cid)
                    note(cid)
            elif tag == f"{_W}commentRangeEnd":
                if cid in opened:
                    parts.append(("close", "", "", "", cid))
            elif tag in (f"{_W}ins", f"{_W}moveTo", f"{_W}del", f"{_W}moveFrom"):
                kind = "ins" if tag in (f"{_W}ins", f"{_W}moveTo") else "del"
                text = _extract_run_text(child, deleted=kind == "del")
                if text:
                    counts[kind] += 1
                    parts.append((kind, text, _clean_author(child.attrib.get(f"{_W}author"), default_author),
                                  _clean_stamp(child.attrib.get(f"{_W}date")),
                                  _safe_id(f"beta_{kind}", cid, counts[kind])))
            elif tag == f"{_W}r":
                for ref in child.findall(f".//{_W}commentReference"):
                    mark = str(ref.attrib.get(f"{_W}id") or "").strip()
                    if mark in comments and mark not in opened:
                        alone.append(mark)
                        note(mark)
                text = _extract_run_text(child, deleted=False)
                if text:
                    parts.append(("keep", text, "", "", ""))
            elif tag != f"{_W}pPr":
                walk(child)          # A link, a field, a content control.

    walk(p)
    closed = {part[4] for part in parts if part[0] == "close"}
    parts.extend(("close", "", "", "", cid) for cid in opened if cid not in closed)
    for cid in alone:
        # A comment on a point covers its paragraph, so it has words to stand on.
        parts.insert(0, ("open", "", "", "", cid))
        parts.append(("close", "", "", "", cid))
    style = p.find(f"{_W}pPr/{_W}pStyle")
    return _Returned(parts, (style.attrib.get(f"{_W}val") or "") if style is not None else "")


_WORDS_RE = re.compile(r"\w+|\s+|[^\w\s]")


def _untracked(sent: str, row: _Returned, author: str, stamp: str, counts: Dict[str, int]) -> _Returned:
    """The paragraph with what was typed over it, tracking off, as changes."""
    old, new = _WORDS_RE.findall(sent), _WORDS_RE.findall(row.text("keep", "del"))
    edits: List[Tuple[str, int, int, str]] = []       # (what, from, to) in the returned text
    spot = 0
    for what, a0, a1, b0, b1 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        size = len("".join(new[b0:b1]))
        if what in ("replace", "delete"):
            edits.append(("del", spot, spot, "".join(old[a0:a1])))
        if what in ("replace", "insert"):
            edits.append(("ins", spot, spot + size, ""))
        spot += size

    def made(kind: str, text: str) -> Tuple[str, str, str, str, str]:
        counts[kind] += 1
        return kind, text, author, stamp, f"beta_{kind}_t{counts[kind]}"

    out: List[Tuple[str, str, str, str, str]] = []
    spot = 0
    for part in row.parts:
        if part[0] not in ("keep", "del"):
            out.append(part)
            continue
        end, at = spot + len(part[1]), spot
        while edits and (edits[0][1] < end or (edits[0][1] == end == spot)):
            kind, first, last, words = edits[0]
            if first > at:
                out.append((part[0], part[1][at - spot:first - spot], *part[2:]))
                at = first
            if kind == "del":
                out.append(made("del", words))
                edits.pop(0)
                continue
            stop = min(last, end)
            if part[0] == "keep" and stop > at:
                out.append(made("ins", part[1][at - spot:stop - spot]))
            at = stop
            if last > end:
                edits[0] = (kind, end, last, words)
                break
            edits.pop(0)
        if at < end:
            out.append((part[0], part[1][at - spot:], *part[2:]))
        spot = end
    out.extend(made("del", words) for kind, _first, _last, words in edits if kind == "del")
    return _Returned(out, row.style)


def _mark(kind: str, ident: str, author: str, stamp: str) -> str:
    return f'<!-- atlas:{kind} id={ident} by="{author}" at={stamp} -->'


def _lay_over(markdown: str, row: BetaParagraph, back: _Returned, comments: Mapping[str, str],
              marks: List[Tuple[int, int, str]], taken: List[Tuple[int, int]], ids: Set[str]) -> None:
    """The returned paragraph's changes as marks at places in the chapter:
    (place, order, text). ``taken`` are suggestions already pending there."""
    real = [spot for spot in row.at if spot is not None]
    if not real:
        return
    spot = 0

    def place(index: int, after: bool) -> int:
        """Where a mark between two characters goes: after the one before it, or before the one after it."""
        rows = row.at[:index][::-1] if after else row.at[index:]
        found = next((value for value in rows if value is not None), None)
        if found is None:
            found, after = (real[0], False) if after else (real[-1], True)
        if after:
            return found + 1
        # A character typed with a backslash before it keeps it.
        return found - 1 if found and markdown[found - 1] == "\\" and markdown[found] not in "\\\n" else found

    def clear(where: int) -> int:
        return next((end for start, end in taken if start < where < end), where)

    for kind, text, author, stamp, ident in back.parts:
        if kind == "open":
            marks.append((clear(place(spot, False)), len(marks), f"<!-- atlas:note id={comments[ident]} -->"))
        elif kind == "close":
            marks.append((clear(place(spot, True)), len(marks), "<!-- /atlas:note -->"))
        elif kind == "ins":
            words = escape(text, words=True).replace("\n", " ")
            marks.append((clear(place(spot, True) if spot else place(0, False)), len(marks),
                          f"{_mark('ins', _free_id(ident, ids), author, stamp)}{words}<!-- /atlas:ins -->"))
        elif kind == "keep":
            spot += len(text)
        else:
            # A deletion over formatting is one mark per run of characters
            # that stand together in the chapter.
            runs: List[List[int]] = []
            for index in range(spot, min(spot + len(text), len(row.at))):
                value = row.at[index]
                if value is None or markdown[value] == "\\" and markdown[value + 1:value + 2] == "\n":
                    continue
                first = place(index, False)
                if any(start < value < end for start, end in taken):
                    continue
                if runs and runs[-1][1] == first:
                    runs[-1][1] = value + 1
                else:
                    runs.append([first, value + 1])
            for number, (first, last) in enumerate(runs):
                name = f"{ident[:36]}_{number + 1}" if number else ident
                marks.append((first, len(marks), _mark("del", _free_id(name, ids), author, stamp)))
                marks.append((last, len(marks), "<!-- /atlas:del -->"))
            spot += len(text)


def parse_beta_docx(docx_bytes: bytes, *, chapter_title: str = "", markdown: str = "",
                    default_author: str = "Beta reader", notes: Iterable[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """Lay a returned file's tracked changes and comments over the chapter's
    Markdown. ``notes`` are the comments the chapter has already."""
    if not isinstance(docx_bytes, (bytes, bytearray)) or not docx_bytes:
        raise ManuscriptError("Choose a Word (.docx) file to import.")
    if len(docx_bytes) > MAX_DOCX_BYTES:
        raise ManuscriptError("Word document exceeds the 20 MB import limit.")

    try:
        zf = zipfile.ZipFile(io.BytesIO(docx_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise ManuscriptError("The uploaded file is not a valid Word (.docx) archive.") from exc

    with zf:
        doc_root = _read_zip_xml(zf, "word/document.xml")
        if doc_root is None:
            raise ManuscriptError("The Word file is missing word/document.xml.")
        comments_root = _read_zip_xml(zf, "word/comments.xml")

    comments_map: Dict[str, Dict[str, str]] = {}
    if comments_root is not None:
        for cm in comments_root.findall(f".//{_W}comment"):
            cid = str(cm.attrib.get(f"{_W}id") or "").strip()
            if not cid:
                continue
            author = _clean_author(cm.attrib.get(f"{_W}author"), default_author)
            date = _clean_stamp(cm.attrib.get(f"{_W}date"))
            parts = [t.text or "" for t in cm.iter(f"{_W}t")]
            body = re.sub(r"\s+", " ", "".join(parts)).strip()
            # The same file brought in again adds no second copy of a comment.
            mine = _safe_id("beta_c", cid, 1)
            again = any(str(note.get("id") or "").startswith(mine) and note.get("by") == author
                        and str(note.get("text") or "").strip() == body for note in notes)
            if body and not again:
                comments_map[cid] = {"id": cid, "author": author, "date": date, "text": body}

    body = doc_root.find(f"{_W}body")
    if body is None:
        raise ManuscriptError("The Word document has no readable body.")

    counts = {"ins": 0, "del": 0}
    used: List[str] = []
    back = [_returned_paragraph(p, comments_map, default_author, used, counts) for p in body.iter(f"{_W}p")]
    # Comments with no reference in the text are kept too.
    order = used + [cid for cid in comments_map if cid not in used]
    ids = {str(note.get("id") or "") for note in notes}
    ids.update(re.findall(r"<!-- atlas:(?:[a-z]+ )?[a-z]+ id=([A-Za-z0-9_-]+)", str(markdown or "")))
    note_ids = {cid: _free_id(_safe_id("beta_c", cid, index), ids) for index, cid in enumerate(order, 1)}
    title_key = re.sub(r"\s+", " ", str(chapter_title or "")).strip().casefold()
    # The exported chapter title is not part of the chapter.
    if back and title_key and back[0].style.lower() in ("heading1", "title") and re.sub(
            r"\s+", " ", back[0].text("keep", "del")).strip().casefold() == title_key:
        back.pop(0)
    back = [row for row in back if row.text("keep", "ins", "del").strip()]
    if not back:
        raise ManuscriptError("The returned Word file contained no readable paragraphs.")

    markdown = str(markdown or "")
    sent = beta_paragraphs(markdown)
    marks: List[Tuple[int, int, str]] = []
    taken = [match.span() for match in SUGGESTION_RE.finditer(markdown)]
    stamp = _clean_stamp("")
    came = [row.text("keep", "del") for row in back]

    def key(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    def added(rows: List[_Returned], where: int) -> None:
        """Paragraphs the reader wrote: proposals of their own after ``where``."""
        for row in rows:
            if not row.text("keep", "ins", "del").strip():
                continue
            counts["ins"] += 1
            text = escape(key(row.text("keep", "ins")), words=True)
            if text:
                # At the very start it stands on a line of its own above the first.
                before, after = ("\n\n", "") if where else ("", "\n\n")
                marks.append((where, len(marks), before + _mark(
                    "ins", _free_id(f"beta_ins_t{counts['ins']}", ids), next((part[2] for part in row.parts if part[2]), default_author),
                    stamp) + text + "<!-- /atlas:ins -->" + after))

    def end_of(index: int) -> int:
        """The end of the line the sent paragraph before ``index`` stands on."""
        places = [value for row in sent[:index] for value in row.at if value is not None]
        if not places:
            # A new opening goes inside the chapter's first scene.
            scene = _SCENE_RE.search(markdown)
            return scene.end() if scene and not markdown[:scene.start()].strip() else 0
        end = markdown.find("\n", places[-1])
        return len(markdown) if end < 0 else end

    matcher = difflib.SequenceMatcher(None, [key(row.text) for row in sent], [key(text) for text in came], autojunk=False)
    for what, a0, a1, b0, b1 in matcher.get_opcodes():
        if what == "equal":
            pairs = list(zip(range(a0, a1), range(b0, b1)))
        else:
            # Changed with tracking off: each paragraph sent is paired with
            # the likeliest one that came back, in order.
            pairs, low = [], b0
            for index in range(a0, a1):
                likely = [(difflib.SequenceMatcher(None, _WORDS_RE.findall(sent[index].text), _WORDS_RE.findall(came[at]),
                                                   autojunk=False).ratio(), -at) for at in range(low, min(b1, low + 8))]
                best = max(likely, default=(0, 0))
                if best[0] >= 0.4:
                    pairs.append((index, -best[1]))
                    low = 1 - best[1]
        found = dict(pairs)
        for index in range(a0, a1):
            if index in found:
                row = back[found[index]]
                if row.text("keep", "del") != sent[index].text:
                    row = _untracked(sent[index].text, row, default_author, stamp, counts)
            elif any(spot is not None for spot in sent[index].at):
                counts["del"] += 1
                row = _Returned([("del", sent[index].text, default_author, stamp, f"beta_del_t{counts['del']}")], "")
            else:
                continue
            _lay_over(markdown, sent[index], row, note_ids, marks, taken, ids)
        paired = set(found.values())
        for at in range(b0, b1):
            if at not in paired:
                before = [index for index, other in found.items() if other < at]
                added([back[at]], end_of(max(before) + 1 if before else a0))

    out, last = [], 0
    for where, _order, text in sorted(marks, key=lambda row: row[:2]):
        out.append(markdown[last:where])
        out.append(text)
        last = where
    result = "".join(out) + markdown[last:]
    return {
        "markdown": result,
        "insertions": counts["ins"],
        "deletions": counts["del"],
        "comments": [{"note_id": note_ids[cid], "author": comments_map[cid]["author"],
                      "date": comments_map[cid]["date"], "text": comments_map[cid]["text"]} for cid in order],
        "suggestions_total": suggestion_count(result),
    }


def import_beta_docx(world_dir: str, book: Any, chapter: Any, docx_bytes: bytes, *,
                     default_author: str = "Beta reader") -> Dict[str, Any]:
    """Import a returned beta-reader .docx into a chapter's inline suggestion review and comments."""
    existing = books.read_chapter(world_dir, book, chapter)
    chapter_title = str(existing.get("title") or existing.get("file") or "")
    parsed = parse_beta_docx(docx_bytes, chapter_title=chapter_title, markdown=existing.get("markdown") or "",
                             default_author=default_author, notes=existing.get("annotations") or [])

    saved = books.save_chapter(world_dir, book, chapter, parsed["markdown"])
    for cm in parsed["comments"]:
        books.set_annotation(world_dir, book, chapter, cm["note_id"], cm["text"], by=cm["author"])

    return {
        "book": str(book or ""),
        "chapter": str(existing.get("file") or chapter or ""),
        "insertions": parsed["insertions"],
        "deletions": parsed["deletions"],
        "comments": len(parsed["comments"]),
        "comment_items": parsed["comments"],
        "suggestions_total": parsed["suggestions_total"],
        "version": saved.get("version"),
        "markdown": parsed["markdown"],
    }


def import_beta_docx_request(world_dir: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Handle a JSON PATCH payload containing base64-encoded .docx bytes."""
    if not isinstance(payload, Mapping):
        raise ManuscriptError("Import payload must be an object.")
    book = payload.get("book")
    chapter = payload.get("chapter")
    raw_b64 = str(payload.get("data_b64") or "").strip()
    if not raw_b64:
        raise ManuscriptError("Choose a returned Word (.docx) file to import.")
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ManuscriptError("The uploaded Word file could not be decoded.") from exc
    author = _clean_author(payload.get("author"), "Beta reader")
    return import_beta_docx(world_dir, book, chapter, raw, default_author=author)
