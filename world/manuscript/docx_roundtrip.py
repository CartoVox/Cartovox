"""Beta-reader DOCX round trip using standard-library ZIP and XML.

Exports a chapter as a clean Word (.docx) document for beta readers and
re-imports returned .docx files, translating Word tracked insertions (w:ins),
tracked deletions (w:del / w:delText), and review comments (word/comments.xml)
directly into CartoVox's inline suggestion review markers
(``<!-- atlas:ins ... -->`` / ``<!-- atlas:del ... -->``) and chapter
annotations so the author can accept, reject, or reply in Manuscript.
"""
from __future__ import annotations

import base64
import html
import io
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import books
from .base import ManuscriptError, W_NS
from .suggestions import as_written, count as suggestion_count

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


def _slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "").strip()).strip("._-")
    return s[:64] or "chapter"


def _paragraph_xml(text: str, style: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{html.escape(style, quote=True)}"/></w:pPr>' if style else ""
    escaped = html.escape(text, quote=False)
    preserve = ' xml:space="preserve"' if (escaped.startswith(" ") or escaped.endswith(" ") or "  " in escaped) else ""
    return f"<w:p>{ppr}<w:r><w:t{preserve}>{escaped}</w:t></w:r></w:p>"


def _strip_chapter_markers(markdown: str) -> List[str]:
    clean = as_written(str(markdown or ""))
    clean = re.sub(r"^[ \t]*<!-- atlas:scene id=[A-Za-z0-9_-]+ -->[ \t]*$", "* * *", clean, flags=re.M)
    clean = re.sub(r"<!-- /?atlas:(?:note|layout|break|list)[^>]*-->", "", clean)
    blocks = [b.strip() for b in re.split(r"\n{2,}", clean.replace("\r\n", "\n").replace("\r", "\n")) if b.strip()]
    return [re.sub(r"\s*\n\s*", " ", block).strip() for block in blocks]


def build_beta_docx_bytes(chapter_title: str, markdown: str, *,
                          book_id: str = "", chapter_file: str = "") -> bytes:
    """Create a clean OOXML .docx archive for one chapter using stdlib only."""
    title = str(chapter_title or "Chapter").strip() or "Chapter"
    paragraphs = _strip_chapter_markers(markdown)

    body_parts = [_paragraph_xml(title, style="Heading1")]
    body_parts.extend(_paragraph_xml(line) for line in paragraphs if line)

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
        return {"title": title, "paragraphs": _strip_chapter_markers(data.get("markdown") or "")}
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
            out.append(" ")
    if deleted and not out:
        # Some editors emit w:t inside w:del instead of w:delText.
        for node in elem.iter(f"{_W}t"):
            out.append(node.text or "")
    return "".join(out)


def parse_beta_docx(docx_bytes: bytes, *, chapter_title: str = "",
                    default_author: str = "Beta reader") -> Dict[str, Any]:
    """Parse OOXML tracked changes (w:ins, w:del) and comments into CartoVox Markdown."""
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
            if body:
                comments_map[cid] = {"id": cid, "author": author, "date": date, "text": body}

    body = doc_root.find(f"{_W}body")
    if body is None:
        raise ManuscriptError("The Word document has no readable body.")

    ins_count = 0
    del_count = 0
    used_comment_ids: List[str] = []
    paragraphs_out: List[str] = []
    title_key = re.sub(r"\s+", " ", str(chapter_title or "")).strip().casefold()

    for p_idx, p in enumerate(body.findall(f"{_W}p")):
        pstyle_el = p.find(f"{_W}pPr/{_W}pStyle")
        pstyle = (pstyle_el.attrib.get(f"{_W}val") or "") if pstyle_el is not None else ""

        tokens: List[str] = []
        opened_comments: set[str] = set()
        closed_comments: set[str] = set()
        ref_only_comments: List[str] = []

        for child in list(p):
            tag = child.tag
            if tag == f"{_W}pPr":
                continue
            elif tag == f"{_W}commentRangeStart":
                cid = str(child.attrib.get(f"{_W}id") or "").strip()
                if cid in comments_map and cid not in opened_comments:
                    nid = _safe_id("beta_c", cid, len(used_comment_ids) + 1)
                    tokens.append(f"<!-- atlas:note id={nid} -->")
                    opened_comments.add(cid)
                    if cid not in used_comment_ids:
                        used_comment_ids.append(cid)
            elif tag == f"{_W}commentRangeEnd":
                cid = str(child.attrib.get(f"{_W}id") or "").strip()
                if cid in opened_comments and cid not in closed_comments:
                    tokens.append("<!-- /atlas:note -->")
                    closed_comments.add(cid)
            elif tag == f"{_W}ins":
                text = _extract_run_text(child, deleted=False)
                if text:
                    ins_count += 1
                    sid = _safe_id("beta_ins", child.attrib.get(f"{_W}id"), ins_count)
                    author = _clean_author(child.attrib.get(f"{_W}author"), default_author)
                    stamp = _clean_stamp(child.attrib.get(f"{_W}date"))
                    tokens.append(f'<!-- atlas:ins id={sid} by="{author}" at={stamp} -->{text}<!-- /atlas:ins -->')
            elif tag == f"{_W}del":
                text = _extract_run_text(child, deleted=True)
                if text:
                    del_count += 1
                    sid = _safe_id("beta_del", child.attrib.get(f"{_W}id"), del_count)
                    author = _clean_author(child.attrib.get(f"{_W}author"), default_author)
                    stamp = _clean_stamp(child.attrib.get(f"{_W}date"))
                    tokens.append(f'<!-- atlas:del id={sid} by="{author}" at={stamp} -->{text}<!-- /atlas:del -->')
            elif tag == f"{_W}r":
                # Check for commentReference without a range start
                for ref in child.findall(f".//{_W}commentReference"):
                    cid = str(ref.attrib.get(f"{_W}id") or "").strip()
                    if cid in comments_map and cid not in opened_comments:
                        ref_only_comments.append(cid)
                        if cid not in used_comment_ids:
                            used_comment_ids.append(cid)
                txt = _extract_run_text(child, deleted=False)
                if txt:
                    tokens.append(txt)
            elif tag == f"{_W}hyperlink":
                txt = _extract_run_text(child, deleted=False)
                if txt:
                    tokens.append(txt)

        # Close any comment range left open at the end of the paragraph.
        for cid in opened_comments - closed_comments:
            tokens.append("<!-- /atlas:note -->")

        para_text = "".join(tokens).strip()
        # Attach reference-only comments around the paragraph so the anchor exists in Manuscript.
        for cid in ref_only_comments:
            nid = _safe_id("beta_c", cid, 1)
            if para_text:
                para_text = f"<!-- atlas:note id={nid} -->{para_text}<!-- /atlas:note -->"

        if not para_text:
            continue
        # Skip the exported chapter title heading if it repeats the chapter's title.
        if p_idx == 0 and pstyle.lower() in ("heading1", "title") and title_key:
            plain = re.sub(r"<!--.*?-->", "", para_text).strip().casefold()
            if plain == title_key:
                continue
        paragraphs_out.append(para_text)

    # Also collect any comments in comments.xml that lacked inline references so none are silently lost.
    imported_comments: List[Dict[str, str]] = []
    seen_cids = set()
    for cid in list(used_comment_ids) + list(comments_map.keys()):
        if cid in seen_cids or cid not in comments_map:
            continue
        seen_cids.add(cid)
        cm = comments_map[cid]
        nid = _safe_id("beta_c", cid, len(imported_comments) + 1)
        imported_comments.append({
            "note_id": nid,
            "author": cm["author"],
            "date": cm["date"],
            "text": cm["text"],
        })

    markdown = "\n\n".join(paragraphs_out)
    return {
        "markdown": markdown,
        "insertions": ins_count,
        "deletions": del_count,
        "comments": imported_comments,
        "suggestions_total": suggestion_count(markdown),
    }


def import_beta_docx(world_dir: str, book: Any, chapter: Any, docx_bytes: bytes, *,
                     default_author: str = "Beta reader") -> Dict[str, Any]:
    """Import a returned beta-reader .docx into a chapter's inline suggestion review and comments."""
    existing = books.read_chapter(world_dir, book, chapter)
    chapter_title = str(existing.get("title") or existing.get("file") or "")
    parsed = parse_beta_docx(docx_bytes, chapter_title=chapter_title, default_author=default_author)
    if not parsed["markdown"].strip():
        raise ManuscriptError("The returned Word file contained no readable paragraphs.")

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
