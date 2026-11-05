"""The ground a world's place offers a city (Delta V15, Workstream B).

``GET /api/worlds/{id}/places/{pid}/city-site`` answers with the city's frame
site, a TerrainField in document form (web/cartovox-city-terrain.js) and the
settlement recipe the city engine plans from.

Phase 0 wraps the scalars Settlement Studio already reads
(world/settlement_context.py) as a constant field: one height everywhere, the
place's elevation, and no water of its own (the recipe's water system still
lays the site's river, lake or shore). The finest-source sampler replaces the
body of :func:`city_site`; the answer's shape is the frozen v1 interface.
"""
from __future__ import annotations

import base64
import gzip
import math
from typing import Any

import numpy as np

FORMAT = 'cartovox-city-site'
VERSION = 1
MIN_EXTENT_M = 500
MAX_EXTENT_M = 40_000
MAX_SIDE_CELLS = 8192


def default_cell_m(population: int) -> float:
    """Owner decision D4: 10 m cells, 5 m for a city under 50,000 people."""
    return 5.0 if population < 50_000 else 10.0


def default_extent_m(population: int) -> float:
    """A sheet about four and a half plan radii across: 6 km at 200,000, 14 km at a million."""
    radius = 9 * math.sqrt(max(1, population) / 8)
    return float(min(MAX_EXTENT_M, max(2000, math.ceil(4.5 * radius / 100) * 100)))


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def city_site(folder: str, world_id: str, place_id: str, *, extent_m: float | None = None,
              cell_m: float | None = None, region: str | None = None,
              season: str = 'annual') -> dict:
    from .settlement_context import settlement_context
    context = settlement_context(folder, world_id, place_id, season, region=region)
    recipe = context['recipe']
    population = int(recipe['settlement']['population'])
    cell = default_cell_m(population) if cell_m is None else float(cell_m)
    extent = default_extent_m(population) if extent_m is None else float(extent_m)
    if not MIN_EXTENT_M <= extent <= MAX_EXTENT_M:
        raise ValueError(f'Choose a site from {MIN_EXTENT_M:,} to {MAX_EXTENT_M:,} metres across')
    if not 1 <= cell <= 100:
        raise ValueError('Choose terrain cells from 1 to 100 metres')
    side = math.ceil(extent / cell)
    if side > MAX_SIDE_CELLS:
        raise ValueError(f'A site is at most {MAX_SIDE_CELLS:,} cells across; use larger cells')
    world_context = recipe.get('worldContext') or {}
    evidence = world_context.get('evidence') or {}
    source = world_context.get('source') or {}
    elevation = _number(recipe['settlement'].get('elevation'))
    height_dm = int(max(-32768, min(32767, round((elevation or 0.0) * 10))))
    heights = np.full(side * side, height_dm, dtype='<i2')
    grid = evidence.get('grid_cell_km') or {}
    cell_km = [v for v in (_number(grid.get('north_south')), _number(grid.get('east_west'))) if v]
    relief = _number(evidence.get('regional_relief_m'))
    half = side * cell / 2
    return {
        'format': FORMAT, 'version': VERSION,
        'site': {
            'world_id': world_id, 'place_id': place_id, 'region_id': region,
            'level': 'region' if region else 'world',
            'lonlat': [_number(source.get('lon')), _number(source.get('lat'))],
            'north_rad': 0.0,
            'source_cell_m': round(sum(cell_km) / len(cell_km) * 1000) if cell_km else None,
        },
        'terrain': {
            'cell_m': cell, 'origin': [-half, -half], 'cols': side, 'rows': side,
            'height': {'encoding': 'int16-dm-gzip-base64',
                       'data': base64.b64encode(gzip.compress(heights.tobytes(), mtime=0)).decode('ascii')},
            'water': [], 'cliffs': [],
            'provenance': [{'layer': 'height', 'source': 'region' if region else 'world', 'kind': 'constant',
                            'height_m': height_dm / 10, 'relief_m': relief}],
        },
        # The scalars the constant field stands in for, as Settlement Studio reads them.
        'scalars': {'elevation_m': elevation, 'relief_m': relief,
                    'uphill_rad': _number(evidence.get('uphill_angle_rad')),
                    'temperature_c': _number(recipe['settlement'].get('temperature'))},
        'settlement': context['settlement'],
        'recipe': recipe,
    }
