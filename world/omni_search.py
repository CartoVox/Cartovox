"""One search over everything the open world holds, for the command palette.

The palette (web/atlas-command.js) already finds every section, tool,
export and setting from the page itself, and the world's named places from
the gazetteer. What it could not find was the author's own writing: a line
of a chapter, a Chronicle event, a shop in a city they planned, a card on a
story canvas, a saved view. This module reads all of those once per state of
the files they come from and answers a typed query in a few milliseconds.

The unit is a **record**: one thing an author can jump to, with a title, a
line under it, the text a snippet is cut from, where it is on the map if it
is anywhere, and what opening it means (``open``). Records are kept in
**shards**, one per source (the gazetteer, the lore, the Chronicle, the
manuscript, saved views, story canvases, the cities), each with its own
stamp, so writing a chapter rebuilds the manuscript's shard and nothing else.

Matching, per query word, best first: the whole word in a title, the start
of a word in a title, a title word one or two typing slips away (a swapped,
missing, extra or wrong letter: "Aurn" finds "Aurun"; one slip for words of
four to seven letters, two from eight), a title word that starts within one
slip of it ("kingsbrdg" finds "Kingsbridge"), then the thing's other names
and search words (an exonym, a kind: "river", "inn"), then the whole word
or its start in the text. Every word must be found somewhere. Words are compared
without case or accents, so "zhar" finds "Zhár".
"""

from __future__ import annotations

import bisect
import os
import re
import threading
import unicodedata
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .document_lock import DocumentBusy

SCHEMA_VERSION = 1

#: The most results one answer carries, and the most from one group.
MAX_LIMIT = 80
DEFAULT_LIMIT = 40
DEFAULT_PER_GROUP = 6
#: The most words of a query that are matched.
MAX_TERMS = 6
#: Characters of context either side of a hit in a snippet.
SNIPPET_BEFORE = 60
SNIPPET_AFTER = 110
#: The most text one record keeps for its snippet (a chapter keeps its prose).
MAX_TEXT = 200_000
#: A prefix that would open more words of the text than this is too short
#: to mean anything there ("a", "th"); titles are still searched by it.
MAX_BODY_PREFIX_KEYS = 600

#: The palette's groups, in their order when two tie.
GROUPS = ("places", "underworld", "city", "characters", "realms", "faiths", "magic",
          "factions", "lore", "species", "chronicle", "manuscript", "views", "canvases", "tags")

# --------------------------------------------------------------------------
# Words
# --------------------------------------------------------------------------


class _Fold(dict):
    """A ``str.translate`` table that lowercases and drops accents one
    character for one character, so offsets in folded text are offsets in
    the original (a snippet is cut from the author's own words)."""

    def __missing__(self, code: int) -> str:
        ch = chr(code)
        parts = unicodedata.normalize("NFKD", ch.casefold())
        base = "".join(part for part in parts if not unicodedata.combining(part))
        value = base[0] if base else ch
        self[code] = value
        return value


_FOLD = _Fold()
_WORD = re.compile(r"[^\W_]+")


def fold(text: Any) -> str:
    return str(text or "").translate(_FOLD)


def words(text: Any) -> List[str]:
    return _WORD.findall(fold(text))


def _slips(a: str, b: str, limit: int) -> int:
    """Edits from ``a`` to ``b`` (a swap of two neighbours is one), or
    ``limit + 1`` as soon as more than ``limit`` are needed."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    if a == b:
        return 0
    previous2: List[int] = []
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        best = current[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                value = min(value, previous2[j - 2] + 1)
            current[j] = value
            best = min(best, value)
        if best > limit:
            return limit + 1
        previous2, previous = previous, current
    return previous[-1]


def _allowed_slips(term: str) -> int:
    return 0 if len(term) < 4 else 1 if len(term) < 8 else 2


def _pairs(word: str, *, end: bool = True) -> set:
    padded = f"^{word}$" if end else f"^{word}"
    return {padded[i:i + 2] for i in range(len(padded) - 1)}


# --------------------------------------------------------------------------
# Records and shards
# --------------------------------------------------------------------------


_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]")


def _unlinked(value: Any) -> str:
    """``[[Name]]`` and ``[[page|Name]]`` as the words they show."""
    return _LINK.sub(r"\1", str(value or ""))


def record(kind: str, group: str, rid: str, title: Any, subtitle: Any = "", text: Any = "", *,
           kind_label: Any = "", lat: Any = None, lon: Any = None, open: Optional[Mapping[str, Any]] = None,
           aliases: Iterable[Any] = (), rank: int = 0, tags: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
    """One thing to find, or None when it has no title."""
    title = re.sub(r"\s+", " ", _unlinked(title)).strip()[:200]
    if not title:
        return None
    row: Dict[str, Any] = {
        "id": str(rid), "kind": kind, "group": group, "title": title,
        "subtitle": re.sub(r"\s+", " ", _unlinked(subtitle)).strip()[:240],
        "kind_label": str(kind_label or ""),
        "text": _unlinked(text)[:MAX_TEXT],
        "aliases": " ".join(str(alias) for alias in aliases if alias)[:600],
        "open": dict(open or {}), "rank": int(rank or 0),
        "tags": [str(tag) for tag in tags if tag][:24],
    }
    for key, value in (("lat", lat), ("lon", lon)):
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = None
        row[key] = round(number, 4) if number is not None and number == number else None
    if row["lat"] is None or row["lon"] is None:
        row["lat"] = row["lon"] = None
    return row


class Shard:
    """One source's records and the word lists a query reads."""

    def __init__(self, records: Iterable[Optional[Dict[str, Any]]]):
        self.records: List[Dict[str, Any]] = [row for row in records if row]
        self.title_words: Dict[str, set] = {}
        self.alias_words: Dict[str, set] = {}
        self.body_words: Dict[str, set] = {}
        self.pairs: Dict[str, set] = {}
        for index, row in enumerate(self.records):
            row["_title"] = fold(row["title"])
            row["_body"] = fold(row["text"]) if row["text"] else ""
            for word in set(words(row["title"])):
                self.title_words.setdefault(word, set()).add(index)
            # Its other names and search words: below its own name, above its text.
            for word in set(words(row["aliases"])):
                self.alias_words.setdefault(word, set()).add(index)
            body = set(_WORD.findall(row["_body"])) | set(words(row["subtitle"]))
            for word in body:
                self.body_words.setdefault(word, set()).add(index)
        self.title_keys = sorted(self.title_words)
        self.alias_keys = sorted(self.alias_words)
        self.body_keys = sorted(self.body_words)
        for word in self.title_keys:
            if len(word) >= 3:
                for pair in _pairs(word):
                    self.pairs.setdefault(pair, set()).add(word)

    def _prefixed(self, keys: Sequence[str], term: str) -> List[str]:
        start = bisect.bisect_left(keys, term)
        end = bisect.bisect_left(keys, term + "\U0010ffff")
        return list(keys[start:end])

    def _near(self, term: str) -> Dict[str, Tuple[float, int]]:
        """Title words a slip or two from ``term``, whole or as a start:
        {word: (score, slips)}."""
        allowed = _allowed_slips(term)
        if not allowed:
            return {}
        out: Dict[str, Tuple[float, int]] = {}
        counts: Dict[str, int] = {}
        wanted = _pairs(term, end=False)
        for pair in wanted:
            for word in self.pairs.get(pair, ()):
                counts[word] = counts.get(word, 0) + 1
        # A slip breaks at most two letter pairs of the start.
        floor = max(1, len(wanted) - 2 * allowed)
        for word, shared in counts.items():
            if shared < floor:
                continue
            whole = _slips(term, word, allowed)
            if whole <= allowed:
                out[word] = (4.5 - whole * 0.6, whole)
                continue
            # A slip in the first letter is rare enough that a start which
            # needs one is a different word ("zhar" is not "Harbour").
            if len(word) > len(term) and word[0] == term[0]:
                start = min(_slips(term, word[:size], 1)
                            for size in (len(term) - 1, len(term), len(term) + 1)
                            if 0 < size <= len(word))
                if start <= 1:
                    out[word] = (3.2, 1)
        return out

    def match(self, term: str, last: bool) -> Dict[int, Tuple[float, str, set]]:
        """{record index: (score, how, words)} for one query word. ``last``
        is the word still being typed, whose start may be all there is."""
        found: Dict[int, Tuple[float, str, set]] = {}

        def note(indices: Iterable[int], score: float, how: str, word: str) -> None:
            for index in indices:
                held = found.get(index)
                if held is None or held[0] < score:
                    found[index] = (score, how, {word} | (held[2] if held else set()))
                else:
                    held[2].add(word)

        if term in self.title_words:
            note(self.title_words[term], 10.0, "title", term)
        for word in self._prefixed(self.title_keys, term):
            if word != term:
                note(self.title_words[word], 7.0 if last else 6.0, "title", word)
        if term in self.alias_words:
            note(self.alias_words[term], 5.0, "alias", term)
        if len(term) >= 2:
            for word in self._prefixed(self.alias_keys, term):
                if word != term:
                    note(self.alias_words[word], 4.0 if last else 3.4, "alias", word)
        if term in self.body_words:
            note(self.body_words[term], 3.0, "text", term)
        if len(term) >= 3:
            keys = self._prefixed(self.body_keys, term)
            if len(keys) <= MAX_BODY_PREFIX_KEYS:
                for word in keys:
                    if word != term:
                        note(self.body_words[word], 2.0 if last else 1.6, "text", word)
        if len(term) >= 4:
            for word, (score, _slip) in self._near(term).items():
                if word != term:
                    note(self.title_words.get(word, ()), score, "near", word)
        return found


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------

#: The gazetteer's kinds, by the palette group they are listed in.
_GAZETTEER_GROUPS = {
    "species": "species", "underworld": "underworld", "cityplaces": "city",
    "characters": "characters", "realms": "realms", "divisions": "realms", "cultures": "realms",
    "tongues": "realms", "regiondivisions": "realms", "religions": "faiths",
}
#: The author's lore, by category.
_LORE_GROUPS = {"magic": "magic", "faction": "factions", "faith": "faiths",
                "character": "characters", "place": "places", "creature": "species"}


def _stat(path: str) -> tuple:
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns, st.st_ino)
    except OSError:
        return ()


def _tree(path: str, *, skip: Iterable[str] = ()) -> tuple:
    """Every file under ``path`` by size and modification, for a stamp."""
    skip = set(skip)
    rows = []
    for folder, dirs, files in os.walk(path):
        dirs[:] = sorted(name for name in dirs if name not in skip and not name.startswith("."))
        for name in sorted(files):
            full = os.path.join(folder, name)
            rows.append((os.path.relpath(full, path), *_stat(full)))
    return tuple(rows)


def _gazetteer_stamp(world_dir: str) -> Any:
    from .gazetteer import build_gazetteer_index
    # The gazetteer keeps its own index while its files are unchanged; the
    # object it hands back is that state's identity.
    return id(build_gazetteer_index(world_dir))


def _gazetteer_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from .gazetteer import build_gazetteer_index
    index = build_gazetteer_index(world_dir)
    portals: Dict[str, Dict[str, Any]] = {}
    try:
        from .underworld import cached_underworld
        for row in (cached_underworld(world_dir) or {}).get("portals") or []:
            if row.get("source_id") is not None and (
                    row.get("source") == "geosite"
                    or (row.get("source") == "author" and row.get("kind") != "mine")):
                portals[str(row["source_id"])] = row
    except (OSError, ValueError, KeyError, TypeError):
        portals = {}
    out = []
    for entry in index.get("entries") or []:
        kind = str(entry.get("kind") or "")
        fid = str(entry.get("id") or "").partition(":")[2]
        group = _GAZETTEER_GROUPS.get(kind, "places")
        subtitle = str(entry.get("subtitle") or "")
        aliases = [entry.get("search") or ""]
        portal = portals.get(fid)
        if portal and kind != "underworld":
            # A cave, sinkhole or vent that leads down is one of the
            # Underworld's ways in, and is looked for there.
            group = "underworld"
            aliases.extend(("portal", "underworld", "way down"))
        out.append(record(
            "gazetteer", group, entry["id"], entry.get("name"), subtitle,
            kind_label=entry.get("kind_label") or "", lat=entry.get("lat"), lon=entry.get("lon"),
            open={"type": "gazetteer", "id": entry["id"]}, aliases=aliases, rank=entry.get("rank") or 0,
            tags=entry.get("tags") or ()))
    return out


def _lore_stamp(world_dir: str) -> Any:
    return (_stat(os.path.join(world_dir, "lore_overrides.json")),
            _tree(os.path.join(world_dir, "codex", "Imported lore")))


def _lore_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from .lore_scope import catalog, without_secrets
    from .lore_structured import search_terms
    out = []
    for row in catalog(world_dir, text=True).get("entries") or ():
        body = re.sub(r"^---\n.*?\n---\n", "", without_secrets(row.get("text") or ""), flags=re.S)
        scope = (row.get("scope") or {}).get("label") or ""
        out.append(record(
            "lore", _LORE_GROUPS.get(row.get("category"), "lore"), row["id"], row.get("title"),
            " · ".join(part for part in (row.get("category_label"), scope) if part), body,
            kind_label=row.get("category_label") or "",
            open={"type": "gazetteer", "id": row["id"]},
            aliases=[*row.get("aliases", ()), *(row.get("tags") or ()), search_terms(row.get("structured"))],
            tags=row.get("tags") or ()))
    return out


def _chronicle_stamp(world_dir: str) -> Any:
    # The world calendar writes the years a record shows (world/calendar_eras.py).
    return (_stat(os.path.join(world_dir, "historical_map.json")),
            _stat(os.path.join(world_dir, "world_lore.json")),
            _stat(os.path.join(world_dir, "calendar_eras.json")))


def _chronicle_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from .calendar_eras import era_label, era_title, label, load as load_reckoning
    from .historical_maps import HISTORY_FILE, _lines
    from .history_years import reader_eras
    from .manifest import read_json
    raw = read_json(os.path.join(world_dir, HISTORY_FILE), {}) or {}
    lines, _skipped = _lines(raw if isinstance(raw, Mapping) else {})
    # The years a record shows are the world calendar's; unset, as counted.
    reckoning = load_reckoning(world_dir)
    out = []
    for line in lines:
        branch = line["id"]
        for era in reader_eras(world_dir, line["eras"]):
            title = era.get("title") if reckoning is None else era_title(reckoning, era.get("title") or "")
            years = era.get("year_label")
            if reckoning is not None and years and years != "Undated":
                years = era_label(reckoning, years)
            out.append(record(
                "era", "chronicle", f"era:{branch}:{era['id']}", title,
                " · ".join(part for part in (years, line.get("title") if branch != "canon" else "")
                           if part and part != "Undated"),
                era.get("summary") or "", kind_label="Era",
                open={"type": "chronicle", "year": era.get("start_year"), "branch": branch}))
            for event in era["events"]:
                when = event.get("year") if event.get("year") is not None else era.get("start_year")
                if reckoning is not None and when is not None:
                    when = label(reckoning, when)
                out.append(record(
                    "event", "chronicle", f"event:{branch}:{event['id']}", event.get("title"),
                    " · ".join(str(part) for part in (title, when if when is not None else "",
                                                      line.get("title") if branch != "canon" else "") if part != ""),
                    " ".join(str(event.get(key) or "") for key in ("description", "cause", "result", "author_question")),
                    kind_label="Event",
                    open={"type": "chronicle", "event": event["id"], "branch": branch}))
    if out:
        return out
    # A Chronicle nobody has started reads as the history its lore tells
    # (world/historical_maps.py); its events are found and open the Chronicle.
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    for index, era in enumerate(lore.get("timeline") or []):
        if not isinstance(era, Mapping):
            continue
        title = era.get("era") or era.get("title")
        out.append(record("era", "chronicle", f"lore-era:{index}", title, era.get("year") or "",
                          era.get("summary") or era.get("event") or "", kind_label="Era",
                          open={"type": "chronicle"}))
        for number, event in enumerate(era.get("events") or []):
            if isinstance(event, Mapping):
                out.append(record("event", "chronicle", f"lore-event:{index}:{number}",
                                  event.get("event") or event.get("title"), title,
                                  " ".join(str(event.get(key) or "") for key in ("cause", "result")),
                                  kind_label="Event", open={"type": "chronicle"}))
    return out


def _manuscript_stamp(world_dir: str) -> Any:
    from .manuscript.base import HISTORY_DIR, NOVELS_DIR, TRASH_DIR
    return (_tree(os.path.join(world_dir, NOVELS_DIR), skip=(HISTORY_DIR, TRASH_DIR, "_trash")),
            _stat(os.path.join(world_dir, "codex", "tags.json")))


_SCENE_MARKER = re.compile(r"^[ \t]*<!-- atlas:scene id=[A-Za-z0-9_-]{1,40} -->[ \t]*$", re.M)
_MARKUP = re.compile(r"[*_`#>]+|\[\[|\]\]|<!--.*?-->", re.S)


def _prose(markdown: str) -> str:
    """Chapter text as it reads: no scene markers or Markdown marks. Each
    mark is replaced by as many spaces, so a hit's place is its place in
    the chapter's own words."""
    text = _SCENE_MARKER.sub(lambda match: " " * len(match.group(0)), markdown)
    return _MARKUP.sub(lambda match: " " * len(match.group(0)), text)


def _manuscript_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from .manuscript.base import MANIFEST_NAME, NOVELS_DIR
    from .manuscript.scenes import split_scenes
    from .manuscript.storage import _load_manifest, _read_text
    root = os.path.join(world_dir, NOVELS_DIR)
    out: List[Optional[Dict[str, Any]]] = []
    if not os.path.isdir(root):
        return out
    try:
        from .author_tags import read as read_tags
        tagged = read_tags(world_dir)
        tag_names = {row["id"]: row["name"] for row in tagged["tags"]}
    except Exception:  # noqa: BLE001 - a damaged tag file must not hide the book
        tagged, tag_names = {"assignments": {}}, {}
    for name in sorted(os.listdir(root)):
        folder = os.path.join(root, name)
        if name.startswith((".", "_")) or not os.path.isfile(os.path.join(folder, MANIFEST_NAME)):
            continue
        try:
            manifest = _load_manifest(folder)
        except Exception:  # noqa: BLE001 - one unreadable book must not hide the rest
            continue
        for number, row in enumerate(manifest["chapters"], 1):
            markdown = _read_text(os.path.join(folder, row["file"] + ".md"))
            details = [row.get("synopsis"), row.get("pov"), row.get("setting"), " ".join(row.get("labels") or ())]
            out.append(record(
                "chapter", "manuscript", f"chapter:{name}:{row['file']}", row["title"],
                " · ".join(part for part in (manifest.get("title") or name, row.get("synopsis") or "") if part),
                _prose(markdown), kind_label="Chapter",
                open={"type": "chapter", "book": name, "chapter": row["file"]},
                aliases=details, rank=number))
            # Scenes the author named or summed up are found by those words.
            scenes = {scene.get("id"): scene for scene in row.get("scenes") or [] if isinstance(scene, Mapping)}
            for segment in split_scenes(markdown):
                meta = scenes.get(segment["id"]) or {}
                if not (meta.get("title") or meta.get("summary")):
                    continue
                target = f"scene:{name}:{row['file']}:{segment['id']}"
                tags = [tag_names[ident] for ident in tagged["assignments"].get(target, ())
                        if ident in tag_names]
                out.append(record(
                    "scene", "manuscript", target,
                    meta.get("title") or row["title"], " · ".join(part for part in (row["title"], meta.get("summary")) if part),
                    meta.get("summary") or "", kind_label="Scene",
                    open={"type": "chapter", "book": name, "chapter": row["file"], "scene": segment["id"]},
                    aliases=[meta.get("pov"), meta.get("location"), " ".join(meta.get("characters") or ()),
                             " ".join(f"#{tag}" for tag in tags)],
                    rank=number, tags=tags))
    return out


def _views_stamp(world_dir: str) -> Any:
    return _stat(os.path.join(world_dir, "map_views.json"))


def _views_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from . import map_views
    try:
        views = map_views.read(world_dir)["views"]
    except (OSError, ValueError):
        return []
    return [record("view", "views", f"view:{view['id']}", view["name"], view.get("layer_title") or "",
                   kind_label="Saved view", open={"type": "view", "id": view["id"]}) for view in views]


def _canvas_stamp(world_dir: str) -> Any:
    return _stat(os.path.join(world_dir, "story_canvases.json"))


def _canvas_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from . import story_canvas
    try:
        boards = story_canvas.boards(world_dir)
    except (OSError, ValueError):
        return []
    out: List[Optional[Dict[str, Any]]] = []
    for board in boards:
        out.append(record("board", "canvases", f"board:{board['id']}", board["title"],
                          kind_label="Story canvas", open={"type": "canvas", "board": board["id"]}))
        for card in board["cards"]:
            words_on = str(card.get("text") or "")
            title = card.get("title") or card.get("label") or words_on.strip().split("\n", 1)[0][:80]
            if not title:
                continue
            out.append(record("card", "canvases", f"card:{board['id']}:{card['id']}", title, board["title"],
                              words_on, kind_label="Card",
                              open={"type": "canvas", "board": board["id"], "card": card["id"]}))
    return out


def _city_stamp(world_dir: str) -> Any:
    from .city_world import index_stamp
    root = os.path.join(world_dir, "cities")
    try:
        folders = sorted(os.listdir(root))
    except OSError:
        folders = []
    return (index_stamp(world_dir), tuple((name, _stat(os.path.join(root, name, "gazetteer.md"))) for name in folders))


_CITY_LINE = re.compile(r"^- \*\*(?P<title>.+?)\*\* — (?P<detail>.+)$")
_UNESCAPE = re.compile(r"\\([\\*_`\[\]#|<>])")


def _city_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    """Every street, square, inn, shop and keeper the author's saved cities
    list in their gazetteers (gazetteer.md, written by the city builder)."""
    from .city_document import listing, read_gazetteer, world_root
    from .gazetteer import build_gazetteer_index
    try:
        entries = build_gazetteer_index(world_dir).get("entries") or []
    except (OSError, ValueError, KeyError, TypeError):
        entries = []
    # Where each city's settlement stands, for its streets' place on the map.
    homes = {entry["id"].partition(":")[2]: entry for entry in entries if entry.get("kind") == "cities"}
    out: List[Optional[Dict[str, Any]]] = []
    for city in listing(world_dir):
        text = read_gazetteer(world_root(world_dir) / city["id"])
        if not text:
            continue
        name = str(city.get("name") or city["id"])
        home = homes.get(str(city["id"])) or {}
        section = ""
        for number, line in enumerate(text.splitlines()):
            if line.startswith("## "):
                section = line[3:].strip()
                continue
            match = _CITY_LINE.match(line.strip())
            if not match:
                continue
            title = _UNESCAPE.sub(r"\1", match.group("title"))
            detail = _UNESCAPE.sub(r"\1", match.group("detail"))
            kind_label, _sep, rest = detail.partition(" · ")
            out.append(record(
                "cityplace", "city", f"city:{city['id']}:{number}", title, f"{name} · {detail}", rest,
                kind_label=kind_label or section, lat=home.get("lat"), lon=home.get("lon"),
                open={"type": "city", "place": city["id"], "find": title, "near": detail},
                aliases=[name, section]))
    return out


def _tags_stamp(world_dir: str) -> Any:
    # A tag's name and its things come from the tag file, the lore and the
    # manuscript; the gazetteer index changes when any of those do.
    return (_stat(os.path.join(world_dir, "codex", "tags.json")),
            _lore_stamp(world_dir), _manuscript_stamp(world_dir),
            _gazetteer_stamp(world_dir))


def _tags_records(world_dir: str) -> List[Optional[Dict[str, Any]]]:
    from .author_tags import catalog
    out = []
    for row in catalog(world_dir).get("tags") or []:
        out.append(record(
            "tag", "tags", f"tag:{row['id']}", row.get("name"),
            row.get("explanation") or "", "", kind_label="",
            open={"type": "tag", "id": row["id"]},
            aliases=[" ".join(f"#{use.get('name')}" for use in row.get("uses") or [])],
            tags=[]))
    return out


#: (name, stamp, records): the shards, cheapest-to-check first.
SOURCES: Tuple[Tuple[str, Callable[[str], Any], Callable[[str], List[Optional[Dict[str, Any]]]]], ...] = (
    ("views", _views_stamp, _views_records),
    ("canvases", _canvas_stamp, _canvas_records),
    ("chronicle", _chronicle_stamp, _chronicle_records),
    ("lore", _lore_stamp, _lore_records),
    ("manuscript", _manuscript_stamp, _manuscript_records),
    ("gazetteer", _gazetteer_stamp, _gazetteer_records),
    ("cities", _city_stamp, _city_records),
    ("tags", _tags_stamp, _tags_records),
)

_CACHE: Dict[Tuple[str, str], Tuple[Any, Shard]] = {}
_LOCK = threading.Lock()


def _tag_ring_records(records: List[Optional[Dict[str, Any]]],
                      ring_id: str, ring_name: str) -> List[Optional[Dict[str, Any]]]:
    tagged: List[Optional[Dict[str, Any]]] = []
    for item in records:
        if not item:
            continue
        row = dict(item)
        row["ring_id"] = ring_id
        row["ring_name"] = ring_name
        if not str(row["id"]).startswith(f"ring:{ring_id}:"):
            row["id"] = f"ring:{ring_id}:{row['id']}"
        row["aliases"] = f"{row.get('aliases') or ''} {ring_name}".strip()[:600]
        opened = dict(row.get("open") or {})
        opened["ring_id"] = ring_id
        opened["ring_name"] = ring_name
        if opened.get("type") == "gazetteer" and opened.get("id"):
            gid = str(opened["id"])
            if not gid.startswith("ring:"):
                opened["id"] = f"ring:{ring_id}:{gid}"
        row["open"] = opened
        tagged.append(row)
    return tagged


def _ring_system_story_stamp(root: str) -> Any:
    return (_stat(os.path.join(root, "ring_system.json")),
            _stat(os.path.join(root, "ring_system_story.json")))


def _ring_system_story_records(root: str) -> List[Optional[Dict[str, Any]]]:
    from .ring_system import load_system
    from .ring_system_story import load_shared_story
    system = load_system(root)
    if not system:
        return []
    rings = system.get("rings") or []
    planet = system.get("planet") if system.get("system_mode") == "planet_ring" else None
    member_names = ([str(planet.get("name") or "")] if planet else []) + [str(r.get("name") or "") for r in rings]
    out: List[Optional[Dict[str, Any]]] = [
        record(
            "gazetteer", "places", "world:world", system.get("name") or ("Planet + ring" if planet else "Ring system"),
            "Planet + ring" if planet else f"ring system · {len(rings)} rings",
            " ".join(n for n in member_names if n),
            kind_label="Planet + ring" if planet else "Ring system",
            open={"type": "gazetteer", "id": "world:world"},
            aliases=[
                "planet + ring" if planet else "ring system",
                system.get("habitat_mode") or system.get("preset") or "",
                *member_names,
            ],
        )
    ]
    story = load_shared_story(root)
    if story:
        for sp in story.get("spanning_peoples") or ():
            branches = ", ".join(b.get("ring_name") or "" for b in sp.get("branches") or ())
            out.append(record(
                "lore", "realms", f"ring-system:people:{sp['id']}", sp.get("name"),
                f"{sp.get('home_ring_name')} ↔ {branches}".strip(" ↔"),
                sp.get("summary") or "",
                kind_label="Spanning people",
                open={"type": "gazetteer", "id": "world:world"},
                aliases=[sp.get("home_capital") or "", sp.get("home_realm") or "",
                         sp.get("home_ring_name") or "", branches],
            ))
        for rt in story.get("inter_ring_routes") or ():
            out.append(record(
                "lore", "places", f"ring-system:route:{rt['id']}", rt.get("name"),
                f"{rt.get('origin')} ({rt.get('origin_ring_name')}) ↔ {rt.get('destination')} ({rt.get('destination_ring_name')})",
                rt.get("description") or "",
                kind_label="Inter-ring route",
                open={"type": "gazetteer", "id": "world:world"},
                aliases=[rt.get("origin") or "", rt.get("destination") or "",
                         rt.get("origin_ring_name") or "", rt.get("destination_ring_name") or "",
                         rt.get("goods") or ""],
            ))
    return out


def shards(world_dir: str) -> List[Tuple[str, Shard]]:
    """Every source's shard as its files stand, rebuilt only where they changed."""
    from .ring_system import cross_ring_records, is_ring_system
    root = os.path.realpath(world_dir)
    if is_ring_system(root):
        out: List[Tuple[str, Shard]] = []
        # System-level overview + shared story shard.
        from .author_tags import FILE as TAG_FILE, attach as attach_tags
        tag_stamp = _stat(os.path.join(root, TAG_FILE))
        sys_stamp = (_ring_system_story_stamp(root), _tags_stamp(root) if tag_stamp else ())
        with _LOCK:
            held_sys = _CACHE.get((root, "ring_system"))
        if held_sys is None or held_sys[0] != sys_stamp:
            try:
                rows = _ring_system_story_records(root)
                if tag_stamp:
                    rows.extend(_tags_records(root))
                sys_shard = Shard(rows)
            except Exception:  # noqa: BLE001
                sys_shard = Shard(())
            held_sys = (sys_stamp, sys_shard)
            with _LOCK:
                _CACHE[(root, "ring_system")] = held_sys
        out.append(("ring_system", held_sys[1]))
        # Every built ring's shards, each record tagged with its ring id and name.
        for entry, sheet_dir in cross_ring_records(root):
            rid = str(entry["id"])
            rname = str(entry.get("name") or rid)
            sheet_root = os.path.realpath(sheet_dir)
            for name, stamp_of, build in SOURCES:
                if tag_stamp and name == "tags":
                    continue  # One definition for the whole system.
                try:
                    stamp = (rname, stamp_of(sheet_root), tag_stamp if name in ("gazetteer", "tags", "manuscript", "lore") else ())
                except Exception:  # noqa: BLE001
                    stamp = ("unreadable",)
                cache_key = (sheet_root, f"ring:{rid}:{name}")
                with _LOCK:
                    held = _CACHE.get(cache_key)
                if held is None or held[0] != stamp:
                    try:
                        rows = _tag_ring_records(build(sheet_root), rid, rname)
                        if tag_stamp and name == "gazetteer":
                            attach_tags(root, rows, search_field="aliases")
                        shard = Shard(rows)
                    except Exception:  # noqa: BLE001
                        shard = Shard(())
                    held = (stamp, shard)
                    with _LOCK:
                        _CACHE[cache_key] = held
                out.append((f"{rid}:{name}", held[1]))
        return out
    out = []
    for name, stamp_of, build in SOURCES:
        try:
            stamp = stamp_of(root)
        except Exception:  # noqa: BLE001 - one damaged source must not hide the rest
            stamp = ("unreadable",)
        with _LOCK:
            held = _CACHE.get((root, name))
        if held is None or held[0] != stamp:
            try:
                shard = Shard(build(root))
            except DocumentBusy:
                # A save holds the documents: answer without this source now
                # and read it next time. Kept as read, its records stayed out
                # of the search until their file changed again.
                out.append((name, held[1] if held else Shard(())))
                continue
            except Exception:  # noqa: BLE001 - one damaged source must not hide the rest
                shard = Shard(())
            held = (stamp, shard)
            with _LOCK:
                _CACHE[(root, name)] = held
        out.append((name, held[1]))
    return out


def forget(world_dir: str) -> None:
    root = os.path.realpath(world_dir)
    prefix = root + os.sep
    with _LOCK:
        for key in [key for key in _CACHE if key[0] == root or key[0].startswith(prefix)]:
            del _CACHE[key]


# --------------------------------------------------------------------------
# Answers
# --------------------------------------------------------------------------


#: The most hits of a text weighed when choosing the passage to show.
MAX_HITS_WEIGHED = 400


def _best_hit(pattern: "re.Pattern[str]", folded: str) -> Optional["re.Match[str]"]:
    """The hit whose passage holds the most different words of the query
    (the first such): "lantern higher" shows where both are, not the first
    lantern."""
    hits = []
    for match in pattern.finditer(folded):
        hits.append(match)
        if len(hits) >= MAX_HITS_WEIGHED:
            break
    best, best_key = None, None
    for index, hit in enumerate(hits):
        seen = {hit.group(0)}
        reach = hit.end()
        for other in hits[index + 1:]:
            if other.start() > hit.end() + SNIPPET_AFTER:
                break
            if other.group(0) not in seen:
                seen.add(other.group(0))
                reach = other.end()
        # More of the words first, then the words closest together.
        key = (len(seen), hit.start() - reach)
        if best_key is None or key > best_key:
            best, best_key = hit, key
    return best


def _snippet(row: Mapping[str, Any], found: Iterable[str]) -> Dict[str, Any]:
    """The part of the record's text around its first hit, with every hit
    in it marked as [start, end) offsets."""
    body, folded = row["text"], row["_body"]
    source, folded_source = (body, folded) if body else (row["subtitle"], fold(row["subtitle"]))
    if not source:
        return {"text": "", "marks": [], "at": -1}
    pattern = re.compile(r"(?<![^\W_])(?:" + "|".join(
        re.escape(word) for word in sorted(found, key=len, reverse=True)) + ")") if found else None
    hit = _best_hit(pattern, folded_source) if pattern else None
    if not hit:
        piece = source[:SNIPPET_BEFORE + SNIPPET_AFTER]
        cut = len(piece) < len(source.rstrip())
        return {"text": re.sub(r"\s+", " ", piece).strip() + ("…" if cut else ""), "marks": [], "at": -1}
    start = max(0, hit.start() - SNIPPET_BEFORE)
    end = min(len(source), hit.end() + SNIPPET_AFTER)
    # Whole words at both ends.
    if start:
        space = source.find(" ", start, hit.start())
        start = space + 1 if space >= 0 else start
    if end < len(source):
        space = source.rfind(" ", hit.end(), end)
        end = space if space > 0 else end
    raw = source[start:end]
    # Runs of white space read as one, so the marks move with them.
    text, marks, offset = [], [], {}
    previous_space = False
    for index, ch in enumerate(raw):
        offset[index] = len(text)
        if ch.isspace():
            if not previous_space and text:
                text.append(" ")
            previous_space = True
        else:
            text.append(ch)
            previous_space = False
    offset[len(raw)] = len(text)
    lead = "…" if start else ""
    for match in pattern.finditer(folded_source, start, end):
        a, b = offset[match.start() - start], offset[match.end() - start]
        marks.append([a + len(lead), b + len(lead)])
    said = lead + "".join(text).rstrip() + ("…" if end < len(source) else "")
    word = source[hit.start():hit.end()]
    # Which of the text's matches of that word it is, counted as the
    # editor's Find counts (web/manuscript-tools.js: any case, from a word's start).
    before = re.findall(r"(?<![^\W_])" + re.escape(word), source[:hit.start()], re.I)
    return {"text": said, "marks": marks, "at": hit.start(), "word": word, "occurrence": len(before)}


def search(world_dir: str, query: Any, *, limit: Any = DEFAULT_LIMIT, per_group: Any = DEFAULT_PER_GROUP,
           groups: Iterable[str] = ()) -> Dict[str, Any]:
    """The open world's things a query finds, best first, grouped and capped."""
    terms: List[str] = []
    for word in words(query):
        if word not in terms:
            terms.append(word)
    terms = terms[:MAX_TERMS]
    try:
        limit = max(1, min(int(limit), MAX_LIMIT))
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    try:
        per_group = max(1, min(int(per_group), MAX_LIMIT))
    except (TypeError, ValueError):
        per_group = DEFAULT_PER_GROUP
    wanted = set(groups or ())
    answer: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "query": str(query or ""), "terms": terms,
                              "results": [], "groups": [], "total": 0}
    if not terms:
        return answer
    phrase = " ".join(terms)
    hits = []
    for _name, shard in shards(world_dir):
        matched: Optional[Dict[int, List[Any]]] = None
        for position, term in enumerate(terms):
            found = shard.match(term, last=position == len(terms) - 1)
            if matched is None:
                matched = {index: [score, {how}, set(seen)] for index, (score, how, seen) in found.items()}
            else:
                # Every word of the query must be found somewhere.
                matched = {index: [held[0] + found[index][0], held[1] | {found[index][1]},
                                   held[2] | found[index][2]]
                           for index, held in matched.items() if index in found}
            if not matched:
                break
        for index, (score, hows, seen) in (matched or {}).items():
            row = shard.records[index]
            if wanted and row["group"] not in wanted:
                continue
            title = " ".join(_WORD.findall(row["_title"]))
            if title == phrase:
                quality = 100.0
            elif title.startswith(phrase):
                quality = 85.0
            elif hows == {"title"}:
                quality = 70.0
            elif hows <= {"title", "alias"}:
                quality = 60.0
            elif "text" not in hows:
                quality = 52.0
            else:
                quality = 34.0 if "title" not in hows else 45.0
            # Inside a tier, the closer match and the more prominent thing first.
            quality += min(9.0, score / len(terms)) * 0.9 - min(row["rank"], 9) * 0.05
            hits.append((quality, row, seen, "near" in hows))
    hits.sort(key=lambda hit: (-hit[0], GROUPS.index(hit[1]["group"]) if hit[1]["group"] in GROUPS else 99,
                               hit[1]["title"].casefold()))
    counts: Dict[str, int] = {}
    for _quality, row, _seen, _near in hits:
        counts[row["group"]] = counts.get(row["group"], 0) + 1
    shown: Dict[str, int] = {}
    for quality, row, seen, near in hits:
        if len(answer["results"]) >= limit:
            break
        if shown.get(row["group"], 0) >= per_group:
            continue
        shown[row["group"]] = shown.get(row["group"], 0) + 1
        snippet = _snippet(row, seen)
        opened = dict(row["open"])
        if opened.get("type") == "chapter" and snippet.get("word") and row["text"]:
            # The chapter opens at the passage: its word, and which of the
            # chapter's matches it is.
            opened["find"] = snippet["word"]
            opened["occurrence"] = snippet["occurrence"]
        hit_row: Dict[str, Any] = {
            "id": row["id"], "kind": row["kind"], "group": row["group"], "kind_label": row["kind_label"],
            "title": row["title"], "subtitle": row["subtitle"], "tags": row.get("tags") or [],
            "snippet": {"text": snippet["text"], "marks": snippet["marks"]},
            "lat": row["lat"], "lon": row["lon"], "open": opened,
            "quality": round(quality, 2), "near": near,
        }
        if row.get("ring_id"):
            hit_row["ring_id"] = row["ring_id"]
            hit_row["ring_name"] = row.get("ring_name") or row["ring_id"]
        answer["results"].append(hit_row)
    answer["total"] = len(hits)
    answer["groups"] = [{"id": group, "count": counts[group], "shown": shown.get(group, 0)}
                        for group in GROUPS if counts.get(group)]
    return answer
