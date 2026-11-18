"""Agrarian scenario supply, distinct from where people want to settle.

This is a declared generic-crop reference, not observed yields or population.
Map and history use identical saved seasonal/soil/water evidence. Town appeal,
ports and ore can attract residents; they cannot create local crop production.
"""
from __future__ import annotations
import numpy as np
from .decision_maps import (SEASONS, GROWING_OPTIONAL_FIELDS, GROWING_WINDOW_THRESHOLD,
                            growing_conditions)

#: 3: no crop where the land is too cold to ripen one (no month reaches 10 °C,
#: or tundra, polar desert or ice), as the Agricultural calendar now reads it.
#: 4: no crop in a season below 10 °C, as the calendar now reads it.
#: 5: the seasons at each cell's own height, as the calendar now reads them.
#: 6: fields within reach of a reliable river or fresh lake are watered in a
#: season short of rain, as the calendar now reads them.
#: 7: the seasons' one shared reading (the frame with the annual mean's fine
#: detail), as the calendar now reads them.
#: 8: a reliable river is a perennial one still carrying 10 m3/s in its
#: driest season, not a 50,000 km2 catchment, as the calendar now reads it.
#: 9: oases and springs water fields too, and flooding rivers half, as the
#: calendar now reads them.
VERSION = 9
PEAK_FOOD_DENSITY = 30.0  # person-years of food / km2 / reference year
FOOD_FIELDS = (
    'land', 'lake', 'elevation', 'is_river', 'precip_annual',
    'groundwater_storage_mm', 'soil_fertility', 'soil_depth_m',
    'soil_drainage', 'soil_rockiness', 'temp_warmest', 'biome_id',
) + tuple(f'season_{season}_{kind}' for season in SEASONS
          for kind in ('temperature', 'precip_raw'))
#: Read when the world saved them: which rivers, lakes, oases and springs
#: water fields, and the annual mean whose fine detail half-resolution
#: seasons are grown with
#: (needed only then; decision_maps.growing_season_temperatures).
FOOD_OPTIONAL_FIELDS = (*GROWING_OPTIONAL_FIELDS, 'temp_annual')

BASIS = (
    "Local agrarian food ceiling is cell area in km² × 30 × best seasonal growing score^1.6, "
    "only where a saved seasonal sample reaches the Agricultural calendar's 0.55 threshold "
    "in a season warm enough to grow in (10 °C, or the warmest season where a month reaches "
    "10 °C), and none where no month reaches 10 °C or the map draws tundra, polar desert or ice. "
    "Within 35 km of a perennial river still carrying 10 m³/s in its driest season, or of a "
    "fresh lake, and within 8 km of an oasis or spring, a season short of rain is watered "
    "(irrigated); within 15 km of a river that floods in its wet season, it is made up to half "
    "(flood farming). "
    "It uses the same temperature, soil and water evidence as that map. Settlement appeal, "
    "harbours and mineral prospects do not increase crop supply. This generic annual-crop "
    "scenario does not model crop adoption, foraging, fisheries, livestock, technology, "
    "multiple harvests or actual yields. Residents may still use reachable imported food."
)


def food_density(arrays, radius_km, *, season_weights=None):
    """Return density and evidence; None explicitly requests the legacy fallback.

    The seasons are read as the Agricultural calendar reads them, with the
    annual mean's fine detail (decision_maps.growing_season_temperatures)."""
    shape = np.asarray(arrays['land']).shape
    missing = [name for name in FOOD_FIELDS if name not in arrays]
    seasonal_shapes = set()
    for name in FOOD_FIELDS:
        if name not in arrays:
            continue
        values = np.asarray(arrays[name])
        if values.ndim != 2 or not values.size or not np.isfinite(values).all():
            raise ValueError(f'History food input {name} must be a finite two-dimensional grid.')
        if name.startswith('season_'):
            seasonal_shapes.add(values.shape)
        elif values.shape != shape:
            raise ValueError(f'History food input {name} must share the native ground grid.')
    if len(seasonal_shapes) > 1:
        raise ValueError('History food seasonal samples must have matching grids.')
    if seasonal_shapes and seasonal_shapes != {shape}:
        if 'temp_annual' not in arrays:
            missing.append('temp_annual')
        elif np.asarray(arrays['temp_annual']).shape != shape:
            raise ValueError('History food input temp_annual must share the native ground grid.')
    evidence = {'version': VERSION, 'units': 'person-years of food per reference year',
                'basis': BASIS, 'missing_fields': missing}
    if missing:
        evidence.update(method='legacy_suitability_fallback',
            basis='Insufficient saved growing evidence: local food ceiling falls back to the legacy settlement-suitability capacity. Crop support is unverified.')
        return None, evidence
    # Inside a flat world's measure (world/planar_grid.py ``measuring``) the
    # calendar reads its slopes and its rivers' and lakes' reach on the
    # sheet's own cells, not on a globe made from the radius, and its east
    # and west edges meet only on a torus.
    from .planar_grid import current_sheet, sheet_grid
    sheet = current_sheet()
    plane = None if sheet is None else sheet_grid(sheet, *shape)
    best = growing_conditions(arrays, radius_km=radius_km,
        season_weights=season_weights, best_only=True, plane=plane)['best']
    land = np.asarray(arrays['land'], bool) & ~np.asarray(arrays['lake'], bool)
    viable = land & (best >= GROWING_WINDOW_THRESHOLD)
    density = np.where(viable, PEAK_FOOD_DENSITY * best**1.6, 0.)
    evidence.update(method='shared_growing_window_ceiling', threshold=GROWING_WINDOW_THRESHOLD,
                    viable_cells=int(viable.sum()), ground_cells=int(land.sum()),
                    season_weights=list(season_weights) if season_weights is not None else [.25]*4)
    return density, evidence
