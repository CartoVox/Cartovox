"""Verify rain/snowmelt source depths and their fixed-footprint lake budgets.

This independently integrates saved depths. Annual snow-surplus closure is
checked where atmospheric precipitation is retained; this is not a replay of
the degree-day snow timing or a lake ice/energy model.
"""
import json
from pathlib import Path

import numpy as np

from .analysis import cells_by_label
from .manifest import load_json

VERSION = 'surface_liquid_schema'
ANNUAL = 'surface_liquid_annual_mm'
SEASONS = ('midwinter', 'spring', 'midsummer', 'autumn')
SEASON_FIELDS = tuple(f'surface_liquid_{season}_mm' for season in SEASONS)
GROUP = {VERSION, ANNUAL, *SEASON_FIELDS}


def _declared(graph):
    return ((graph.get('lake_routing') or {}).get('surface_liquid') is not None
            or any(VERSION in (node.get('routing') or {})
                   or 'direct_liquid_seasonal_m3' in (node.get('routing') or {})
                   for node in graph.get('lakes') or []))


def _precision(value):
    return np.abs(np.spacing(np.asarray(value, dtype=np.float32))).astype(float)


def check_source(fields, graph, *, radius_km):
    names = set(fields)
    proof = (graph.get('lake_routing') or {}).get('surface_liquid')
    present = GROUP & names
    if not present and not _declared(graph):
        return None  # Legacy absence stays unverified, not a fabricated source.
    seasons = tuple(graph.get('season_names') or ())
    if seasons not in (SEASONS, ('annual',)):
        raise ValueError('Unrecognized surface-liquid seasons')
    seasonal_keys = [f'surface_liquid_{season}_mm' for season in seasons]
    if present != {VERSION, ANNUAL, *seasonal_keys}:
        raise ValueError('Recorded surface-liquid source fields are incomplete or incompatible')
    marker = np.asarray(fields[VERSION])
    snow_marker = np.asarray(fields['snow_model_version'])
    if (marker.shape != () or marker.dtype.kind not in 'iu' or int(marker) != 1
            or snow_marker.shape != () or snow_marker.dtype.kind not in 'iu' or int(snow_marker) != 2):
        raise ValueError('Unsupported surface-liquid or snow model marker')
    if (not isinstance(proof, dict) or type(proof.get('schema_version')) is not int
            or proof.get('schema_version') != 1 or type(proof.get('snow_model_version')) is not int
            or proof.get('snow_model_version') != 2 or proof.get('annual_field') != ANNUAL
            or proof.get('seasonal_fields') != seasonal_keys):
        raise ValueError('Lake graph does not identify the recorded liquid source')
    land = np.asarray(fields['land'])
    if land.ndim != 2 or not land.size or land.dtype.kind != 'b':
        raise ValueError('Surface liquid requires a native boolean land raster')
    def raster(key):
        data = np.asarray(fields[key])
        if (data.shape != land.shape or data.dtype.kind not in 'iuf'
                or not np.isfinite(data).all() or (data < 0).any()
                or (data >= np.finfo(np.float32).max / 2).any() or np.any(data[~land])):
            raise ValueError('Malformed native liquid/snow source depth: ' + key)
        return data.astype(float)
    annual = raster(ANNUAL)
    seasonal = np.stack([raster(key) for key in seasonal_keys])
    error = _precision(annual) + _precision(seasonal).sum(axis=0)
    error += 64 * np.finfo(float).eps * np.maximum(annual, seasonal.sum(axis=0))
    if np.any(np.abs(annual - seasonal.sum(axis=0)) > error):
        raise ValueError('Seasonal liquid input does not sum to annual input')
    atmospheric_closure = False
    if 'precip_annual' in names:
        precip = np.asarray(fields['precip_annual'])
        surplus = raster('snow_accumulation_mm_yr')
        if (precip.shape != land.shape or precip.dtype.kind not in 'iuf'
                or not np.isfinite(precip).all() or (precip < 0).any()
                or (precip >= np.finfo(np.float32).max / 2).any()):
            raise ValueError('Malformed atmospheric precipitation for liquid closure')
        error = _precision(annual) + _precision(surplus) + _precision(precip)
        error += 64 * np.finfo(float).eps * np.maximum(precip, annual + surplus)
        if np.any((np.abs(annual + surplus - precip) > error) & land):
            raise ValueError('Liquid input plus retained snow disagrees with annual precipitation')
        atmospheric_closure = True
    if (isinstance(radius_km, bool) or not np.isfinite(radius_km) or radius_km <= 0):
        raise ValueError('Liquid source requires a finite positive planet radius')
    h, w = land.shape
    latitude = np.deg2rad(90. - (np.arange(h) + .5) * 180. / h)
    area = np.broadcast_to(((np.pi * radius_km / h) * np.maximum(
        2. * np.pi * radius_km / w * np.cos(latitude), 1e-6))[:, None], land.shape)
    if not np.isfinite(area).all():
        raise ValueError('Liquid source cell metric exceeds numeric range')
    indexes = np.asarray(fields['lake_id'])
    if indexes.shape != land.shape or indexes.dtype.kind not in 'iu':
        raise ValueError('Liquid source requires native lake footprints')
    lakes = graph.get('lakes')
    if not isinstance(lakes, list):
        raise ValueError('Liquid source requires recorded lake bodies')
    seen = set()
    # Each lake's footprint is read from one grouping of the lake raster, in
    # the raster's own cell order, rather than a whole-map mask per lake.
    flat_land = land.ravel()
    flat_area = area.ravel()
    flat_seasonal = seasonal.reshape(seasonal.shape[0], -1)
    values, grouped, starts = cells_by_label(indexes)
    where = {int(value): index for index, value in enumerate(values.tolist())}
    for node in lakes:
        identity = node.get('id')
        if type(identity) is not int or identity < 0 or identity in seen:
            raise ValueError('Invalid or duplicate lake identity')
        seen.add(identity)
        index = where.get(identity)
        cells = (grouped[starts[index]:starts[index + 1]] if index is not None
                 else np.empty(0, dtype=np.int64))
        if not cells.size or not flat_land[cells].all():
            raise ValueError('Liquid source lake footprint is missing or outside land')
        routing = node.get('routing') or {}
        # Settled lakes (model 2) also wet a recorded share of the height
        # group they are pinned on; that share receives the same liquid input.
        weight = np.ones(cells.size)
        shoreline = np.asarray(routing.get('shoreline_cells', []), dtype=np.int64)
        if shoreline.size:
            fraction = float(routing.get('shoreline_fraction', 0.))
            if (not 0. <= fraction <= 1. or (shoreline < 0).any() or (shoreline >= land.size).any()
                    or (indexes.ravel()[shoreline] == identity).any()):
                raise ValueError(f'Lake {identity} shoreline share is malformed')
            # The last of a repeated cell's shares stands, as an assignment.
            share = dict(zip(shoreline.tolist(), [fraction] * shoreline.size))
            cells = np.concatenate((cells, np.fromiter(share, dtype=np.int64, count=len(share))))
            weight = np.concatenate((weight, np.fromiter(share.values(), dtype=float, count=len(share))))
            order = np.argsort(cells, kind='stable')
            cells, weight = cells[order], weight[order]
            keep = weight > 0
            cells, weight = cells[keep], weight[keep]
        with np.errstate(over='ignore', invalid='ignore'):
            scaled = flat_area[cells] * weight
            expected = np.sum(flat_seasonal[:, cells] * scaled[None, :], axis=1) * 1000.
            tolerance = np.sum(_precision(flat_seasonal[:, cells]) * scaled[None, :], axis=1) * 1000.
        tolerance += 64 * np.finfo(float).eps * expected
        if not np.isfinite(expected).all() or not np.isfinite(tolerance).all():
            raise ValueError('Liquid source volume exceeds finite numeric range')
        reported = np.asarray(routing.get('direct_liquid_seasonal_m3'), dtype=float)
        if (type(routing.get(VERSION)) is not int or routing.get(VERSION) != 1
                or reported.shape != expected.shape or not np.isfinite(reported).all()
                or (reported < 0).any() or np.any(np.abs(reported - expected) > tolerance)):
            raise ValueError(f'Lake {identity} seasonal liquid input differs from its native footprint')
        total = node['annual_water_balance_m3']['direct_precipitation']
        if (type(total) not in (int, float) or not np.isfinite(total) or total < 0
                or abs(total - float(expected.sum())) > .0005 + float(tolerance.sum())):
            raise ValueError(f'Lake {identity} annual liquid input differs from its native footprint')
    if not np.isin(indexes, [-1, *seen]).all():
        raise ValueError('Unrecorded lake footprint in liquid source evidence')
    return {'schema_version': 1, 'snow_model_version': 2, 'lake_count': len(lakes),
            'atmospheric_annual_closure_checked': atmospheric_closure,
            'scope': 'Saved rain-plus-snowmelt depths, annual snow-surplus closure where available, '
                     'and fixed native lake footprints at float32 precision; not snow timing replay, '
                     'lake ice/thermal forcing, glacier melt or finite storage.'}


def saved_check(root, fields):
    from .scientific_validation import InvariantResult
    identifier = 'budget.lake_liquid_source'
    try:
        root = Path(root)
        graph_path = root / 'hydrology_graph.json'
        if not (GROUP & set(fields)) and not graph_path.exists():
            return None
        if graph_path.is_symlink():
            raise ValueError('Liquid-source graph cannot be a symlink')
        graph = load_json(graph_path) if graph_path.exists() else {}
        if not isinstance(graph, dict):
            raise ValueError('Liquid-source graph must be an object')
        if not (GROUP & set(fields)) and not _declared(graph):
            return None
        config = json.loads((root / 'world_config.json').read_text(encoding='utf-8'))
        metrics = check_source(fields, graph, radius_km=config['radius_km'])
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
        return InvariantResult(identifier, 'error', str(error), {})
    return InvariantResult(identifier, 'pass', 'Recorded liquid source and lake footprint budgets agree', metrics)
