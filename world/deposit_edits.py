"""The author's own deposits: edits laid over the ones the geology places.

A tester asked "Is it possible to manually add resources or change them?".
The deposits (world/deposits.py) are placed from the saved rock on request
and never saved; this file keeps what the author changed about them, beside
the world in ``deposit_edits.json`` with a revision so two windows cannot
overwrite each other:

* an *edit* of a placed deposit -- another kind, a name, a grade or size, a
  status (worked, or known and not worked), hidden from the players, notes,
  a new position -- or its removal;
* a deposit the author *added* at a point of their own;
* the author's own *kinds* ("dragonglass", "spice", "horses"), each with a
  group, a pin shape and, if it is one, the market good it sells as;
* the author's own market *goods* ("dragonglass blades", "moon-salt"), each
  with a group, a unit, a base price and the deposit kinds and species that
  yield it (world/markets.py carries them, priced like any other good).

An edit names the deposit it changes by what the deposit is and where it
lay (``target``: its id, mineral and position), not by its place in the
list: a rebuild that moves the deposit a little keeps the edit, matched to
the nearest deposit of the same mineral within :func:`match_radius_km`, and
one that is gone is reported (``unmatched``) and kept until the author lets
it go or keeps it as their own. Nothing here is read by generation; with no
file, the deposits are exactly the ones the geology places.
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import threading
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .manifest import atomic_write_json, load_json
from .ui_text import Text

FILE = "deposit_edits.json"
SCHEMA_VERSION = 1
MAX_EDITS = 2000
MAX_KINDS = 64
MAX_GOODS = 64
#: What a good of the author's own fetches where it is made, against a
#: cartload of grain (world/markets.py GOODS: grain is 1, diamonds 18).
PRICE_RANGE = (0.1, 100.0)
NAME_LIMIT = 80
NOTES_LIMIT = 2000
#: What the author may say of a deposit's working. Absent: as the world
#: decides (worked when in reach of a town or road).
STATUSES = ("worked", "known")
#: Pin shapes an author's kind may take: the four group shapes and two more.
SHAPES = ("round", "cut", "triangle", "drop", "square", "star")
GROUP_SHAPES = {"metals": "round", "gems": "cut", "other": "triangle", "fuels": "drop"}
#: A grade the author sets reads as this much richness (0..1).
GRADE_RICHNESS = {"poor": 0.2, "workable": 0.45, "rich": 0.7, "legendary": 0.95}
#: Fields an edit may set on a deposit.
FIELDS = ("mineral", "lat", "lon", "name", "grade", "size", "status", "secret", "notes")
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_LOCK = threading.Lock()


class DepositEditConflict(ValueError):
    """The deposit edits changed in another window since they were read."""


def path(world_dir: str) -> str:
    return os.path.join(world_dir, FILE)


def empty() -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "revision": 0, "edits": [], "kinds": [], "goods": []}


def _text(value: Any, limit: int, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError(Text("{what} must be printable text", what=Text(what)))
    value = value.strip()
    if len(value) > limit:
        raise ValueError(Text("{what} is at most {count} characters", what=Text(what), count=limit))
    return value


def _number(value: Any, low: float, high: float, what: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(Text("{what} must be a number from {low} to {high}", what=Text(what), low=low, high=high))
    return round(number, 5)


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:40]
    return slug or "kind"


def clean_kind(raw: Any, own_goods: Iterable[str] = ()) -> Dict[str, Any]:
    """One author kind: ``{id, name, group, shape, good?}``; its good is a
    listed market good or one of the author's own (``own_goods``: their ids)."""
    from .deposits import GROUP_LABELS
    from .markets import LISTED_GOODS
    if not isinstance(raw, Mapping):
        raise ValueError(Text("A kind needs a name, a group and a shape"))
    name = _text(raw.get("name"), 40, "A kind's name")
    if not name:
        raise ValueError(Text("Give the kind a name"))
    group = str(raw.get("group") or "")
    if group not in GROUP_LABELS:
        raise ValueError(Text("Choose the kind's group"))
    shape = str(raw.get("shape") or GROUP_SHAPES[group])
    if shape not in SHAPES:
        raise ValueError(Text("Choose the kind's pin shape"))
    kind_id = str(raw.get("id") or f"custom_{_slug(name)}")
    if not kind_id.startswith("custom_") or not _ID.fullmatch(kind_id):
        raise ValueError(Text("A kind of your own has an id beginning custom_"))
    out = {"id": kind_id, "name": name, "group": group, "shape": shape}
    good = raw.get("good")
    if good not in (None, ""):
        if str(good) not in LISTED_GOODS and str(good) not in set(own_goods):
            raise ValueError(Text("Choose a market good from the list, or none"))
        out["good"] = str(good)
    return out


def clean_good(raw: Any, kinds: Mapping[str, Any], *, authored_species=None) -> Dict[str, Any]:
    """One good of the author's own: ``{id, name, group, unit?, price,
    deposits, species}``. ``group`` is a market group (world/markets.py
    CATEGORIES), ``price`` what one unit fetches where it is made against a
    cartload of grain, ``deposits`` the kinds whose worked deposits yield it
    (listed, or the author's own ``kinds``) and ``species`` those whose range
    near a town yields it (world/species_ranges.py)."""
    from .author_species import ID_PATTERN
    from .deposits import MINERALS_BY_ID
    from .markets import CATEGORY_LABELS, LISTED_GOODS
    from .species_ranges import MAP_SPECIES_BY_ID
    if not isinstance(raw, Mapping):
        raise ValueError(Text("A good needs a name, a group and a price"))
    name = _text(raw.get("name"), 40, "A good's name")
    if not name:
        raise ValueError(Text("Give the good a name"))
    group = str(raw.get("group") or "")
    if group not in CATEGORY_LABELS:
        raise ValueError(Text("Choose the good's group"))
    good_id = str(raw.get("id") or f"own_{_slug(name)}")
    if not good_id.startswith("own_") or not _ID.fullmatch(good_id):
        raise ValueError(Text("A good of your own has an id beginning own_"))
    if name.casefold() in {value[0].casefold() for value in LISTED_GOODS.values()} | set(LISTED_GOODS):
        raise ValueError(Text("That good is in the list already; choose it there"))
    out: Dict[str, Any] = {"id": good_id, "name": name, "group": group,
                           "price": _number(raw.get("price", 1.0), *PRICE_RANGE, "A good's price")}
    unit = _text(raw.get("unit"), 30, "A good's unit")
    if unit:
        out["unit"] = unit
    deposits, species = raw.get("deposits") or [], raw.get("species") or []
    if not isinstance(deposits, list) or not isinstance(species, list):
        raise ValueError(Text("Choose the kinds and species that yield the good"))
    if any(str(kind) not in MINERALS_BY_ID and str(kind) not in kinds for kind in deposits):
        raise ValueError(Text("Choose a kind from the list, or add your own"))
    # A document read keeps authored IDs through restores. A new edit checks
    # the current world's species, so it cannot create a dangling reference.
    available = set(MAP_SPECIES_BY_ID)
    if authored_species is not None:
        available.update(authored_species)
    if any(str(key) not in available and (authored_species is not None or not ID_PATTERN.fullmatch(str(key)))
           for key in species):
        raise ValueError(Text("Choose a species from the list"))
    out["deposits"] = sorted({str(kind) for kind in deposits})
    out["species"] = sorted({str(row) for row in species})
    return out


def _clean_fields(raw: Mapping[str, Any], kinds: Mapping[str, Any]) -> Dict[str, Any]:
    from .deposits import GRADES, MINERALS_BY_ID, SIZES
    out: Dict[str, Any] = {}
    if raw.get("mineral") not in (None, ""):
        mineral = str(raw["mineral"])
        if mineral not in MINERALS_BY_ID and mineral not in kinds:
            raise ValueError(Text("Choose a kind from the list, or add your own"))
        out["mineral"] = mineral
    if raw.get("lat") is not None or raw.get("lon") is not None:
        out["lat"] = _number(raw.get("lat"), -90.0, 90.0, "Latitude")
        lon = _number(raw.get("lon"), -540.0, 540.0, "Longitude")
        out["lon"] = round(((lon + 180.0) % 360.0) - 180.0, 5)
    name = _text(raw.get("name"), NAME_LIMIT, "A deposit's name")
    if name:
        out["name"] = name
    if raw.get("grade") not in (None, ""):
        if raw["grade"] not in GRADES:
            raise ValueError(Text("Choose a grade from the list"))
        out["grade"] = raw["grade"]
    if raw.get("size") not in (None, ""):
        if raw["size"] not in SIZES:
            raise ValueError(Text("Choose a size from the list"))
        out["size"] = raw["size"]
    if raw.get("status") not in (None, ""):
        if raw["status"] not in STATUSES:
            raise ValueError(Text("Choose worked or known"))
        out["status"] = raw["status"]
    if raw.get("secret"):
        out["secret"] = True
    notes = _text(raw.get("notes"), NOTES_LIMIT, "Notes")
    if notes:
        out["notes"] = notes
    return out


def _clean_target(raw: Any) -> Dict[str, Any]:
    from .deposits import MINERALS_BY_ID
    if not isinstance(raw, Mapping) or not _ID.fullmatch(str(raw.get("id") or "")):
        raise ValueError(Text("Choose the deposit to change"))
    mineral = str(raw.get("mineral") or "")
    if mineral not in MINERALS_BY_ID:
        raise ValueError(Text("Choose the deposit to change"))
    return {"id": str(raw["id"]), "mineral": mineral,
            "lat": _number(raw.get("lat"), -90.0, 90.0, "Latitude"),
            "lon": _number(raw.get("lon"), -180.0, 180.0, "Longitude")}


def clean_edit(raw: Any, kinds: Mapping[str, Any]) -> Dict[str, Any]:
    """One saved record: an edit of a placed deposit (``target``), or a
    deposit the author added (``added``)."""
    if not isinstance(raw, Mapping) or not _ID.fullmatch(str(raw.get("id") or "")):
        raise ValueError(Text("A deposit edit needs its id"))
    out: Dict[str, Any] = {"id": str(raw["id"])}
    if raw.get("added"):
        out["added"] = True
    else:
        out["target"] = _clean_target(raw.get("target"))
    out.update(_clean_fields(raw, kinds))
    if out.get("added") and not {"mineral", "lat"} <= set(out):
        raise ValueError(Text("A deposit of your own needs a kind and a place"))
    if raw.get("removed"):
        out["removed"] = True
    return out


def _kinds(doc: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {row["id"]: row for row in doc.get("kinds") or []}


def read(world_dir: str) -> Dict[str, Any]:
    """The saved edits, or none. A file that cannot be read is refused,
    never taken as "no edits": the next save would make it so."""
    from .manifest import UnreadableProjectFile
    where = path(world_dir)
    if not os.path.exists(where):
        return empty()
    try:
        value = load_json(where)
        if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("not a deposit edits document")
        if type(value.get("revision")) is not int or value["revision"] < 0:
            raise ValueError("invalid revision")
        raw_goods = list(value.get("goods") or [])[:MAX_GOODS]
        good_ids = [str(row.get("id") or "") for row in raw_goods if isinstance(row, Mapping)]
        kinds = [clean_kind(row, good_ids) for row in value.get("kinds") or []][:MAX_KINDS]
        doc = {"schema_version": SCHEMA_VERSION, "revision": value["revision"], "kinds": kinds}
        known = _kinds(doc)
        doc["goods"] = [clean_good(row, known) for row in raw_goods]
        doc["edits"] = [clean_edit(row, known) for row in value.get("edits") or []][:MAX_EDITS]
        if value.get("kind_names"):
            from .deposits import MINERALS_BY_ID
            if not isinstance(value["kind_names"], dict):
                raise ValueError("invalid kind names")
            doc["kind_names"] = {key: _text(name, 40, "A kind's name")
                                 for key, name in value["kind_names"].items()
                                 if key in MINERALS_BY_ID or key in known}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise UnreadableProjectFile(where, str(exc)) from exc
    return doc


def has_edits(world_dir: str) -> bool:
    return os.path.exists(path(world_dir))


def match_radius_km(radius_km: float, rows: int) -> float:
    """How far a placed deposit may have moved and still keep its edit: two
    of the world's cells (the generator keeps sites of one mineral at least
    a cell and a half apart), and never less than 60 km."""
    return max(60.0, 2.0 * math.pi * float(radius_km) / max(int(rows), 1))


def _cell(lat: float, lon: float, shape) -> tuple:
    rows, cols = shape
    r = int(min(max((90.0 - lat) / 180.0 * rows, 0), rows - 1))
    c = int(((lon + 180.0) / 360.0 * cols)) % cols
    return r, c


def merge(records: List[Dict[str, Any]], doc: Mapping[str, Any], fields: Mapping[str, Any],
          radius_km: float) -> tuple:
    """The placed ``records`` with the author's edits laid over them.

    Each edit finds the deposit it names: the same id and mineral within
    reach, else the nearest of the same mineral within
    :func:`match_radius_km`, else the nearest of any mineral there -- an
    edit whose deposit the rebuilt rock made another mineral keeps to its
    place -- each deposit taken by one edit at most (nearest pairs first). An edited record keeps what the rock placed
    in ``_original`` and what the author chose in ``_author`` for
    :func:`world.deposits.build` to reach and name; a removed one is marked
    ``removed``. Added deposits follow. Returns the records, the edits that
    found nothing (``unmatched``: gone, or now under water where the kind
    cannot lie) and the edits whose deposit is now another mineral
    (``changed``).
    """
    import numpy as np
    from .deposits import SHELF_DEPTH_M, great_circle_km, spec_of
    land = np.asarray(fields["land"], dtype=bool)
    shape = land.shape
    elevation = np.asarray(fields["elevation"], dtype=float)
    crust = np.asarray(fields.get("continental_crust", np.ones(shape)), dtype=bool)
    kinds = _kinds(doc)
    kind_names = doc.get("kind_names") or {}
    reach_km = match_radius_km(radius_km, shape[0])
    targeted = [row for row in doc.get("edits") or [] if not row.get("added")]
    pairs = []
    # Another mineral is the edit's deposit only where it lay: within a cell.
    same_place_km = reach_km / 2.0
    lats = np.array([record["lat"] for record in records], dtype=float)
    lons = np.array([record["lon"] for record in records], dtype=float)
    for k, edit in enumerate(targeted):
        target = edit["target"]
        if not records:
            break
        distances = great_circle_km(target["lat"], target["lon"], lats, lons, radius_km)
        for index in np.flatnonzero(distances <= reach_km).tolist():
            record = records[index]
            # The same deposit by id beats a nearer one that took its id;
            # then the nearest of the same mineral; and only when none is
            # in reach, the nearest of any mineral, the rebuilt rock having
            # made the edit's deposit another (said: ``changed``). Deposits
            # of different minerals share a cell, so the nearest of any
            # mineral first would take a neighbour's place.
            if record["mineral"] != target["mineral"]:
                if distances[index] > same_place_km:
                    continue
                tier = 2
            else:
                tier = 0 if record.get("id") == target["id"] else 1
            pairs.append((tier, float(distances[index]), k, index))
    pairs.sort()
    found: Dict[int, int] = {}
    taken = set()
    for _same, _distance, k, index in pairs:
        if k in found or index in taken:
            continue
        found[k] = index
        taken.add(index)
    unmatched: List[Dict[str, Any]] = []
    changed: List[Dict[str, Any]] = []

    def placeable(edit, mineral, lat, lon) -> bool:
        r, c = _cell(lat, lon, shape)
        if land[r, c]:
            return True
        return may_lie_offshore(mineral, kinds) and -SHELF_DEPTH_M < elevation[r, c] < 0.0 \
            and bool(crust[r, c])

    def report(edit, reason, mineral, lat, lon):
        unmatched.append({"edit_id": edit["id"], "reason": reason, "mineral": mineral,
                          "mineral_name": kind_names.get(mineral) or spec_of(mineral, kinds)["name"],
                          "lat": lat, "lon": lon,
                          **({"name": edit["name"]} if edit.get("name") else {})})

    for k, edit in enumerate(targeted):
        target = edit["target"]
        if k not in found:
            report(edit, "gone", target["mineral"], target["lat"], target["lon"])
            continue
        record = records[found[k]]
        record["edit_id"] = edit["id"]
        if record["mineral"] != target["mineral"]:
            # The rebuilt rock holds another mineral where the edit's deposit
            # lay: the edit keeps to the place, and says so.
            changed.append({"edit_id": edit["id"], "deposit_id": record["id"],
                            "from": target["mineral"],
                            "from_name": kind_names.get(target["mineral"]) or spec_of(target["mineral"], kinds)["name"],
                            "to": record["mineral"],
                            "to_name": kind_names.get(record["mineral"]) or spec_of(record["mineral"], kinds)["name"],
                            "lat": record["lat"], "lon": record["lon"],
                            **({"name": edit["name"]} if edit.get("name") else {})})
            record["mineral_changed"] = {"from": target["mineral"], "to": record["mineral"]}
        if edit.get("removed"):
            record["removed"] = True
            continue
        mineral = edit.get("mineral") or record["mineral"]
        lat, lon = edit.get("lat", record["lat"]), edit.get("lon", record["lon"])
        if not placeable(edit, mineral, lat, lon):
            report(edit, "water", mineral, lat, lon)
            record.pop("edit_id")
            continue
        record["_original"] = {key: record.get(key) for key in (
            "mineral", "lat", "lon", "row", "col", "offshore", "depth_m")}
        if "lat" in edit:
            _place(record, lat, lon, land, elevation)
        record["mineral"] = mineral
        if mineral != record["_original"]["mineral"]:
            name = kind_names.get(mineral) or spec_of(mineral, kinds)['name'].lower()
            record["reason"] = (f"{record['reason']}; the author made it "
                                f"{name}")
        record["_author"] = edit
    added = []
    for edit in doc.get("edits") or []:
        if not edit.get("added"):
            continue
        if not placeable(edit, edit["mineral"], edit["lat"], edit["lon"]):
            report(edit, "water", edit["mineral"], edit["lat"], edit["lon"])
            continue
        grade = edit.get("grade") or "workable"
        record = {"id": edit["id"], "edit_id": edit["id"], "origin": "author",
                  "setting": "author", "reason": "placed by the author", "score": 1.0,
                  "grade": grade, "size": edit.get("size") or "medium",
                  "richness": GRADE_RICHNESS[grade], "_author": edit}
        record["mineral"] = edit["mineral"]
        _place(record, edit["lat"], edit["lon"], land, elevation)
        if edit.get("removed"):
            record["removed"] = True
        added.append(record)
    return records + added, unmatched, changed


def _place(record: Dict[str, Any], lat: float, lon: float, land, elevation) -> None:
    r, c = _cell(lat, lon, land.shape)
    record.update(lat=round(float(lat), 4), lon=round(float(lon), 4), row=r, col=c)
    record.pop("offshore", None)
    record.pop("depth_m", None)
    if not land[r, c]:
        record["offshore"] = True
        record["depth_m"] = int(round(-float(elevation[r, c])))


def choose(record: Dict[str, Any], edit: Mapping[str, Any], spec: Mapping[str, Any], name) -> None:
    """The author's choices on a reached record: grade, size, status, a
    name, hidden from the players, notes. ``name(record)`` names a deposit
    the author set worked and left unnamed, as the world names its own."""
    record["edited"] = True
    # What the author chose, apart from what the world placed, for the editor.
    record["author_edit"] = {key: edit[key] for key in FIELDS if key in edit}
    if edit.get("grade"):
        record["grade"] = edit["grade"]
        record["richness"] = GRADE_RICHNESS[edit["grade"]]
    if edit.get("size"):
        record["size"] = edit["size"]
    status = edit.get("status")
    if status == "worked":
        record["worked"], record["status"] = True, "worked"
    elif status == "known":
        record["worked"], record["status"] = False, "known"
    if status:
        record["author_status"] = status
    if spec.get("custom"):
        # The market good it sells as, or None: a kind of the author's own
        # is no good of the markets' own (world/markets.py goods_at).
        record["custom"] = True
        record["shape"] = spec["shape"]
        record["good"] = spec.get("good")
    if edit.get("name"):
        for key in ("name_meaning", "name_say", "name_language"):
            record.pop(key, None)
        record["name"] = edit["name"]
    elif record["worked"] and not record.get("name"):
        record.update(name(record))
    elif not record["worked"] and record.get("origin") != "authored":
        for key in ("name_meaning", "name_say", "name_language"):
            record.pop(key, None)
        record["name"] = None
    if edit.get("secret"):
        record["secret"] = True
    if edit.get("notes"):
        record["notes"] = edit["notes"]


def _new_id(doc: Mapping[str, Any]) -> str:
    taken = {row["id"] for row in doc.get("edits") or []}
    while True:
        value = "de-" + secrets.token_hex(5)
        if value not in taken:
            return value


def _where(world_dir: str, lat: float, lon: float):
    """The saved ground at a point: (land, shelf) for the land and sea rule."""
    import numpy as np
    from .deposits import SHELF_DEPTH_M
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = data["land"]
        rows, cols = land.shape
        r = int(min(max((90.0 - lat) / 180.0 * rows, 0), rows - 1))
        c = int(((lon + 180.0) / 360.0 * cols)) % cols
        on_land = bool(land[r, c])
        elevation = float(data["elevation"][r, c])
        crust = bool(data["continental_crust"][r, c]) if "continental_crust" in data.files else True
    return on_land, (not on_land) and -SHELF_DEPTH_M < elevation < 0.0 and crust


def ground_at(world_dir: str, lat: float, lon: float) -> str:
    """``land``, ``shelf`` or ``ocean`` at a point, by the rule an added or
    moved deposit is held to, so the editor can refuse a spot in the open
    ocean as it is clicked rather than after the form is filled in."""
    on_land, shelf = _where(world_dir, lat, lon)
    return "land" if on_land else "shelf" if shelf else "ocean"


def may_lie_offshore(mineral: str, kinds: Mapping[str, Any]) -> bool:
    """Oil and gas, and an author's kind of the oil and gas group, may lie
    under the shelf sea, as the generator places them; every other kind on land."""
    from .deposits import MINERALS_BY_ID
    if mineral in kinds:
        return kinds[mineral]["group"] == "fuels"
    return bool((MINERALS_BY_ID.get(mineral) or {}).get("offshore"))


def _check_ground(world_dir: str, record: Mapping[str, Any], kinds: Mapping[str, Any],
                  mineral: str) -> None:
    if "lat" not in record:
        return
    on_land, shelf = _where(world_dir, record["lat"], record["lon"])
    if on_land or (shelf and may_lie_offshore(mineral, kinds)):
        return
    if may_lie_offshore(mineral, kinds):
        raise ValueError(Text("Oil and gas lie on land or under the shallow shelf sea, not the open ocean. Choose a spot nearer the coast."))
    raise ValueError(Text("This kind of deposit lies on land. Choose a spot on land."))


def _find(doc: Mapping[str, Any], body: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The saved record an action names: by its own id, or the edit already
    made of the targeted deposit."""
    edit_id = body.get("id")
    if edit_id:
        return next((row for row in doc["edits"] if row["id"] == edit_id), None)
    target = body.get("target")
    if isinstance(target, Mapping):
        return next((row for row in doc["edits"] if (row.get("target") or {}).get("id") == target.get("id")
                     and row["target"]["mineral"] == target.get("mineral")), None)
    return None


def _effective(record: Mapping[str, Any]) -> bool:
    """Whether a record still changes anything."""
    return bool(record.get("added") or record.get("removed")
                or any(field in record for field in FIELDS))


def _edit_record(doc, before, target, changes, fields, kinds):
    if before is None and len(doc["edits"]) >= MAX_EDITS:
        raise ValueError(Text("This world holds as many deposit edits as it can"))
    record = dict(before) if before else {"id": _new_id(doc), "target": _clean_target(target)}
    for field in fields:
        if field in changes:
            record.pop(field, None)
            value = changes[field]
            if value is not None and value is not False and value != "":
                record[field] = value
    return clean_edit(record, kinds)


def _rename_kind(doc, body, kinds):
    from .deposits import MINERALS_BY_ID
    kind_id = str(body.get("id") or "")
    if kind_id not in MINERALS_BY_ID and kind_id not in kinds:
        raise KeyError(Text("That kind is no longer saved"))
    name = _text(body.get("name"), 40, "A kind's name")
    names = doc.setdefault("kind_names", {})
    previous = names.get(kind_id)
    if name:
        names[kind_id] = name
    else:
        names.pop(kind_id, None)
    if not names:
        doc.pop("kind_names")
    return {"action": "rename_kind", "id": kind_id, "name": previous}


def _bulk_edit(world_dir, doc, body, kinds):
    from .deposits import world_deposits
    ids = body.get("ids")
    changes = body.get("changes")
    fields = ("mineral", "grade", "size", "status", "secret", "notes")
    if not isinstance(changes, Mapping) or not changes or not set(changes) <= set(fields):
        raise ValueError(Text("Say what to change"))
    if (not isinstance(ids, list) or not 0 < len(ids) <= MAX_EDITS
            or any(not isinstance(key, str) for key in ids) or len(set(ids)) != len(ids)):
        raise ValueError(Text("Choose the deposits to change"))
    rows = {row["id"]: row for row in world_deposits(world_dir, write_cache=False)["deposits"]}
    undo = []
    for key in ids:
        row = rows.get(key)
        if row is None:
            raise ValueError(Text("Choose the deposits to change"))
        before = _find(doc, {"id": row.get("edit_id")}) if row.get("edit_id") else None
        record = _edit_record(doc, before, row, changes, fields, kinds)
        if "mineral" in changes and row.get("offshore"):
            mineral = record.get("mineral") or (row.get("mineral_changed") or {}).get("to") or record["target"]["mineral"]
            if not may_lie_offshore(mineral, kinds):
                raise ValueError(Text("This kind of deposit lies on land. Choose a spot on land."))
        _replace(doc, before, record if _effective(record) else None)
        undo.append({"id": record["id"], "record": before})
    return {"action": "put_many", "records": undo}


def _put_many(doc, body, kinds):
    entries = body.get("records")
    if not isinstance(entries, list) or not 0 < len(entries) <= MAX_EDITS:
        raise ValueError(Text("Choose the deposits to change"))
    undo = []
    for entry in entries:
        if not isinstance(entry, Mapping) or not _ID.fullmatch(str(entry.get("id") or "")):
            raise ValueError(Text("A deposit edit needs its id"))
        before = _find(doc, entry)
        record = clean_edit(entry["record"], kinds) if entry.get("record") is not None else None
        if record is not None and record["id"] != entry["id"]:
            raise ValueError(Text("A deposit edit needs its id"))
        _replace(doc, before, record)
        undo.append({"id": entry["id"], "record": before})
    if len(doc["edits"]) > MAX_EDITS:
        raise ValueError(Text("This world holds as many deposit edits as it can"))
    return {"action": "put_many", "records": list(reversed(undo))}


def change(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Apply one action and save. ``body`` names the ``revision`` it read;
    an older one raises :class:`DepositEditConflict` and nothing is written.

    Actions: ``add`` (a ``deposit`` of the author's own), ``edit`` and
    ``move`` (``changes`` to the deposit named by ``id`` or ``target``),
    ``remove`` and ``restore``, ``adopt`` (an edit whose deposit is gone kept
    as a deposit of the author's own), ``follow`` (an edit names its deposit
    as the rebuilt rock has it now, a new ``target``), ``put`` (one record
    exactly as given, or ``null`` to drop it: what Undo sends), ``kind`` (an
    author kind, or ``kind: null`` with ``id`` to drop an unused one) and
    ``good`` (a market good of their own, likewise). Returns the saved
    document, the record's ``id`` and the ``undo`` action that reverses it.
    """
    with _LOCK:
        doc = read(world_dir)
        if type(body.get("revision")) is not int or body["revision"] != doc["revision"]:
            raise DepositEditConflict(Text("The deposits were changed in another window. They have been read again; make the change once more."))
        action = body.get("action")
        kinds = _kinds(doc)
        if action == "kind":
            return _change_kind(world_dir, doc, body)
        if action == "good":
            return _change_good(world_dir, doc, body)
        if action in ("rename_kind", "bulk_edit", "put_many"):
            if action == "rename_kind":
                undo = _rename_kind(doc, body, kinds)
            elif action == "bulk_edit":
                undo = _bulk_edit(world_dir, doc, body, kinds)
            else:
                undo = _put_many(doc, body, kinds)
            doc["revision"] += 1
            atomic_write_json(path(world_dir), doc)
            return {"document": doc, "id": body.get("id"), "undo": undo}
        before = _find(doc, body)
        previous = json.loads(json.dumps(before)) if before else None
        if action == "add":
            if len(doc["edits"]) >= MAX_EDITS:
                raise ValueError(Text("This world holds as many deposit edits as it can"))
            fields = _clean_fields(body.get("deposit") or {}, kinds)
            record = clean_edit({**fields, "id": _new_id(doc), "added": True}, kinds)
            _check_ground(world_dir, record, kinds, record["mineral"])
            doc["edits"].append(record)
            previous = None
        elif action in ("edit", "move"):
            changes = body.get("changes")
            if not isinstance(changes, Mapping):
                raise ValueError(Text("Say what to change"))
            names = ("lat", "lon") if action == "move" else [f for f in FIELDS if f not in ("lat", "lon")]
            record = _edit_record(doc, before, body.get("target"), changes, names, kinds)
            mineral = record.get("mineral") or record["target"]["mineral"]
            _check_ground(world_dir, record, kinds, mineral)
            _replace(doc, before, record if _effective(record) else None)
        elif action in ("remove", "restore"):
            if action == "remove" and before is None:
                if len(doc["edits"]) >= MAX_EDITS:
                    raise ValueError(Text("This world holds as many deposit edits as it can"))
                record = {"id": _new_id(doc), "target": _clean_target(body.get("target"))}
            elif before is None:
                raise KeyError(Text("That deposit edit is no longer saved"))
            else:
                record = dict(before)
            record.pop("removed", None)
            if action == "remove":
                record["removed"] = True
            record = clean_edit(record, kinds)
            _replace(doc, before, record if _effective(record) and not (
                action == "restore" and set(record) == {"id", "target"}) else None)
        elif action == "adopt":
            if before is None or before.get("added"):
                raise KeyError(Text("That deposit edit is no longer saved"))
            target = before["target"]
            record = clean_edit({"lat": target["lat"], "lon": target["lon"], "mineral": target["mineral"],
                                 **{key: value for key, value in before.items() if key != "target"},
                                 "added": True, "removed": False}, kinds)
            _replace(doc, before, record)
        elif action == "follow":
            # An edit whose deposit the rebuilt rock made another mineral
            # names the deposit as it is now, so it is no longer reported.
            if before is None or before.get("added"):
                raise KeyError(Text("That deposit edit is no longer saved"))
            record = clean_edit({**before, "target": body.get("target")}, kinds)
            _replace(doc, before, record)
        elif action == "put":
            # Undo: the record exactly as it was (validated as on read).
            raw = body.get("record")
            record = clean_edit(raw, kinds) if raw is not None else None
            if record is not None and record["id"] != body.get("id"):
                raise ValueError(Text("A deposit edit needs its id"))
            if before is None and record is not None and len(doc["edits"]) >= MAX_EDITS:
                raise ValueError(Text("This world holds as many deposit edits as it can"))
            _replace(doc, before, record)
        else:
            raise ValueError(Text("Choose add, edit, move, remove, restore, adopt, follow, put, kind or good"))
        doc["revision"] += 1
        atomic_write_json(path(world_dir), doc)
        saved = next((row for row in doc["edits"] if row["id"] == (record or {}).get("id")), None)
        edit_id = (saved or previous or {}).get("id") or body.get("id")
        return {"document": doc, "id": edit_id, "record": saved,
                "undo": {"action": "put", "id": edit_id, "record": previous}}


def _replace(doc: Dict[str, Any], before: Optional[Mapping[str, Any]],
             record: Optional[Dict[str, Any]]) -> None:
    rows = doc["edits"]
    index = next((k for k, row in enumerate(rows) if before is not None and row["id"] == before["id"]), None)
    if record is not None and index is None:
        index = next((k for k, row in enumerate(rows) if row["id"] == record["id"]), None)
    if index is None:
        if record is not None:
            rows.append(record)
    elif record is None:
        rows.pop(index)
    else:
        rows[index] = record


def _change_kind(world_dir: str, doc: Dict[str, Any], body: Mapping[str, Any]) -> Dict[str, Any]:
    kinds = doc["kinds"]
    raw = body.get("kind")
    if raw is None:
        kind_id = str(body.get("id") or "")
        held = next((row for row in kinds if row["id"] == kind_id), None)
        if held is None:
            raise KeyError(Text("That kind is no longer saved"))
        if any(row.get("mineral") == kind_id for row in doc["edits"]):
            raise ValueError(Text("Deposits of this kind remain. Change or remove them first."))
        if any(kind_id in row["deposits"] for row in doc.get("goods") or []):
            raise ValueError(Text("A good of your own comes from this kind. Change the good first."))
        doc["kinds"] = [row for row in kinds if row["id"] != kind_id]
        previous, saved = held, None
    else:
        saved = clean_kind(raw, [row["id"] for row in doc.get("goods") or []])
        held = next((row for row in kinds if row["id"] == saved["id"]), None)
        if held is None and len(kinds) >= MAX_KINDS:
            raise ValueError(Text("This world holds as many kinds of its own as it can"))
        if held is None and not raw.get("id"):
            # A new kind of the same name as one kept is a new kind, not
            # that one overwritten.
            base, number = saved["id"], 2
            while any(row["id"] == saved["id"] for row in kinds):
                saved["id"] = f"{base[:60]}_{number}"
                number += 1
        from .deposits import MINERALS_BY_ID
        if saved["name"].casefold() in {spec["name"].casefold() for spec in MINERALS_BY_ID.values()}:
            raise ValueError(Text("That kind is in the list already; choose it there"))
        previous = held
        doc["kinds"] = [saved if row["id"] == saved["id"] else row for row in kinds] \
            if held else kinds + [saved]
    doc["revision"] += 1
    atomic_write_json(path(world_dir), doc)
    kind_id = (saved or previous)["id"]
    return {"document": doc, "id": kind_id, "kind": saved,
            "undo": {"action": "kind", "id": kind_id, "kind": previous}}


def _change_good(world_dir: str, doc: Dict[str, Any], body: Mapping[str, Any]) -> Dict[str, Any]:
    """Keep a good of the author's own (``good``), or drop one (``good:
    null`` with its ``id``) that no kind of theirs sells as."""
    goods = doc.setdefault("goods", [])
    raw = body.get("good")
    if raw is None:
        good_id = str(body.get("id") or "")
        held = next((row for row in goods if row["id"] == good_id), None)
        if held is None:
            raise KeyError(Text("That good is no longer saved"))
        if any(row.get("good") == good_id for row in doc["kinds"]):
            raise ValueError(Text("A kind of your own sells as this good. Choose another good for it first."))
        doc["goods"] = [row for row in goods if row["id"] != good_id]
        previous, saved = held, None
    else:
        from .author_species import configuration

        authored, _mode = configuration(world_dir)
        saved = clean_good(raw, _kinds(doc), authored_species={row["id"] for row in authored})
        held = next((row for row in goods if row["id"] == saved["id"]), None)
        if held is None and len(goods) >= MAX_GOODS:
            raise ValueError(Text("This world holds as many goods of its own as it can"))
        if held is None and not raw.get("id"):
            # A new good of the same name as one kept is a new good, not
            # that one overwritten.
            base, number = saved["id"], 2
            while any(row["id"] == saved["id"] for row in goods):
                saved["id"] = f"{base[:60]}_{number}"
                number += 1
        previous = held
        doc["goods"] = [saved if row["id"] == saved["id"] else row for row in goods] \
            if held else goods + [saved]
    doc["revision"] += 1
    atomic_write_json(path(world_dir), doc)
    good_id = (saved or previous)["id"]
    return {"document": doc, "id": good_id, "good": saved,
            "undo": {"action": "good", "id": good_id, "good": previous}}


_GOODS_HELD: Dict[str, tuple] = {}


def own_goods(world_dir: str) -> List[Dict[str, Any]]:
    """The author's own market goods, kept by the file's stamp; none when
    the world has no edits, or when its file cannot be read (the deposits
    and the Deposits panel say so: :func:`read_or_note`)."""
    where = path(world_dir)
    try:
        stat = os.stat(where)
    except OSError:
        return []
    stamp = (stat.st_mtime_ns, stat.st_size)
    held = _GOODS_HELD.get(where)
    if held and held[0] == stamp:
        return held[1]
    doc, _note = read_or_note(world_dir)
    goods = list((doc or {}).get("goods") or [])
    _GOODS_HELD[where] = (stamp, goods)
    if len(_GOODS_HELD) > 16:
        _GOODS_HELD.pop(next(iter(_GOODS_HELD)))
    return goods


#: What a reader says of a damaged deposit_edits.json (:func:`read_or_note`).
UNREADABLE_NOTE = ("your deposit edits (deposit_edits.json) could not be read, so the deposits "
                   "stand as the rock placed them until the file is mended or restored")


def read_or_note(world_dir: str) -> tuple:
    """``(document, None)``; ``(None, None)`` with no file; or ``(None,
    reason)`` when the file cannot be read. What every reader of the
    deposits (a lore save, the markets, handouts, the vault, exports) takes,
    so a damaged file leaves the deposits as the rock placed them and says
    why (:data:`UNREADABLE_NOTE`) instead of failing the reader. Only
    :func:`change` refuses it, so no save overwrites what the author may
    still recover."""
    from .manifest import UnreadableProjectFile
    if not has_edits(world_dir):
        return None, None
    try:
        return read(world_dir), None
    except UnreadableProjectFile as exc:
        return None, str(exc.__cause__ or exc) or "unreadable"
