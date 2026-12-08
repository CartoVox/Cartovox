"""Nations: every realm of a saved world, in one list an author can edit.

A tester asked for "a way to easily edit/create nations on our maps". The
pieces existed -- rename, remove, one-band frontier moves, a realm roster,
traced borders -- but in six places, and none of them listed the nations.
This module is the server side of one panel that does:

* :func:`nation_rows` -- every realm, generated or the author's, with its
  name, capital, colour, size and where it came from;
* :func:`author_colours` -- the one place an author's realm colours are
  read, so every picture colours a realm the same way
  (``world.styles.realm_colour``);
* :func:`field_payload` -- the realm grid itself, packed for the browser, so
  the panel can tint a nation and preview painted ground instantly;
* territory painting -- an ``assign`` realm operation (a brush stroke, a
  lasso or an exact footprint that gives ground to a nation or to the
  wilderness), staged with the other realm edits in ``feature_removals``
  and replayed after the realms grow (:func:`apply_assignment`), so it is a
  rebuild of the peoples and the terrain is kept.

Names follow the stable keys the rest of CartoVox uses: realm value ``v``
is ``C{v+1}`` in ``names.realms`` and the lore realm ``realm_{v+1}``
(``provenance.realm_owner_id``).
"""

from __future__ import annotations

import json
import math
import os
import re
import struct
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .manifest import load_manifest, read_json

SCHEMA_VERSION = 1

#: An author's colour is exactly ``#rrggbb``; anything else is refused.
HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")

#: The realm grid, packed: magic, little-endian uint32 header length, UTF-8
#: JSON header, int16 realm values row-major, then uint8 land (0/1).
FIELD_MAGIC = b"CVNF"
FIELD_CONTENT_TYPE = "application/x-cartovox-nations-field"

#: How a painted territory is read (``fill``): a brush stroke swept along a
#: path, the inside of a lasso, or an exact saved footprint (a merge).
TERRITORY_FILLS = ("line", "polygon", "footprint")

#: Where each realm came from, as the panel says it.
ORIGIN_LABELS = {
    "generated": "Generated",
    "drawn": "Drawn by you",
    "roster": "On your roster",
    "placed": "Placed by you",
}

WILDERNESS = "wilderness"


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------

def clean_colour(value: Any) -> Optional[str]:
    """An author's colour as lowercase ``#rrggbb``; None clears it.

    Raises ``ValueError`` for anything else, so a typo is refused rather
    than saved as a colour no picture can draw.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    text = str(value).strip()
    if not HEX_COLOUR.fullmatch(text):
        raise ValueError("A realm colour is written #rrggbb, for example #b86f65")
    return text.lower()


def _owner_of(realm: Mapping[str, Any]) -> Optional[int]:
    """The realm map's value for a lore realm (its provenance, else its id)."""
    owner = (realm.get("provenance") or {}).get("realm_owner_id")
    if isinstance(owner, int) and not isinstance(owner, bool):
        return owner if owner >= 0 else None
    number = str(realm.get("id") or "").rsplit("_", 1)[-1]
    return int(number) - 1 if number.isdigit() else None


def realm_value_of(key: Any, lore: Optional[Mapping[str, Any]] = None) -> Optional[int]:
    """The realm value a lore-override key names.

    The lore editor keys realm edits by lore id (``realm_3``); the name
    registry uses ``C3``; an older edit may use the realm's name. A name is
    looked up in ``lore`` when one is given.
    """
    text = str(key or "").strip()
    match = re.fullmatch(r"realm_(\d+)", text)
    if match:
        if lore:
            for realm in lore.get("realms") or []:
                if isinstance(realm, Mapping) and str(realm.get("id")) == text:
                    return _owner_of(realm)
        return int(match.group(1)) - 1
    match = re.fullmatch(r"C(\d+)", text)
    if match:
        return int(match.group(1)) - 1
    if lore:
        wanted = text.casefold()
        for realm in lore.get("realms") or []:
            if isinstance(realm, Mapping) and str(realm.get("name") or "").casefold() == wanted:
                return _owner_of(realm)
    return None


def _cradles(world_dir: str, summary: Optional[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    if summary is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    rows = summary.get("cradles") if isinstance(summary, Mapping) else None
    return [row for row in rows or [] if isinstance(row, Mapping)]


def _drawn_colours(world_dir: str, summary: Optional[Mapping[str, Any]]) -> Dict[int, str]:
    """Colours chosen where a realm was drawn: the roster, or the blank canvas.

    A founding hearth the roster or the canvas placed carries that realm's
    roster id and name (``nation_realm_id``/``nation_realm_name``), so the
    colour follows the realm to whatever number it was given.
    """
    roster = read_json(os.path.join(world_dir, "nation_brief.json"), {}) or {}
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), {}) or {}
    by_name: Dict[str, str] = {}
    by_id: Dict[str, str] = {}
    canvas = (recipe.get("drawn_canvas") or {}).get("realms") if isinstance(recipe, Mapping) else None
    for realm in canvas if isinstance(canvas, list) else []:
        if not isinstance(realm, Mapping):
            continue
        try:
            colour = clean_colour(realm.get("colour"))
        except ValueError:
            continue
        name = str(realm.get("name") or "").strip().casefold()
        if colour and name:
            by_name[name] = colour
    for realm in (roster.get("realms") if isinstance(roster, Mapping) else None) or []:
        if not isinstance(realm, Mapping):
            continue
        try:
            colour = clean_colour(realm.get("colour"))
        except ValueError:
            continue
        if not colour:
            continue
        name = str(realm.get("name") or "").strip().casefold()
        if name:
            by_name[name] = colour
        if realm.get("id"):
            by_id[str(realm["id"])] = colour
    if not by_name and not by_id:
        return {}
    out: Dict[int, str] = {}
    for value, cradle in enumerate(_cradles(world_dir, summary)):
        colour = (by_id.get(str(cradle.get("nation_realm_id") or ""))
                  or by_name.get(str(cradle.get("nation_realm_name") or "").strip().casefold()))
        if colour:
            out[value] = colour
    return out


def author_colours(world_dir: str, *, lore: Optional[Mapping[str, Any]] = None,
                   summary: Optional[Mapping[str, Any]] = None) -> Dict[int, str]:
    """Every realm colour an author chose, by realm value (``#rrggbb``).

    The colour set on the nation itself (``lore_overrides.json``
    ``realms[<id>].colour``) wins over the one it was drawn with on the
    roster or the blank canvas. A world with none returns ``{}`` and every
    picture is drawn with the palette exactly as before.
    """
    if not world_dir:
        return {}
    out = _drawn_colours(world_dir, summary)
    overrides = read_json(os.path.join(world_dir, "lore_overrides.json"), {}) or {}
    realms = overrides.get("realms") if isinstance(overrides, Mapping) else None
    if not isinstance(realms, Mapping):
        return out
    chosen = {}
    for key, fields in realms.items():
        if not isinstance(fields, Mapping) or "colour" not in fields:
            continue
        try:
            colour = clean_colour(fields.get("colour"))
        except ValueError:
            continue
        if colour:
            chosen[str(key)] = colour
    if not chosen:
        return out
    # A lore id is read through its realm's provenance (an older world's ids
    # are not all 1-based) and a name through the lore; only ``C<n>`` is plain.
    needs_lore = any(not re.fullmatch(r"C\d+", key) for key in chosen)
    if needs_lore and lore is None:
        lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    for key, colour in chosen.items():
        value = realm_value_of(key, lore)
        if value is not None and value >= 0:
            out[value] = colour
    return out


def colour_key(world_dir: str, value: int) -> str:
    """The lore-override key a realm's own colour is saved under."""
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    for realm in lore.get("realms") or []:
        if isinstance(realm, Mapping) and realm.get("id") and _owner_of(realm) == int(value):
            return str(realm["id"])
    return f"realm_{int(value) + 1}"


def set_colour(world_dir: str, value: int, colour: Any) -> Dict[str, Any]:
    """Give realm ``value`` the author's colour, or hand it back to the palette.

    Saved as an ordinary lore edit (``realms[<id>].colour``), so it lasts
    through every rebuild and travels with the world. Nothing is simulated:
    the realm pictures read it the next time they are drawn.
    """
    from .lore_override import get_lore_overrides, save_lore_overrides
    from .styles import realm_colour_hex
    value = int(value)
    colour = clean_colour(colour)
    names = ((read_json(os.path.join(world_dir, "world_summary.json"), {}) or {})
             .get("names") or {}).get("realms") or {}
    if f"C{value + 1}" not in names:
        raise KeyError(f"This world has no realm C{value + 1}")
    key = colour_key(world_dir, value)
    overrides = get_lore_overrides(world_dir)
    realms = overrides.setdefault("realms", {})
    record = dict(realms.get(key) or {})
    previous = record.get("colour")
    if colour is None:
        record.pop("colour", None)
    else:
        record["colour"] = colour
    if record:
        realms[key] = record
    else:
        realms.pop(key, None)
    save_lore_overrides(world_dir, overrides)
    authored = author_colours(world_dir)
    return {"value": value, "key": f"C{value + 1}", "lore_id": key,
            "colour": realm_colour_hex(value, authored),
            "author_colour": colour, "previous": previous}


def set_powers(world_dir: str, value: int, powers: Any) -> Dict[str, Any]:
    """Give generated realm ``value`` the author's strength, naval reach and
    natural borders, for the next rebuild of the peoples.

    Saved as a lore edit keyed by the realm's id (``realm_powers["C3"]``),
    not on the roster: a roster nation is founded in a founding-hearth slot,
    and a generated nation keeps its own capital, name and number. Values at
    the default are not kept. A roster nation's are set on the roster.
    """
    from .lore_override import get_lore_overrides, save_lore_overrides
    from .nation_brief import realm_powers
    value = int(value)
    key = f"C{value + 1}"
    names = ((read_json(os.path.join(world_dir, "world_summary.json"), {}) or {})
             .get("names") or {}).get("realms") or {}
    if key not in names:
        raise KeyError(f"This world has no realm {key}")
    cradles = _cradles(world_dir, None)
    if value < len(cradles) and (cradles[value].get("nation_realm_id")
                                 or cradles[value].get("nation_realm_name")):
        raise ValueError("This nation is on the realm roster: set its claim there")
    if not isinstance(powers, Mapping):
        raise ValueError("Send the nation's strength, naval reach and natural borders")
    found = realm_powers(powers)
    overrides = get_lore_overrides(world_dir)
    rows = overrides.setdefault("realm_powers", {})
    previous = rows.get(key)
    if found is None:
        rows.pop(key, None)
    else:
        rows[key] = found
    save_lore_overrides(world_dir, overrides)
    return {"value": value, "key": key, "powers": found, "previous": previous}


def set_tongue(world_dir: str, value: int, spec: Any) -> Dict[str, Any]:
    """Choose the language nation ``value`` speaks, for the next rebuild of
    the names (world/realm_tongues.py).

    ``spec`` is ``{"family": id, "also": id or None, "share": "corner" |
    "region" | "half"}``, or None (or no family) to let the land choose
    again. Saved as a lore edit keyed by the realm's id
    (``realm_tongues["C3"]``) for every nation, generated or the author's:
    the roster's language is a wish the founding hearths weigh before the
    world is built; this is what the nation speaks once it is.
    """
    from .lore_override import get_lore_overrides, save_lore_overrides
    from .names import family_order, installed_tongues
    from .realm_tongues import clean
    from .tongues import specs_from_world_dir
    value = int(value)
    key = f"C{value + 1}"
    names = ((read_json(os.path.join(world_dir, "world_summary.json"), {}) or {})
             .get("names") or {}).get("realms") or {}
    if key not in names:
        raise KeyError(f"This world has no realm {key}")
    with installed_tongues(specs_from_world_dir(world_dir)):
        found = clean(spec, set(family_order()))
    overrides = get_lore_overrides(world_dir)
    rows = overrides.setdefault("realm_tongues", {})
    previous = rows.get(key)
    if found is None:
        rows.pop(key, None)
    else:
        rows[key] = found
    save_lore_overrides(world_dir, overrides)
    return {"value": value, "key": key, "tongue": found, "previous": previous}


def tongues_pending(world_dir: str) -> List[str]:
    """The nations whose chosen language the names have not taken in yet."""
    from .realm_tongues import changed, clean_all
    overrides = read_json(os.path.join(world_dir, "lore_overrides.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") or {}
    realms = names.get("realms") or {}
    wanted = {key: spec for key, spec in clean_all(
        (overrides.get("realm_tongues") if isinstance(overrides, Mapping) else None) or {}).items()
        if key in realms}
    return sorted(key for key in changed(names, wanted) if key in realms
                  and (key in wanted or key in ((names.get("language_intent") or {})
                                                .get("realm_tongues") or {})))


def follow_rename(world_dir: str, entity_id: str, selected: str) -> Optional[Dict[str, Any]]:
    """Keep the realm roster in step with a rename of one of its realms.

    Every rebuild locks the roster's own names over its realms and their
    capitals (nation_brief.resolve_name_locks), so renaming a roster realm
    anywhere else -- the Nations panel, the Compendium, the cell inspector
    -- lasted only until the next rebuild put the old name back. The roster
    entry takes the new name instead. A traced border is claimed by that
    same roster name on both sides, so it keeps its ground. Returns the
    roster realm changed, or None when the name is not a roster realm's.
    """
    from .nation_brief import load_roster, save_roster
    match = re.fullmatch(r"(realms|cities):C(\d+)", str(entity_id or ""))
    text = str(selected or "").strip()
    if not match or not text:
        return None
    bucket, number = match.group(1), int(match.group(2))
    cradles = _cradles(world_dir, None)
    if not 1 <= number <= len(cradles):
        return None
    cradle = cradles[number - 1]
    ident = str(cradle.get("nation_realm_id") or "")
    name = str(cradle.get("nation_realm_name") or "").strip().casefold()
    if not ident and not name:
        return None
    path = os.path.join(world_dir, "nation_brief.json")
    if not os.path.isfile(path):
        return None
    roster = load_roster(world_dir)
    field = "name" if bucket == "realms" else "capital"
    changed = None
    for realm in roster.get("realms") or []:
        if (ident and str(realm.get("id")) == ident) or (
                not ident and str(realm.get("name") or "").strip().casefold() == name):
            if str(realm.get(field) or "") != text:
                realm[field] = text
                changed = realm
            break
    if changed is None:
        return None
    save_roster(world_dir, roster)
    return {"id": changed.get("id"), field: text}


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------

def _cell_areas(height: int, width: int, radius_km: float) -> np.ndarray:
    """Each row's cell area (km²) on the simulation's equirectangular grid."""
    lat = np.radians(90.0 - (np.arange(height) + 0.5) * 180.0 / height)
    dlat = math.pi * radius_km / height
    dlon = 2.0 * math.pi * radius_km / width
    return dlat * dlon * np.cos(lat)


def _cell_of(lat: float, lon: float, height: int, width: int):
    row = min(height - 1, max(0, int((90.0 - float(lat)) / 180.0 * height)))
    col = min(width - 1, max(0, int(((float(lon) + 180.0) % 360.0) / 360.0 * width)))
    return row, col


def _capital_ids(summary: Mapping[str, Any], seats: Mapping[str, Any],
                 height: int, width: int) -> Dict[int, str]:
    """The name-registry city id of each realm's capital.

    A founding hearth's capital is ``C<n>``; a realm seated in a regional
    centre or a town is that place's own ``s<n>``/``t<n>``, found by the
    cell its seat stands on (as the exports find it, world/export.py).
    """
    out: Dict[int, str] = {}
    cradles = [row for row in summary.get("cradles") or [] if isinstance(row, Mapping)]
    for index in range(len(cradles)):
        out[index] = f"C{index + 1}"
    places: Dict[tuple, str] = {}
    for prefix, group in (("s", "secondary_centres"), ("t", "towns")):
        for index, row in enumerate(summary.get(group) or [], 1):
            if isinstance(row, Mapping) and "row" in row and "col" in row:
                places.setdefault((int(row["row"]), int(row["col"])), f"{prefix}{index}")
    for key, point in (seats or {}).items():
        match = re.fullmatch(r"C(\d+)", str(key))
        if not match:
            continue
        value = int(match.group(1)) - 1
        if value in out:
            continue
        try:
            cell = _cell_of(float(point[0]), float(point[1]), height, width)
        except (TypeError, ValueError, IndexError):
            continue
        if cell in places:
            out[value] = places[cell]
    return out


def capital_moves(names: Mapping[str, Any]) -> Mapping[str, str]:
    """Realm registry id → political capital settlement id for authored moves."""
    return {realm: move["seat"] for realm, move in (names.get("capital_moves") or {}).items()}


def settlement_roles(names: Mapping[str, Any]) -> Dict[str, str]:
    """Only the city roles changed by moving a seat, keyed by settlement id."""
    moves = (names.get("capital_moves") or {}).values()
    roles = {city: "City" for move in moves for city in move["former"]}
    roles.update((move["seat"], "Capital") for move in moves)
    return roles


def civilisation_places(civilisation):
    """Named settlement groups in their registry order."""
    for prefix, group in (("C", "cradles"), ("s", "secondary"), ("t", "towns")):
        for index, place in enumerate(getattr(civilisation, group, None) or [], 1):
            yield f"{prefix}{index}", place


def apply_capital_move(grid, land, realm, settlement, operation, moves, political_seats):
    """Replay a seat change. The realm's growth seed remains its identity anchor."""
    from .feature_edits import anchor_cell
    from .name_continuity import _settlement_points, pair_settlements, settlement_reach_km
    seats = getattr(settlement, "realm_seats", None) or []
    try:
        owner = _nearest_seat(grid, seats, operation["target_seat_lat"], operation["target_seat_lon"])
        anchor_cell(grid, operation)
        destination = [round(float(operation[key]), 4) for key in ("lat", "lon")]
    except (KeyError, TypeError, ValueError):
        return {"status": "invalid_anchor"}
    if owner is None:
        return {"status": "unmatched"}

    # Match by site, including the usual two-cell reach on the coarser
    # grid. A different town can inherit yesterday's registry number.
    points = _settlement_points(grid, settlement.civ)
    reach = settlement_reach_km(grid, grid.radius_km, {"grid_rows": operation.get("grid_rows")})
    matches = pair_settlements({"destination": destination}, points, reach, grid.radius_km)
    intended = operation.get("settlement_id")
    place_id = intended if intended in matches else next(iter(matches), None)
    if place_id is None:
        return {"status": "unmatched"}

    places = dict(civilisation_places(settlement.civ))
    place = places[place_id]
    cell = int(place["row"]), int(place["col"])
    current_seats = _seat_cells(seats, realm.shape)
    origin_cell = current_seats[owner]
    current_seats.update(political_seats)
    if (not land[cell] or realm[cell] != owner
            or any(value != owner and occupied == cell for value, occupied in current_seats.items())):
        return {"status": "unmatched"}

    realm_key = f"C{owner + 1}"
    previous = moves.get(realm_key)
    if previous:
        old = previous["seat"]
        former = list(previous["former"])
    else:
        old = next((key for key, row in places.items()
                    if (row["row"], row["col"]) == origin_cell), None)
        former = []
    if old != place_id:
        if old and old not in former:
            former.append(old)
        moves[realm_key] = {"seat": place_id, "former": [city for city in former if city != place_id]}
        political_seats[owner] = cell
    return {"status": "applied", "realm_id": owner}


def _roster(world_dir: str) -> List[Mapping[str, Any]]:
    roster = read_json(os.path.join(world_dir, "nation_brief.json"), {}) or {}
    rows = roster.get("realms") if isinstance(roster, Mapping) else None
    return [row for row in rows or [] if isinstance(row, Mapping) and row.get("name")]


def _origin(cradle: Optional[Mapping[str, Any]], roster: Sequence[Mapping[str, Any]],
            canvas: set) -> str:
    if not cradle:
        return "generated"
    name = str(cradle.get("nation_realm_name") or "").strip().casefold()
    ident = str(cradle.get("nation_realm_id") or "")
    for realm in roster:
        if (ident and str(realm.get("id")) == ident) or (
                name and str(realm.get("name") or "").strip().casefold() == name):
            return "drawn" if realm.get("border") else "roster"
    if name and name in canvas:
        return "drawn"
    if name or ident:
        return "roster"
    if cradle.get("author_placed"):
        return "placed"
    return "generated"


def nation_rows(world_dir: str) -> Dict[str, Any]:
    """Every nation of a saved world, as the Nations panel lists them."""
    from .feature_realm import realm_seat
    from .name_continuity import SITES_FILE
    from .styles import realm_colour_hex

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved realm map")
    with np.load(data_path, allow_pickle=False) as saved:
        if "realm" not in saved.files or "land" not in saved.files:
            raise ValueError("This world has no saved realm map")
        realm = np.asarray(saved["realm"], dtype=np.int32)
        land = np.asarray(saved["land"], dtype=bool)
    height, width = realm.shape
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = float(config.get("radius_km") or (summary.get("planet") or {}).get("radius_km") or 6371.0)
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    if sheet is not None:
        # A flat world's sheet: its brushes and areas in the sheet's km, read
        # by the panel as a globe's radius whose pi * r / h is the cell.
        radius = sheet.dy_km(height) * height / math.pi
    names = summary.get("names") or {}
    realm_names = names.get("realms") or {}
    city_names = names.get("cities") or {}
    sites = (read_json(os.path.join(world_dir, SITES_FILE), {}) or {}).get("sites") or {}
    seats = sites.get("realm_seats") or {}
    cradles = _cradles(world_dir, summary)
    authored = author_colours(world_dir, summary=summary)
    roster = _roster(world_dir)
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), {}) or {}
    canvas = {str(row.get("name") or "").strip().casefold()
              for row in ((recipe.get("drawn_canvas") or {}).get("realms") or [])
              if isinstance(row, Mapping)} if isinstance(recipe, Mapping) else set()
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    lore_ids = {}
    lore_capitals = {}
    for row in lore.get("realms") or []:
        if isinstance(row, Mapping) and row.get("id"):
            owner = _owner_of(row)
            if owner is not None:
                lore_ids.setdefault(owner, str(row["id"]))
                if isinstance(row.get("capital"), str) and row["capital"].strip():
                    lore_capitals.setdefault(owner, row["capital"].strip())
    overrides = read_json(os.path.join(world_dir, "lore_overrides.json"), {}) or {}
    own_colours = {}
    for key, fields in ((overrides.get("realms") or {}) if isinstance(overrides, Mapping) else {}).items():
        if isinstance(fields, Mapping) and fields.get("colour"):
            value = realm_value_of(key, lore)
            if value is not None:
                own_colours[value] = str(fields["colour"]).lower()
    capitals = _capital_ids(summary, seats, height, width)
    moves = capital_moves(names)
    from .provinces import settlements
    places = {place["id"]: place for place in settlements(summary, names)}
    by_owner: Dict[int, list] = {}
    for place in places.values():
        r, c = place["row"], place["col"]
        if 0 <= r < height and 0 <= c < width and land[r, c] and realm[r, c] >= 0:
            by_owner.setdefault(int(realm[r, c]), []).append(
                {"id": f"cities:{place['id']}", "name": place["name"], "row": r, "col": c})
    # The language each nation speaks: as its names were drawn, and as the
    # author has chosen it since (world/realm_tongues.py).
    from .names import family_catalog, family_label, installed_tongues
    from .realm_tongues import SHARE_LABELS, applied as _applied_tongues, choice, clean_all
    from .tongues import specs_from_world_dir
    built_tongues = _applied_tongues(names)
    own_tongues = clean_all((overrides.get("realm_tongues") if isinstance(overrides, Mapping)
                             else None) or {})
    spoken = names.get("languages") or {}
    with installed_tongues(specs_from_world_dir(world_dir)):
        catalog = family_catalog()
        labels = {row["id"]: row["label"] for row in catalog}
        for family in set(spoken.values()) - set(labels):
            labels[family] = family_label(family)
    # A world saved before its realm seats were kept (no name_sites.json)
    # still names each capital in its lore: find that city by its name, so
    # the panel shows it and a rename reaches it.
    city_by_name = {}
    for city_id, city_name in city_names.items():
        city_by_name.setdefault(str(city_name).strip().casefold(), str(city_id))
    for value, capital_name in lore_capitals.items():
        if value not in capitals:
            found = city_by_name.get(capital_name.casefold())
            if found:
                capitals[value] = found

    # How each nation claims ground, as the roster (a roster nation) or the
    # author's record for the realm (any other) says it now, and as the last
    # build grew it (world/nation_brief.REALM_POWERS): a difference waits for
    # the rebuild of the peoples.
    from .nation_brief import REALM_POWERS, powers_by_realm, realm_powers
    defaults = {key: spec[0] for key, spec in REALM_POWERS.items()}
    roster_powers = {str(row.get("id")): realm_powers(row) or dict(defaults)
                     for row in roster if row.get("id")}
    built_powers = (summary.get("realm_reach") or {}).get("powers") or {}
    own_powers = powers_by_realm(overrides)
    built_own = (summary.get("realm_reach") or {}).get("realm_powers") or {}

    areas = _cell_areas(height, width, radius)[:, None] * np.ones((1, width))
    if sheet is not None:
        areas = np.full((height, width), sheet.cell_km2(height, width))
    land_km2 = float(areas[land].sum()) or 1.0
    held = land & (realm >= 0)
    values = sorted({int(v) for v in np.unique(realm[held])}
                    | {int(key[1:]) - 1 for key in realm_names
                       if isinstance(key, str) and re.fullmatch(r"C\d+", key)})
    counts = np.bincount(realm[held], minlength=max(values, default=-1) + 1) if held.any() else np.zeros(0)
    area_by = np.bincount(realm[held], weights=areas[held],
                          minlength=max(values, default=-1) + 1) if held.any() else np.zeros(0)
    rows = []
    for value in values:
        if value < 0:
            continue
        key = f"C{value + 1}"
        seat = realm_seat(world_dir, summary, value)
        cradle = cradles[value] if value < len(cradles) else None
        origin = _origin(cradle, roster, canvas)
        moved = places.get(moves.get(key))
        capital_id = moved["id"] if moved else capitals.get(value)
        cells = int(counts[value]) if value < len(counts) else 0
        area = float(area_by[value]) if value < len(area_by) else 0.0
        anchor = None
        if seat is not None:
            row, col = _cell_of(seat[0], seat[1], height, width)
            if not (land[row, col] and realm[row, col] == value):
                # The seat's own cell is not held (a smoothed frontier, an
                # edit): anchor on the realm's nearest held cell instead.
                mine = np.argwhere(land & (realm == value))
                if mine.size:
                    near = mine[np.argmin(np.abs(mine[:, 0] - row)
                                          + np.minimum(np.abs(mine[:, 1] - col),
                                                       width - np.abs(mine[:, 1] - col)))]
                    row, col = int(near[0]), int(near[1])
            anchor = {"row": int(row), "col": int(col)}
        colour_source = ("author" if value in own_colours
                         else "drawing" if value in authored else "palette")
        roster_id = (str(cradle["nation_realm_id"])
                     if cradle and cradle.get("nation_realm_id") else None)
        if roster_id:
            powers = roster_powers.get(roster_id)
            built = (dict(defaults, **built_powers[roster_id])
                     if isinstance(built_powers.get(roster_id), Mapping) else dict(defaults))
        elif origin == "drawn":
            # A border drawn on the canvas holds what it encloses.
            powers, built = None, dict(defaults)
        else:
            powers = dict(own_powers.get(key) or defaults)
            built = (dict(defaults, **built_own[key])
                     if isinstance(built_own.get(key), Mapping) else dict(defaults))
        rows.append({
            "value": value,
            "key": key,
            "entity_id": f"realms:{key}",
            "lore_id": lore_ids.get(value, f"realm_{value + 1}"),
            "name": str(realm_names.get(key) or f"Realm {value + 1}"),
            "capital": {
                "id": f"cities:{capital_id}" if capital_id else None,
                "name": (str(city_names.get(capital_id) or "") if capital_id
                         else lore_capitals.get(value, "")),
                "lat": moved["lat"] if moved else round(seat[0], 4) if seat else None,
                "lon": moved["lon"] if moved else round(seat[1], 4) if seat else None,
            },
            **({"founding_seat": {"lat": round(seat[0], 4), "lon": round(seat[1], 4)}}
               if moved and seat else {}),
            "settlements": sorted(by_owner.get(value, []), key=lambda place: place["name"].casefold()),
            "colour": realm_colour_hex(value, authored),
            "author_colour": own_colours.get(value),
            "colour_source": colour_source,
            "cells": cells,
            "area_km2": round(area),
            "share": round(area / land_km2, 4),
            "origin": origin,
            "origin_label": ORIGIN_LABELS[origin],
            "roster_id": roster_id,
            # None for a nation whose border was drawn on the canvas: it
            # holds what it encloses. A generated nation's are saved on the
            # realm (:func:`set_powers`), a roster nation's on the roster.
            "powers": powers,
            "powers_built": built if powers is not None else None,
            "powers_pending": bool(powers is not None and powers != built),
            "founding": value < len(cradles),
            # What it speaks now, and what the author chose (None: the land
            # chooses); a difference waits for the rebuild of the names.
            "speaks": spoken.get(key),
            "speaks_label": labels.get(spoken.get(key)) if spoken.get(key) else None,
            "speaks_also": (built_tongues.get(key) or {}).get("also"),
            "speaks_also_label": labels.get((built_tongues.get(key) or {}).get("also") or ""),
            "speaks_also_share": (built_tongues.get(key) or {}).get("share"),
            "tongue": own_tongues.get(key),
            "tongue_built": choice(built_tongues.get(key)),
            "tongue_pending": choice(built_tongues.get(key)) != own_tongues.get(key),
            "feature_id": (f"settlement:realm:{value}:{anchor['row']}-{anchor['col']}"
                           if anchor else None),
        })
    founded = {str((cradle or {}).get("nation_realm_name") or "").strip().casefold()
               for cradle in cradles} | {str(row.get("name") or "").strip().casefold()
                                         for row in rows}
    waiting = []
    for realm_row in roster:
        name = str(realm_row.get("name") or "").strip()
        if name.casefold() in founded:
            continue
        homeland = realm_row.get("homeland") or {}
        waiting.append({
            "id": realm_row.get("id"), "name": name,
            "capital": str(realm_row.get("capital") or ""),
            "lat": homeland.get("lat"), "lon": homeland.get("lon"),
            "border": bool(realm_row.get("border")),
            "border_points": realm_row.get("border") or None,
            "colour": realm_row.get("colour"),
            "powers": realm_powers(realm_row),
        })
    wild_km2 = float(areas[land & (realm < 0)].sum())
    manifest = load_manifest(world_dir) or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "active_revision": str(manifest.get("active_revision") or "legacy"),
        "grid": {"width": int(width), "height": int(height), "radius_km": radius},
        # How far apart founding capitals stand (civilization.py): a nation
        # added nearer than this to one takes that nation's founding place.
        "capital_spacing_km": float(config.get("cradle_min_separation_km") or 0.0),
        "nations": rows,
        # What a nation's strength, naval reach and natural borders may be:
        # ``[default, low, high]`` each.
        "power_ranges": {key: list(spec) for key, spec in REALM_POWERS.items()},
        "wilderness": {"area_km2": round(wild_km2), "share": round(wild_km2 / land_km2, 4)},
        # The languages a nation may be given, and how much of it a second
        # one may hold (world/realm_tongues.py).
        "tongues": [{"id": row["id"], "label": row["label"], "custom": bool(row.get("custom"))}
                    for row in catalog],
        "tongue_shares": [{"id": key, "label": label} for key, label in SHARE_LABELS.items()],
        "waiting": waiting,
    }


def _panel_radius(config: Mapping[str, Any], height: int) -> float:
    """The radius the Nations panel sizes a cell by (``pi * r / h``): the
    planet's, or on a flat world the one whose cell is the sheet's."""
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    if sheet is not None:
        return sheet.dy_km(height) * height / math.pi
    return float(config.get("radius_km") or 6371.0)


def field_payload(world_dir: str) -> bytes:
    """The realm grid and the land, packed for the Nations panel's map tint."""
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved realm map")
    with np.load(data_path, allow_pickle=False) as saved:
        if "realm" not in saved.files or "land" not in saved.files:
            raise KeyError("This world has no saved realm map")
        realm = np.asarray(saved["realm"], dtype="<i2")
        land = np.asarray(saved["land"], dtype=np.uint8)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    manifest = load_manifest(world_dir) or {}
    header = json.dumps({
        "schema_version": SCHEMA_VERSION,
        "width": int(realm.shape[1]), "height": int(realm.shape[0]),
        "radius_km": _panel_radius(config, realm.shape[0]),
        "active_revision": str(manifest.get("active_revision") or "legacy"),
        "dtype": "int16",
    }, separators=(",", ":")).encode("utf-8")
    return (FIELD_MAGIC + struct.pack("<I", len(header)) + header
            + np.ascontiguousarray(realm).tobytes()
            + np.ascontiguousarray(land).tobytes())


# ---------------------------------------------------------------------------
# Painted territory: the ``assign`` realm operation
# ---------------------------------------------------------------------------

def _path(operation: Mapping[str, Any]) -> List[Dict[str, float]]:
    raw = operation.get("path")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or not raw:
        raise ValueError("Painted ground needs at least one point")
    points = []
    for index, item in enumerate(raw):
        try:
            if isinstance(item, Mapping):
                lat, lon = float(item["lat"]), float(item["lon"])
            else:
                lon, lat = float(item[0]), float(item[1])
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"Point {index + 1} of the painted ground has no latitude and longitude") from exc
        if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
                and math.isfinite(lon) and -180.0 <= lon <= 180.0):
            raise ValueError(f"Point {index + 1} of the painted ground is not on the planet")
        points.append({"lat": round(lat, 4), "lon": round(lon, 4)})
    return points


def territory_mask(grid, operation: Mapping[str, Any]) -> np.ndarray:
    """The cells an ``assign`` operation paints, before land and capitals.

    A brush stroke is the capsule its path sweeps at the brush's radius, a
    lasso is the cells whose centres lie inside it -- the very geometry the
    Sculptor's painted strokes use (world/sculpt_stroke.py), which the
    browser's engine mirrors cell for cell, so the preview is the result.
    A merge carries the exact ground it takes as a saved footprint.
    """
    fill = str(operation.get("fill") or "line")
    if fill not in TERRITORY_FILLS:
        raise ValueError("Painted ground is a brush stroke, a lasso or a footprint")
    if fill == "footprint":
        from .terrain_footprint import decode_mask
        return decode_mask(operation.get("footprint"), (grid.h, grid.w))
    if getattr(grid, "plane", False) and fill == "line":
        # A flat world's sheet: the brush reaches its radius straight across
        # it (world/own_regions.py ``_dabbed``, in the sheet's cells).
        from .own_regions import _dabbed
        points = _path(operation)
        xs = np.array([(float(p["lon"]) + 180.0) / 360.0 * grid.w for p in points])
        ys = np.array([(90.0 - float(p["lat"])) / 180.0 * grid.h for p in points])
        reach = float(operation.get("radius_km", 100.0)) / float(grid.cell_km)
        return _dabbed(np.zeros((grid.h, grid.w), dtype=bool), xs, ys, reach)
    from .sculpt_stroke import stroke_mask
    return stroke_mask(grid, {
        "tool": "raise", "path": _path(operation), "fill": fill,
        "radius_km": operation.get("radius_km", 100.0), "hardness": 1.0,
    })


def _nearest_seat(grid, seats: Sequence[Mapping[str, Any]], lat: Any, lon: Any) -> Optional[int]:
    """Which seat stands where the author's target capital stood, if any."""
    from .feature_edits import KEEP_REACH_CELLS, anchor_cell
    row, col = anchor_cell(grid, {"lat": lat, "lon": lon})
    best = None
    for index, seat in enumerate(seats):
        try:
            d_row = abs(int(seat["row"]) - row)
            d_col = abs(int(seat["col"]) - col)
        except (KeyError, TypeError, ValueError):
            continue
        d_col = min(d_col, grid.w - d_col)
        reach = max(d_row, d_col)
        if reach <= KEEP_REACH_CELLS and (best is None or reach < best[0]):
            best = (reach, index)
    return None if best is None else best[1]


def _seat_cells(seats: Sequence[Mapping[str, Any]], shape) -> Dict[int, tuple]:
    out = {}
    for index, seat in enumerate(seats):
        try:
            row, col = int(seat["row"]), int(seat["col"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= row < shape[0] and 0 <= col < shape[1]:
            out[index] = (row, col)
    return out


def is_assignment(operation: Mapping[str, Any]) -> bool:
    return (operation.get("domain") == "settlement"
            and operation.get("feature_type") == "realm"
            and str(operation.get("action") or "") == "assign")


def apply_assignment(grid, land: np.ndarray, realm: np.ndarray,
                     seats: Sequence[Mapping[str, Any]],
                     operation: Mapping[str, Any],
                     back: Optional[np.ndarray] = None, *,
                     political_seats: Optional[Mapping[int, tuple]] = None) -> Dict[str, Any]:
    """Give painted ground to a nation, or to the wilderness, in place.

    The nation is found again by where its capital stands
    (``target_seat_lat``/``target_seat_lon``), within the reach name
    continuity uses for "the same place" -- never by its number, which a
    rebuild may give to another realm. A nation that is no longer founded
    takes nothing ("unmatched"). Only land changes hands, and a capital
    keeps the ground it stands on: every seat but the target's own is held.
    On a two-sided disc (``back``, its back's cells) a nation takes only
    ground on its capital's face: a stroke that reaches over the Edge is
    clipped there, and ``other_face`` counts the land it left.
    """
    target_name = str(operation.get("target") or "")
    if target_name == WILDERNESS:
        target = -1
    else:
        try:
            target = _nearest_seat(grid, seats, operation.get("target_seat_lat"),
                                   operation.get("target_seat_lon"))
        except ValueError as exc:
            return {"status": "invalid_anchor", "cells": 0, "reason": str(exc)}
        if target is None:
            return {"status": "unmatched", "cells": 0,
                    "reason": "the nation it was painted for is not founded"}
    try:
        mask = territory_mask(grid, operation)
    except ValueError as exc:
        return {"status": "invalid", "cells": 0, "reason": str(exc)}
    protected = np.zeros(realm.shape, dtype=bool)
    current_seats = _seat_cells(seats, realm.shape)
    current_seats.update(political_seats or {})
    for index, (row, col) in current_seats.items():
        if index != target:
            protected[row, col] = True
    changed = mask & np.asarray(land, dtype=bool) & ~protected & (realm != target)
    clipped = {}
    if back is not None and target >= 0:
        seat = _seat_cells(seats, realm.shape).get(target)
        if seat is not None:
            far = changed & (np.asarray(back, dtype=bool) != bool(back[seat]))
            if far.any():
                changed &= ~far
                clipped = {"other_face": int(far.sum())}
    if not changed.any():
        return {"status": "no_change", "cells": 0, "target": int(target), **clipped}
    realm[changed] = target
    return {"status": "applied", "cells": int(changed.sum()), "target": int(target), **clipped}


def _saved_world(world_dir: str):
    from .grid_for import grid_for
    data_path = os.path.join(world_dir, "world_data.npz")
    with np.load(data_path, allow_pickle=False) as saved:
        if "realm" not in saved.files or "land" not in saved.files:
            raise ValueError("This world has no saved realm map")
        realm = np.asarray(saved["realm"], dtype=np.int32)
        land = np.asarray(saved["land"], dtype=bool)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    grid = grid_for(config, realm.shape[1], realm.shape[0], float(config.get("radius_km") or 6371.0))
    return grid, realm, land


def _saved_back(world_dir: str, grid) -> Optional[np.ndarray]:
    """A saved two-sided disc's back (world/disc_shape.back_cells), or None."""
    from types import SimpleNamespace
    from .disc_shape import back_cells
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg = SimpleNamespace(world_shape=config.get("world_shape"), disc_faces=config.get("disc_faces"))
    return back_cells(grid, cfg)


def _saved_seats(rows: Iterable[Mapping[str, Any]], height: int, width: int) -> List[Dict[str, int]]:
    """The saved seats as rows and columns, indexed by realm value."""
    seats: List[Dict[str, int]] = []
    for row in rows:
        seat = row.get("founding_seat") or row["capital"]
        lat, lon = seat["lat"], seat["lon"]
        while len(seats) < row["value"]:
            seats.append({})
        if lat is None or lon is None:
            seats.append({})
            continue
        r, c = _cell_of(lat, lon, height, width)
        seats.append({"row": r, "col": c})
    return seats


def _nation(listing: Mapping[str, Any], value: Any) -> Mapping[str, Any]:
    try:
        wanted = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Choose a nation") from exc
    for row in listing["nations"]:
        if row["value"] == wanted:
            return row
    raise KeyError(f"This world has no nation C{wanted + 1}")


def _assign_record(listing, target, geometry: Mapping[str, Any], *, label: str,
                   changed: int) -> Dict[str, Any]:
    first = (geometry.get("path") or [{}])[0] if geometry.get("fill") != "footprint" else {}
    record = {
        "domain": "settlement",
        "action": "assign",
        "feature_type": "realm",
        "feature_id": (f"settlement:realm-ground:{target['value']}" if target
                       else f"settlement:realm-ground:{WILDERNESS}"),
        "feature_name": target["name"] if target else "Wilderness",
        "feature_action_label": label,
        "target": target["key"] if target else WILDERNESS,
        "feature_changed_cells": int(changed),
        **geometry,
    }
    if target:
        record["target_realm_id"] = target["value"]
        seat = target.get("founding_seat") or target["capital"]
        record["target_seat_lat"] = seat["lat"]
        record["target_seat_lon"] = seat["lon"]
    if first.get("lat") is not None:
        record["lat"], record["lon"] = first["lat"], first["lon"]
    elif target and target["capital"]["lat"] is not None:
        record["lat"], record["lon"] = target["capital"]["lat"], target["capital"]["lon"]
    return record


def stage_operation(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Check one nation edit against the saved world and return its records.

    ``assign`` gives painted ground (``path``/``radius_km``/``fill``) to
    ``target`` (a realm value, or ``"wilderness"``); ``remove`` takes a
    nation away (its capital steps down to a town); ``merge`` removes
    ``nation`` and gives its ground to ``into``. ``make_capital`` moves
    the political seat to another settlement on the nation's ground. The
    records go to the Sculptor's pending list and are applied by one
    rebuild of the peoples; nothing is written here.
    """
    from .feature_realm import build_realm_feature_operation
    from .ui_text import Text
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    expected = body.get("active_revision")
    if expected and str(expected) != revision:
        raise RuntimeError(f"The active revision changed from {expected} to {revision}")
    action = str(body.get("action") or "").lower()
    listing = nation_rows(world_dir)
    grid, realm, land = _saved_world(world_dir)
    seats = _saved_seats(listing["nations"], grid.h, grid.w)

    def removal(nation):
        if not nation.get("feature_id"):
            raise ValueError(f"{nation['name']} holds no ground to remove")
        staged = build_realm_feature_operation(
            world_dir, nation["feature_id"], "remove", expected_revision=revision)
        return staged["operation"]

    if action == "make_capital":
        from .settlement_site import site_lonlat
        nation = _nation(listing, body.get("nation"))
        destination = body.get("settlement")
        place = next((p for p in nation["settlements"] if p["id"] == destination), None)
        if place is None:
            raise ValueError(Text("Choose a settlement in this nation."))
        if destination == nation["capital"]["id"]:
            raise ValueError(Text("This settlement is already the capital."))
        if any(row["capital"]["id"] == destination for row in listing["nations"]):
            raise ValueError(Text("This settlement is already a capital."))
        seat = nation.get("founding_seat") or nation["capital"]
        if seat["lat"] is None or seat["lon"] is None:
            raise ValueError(Text("This nation has no seat on the map."))
        lon, lat = site_lonlat(place["row"], place["col"], grid.w, grid.h)
        return {"active_revision": revision, "operations": [{
            "domain": "settlement", "action": action, "feature_type": "realm",
            "feature_id": f"settlement:realm-capital:{nation['value']}",
            "feature_name": place["name"], "realm_id": nation["value"],
            "settlement_id": destination.removeprefix("cities:"), "grid_rows": grid.h,
            "target_seat_lat": seat["lat"], "target_seat_lon": seat["lon"],
            "lat": lat, "lon": lon,
        }], "summary": {"action": action, "changed_cells": 0}}

    if action == "remove":
        nation = _nation(listing, body.get("nation"))
        operation = removal(nation)
        return {"active_revision": revision, "operations": [operation],
                "summary": {"action": "remove", "changed_cells": nation["cells"],
                            "statement": (
                                f"{nation['name']} is no longer founded. Its capital and towns "
                                "stay as places; its ground goes to the neighbours that reach "
                                "it, or to the wilderness.")}}
    if action == "merge":
        nation = _nation(listing, body.get("nation"))
        into = _nation(listing, body.get("into"))
        if nation["value"] == into["value"]:
            raise ValueError("Choose another nation to merge into")
        held = land & (realm == nation["value"])
        if not held.any():
            raise ValueError(f"{nation['name']} holds no ground to merge")
        from .terrain_footprint import encode_mask
        geometry = {"fill": "footprint", "footprint": encode_mask(held)}
        assign = _assign_record(listing, into, geometry,
                                label=f"Merge {nation['name']} into {into['name']}",
                                changed=int(held.sum()))
        # The removal carries the same ground, so no town on it is seated as
        # a new realm in the merged one's place (feature_edits.apply_realm_removals).
        removed = dict(removal(nation), footprint=geometry["footprint"],
                       merged_into=into["key"])
        return {"active_revision": revision,
                "operations": [removed, assign],
                "summary": {"action": "merge", "changed_cells": int(held.sum()),
                            "statement": (
                                f"{nation['name']} is no longer founded and {into['name']} "
                                "takes the ground it held. Its capital and towns stay as places.")}}
    if action != "assign":
        raise ValueError(Text("Unknown edit."))
    target_value = body.get("target")
    target = None if target_value in (WILDERNESS, None, "", -1) else _nation(listing, target_value)
    fill = str(body.get("fill") or "line")
    if fill not in ("line", "polygon"):
        raise ValueError("Painted ground is a brush stroke or a lasso")
    geometry: Dict[str, Any] = {"fill": fill, "path": _path(body)}
    if fill == "line":
        from .sculpt_stroke import MAX_RADIUS_KM, MIN_RADIUS_KM, MAX_STROKE_NODES
        if len(geometry["path"]) > MAX_STROKE_NODES:
            raise ValueError(f"A stroke is limited to {MAX_STROKE_NODES} points")
        try:
            radius = float(body.get("radius_km"))
        except (TypeError, ValueError) as exc:
            raise ValueError("The brush needs a size in kilometres") from exc
        geometry["radius_km"] = round(min(MAX_RADIUS_KM, max(MIN_RADIUS_KM, radius)), 1)
    elif len(geometry["path"]) < 3:
        raise ValueError("A lasso needs at least three corners")
    probe = dict(geometry)
    if target:
        seat = target.get("founding_seat") or target["capital"]
        probe.update(target="", target_seat_lat=seat["lat"], target_seat_lon=seat["lon"])
    else:
        probe["target"] = WILDERNESS
    political_seats = {
        row["value"]: _cell_of(row["capital"]["lat"], row["capital"]["lon"], grid.h, grid.w)
        for row in listing["nations"] if row.get("founding_seat")
    }
    working = realm.copy()
    result = apply_assignment(grid, land, working, seats, probe, back=_saved_back(world_dir, grid),
                              political_seats=political_seats)
    if result["status"] == "unmatched":
        raise ValueError("That nation's capital could not be found on the saved map")
    if result["status"] not in ("applied", "no_change"):
        raise ValueError(result.get("reason") or "That ground could not be painted")
    changed = int(result["cells"])
    name = target["name"] if target else "the wilderness"
    label = (f"Give ground to {target['name']}" if target else "Return ground to the wilderness")
    record = _assign_record(listing, target, geometry, label=label, changed=changed)
    far = int(result.get("other_face") or 0)
    # A two-sided disc: a nation rules one face, so a stroke over the Edge
    # stops there (apply_assignment).
    far_note = (f" {far} cells on the far face of the disc stay as they are: "
                f"{name} rules only its own face.") if far else ""
    summary = {"action": "assign", "changed_cells": changed,
               "statement": ((f"{changed} cells of land go to {name}. Capitals keep "
                              "their ground; the sea is never painted.")
                             if changed else "That stroke changes no land's owner.") + far_note}
    if far:
        summary["other_face_cells"] = far
    return {"active_revision": revision, "operations": [record] if changed else [],
            "summary": summary}
