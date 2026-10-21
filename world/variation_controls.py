"""Bounded author-selected dimensions for same-seed candidate exploration."""
from __future__ import annotations

import math
from collections.abc import Mapping

# Existing defaults are unchanged. Other dimensions are explicitly opt-in.
AXES = {
    'coasts': ('Coast detail', {'coast_raggedness': .12}),
    'outline': ('Continental outline', {'craton_warp': .008, 'craton_gulf_warp': .016}),
    'relief': ('Interior relief', {'continental_relief_m': 60.}),
    'mountains': ('Mountain height and valleys', {'max_orogeny_m': 500., 'dissection_m': 180.}),
    'shelves': ('Continental shelves', {'shelf_outer_km': 30., 'shelf_depth_outer_m': 18.}),
    'basins': ('Interior basins', {'interior_basin_depth_m': 120., 'interior_basin_flood_chance': .04}),
    'seafloor': ('Ocean ridges and trenches', {'ridge_height_m': 200., 'trench_depth_m': 300.}),
    'waterline': ('Land coverage', {'target_land_fraction': .025}),
}
DEFAULT_AXES = ('coasts', 'outline', 'relief')


def normalise(raw=None):
    if raw is not None and not isinstance(raw, Mapping):
        raise ValueError('Variation settings must be an object.')
    raw = raw or {}
    axes = raw.get('axes', list(DEFAULT_AXES))
    if (not isinstance(axes, (list, tuple)) or not axes
            or any(not isinstance(key, str) or key not in AXES for key in axes)):
        raise ValueError('Choose at least one supported variation dimension.')
    strength = raw.get('strength', 1.)
    if (isinstance(strength, bool) or not isinstance(strength, (int, float))
            or not math.isfinite(strength) or not .25 <= strength <= 3):
        raise ValueError('Variation strength must be between 0.25 and 3.')
    ranking = raw.get('ranking', 'likeness')
    if ranking not in ('likeness', 'fit'):
        raise ValueError('Rank variations by likeness or brief fit.')
    keep_disabled = raw.get('keep_disabled', True)
    if not isinstance(keep_disabled, bool):
        raise ValueError('Keep zero settings off must be true or false.')
    return {'axes': list(dict.fromkeys(axes)), 'strength': float(strength),
            'ranking': ranking, 'keep_disabled': keep_disabled}


def spans(options):
    return {name: span * options['strength'] for key in options['axes']
            for name, span in AXES[key][1].items()}
