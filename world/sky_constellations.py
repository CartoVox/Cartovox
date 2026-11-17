"""The author's own night sky: stars moved, added and removed, and figures
drawn, laid over the catalogue the Sky observatory generates.

A tester asked to "edit the night sky to move the stars around and/or create
/delete the connections between stars ourselves". The observatory
(world/sky_observatory.py) draws a fictional catalogue of stars from the
world's seed and joins twelve figures through its brightest stars; this file
keeps what the author changed about that sky, beside the world in
``sky_constellations.json``:

* a *moved* generated star (a new place, brightness or colour), or a
  *removed* one;
* a star the author *added*, with its own id (``s1``), place and brightness;
* a *figure*: a name, an optional colour and its lines, each line a pair of
  stars. A figure made from a generated one names it (``from``) so the
  generated figure gives way to it; a deleted generated figure is a figure
  entry saying so.

Places are right ascension and declination in the catalogue's own frame
(year 0 of the axis's wobble), so a rebuild that changes the orbit turns the
author's stars with the rest of the sky. Every generated star the edits name
is *anchored*: where it stood and how bright it was when the edits were
saved. If the generated catalogue changes under them (another sky seed), a
generated star that is no longer where its anchor says is gone; the author's
references to it become an author star of their own (``k12``) at the place it
had, so a figure keeps its shape.

The editor sends the whole edited sky (:func:`edits_from_sky`) and the file
keeps only what differs from the generated one; :func:`merge` lays it back
over the catalogue for every reader: the night sky, the star charts and the
catalogue export. Nothing here is read by generation.
"""
from __future__ import annotations

import math
import os
import re
import threading
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .manifest import atomic_write_json, load_json
from .ui_text import Text

FILE = "sky_constellations.json"
SCHEMA_VERSION = 1
MAX_ADDED_STARS = 600
MAX_FIGURES = 64
MAX_LINES = 240
NAME_LIMIT = 80
#: Brightness an author may give a star, as an apparent magnitude: brighter
#: than the brightest generated star, and fainter than the faintest drawn.
MAGNITUDE_RANGE = (-3.0, 7.0)
#: A generated star more than this far from its anchor, degrees, or this much
#: brighter or fainter, is not the star the edits were made against.
ANCHOR_TOLERANCE_DEG = 0.01
ANCHOR_MAGNITUDE_TOLERANCE = 0.02
#: Closer than this, degrees, an edited star still stands where it was made.
SAME_PLACE_DEG = 1e-4
_ID = re.compile(r"[A-Za-z0-9_-]{1,24}\Z")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}\Z")
_LOCK = threading.Lock()


class ConstellationConflict(ValueError):
    """The sky changed in another window since the editor read it."""


def path(world_dir: str) -> str:
    return os.path.join(str(world_dir), FILE)


def empty() -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "anchors": {},
            "stars": {"moved": {}, "removed": [], "added": []}, "figures": []}


def is_empty(edits: Mapping[str, Any]) -> bool:
    stars = edits.get("stars") or {}
    return not (stars.get("moved") or stars.get("removed") or stars.get("added")
                or edits.get("figures"))


# --- Cleaning ---------------------------------------------------------------


def _number(value: Any, low: float, high: float, what: str) -> float:
    if isinstance(value, bool):
        value = None
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(Text("{what} must be a number from {low} to {high}",
                              what=Text(what), low=low, high=high))
    return round(number, 6)


def _name(value: Any) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > NAME_LIMIT
            or any(ord(c) < 32 for c in value)):
        raise ValueError(Text("Give a constellation a name of 1 to 80 characters"))
    return value.strip()


def _colour(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not _COLOUR.match(value):
        raise ValueError(Text("A colour is written as #rrggbb"))
    return value.lower()


def _author_id(value: Any) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise ValueError(Text("A star of your own needs an id of letters and digits"))
    return value


def _ref(value: Any, count: Optional[int] = None) -> Any:
    """A star reference: a generated star's number, or an author star's id."""
    if isinstance(value, bool):
        raise ValueError(Text("A line joins two stars"))
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        number = int(value)
        if number < 0 or (count is not None and number >= count):
            raise ValueError(Text("A line joins two stars"))
        return number
    return _author_id(value)


def _place(raw: Mapping[str, Any]) -> Dict[str, float]:
    return {"ra_deg": _number(raw.get("ra_deg"), -360.0, 720.0, "Right ascension") % 360.0,
            "dec_deg": _number(raw.get("dec_deg"), -90.0, 90.0, "Declination")}


def _star(raw: Any, *, author: bool) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(Text("A star needs a place in the sky"))
    out: Dict[str, Any] = {}
    if author:
        out["id"] = _author_id(raw.get("id"))
    out.update(_place(raw))
    out["magnitude"] = _number(raw.get("magnitude"), *MAGNITUDE_RANGE, "Brightness")
    colour = _colour(raw.get("colour"))
    if colour:
        out["colour"] = colour
    return out


def _lines(raw: Any, count: Optional[int]) -> List[List[Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_LINES:
        raise ValueError(Text("A constellation has at most {count} lines", count=MAX_LINES))
    out, seen = [], set()
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(Text("A line joins two stars"))
        a, b = _ref(pair[0], count), _ref(pair[1], count)
        key = frozenset((a, b))
        if a == b or key in seen:
            continue
        seen.add(key)
        out.append([a, b])
    return out


def _figure(raw: Any, count: Optional[int]) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(Text("A constellation needs a name and its lines"))
    out: Dict[str, Any] = {}
    source = raw.get("from")
    if source is not None:
        if (not isinstance(source, Mapping) or not isinstance(source.get("index"), int)
                or isinstance(source.get("index"), bool) or source["index"] < 0):
            raise ValueError(Text("A constellation needs a name and its lines"))
        out["from"] = {"index": int(source["index"]), "anchor": _ref(source.get("anchor"), count)}
        if not isinstance(out["from"]["anchor"], int):
            raise ValueError(Text("A constellation needs a name and its lines"))
    if raw.get("deleted"):
        if "from" not in out:
            raise ValueError(Text("Only a generated constellation is kept as deleted"))
        out["deleted"] = True
        return out
    out["id"] = _author_id(raw.get("id"))
    out["name"] = _name(raw.get("name"))
    colour = _colour(raw.get("colour"))
    if colour:
        out["colour"] = colour
    out["lines"] = _lines(raw.get("lines", []), count)
    return out


def clean(raw: Any) -> Dict[str, Any]:
    """The saved edits, checked: a damaged file is refused, never guessed at."""
    if not isinstance(raw, Mapping):
        raise ValueError(Text("The sky edits must be an object"))
    if raw.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
        raise ValueError(Text("Unsupported sky edits version"))
    out = empty()
    anchors = raw.get("anchors") or {}
    if not isinstance(anchors, Mapping):
        raise ValueError(Text("The sky edits must be an object"))
    for key, row in anchors.items():
        if not str(key).isdigit() or not isinstance(row, (list, tuple)) or len(row) != 3:
            raise ValueError(Text("The sky edits must be an object"))
        out["anchors"][str(int(key))] = [
            _number(row[0], 0.0, 360.0, "Right ascension"),
            _number(row[1], -90.0, 90.0, "Declination"),
            _number(row[2], -30.0, 30.0, "Brightness")]
    stars = raw.get("stars") or {}
    if not isinstance(stars, Mapping):
        raise ValueError(Text("The sky edits must be an object"))
    moved = stars.get("moved") or {}
    if not isinstance(moved, Mapping):
        raise ValueError(Text("The sky edits must be an object"))
    for key, row in moved.items():
        if not str(key).isdigit():
            raise ValueError(Text("A line joins two stars"))
        out["stars"]["moved"][str(int(key))] = _star(row, author=False)
    removed = stars.get("removed") or []
    if not isinstance(removed, list):
        raise ValueError(Text("The sky edits must be an object"))
    out["stars"]["removed"] = sorted({_ref(value) for value in removed if not isinstance(value, str)})
    added = stars.get("added") or []
    if not isinstance(added, list) or len(added) > MAX_ADDED_STARS:
        raise ValueError(Text("Add at most {count} stars of your own", count=MAX_ADDED_STARS))
    ids = set()
    for row in added:
        star = _star(row, author=True)
        if star["id"] in ids:
            raise ValueError(Text("Two stars of your own share an id"))
        ids.add(star["id"])
        out["stars"]["added"].append(star)
    figures = raw.get("figures") or []
    if not isinstance(figures, list) or len(figures) > MAX_FIGURES + 32:
        raise ValueError(Text("Keep at most {count} constellations", count=MAX_FIGURES))
    out["figures"] = [_figure(row, None) for row in figures]
    return out


# --- Reading and saving -----------------------------------------------------


def read(world_dir: str) -> Dict[str, Any]:
    """The saved edits, or none. A damaged file raises: the author's sky is
    never silently replaced by the generated one."""
    target = path(world_dir)
    if not os.path.isfile(target):
        return empty()
    return clean(load_json(target))


def write(world_dir: str, edits: Mapping[str, Any]) -> None:
    edits = clean(edits)
    target = path(world_dir)
    with _LOCK:
        if is_empty(edits):
            # Back to the generated sky: nothing of the author's is left.
            if os.path.isfile(target):
                os.remove(target)
            return
        atomic_write_json(target, edits)


# --- The generated sky and the author's over it -----------------------------


def radec(vectors: np.ndarray):
    vectors = np.asarray(vectors, dtype=float).reshape(-1, 3)
    ra = np.degrees(np.arctan2(vectors[:, 1], vectors[:, 0])) % 360.0
    dec = np.degrees(np.arcsin(np.clip(vectors[:, 2], -1.0, 1.0)))
    return ra, dec


def vector(ra_deg: float, dec_deg: float) -> np.ndarray:
    ra, dec = math.radians(ra_deg), math.radians(dec_deg)
    return np.array([math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec)])


def _apart_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0))))


def _alive(ref: int, generated: Mapping[str, Any], anchors: Mapping[str, Sequence[float]]) -> bool:
    """Whether generated star ``ref`` is still the star the edits were made against."""
    vectors, mags = generated["vectors"], generated["magnitudes"]
    if ref < 0 or ref >= len(vectors):
        return False
    anchor = anchors.get(str(ref))
    if anchor is None:
        return True
    return (_apart_deg(vectors[ref], vector(anchor[0], anchor[1])) <= ANCHOR_TOLERANCE_DEG
            and abs(float(mags[ref]) - float(anchor[2])) <= ANCHOR_MAGNITUDE_TOLERANCE)


def kept_id(ref: int) -> str:
    """The id an author star takes when the generated star it was is gone."""
    return f"k{int(ref)}"


def merge(generated: Mapping[str, Any], edits: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The sky the author sees: the generated catalogue with their edits over it.

    ``generated`` holds the catalogue's year-0 ``vectors`` and ``magnitudes``
    (a star's id is its row), its ``figures`` (``{index, name, anchor,
    edges}``) and its ``named`` stars (id to ``{name, meaning}``). The
    answer's stars are ``ids`` with ``vectors``, ``magnitudes`` and
    ``colours`` row for row; its figures are ``{id, name, edges}`` with
    ``from`` (the generated figure's index) on one the author has not made
    from nothing, ``colour`` where set and ``edited``; ``kept`` lists the
    author stars that stand for generated stars no longer there.
    """
    edits = edits or empty()
    anchors = edits.get("anchors") or {}
    vectors = np.asarray(generated["vectors"], dtype=float)
    mags = np.asarray(generated["magnitudes"], dtype=float)
    moved = {int(key): row for key, row in (edits.get("stars") or {}).get("moved", {}).items()}
    removed = set((edits.get("stars") or {}).get("removed", []))
    added = list((edits.get("stars") or {}).get("added", []))

    ids: List[Any] = []
    rows: List[np.ndarray] = []
    out_mags: List[float] = []
    colours: List[Optional[str]] = []
    edited: List[bool] = []
    remap: Dict[Any, Any] = {}
    broken = set()
    named = dict(generated.get("named") or {})

    for ref in range(len(vectors)):
        if ref in removed and _alive(ref, generated, anchors):
            remap[ref] = None
            continue
        row = moved.get(ref)
        if row is not None and _alive(ref, generated, anchors):
            ids.append(ref)
            rows.append(vector(row["ra_deg"], row["dec_deg"]))
            out_mags.append(float(row["magnitude"]))
            colours.append(row.get("colour"))
            edited.append(True)
        else:
            ids.append(ref)
            rows.append(vectors[ref])
            out_mags.append(float(mags[ref]))
            colours.append(None)
            edited.append(False)
        remap[ref] = ref

    # Generated stars the edits name that are gone: the author's own now,
    # where they stood (moved there, or as anchored).
    referenced = set(moved) | removed | {ref for figure in edits.get("figures") or []
                                         for line in figure.get("lines", []) for ref in line
                                         if isinstance(ref, int)}
    referenced |= {figure["from"]["anchor"] for figure in edits.get("figures") or []
                   if figure.get("from")}
    for ref in sorted(referenced):
        if _alive(ref, generated, anchors):
            continue
        broken.add(ref)
        if ref in removed:
            remap_value = None
        else:
            source = moved.get(ref)
            anchor = anchors.get(str(ref))
            if source is None and anchor is None:
                remap_value = None
            else:
                place = (source["ra_deg"], source["dec_deg"]) if source else (anchor[0], anchor[1])
                ids.append(kept_id(ref))
                rows.append(vector(*place))
                out_mags.append(float(source["magnitude"] if source else anchor[2]))
                colours.append(source.get("colour") if source else None)
                edited.append(True)
                remap_value = kept_id(ref)
        remap[("gone", ref)] = remap_value

    for star in added:
        ids.append(star["id"])
        rows.append(vector(star["ra_deg"], star["dec_deg"]))
        out_mags.append(float(star["magnitude"]))
        colours.append(star.get("colour"))
        edited.append(True)
        remap[star["id"]] = star["id"]

    def target(ref: Any) -> Any:
        if isinstance(ref, int) and ref in broken:
            return remap.get(("gone", ref))
        return remap.get(ref)

    def lines(pairs: Iterable[Sequence[Any]], own: bool = True) -> List[List[Any]]:
        # The author's lines name the stars they were drawn to; a generated
        # figure's name the catalogue's stars as they are now.
        find = target if own else remap.get
        out, seen = [], set()
        for a, b in pairs:
            a, b = find(a), find(b)
            key = frozenset((a, b))
            if a is None or b is None or a == b or key in seen:
                continue
            seen.add(key)
            out.append([a, b])
        return out

    by_index: Dict[int, Mapping[str, Any]] = {}
    extra: List[Mapping[str, Any]] = []
    gen_figures = list(generated.get("figures") or [])
    for figure in edits.get("figures") or []:
        source = figure.get("from")
        if source:
            index = source["index"]
            matches = (index < len(gen_figures) and gen_figures[index]["anchor"] == source["anchor"]
                       and source["anchor"] not in broken)
            if matches:
                by_index[index] = figure
                continue
            if figure.get("deleted"):
                continue
        extra.append(figure)

    figures: List[Dict[str, Any]] = []
    for figure in gen_figures:
        index = figure["index"]
        own = by_index.get(index)
        if own is None:
            figures.append({"id": f"g{index}", "from": index, "name": figure["name"],
                            "edges": lines(figure["edges"], own=False), "edited": False})
        elif not own.get("deleted"):
            figures.append({"id": own["id"], "from": index, "name": own["name"],
                            **({"colour": own["colour"]} if own.get("colour") else {}),
                            "edges": lines(own["lines"]), "edited": True})
    for own in extra:
        figures.append({"id": own["id"], "name": own["name"],
                        **({"colour": own["colour"]} if own.get("colour") else {}),
                        "edges": lines(own["lines"]), "edited": True})

    for ref in list(named):
        if remap.get(ref) is None:
            named.pop(ref)
    return {"ids": ids, "vectors": np.array(rows).reshape(-1, 3), "magnitudes": np.array(out_mags),
            "colours": colours, "edited": edited, "named": named, "figures": figures,
            "kept": sorted(kept_id(ref) for ref in broken if target(ref) is not None)}


def edits_from_sky(generated: Mapping[str, Any], sky: Any) -> Dict[str, Any]:
    """What an edited sky changes from the generated one, as the file keeps it.

    ``sky`` is the editor's whole sky: ``stars`` (``{id, ra_deg, dec_deg,
    magnitude, colour?}``, a generated star by its number, an author star by
    its own id) and ``figures`` (``{id, from?, name, colour?, edges}``).
    """
    if not isinstance(sky, Mapping):
        raise ValueError(Text("The sky edits must be an object"))
    vectors = np.asarray(generated["vectors"], dtype=float)
    mags = np.asarray(generated["magnitudes"], dtype=float)
    count = len(vectors)
    gen_ra, gen_dec = radec(vectors)
    stars = sky.get("stars")
    figures = sky.get("figures")
    if not isinstance(stars, list) or not isinstance(figures, list):
        raise ValueError(Text("The sky edits must be an object"))
    if len(figures) > MAX_FIGURES:
        raise ValueError(Text("Keep at most {count} constellations", count=MAX_FIGURES))
    edits = empty()
    anchored = set()
    present = set()
    for raw in stars:
        if not isinstance(raw, Mapping):
            raise ValueError(Text("A star needs a place in the sky"))
        ref = _ref(raw.get("id"), count)
        if ref in present:
            raise ValueError(Text("Two stars of your own share an id"))
        present.add(ref)
        if isinstance(ref, str):
            edits["stars"]["added"].append(_star(raw, author=True))
            continue
        star = _star(raw, author=False)
        same = (_apart_deg(vector(star["ra_deg"], star["dec_deg"]), vectors[ref]) <= SAME_PLACE_DEG
                and abs(star["magnitude"] - float(mags[ref])) < 0.005 and not star.get("colour"))
        if not same:
            edits["stars"]["moved"][str(ref)] = star
            anchored.add(ref)
    if len(edits["stars"]["added"]) > MAX_ADDED_STARS:
        raise ValueError(Text("Add at most {count} stars of your own", count=MAX_ADDED_STARS))
    edits["stars"]["removed"] = [ref for ref in range(count) if ref not in present]
    anchored |= set(edits["stars"]["removed"])

    gen_figures = list(generated.get("figures") or [])
    seen_from = set()
    seen_ids = set()
    for raw in figures:
        if not isinstance(raw, Mapping):
            raise ValueError(Text("A constellation needs a name and its lines"))
        figure_id = _author_id(raw.get("id"))
        if figure_id in seen_ids:
            raise ValueError(Text("Two constellations share an id"))
        seen_ids.add(figure_id)
        lines = _lines(raw.get("edges", raw.get("lines", [])), count)
        for line in lines:
            for ref in line:
                if ref not in present:
                    raise ValueError(Text("A line joins two stars"))
        name = _name(raw.get("name"))
        colour = _colour(raw.get("colour"))
        source = raw.get("from")
        entry = {"id": figure_id, "name": name, **({"colour": colour} if colour else {}),
                 "lines": lines}
        if isinstance(source, int) and not isinstance(source, bool) and 0 <= source < len(gen_figures) \
                and source not in seen_from:
            seen_from.add(source)
            base = gen_figures[source]
            # The generated figure as the author sees it: without the
            # lines to stars they removed.
            shown = {frozenset(e) for e in base["edges"] if e[0] in present and e[1] in present}
            if name == base["name"] and not colour and {frozenset(line) for line in lines} == shown:
                continue
            entry = {"from": {"index": source, "anchor": int(base["anchor"])}, **entry}
            anchored.add(int(base["anchor"]))
        edits["figures"].append(entry)
        anchored |= {ref for line in lines for ref in line if isinstance(ref, int)}
    for figure in gen_figures:
        if figure["index"] not in seen_from:
            edits["figures"].append({"from": {"index": figure["index"], "anchor": int(figure["anchor"])},
                                     "deleted": True})
            anchored.add(int(figure["anchor"]))
    edits["anchors"] = {str(ref): [round(float(gen_ra[ref]), 6), round(float(gen_dec[ref]), 6),
                                   round(float(mags[ref]), 4)] for ref in sorted(anchored)}
    return clean(edits)


def sky_rows(merged: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The merged stars as the editor reads them, in the catalogue's frame."""
    ra, dec = radec(merged["vectors"])
    out = []
    for i, ref in enumerate(merged["ids"]):
        row = {"id": ref, "ra_deg": round(float(ra[i]), 6), "dec_deg": round(float(dec[i]), 6),
               "magnitude": round(float(merged["magnitudes"][i]), 3)}
        if merged["colours"][i]:
            row["colour"] = merged["colours"][i]
        named = merged["named"].get(ref)
        if named:
            row["name"] = named["name"]
        out.append(row)
    return out


# --- The editor's reads and saves -------------------------------------------


def _world_sky(world_dir: str):
    """The saved world's generated sky (names and all) and how the wobble
    turns the catalogue's frame into this year's sky."""
    from .sky_observatory import _saved_sky, axis_of, generated_sky, named_setup, precessed_stars
    cfg, setup = _saved_sky(world_dir)
    generated = generated_sky(cfg, named_setup(world_dir, cfg, setup))
    # Row by row: a star's catalogue vector times this is where it stands now.
    frame = precessed_stars(np.eye(3), axis_of(world_dir, cfg))
    return generated, np.asarray(frame, dtype=float)


def _figure_rows(figures: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for figure in figures:
        row = {"id": figure.get("id", f"g{figure.get('index')}"), "name": figure["name"],
               "edges": [list(edge) for edge in figure["edges"]]}
        source = figure.get("from", figure.get("index"))
        if source is not None:
            row["from"] = int(source)
        if figure.get("colour"):
            row["colour"] = figure["colour"]
        out.append(row)
    return out


def editor(world_dir: str) -> Dict[str, Any]:
    """What the constellation editor opens on: the author's sky and the
    generated one, in the catalogue's frame, the ``frame`` that turns it into
    this year's sky, and the ``revision`` a save must name."""
    from .sky_observatory import revision
    stamp = revision(world_dir)
    generated, frame = _world_sky(world_dir)
    merged = merge(generated, read(world_dir))
    plain = merge(generated, None)
    if revision(world_dir) != stamp:
        raise ConstellationConflict(Text("The sky changed while it was read; open the editor again"))
    return {"schema_version": SCHEMA_VERSION, "revision": stamp,
            "frame": [[round(float(v), 9) for v in row] for row in frame],
            "stars": sky_rows(merged), "figures": _figure_rows(merged["figures"]),
            "kept": merged["kept"],
            "generated": {"stars": sky_rows(plain), "figures": _figure_rows(generated["figures"])},
            "limits": {"magnitude": list(MAGNITUDE_RANGE), "added_stars": MAX_ADDED_STARS,
                       "figures": MAX_FIGURES, "lines": MAX_LINES}}


def save(world_dir: str, body: Any) -> Dict[str, Any]:
    """Keep the editor's sky (``{revision, sky: {stars, figures}}``), or
    refuse it when the sky changed in another window since it was read."""
    from .sky_observatory import revision
    if not isinstance(body, Mapping):
        raise ValueError(Text("The sky edits must be an object"))
    if body.get("revision") != revision(world_dir):
        raise ConstellationConflict(Text("The sky changed in another window; open the editor again"))
    generated, _frame = _world_sky(world_dir)
    write(world_dir, edits_from_sky(generated, body.get("sky")))
    return editor(world_dir)
