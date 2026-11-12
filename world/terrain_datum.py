"""Numeric source heights are translated once into the world's sea-zero datum."""
from __future__ import annotations

from dataclasses import replace
import math
import os


def _level(value):
    if isinstance(value, bool):
        raise ValueError('Terrain sea level must be a finite number of metres')
    try:
        level = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError('Terrain sea level must be a finite number of metres') from error
    if not math.isfinite(level):
        raise ValueError('Terrain sea level must be a finite number of metres')
    return level


def numeric_source_level(cfg):
    """Accept the historical input alias, but never combine conflicting datums."""
    old = _level(cfg.sea_level_m)
    source = _level(getattr(cfg, 'terrain_source_sea_level_m', 0.))
    if old and source and old != source:
        raise ValueError('Conflicting sea_level_m and terrain_source_sea_level_m; specify one source datum')
    return source if source else old


def generation_config(cfg, *, saved_world=False):
    """Canonical simulation config; loading a saved config alone never migrates it.

    Legacy nonzero-datum saves may hold authored absolute sculpt targets and
    protected heights. Their migration needs a separate qualified operation.
    """
    old = _level(cfg.sea_level_m)
    if saved_world and old:
        raise ValueError('This saved world uses a legacy nonzero elevation datum. '
                         'Rebuilding requires migration of its authored height targets and protected terrain; '
                         'the existing world has not been converted. Use Update to this version for '
                         'supported edits, or generate a new copy from the original heightfield '
                         'using terrain_source_sea_level_m.')
    level = numeric_source_level(cfg)
    numeric = os.path.splitext(str(cfg.terrain_heightmap_path))[1].lower() in ('.npy', '.npz')
    if level and not numeric:
        raise ValueError('A nonzero source sea level applies only to numeric NPY/NPZ imports; '
                         'generated terrain uses target_land_fraction and images use terrain_sea_level_fraction')
    # A moon's host decides its day, year and tilt (world/exomoon.py), and
    # a spin locked to its orbit its day and year (world/orbit.py); a free
    # planet's config comes back as it went in.
    from .exomoon import resolve
    from .orbit import resolve_spin_orbit
    return resolve_spin_orbit(resolve(
        replace(cfg, sea_level_m=0., terrain_source_sea_level_m=level)))
