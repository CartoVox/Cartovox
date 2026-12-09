"""What a downloaded file is called: a name every desktop keeps, ending in
the extension its content needs.

A tester's downloads arrived with no extension, so a map would not open
until they renamed it ``.jpg`` by hand. A name can lose its extension in
three places, and each one asks this module:

* the server's ``Content-Disposition`` (studio.py ``_send_file``);
* the page's ``a[download]`` name (``downloadName`` in
  web/shared-helpers.js, which keeps the same table);
* the desktop window's save dialog, where an author who types a new name
  types it without the extension, and where Qt names a download from its
  address (desktop/downloads.py).

The rule is one function, :func:`download_name`: a name that already ends
in an extension this table knows keeps it, whatever it is -- an author who
typed ``map.jpg`` meant it, and ``scene.atlas-scene`` is the app's own --
and any other name gets the extension of its content type. Nothing is
renamed from one known extension to another.
"""

from __future__ import annotations

import re
import unicodedata

from .windows_safe import windows_safe_name


#: Each extension the app writes or reads back, with the content type it is
#: sent as. The first extension listed for a content type is the one a name
#: without an extension is given; a type of None is an extension the app
#: keeps but never gives. web/shared-helpers.js holds the same table.
FILE_TYPES = (
    ("png", "image/png"),
    ("jpg", "image/jpeg"),
    ("jpeg", "image/jpeg"),
    ("webp", "image/webp"),
    ("gif", "image/gif"),
    ("bmp", "image/bmp"),
    ("tif", "image/tiff"),
    ("tiff", "image/tiff"),
    ("svg", "image/svg+xml"),
    ("pdf", "application/pdf"),
    ("json", "application/json"),
    ("geojson", "application/geo+json"),
    ("zip", "application/zip"),
    ("cartovox", "application/zip"),
    ("atlas-scene", "application/zip"),
    ("atlas-scene-tree", "application/zip"),
    ("cvxshare", "application/zip"),
    ("cvxprofile", "application/json"),
    ("md", "text/markdown"),
    ("txt", "text/plain"),
    ("gpl", "text/plain"),
    ("csv", "text/csv"),
    ("tsv", "text/tab-separated-values"),
    ("html", "text/html"),
    ("htm", "text/html"),
    ("docx",
     "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("xlsx",
     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("epub", "application/epub+zip"),
    ("rtf", "application/rtf"),
    ("opml", "text/x-opml"),
    ("kml", "application/vnd.google-earth.kml+xml"),
    ("gpx", "application/gpx+xml"),
    ("gpkg", "application/geopackage+sqlite3"),
    ("mbtiles", "application/x-sqlite3"),
    ("stl", "model/stl"),
    ("glb", "model/gltf-binary"),
    ("obj", "model/obj"),
    # Sent as application/octet-stream, which says nothing about a name.
    ("npz", None),
    # A Universal VTT map is JSON under a name of its own (world/vtt_export.py).
    ("dd2vtt", None),
    # A Fantasy Grounds Unity module is a ZIP archive under .mod (world/vtt_exporters.py).
    ("mod", None),
    # A style pack is a ZIP archive under .cvxstyle (world/style_packs.py);
    # without it here the page saved "Vellmora.cvxstyle.zip".
    ("cvxstyle", None),
    ("mp4", "video/mp4"),
    ("webm", "video/webm"),
)

#: Other spellings of the same content types: what a platform's own table
#: (Python's ``mimetypes`` reads the Windows registry) or a browser may say.
TYPE_ALIASES = {
    "application/x-zip-compressed": "application/zip",
    "application/x-zip": "application/zip",
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
    "image/x-png": "image/png",
    "image/x-ms-bmp": "image/bmp",
    "text/x-markdown": "text/markdown",
    "application/geojson": "application/geo+json",
    "application/vnd.geo+json": "application/geo+json",
    "application/x-pdf": "application/pdf",
    "application/sla": "model/stl",
}

KNOWN_EXTENSIONS = frozenset(extension for extension, _type in FILE_TYPES)

#: An extension is short and plain: ``1.5x`` and ``40.5° E`` have none.
_EXTENSION = re.compile(r"[a-z0-9][a-z0-9-]{0,19}")

#: Long enough for any name the app makes, short enough that the Downloads
#: folder path stays inside Windows' 259 characters.
MAX_NAME = 180


def normal_type(content_type: str | None) -> str:
    """``image/png`` from ``Image/PNG; charset=binary``; aliases resolved."""
    plain = str(content_type or "").split(";", 1)[0].strip().lower()
    return TYPE_ALIASES.get(plain, plain)


def extension_for(content_type: str | None) -> str | None:
    """The extension a file of this content type is given, without its dot."""
    plain = normal_type(content_type)
    if not plain:
        return None
    return next((extension for extension, kind in FILE_TYPES if kind == plain), None)


def content_type_for(name: str) -> str | None:
    """The content type a name's extension says, when the table knows it."""
    extension = name_extension(name)
    return next((kind for known, kind in FILE_TYPES if known == extension), None)


def name_extension(name: str) -> str | None:
    """The extension a name ends in, lower case, when it is one this table
    knows: ``png`` for ``Map.PNG``, ``atlas-scene`` for ``a.atlas-scene``,
    and None for ``Map``, ``Map v1.5`` or ``40.5° E``."""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, extension = base.rpartition(".")
    extension = extension.lower()
    if not dot or not stem.strip(" .") or not _EXTENSION.fullmatch(extension):
        return None
    return extension if extension in KNOWN_EXTENSIONS else None


def clean_name(name: str) -> str:
    """A name every desktop keeps: no folders, no control characters, none
    of the characters Windows forbids, no trailing dot or space, and not a
    device name. Empty when nothing usable is left."""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(char for char in base
                   if unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Zl", "Zp"})
    base = re.sub(r"\s+", " ", base).strip(" .")
    return windows_safe_name(base).strip(" .")


def download_name(name: str | None, content_type: str | None = None, *,
                  fallback: str = "download") -> str:
    """The name a file is saved under: ``name`` made safe, with the extension
    its ``content_type`` needs when it does not already end in a known one.

    ``download_name("Ashen Reach - Relief", "image/png")`` is
    ``Ashen Reach - Relief.png``; ``download_name("map.jpg", "image/png")``
    stays ``map.jpg``; a content type the table does not know leaves the
    name as it is.
    """
    cleaned = clean_name(name or "") or clean_name(fallback) or "download"
    if name_extension(cleaned) is None:
        extension = extension_for(content_type)
        if extension:
            cleaned = f"{cleaned}.{extension}"
    if len(cleaned) > MAX_NAME:
        extension = name_extension(cleaned)
        tail = f".{extension}" if extension else ""
        cleaned = cleaned[:MAX_NAME - len(tail)].rstrip(" .") + tail
    return cleaned
