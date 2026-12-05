"""A flat world's natural regions (docs/design/flat-worlds.md, P6).

A globe's build divides its land into natural regions -- the Broken Coast,
the Ash Barrens, the High Steppe -- from its relief, height, moisture and
warmth (world/physiography.py), names each in the tongue spoken there and
saves them in ``physiography.json`` with the ``physiographic_region``
raster. A flat world's are the same regions, measured on its sheet: the
physiography's plane branches join the east and west edges only on a torus
(and the north and south edges too on a sheet wrapped both ways),
and every distance and area is the sheet's (world/planar_grid.py).

:func:`build` divides the land from the fields the flat build saves (under
the globe archive's names); :func:`name` names the regions with the
peoples' name forge after every other feature, keeps a region's number and
name through a rebuild where its ground stayed (world/name_continuity.py
``keep_regions``, ``carry_region_names``) and lays the author's region
renames over; :func:`write` saves the report the readers serve. Everything
that reads ``physiography.json`` -- the gazetteer's Lands, the World map's
region names, the region links and the Regions panel -- then reads a flat
world's as it reads a globe's.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional

import numpy as np


def build(grid, fields: Mapping[str, Any]) -> Dict[str, Any]:
    """The natural regions of a flat world's land, as world/physiography.py
    ``build_physiography`` reports them (with the ``region_map`` raster)."""
    from .physiography import build_physiography

    def field(name, dtype=float):
        value = fields.get(name)
        return None if value is None else np.asarray(value, dtype=dtype)

    return build_physiography(
        grid, field("elevation"), field("land", bool),
        moisture=field("aridity"), temperature=field("temp_annual"),
        biome_id=field("biome_id", np.int64), bedrock_id=field("bedrock_id", np.int64),
        drainage_km2=field("drainage_km2"), is_river=field("is_river", bool))


def name(forge, grid, physiography: Dict[str, Any], named: Mapping[str, Any], *,
         out_dir: Optional[str] = None, before: Optional[Mapping[str, Any]] = None) -> int:
    """Name a flat world's natural regions with ``forge``, the peoples' name
    forge, after every other feature (``named``, the forge's record so far).

    With ``before`` (the world as it stood) and ``out_dir`` a region still
    on the same ground keeps its number and its generated name, as a globe's
    rebuild keeps them. The author's renames are laid over last. Returns how
    many regions were named."""
    from . import name_continuity as continuity
    from .lore_override import get_lore_overrides, rename_regions
    from .physiography import _seam, _seam_rows, name_regions, region_anchors
    regions = physiography.get("regions") or []
    if not regions:
        return 0
    order = (continuity.keep_regions(out_dir, physiography)
             if before and out_dir else None)
    anchors = region_anchors(regions, physiography["region_map"], wraps=_seam(grid),
                             wraps_rows=_seam_rows(grid))
    count = name_regions(forge, regions, anchors)
    paired = bool(order and order["pairs"])
    continuity.carry_region_names(before if paired else None, regions,
                                  order["pairs"] if paired else {}, forge,
                                  retongued=paired and continuity.retongued(before, forge),
                                  taken=continuity.names_in_use(named), anchors=anchors)
    if out_dir:
        rename_regions(regions, (get_lore_overrides(out_dir).get("renames") or {}).get("regions"))
    return count


def write(out_dir: str, physiography: Mapping[str, Any]) -> None:
    """``physiography.json``: the report without its raster (which is saved
    in ``world_data.npz`` as ``physiographic_region``)."""
    from .manifest import atomic_write_json
    atomic_write_json(os.path.join(out_dir, "physiography.json"),
                      {key: value for key, value in physiography.items() if key != "region_map"})


def archive_fields(physiography: Optional[Mapping[str, Any]]) -> Dict[str, np.ndarray]:
    """The region raster under the globe archive's name."""
    if not physiography or physiography.get("region_map") is None:
        return {}
    return {"physiographic_region": np.asarray(physiography["region_map"]).astype(np.int16)}
