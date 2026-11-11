"""A book's planning vocabulary: colour labels, custom scene fields, saved
scene collections and character facts that change from chapter to chapter.

All of it lives in ``manuscript.json`` beside the chapters, never in the
prose, and each list is replaced whole by one ``set_planning`` command, so
the Outline's editors can send what they show. Chapters and scenes refer to
a label or a field by its id; an id whose entry was removed simply reads as
none, so removing a label never rewrites the chapters that wore it.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .base import ManuscriptError

#: Label colours by name; the stylesheet maps each to a theme colour
#: (web/manuscript-scenes.css `[data-colour]`), so a theme can reach them.
LABEL_COLOURS = ("red", "orange", "yellow", "green", "teal", "blue", "purple", "grey")
MAX_COLOUR_LABELS = 16
MAX_SCENE_FIELDS = 12
MAX_COLLECTIONS = 24
MAX_CHARACTER_FACTS = 600
MAX_NAME_CHARS = 60
MAX_VALUE_CHARS = 160
#: What a saved collection may filter on: the Outline's own filter fields.
COLLECTION_KEYS = ("text", "character", "place", "plotline", "colour", "status", "field", "field_value")

LABEL_ID_RE = re.compile(r"^l[0-9]{1,4}$")
FIELD_ID_RE = re.compile(r"^f[0-9]{1,4}$")
_COLLECTION_ID_RE = re.compile(r"^c[0-9]{1,4}$")
_FACT_ID_RE = re.compile(r"^k[0-9]{1,5}$")


def _text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _next_id(prefix: str, taken: set[str]) -> str:
    numbers = [int(ident[1:]) for ident in taken if ident[1:].isdigit()]
    return f"{prefix}{max(numbers + [0]) + 1}"


def _rows(value: Any, id_re: re.Pattern[str], prefix: str, limit: int, what: str,
          make, *, strict: bool) -> list[dict[str, Any]]:
    """Each row cleaned by ``make`` (``None`` drops it); a row without a
    usable id is given the next free one, so the client can add rows
    without numbering them."""
    if value is None:
        return []
    if not isinstance(value, list):
        if strict:
            raise ManuscriptError(f"{what} must be a list")
        return []
    rows: list[dict[str, Any]] = []
    taken = {str(row.get("id")) for row in value if isinstance(row, Mapping) and id_re.match(str(row.get("id") or ""))}
    seen: set[str] = set()
    for row in value:
        if not isinstance(row, Mapping):
            continue
        made = make(row)
        if made is None:
            continue
        ident = str(row.get("id") or "")
        if not id_re.match(ident) or ident in seen:
            ident = _next_id(prefix, taken | seen)
        seen.add(ident)
        rows.append({"id": ident, **made})
    if len(rows) > limit:
        if strict:
            raise ManuscriptError(f"A book keeps at most {limit} {what.lower()}")
        rows = rows[:limit]
    return rows


def _label(row: Mapping[str, Any]) -> dict[str, Any] | None:
    name = _text(row.get("name"), MAX_NAME_CHARS)
    if not name:
        return None
    colour = str(row.get("colour") or "").strip().lower()
    return {"name": name, "colour": colour if colour in LABEL_COLOURS else LABEL_COLOURS[0]}


def _field(row: Mapping[str, Any]) -> dict[str, Any] | None:
    name = _text(row.get("name"), MAX_NAME_CHARS)
    return {"name": name} if name else None


def _collection(row: Mapping[str, Any]) -> dict[str, Any] | None:
    name = _text(row.get("name"), MAX_NAME_CHARS)
    if not name:
        return None
    raw = row.get("filter") if isinstance(row.get("filter"), Mapping) else {}
    chosen = {key: _text(raw.get(key), MAX_VALUE_CHARS) for key in COLLECTION_KEYS}
    return {"name": name, "filter": {key: value for key, value in chosen.items() if value}}


def _fact(row: Mapping[str, Any]) -> dict[str, Any] | None:
    character = _text(row.get("character"), MAX_VALUE_CHARS)
    fact = _text(row.get("fact"), MAX_NAME_CHARS)
    start = _text(row.get("from"), 200)
    if not character or not fact or not start:
        return None
    return {"character": character, "fact": fact, "value": _text(row.get("value"), MAX_VALUE_CHARS),
            "from": start}


def normalise_planning(data: Mapping[str, Any] | None, *, strict: bool = False) -> dict[str, Any]:
    """The four planning lists of a manifest, each bounded and cleaned."""
    data = data if isinstance(data, Mapping) else {}
    return {
        "colour_labels": _rows(data.get("colour_labels"), LABEL_ID_RE, "l", MAX_COLOUR_LABELS,
                               "Colour labels", _label, strict=strict),
        "scene_fields": _rows(data.get("scene_fields"), FIELD_ID_RE, "f", MAX_SCENE_FIELDS,
                              "Scene fields", _field, strict=strict),
        "collections": _rows(data.get("collections"), _COLLECTION_ID_RE, "c", MAX_COLLECTIONS,
                             "Collections", _collection, strict=strict),
        "character_facts": _rows(data.get("character_facts"), _FACT_ID_RE, "k", MAX_CHARACTER_FACTS,
                                 "Character facts", _fact, strict=strict),
    }


PLANNING_KEYS = tuple(normalise_planning({}))


def clean_colour(value: Any) -> str:
    """A chapter's or scene's label id, or "" for none."""
    text = str(value or "").strip()
    return text if LABEL_ID_RE.match(text) else ""


def clean_scene_fields(value: Any, *, strict: bool = False) -> dict[str, str]:
    """A scene's values for the book's custom fields, keyed by field id;
    empty values are left out."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        if strict:
            raise ManuscriptError("Scene fields must be an object of field ids and values")
        return {}
    rows = {}
    for key, text in value.items():
        if not FIELD_ID_RE.match(str(key)):
            if strict:
                raise ManuscriptError("Scene field ids look like f1, f2…")
            continue
        cleaned = _text(text, MAX_VALUE_CHARS)
        if cleaned:
            rows[str(key)] = cleaned
    return dict(list(rows.items())[:MAX_SCENE_FIELDS * 4])


def set_planning(manifest: dict[str, Any], updates: Any) -> None:
    """Replace the planning lists ``updates`` names; the rest are kept.

    Character facts must start at a chapter of this book.
    """
    if not isinstance(updates, Mapping) or not any(key in updates for key in PLANNING_KEYS):
        raise ManuscriptError("Send colour_labels, scene_fields, collections or character_facts")
    cleaned = normalise_planning({key: updates[key] for key in PLANNING_KEYS if key in updates}, strict=True)
    if "character_facts" in updates:
        files = {row["file"] for row in manifest["chapters"]}
        if any(row["from"] not in files for row in cleaned["character_facts"]):
            raise ManuscriptError("A character fact must start at one of the book's chapters")
    for key in PLANNING_KEYS:
        if key in updates:
            manifest[key] = cleaned[key]


def facts_at(manifest: Mapping[str, Any], chapter: str) -> dict[str, dict[str, str]]:
    """Each character's facts as they stand at ``chapter``: for every
    character and fact, the value set at the latest chapter up to and
    including this one. An empty value clears an earlier one."""
    order = {row["file"]: index for index, row in enumerate(manifest.get("chapters") or [])}
    here = order.get(chapter)
    if here is None:
        return {}
    standing: dict[tuple[str, str], tuple[int, int, dict[str, Any]]] = {}
    for position, row in enumerate(manifest.get("character_facts") or []):
        at = order.get(row["from"])
        if at is None or at > here:
            continue
        key = (row["character"].casefold(), row["fact"].casefold())
        if key not in standing or (at, position) >= standing[key][:2]:
            standing[key] = (at, position, row)
    out: dict[str, dict[str, str]] = {}
    for _at, _position, row in sorted(standing.values(), key=lambda item: item[1]):
        if row["value"]:
            out.setdefault(row["character"], {})[row["fact"]] = row["value"]
    return out
