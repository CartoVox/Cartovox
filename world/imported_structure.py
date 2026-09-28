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
    author's, so the Codex and the dossiers present it as canon, not as a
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
