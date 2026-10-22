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
    mode=raw.get('amount_mode','standard')
    if mode not in ('standard','relative'):
        raise ValueError('Choose standard offsets or relative variation amounts.')
    amount={}
    if mode=='relative':
        percent=raw.get('relative_percent',25.)
        if (isinstance(percent,bool) or not isinstance(percent,(int,float))
                or not 1<=percent<=100 or not math.isfinite(percent)):
            raise ValueError('Relative variation amount must be from 1 to 100 percent.')
        amount={'amount_mode':mode,'relative_percent':float(percent)}
    sampling={}
    for key,low,high in [('trial_budget',24,512),('sequence_seed',0,2_147_483_647)]:
        value=raw.get(key)
        if value is None: continue
        if (isinstance(value,bool) or not isinstance(value,(int,float))
                or not low<=value<=high or not math.isfinite(value) or int(value)!=value):
            raise ValueError(f'{key.replace("_"," ").capitalize()} must be a whole number from {low} to {high:,}.')
        sampling[key]=int(value)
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
            **({'dimensions':dimensions} if dimensions else {}), **sampling, **amount}


def prepare(raw,count):
    options=normalise(raw)
    count=max(1,min(int(count),48))
    budget=options.get('trial_budget',max(24,count*2))
    if budget<count:
        raise ValueError('Variation trials must be at least the requested result count.')
    return options,count,budget


def sampling_record(raw):
    """A bounded provenance record, independent of a world's actual settings."""
    if not isinstance(raw,Mapping) or set(raw)!={'trial_budget','sequence_seed'}: return None
    try:
        record={key:value for key,value in normalise(raw).items() if key in raw}
        return record if set(record)==set(raw) else None
    except (TypeError,ValueError,OverflowError): return None


def spans(options,config=None):
    relative=options.get('amount_mode')=='relative'
    if relative and config is None:
        raise ValueError('Relative variation amounts need the current configuration.')
    return {name: (abs(float(getattr(config,name)))*options['relative_percent']/100
                  if relative and getattr(config,name) else span)
            * options['strength'] * options.get('dimensions',{}).get(key,{}).get('strength',1)
            for key in options['axes']
            for name, span in AXES[key][1].items()}


def intervals(options,config=None):
    """Numeric offsets; deeper negative terrain follows the magnitude choice."""
    sizes = spans(options,config)
    out = {}
    for key in options['axes']:
        direction = options.get('dimensions',{}).get(key,{}).get('direction','both')
        for name in AXES[key][1]:
            span = sizes[name]
            # Shelf depth and trench depth are stored below zero. Increasing
            # their physical depth subtracts from the signed elevation.
            deeper = name in ('shelf_depth_outer_m','trench_depth_m','rift_floor_m')
            negative = direction == ('increase' if deeper else 'decrease')
            out[name] = (-span,span) if direction=='both' else (-span,0.) if negative else (0.,span)
    return out
