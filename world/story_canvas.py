"""Story canvases: an author's infinite whiteboards for a mystery or a plot.

Beside the campaign board's lanes (world/campaign_board.py) and the
manuscript's corkboard, a world keeps any number of freeform boards: sticky
notes, cards for the world's characters, places, realms and lore, faction
nodes, crops of the world's own maps, the author's pictures and frames that
group them, tied together by red-string arrows. Every card and every string
can be hidden from the players, so one board serves the game master and,
in its player view, the table.

Cards that name something in the world keep only its gazetteer id
(world/gazetteer.py) and the name it had when pinned. What they show is read
again from the gazetteer each time the board opens (:func:`resolve`), so a
rename follows; a thing the world no longer has is reported missing, and the
card keeps the old name to say what it was. A map crop keeps the map's file
and the share of it chosen, and is drawn from that file as it now stands,
so a rebuilt world refreshes it.

The boards are saved in ``story_canvases.json`` in the world folder, each
with its own revision: a save names the revision it was made from, and one
made from an older read is refused with the board as it now stands (the
route answers 409), the way the map sketches are saved (world/map_sketches.py).
Pictures the author adds are kept in ``story_canvas_images/``.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized
from .ui_text import Joined, Text
from .windows_safe import atomic_write_bytes, open_shared

FILENAME = "story_canvases.json"
IMAGE_DIR = "story_canvas_images"
MAX_BYTES = 8 * 1024 * 1024
MAX_BOARDS = 40
MAX_CARDS = 600
MAX_LINKS = 1200
MAX_TEXT = 8000
MAX_TITLE = 160
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_IMAGE_SIDE = 2048
#: How far from the middle of the board a card may be placed, and how small
#: and large it may be, in board units (a unit is a pixel at 100%).
EXTENT = 1_000_000
MIN_SIZE, MAX_SIZE = 40, 6000
CARD_TYPES = ("note", "entity", "faction", "map", "image", "frame")
#: A sticky note's, faction's or frame's colour, by name; the page and the
#: exports paint each name (web/story-canvas.js, world/story_canvas_render.py).
COLOURS = ("yellow", "rose", "sage", "sky", "lilac", "paper", "slate")
LINK_STYLES = ("straight", "curved")
#: The gazetteer groups a faction node may stand for.
FACTION_KINDS = ("realms", "cultures", "religions", "divisions")
#: The map pictures a crop may be taken from: a saved map's own file,
#: never a picture drawn on request (world/map_catalog.py STATIC_MAP_VIEWS).
_MAP_LAYOUTS_SKIPPED = ("composite", "legend-sheet", "seasonal-panel")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class CanvasConflict(DocumentConflict):
    """A save made from an older read of a board than the one saved now."""

    def __init__(self, board: Mapping[str, Any]):
        super().__init__(Text("This story canvas changed in another window since this one read it."))
        self.board = dict(board)


def _invalid(message: str = "Invalid story canvas") -> ValueError:
    return ValueError(Text(message))


def _path(world_dir: str) -> Path:
    root = Path(world_dir)
    path = root / FILENAME
    if root.is_symlink() or path.is_symlink():
        raise _invalid()
    return path


def _store(world_dir: str) -> dict:
    path = _path(world_dir)
    try:
        with open_shared(path) as handle:
            contents = handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return {"boards": [], "trash": []}
    if len(contents) > MAX_BYTES:
        raise _invalid()
    raw = json.loads(contents.decode("utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("boards"), list):
        raise _invalid()
    return {key: [board for board in raw.get(key, []) if isinstance(board, dict)
                  and _ID.fullmatch(str(board.get("id") or ""))] for key in ("boards", "trash")}


def _write(world_dir: str, boards: List[Dict[str, Any]], trash=None) -> None:
    if trash is None:
        trash = _store(world_dir)["trash"]
    payload = {"version": 1, "boards": boards, "trash": trash[:MAX_BOARDS]}
    # Keep recent deletions within the same document budget as active boards.
    while len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        if not payload["trash"]:
            raise _invalid("This story canvas is too large to save. Remove some cards or pictures.")
        payload["trash"].pop()
    atomic_write_json(str(_path(world_dir)), payload, compact=True)


def _text(value: Any, limit: int) -> str:
    return str(value or "").replace("\r\n", "\n").strip()[:limit]


def _ident(value: Any, prefix: str) -> str:
    text = str(value or "")
    if _ID.match(text):
        return text
    return f"{prefix}_{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}" if text else _fresh(prefix)


def _fresh(prefix: str) -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _number(value: Any, low: float, high: float, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return round(max(low, min(high, parsed)), 2)


def _crop(value: Any) -> List[float]:
    """The share of a map a crop keeps: left, top, right, bottom in 0..1."""
    try:
        x0, y0, x1, y1 = (float(part) for part in value)
    except (TypeError, ValueError):
        return [0.0, 0.0, 1.0, 1.0]
    if not all(math.isfinite(part) for part in (x0, y0, x1, y1)):
        return [0.0, 0.0, 1.0, 1.0]
    x0, x1 = sorted((max(0.0, min(1.0, x0)), max(0.0, min(1.0, x1))))
    y0, y1 = sorted((max(0.0, min(1.0, y0)), max(0.0, min(1.0, y1))))
    if x1 - x0 < 0.002 or y1 - y0 < 0.002:
        return [0.0, 0.0, 1.0, 1.0]
    return [round(x0, 5), round(y0, 5), round(x1, 5), round(y1, 5)]


def _relative_file(value: Any, *, folder: Optional[str] = None) -> str:
    """A file inside the world folder, as the page names it, or ''."""
    text = str(value or "").replace("\\", "/").strip()
    if not text or text.startswith("/") or ".." in text.split("/") or len(text) > 240:
        return ""
    if any(ord(char) < 32 for char in text):
        return ""
    if folder and not text.startswith(folder + "/"):
        return ""
    return text


def _card(value: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    kind = str(value.get("type") or "")
    if kind not in CARD_TYPES:
        return None
    default_size = {"note": (220, 160), "entity": (240, 150), "faction": (220, 110),
                    "map": (320, 200), "image": (260, 200), "frame": (640, 420)}[kind]
    card: Dict[str, Any] = {
        "id": _ident(value.get("id"), "card"),
        "type": kind,
        "x": _number(value.get("x"), -EXTENT, EXTENT, 0.0),
        "y": _number(value.get("y"), -EXTENT, EXTENT, 0.0),
        "w": _number(value.get("w"), MIN_SIZE, MAX_SIZE, default_size[0]),
        "h": _number(value.get("h"), MIN_SIZE, MAX_SIZE, default_size[1]),
        # Hidden from the players: the player view and a player-safe export
        # leave it out, with every string tied to it.
        "hidden": bool(value.get("hidden", False)),
    }
    colour = str(value.get("color") or "")
    if kind in ("note", "faction", "frame"):
        card["color"] = colour if colour in COLOURS else {"note": "yellow", "faction": "slate", "frame": "paper"}[kind]
    if kind in ("note", "faction", "entity", "map", "image"):
        # The author's own words on the card: a note's Markdown, a faction's
        # or a pinned thing's notes, a crop's or a picture's caption.
        card["text"] = _text(value.get("text"), MAX_TEXT)
    if kind in ("faction", "frame", "map", "image"):
        card["title"] = _text(value.get("title"), MAX_TITLE)
    if kind in ("entity", "faction"):
        ref = _text(value.get("ref"), 200)
        if ref and ":" not in ref:
            ref = ""
        if kind == "entity" and not ref:
            return None
        if ref:
            card["ref"] = ref
            # The name it had when pinned, said while the world no longer has it.
            card["label"] = _text(value.get("label"), MAX_TITLE)
    if kind == "map":
        card["map"] = _relative_file(value.get("map"))
        if not card["map"]:
            return None
        card["crop"] = _crop(value.get("crop"))
    if kind == "image":
        card["image"] = _relative_file(value.get("image"), folder=IMAGE_DIR)
        if not card["image"]:
            return None
    return card


def _link(value: Mapping[str, Any], cards: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    start, end = str(value.get("from") or ""), str(value.get("to") or "")
    if start not in cards or end not in cards or start == end:
        return None
    style = str(value.get("style") or "")
    return {
        "id": _ident(value.get("id"), "link"),
        "from": start, "to": end,
        "label": _text(value.get("label"), MAX_TITLE),
        "style": style if style in LINK_STYLES else "curved",
        "hidden": bool(value.get("hidden", False)),
    }


def clean(value: Any) -> Dict[str, Any]:
    """A board as saved: bounded, every string tied to two cards it has."""
    value = value if isinstance(value, Mapping) else {}
    cards: Dict[str, Dict[str, Any]] = {}
    for row in value.get("cards") if isinstance(value.get("cards"), list) else []:
        card = _card(row) if isinstance(row, Mapping) else None
        if card and card["id"] not in cards:
            cards[card["id"]] = card
        if len(cards) >= MAX_CARDS:
            break
    links: Dict[str, Dict[str, Any]] = {}
    for row in value.get("links") if isinstance(value.get("links"), list) else []:
        link = _link(row, cards) if isinstance(row, Mapping) else None
        if link and link["id"] not in links:
            links[link["id"]] = link
        if len(links) >= MAX_LINKS:
            break
    return {
        "id": _ident(value.get("id"), "board"),
        "title": _text(value.get("title"), MAX_TITLE) or "Story canvas",
        "revision": int(value.get("revision") or 0) if str(value.get("revision") or "0").isdigit() else 0,
        "updated": int(value.get("updated") or 0) if str(value.get("updated") or "0").isdigit() else 0,
        "cards": list(cards.values()),
        "links": list(links.values()),
    }


def summary(board: Mapping[str, Any]) -> Dict[str, Any]:
    return {"id": board["id"], "title": board["title"], "revision": board["revision"],
            "updated": board.get("updated", 0), "cards": len(board["cards"]), "links": len(board["links"])}


def boards(world_dir: str) -> List[Dict[str, Any]]:
    """Every board of the world, in the order they were made."""
    return [clean(row) for row in _store(world_dir)["boards"]]


def board(world_dir: str, board_id: Any) -> Dict[str, Any]:
    wanted = str(board_id or "")
    found = next((row for row in boards(world_dir) if row["id"] == wanted), None)
    if found is None:
        raise KeyError(Text("Story canvas not found"))
    return found


def _used_images(rows: List[Dict[str, Any]]) -> set[str]:
    used: set[str] = set()
    for row in rows:
        for card in row.get("cards") or []:
            if isinstance(card, Mapping) and card.get("type") == "image" and card.get("image"):
                used.add(str(card["image"]))
    return used


def _prune_unused_images(world_dir: str, rows: List[Dict[str, Any]], *,
                         candidates: Optional[set[str]] = None,
                         grace_seconds: float = 0.0) -> int:
    """Remove files in ``story_canvas_images/`` that no saved board references.

    When ``candidates`` is given, only files in that set are considered (safe
    against racing with an uncommitted upload in another window). When
    ``grace_seconds`` > 0, recently written files are spared for the same reason.
    """
    folder = Path(world_dir) / IMAGE_DIR
    if not folder.is_dir() or folder.is_symlink():
        return 0
    used = _used_images(rows + _store(world_dir)["trash"])
    cutoff = time.time() - max(0.0, float(grace_seconds)) if grace_seconds > 0 else None
    removed = 0
    try:
        entries = list(folder.iterdir())
    except OSError:
        return 0
    for entry in entries:
        if entry.name.startswith(".") or entry.is_symlink() or not entry.is_file():
            continue
        rel = f"{IMAGE_DIR}/{entry.name}"
        if rel in used:
            continue
        if candidates is not None and rel not in candidates:
            continue
        if cutoff is not None:
            try:
                if entry.stat().st_mtime > cutoff:
                    continue
            except OSError:
                continue
        try:
            entry.unlink()
            removed += 1
        except OSError:
            pass
    return removed


@synchronized
def prune_unused_images(world_dir: str, *, grace_seconds: float = 0.0) -> int:
    """Sweep unused files in ``story_canvas_images/`` against every saved board."""
    return _prune_unused_images(world_dir, boards(world_dir), grace_seconds=grace_seconds)


@synchronized
def create(world_dir: str, title: Any = "", from_board: Any = None) -> Dict[str, Any]:
    """A new, empty board (or a copy of one the world has), saved at revision 1."""
    rows = boards(world_dir)
    if len(rows) >= MAX_BOARDS:
        raise _invalid("A world holds at most 40 story canvases. Delete one first.")
    made = {"cards": [], "links": []}
    if from_board:
        source = next((row for row in rows if row["id"] == str(from_board)), None)
        if source is None:
            raise KeyError(Text("Story canvas not found"))
        made = {"cards": source["cards"], "links": source["links"]}
    new = clean({**made, "id": _fresh("board"), "title": _text(title, MAX_TITLE) or "Story canvas",
                 "revision": 1, "updated": int(time.time())})
    rows.append(new)
    _write(world_dir, rows)
    return new


@synchronized
def import_board(world_dir: str, payload: Any) -> Dict[str, Any]:
    """Create a new board from a Story canvas JSON export (or raw board dict)."""
    if not isinstance(payload, Mapping):
        raise _invalid("This file is not a Story canvas export.")
    fmt = payload.get("format")
    if fmt is not None and fmt != "cartovox-story-canvas":
        raise _invalid("This file is not a Story canvas export.")
    raw_board = payload.get("board") if isinstance(payload.get("board"), Mapping) else payload
    if not isinstance(raw_board, Mapping) or not isinstance(raw_board.get("cards"), list):
        raise _invalid("This file is not a Story canvas export.")
    rows = boards(world_dir)
    if len(rows) >= MAX_BOARDS:
        raise _invalid("A world holds at most 40 story canvases. Delete one first.")
    new = clean({
        "id": _fresh("board"),
        "title": _text(raw_board.get("title"), MAX_TITLE) or "Story canvas",
        "cards": raw_board.get("cards") or [],
        "links": raw_board.get("links") or [],
        "revision": 1,
        "updated": int(time.time()),
    })
    rows.append(new)
    _write(world_dir, rows)
    return new


@synchronized
def save(world_dir: str, board_id: Any, revision: Any, value: Any) -> Dict[str, Any]:
    """Replace one board's title, cards and strings, if the save was made
    from the revision saved now; the board as saved."""
    if type(revision) is not int:
        raise _invalid("This save did not say which saved canvas it changes. Reopen the canvas and make the change again.")
    if not isinstance(value, Mapping):
        raise _invalid("Send the whole canvas")
    rows = boards(world_dir)
    at = next((index for index, row in enumerate(rows) if row["id"] == str(board_id or "")), None)
    if at is None:
        raise KeyError(Text("Story canvas not found"))
    prior = rows[at]
    if revision != prior["revision"]:
        raise CanvasConflict(prior)
    new = clean({**value, "id": prior["id"], "revision": prior["revision"], "updated": prior["updated"]})
    if (new["title"], new["cards"], new["links"]) == (prior["title"], prior["cards"], prior["links"]):
        return prior
    dropped = _used_images([prior]) - _used_images([new])
    new["revision"] = prior["revision"] + 1
    new["updated"] = int(time.time())
    rows[at] = new
    _write(world_dir, rows)
    if dropped:
        _prune_unused_images(world_dir, rows, candidates=dropped)
    return new


@synchronized
def delete(world_dir: str, board_id: Any, revision: Any) -> List[Dict[str, Any]]:
    """Remove a board, if it is still the one the author last read."""
    rows = boards(world_dir)
    at = next((index for index, row in enumerate(rows) if row["id"] == str(board_id or "")), None)
    if at is None:
        raise KeyError(Text("Story canvas not found"))
    if revision != rows[at]["revision"]:
        raise CanvasConflict(rows[at])
    removed = rows.pop(at)
    _write(world_dir, rows, [removed, *_store(world_dir)["trash"]])
    return rows


def trash(world_dir: str) -> list:
    return [summary(row) for row in _store(world_dir)["trash"]]


@synchronized
def restore(world_dir: str, board_id: Any) -> dict:
    store = _store(world_dir)
    rows, deleted = store["boards"], store["trash"]
    found = next((row for row in deleted if row["id"] == board_id), None)
    if found is None:
        raise KeyError(Text("Story canvas not found"))
    if len(rows) >= MAX_BOARDS:
        raise _invalid("A world holds at most 40 story canvases. Delete one first.")
    deleted.remove(found)
    found["revision"] += 1
    found["updated"] = int(time.time())
    _write(world_dir, rows + [found], deleted)
    return found


@synchronized
def add_image(world_dir: str, data: Any) -> Dict[str, Any]:
    """Keep a picture the author added (a data URL or plain base64), as PNG
    or JPEG at most 2,048 pixels on a side; the file the card names.

    The same picture added twice is kept once."""
    from PIL import Image, ImageOps
    text = str(data or "")
    if text.startswith("data:"):
        text = text.split(",", 1)[-1]
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise _invalid("This picture could not be read. Use a PNG, JPEG or WebP image.") from None
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise _invalid("Pictures on a story canvas can be at most 12 MB.")
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            if opened.format not in ("PNG", "JPEG", "WEBP", "GIF"):
                raise _invalid("This picture could not be read. Use a PNG, JPEG or WebP image.")
            if opened.width * opened.height > 80_000_000:
                raise _invalid("This picture is too large.")
            picture = ImageOps.exif_transpose(opened)
            picture.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            alpha = picture.mode in ("RGBA", "LA", "P") and picture.convert("RGBA").getextrema()[3][0] < 255
            picture = picture.convert("RGBA" if alpha else "RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise _invalid("This picture could not be read. Use a PNG, JPEG or WebP image.") from None
    out = io.BytesIO()
    if alpha:
        picture.save(out, format="PNG", optimize=True)
        suffix = "png"
    else:
        picture.save(out, format="JPEG", quality=88)
        suffix = "jpg"
    body = out.getvalue()
    folder = Path(world_dir) / IMAGE_DIR
    if folder.is_symlink():
        raise _invalid()
    folder.mkdir(exist_ok=True)
    name = f"{hashlib.sha256(body).hexdigest()[:20]}.{suffix}"
    target = folder / name
    if not target.exists():
        atomic_write_bytes(target, body)
    return {"image": f"{IMAGE_DIR}/{name}", "width": picture.width, "height": picture.height}


def map_sources(world_dir: str) -> List[Dict[str, Any]]:
    """The saved map pictures a crop can be taken from, with each file's
    stamp so the page asks for it again after a rebuild redraws it."""
    from .map_catalog import STATIC_MAP_VIEWS
    out, seen = [], set()

    def add(file: str, title: str) -> None:
        path = os.path.join(world_dir, file)
        if file in seen or not os.path.isfile(path):
            return
        seen.add(file)
        out.append({"file": file, "title": title, "stamp": int(os.path.getmtime(path))})

    # A flat world's sheet (world/flat_world.py) before the globe's names.
    add("maps/relief.png", "Physical relief")
    for view in STATIC_MAP_VIEWS:
        if view.get("layout") in _MAP_LAYOUTS_SKIPPED:
            continue
        for file in view.get("filenames") or (view.get("filename"),):
            if file and not os.path.basename(file).startswith("__"):
                add(file, view["title"])
    add("imported_map.png", "Your map, as imported")
    # Atlas plates are full map sheets. Ignore thumbnails and tile caches.
    root = Path(world_dir).resolve()
    for pattern in ("continents/*/atlas/*.png", "continents/*/atlas/*/*.png", "regions/*/card.png",
                    "regions/*/*/atlas/*.png", "regions/*/*/atlas/*/*.png"):
        for path in sorted(root.glob(pattern)):
            if path.stem.endswith("-thumb") or not path.resolve().is_relative_to(root):
                continue
            relative = path.relative_to(root)
            scope, identifier = relative.parts[:2]
            if scope == "regions":
                from .manifest import read_json
                record = read_json(str(root / scope / identifier / "region.json"), {})
                name = (record or {}).get("name") or identifier
            else:
                name = Text("Continent {number}", number=identifier)
            title = re.sub(r"-[0-9a-f]{16}$", "", path.stem).replace("-", " ")
            detail = " · ".join(relative.parts[2:-1]).replace("atlas", "").strip(" ·")
            add(relative.as_posix(), Joined(filter(None, (name, detail, title if title != "card" else "")), " · "))
    from .closer_sheets import saved
    for sheet in saved(world_dir):
        out.append({"file": "closer-maps/" + sheet["key"], "title": sheet["title"], "stamp": sheet["stamp"]})
    return out


def _gazetteer(world_dir: str) -> Dict[str, Dict[str, Any]]:
    from .gazetteer import build_gazetteer_index
    from .lore_scope import with_lore
    from .manifest import shared_reads
    try:
        with shared_reads():
            index = with_lore(build_gazetteer_index(world_dir), world_dir)
    except (OSError, ValueError, KeyError):
        return {}
    return {str(row.get("id")): row for row in index.get("entries") or [] if isinstance(row, Mapping)}


def _pointer_cards(world_dir: str) -> Dict[str, Any]:
    from .gazetteer import build_gazetteer_cards
    from .manifest import shared_reads
    try:
        with shared_reads():
            return build_gazetteer_cards(world_dir)
    except (OSError, ValueError, KeyError):
        return {}


def resolve(world_dir: str, value: Mapping[str, Any]) -> Dict[str, Any]:
    """What each card that names the world shows now: its name, kind and
    line, a realm's arms and first facts; ``missing`` for an id the world
    no longer has. And whether each map and picture is still there."""
    wanted = {card["ref"] for card in value.get("cards") or [] if card.get("ref")}
    refs: Dict[str, Dict[str, Any]] = {}
    if wanted:
        index = _gazetteer(world_dir)
        pointers = _pointer_cards(world_dir) if any(ref.split(":", 1)[0] in ("realms", "cities", "cultures", "religions")
                                                    for ref in wanted) else {}
        for ref in sorted(wanted):
            row = index.get(ref)
            if row is None:
                refs[ref] = {"missing": True}
                continue
            # The kind and line keep their messages (world/ui_text.py), so
            # the page and the exports say them in the reader's language.
            label = row.get("kind_label") or ""
            found = {"name": str(row.get("name") or ""), "kind": str(row.get("kind") or ""),
                     "kind_label": Text(label) if label else "", "subtitle": row.get("subtitle") or "",
                     "lat": row.get("lat"), "lon": row.get("lon")}
            pointer = pointers.get(ref) if isinstance(pointers, Mapping) else None
            if isinstance(pointer, Mapping):
                if pointer.get("arms"):
                    found["arms"] = str(pointer["arms"])
                found["facts"] = [{"label": fact.get("label") or "", "value": fact.get("value") or ""}
                                  for fact in (pointer.get("facts") or [])[:3] if isinstance(fact, Mapping)]
            refs[ref] = found
    files = {}
    sheets = None
    for card in value.get("cards") or []:
        name = card.get("map") or card.get("image")
        if name and name not in files:
            if name.startswith("closer-maps/"):
                from .closer_sheets import saved
                if sheets is None:
                    sheets = {row["key"]: row["stamp"] for row in saved(world_dir)}
                files[name] = sheets.get(name.removeprefix("closer-maps/"))
                continue
            path = os.path.join(world_dir, name)
            files[name] = int(os.path.getmtime(path)) if os.path.isfile(path) else None
    return {"refs": refs, "files": files}


def player_view(value: Mapping[str, Any]) -> Dict[str, Any]:
    """The board as the players see it: no hidden card, no hidden string,
    and no string to or from a card they are not shown."""
    cards = [card for card in value.get("cards") or [] if not card.get("hidden")]
    shown = {card["id"] for card in cards}
    links = [link for link in value.get("links") or []
             if not link.get("hidden") and link["from"] in shown and link["to"] in shown]
    return {**value, "cards": cards, "links": links}


def search_entities(world_dir: str, query: str = "", group: str = "", kind: str = "",
                    limit: int = 30) -> Dict[str, Any]:
    """The gazetteer's matches for a card about to be pinned."""
    from .gazetteer import build_gazetteer_index, search_gazetteer
    from .lore_scope import with_lore
    from .manifest import shared_reads
    with shared_reads():
        index = with_lore(build_gazetteer_index(world_dir), world_dir)
    found = search_gazetteer(index, query, kind, group, limit)
    return {"entries": [{"id": row["id"], "name": str(row.get("name") or ""), "kind": row.get("kind"),
                         "kind_label": str(row.get("kind_label") or ""), "subtitle": str(row.get("subtitle") or "")}
                        for row in found["entries"]],
            "total": found["total"]}
