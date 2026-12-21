"""The licence documents this build ships, and how they are presented.

``studio_routes/read.py`` serves them over ``GET /api/legal`` so the
licence, the artwork licence and the third-party notices stay readable for
as long as the build is installed. CartoVox is free software under the GNU
Affero General Public License, version 3 or later (LICENSE); its own
artwork and data are under CC BY 4.0 (LICENSE-ASSETS.md).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from world.paths import resource_path


# Display name and filename for each document a user may read.
LEGAL_DOCUMENTS: dict[str, tuple[str, str]] = {
    "licence": ("LICENSE", "GNU Affero General Public License, version 3"),
    "assets": ("LICENSE-ASSETS.md", "Artwork and data licence"),
    "trademarks": ("TRADEMARKS.md", "Trademarks"),
    "third-party-notices": ("THIRD-PARTY-NOTICES.md", "Third-party notices"),
}
DEFAULT_DOCUMENT = "licence"
MAX_LEGAL_BYTES = 1024 * 1024

# Shown only when a bundled document cannot be read.
UNAVAILABLE = (
    "The licence could not be read from this installation. It is the GNU "
    "Affero General Public License, version 3 or later: "
    "https://www.gnu.org/licenses/agpl-3.0.html"
)

_HEADING = re.compile(r"^(#{1,6})\s+", re.MULTILINE)


def plain_terms(markdown_text: str) -> str:
    """Strip the presentation markers a plain-text reader would see as noise.

    The documents are shown in a <pre>, so a reader must not see ``**`` or
    ``##``.  Only marker characters are removed: no line is dropped and no
    word is changed.
    """
    text = _HEADING.sub("", markdown_text)
    text = text.replace("**", "")
    # Markdown blockquote markers add nothing in a <pre>.
    return re.sub(r"^> ?", "", text, flags=re.MULTILINE)


def document_names() -> list[dict[str, str]]:
    """Return the readable documents in a stable order, for menus and tests."""
    return [
        {"document": key, "title": title}
        for key, (_filename, title) in LEGAL_DOCUMENTS.items()
    ]


def resolve(name: str) -> Optional[tuple[str, str]]:
    """Return ``(filename, title)`` for a document key, or None if unknown."""
    entry = LEGAL_DOCUMENTS.get(str(name or "").strip().lower())
    return entry if entry else None


def read_document(name: str = DEFAULT_DOCUMENT) -> Optional[str]:
    """Return one bundled document as plain text, or None if unreadable."""
    entry = resolve(name)
    if entry is None:
        return None
    filename, _title = entry
    try:
        path = resource_path(filename)
        if not path.is_file() or path.stat().st_size > MAX_LEGAL_BYTES:
            return None
        return plain_terms(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def payload(name: str = DEFAULT_DOCUMENT) -> Optional[dict]:
    """Return the JSON shape the route serves."""
    entry = resolve(name)
    if entry is None:
        return None
    key = str(name or "").strip().lower() or DEFAULT_DOCUMENT
    filename, title = entry
    text = read_document(key)
    if text is None:
        return None
    return {
        "document": key,
        "filename": filename,
        "title": title,
        "text": text,
        "documents": document_names(),
    }


def licence_path() -> Path:
    """Absolute path of the bundled licence, for packaging checks."""
    return resource_path(LEGAL_DOCUMENTS[DEFAULT_DOCUMENT][0])
