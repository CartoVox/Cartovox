"""An author's biome, laid over the simulated one.

``biomes.classify`` still decides every cell from the climate. Where the
author has painted a biome, the painted class replaces that decision after
the climate has run. Temperature, rain, aridity, soil water and the Köppen
reading stay the simulation's.

The paint is author data, kept the way other author data is kept:

* a sculpt stroke whose tool is ``biome``, in ``overrides.json``
  (``elevation_nudges``), staged and rebuilt with the other strokes;
* ``biome_names`` in that same file, and only when a biome has been renamed;
* an own region of kind ``biome`` in ``own_regions.json``;
* an optional ``biome_author`` raster in the drawn map's class sidecar.

Later paint wins: the canvas, then biome regions, then sculpt strokes.
Sea, lakes and salt pans are never painted. The saved ``biome_id`` is the
painted class on the cells that were. A ``biome_author`` mask is written
into ``world_data.npz`` only when at least one cell was painted, so a world
the author has not painted keeps the archive it always had.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .biomes import BIOME_INDEX, GENERATED_BIOMES
from .ui_text import Text

#: Water and paved stone. Paved stone can still be painted over: it is the
#: author's ground, and a later paint is a later choice. Water cannot.
BLOCKED = frozenset({"ocean", "shelf", "reef", "lake", "salt_pan"})
#: Standing water the classifier may already have named, never replaced.
_WATER_IDS = tuple(BIOME_INDEX[key] for key in ("ocean", "shelf", "reef", "lake", "salt_pan"))
#: A cell of the composed field that nobody has painted.
UNPAINTED = np.int16(-1)
#: The canvas and the sidecar use this for "no paint", as cover does.
CANVAS_NONE = 255
MAX_NAME = 80
#: Canopy a painted class shows. Only painted cells are changed; an unpainted
#: world keeps the canopy the classifier wrote.
_CANOPY = {
    "ice_cap": 0.0, "polar_desert": 0.02, "tundra": 0.12, "alpine": 0.08,
    "taiga": 0.75, "cold_steppe": 0.20, "cold_desert": 0.04,
    "temperate_forest": 0.85, "temperate_rain": 0.95, "temperate_grass": 0.28,
    "mediterranean": 0.50, "hot_desert": 0.02, "semi_arid": 0.12,
    "savanna": 0.35, "monsoon_forest": 0.80, "tropical_rain": 0.95,
    "marsh": 0.30, "mangrove": 0.70, "swamp": 0.75, "bog": 0.45,
    "salt_marsh": 0.15, "sand_dunes": 0.0, "tall_grass_prairie": 0.35,
    "short_grass_prairie": 0.18, "flooded_grassland": 0.30,
    "montane_grassland": 0.22,
}

_PAINTABLE = frozenset(key for key, *_rest in GENERATED_BIOMES if key not in BLOCKED
                       and key != "built_ground")
_PAINTABLE_IDS = np.array([BIOME_INDEX[key] for key in sorted(_PAINTABLE, key=BIOME_INDEX.get)],
                          dtype=np.int16)


def paintable_key(key: Any) -> bool:
    """True when ``key`` is a biome an author may paint."""
    return str(key or "") in _PAINTABLE


def paintable_index(key: Any) -> Optional[int]:
    text = str(key or "")
    if text not in _PAINTABLE:
        return None
    return int(BIOME_INDEX[text])


def key_of(biome_id: int) -> Optional[str]:
    if not isinstance(biome_id, (int, np.integer)):
        return None
    index = int(biome_id)
    if index < 0 or index >= len(GENERATED_BIOMES):
        return None
    return GENERATED_BIOMES[index][0]


def author_field(grid, operations: Sequence[Mapping[str, Any]] = (),
                 *, canvas: Optional[np.ndarray] = None,
                 world_dir: Optional[str] = None) -> Optional[np.ndarray]:
    """The painted biome index per cell, or None when nothing is painted.

    ``-1`` is unpainted. Composition order, later wins: the canvas raster,
    then own regions of kind ``biome``, then sculpt strokes.
    """
    shape = (int(grid.h), int(grid.w))
    field = _paint_canvas(None, shape, grid, canvas)
    field = _paint_regions(field, shape, grid, world_dir)
    return _paint_strokes(field, shape, grid, operations)


def apply_author_biomes(biome_id: np.ndarray, canopy: np.ndarray,
                        field: Optional[np.ndarray], *,
                        land: np.ndarray,
                        lake: Optional[np.ndarray] = None,
                        salt_pan: Optional[np.ndarray] = None):
    """Replace classified biomes where ``field`` paints one.

    Returns ``(biome_id, canopy, mask)``. With nothing to paint, the same
    ``biome_id`` and ``canopy`` objects come back and the mask is None, so
    an unpainted world writes the arrays it always wrote. The mask is 1 on
    a painted land cell.
    """
    biome_id = np.asarray(biome_id)
    canopy = np.asarray(canopy)
    if field is None:
        return biome_id, canopy, None
    field = np.asarray(field)
    if field.shape != biome_id.shape:
        return biome_id, canopy, None
    eligible = np.isin(field, _PAINTABLE_IDS) & np.asarray(land, dtype=bool)
    if lake is not None:
        eligible &= ~np.asarray(lake, dtype=bool)
    if salt_pan is not None:
        eligible &= ~np.asarray(salt_pan, dtype=bool)
    eligible &= ~np.isin(biome_id, _WATER_IDS)
    if not bool(eligible.any()):
        return biome_id, canopy, None
    out = np.array(biome_id, copy=True)
    can = np.array(canopy, dtype=np.float64, copy=True)
    chosen = np.asarray(field[eligible], dtype=out.dtype)
    out[eligible] = chosen
    values = _canopy_for(chosen)
    known = np.isfinite(values)
    if bool(known.any()):
        painted = can[eligible]
        painted[known] = values[known]
        can[eligible] = painted
    mask = np.zeros(out.shape, dtype=np.uint8)
    mask[eligible] = 1
    return out, can, mask


def names_for(world_dir: Optional[str]) -> Dict[str, str]:
    """The world's own names for biome kinds. Empty when none were given.

    Reading does not write ``overrides.json``.
    """
    if not world_dir:
        return {}
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    raw = data.get("biome_names") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    names = {}
    for key, value in raw.items():
        text = " ".join(str(value).split()) if isinstance(value, str) else ""
        if str(key) in BIOME_INDEX and text:
            names[str(key)] = text[:MAX_NAME]
    return names


def own_label(world_dir: Optional[str], biome_id: int) -> Optional[str]:
    """The author's name for this biome, or None to keep the simulated one."""
    key = key_of(biome_id)
    if not key:
        return None
    return names_for(world_dir).get(key)


def change_name(world_dir: str, key: Any, name: Any) -> Dict[str, str]:
    """Give one biome the world's own name, or clear it when ``name`` is empty.

    The key is written only while at least one name is set.
    """
    from .override import get_world_overrides, save_world_overrides
    biome = str(key or "")
    if biome not in BIOME_INDEX:
        raise ValueError(Text("That is not a biome of this world."))
    text = " ".join(str(name or "").split())[:MAX_NAME]
    data = get_world_overrides(world_dir)
    names = names_for(world_dir)
    if text:
        names[biome] = text
    else:
        names.pop(biome, None)
    if names:
        data["biome_names"] = names
    else:
        data.pop("biome_names", None)
    save_world_overrides(world_dir, data)
    return names


def catalog(world_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Land biomes an author can paint, with the world's name when it has one."""
    names = names_for(world_dir)
    rows = []
    for key, label, colour in GENERATED_BIOMES:
        if key not in _PAINTABLE or str(key).startswith("custom_"):
            continue
        rows.append({
            "key": key,
            "id": int(BIOME_INDEX[key]),
            "name": names.get(key) or label,
            "simulated": label,
            "rgb": [int(channel) for channel in colour],
            "renamed": key in names,
        })
    return rows


def _canopy_for(indices: np.ndarray) -> np.ndarray:
    from .biomes import BIOME_HOSTS
    count = len(GENERATED_BIOMES)
    table = np.full(count, np.nan, dtype=np.float64)
    for key, value in _CANOPY.items():
        index = BIOME_INDEX.get(key)
        if index is not None and index < count:
            table[index] = value
    hosts = np.asarray(BIOME_HOSTS)
    for index in range(min(count, len(hosts))):
        if np.isfinite(table[index]):
            continue
        host = int(hosts[index])
        if 0 <= host < count and np.isfinite(table[host]):
            table[index] = table[host]
    safe = np.clip(np.asarray(indices, dtype=np.int64), 0, count - 1)
    return table[safe]


def _ensure(field: Optional[np.ndarray], shape) -> np.ndarray:
    if field is None:
        return np.full(shape, UNPAINTED, dtype=np.int16)
    return field


def _paint_canvas(field, shape, grid, canvas) -> Optional[np.ndarray]:
    if canvas is None:
        return field
    raster = np.asarray(canvas)
    if raster.ndim != 2:
        return field
    if raster.shape != shape:
        from .map_intent import resize_classes
        raster = resize_classes(np.asarray(raster, dtype=np.uint8), grid.w, grid.h)
    chosen = np.isin(raster, _PAINTABLE_IDS)
    if not bool(chosen.any()):
        return field
    field = _ensure(field, shape)
    field[chosen] = np.asarray(raster[chosen], dtype=np.int16)
    return field


def _paint_regions(field, shape, grid, world_dir) -> Optional[np.ndarray]:
    if not world_dir:
        return field
    from .own_regions import load, region_mask
    try:
        document = load(world_dir)
    except (OSError, ValueError):
        return field
    for row in document.get("regions") or ():
        if not isinstance(row, Mapping) or row.get("kind") != "biome":
            continue
        index = paintable_index(row.get("biome"))
        if index is None:
            continue
        mask = region_mask(row, grid.w, grid.h)
        if mask.shape != shape or not bool(mask.any()):
            continue
        field = _ensure(field, shape)
        field[mask] = np.int16(index)
    return field


def _paint_strokes(field, shape, grid, operations) -> Optional[np.ndarray]:
    from .edit_schema import enabled_operations
    from .sculpt_stroke import stroke_weights, validate_stroke
    for operation in enabled_operations(operations or ()):
        if str(operation.get("mode") or "") != "stroke":
            continue
        if str(operation.get("tool") or "") != "biome":
            continue
        try:
            params = validate_stroke(operation)
        except ValueError:
            continue
        if params["affect"] == "sea":
            continue
        index = paintable_index(params.get("biome"))
        if index is None:
            continue
        weights, first, last = stroke_weights(grid, params)
        reach = weights > 0
        if not bool(reach.any()):
            continue
        field = _ensure(field, shape)
        band = field[first:last + 1]
        band[reach] = np.int16(index)
        field[first:last + 1] = band
    return field
