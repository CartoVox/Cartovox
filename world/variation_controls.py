"""Bounded author-selected dimensions for same-seed candidate exploration.

The studio serves `catalog()` to the Candidates step, which builds its
controls from it, so the browser offers exactly the values `normalise()`
accepts. `choices()` is the same check for a remembered or shared set of
choices (the workspace and the world recipe), with the result count beside it.
"""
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
    'cratons': ('Continental nucleus size', {'craton_radius_km': 200.}),
    'ranges': ('Mountain range spacing', {'range_spacing_km': 20.}),
    'rift_relief': ('Rift shoulders and depth', {'rift_shoulder_m': 200., 'rift_floor_m': 250.}),
    'rift_flooding': ('Rift flooding', {'rift_flood_share': .06}),
    'coastal_plains': ('Coastal plain width', {'coastal_transition_km': 30., 'active_margin_transition_km': 20.}),
    'volcanic_islands': ('Volcanic island size and swell', {'hotspot_island_km': 10., 'hotspot_swell_m': 60.}),
    'lowland_coasts': ('Lowland coast detail', {'land_break_m': 40., 'land_break_reach_km': 30.}),
    'ocean_roughness': ('Seafloor roughness', {'oceanic_relief_m': 80.}),
}
DEFAULT_AXES = ('coasts', 'outline', 'relief')
# Positive radii feed logarithms and distance profiles. Exploration cannot
# step through zero even though these Advanced fields have no global limit.
EXPLORATION_BOUNDS = {'craton_radius_km': (1., 20000.), 'hotspot_island_km': (1., 20000.)}

# The values the Candidates controls offer, and the only ones accepted.
STRENGTHS = (.25, .5, 1., 2., 3.)
DIRECTIONS = ('both', 'increase', 'decrease')
RANKINGS = ('likeness', 'fit')
COUNTS = (6, 12, 24, 48)
DEFAULT_COUNT = 24
TRIAL_BUDGETS = (24, 48, 96, 192, 384, 512)
RELATIVE_PERCENT = (1., 100.)
DEFAULT_RELATIVE_PERCENT = 25.
SEQUENCE_SEED_MAX = 2_147_483_647


def _number(value) -> bool:
    # A huge int is finite but cannot become a float; the range checks
    # after this refuse it.
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and (isinstance(value, int) or math.isfinite(value)))


def _strength(value, message: str) -> float:
    if not _number(value) or value not in STRENGTHS:
        raise ValueError(message)
    return float(value)


def normalise(raw=None):
    if raw is not None and not isinstance(raw, Mapping):
        raise ValueError('Variation settings must be an object.')
    raw = raw or {}
    axes = raw.get('axes', list(DEFAULT_AXES))
    if (not isinstance(axes, (list, tuple)) or not axes
            or any(not isinstance(key, str) or key not in AXES for key in axes)):
        raise ValueError('Choose at least one supported variation dimension.')
    strength = _strength(raw.get('strength', 1.), 'Variation strength must be ¼×, ½×, 1×, 2× or 3×.')
    ranking = raw.get('ranking', 'likeness')
    if ranking not in RANKINGS:
        raise ValueError('Rank variations by likeness or brief fit.')
    keep_disabled = raw.get('keep_disabled', True)
    if not isinstance(keep_disabled, bool):
        raise ValueError('Keep zero settings off must be true or false.')
    mode = raw.get('amount_mode', 'standard')
    if mode not in ('standard', 'relative'):
        raise ValueError('Choose standard offsets or relative variation amounts.')
    amount = {}
    if mode == 'relative':
        percent = raw.get('relative_percent', DEFAULT_RELATIVE_PERCENT)
        low, high = RELATIVE_PERCENT
        if not _number(percent) or not low <= percent <= high:
            raise ValueError('Relative variation amount must be from 1 to 100 percent.')
        amount = {'amount_mode': mode, 'relative_percent': float(percent)}
    sampling = {}
    trials = raw.get('trial_budget')
    if trials is not None:
        if not _number(trials) or trials not in TRIAL_BUDGETS:
            raise ValueError('Trial budget must be 24, 48, 96, 192, 384 or 512.')
        sampling['trial_budget'] = int(trials)
    sequence = raw.get('sequence_seed')
    if sequence is not None:
        if (not _number(sequence) or int(sequence) != sequence
                or not 0 <= sequence <= SEQUENCE_SEED_MAX):
            raise ValueError(f'Sequence seed must be a whole number from 0 to {SEQUENCE_SEED_MAX:,}.')
        sampling['sequence_seed'] = int(sequence)
    dimension_settings = raw.get('dimensions', {})
    if not isinstance(dimension_settings, Mapping) or any(key not in AXES for key in dimension_settings):
        raise ValueError('Dimension settings must name supported variation dimensions.')
    dimensions = {}
    for key, settings in dimension_settings.items():
        if not isinstance(settings, Mapping):
            raise ValueError('Each dimension needs strength and direction settings.')
        scale = _strength(settings.get('strength', 1.), 'Dimension strength must be ¼×, ½×, 1×, 2× or 3×.')
        direction = settings.get('direction', 'both')
        if direction not in DIRECTIONS:
            raise ValueError('Dimension direction must be both, increase or decrease.')
        if scale != 1 or direction != 'both':
            dimensions[key] = {'strength': scale, 'direction': direction}
    return {'axes': list(dict.fromkeys(axes)), 'strength': strength,
            'ranking': ranking, 'keep_disabled': keep_disabled,
            **({'dimensions': dimensions} if dimensions else {}), **sampling, **amount}


def choices(raw):
    """A remembered set of choices: the request options plus the result count."""
    if not isinstance(raw, Mapping):
        raise ValueError('Variation choices must be an object.')
    count = raw.get('count', DEFAULT_COUNT)
    if not _number(count) or count not in COUNTS:
        raise ValueError('Number of variations must be 6, 12, 24 or 48.')
    options = normalise({key: value for key, value in raw.items() if key != 'count'})
    if options.get('trial_budget', count) < count:
        raise ValueError('Variation trials must be at least the requested result count.')
    return {**options, 'count': int(count)}


def catalog():
    """What the Candidates step builds its variation controls from."""
    return {
        'dimensions': [{'key': key, 'label': label, 'default': key in DEFAULT_AXES}
                       for key, (label, _spans) in AXES.items()],
        'strengths': list(STRENGTHS),
        'directions': list(DIRECTIONS),
        'rankings': list(RANKINGS),
        'counts': list(COUNTS),
        'trial_budgets': list(TRIAL_BUDGETS),
        'relative_percent': {'min': RELATIVE_PERCENT[0], 'max': RELATIVE_PERCENT[1],
                             'default': DEFAULT_RELATIVE_PERCENT},
        'sequence_seed': {'min': 0, 'max': SEQUENCE_SEED_MAX},
        'defaults': {**normalise(), 'count': DEFAULT_COUNT},
    }


def prepare(raw, count):
    options = normalise(raw)
    count = max(1, min(int(count), 48))
    budget = options.get('trial_budget', max(24, count * 2))
    if budget < count:
        raise ValueError('Variation trials must be at least the requested result count.')
    return options, count, budget


def sampling_record(raw):
    """A bounded provenance record, independent of a world's actual settings."""
    if not isinstance(raw, Mapping) or set(raw) != {'trial_budget', 'sequence_seed'}:
        return None
    try:
        record = {key: value for key, value in normalise(raw).items() if key in raw}
        return record if set(record) == set(raw) else None
    except (TypeError, ValueError, OverflowError):
        return None


def spans(options, config=None):
    relative = options.get('amount_mode') == 'relative'
    if relative and config is None:
        raise ValueError('Relative variation amounts need the current configuration.')
    out = {}
    for key in options['axes']:
        scale = options['strength'] * options.get('dimensions', {}).get(key, {}).get('strength', 1)
        for name, span in AXES[key][1].items():
            current = getattr(config, name) if relative else 0
            base = abs(float(current)) * options['relative_percent'] / 100 if current else span
            out[name] = base * scale
    return out


def intervals(options, config=None):
    """Numeric offsets; deeper negative terrain follows the magnitude choice."""
    sizes = spans(options, config)
    out = {}
    for key in options['axes']:
        direction = options.get('dimensions', {}).get(key, {}).get('direction', 'both')
        for name in AXES[key][1]:
            span = sizes[name]
            # Shelf depth and trench depth are stored below zero. Increasing
            # their physical depth subtracts from the signed elevation.
            deeper = name in ('shelf_depth_outer_m', 'trench_depth_m', 'rift_floor_m')
            negative = direction == ('increase' if deeper else 'decrease')
            out[name] = (-span, span) if direction == 'both' else (-span, 0.) if negative else (0., span)
    return out
