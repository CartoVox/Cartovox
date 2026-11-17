"""The regional names an atlas plate can letter, read from the saved world.

The atlas label editor's "regional names" category (world/atlas_label_edits.py
``region``) is everything with a name that is a region: the natural regions
(world/physiography.py) as the author edited them, the author's own regions,
mountain ranges, deserts and sand seas, forests and wetlands (natural regions
named as woods, marshes, bogs and swamps), places of power, walls and built
islands. world/atlas.py ``_draw_labels`` sets them all in one pass, largest
first; this module reads the natural regions and says how each kind is set.

Natural regions whose ground another regional name already covers are left
to that name, as the World map does (world/world_labels.py
``REGION_NAMED_ELSEWHERE``): a mountain region is its range's, an arid one
its desert's. A sand sea is the exception: an erg inside a desert is a place
of its own, as the Grand Erg Oriental is inside the Sahara.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

#: Natural regions named by another regional feature on the same ground.
REGION_NAMED_ELSEWHERE = frozenset(("range", "desert"))

#: How each kind of regional name is set, by cartographic convention:
#: woods and wetlands in italic over their ground, open land, deserts and
#: sand seas in spaced small capitals, ranges in small capitals along their
#: crest (world/atlas.py ``S_RANGE``).
STYLE_BY_NAMING_KIND = {"forest": "forest", "marsh": "wetland", "bog": "wetland",
                        "swamp": "wetland"}

#: The desert biomes a named desert is measured over, as the world's report
#: measures them (worldbook.py), and the fewest square kilometres one has.
DESERT_BIOMES = ("hot_desert", "cold_desert", "polar_desert")
DESERT_MIN_KM2 = 60000.0
DESERT_LIMIT = 12


def style_of(row: Mapping[str, Any]) -> str:
    """A natural region's lettering style: forest, wetland, sand or land."""
    if row.get("sand_sea"):
        return "sand"
    return STYLE_BY_NAMING_KIND.get(str(row.get("naming_kind") or ""), "land")


def letters_region(row: Mapping[str, Any]) -> bool:
    """Whether the regions pass names this natural region itself."""
    if not isinstance(row, Mapping) or not row.get("name") or not isinstance(row.get("id"), str):
        return False
    return bool(row.get("sand_sea")) or row.get("naming_kind") not in REGION_NAMED_ELSEWHERE


def _renames(world_dir: str) -> Dict[str, str]:
    """The author's renames of natural regions, from the name registry."""
    from .manifest import read_json
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    return {str(record.get("feature_id")): str(record.get("canonical"))
            for record in registry.get("records") or []
            if isinstance(record, dict) and record.get("type") == "regions"
            and record.get("canonical")}


def natural_regions(world_dir: Optional[str], shape: Tuple[int, int]
                    ) -> Tuple[List[Dict[str, Any]], Optional[np.ndarray]]:
    """The natural regions a plate of the World map letters, and their map.

    Returns ``(rows, region_map)``: one row per region the regions pass
    names (``id``, ``number`` on the map, ``name`` as the author last named
    it, ``style``), and the natural-region map as the author edited it
    (world/own_regions.py ``natural_map``; -1 off every region). A world
    with no saved regions, or whose saved map is not on this grid -- a
    continent's or a region world's finer one -- has none: ``([], None)``.
    """
    if not world_dir or not os.path.isfile(os.path.join(world_dir, "physiography.json")):
        return [], None
    from .own_regions import effective_natural_regions, natural_map
    try:
        region_map = np.asarray(natural_map(world_dir))
        rows = effective_natural_regions(world_dir)
    except (OSError, ValueError, KeyError):
        return [], None
    if region_map.shape != tuple(shape):
        return [], None
    renamed = _renames(world_dir)
    out = []
    for row in rows:
        if not letters_region(row):
            continue
        try:
            number = int(str(row["id"]).rsplit("_", 1)[1])
        except (IndexError, ValueError):
            continue
        out.append({"id": row["id"], "number": number,
                    "name": renamed.get(row["id"], str(row["name"])),
                    "style": style_of(row)})
    return out, region_map


def desert_components(grid, land: np.ndarray, biome_id: Optional[np.ndarray],
                      order: Optional[Mapping[str, Any]] = None):
    """The named deserts' ground: ``(number, component)`` pairs, numbered as
    the world's report numbers them (``D<number>`` in the name registry)."""
    if biome_id is None:
        return []
    from .analysis import label_components, numbered
    from .biomes import BIOME_INDEX
    ids = [BIOME_INDEX[key] for key in DESERT_BIOMES if key in BIOME_INDEX]
    if not ids:
        return []
    _, comps = label_components(grid, np.asarray(land, dtype=bool) & np.isin(biome_id, ids),
                                min_area_km2=DESERT_MIN_KM2)
    return list(numbered(comps, (order or {}).get("deserts"), DESERT_LIMIT))


def ranked(offers: List[Tuple[float, Any]]) -> List[Any]:
    """Regional names in the order they claim room: the largest ground on
    the plate first, ties in the order they were offered."""
    return [item for _area, _index, item in
            sorted(((float(area), index, item) for index, (area, item) in enumerate(offers)),
                   key=lambda row: (-row[0], row[1]))]
