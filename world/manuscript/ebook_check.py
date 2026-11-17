"""The check an e-book passes before it is downloaded.

A built-in structural check of the EPUB Open Container Format and package
rules (EPUB 3.3) that most often break a file in a store or a reading app:
the ``mimetype`` first, stored and exact; ``META-INF/container.xml``
naming a package document that is there; the package's identifier, title,
language and modified date; a manifest whose files all exist, whose ids are
unique and which lists every file in the book; a spine that names only
manifest items; the navigation document with its contents; every XHTML
page well-formed with unique ids and links that land; and every picture a
page shows in the manifest. For the Kindle variant it adds Amazon KDP's
ingestion rules: pictures under 5 MB, the cover at about 1:1.6, and no CSS
Kindle drops.

When the ``epubcheck`` program (the W3C's own validator) is installed it
runs as well and its errors are listed with the rest; when it is not, the
report says so.
"""

from __future__ import annotations

import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import zipfile
from typing import Any
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from ..ui_text import Text, say

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
#: Amazon KDP's largest image inside a book (ebook.KINDLE_IMAGE_BYTES).
KINDLE_IMAGE_BYTES = 5 * 1024 * 1024
#: KDP's cover is 1:1.6, height to width; this much either way passes.
KINDLE_COVER_RATIO = (1.5, 1.7)
#: CSS Kindle drops or misreads: viewport units, positioning, negative
#: margins and indents, and the first-letter and first-line pseudo-elements.
KINDLE_CSS_RULES = (
    (re.compile(r"\b\d+(?:\.\d+)?v(?:h|w|min|max)\b"), "viewport units (vh, vw)"),
    (re.compile(r"\bposition\s*:\s*(?:absolute|fixed|sticky)"), "absolute or fixed positioning"),
    (re.compile(r"\b(?:margin|padding|text-indent)(?:-[a-z]+)?\s*:[^;}]*-\d"), "negative margins or indents"),
    (re.compile(r"::?first-(?:letter|line)\b"), "::first-letter or ::first-line"),
)
EPUBCHECK_TIMEOUT_S = 180


def _problem(level: str, message: Text) -> dict[str, Any]:
    return {"level": level, "message": message}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def check_epub(data: bytes, kindle: bool = False) -> list[dict[str, Any]]:
    """The structural problems in the EPUB ``data``, errors and warnings,
    each a ``Text`` to say in the reader's language; [] for a sound file."""
    problems: list[dict[str, Any]] = []
    error = lambda message: problems.append(_problem("error", message))  # noqa: E731
    warning = lambda message: problems.append(_problem("warning", message))  # noqa: E731
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [_problem("error", Text("The e-book is not a readable ZIP file."))]
    with archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        # The Open Container Format: the mimetype first, stored, exact.
        first = entries[0] if entries else None
        if first is None or first.filename != "mimetype":
            error(Text("The mimetype file must be the first file in the e-book."))
        else:
            if first.compress_type != zipfile.ZIP_STORED:
                error(Text("The mimetype file must be stored without compression."))
            if first.extra:
                error(Text("The mimetype file must have no extra ZIP fields."))
            if archive.read(first) != b"application/epub+zip":
                error(Text("The mimetype file must hold exactly application/epub+zip."))
        if len(names) != len(entries):
            error(Text("The e-book holds two files with the same name."))
        if "META-INF/container.xml" not in names:
            error(Text("META-INF/container.xml is missing."))
            return problems
        container = _xml(archive, "META-INF/container.xml", error)
        if container is None:
            return problems
        rootfile = container.find(f".//{{{CONTAINER_NS}}}rootfile")
        opf_path = rootfile.get("full-path", "") if rootfile is not None else ""
        if not opf_path or opf_path not in names:
            error(Text("container.xml does not name a package document that is in the e-book."))
            return problems
        if rootfile.get("media-type") != "application/oebps-package+xml":
            error(Text("container.xml must give the package document's media type."))
        package = _xml(archive, opf_path, error)
        if package is None:
            return problems
        base = posixpath.dirname(opf_path)
        _check_package(package, problems)

        # The manifest: unique ids, files that exist, every file listed.
        items: dict[str, dict[str, str]] = {}
        by_path: dict[str, dict[str, str]] = {}
        listed: list[dict[str, str]] = []
        for item in package.iter(f"{{{OPF_NS}}}item"):
            ident, href = item.get("id", ""), item.get("href", "")
            if ident in items:
                error(Text("Two manifest items share the id {id}.", id=ident))
            path = posixpath.normpath(posixpath.join(base, unquote(href)))
            if path not in names:
                error(Text("The manifest lists {file}, which is not in the e-book.", file=href))
            if path in by_path:
                error(Text("The manifest lists {file} twice.", file=href))
            row = {"id": ident, "path": path, "type": item.get("media-type", ""),
                   "properties": item.get("properties", "")}
            items.setdefault(ident, row)
            by_path.setdefault(path, row)
            listed.append(row)
        for name in sorted(names - set(by_path) - {"mimetype", opf_path}):
            if not name.startswith("META-INF/") and not name.endswith("/"):
                error(Text("{file} is in the e-book but not in its manifest.", file=name))
        navs = [row for row in listed if "nav" in row["properties"].split()]
        if len(navs) != 1:
            error(Text("The e-book must have exactly one navigation document."))
        covers = [row for row in listed if "cover-image" in row["properties"].split()]
        if len(covers) > 1:
            error(Text("Only one picture may be the cover."))

        # The spine: manifest items, once each, pages a reader can open.
        spine = package.find(f"{{{OPF_NS}}}spine")
        refs = [ref.get("idref", "") for ref in spine.iter(f"{{{OPF_NS}}}itemref")] if spine is not None else []
        if not refs:
            error(Text("The reading order (spine) is empty."))
        for ref in refs:
            if ref not in items:
                error(Text("The reading order names {id}, which is not in the manifest.", id=ref))
            elif items[ref]["type"] != "application/xhtml+xml":
                error(Text("The reading order holds {file}, which is not an XHTML page.", file=items[ref]["path"]))
        if len(set(refs)) != len(refs):
            error(Text("The reading order lists a page twice."))
        toc = spine.get("toc") if spine is not None else None
        if toc and (toc not in items or items[toc]["type"] != "application/x-dtbncx+xml"):
            error(Text("The spine's toc does not name the NCX contents."))
        if not toc:
            warning(Text("The e-book has no NCX contents for older readers."))

        # Every XHTML page: well-formed, unique ids, links and pictures that land.
        ids_by_page: dict[str, set[str]] = {}
        links: list[tuple[str, str]] = []
        for row in listed:
            if row["type"] != "application/xhtml+xml" or row["path"] not in names or row["path"] in ids_by_page:
                continue
            page = _xml(archive, row["path"], error)
            if page is None:
                continue
            seen: set[str] = set()
            for element in page.iter():
                ident = element.get("id")
                if ident is None:
                    continue
                if ident in seen:
                    error(Text("{file} uses the id {id} twice.", file=row["path"], id=ident))
                seen.add(ident)
            ids_by_page[row["path"]] = seen
            folder = posixpath.dirname(row["path"])
            for element in page.iter(f"{{{XHTML_NS}}}img"):
                src = element.get("src", "")
                target = posixpath.normpath(posixpath.join(folder, unquote(src)))
                if target not in by_path:
                    error(Text("{file} shows the picture {picture}, which is not in the manifest.",
                               file=row["path"], picture=src))
                if element.get("alt") is None:
                    warning(Text("A picture in {file} has no text for readers who cannot see it.", file=row["path"]))
            for element in page.iter(f"{{{XHTML_NS}}}a"):
                href = element.get("href", "")
                if href and not urlsplit(href).scheme:
                    links.append((row["path"], href))
            if row in navs and not any(_local(nav.tag) == "nav" and nav.get(f"{{{EPUB_NS}}}type") == "toc"
                                       for nav in page.iter(f"{{{XHTML_NS}}}nav")):
                error(Text("The navigation document has no contents list."))
        for page_path, href in links:
            target, _hash, fragment = href.partition("#")
            path = posixpath.normpath(posixpath.join(posixpath.dirname(page_path), unquote(target))) if target else page_path
            if path not in by_path:
                error(Text("{file} links to {target}, which is not in the e-book.", file=page_path, target=href))
            elif fragment and path in ids_by_page and fragment not in ids_by_page[path]:
                error(Text("{file} links to {target}, which is not on that page.", file=page_path, target=href))
        ncx = items.get(toc or "")
        if ncx and ncx["path"] in names:
            _xml(archive, ncx["path"], error)
        if kindle:
            _check_kindle(archive, items, covers, problems)
    return problems


def _xml(archive: zipfile.ZipFile, name: str, error) -> ET.Element | None:
    """The file ``name`` parsed as XML, or None after saying why it is not."""
    try:
        return ET.fromstring(archive.read(name))
    except ET.ParseError as exc:
        error(Text("{file} is not well-formed XML: {reason}", file=name, reason=str(exc)))
    except KeyError:
        error(Text("{file} is missing.", file=name))
    return None


def _check_package(package: ET.Element, problems: list[dict[str, Any]]) -> None:
    """The package document's version and the metadata every EPUB needs."""
    if _local(package.tag) != "package" or package.get("version") != "3.0":
        problems.append(_problem("error", Text("The package document must be an EPUB 3 package (version 3.0).")))
    metadata = package.find(f"{{{OPF_NS}}}metadata")
    if metadata is None:
        problems.append(_problem("error", Text("The package document has no metadata.")))
        return
    unique = package.get("unique-identifier", "")
    if not any(row.get("id") == unique and (row.text or "").strip() for row in metadata.iter(f"{{{DC_NS}}}identifier")):
        problems.append(_problem("error", Text("The package's unique identifier is missing.")))
    for tag, message in (("title", Text("The e-book has no title.")), ("language", Text("The e-book has no language."))):
        if not any((row.text or "").strip() for row in metadata.iter(f"{{{DC_NS}}}{tag}")):
            problems.append(_problem("error", message))
    modified = [row.text or "" for row in metadata.iter(f"{{{OPF_NS}}}meta") if row.get("property") == "dcterms:modified"]
    if len(modified) != 1 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", modified[0].strip()):
        problems.append(_problem("error", Text("The e-book needs one modified date (dcterms:modified).")))


def _check_kindle(archive: zipfile.ZipFile, items: dict[str, dict[str, str]], covers: list[dict[str, str]],
                  problems: list[dict[str, Any]]) -> None:
    """Amazon KDP's ingestion rules on top of EPUB's."""
    from PIL import Image
    for row in items.values():
        if row["type"].startswith("image/") and archive.getinfo(row["path"]).file_size > KINDLE_IMAGE_BYTES:
            problems.append(_problem("error", Text("{file} is larger than Kindle's 5 MB for a picture.", file=row["path"])))
        if row["type"] == "text/css":
            css = re.sub(r"/\*.*?\*/", "", archive.read(row["path"]).decode("utf-8", "replace"), flags=re.S)
            for pattern, what in KINDLE_CSS_RULES:
                if pattern.search(css):
                    problems.append(_problem("error", Text("{file} uses CSS Kindle does not support: {what}.",
                                                           file=row["path"], what=what)))
        if row["type"].startswith("font/") and re.search(r"variable", row["path"], re.I):
            problems.append(_problem("warning", Text("{file} is a variable font, which Kindle cannot use.", file=row["path"])))
    if not covers:
        problems.append(_problem("warning", Text("The e-book has no cover; KDP asks for one, uploaded or in the book.")))
        return
    with Image.open(io.BytesIO(archive.read(covers[0]["path"]))) as image:
        width, height = image.size
    low, high = KINDLE_COVER_RATIO
    if not low <= height / max(1, width) <= high:
        problems.append(_problem("warning", Text("The cover is {width} × {height}; Kindle's covers are 1:1.6, such as 1600 × 2560.",
                                                 width=width, height=height)))


def run_epubcheck(data: bytes) -> dict[str, Any]:
    """The W3C ``epubcheck`` on ``data`` when it is installed: its state
    ("passed", "failed", "unavailable" or "error") and its error messages."""
    program = shutil.which("epubcheck")
    if not program:
        return {"state": "unavailable", "messages": []}
    with tempfile.TemporaryDirectory(prefix="cartovox-epubcheck-") as folder:
        book = os.path.join(folder, "book.epub")
        report = os.path.join(folder, "report.json")
        with open(book, "wb") as handle:
            handle.write(data)
        try:
            subprocess.run([program, book, "--json", report], capture_output=True, timeout=EPUBCHECK_TIMEOUT_S,
                           check=False)
            with open(report, encoding="utf-8") as handle:
                found = json.load(handle)
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"state": "error", "messages": []}
    messages = [f"{row.get('ID', '')}: {row.get('message', '')}" for row in found.get("messages") or []
                if row.get("severity") in ("FATAL", "ERROR")]
    return {"state": "failed" if messages else "passed", "messages": messages[:50]}


def ebook_report(world_dir: str, book: Any, fmt: Any, preset: Any = None, lang: Any = None) -> dict[str, Any]:
    """Build the book's e-book as the download would and check it: the
    problems in the reader's language, and what epubcheck said."""
    from .base import ManuscriptError
    from .export import export_book
    from ..ui_text import language
    code = language(lang)
    result = export_book(world_dir, book, fmt or None, preset or None, lang)
    if result["format"] not in ("epub", "kindle"):
        raise ManuscriptError("Only an EPUB or a Kindle e-book can be checked")
    with open(result["path"], "rb") as handle:
        data = handle.read()
    kindle = result["format"] == "kindle"
    problems = check_epub(data, kindle)
    epubcheck = run_epubcheck(data)
    rows = [{"level": row["level"], "message": say(row["message"], code)} for row in problems]
    rows += [{"level": "error", "message": "epubcheck " + message} for message in epubcheck["messages"]]
    notes = {"unavailable": Text("epubcheck isn't installed on this computer, so only CartoVox's own check ran."),
             "error": Text("epubcheck could not be run, so only CartoVox's own check ran."),
             "passed": Text("epubcheck found no errors."),
             "failed": Text("epubcheck found errors.")}
    return {"format": "kindle" if kindle else "epub", "file": result["download_name"], "bytes": len(data),
            "problems": rows, "errors": sum(row["level"] == "error" for row in rows),
            "warnings": sum(row["level"] == "warning" for row in rows),
            "epubcheck": epubcheck["state"], "epubcheck_note": say(notes[epubcheck["state"]], code)}
