"""The author's corrections to an atlas's lettering, kept with the world.

The placer (world/atlas.py ``_draw_labels``) decides every name's place, size
and survival from the plate's room and a fixed hierarchy. Most of the time
that is right; when it is not, an author wants to say so once and have every
redraw -- the plate on the Atlas screen, an exported sheet, the bound atlas
-- honour it, not to fight the placer by renaming things.

Two kinds of correction live in ``atlas_label_edits.json``:

* **Categories**, atlas-wide: a size, a priority (which names claim room
  first, and how large a share of the sheet they are offered) and whether
  the category is lettered at all, for continents, realms, regional names,
  oceans, rivers, capitals, cities, towns and sea lanes. Regional names are
  everything named that is a region (world/atlas_regions.py): natural
  regions, the author's own regions, ranges, deserts and sand seas, forests
  and wetlands, places of power, walls and built islands.
* **Labels**, per plate: a name moved (``at`` as latitude/longitude on a
  plate-carree sheet, ``xy`` as a share of the sheet on a projected world
  sheet), turned (``angle``, degrees anticlockwise), resized (``size``),
  hidden, or marked ``always`` -- set even when the placer finds no clear
  room for it.

Labels are keyed by the place's own id, ``<bucket>:<id>`` -- ``cities:C3``,
``realms:C2``, ``rivers:R4`` -- the ids naming keeps through a rebuild, so
an edit follows its place (:func:`carry`, called from
world/name_continuity.carry_author_data) and an edit for a place the rebuild
did not find is let go. Plates are keyed by their file stem.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple

FILENAME = "atlas_label_edits.json"
SCHEMA_VERSION = 1

#: The lettering categories, in their default order of claim on a plate:
#: capitals first, then realm names, regions, the seas, continents, the town
#: tiers, and the minor features last. The placer sets them in this order, so
#: when a sheet runs out of room it is always the later ones that give way.
CATEGORIES = ("capital", "realm", "region", "ocean", "continent", "city",
              "town", "river", "lane")
DEFAULT_RANK = {name: rank for rank, name in enumerate(CATEGORIES)}
PRIORITIES = ("higher", "normal", "lower")
#: How far a priority moves a category along the order: past its neighbour,
#: not to the front. A capital never gives up its place at the head.
PRIORITY_SHIFT = {"higher": -1.5, "normal": 0.0, "lower": 1.5}

SIZE_RANGE = (0.5, 2.0)
LABEL_SIZE_RANGE = (0.4, 3.0)

#: Which categories a label id's bucket can belong to.
REF_CATEGORIES = {
    "cities": ("capital", "city", "town"), "realms": ("realm",),
    "continents": ("continent",), "ranges": ("region",), "powers": ("region",),
    "built": ("region",), "walls": ("region",), "lands": ("region",),
    "deserts": ("region",), "own_regions": ("region",), "rivers": ("river",),
    "lakes": ("river",), "oceans": ("ocean",), "waters": ("ocean",),
    "lanes": ("lane",),
}

#: The editorial budget classes (world/labels.py) each category's names are
#: offered under. A category's priority moves it along the order and also
#: widens or narrows its share of the sheet (:data:`PRIORITY_SHARE`), so one
#: control makes a kind of name more or less prominent. Capitals are always
#: set and have no share to move.
CATEGORY_CLASSES = {
    "realm": ("realm",), "region": ("region", "range", "power"),
    "ocean": ("water",), "continent": ("continent",), "city": ("city",),
    "town": ("town", "village"), "river": ("river",), "lane": ("lane",),
}
PRIORITY_SHARE = {"higher": 1.5, "normal": 1.0, "lower": 0.6}

_REF = re.compile(r"^(?P<bucket>[a-z_]+):(?P<ident>[^\x00-\x1f]{1,160})$")
_PLATE = re.compile(r"^[^/\\\x00-\x1f]{1,160}$")


def empty() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "font": "", "categories": {}, "plates": {}}


def _number(value: Any, low: float, high: float) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(min(high, max(low, number)), 4)


def _category(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    out: Dict[str, Any] = {}
    size = _number(raw.get("size"), *SIZE_RANGE)
    if size is not None and abs(size - 1.0) > 1e-6:
        out["size"] = size
    if raw.get("priority") in ("higher", "lower"):
        out["priority"] = raw["priority"]
    if raw.get("hidden") is True:
        out["hidden"] = True
    return out


def _label(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        return {}
    out: Dict[str, Any] = {}
    at = raw.get("at")
    if isinstance(at, (list, tuple)) and len(at) == 2:
        lat = _number(at[0], -90.0, 90.0)
        lon = _number(at[1], -1080.0, 1080.0)
        if lat is not None and lon is not None:
            out["at"] = [lat, round(((lon + 180.0) % 360.0) - 180.0, 4)]
    xy = raw.get("xy")
    if "at" not in out and isinstance(xy, (list, tuple)) and len(xy) == 2:
        fx, fy = _number(xy[0], 0.0, 1.0), _number(xy[1], 0.0, 1.0)
        if fx is not None and fy is not None:
            out["xy"] = [fx, fy]
    angle = _number(raw.get("angle"), -180.0, 180.0)
    if angle is not None and abs(angle) > 1e-6:
        out["angle"] = angle
    size = _number(raw.get("size"), *LABEL_SIZE_RANGE)
    if size is not None and abs(size - 1.0) > 1e-6:
        out["size"] = size
    if raw.get("hidden") is True:
        out["hidden"] = True
    elif raw.get("always") is True:
        # A hidden name is not drawn at all, so "always" would mean nothing.
        out["always"] = True
    return out


def valid_ref(ref: Any) -> bool:
    match = _REF.match(str(ref)) if isinstance(ref, str) else None
    return bool(match and match.group("bucket") in REF_CATEGORIES)


def normalise(raw: Any) -> Dict[str, Any]:
    """A well-formed edit document; anything malformed is dropped, not fixed."""
    from .author_fonts import is_author_font
    out = empty()
    if not isinstance(raw, Mapping):
        return out
    font = raw.get("font")
    if is_author_font(font):
        out["font"] = font
    categories = raw.get("categories")
    if isinstance(categories, Mapping):
        for name in CATEGORIES:
            row = _category(categories.get(name))
            if row:
                out["categories"][name] = row
    plates = raw.get("plates")
    if isinstance(plates, Mapping):
        for stem, plate in plates.items():
            if not isinstance(stem, str) or not _PLATE.match(stem) or not isinstance(plate, Mapping):
                continue
            labels = plate.get("labels")
            kept = {}
            if isinstance(labels, Mapping):
                for ref, row in labels.items():
                    if not valid_ref(ref):
                        continue
                    edit = _label(row)
                    if edit:
                        kept[ref] = edit
            if kept:
                out["plates"][stem] = {"labels": dict(sorted(kept.items()))}
    out["plates"] = dict(sorted(out["plates"].items()))
    return out


def is_empty(doc: Mapping[str, Any]) -> bool:
    return not doc.get("font") and not doc.get("categories") and not doc.get("plates")


def load(world_dir: Optional[str]) -> Dict[str, Any]:
    """The world's edits, normalised; a world without any has none."""
    if not world_dir:
        return empty()
    from .manifest import read_json
    return normalise(read_json(os.path.join(world_dir, FILENAME), {}))


def save(world_dir: str, raw: Any) -> Dict[str, Any]:
    """Write the edits (normalised), or remove the file when none are left."""
    doc = normalise(raw)
    path = os.path.join(world_dir, FILENAME)
    if is_empty(doc):
        if os.path.isfile(path):
            os.remove(path)
        return doc
    from .manifest import atomic_write_json
    atomic_write_json(path, doc)
    return doc


def plate_stem(plate: Any) -> str:
    """A plate's key: its file stem, without the folder, extension or the
    no-label companion's suffix, so both variants share one set of edits."""
    stem = os.path.splitext(os.path.basename(str(plate or "")))[0]
    return stem.removesuffix("-unlabelled")


def pass_order(categories: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """The categories in the order the placer sets them on a plate."""
    def rank(name: str) -> Tuple[float, int]:
        if name == "capital":
            return (-10.0, 0)
        shift = PRIORITY_SHIFT.get(str((categories.get(name) or {}).get("priority")), 0.0)
        return (max(0.5, DEFAULT_RANK[name] + shift), DEFAULT_RANK[name])
    return sorted(CATEGORIES, key=rank)


class PlateEdits:
    """One plate's view of the edits: what the placer asks while lettering."""

    def __init__(self, doc: Optional[Mapping[str, Any]] = None, plate: Any = ""):
        doc = normalise(doc or {})
        self.font: str = str(doc.get("font") or "")
        self.categories: Dict[str, Dict[str, Any]] = doc["categories"]
        self.labels: Dict[str, Dict[str, Any]] = (
            doc["plates"].get(plate_stem(plate), {}).get("labels", {}))

    def label(self, ref: Optional[str]) -> Dict[str, Any]:
        return self.labels.get(ref, {}) if ref else {}

    def size(self, category: Optional[str], ref: Optional[str] = None) -> float:
        k = float((self.categories.get(category or "") or {}).get("size", 1.0))
        return k * float(self.label(ref).get("size", 1.0))

    def hidden(self, category: Optional[str], ref: Optional[str] = None) -> bool:
        if (self.categories.get(category or "") or {}).get("hidden"):
            return not self.label(ref).get("always")
        return bool(self.label(ref).get("hidden"))

    def placed_by_author(self, ref: Optional[str]) -> bool:
        edit = self.label(ref)
        return bool(edit.get("at") or edit.get("xy") or "angle" in edit)

    def pinned(self, ref: Optional[str]) -> bool:
        """Set before every other name: moved, turned, or shown always."""
        edit = self.label(ref)
        return self.placed_by_author(ref) or bool(edit.get("always"))

    def pinned_categories(self) -> Set[str]:
        out: Set[str] = set()
        for ref in self.labels:
            if self.pinned(ref):
                out.update(REF_CATEGORIES.get(ref.split(":", 1)[0], ()))
        return out

    def order(self) -> List[str]:
        return pass_order(self.categories)

    def shares(self, limits: Mapping[str, int]) -> Dict[str, int]:
        """The plate's budget limits with each category's priority applied:
        a raised category is offered half as many names again, a lowered
        one fewer. A class the plate offers none of stays at none."""
        out = {name: int(value) for name, value in limits.items()}
        for category, classes in CATEGORY_CLASSES.items():
            share = PRIORITY_SHARE.get(str((self.categories.get(category) or {}).get("priority")), 1.0)
            if share == 1.0:
                continue
            for label_class in classes:
                if out.get(label_class, 0) > 0:
                    out[label_class] = max(1, int(math.floor(out[label_class] * share + 0.5)))
        return out


def carry(doc: Mapping[str, Any],
          fate_of: Callable[[str, str], Tuple[str, Optional[str]]]) -> Tuple[Dict[str, Any], List[Tuple[str, str, Optional[str]]]]:
    """Re-key label edits to the ids their places have now.

    ``fate_of(bucket, ident)`` answers ``("keep" | "move" | "release", id
    now)`` (world/name_continuity ``Fates.of``). Returns the carried
    document and ``(fate, ref, ref now)`` for every edit that moved or was
    let go. A moved edit lands on its place's id over anything keyed to an
    id the previous world never had, as name choices do.
    """
    doc = normalise(doc)
    changes: List[Tuple[str, str, Optional[str]]] = []
    for stem, plate in list(doc["plates"].items()):
        kept, moving = {}, {}
        for ref, edit in plate["labels"].items():
            bucket, _, ident = ref.partition(":")
            fate, new = fate_of(bucket, ident)
            if fate == "keep":
                kept[ref] = edit
            elif fate == "move" and new is not None:
                moving[f"{bucket}:{new}"] = edit
                changes.append(("move", ref, f"{bucket}:{new}"))
            else:
                changes.append(("release", ref, None))
        labels = {**kept, **moving}
        if labels:
            doc["plates"][stem] = {"labels": dict(sorted(labels.items()))}
        else:
            del doc["plates"][stem]
    return doc, changes



def apply_change(doc: Mapping[str, Any], change: Mapping[str, Any]) -> Dict[str, Any]:
    """One edit from the Atlas screen, applied to the saved document.

    ``{"category": name, "edit": {...}}`` sets a category's size, priority
    or hiding (an empty edit restores it); ``{"plate": stem, "ref": id,
    "edit": {...}}`` sets one name's edit on a plate (empty resets it);
    ``{"plate": stem, "reset": true}`` resets a plate; ``{"reset":
    "categories"}`` restores every category. Raises ValueError for a change
    it cannot read, so nothing half-applied is written.
    """
    out = normalise(doc)
    if not isinstance(change, Mapping):
        raise ValueError("A lettering change must be an object")
    if change.get("reset") == "categories":
        out["categories"] = {}
        return out
    if change.get("reset") == "font":
        out["font"] = ""
        return out
    if "font" in change:
        from .author_fonts import is_author_font
        chosen = str(change.get("font") or "").strip()
        if chosen and not is_author_font(chosen):
            raise ValueError("Unknown atlas typeface")
        out["font"] = chosen
        return out
    if "category" in change:
        name = change.get("category")
        if name not in CATEGORIES:
            raise ValueError("Unknown lettering category")
        row = _category(change.get("edit"))
        if row:
            out["categories"][name] = row
        else:
            out["categories"].pop(name, None)
        return out
    stem = plate_stem(change.get("plate"))
    if not stem or not _PLATE.match(stem):
        raise ValueError("A lettering change must name its plate")
    if change.get("reset") is True:
        out["plates"].pop(stem, None)
        return out
    ref = change.get("ref")
    if not valid_ref(ref):
        raise ValueError("A lettering change must name the place by its id")
    labels = dict(out["plates"].get(stem, {}).get("labels", {}))
    edit = _label(change.get("edit"))
    if edit:
        labels[ref] = edit
    else:
        labels.pop(ref, None)
    if labels:
        out["plates"][stem] = {"labels": dict(sorted(labels.items()))}
    else:
        out["plates"].pop(stem, None)
    out["plates"] = dict(sorted(out["plates"].items()))
    return out
