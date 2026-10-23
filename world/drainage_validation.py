"""Saved visible-terrain repair evidence, independently measured from arrays."""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np

from .manifest import load_json

FIELDS = frozenset({'drainage_terrain_schema', 'drainage_terrain_delta_m', 'drainage_terrain_before_m',
                    'drainage_terrain_protected'})


def reach_elevation_report(elevation, reaches, *, path_key='path'):
    """Measure delivered precision, including climbs hidden by a reach's net fall.

    These are channel centreline heights, not a water-surface solution. Lake
    crossings and preserved depressions remain visible in this diagnostic.
    """
    z = np.asarray(elevation, dtype=np.float32).astype(float).ravel()
    net_rises, edge_rises = [], []
    for reach in reaches:
        raw = np.asarray(reach[path_key])
        if raw.ndim != 1 or not np.issubdtype(raw.dtype, np.integer):
            raise ValueError('River reach cells must be one-dimensional integer indices')
        if np.any(raw < 0) or np.any(raw >= z.size):
            raise ValueError('River reach points outside the saved terrain')
        if raw.size < 2:
            continue
        profile = z[raw]
        net_rises.append(float(profile[-1] - profile[0]))
        edge_rises.extend(np.diff(profile).tolist())
    return {
        'assessed_reaches': len(net_rises),
        'remaining_uphill_reaches': sum(r > .001 for r in net_rises),
        'maximum_remaining_rise_m': max([0., *net_rises]),
        'assessed_channel_edges': len(edge_rises),
        'remaining_uphill_channel_edges': sum(r > .001 for r in edge_rises),
        'maximum_channel_edge_rise_m': max([0., *edge_rises]),
        'height_tolerance_m': .001,
    }


def saved_checks(root, archive):
    from .climate_coupling import field_fingerprint
    from .drainage_terrain import SUPPORTED_MODELS
    from .scientific_validation import InvariantResult
    from .sphere import Grid
    root = Path(root)
    identifier = 'hydrology.terrain_repair'
    try:
        report_path = root / 'climate_coupling.json'
        report = (json.loads(report_path.read_text(encoding='utf-8')).get('terrain_repair')
                  if report_path.is_file() else None)
        names = set(archive)
        if not names.intersection(FIELDS) and report is None:
            return [InvariantResult(identifier, 'warning',
                'This world has no recorded visible drainage repair',
                {'scope': 'Legacy terrain remains readable; repair is unverified'})]
        if not FIELDS <= names or not isinstance(report, dict):
            raise ValueError('Visible drainage repair evidence is incomplete')
        marker = np.asarray(archive['drainage_terrain_schema'])
        if (marker.shape != () or marker.dtype.kind not in 'iu'
                or int(marker) not in SUPPORTED_MODELS or type(report.get('model_version')) is not int
                or report['model_version'] != int(marker)):
            raise ValueError('Unsupported visible drainage repair version')
        z = np.asarray(archive['elevation'], dtype=float)
        land = np.asarray(archive['land'])
        delta = np.asarray(archive['drainage_terrain_delta_m'])
        before = np.asarray(archive['drainage_terrain_before_m'])
        protected = np.asarray(archive['drainage_terrain_protected'])
        if (z.ndim != 2 or not z.size or delta.shape != z.shape or land.shape != z.shape
                or protected.shape != z.shape or land.dtype.kind != 'b'
                or protected.dtype.kind != 'b' or delta.dtype.kind not in 'fiu'
                or before.shape != z.shape or before.dtype.kind not in 'fiu'
                or not np.isfinite(before).all()
                or not np.isfinite(delta).all() or not np.isfinite(z).all()):
            raise ValueError('Visible drainage repair fields have invalid shapes, types or values')
        delivered = z
        if 'coastal_deposit_m' in names:
            # What the sea built last, after the repair, the fans and the
            # drowned valleys: barriers, spits and atoll islands raised out of
            # the sea, and the lagoons behind them, sea before and after. The
            # saved change gives back the heights before it.
            built = np.asarray(archive['coastal_deposit_m'])
            if built.shape != z.shape or built.dtype != np.float64 or not np.isfinite(built).all():
                raise ValueError('Coastal-deposit ground has an invalid shape, type or values')
            changed = built != 0
            if changed.any():
                raised = changed & land
                old = z - built
                if (np.any(old[changed] >= 0) or np.any(z[raised] <= 0) or np.any(built[raised] <= 0)
                        or np.any(z[changed & ~land] >= 0) or np.any(protected[changed])):
                    raise ValueError('Coastal-deposit ground was not built on the sea')
                z = np.where(changed, old, z)
                land = land & ~raised
        if 'delta_built_ground' in names:
            # A delta built out into the sea after the repair is its own ground:
            # sea before it (its heights are the repair's, untouched at sea),
            # low land after. The repair is measured on the ground it made.
            fan = np.asarray(archive['delta_built_ground'])
            if fan.shape != z.shape or fan.dtype.kind != 'b':
                raise ValueError('Delta-built ground has an invalid shape or type')
            if fan.any():
                if (np.any(before[fan] > 0) or not land[fan].all() or np.any(z[fan] <= 0)
                        or np.any(protected[fan]) or np.any(delta[fan] != 0)):
                    raise ValueError('Delta-built ground was not open sea before the delta, '
                                     'or is not low land after it')
                z = np.where(fan, before.astype(float), z)
                land = land & ~fan
        if 'coastal_form_m' in names:
            # Valleys the sea drowned after the repair: land the repair read,
            # sea after it; the saved change gives back the repaired heights.
            form = np.asarray(archive['coastal_form_m'])
            if form.shape != z.shape or form.dtype != np.float64 or not np.isfinite(form).all():
                raise ValueError('Coastal-form ground has an invalid shape, type or values')
            drowned = form != 0
            if drowned.any():
                if np.any(form > 0) or land[drowned].any() or np.any(z[drowned] >= 0):
                    raise ValueError('Coastal-form ground was not lowered into the sea')
                z = np.where(drowned, z - form, z)
                land = land | drowned
        if 'outlet_incision_m' in names:
            # Outlets humid basins cut right after the repair
            # (world/basin_outlets.py): land lowered, never protected ground;
            # the saved change gives back the repaired heights.
            incised = np.asarray(archive['outlet_incision_m'])
            if incised.shape != z.shape or incised.dtype != np.float64 or not np.isfinite(incised).all():
                raise ValueError('Lake-outlet ground has an invalid shape, type or values')
            cut = incised != 0
            if cut.any():
                if np.any(incised > 0) or not land[cut].all() or np.any(protected[cut]):
                    raise ValueError('Lake-outlet ground was not cut into unprotected land')
                z = np.where(cut, z - incised, z)
        # Two rounded float32 heights may differ by many orders of magnitude.
        # Subtracting their delta can lose a tiny original height even in
        # float64. Keep both surfaces instead of weakening fingerprint checks.
        if not np.array_equal(delta, z-before.astype(float)):
            raise ValueError('Visible drainage repair delta differs from its saved before/after heights')
        if np.any(delta[protected | ~land] != 0):
            raise ValueError('Visible drainage repair modified protected or ocean ground')
        cfg = json.loads((root / 'world_config.json').read_text(encoding='utf-8'))
        radius = float(cfg['radius_km'])
        if not np.isfinite(radius) or radius <= 0 or report['radius_km'] != radius:
            raise ValueError('Visible drainage repair planet radius differs from settings')
        if (report['shape'] != list(z.shape)
                or z.shape != (cfg['height'], cfg['width'])):
            raise ValueError('Visible drainage repair grid differs from settings')
        for field, value, mask in (
                ('before_fingerprint', before, False), ('after_fingerprint', z, False),
                ('land_fingerprint', land, True), ('protected_fingerprint', protected, True)):
            if report[field] != field_fingerprint(value, mask=mask):
                raise ValueError(f'Visible drainage repair {field} is stale')
        bounds = {'maximum_allowed_fill_m': 'hydro_micro_depression_depth_m',
                  'maximum_allowed_cut_m': 'hydro_breach_max_depth_m',
                  'maximum_path_cells': 'hydro_breach_max_length_cells'}
        for recorded, setting in bounds.items():
            value = float(cfg[setting])
            if not np.isfinite(value) or value < 0 or report[recorded] != value:
                raise ValueError(f'Visible drainage repair bound differs from {setting}')
        # Delta is a difference of two independently rounded float32 heights.
        tolerance = max(1e-6, 2*float(np.spacing(np.float32(np.max(np.abs(before))))))
        if (np.any(delta > report['maximum_allowed_fill_m'] + tolerance)
                or np.any(-delta > report['maximum_allowed_cut_m'] + tolerance)):
            raise ValueError('Visible drainage repair exceeds its configured height bounds')
        grid = Grid(z.shape[1], z.shape[0], radius)
        if int(marker) >= 2:
            # Inspect the delivered corridor independently of the repair code.
            # A later proposal must not strand an accepted escape behind a rise.
            neighbours = None
            actions = report.get('actions')
            if not isinstance(actions, list):
                raise ValueError('Monotone drainage repair actions are missing')
            for action in actions:
                if not isinstance(action, dict):
                    raise ValueError('Monotone drainage repair action is malformed')
                if action.get('kind') != 'breach' or action.get('status') != 'applied':
                    continue
                raw = np.asarray(action.get('escape_path'))
                if (raw.ndim != 1 or raw.dtype.kind not in 'iu' or raw.size < 2
                        or np.any(raw < 0) or np.any(raw >= z.size)
                        or np.unique(raw).size != raw.size
                        or type(action.get('path_cells')) is not int
                        or action['path_cells'] != raw.size - 1
                        or raw.size - 1 > report['maximum_path_cells']):
                    raise ValueError('Monotone drainage escape path is invalid or exceeds its length bound')
                if neighbours is None:
                    neighbours = grid.neighbors8(np.arange(z.size).reshape(z.shape)).reshape(8, -1)
                if not np.all(np.any(neighbours[:, raw[:-1]] == raw[1:][None, :], axis=0)):
                    raise ValueError('Monotone drainage escape path skips native neighbours')
                if (not land.ravel()[raw[:-1]].all()
                        or np.any(np.diff(z.ravel()[raw]) > .001)):
                    raise ValueError('Accepted drainage escape climbs the delivered terrain')
                if int(marker) >= 3:
                    if action.get('escape_method') not in ('flood_parent', 'bounded_search'):
                        raise ValueError('Drainage escape search method is missing or invalid')
                    if not land.ravel()[raw[-1]] and z.ravel()[raw[-2]] < float(cfg['sea_level_m'])-.001:
                        raise ValueError('Drainage escape falls below its ocean surface boundary')
        measured = {
            'changed_cells': int(np.count_nonzero(delta)),
            'protected_cells': int(protected.sum()),
            'maximum_fill_m': float(max(0., delta.max())),
            'maximum_cut_m': float(max(0., -delta.min())),
            'filled_volume_km3': float((np.maximum(delta, 0)*grid.cell_area_km2).sum()/1000),
            'cut_volume_km3': float((np.maximum(-delta, 0)*grid.cell_area_km2).sum()/1000),
        }
        for field, value in measured.items():
            matches = ((type(report[field]) is int and report[field] == value)
                       if type(value) is int else np.isclose(report[field], value, rtol=1e-10, atol=1e-10))
            if not matches:
                raise ValueError(f'Visible drainage repair {field} differs from saved heights')
        graph = load_json(root / 'hydrology_graph.json')
        geometry = reach_elevation_report(delivered, graph['river_reaches'], path_key='cells')
        for field, value in geometry.items():
            if report[field] != value:
                raise ValueError(f'Visible drainage repair {field} differs from saved river geometry')
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        return [InvariantResult(identifier, 'error', str(error), {})]
    return [InvariantResult(identifier, 'pass',
                'Recorded terrain changes match saved heights, protection and configured bounds', measured),
            InvariantResult('hydrology.visible_channel_heights',
                'warning' if geometry['remaining_uphill_channel_edges'] else 'pass',
                'Some channel edges still climb the delivered terrain; inspect lake crossings and preserved depressions'
                if geometry['remaining_uphill_channel_edges'] else 'Recorded channel edges do not climb the delivered terrain',
                {**geometry, 'scope': 'All saved channel edges; no lake/depression exclusion. Not a water-surface calculation.'})]
