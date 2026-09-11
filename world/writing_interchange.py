"""Portable writing interchange for Scrivener and Ellipsus.

Atlas never edits a native writing-app project.  It exports documented import
formats and converts supported documents into author-owned Codex pages while
retaining the original upload for recovery.
"""

from __future__ import annotations

import base64
from collections import Counter
import html
import io
import json
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping
from xml.etree import ElementTree as ET

from .manifest import atomic_write_json, read_json

try:
    from pypdf import PdfReader
except ImportError:  # A stale source checkout should still open non-PDF worlds.
    PdfReader = None


SCHEMA_VERSION = 1
MAX_IMPORT_BYTES = 24 * 1024 * 1024
MAX_DOCX_ENTRIES = 256
MAX_DOCX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
MAX_PDF_PAGES = 2_500
MAX_PDF_TEXT_CHARS = 32 * 1024 * 1024
MAX_IMPORTED_CHAPTERS = 500
TARGET_EXTENSIONS = {
    "scrivener": {".docx", ".md", ".markdown", ".opml", ".pdf", ".rtf", ".txt"},
    "ellipsus": {".docx", ".md", ".markdown", ".txt"},
}
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_CHAPTER_RE = re.compile(
    r"^(?P<title>(?:prologue|epilogue|foreword|afterword|introduction|"
    r"interlude(?:\s+[\w'’.-]+){0,6}|chapter\s+(?:\d+|[ivxlcdm]+|"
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
        return f"[Embedded Atlas reference: {target}]"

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


def _archive_name(index: int, page: dict) -> str:
    source = re.sub(r"[^A-Za-z0-9._-]+", "-", page["source"]).strip(".-")
    return f"pages/{index:03d}-{source or 'page.md'}"


def _rtf_escape(text: str) -> str:
    parts = []
    for char in text:
        code = ord(char)
        if char in "\\{}":
            parts.append("\\" + char)
        elif char == "\n":
            parts.append("\\par\n")
        elif 32 <= code < 127:
            parts.append(char)
        else:
            signed = code if code < 32768 else code - 65536
            parts.append(f"\\u{signed}?")
    return "".join(parts)


def _combined_rtf(pages: Iterable[dict]) -> bytes:
    body = [r"{\rtf1\ansi\deff0{\fonttbl{\f0 Georgia;}{\f1 Menlo;}}"]
    for page in pages:
        body.append(r"\page\f0\fs36\b " + _rtf_escape(page["title"]) + r"\b0\fs24\par ")
        for line in page["markdown"].splitlines():
            clean = re.sub(r"^#{1,6}\s+", "", line)
            if line.startswith("#"):
                body.append(r"\b " + _rtf_escape(clean) + r"\b0\par ")
            else:
                body.append(_rtf_escape(clean) + r"\par ")
    body.append("}")
    return "".join(body).encode("ascii", errors="strict")


def _opml(pages: Iterable[dict]) -> bytes:
    root = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = "Atlas Studio Codex"
    body = ET.SubElement(root, "body")
    groups: dict[str, ET.Element] = {}
    for page in pages:
        parts = page["source"].split("/")
        parent = body
        if len(parts) > 1:
            group = "/".join(parts[:-1])
            parent = groups.get(group)
            if parent is None:
                parent = ET.SubElement(body, "outline", {"text": group})
                groups[group] = parent
        ET.SubElement(parent, "outline", {
            "text": page["title"],
            "_note": page["markdown"][:12000],
        })
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _docx_paragraph(text: str, style: str = "") -> str:
    props = (f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else "")
    runs = []
    for index, line in enumerate(str(text).split("\n")):
        if index:
            runs.append("<w:r><w:br/></w:r>")
        runs.append(
            '<w:r><w:t xml:space="preserve">'
            + html.escape(line, quote=False) + "</w:t></w:r>")
    return f"<w:p>{props}{''.join(runs)}</w:p>"


def _combined_docx(pages: Iterable[dict]) -> bytes:
    paragraphs = []
    for page_index, page in enumerate(pages):
        if page_index:
            paragraphs.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        paragraphs.append(_docx_paragraph(page["title"], "Title"))
        for line in page["markdown"].splitlines():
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
        "ownership": "Portable copies only; Atlas did not modify a writing-app project.",
    }
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, page in enumerate(pages, 1):
            archive.writestr(_archive_name(index, page), page["markdown"])
        archive.writestr("atlas-transfer-manifest.json", json.dumps(
            manifest, indent=2, ensure_ascii=False) + "\n")
        if target == "scrivener":
            archive.writestr("Atlas Codex.rtf", _combined_rtf(pages))
            archive.writestr("Atlas Binder.opml", _opml(pages))
            archive.writestr("README.txt", (
                "ATLAS STUDIO -> SCRIVENER\n\n"
                "Unzip this package. In Scrivener, use File > Import > Files to "
                "import Atlas Codex.rtf or the individual Markdown pages. "
                "Atlas Binder.opml is included as an optional outline/binder "
                "starting point. This package is not a native .scriv project and "
                "does not modify one.\n"))
        else:
            archive.writestr("Atlas Codex.docx", _combined_docx(pages))
            archive.writestr("README.txt", (
                "ATLAS STUDIO -> ELLIPSUS\n\n"
                "Unzip this package, then import Atlas Codex.docx or select the "
                "individual Markdown pages in Ellipsus. Markdown is text-only; "
                "use the DOCX when document formatting matters.\n"))
    return output_path


def _validate_docx(archive: zipfile.ZipFile) -> None:
    entries = archive.infolist()
    if len(entries) > MAX_DOCX_ENTRIES:
        raise ValueError("DOCX contains too many files")
    total = 0
    for entry in entries:
        normalized = entry.filename.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            raise ValueError("DOCX contains an unsafe file path")
        total += entry.file_size
        if total > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise ValueError("DOCX expands beyond the safe import limit")
    if "word/document.xml" not in archive.namelist():
        raise ValueError("DOCX does not contain a document body")


def _docx_to_markdown(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _validate_docx(archive)
            document = archive.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise ValueError("That DOCX file is damaged or incomplete") from exc
    if len(document) > 8 * 1024 * 1024:
        raise ValueError("DOCX document body is too large")
    try:
        root = ET.fromstring(document)
    except ET.ParseError as exc:
        raise ValueError("DOCX document XML is not readable") from exc
    lines = []
    for paragraph in root.iter(f"{{{W_NS}}}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{{{W_NS}}}t"))
        style_node = paragraph.find(f".//{{{W_NS}}}pStyle")
        style = style_node.get(f"{{{W_NS}}}val", "") if style_node is not None else ""
        match = re.match(r"Heading\s*([1-6])", style, re.IGNORECASE)
        if style.lower() == "title":
            lines.append("# " + text)
        elif match:
            lines.append("#" * int(match.group(1)) + " " + text)
        else:
            lines.append(text)
    return "\n\n".join(line for line in lines if line.strip()).strip() + "\n"


def _rtf_to_markdown(raw: bytes) -> str:
    text = raw.decode("latin-1", errors="replace")
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda match: bytes.fromhex(
        match.group(1)).decode("cp1252", errors="replace"), text)

    def unicode_char(match: re.Match) -> str:
        value = int(match.group(1))
        return chr(value if value >= 0 else value + 65536)

    text = re.sub(r"\\u(-?\d+)\??", unicode_char, text)
    text = re.sub(r"\\(?:par|line)\b\s?", "\n", text)
    text = re.sub(r"\\tab\b\s?", "\t", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", text)
    text = text.replace(r"\{", "{").replace(r"\}", "}").replace(r"\\", "\\")
    text = text.replace("{", "").replace("}", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text + "\n"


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
            "PDF import is unavailable in this build. Reinstall Atlas Studio "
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
            "This PDF has no selectable text. Atlas cannot import scanned "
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
_SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "s"}


def _looks_like_heading(line: str, typical: float) -> bool:
    """A short line of capitalised words without a sentence's ending."""
    text = line.strip()
    if not text or len(text) > max(60, typical * 0.6) or _TERMINAL_RE.search(text) or text.startswith("#"):
        return False
    words = text.split()
    if len(words) > 8 or any(ch.isdigit() for ch in text):
        return False
    if text.isupper():
        return True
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


def _heading_text(line: str) -> str:
    text = line.strip()
    if text.isupper():
        text = text.title()
        text = re.sub(r"(?<=[A-Za-z])([’'])S\b", lambda m: m.group(1) + "s", text)
    return text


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

    def flush() -> None:
        if current:
            paragraphs.append(" ".join(current).strip())
            current.clear()

    for raw in lines:
        line = raw.strip()
        if not line:
            # A blank line inside a page is a real break; a page end is not.
            continue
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
                continue
        elif not current and paragraphs and paragraphs[-1].startswith("## ") \
                and not _TERMINAL_RE.search(paragraphs[-1]) \
                and len(line.split()) <= (8 if re.search(r"[-&,]$", paragraphs[-1]) else 4) \
                and _looks_like_heading(line, 999):
            # A title that wrapped onto a second printed line, perhaps mid-word.
            previous = paragraphs[-1]
            tail = _heading_text(line)
            if re.search(r"\s?-$", previous):
                paragraphs[-1] = re.sub(r"\s?-$", "", previous) + tail[:1].lower() + tail[1:]
            else:
                paragraphs[-1] = previous + " " + tail
            continue
        elif not current and _looks_like_heading(line, typical):
            paragraphs.append("## " + _heading_text(line))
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


def _chapter_title(line: str) -> str | None:
    value = re.sub(r"^#{1,6}\s+", "", str(line or "").strip())
    value = re.sub(r"\s+#+\s*$", "", value).strip()
    # PDF extraction can space out a number's digits: "Chapter 1 3".
    value = re.sub(r"^(chapter\s+)(\d(?:\s\d)+)$",
                   lambda m: m.group(1) + m.group(2).replace(" ", ""), value, flags=re.IGNORECASE)
    if not value or len(value) > 120 or re.search(r"\.{3,}\s*\d+\s*$", value):
        return None
    # A contents line such as "Chapter One 17" is an index entry, not a
    # second copy of the chapter. A bare "Chapter 17" still remains valid.
    chapter_tail = re.fullmatch(r"chapter\s+\S+(.*)", value, re.IGNORECASE)
    if (chapter_tail and chapter_tail.group(1).strip()
            and re.search(r"\s\d+\s*$", value)
            and not re.search(r"[:–—-]", chapter_tail.group(1))):
        return None
    match = _CHAPTER_RE.fullmatch(value)
    if not match:
        return None
    title = re.sub(r"\s+", " ", match.group("title")).strip()
    numbered = re.fullmatch(r"chapter\s+([^\s:–—-]+)(.*)", title, re.IGNORECASE)
    if numbered:
        number = numbered.group(1)
        if re.fullmatch(r"[ivxlcdm]+", number, re.IGNORECASE):
            number = number.upper()
        elif number.isalpha():
            number = number.title()
        title = f"Chapter {number}{numbered.group(2)}"
    if title.isupper():
        title = title.title()
        title = re.sub(r"\b[ivxlcdm]+\b", lambda row: row.group(0).upper(),
                       title, flags=re.IGNORECASE)
    return title


def split_writing_chapters(markdown: str, default_title: str) -> list[dict[str, str]]:
    """Return ordered manuscript chapters from common book heading patterns."""
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    lines = text.splitlines()
    markers: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        title = _chapter_title(line)
        if title:
            markers.append((index, title))
    if markers:
        # Some PDFs repeat plain chapter headings in an unnumbered contents
        # page. Prefer the later occurrence, where the prose actually starts.
        last_marker = {title.casefold(): index for index, title in markers}
        markers = [(index, title) for index, title in markers
                   if last_marker[title.casefold()] == index]

    # Markdown manuscripts often use plain H1 headings instead of spelling
    # out "Chapter". Require at least two so a document title is not mistaken
    # for a chapter boundary.
    if not markers:
        headings = []
        for index, line in enumerate(lines):
            match = re.fullmatch(r"#\s+(.+?)\s*#*", line.strip())
            if match and len(match.group(1).strip()) <= 120:
                headings.append((index, match.group(1).strip()))
        if len(headings) >= 2:
            markers = headings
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


def prepare_writing_file(raw: bytes, filename: str, source: str) -> dict[str, Any]:
    """Validate and decode once so storage and manuscript creation agree."""
    source = _target(source)
    if not isinstance(raw, bytes) or not raw:
        raise ValueError("Choose a writing file to import")
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValueError("Writing file is larger than 24 MB")
    original_name = os.path.basename(str(filename or ""))
    extension = Path(original_name).suffix.lower()
    if extension not in TARGET_EXTENSIONS[source]:
        accepted = ", ".join(sorted(TARGET_EXTENSIONS[source]))
        raise ValueError(f"{source.title()} import accepts {accepted}")
    stem = _safe_stem(original_name)
    markdown = _portable_markdown(_decode_writing(raw, extension)).strip()
    if not markdown:
        raise ValueError("The selected file does not contain readable writing")
    sections = split_writing_chapters(markdown, stem)
    return {
        "source": source,
        "raw": raw,
        "original_name": original_name,
        "extension": extension,
        "stem": stem,
        "markdown": markdown,
        "sections": sections,
    }


def store_prepared_writing(world_dir: str, prepared: Mapping[str, Any], *,
                          create_author_page: bool = True) -> dict:
    """Keep the original; create an author page only for a Codex import.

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

    originals_dir = os.path.join(world_dir, "writing_imports", "originals")
    original_path = _unique_path(originals_dir, stem, extension)
    with open(original_path, "wb") as handle:
        handle.write(raw)

    relative_page = None
    if create_author_page:
        author_dir = os.path.join(world_dir, "codex", "Author imports")
        page_path = _unique_path(author_dir, stem, ".md")
        with open(page_path, "w", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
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
        raise ValueError("Writing file is larger than 24 MB")
    return raw
