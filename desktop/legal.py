"""The licence documents this build ships, and how they are presented.

One reader, used by two surfaces that must never disagree:

* ``desktop/launcher.py`` shows the agreement on the first-run gate, before
  the local server exists, so consent is given before anything runs.
* ``studio_routes/read.py`` serves the same text over ``GET /api/legal`` so it
  stays readable for as long as the build is installed.

Both read the same files and apply the same plain-text transform.  Putting
this in one module is deliberate: a licence that reads one way at the gate and
another way in settings is a licence nobody can rely on.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from desktop.version import EULA_EFFECTIVE_DATE, EULA_VERSION
from world.paths import resource_path


# Display name and filename for each document a user may read. The EULA is the
# agreement; the notices are incorporated into it by reference, so a build that
# ships one without the other is incomplete.
LEGAL_DOCUMENTS: dict[str, tuple[str, str]] = {
    "eula": ("EULA.md", "End User License Agreement"),
    "third-party-notices": ("THIRD-PARTY-NOTICES.md", "Third-party notices"),
}
DEFAULT_DOCUMENT = "eula"
MAX_LEGAL_BYTES = 1024 * 1024

# Shown only when a bundled document cannot be read. A licence gate that
# silently presents no terms would record an acceptance nobody gave, so the
# fallback is a refusal, not an empty box.
UNAVAILABLE = (
    "The licence terms could not be read from this installation. Atlas Studio "
    "will not start until they can be shown. Reinstall the application, or "
    "tell the project owner which build you have."
)

_HEADING = re.compile(r"^(#{1,6})\s+", re.MULTILINE)


def plain_terms(markdown_text: str) -> str:
    """Strip the presentation markers a plain-text reader would see as noise.

    Both surfaces show the agreement in a <pre>, so a tester must not read
    ``**Licensor**`` or ``## 3. Restrictions``.  Only marker characters are
    removed: no line is dropped, no word is changed, and the numbering a clause
    depends on is untouched.  The text a tester accepts is therefore the whole
    document, in the same order, with the same wording.
    """
    text = _HEADING.sub("", markdown_text)
    text = text.replace("**", "")
    # Markdown blockquote and list markers add nothing in a <pre>, and the
    # agreement uses them only for the all-capitals warranty and liability
    # clauses, which read correctly without the caret.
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
    """Return the JSON shape both the route and the gate are built from."""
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
        "version": EULA_VERSION,
        "effective_date": EULA_EFFECTIVE_DATE,
        "text": text,
        "documents": document_names(),
    }


def eula_path() -> Path:
    """Absolute path of the bundled agreement, for packaging checks."""
    return resource_path(LEGAL_DOCUMENTS[DEFAULT_DOCUMENT][0])
