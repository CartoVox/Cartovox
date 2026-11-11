"""A Scrivener project (.scriv) read straight from its binder.

Scrivener keeps a book as a folder: an XML binder (``<name>.scrivx``) that
orders every chapter and scene, and one RTF file per document beside it. The
writing import used to take only what Scrivener *exports* -- one long RTF or
DOCX whose chapter breaks then had to be guessed back from headings -- and an
author who chose their actual project was refused. The binder already says
where every chapter begins, what each scene is called and what its synopsis
reads, so this module reads that instead of guessing.

The project reaches the server in one of two shapes, both reduced here to a
mapping of project-relative paths to bytes:

* a zip of the ``.scriv`` folder -- what WebKit uploads when a macOS author
  picks the package in a file dialog, and what anyone can make by hand;
* the project's files picked as a folder (Windows keeps ``.scriv`` as a plain
  folder), sent as a list and zipped here so the original is kept whole.

Two layouts exist. Scrivener 3 (macOS and Windows) names documents by UUID
under ``Files/Data/<uuid>/content.rtf``; Scrivener 2 and Scrivener 1 for
Windows number them under ``Files/Docs/<id>.rtf``. Both are read.

Only the Draft (the "Manuscript" folder) becomes the book's chapters, and a
document the author has excluded from compile is left out, as Scrivener's own
compile would leave it out. The Research folder becomes the book's research
shelf (world/manuscript/research.py): its text documents as clippings, its
pictures and PDFs as they are. Trash stays behind.
"""

from __future__ import annotations

import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable, Iterable, Mapping, Sequence

#: Entries and bytes a project may unpack to. A long novel with years of
#: snapshots is a few thousand entries and tens of megabytes of text; media
#: is never read, only skipped.
MAX_PROJECT_ENTRIES = 50_000
MAX_READ_BYTES = 512 * 1024 * 1024
MAX_EXPANSION_RATIO = 400
MAX_BINDER_BYTES = 64 * 1024 * 1024
#: The manuscript's own scene ceiling (world.manuscript.scenes.MAX_SCENES).
MAX_SCENES_PER_CHAPTER = 400

_SCRIVX = re.compile(r"\.scrivx$", re.IGNORECASE)
# Only these are ever read: the binder, and each document's text, synopsis
# and notes in either layout.
_WANTED = re.compile(
    r"(?:^|/)(?:[^/]+\.scrivx"
    r"|Files/Data/[^/]+/(?:content\.rtf|synopsis\.txt|notes\.rtf)"
    r"|Files/Docs/\d+(?:\.rtf|_synopsis\.txt|_notes\.rtf)"
    # A Research folder's pictures and PDFs, for the book's research shelf.
    r"|Files/Data/[^/]+/content\.(?:png|jpe?g|gif|webp|pdf)"
    r"|Files/Docs/\d+\.(?:png|jpe?g|gif|webp|pdf))$",
    re.IGNORECASE)
#: The research a project may bring, as the shelf holds at most.
MAX_RESEARCH_ITEMS = 200
_RESEARCH_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf")
# Inline annotations are the author's notes to themselves inside the prose;
# they are not the book.
_INLINE_ANNOTATION = re.compile(r"\{\\Scrv_annot.*?\\end_Scrv_annot\s*\}", re.DOTALL)
_GENERIC_CHAPTER = re.compile(r"^(?:chapter|new folder|untitled(?: folder)?)$", re.IGNORECASE)


def is_project_name(filename: str) -> bool:
    """True for a zipped project: ``Novel.scriv.zip``, or any ``.zip``."""
    return str(filename or "").lower().endswith(".zip")


def wanted_path(path: str) -> bool:
    """Whether a file inside a project is one the import reads."""
    return bool(_WANTED.search(str(path or "").replace("\\", "/")))


def files_from_zip(raw: bytes) -> dict[str, bytes]:
    """The binder and document files of the project inside ``raw``.

    Paths come back relative to the ``.scriv`` folder however deep the zip
    put it, so ``Novel.scriv/Novel.scrivx`` and a zip made from inside the
    folder read the same.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise ValueError("That zip file could not be opened") from exc
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_PROJECT_ENTRIES:
            raise ValueError("That Scrivener project has too many files to import")
        # Windows' Compress-Archive writes its paths with backslashes, which
        # the zip format does not allow and Python leaves as they are.
        names = {id(entry): entry.filename.replace("\\", "/") for entry in entries}
        binders = [entry for entry in entries
                   if not entry.is_dir() and _SCRIVX.search(names[id(entry)])
                   and "__MACOSX" not in names[id(entry)]]
        if not binders:
            raise ValueError(
                "No Scrivener project was found in that zip. Zip the whole "
                ".scriv folder, or choose the project itself")
        binder = min(binders, key=lambda entry: names[id(entry)].count("/"))
        root = posixpath.dirname(names[id(binder)])
        prefix = f"{root}/" if root else ""
        files: dict[str, bytes] = {}
        total = 0
        for entry in entries:
            name = names[id(entry)]
            if entry.is_dir() or not name.startswith(prefix) or "__MACOSX" in name:
                continue
            relative = name[len(prefix):]
            if relative.count("/") > 3 or not wanted_path(relative):
                continue
            if entry.file_size > MAX_BINDER_BYTES:
                raise ValueError(f"{relative} is too large to import")
            if entry.compress_size and entry.file_size / entry.compress_size > MAX_EXPANSION_RATIO:
                raise ValueError("That zip does not look like a Scrivener project")
            total += entry.file_size
            if total > MAX_READ_BYTES:
                raise ValueError("That Scrivener project is too large to import")
            files[relative] = archive.read(entry)
    return files


def zip_files(files: Mapping[str, bytes], folder: str) -> bytes:
    """The project's files as one zip, kept as the import's original."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.writestr(posixpath.join(folder, path), files[path])
    return buffer.getvalue()


def files_from_list(rows: Sequence[Mapping[str, Any]],
                    decode: Callable[[str], bytes]) -> tuple[dict[str, bytes], str]:
    """``[{path, data_url}]`` from a picked folder, and the project's name.

    Each path is as the browser reports it (``Novel.scriv/Files/Data/…``).
    Only files the import reads are kept; the rest were never sent.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("Choose a Scrivener project folder to import")
    if len(rows) > MAX_PROJECT_ENTRIES:
        raise ValueError("That Scrivener project has too many files to import")
    picked: dict[str, bytes] = {}
    total = 0
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("Each project file needs a path and its data")
        path = str(row.get("path") or "").replace("\\", "/").lstrip("/")
        parts = [part for part in path.split("/") if part]
        if not parts or any(part in {".", ".."} for part in parts):
            raise ValueError("A project file has an unusable path")
        data = decode(str(row.get("data_url") or ""))
        total += len(data)
        if total > MAX_READ_BYTES:
            raise ValueError("That Scrivener project is too large to import")
        picked["/".join(parts)] = data
    binders = sorted((path for path in picked if _SCRIVX.search(path)),
                     key=lambda path: path.count("/"))
    if not binders:
        raise ValueError(
            "That folder is not a Scrivener project: it has no .scrivx binder. "
            "Choose the .scriv folder itself")
    root = posixpath.dirname(binders[0])
    prefix = f"{root}/" if root else ""
    files = {path[len(prefix):]: data for path, data in picked.items()
             if path.startswith(prefix) and wanted_path(path[len(prefix):])}
    folder = posixpath.basename(root) or posixpath.splitext(posixpath.basename(binders[0]))[0] + ".scriv"
    return files, folder


# ---------------------------------------------------------------------------
# The binder
# ---------------------------------------------------------------------------

class _Item:
    __slots__ = ("key", "kind", "title", "included", "children")

    def __init__(self, key: str, kind: str, title: str, included: bool,
                 children: list["_Item"]):
        self.key, self.kind, self.title = key, kind, title
        self.included, self.children = included, children


def _item(node: ET.Element) -> _Item:
    key = node.get("UUID") or node.get("ID") or ""
    kind = node.get("Type") or ""
    title = " ".join((node.findtext("Title") or "").split())
    compile_flag = (node.findtext("MetaData/IncludeInCompile")
                    or node.findtext("IncludeInCompile") or "").strip().lower()
    children_node = node.find("Children")
    children = ([_item(child) for child in children_node.findall("BinderItem")]
                if children_node is not None else [])
    return _Item(key, kind, title, compile_flag != "no", children)


def _draft(binder_xml: bytes) -> _Item:
    if len(binder_xml) > MAX_BINDER_BYTES:
        raise ValueError("The Scrivener binder is too large to import")
    try:
        root = ET.fromstring(binder_xml)
    except ET.ParseError as exc:
        raise ValueError("The Scrivener binder (.scrivx) could not be read") from exc
    binder = root.find("Binder")
    if binder is None:
        raise ValueError("The Scrivener binder (.scrivx) has no binder in it")
    for node in binder.findall("BinderItem"):
        if node.get("Type") == "DraftFolder":
            return _item(node)
    raise ValueError("The Scrivener project has no Draft (Manuscript) folder")


class _Documents:
    """Text, synopsis and notes of a binder item, in either layout."""

    def __init__(self, files: Mapping[str, bytes], rtf_to_markdown: Callable[[bytes], str]):
        self._files = {path.lower(): data for path, data in files.items()}
        self._rtf = rtf_to_markdown

    def _raw(self, key: str, modern: str, legacy: str) -> bytes | None:
        if not key:
            return None
        return (self._files.get(f"files/data/{key}/{modern}".lower())
                or self._files.get(f"files/docs/{key}{legacy}".lower()))

    def text(self, key: str) -> str:
        raw = self._raw(key, "content.rtf", ".rtf")
        return self._markdown(raw)

    def notes(self, key: str) -> str:
        return self._markdown(self._raw(key, "notes.rtf", "_notes.rtf"))

    def synopsis(self, key: str) -> str:
        raw = self._raw(key, "synopsis.txt", "_synopsis.txt")
        if not raw:
            return ""
        return raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").strip()

    def _markdown(self, raw: bytes | None) -> str:
        if not raw:
            return ""
        source = raw.decode("latin-1")
        source = _INLINE_ANNOTATION.sub("", source)
        return self._rtf(source.encode("latin-1")).strip()


def _holds_text(item: _Item, documents: _Documents) -> bool:
    """A folder holds its chapter's text directly, or only other folders."""
    if documents.text(item.key):
        return True
    return any(child.included and child.kind != "Folder" for child in item.children)


def _pieces(item: _Item) -> Iterable[_Item]:
    """The item and every included descendant, in binder order."""
    yield item
    for child in item.children:
        if child.included:
            yield from _pieces(child)


def _chapter(item: _Item, number: int, documents: _Documents,
             scene_marker: Callable[[str], str]) -> dict[str, Any]:
    title = item.title
    if not title or _GENERIC_CHAPTER.match(title):
        title = f"Chapter {number}"
    blocks: list[str] = []
    scenes: list[dict[str, Any]] = []
    breaks = 0
    for piece in _pieces(item):
        if piece.kind not in {"Text", "Folder"}:
            continue
        text = documents.text(piece.key)
        if not text:
            continue
        scene_id = "open"
        if blocks:
            # Past the manuscript's scene ceiling the text still arrives,
            # joined to the scene before it rather than lost.
            if breaks >= MAX_SCENES_PER_CHAPTER - 1:
                blocks.append(text)
                continue
            breaks += 1
            scene_id = f"s{breaks + 1}"
            blocks.append(scene_marker(scene_id))
        blocks.append(text)
        # The chapter's own text opens it untitled; each document inside is
        # a scene that keeps its binder title and synopsis.
        if piece is not item:
            row = {"id": scene_id, "title": piece.title,
                   "summary": documents.synopsis(piece.key)}
            if row["title"] or row["summary"]:
                scenes.append(row)
    return {
        "title": title,
        "markdown": "\n\n".join(blocks).strip() + "\n",
        "synopsis": documents.synopsis(item.key),
        "notes": documents.notes(item.key),
        "scenes": scenes,
    }


def read_research(files: Mapping[str, bytes], *,
                  rtf_to_markdown: Callable[[bytes], str]) -> list[dict[str, Any]]:
    """The Research folder's items in binder order: ``{title, text}`` for a
    text document, ``{title, name, data}`` (base64) for a picture or PDF.
    Anything else in it (a web archive, a movie) is left behind."""
    import base64
    binders = sorted((path for path in files if _SCRIVX.search(path)),
                     key=lambda path: path.count("/"))
    if not binders:
        return []
    try:
        root = ET.fromstring(files[binders[0]])
    except ET.ParseError:
        return []
    folder = next((node for node in root.findall("Binder/BinderItem")
                   if node.get("Type") == "ResearchFolder"), None)
    if folder is None:
        return []
    documents = _Documents(files, rtf_to_markdown)
    lowered = {path.lower(): data for path, data in files.items()}
    out: list[dict[str, Any]] = []

    def visit(item: _Item) -> None:
        for child in item.children:
            if len(out) >= MAX_RESEARCH_ITEMS:
                return
            title = child.title or "Research"
            text = documents.text(child.key) if child.kind == "Text" else ""
            if text:
                out.append({"title": title, "text": text})
            else:
                for extension in _RESEARCH_EXTENSIONS:
                    data = (lowered.get(f"files/data/{child.key}/content{extension}".lower())
                            or lowered.get(f"files/docs/{child.key}{extension}".lower()))
                    if data:
                        out.append({"title": title, "name": f"{title}{extension}",
                                    "data": base64.b64encode(data).decode("ascii")})
                        break
            visit(child)

    visit(_item(folder))
    return out


def read_project(files: Mapping[str, bytes], *,
                 rtf_to_markdown: Callable[[bytes], str],
                 scene_marker: Callable[[str], str]) -> list[dict[str, Any]]:
    """The Draft as ordered chapters: ``{title, markdown, synopsis, notes, scenes, part}``.

    A chapter is whatever in the Draft holds writing directly: a text
    document, or a folder with text in it or text documents inside it.
    A folder holding only folders is a part, and its chapters follow in
    order; the first of them carries the part's title as ``part``. Everything inside a chapter -- its scenes, and any sub-folders --
    is joined in binder order with a scene break before each new document.
    """
    binders = sorted((path for path in files if _SCRIVX.search(path)),
                     key=lambda path: path.count("/"))
    if not binders:
        raise ValueError("The Scrivener project has no .scrivx binder")
    draft = _draft(files[binders[0]])
    documents = _Documents(files, rtf_to_markdown)
    chapters: list[dict[str, Any]] = []
    # The title of the Part folder just entered, for the first chapter in it.
    opening = {"part": ""}

    def visit(folder: _Item) -> None:
        for child in folder.children:
            if not child.included or child.kind not in {"Text", "Folder"}:
                continue
            if child.kind == "Text" or _holds_text(child, documents):
                chapter = _chapter(child, len(chapters) + 1, documents, scene_marker)
                if chapter["markdown"].strip():
                    if opening["part"]:
                        chapter["part"] = opening["part"]
                        opening["part"] = ""
                    chapters.append(chapter)
            else:
                # A folder of folders inside a Part (an act, say) is not a
                # Part of its own: the outer title is the one a book prints.
                opening["part"] = opening["part"] or child.title
                visit(child)

    visit(draft)
    if not chapters:
        raise ValueError("The Scrivener project's Draft has no writing in it yet")
    return chapters
