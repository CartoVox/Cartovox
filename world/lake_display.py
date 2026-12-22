"""Presentation-only lake generalisation for world-scale cartography.

Hydrology owns which cells are water.  This module owns only which of those
already-solved cells are painted on a general-purpose map.  Keeping that
boundary explicit prevents a cleaner relief sheet from silently deleting lake
nodes, changing river routing, or weakening the scientific exports.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np



REGIME_NAMES = {
    1: "open",
    2: "closed_fresh",
    3: "closed_saline",
    4: "small_freshwater_lake",
    5: "seasonal_salt_pan",
}

# These are physical, cross-world thresholds rather than percentiles.  A lake
# therefore does not disappear merely because another world happens to contain
# more lakes.  Named lakes are always retained independently of these values.
# ``terminus_catchment_km2``: a closed lake or pan gathering this much land's
# water is where a river ends, and is drawn however small, or the river would
# seem to stop on open ground.
DISPLAY_PROFILES = {
    "scientific": {
        "description": "Every solved lake and seasonal pan.",
        "area_km2": 0.0,
        "seasonal_area_km2": 0.0,
        "support_area_km2": 0.0,
        "maximum_depth_m": 0.0,
        "residence_time_years": 0.0,
        "terminus_catchment_km2": 0.0,
    },
    "balanced": {
        "description": "Named and physically significant lakes for general maps.",
        "area_km2": 24000.0,
        "seasonal_area_km2": 40000.0,
        "support_area_km2": 12000.0,
        "maximum_depth_m": 60.0,
        "residence_time_years": 8.0,
        "terminus_catchment_km2": 25000.0,
    },
    "major": {
        "description": "Named landmarks and major inland waters only.",
        "area_km2": 100000.0,
        "seasonal_area_km2": 160000.0,
        "support_area_km2": 50000.0,
        "maximum_depth_m": 120.0,
        "residence_time_years": 25.0,
        "terminus_catchment_km2": 100000.0,
    },
}

PROFILE_ALIASES = {
    "all": "scientific",
    "science": "scientific",
    "full": "scientific",
    "default": "balanced",
}


@dataclass(frozen=True)
class LakeDisplaySelection:
    """Drawable masks and a JSON-safe audit of how they were selected."""

    lake: np.ndarray
    salt_pan: np.ndarray
    provenance: dict


def normalise_lake_display_profile(value: Any) -> str:
    profile = str(value or "balanced").strip().lower()
    profile = PROFILE_ALIASES.get(profile, profile)
    return profile if profile in DISPLAY_PROFILES else "balanced"


def _value(record: Any, name: str, default: Any = None) -> Any:
    if isinstance(record, Mapping):
        return record.get(name, default)
    return getattr(record, name, default)


def _lake_ids(grid, water: np.ndarray, hydrology: Any) -> tuple[np.ndarray, bool]:
    raw = getattr(hydrology, "lake_id", None)
    if raw is not None and np.asarray(raw).shape == water.shape:
        return np.asarray(raw, dtype=np.int32), True

    # Hydrology V1 worlds predate saved lake identities.  Connected components
    # recover a stable identity for drawing without promoting it to scientific
    # truth or writing it back to the archive.
    from .analysis import label_components
    labels, _components = label_components(grid, water, min_area_km2=0.0)
    return labels.astype(np.int32, copy=False), False


def _named_ids(lake_id: np.ndarray, names: Mapping | None) -> set[int]:
    found: set[int] = set()
    height, width = lake_id.shape
    for site in [*((names or {}).get("lake_sites") or []),
                 # Lakes the author drew: they chose them, as a name does.
                 *((names or {}).get("drawn_lake_sites") or [])]:
        try:
            row, col = int(site["row"]), int(site["col"]) % width
        except (KeyError, TypeError, ValueError):
            continue
        if not 0 <= row < height:
            continue
        identity = int(lake_id[row, col])
        if identity >= 0:
            found.add(identity)
            continue
        # Legacy name anchors occasionally sit one cell outside a shoreline
        # after a saved map is resampled.  A one-cell search preserves the name
        # without confusing it with a distant water body.
        nearby = lake_id[max(0, row - 1):min(height, row + 2),
                         [(col - 1) % width, col, (col + 1) % width]]
        valid = nearby[nearby >= 0]
        if valid.size:
            found.add(int(valid[0]))
    return found


def _regime_for(identity: int, cells: np.ndarray,
                regime_id: np.ndarray | None, node: Any) -> str:
    named = str(_value(node, "regime", "") or "")
    if named:
        return "small_freshwater_lake" if named == "seasonal_lake" else named
    if regime_id is None:
        return "unknown"
    values, counts = np.unique(regime_id[cells], return_counts=True)
    usable = [(int(count), int(value)) for value, count in zip(values, counts)
              if int(value) in REGIME_NAMES]
    return REGIME_NAMES[max(usable)[1]] if usable else "unknown"


def _outlet_status(grid, cells: np.ndarray, regime: str, node: Any,
                   outlet: np.ndarray | None) -> bool:
    direct = _value(node, "hydrologically_open", None)
    if direct is not None:
        return bool(direct)
    node_outlet = _value(node, "outlet_cell", None)
    if node_outlet is not None:
        try:
            return int(node_outlet) >= 0
        except (TypeError, ValueError):
            pass
    if outlet is not None and hasattr(grid, "neighbors8"):
        adjacent = np.asarray(grid.neighbors8(outlet), dtype=bool).any(axis=0)
        if bool(adjacent.ravel()[cells].any()):
            return True
    return regime == "open"


def _retained(profile: str, thresholds: Mapping[str, float], *, named: bool,
              regime: str, area_km2: float, maximum_depth_m: float,
              hydrologically_open: bool,
              residence_time_years: float | None,
              catchment_km2: float = 0.0) -> tuple[bool, str]:
    if profile == "scientific":
        return True, "scientific"
    if named:
        return True, "named"
    seasonal = regime in {"seasonal_lake", "seasonal_salt_pan"}
    area_threshold = float(thresholds[
        "seasonal_area_km2" if seasonal else "area_km2"])
    if area_km2 >= area_threshold:
        return True, "area"
    if (not hydrologically_open
            and catchment_km2 >= float(thresholds["terminus_catchment_km2"])):
        return True, "river_terminus"
    if area_km2 < float(thresholds["support_area_km2"]):
        return False, "below_threshold"
    if maximum_depth_m >= float(thresholds["maximum_depth_m"]):
        return True, "depth"
    if hydrologically_open:
        return True, "outlet"
    if (residence_time_years is not None
            and residence_time_years >= float(
                thresholds["residence_time_years"])):
        return True, "residence_time"
    return False, "below_threshold"


def select_lakes_for_display(grid, hydrology: Any, names: Mapping | None = None,
                             profile: str = "balanced") -> LakeDisplaySelection:
    """Return masks for rendering while leaving ``hydrology`` untouched."""
    if getattr(hydrology, 'finite_hydrology_schema', None) is not None:
        from .finite_hydrology import validate_finite_observation
        validate_finite_observation(hydrology, grid)
        return hydrology.lake_display(grid, profile=profile)
    profile = normalise_lake_display_profile(profile)
    thresholds = DISPLAY_PROFILES[profile]
    lake = np.asarray(getattr(hydrology, "lake"), dtype=bool)
    salt_pan = np.asarray(getattr(
        hydrology, "salt_pan", np.zeros_like(lake)), dtype=bool)
    water = lake | salt_pan
    lake_id, authoritative_ids = _lake_ids(grid, water, hydrology)
    named_ids = _named_ids(lake_id, names or getattr(hydrology, "names", None))

    regime_id = getattr(hydrology, "lake_regime_id", None)
    if regime_id is not None and np.asarray(regime_id).shape == water.shape:
        regime_id = np.asarray(regime_id, dtype=np.int8)
    else:
        regime_id = None
    depth = getattr(hydrology, "lake_depth", None)
    if depth is None:
        depth = getattr(hydrology, "lake_depth_m", None)
    if depth is not None and np.asarray(depth).shape == water.shape:
        depth = np.asarray(depth, dtype=float)
    else:
        depth = None
    drainage = getattr(hydrology, "drainage_km2", None)
    if drainage is not None and np.asarray(drainage).shape == water.shape:
        flat_drainage = np.asarray(drainage, dtype=float).ravel()
    else:
        flat_drainage = None
    outlet = getattr(hydrology, "lake_outlet", None)
    if outlet is not None and np.asarray(outlet).shape == water.shape:
        outlet = np.asarray(outlet, dtype=bool)
    else:
        outlet = None

    nodes = {
        int(_value(node, "id", -1)): node
        for node in (getattr(hydrology, "lake_nodes", []) or [])
        if int(_value(node, "id", -1)) >= 0
    }
    cell_area = np.asarray(grid.cell_area_km2, dtype=float)
    shown_ids: set[int] = set()
    reasons: dict[str, int] = {}
    regimes: dict[str, dict[str, int]] = {}
    all_ids = sorted(int(value) for value in np.unique(lake_id[water])
                     if int(value) >= 0)
    # Each lake's cells, in raster order, from one grouping of the water's
    # own cells: rather than a whole-map mask per lake, and rather than
    # sorting the whole raster (a map's worth of keys and indices).
    water_cells = np.flatnonzero(water)
    flat_id = lake_id.ravel()
    grouped = water_cells[np.argsort(flat_id[water_cells], kind="stable")]
    values, bounds = np.unique(flat_id[grouped], return_index=True)
    bounds = np.r_[bounds, grouped.size]
    footprint = {int(value): grouped[bounds[index]:bounds[index + 1]]
                 for index, value in enumerate(values.tolist())}
    # Read at each lake's cells: a drawing grid keeps its cell areas as a
    # column (world/sphere.py), which flattened would be a whole map again.
    area = np.broadcast_to(cell_area, water.shape)
    width = water.shape[1]
    flat_depth = depth.ravel() if depth is not None else None
    flat_regime = regime_id.ravel() if regime_id is not None else None
    for identity in all_ids:
        cells = footprint[identity]
        node = nodes.get(identity)
        area_km2 = float(_value(node, "area_km2", area[cells // width, cells % width].sum()))
        maximum_depth_m = float(_value(
            node, "maximum_depth_m",
            float(flat_depth[cells].max()) if flat_depth is not None and cells.size else 0.0))
        residence = _value(node, "residence_time_years", None)
        try:
            residence = float(residence) if residence is not None else None
        except (TypeError, ValueError):
            residence = None
        regime = _regime_for(identity, cells, flat_regime, node)
        is_open = _outlet_status(grid, cells, regime, node, outlet)
        keep, reason = _retained(
            profile, thresholds,
            named=identity in named_ids,
            regime=regime,
            area_km2=area_km2,
            maximum_depth_m=maximum_depth_m,
            hydrologically_open=is_open,
            residence_time_years=residence,
            # The land draining into it: the most any of its cells gathers.
            catchment_km2=(float(flat_drainage[cells].max())
                           if flat_drainage is not None and cells.size else 0.0),
        )
        if keep:
            shown_ids.add(identity)
        reasons[reason] = reasons.get(reason, 0) + 1
        regime_counts = regimes.setdefault(regime, {"total": 0, "shown": 0})
        regime_counts["total"] += 1
        regime_counts["shown"] += int(keep)

    visible = np.zeros(water.shape, dtype=bool)
    visible.ravel()[water_cells] = np.isin(flat_id[water_cells], list(shown_ids))
    provenance = {
        "schema_version": 1,
        "profile": profile,
        "description": thresholds["description"],
        "thresholds": {key: value for key, value in thresholds.items()
                       if key != "description"},
        "source_fields": {
            "lake_id": authoritative_ids,
            "regime": regime_id is not None,
            "area": True,
            "depth": depth is not None,
            "outlet_status": bool(nodes) or outlet is not None or regime_id is not None,
            "residence_time": any(
                _value(node, "residence_time_years", None) is not None
                for node in nodes.values()),
            "names": bool(named_ids),
        },
        "lake_count": len(all_ids),
        "displayed_count": len(shown_ids),
        "hidden_count": len(all_ids) - len(shown_ids),
        "named_count": len(named_ids.intersection(all_ids)),
        "retention_reasons": reasons,
        "regimes": regimes,
        "scientific_data_unchanged": True,
    }
    return LakeDisplaySelection(
        lake=lake & visible,
        salt_pan=salt_pan & visible,
        provenance=provenance,
    )
