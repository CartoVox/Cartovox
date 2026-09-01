"""Portable writing interchange for Scrivener and Ellipsus.

Atlas never edits a native writing-app project.  It exports documented import
formats and converts supported documents into author-owned Codex pages while
retaining the original upload for recovery.
"""

from __future__ import annotations

import base64
import html
import io
import json
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET

from .manifest import atomic_write_json, read_json


SCHEMA_VERSION = 1
MAX_IMPORT_BYTES = 16 * 1024 * 1024
MAX_DOCX_ENTRIES = 256
MAX_DOCX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
TARGET_EXTENSIONS = {
    "scrivener": {".docx", ".md", ".markdown", ".opml", ".rtf", ".txt"},
    "ellipsus": {".docx", ".md", ".markdown", ".txt"},
}
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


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


def _decode_writing(raw: bytes, extension: str) -> str:
    if extension == ".docx":
        return _docx_to_markdown(raw)
    if extension == ".rtf":
        return _rtf_to_markdown(raw)
    if extension == ".opml":
        return _opml_to_markdown(raw)
    return raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")


def import_writing_file(world_dir: str, raw: bytes, filename: str,
                        source: str) -> dict:
    source = _target(source)
    if not isinstance(raw, bytes) or not raw:
        raise ValueError("Choose a writing file to import")
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValueError("Writing file is larger than 16 MB")
    original_name = os.path.basename(str(filename or ""))
    extension = Path(original_name).suffix.lower()
    if extension not in TARGET_EXTENSIONS[source]:
        accepted = ", ".join(sorted(TARGET_EXTENSIONS[source]))
        raise ValueError(f"{source.title()} import accepts {accepted}")
    stem = _safe_stem(original_name)
    markdown = _portable_markdown(_decode_writing(raw, extension)).strip()
    if not markdown:
        raise ValueError("The selected file does not contain readable writing")

    author_dir = os.path.join(world_dir, "codex", "Author imports")
    page_path = _unique_path(author_dir, stem, ".md")
    with open(page_path, "w", encoding="utf-8") as handle:
        handle.write(markdown + "\n")

    originals_dir = os.path.join(world_dir, "writing_imports", "originals")
    original_path = _unique_path(originals_dir, stem, extension)
    with open(original_path, "wb") as handle:
        handle.write(raw)

    manifest_path = os.path.join(world_dir, "writing_imports", "manifest.json")
    manifest = read_json(manifest_path, {})
    if not isinstance(manifest, dict):
        manifest = {}
    imports = manifest.get("imports")
    if not isinstance(imports, list):
        imports = []
    relative_page = os.path.relpath(page_path, world_dir).replace(os.sep, "/")
    relative_original = os.path.relpath(original_path, world_dir).replace(os.sep, "/")
    entry = {
        "source": source,
        "imported_at": int(time.time()),
        "original_name": original_name,
        "original_file": relative_original,
        "codex_page": relative_page,
        "bytes": len(raw),
    }
    imports.append(entry)
    atomic_write_json(manifest_path, {
        "schema_version": SCHEMA_VERSION,
        "imports": imports,
    })
    return {**entry, "title": _page_title(relative_page, markdown)}


def decode_data_url(value: str) -> bytes:
    header, separator, encoded = str(value or "").partition(",")
    if not separator or not header.lower().endswith(";base64"):
        raise ValueError("Writing upload must use base64 file data")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Writing upload could not be decoded") from exc
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValueError("Writing file is larger than 16 MB")
    return raw
