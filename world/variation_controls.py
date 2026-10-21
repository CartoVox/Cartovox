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
    dimension_settings = raw.get('dimensions', {})
    if not isinstance(dimension_settings, Mapping) or any(key not in AXES for key in dimension_settings):
        raise ValueError('Dimension settings must name supported variation dimensions.')
    dimensions = {}
    for key, settings in dimension_settings.items():
        if not isinstance(settings, Mapping):
            raise ValueError('Each dimension needs strength and direction settings.')
        scale = settings.get('strength', 1.)
        direction = settings.get('direction', 'both')
        if (isinstance(scale, bool) or not isinstance(scale, (int,float))
                or not math.isfinite(scale) or not .25 <= scale <= 3):
            raise ValueError('Dimension strength must be between 0.25 and 3.')
        if direction not in ('both', 'increase', 'decrease'):
            raise ValueError('Dimension direction must be both, increase or decrease.')
        if scale != 1 or direction != 'both':
            dimensions[key] = {'strength':float(scale), 'direction':direction}
    return {'axes': list(dict.fromkeys(axes)), 'strength': float(strength),
            'ranking': ranking, 'keep_disabled': keep_disabled,
            **({'dimensions':dimensions} if dimensions else {})}


def spans(options):
    return {name: span * options['strength'] * options.get('dimensions',{}).get(key,{}).get('strength',1)
            for key in options['axes']
            for name, span in AXES[key][1].items()}


def intervals(options):
    """Numeric offsets; deeper negative terrain follows the magnitude choice."""
    sizes = spans(options)
    out = {}
    for key in options['axes']:
        direction = options.get('dimensions',{}).get(key,{}).get('direction','both')
        for name in AXES[key][1]:
            span = sizes[name]
            # Shelf depth and trench depth are stored below zero. Increasing
            # their physical depth subtracts from the signed elevation.
            deeper = name in ('shelf_depth_outer_m','trench_depth_m')
            negative = direction == ('increase' if deeper else 'decrease')
            out[name] = (-span,span) if direction=='both' else (-span,0.) if negative else (0.,span)
    return out
