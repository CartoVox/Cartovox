"""A book's planning vocabulary: colour labels, custom scene fields, saved
scene collections, character facts that change from chapter to chapter and
each character's arc of beats.

All of it lives in ``manuscript.json`` beside the chapters, never in the
prose, and each list is replaced whole by one ``set_planning`` command, so
the Outline's editors can send what they show. Chapters and scenes refer to
a label or a field by its id; an id whose entry was removed simply reads as
none, so removing a label never rewrites the chapters that wore it.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Mapping

from .base import ManuscriptError

#: Label colours by name; the stylesheet maps each to a theme colour
#: (web/manuscript-scenes.css `[data-colour]`), so a theme can reach them.
LABEL_COLOURS = ("red", "orange", "yellow", "green", "teal", "blue", "purple", "grey")
MAX_COLOUR_LABELS = 16
MAX_SCENE_FIELDS = 12
MAX_COLLECTIONS = 24
MAX_CHARACTER_FACTS = 600
MAX_ARC_BEATS = 1_000
#: The beats an arc is made of, as Plottr and Campfire chart them: what the
#: character wants, what they need, a turning point, and how they stand at
#: a chapter.
ARC_KINDS = ("want", "need", "turn", "state")
MAX_BEAT_CHARS = 300
MAX_NAME_CHARS = 60
MAX_VALUE_CHARS = 160
#: What a saved collection may filter on: the Outline's own filter fields.
COLLECTION_KEYS = ("text", "character", "place", "plotline", "colour", "status", "field", "field_value")

LABEL_ID_RE = re.compile(r"^l[0-9]{1,4}$")
FIELD_ID_RE = re.compile(r"^f[0-9]{1,4}$")
_COLLECTION_ID_RE = re.compile(r"^c[0-9]{1,4}$")
_FACT_ID_RE = re.compile(r"^k[0-9]{1,5}$")
_BEAT_ID_RE = re.compile(r"^b[0-9]{1,5}$")
#: The corkboard: where the author has put each scene's card, keyed by
#: "<chapter uid>/<scene id>" (the chapter's own id, which a rename keeps),
#: in board pixels.
MAX_CORKBOARD_CARDS = 5_000
MAX_CORKBOARD_PX = 200_000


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
    """A scene field: its name, and ``scale`` when each scene rates it from
    1 to 10 (yWriter's scene ratings: tension, humour, pace), which the
    Outline's Ratings view draws across the book."""
    name = _text(row.get("name"), MAX_NAME_CHARS)
    if not name:
        return None
    return {"name": name, "scale": True} if row.get("scale") is True else {"name": name}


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


def _beat(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """One beat of a character's arc: its kind, its words, the chapter it
    belongs to and, when it is placed, the scene there (its scene id)."""
    character = _text(row.get("character"), MAX_VALUE_CHARS)
    chapter = _text(row.get("chapter"), 200)
    text = _text(row.get("text"), MAX_BEAT_CHARS)
    kind = str(row.get("kind") or "").strip().lower()
    if not character or not chapter or not text or kind not in ARC_KINDS:
        return None
    return {"character": character, "kind": kind, "text": text, "chapter": chapter,
            "scene": _text(row.get("scene"), 60)}


def _corkboard(value: Any, *, strict: bool) -> dict[str, list[int]]:
    """Each placed card's [x, y]; a card never placed is laid out by the
    board itself, so an unplaced or vanished scene needs no entry."""
    if value is None or value == []:
        return {}
    if not isinstance(value, Mapping):
        if strict:
            raise ManuscriptError("The corkboard must be an object of card keys and [x, y] places")
        return {}
    out: dict[str, list[int]] = {}
    for key, place in value.items():
        key = str(key)[:300]
        try:
            x, y = (max(0, min(MAX_CORKBOARD_PX, int(float(number)))) for number in place)
        except (TypeError, ValueError):
            if strict:
                raise ManuscriptError("A corkboard card's place is [x, y] in whole pixels") from None
            continue
        if "/" in key:
            out[key] = [x, y]
        if len(out) >= MAX_CORKBOARD_CARDS:
            break
    return out


def normalise_planning(data: Mapping[str, Any] | None, *, strict: bool = False) -> dict[str, Any]:
    """The planning lists of a manifest, and its corkboard, each bounded and cleaned."""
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
        "character_arcs": _rows(data.get("character_arcs"), _BEAT_ID_RE, "b", MAX_ARC_BEATS,
                                "Arc beats", _beat, strict=strict),
        "corkboard": _corkboard(data.get("corkboard"), strict=strict),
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

    Character facts must start at a chapter of this book. ``series_follows``
    names the book this one follows in a series (checked by the caller,
    which can see the other books), or "" for none.
    """
    if not isinstance(updates, Mapping) or not any(key in updates for key in PLANNING_KEYS + ("series_follows",)):
        raise ManuscriptError("Send colour_labels, scene_fields, collections, character_facts, "
                              "character_arcs, corkboard or series_follows")
    cleaned = normalise_planning({key: updates[key] for key in PLANNING_KEYS if key in updates}, strict=True)
    if "character_facts" in updates:
        files = {row["file"] for row in manifest["chapters"]}
        if any(row["from"] not in files for row in cleaned["character_facts"]):
            raise ManuscriptError("A character fact must start at one of the book's chapters")
    if "character_arcs" in updates:
        files = {row["file"] for row in manifest["chapters"]}
        if any(row["chapter"] not in files for row in cleaned["character_arcs"]):
            raise ManuscriptError("An arc beat must belong to one of the book's chapters")
    for key in PLANNING_KEYS:
        if key in updates:
            manifest[key] = cleaned[key]
    if "series_follows" in updates:
        manifest["series_follows"] = clean_follows(updates["series_follows"])


def clean_follows(value: Any) -> str:
    """The id of the book a book follows in a series, or ""."""
    return _text(value, 200)


def _standing(manifest: Mapping[str, Any], chapter: str | None,
              inherited: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]] | None:
    """Every fact as it stands at ``chapter`` (the book's last with None),
    starting from ``inherited`` (an earlier book's, at its end): for each
    character and fact the value set at the latest chapter up to this one,
    in the order they were first set. None for a chapter not in the book."""
    order = {row["file"]: index for index, row in enumerate(manifest.get("chapters") or [])}
    here = len(order) - 1 if chapter is None else order.get(chapter)
    if here is None:
        return None
    standing: dict[tuple[str, str], dict[str, Any]] = {}
    for row in inherited:
        standing[(row["character"].casefold(), row["fact"].casefold())] = dict(row)
    own = sorted((order[row["from"]], position, row)
                 for position, row in enumerate(manifest.get("character_facts") or [])
                 if order.get(row["from"]) is not None and order[row["from"]] <= here)
    for at, _position, row in own:
        standing[(row["character"].casefold(), row["fact"].casefold())] = {
            "character": row["character"], "fact": row["fact"], "value": row["value"], "at": at}
    return list(standing.values())


def facts_at(manifest: Mapping[str, Any], chapter: str,
             inherited: Iterable[Mapping[str, Any]] = ()) -> dict[str, dict[str, str]]:
    """Each character's facts as they stand at ``chapter``: for every
    character and fact, the value set at the latest chapter up to and
    including this one, over what an earlier book in the series left
    (``inherited``). An empty value clears an earlier one."""
    out: dict[str, dict[str, str]] = {}
    for row in _standing(manifest, chapter, inherited) or []:
        if row["value"]:
            out.setdefault(row["character"], {})[row["fact"]] = row["value"]
    return out


def facts_at_end(manifest: Mapping[str, Any],
                 inherited: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, str]]:
    """The facts that hold as the book ends, each with a value."""
    return [{"character": row["character"], "fact": row["fact"], "value": row["value"]}
            for row in _standing(manifest, None, inherited) or [] if row["value"]]


#: The longest chain of books a series reads back through.
MAX_SERIES_BOOKS = 100


def series_facts(manifest: Mapping[str, Any], load: Callable[[str], Mapping[str, Any] | None],
                 book_id: str = "") -> list[dict[str, str]]:
    """The facts an earlier book of the series leaves standing when this
    one opens: the chain of ``series_follows`` read back to its first book,
    then each book's facts at its end laid over the one before. ``load``
    reads a book's manifest by id (None when it is gone). Each row names
    the ``book`` that last set it."""
    chain: list[Mapping[str, Any]] = []
    seen = {book_id} if book_id else set()
    follows = str(manifest.get("series_follows") or "")
    while follows and follows not in seen and len(chain) < MAX_SERIES_BOOKS:
        seen.add(follows)
        earlier = load(follows)
        if earlier is None:
            break
        chain.append(earlier)
        follows = str(earlier.get("series_follows") or "")
    standing: list[dict[str, Any]] = []
    for earlier in reversed(chain):
        rows = _standing(earlier, None, standing) or []
        standing = [{"character": row["character"], "fact": row["fact"], "value": row["value"],
                     "book": row.get("book") if "at" not in row else earlier.get("title", "")}
                    for row in rows]
    return [row for row in standing if row["value"]]


def dramatis_text(rows: Iterable[Mapping[str, str]]) -> str:
    """A Dramatis personae page: one paragraph per character, the name in
    bold and the facts that hold beneath it, both in alphabetical order
    (web/manuscript-planning.js dramatisText is the same page)."""
    cast: dict[str, tuple[str, list[str]]] = {}
    for row in sorted(rows, key=lambda row: (row["character"].casefold(), row["fact"].casefold())):
        _name, facts = cast.setdefault(row["character"].casefold(), (row["character"], []))
        facts.append(f"{row['fact']}: {row['value']}")
    return "\n\n".join(f"**{name}**\n" + " · ".join(facts) for name, facts in cast.values())
