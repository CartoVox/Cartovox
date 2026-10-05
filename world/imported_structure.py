"""The structure an imported project brings beyond towns, borders and rivers.

An Azgaar full export carries a world's provinces and religions as well as
its burgs and states. Its towns, borders, rivers and roads already go the way
a drawing's do (``world.azgaar_geometry``, ``drawn_rivers``); this is where
the other two become the world's own rather than lore pages to review:

* **Provinces** seat the world's division (``world.provinces``): a realm
  holding the author's seat towns is divided among exactly them, and each
  part keeps the author's name.
* **Religions** are the world's faiths (``lore["religions"]``), each with the
  realms whose people follow it, counted from FMG's own cells, in place of
  the faith questions CartoVox would otherwise ask.
* **Cultures** are the world's peoples (``lore["cultures"]``): each realm the
  file brought is of the culture FMG gave its state, so two realms of one
  people share it, where CartoVox would give every realm its own.
* **The map's name** names the world.

Where each faith and each people is held comes as rings on the sheet
(``religion_areas``, ``culture_areas``), which the landmarks overlay fills
(``world.lore_map``); the markers are the author's landmarks there too.

Both are read from the import's recipe (``terrain_import_recipe.json``), so
every rebuild and every re-division finds them where the first build did. A
world without an imported project has neither, and nothing here changes it.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping

from .manifest import read_json

RECIPE = "terrain_import_recipe.json"


def _drawn(world_dir: str) -> Mapping[str, Any]:
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    return drawn if isinstance(drawn, Mapping) else {}


def provinces(world_dir: str) -> List[Dict[str, Any]]:
    """The imported provinces: ``{"name", "seat", "realm", ...}`` rows."""
    drawn = _drawn(world_dir)
    rows = drawn.get("provinces")
    source = str(drawn.get("source") or "import")
    return [{**row, "source": source} for row in rows or []
            if isinstance(row, Mapping) and row.get("name") and row.get("seat")] \
        if isinstance(rows, list) else []


def religions(world_dir: str) -> List[Dict[str, Any]]:
    drawn = _drawn(world_dir)
    rows = drawn.get("religions")
    return [dict(row) for row in rows or [] if isinstance(row, Mapping) and row.get("name")] \
        if isinstance(rows, list) else []


def apply_religions(lore: Dict[str, Any], world_dir: str) -> int:
    """Put the imported faiths in the lore in place of the faith questions.

    Followers are named by realm; a realm the world named differently from
    the file (it should not: imported realms keep their names) is left out
    rather than guessed. Every field the author's file set is marked as the
    author's, so the Compendium and the dossiers present it as canon, not as a
    suggestion. Returns how many were applied.
    """
    rows = religions(world_dir)
    if not rows:
        return 0
    from .lore_status import AUTHOR_STATUS, UNSET_STATUS
    source = str(_drawn(world_dir).get("source") or "import")
    realms = {str(realm.get("name") or "").casefold(): realm for realm in lore.get("realms") or []
              if isinstance(realm, Mapping)}
    faiths = []
    source_ids = {row.get("number"): f"religion_imported_{number}"
                  for number, row in enumerate(rows, 1)}
    for number, row in enumerate(rows, 1):
        followers = [realms[name.casefold()] for name in row.get("realms") or []
                     if isinstance(name, str) and name.casefold() in realms]
        record: Dict[str, Any] = {
            "id": f"religion_imported_{number}",
            "name": row["name"],
            "kind": row.get("type") or None,
            "form": row.get("form") or None,
            "deity": row.get("deity") or None,
            "culture": row.get("culture") or None,
            "domain": None, "holy_symbol": None, "clergy_title": None, "primary_doctrine": None,
            "commandment": None, "sacred_site": None,
            "followers": [str(realm.get("name")) for realm in followers],
            "follower_realm_ids": [str(realm.get("id")) for realm in followers],
            "held": dict(row.get("held") or {}),
            "canon_status": "author_canon",
            "source": source,
            "parent_ids": [source_ids[origin] for origin in row.get("origins") or []
                           if origin in source_ids and source_ids[origin] != f"religion_imported_{number}"],
        }
        if "lon" in row and "lat" in row:
            record["centre"] = {"lat": float(row["lat"]), "lon": float(row["lon"])}
        record["field_status"] = {
            field: (AUTHOR_STATUS if record.get(field) not in (None, "", []) else UNSET_STATUS)
            for field in ("name", "domain", "holy_symbol", "clergy_title",
                          "primary_doctrine", "commandment", "sacred_site")}
        record["field_status"]["canon_status"] = AUTHOR_STATUS
        faiths.append(record)
    lore["religions"] = faiths
    return len(faiths)


def cultures(world_dir: str) -> List[Dict[str, Any]]:
    drawn = _drawn(world_dir)
    rows = drawn.get("cultures")
    return [dict(row) for row in rows or [] if isinstance(row, Mapping) and row.get("name")] \
        if isinstance(rows, list) else []


def world_name(world_dir: str) -> str:
    """The imported map's own name for its world, or ''."""
    return " ".join(str(_drawn(world_dir).get("world_name") or "").split())[:80]


#: A culture's FMG way of life, said the way a CartoVox culture's is.
WAYS_OF_LIFE = {
    "Generic": "a settled people", "Naval": "a seafaring people",
    "Nomadic": "a nomadic people", "River": "a river people", "Lake": "a lakeside people",
    "Hunting": "a hunting people", "Highland": "a highland people",
}


def apply_cultures(lore: Dict[str, Any], world_dir: str) -> int:
    """Put the imported cultures in the lore as the world's peoples.

    Each imported culture takes the place of the generated cultures of the
    realms that are its people: the realm's ``culture_id`` and
    ``culture_name`` point at it, and it keeps the first such realm's
    measured hearth, so its dossier can still say where its people live and
    what their ground is like. A generated culture no imported realm uses
    (the people of a realm CartoVox founded beside the file's) stays. A
    culture no kept realm is of is still the author's and is listed, with no
    hearth. Returns how many were applied.
    """
    rows = cultures(world_dir)
    if not rows:
        return 0
    from .lore_status import AUTHOR_STATUS, UNSET_STATUS
    source = str(_drawn(world_dir).get("source") or "import")
    generated = {str(row.get("id")): row for row in lore.get("cultures") or []
                 if isinstance(row, Mapping)}
    realms = {str(realm.get("name") or "").casefold(): realm for realm in lore.get("realms") or []
              if isinstance(realm, Mapping)}
    replaced: set = set()
    imported = []
    for number, row in enumerate(rows, 1):
        people = [realms[name.casefold()] for name in row.get("realms") or []
                  if isinstance(name, str) and name.casefold() in realms]
        hearth = next((generated[str(realm.get("culture_id"))] for realm in people
                       if str(realm.get("culture_id")) in generated), None)
        kind = str(row.get("type") or "")
        record: Dict[str, Any] = {
            **{key: (hearth or {}).get(key) for key in ("environment", "archetype", "primary_hearth")},
            "id": f"culture_imported_{number}",
            "name": row["name"],
            "demonym": row["name"],
            "philosophy": row.get("note") or None,
            "architecture": None, "attire": None, "diet": None, "taboos": None,
            "military": None, "burial": None,
            "way_of_life": WAYS_OF_LIFE.get(kind, kind.lower() or None),
            "naming_language": row.get("language") or None,
            "realms": [str(realm.get("name")) for realm in people],
            "held": dict(row.get("held") or {}),
            "canon_status": "author_canon",
            "source": source,
        }
        if "lon" in row and "lat" in row:
            record["centre"] = {"lat": float(row["lat"]), "lon": float(row["lon"])}
        record["field_status"] = {
            field: (AUTHOR_STATUS if record.get(field) not in (None, "", []) else UNSET_STATUS)
            for field in ("name", "demonym", "philosophy", "architecture", "attire", "diet",
                          "taboos", "military", "burial")}
        record["field_status"]["canon_status"] = AUTHOR_STATUS
        for realm in people:
            replaced.add(str(realm.get("culture_id")))
            realm["culture_id"] = record["id"]
            realm["culture_name"] = record["name"]
        imported.append(record)
    still_used = {str(realm.get("culture_id")) for realm in lore.get("realms") or []
                  if isinstance(realm, Mapping)}
    kept = [row for key, row in generated.items() if key not in replaced or key in still_used]
    lore["cultures"] = imported + kept
    return len(imported)
