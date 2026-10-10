"""Check recorded shallow fluxes and aquifer summaries against saved inputs.

This checks the repeating-year reservoir's annual source/release closure, not
the unsaved infiltration calculation, deep aquifer dynamics or lake seepage.
"""
import json
from pathlib import Path

import numpy as np

VERSION = 'groundwater_flux_schema'
RECHARGE = 'groundwater_recharge_mm_yr'
BASEFLOW = 'groundwater_baseflow_mm_yr'
GROUP = {VERSION, RECHARGE, BASEFLOW}


def _read(path):
    if path.is_symlink():
        raise ValueError(f'Groundwater evidence cannot be a symlink: {path.name}')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'Expected an object in {path.name}')
    return value


def _integer(value, expected):
    return type(value) is int and value == expected


def _precision(value):
    # Retained source depths and thickness are float32 in the native archive.
    # One ULP bounds their quantization; summation uses float64 below.
    return np.abs(np.spacing(value.astype(np.float32))).astype(float)


def saved_check(root, fields):
    from .scientific_validation import InvariantResult
    identifier = 'budget.groundwater_source'
    root = Path(root)
    try:
        names = set(fields)
        present = GROUP & names
        report_path = root / 'aquifers.json'
        survey = _read(report_path) if report_path.exists() or report_path.is_symlink() else None
        provenance = survey.get('recharge_provenance') if survey is not None else None
        graph_path = root / 'hydrology_graph.json'
        graph = _read(graph_path) if graph_path.exists() or graph_path.is_symlink() else None
        groundwater = graph.get('groundwater') if graph is not None else None
        flux = groundwater.get('flux') if isinstance(groundwater, dict) else None
        recorded = (isinstance(provenance, dict) and (
            provenance.get('schema_version') is not None or provenance.get('field') is not None)) or flux is not None
        if not present and not recorded:
            return None  # Legacy absence is not a fabricated source measurement.
        if present != GROUP:
            raise ValueError('Recorded groundwater source fields are incomplete')
        for name, expected in ((VERSION, 1), ('groundwater_model_version', 2)):
            marker = np.asarray(fields[name])
            if marker.shape != () or marker.dtype.kind not in 'iu' or int(marker) != expected:
                raise ValueError(f'Unsupported groundwater marker: {name}')
        land = np.asarray(fields['land'])
        if land.ndim != 2 or not land.size or land.dtype.kind != 'b':
            raise ValueError('Groundwater requires a native boolean land raster')
        rasters = {}
        for name in (RECHARGE, BASEFLOW, 'runoff_annual_mm'):
            values = np.asarray(fields[name])
            if (values.shape != land.shape or values.dtype.kind not in 'iuf'
                    or not np.isfinite(values).all() or (values < 0).any()
                    or (values >= np.finfo(np.float32).max / 2).any()
                    or np.any(values[~land])):
                raise ValueError(f'Malformed native groundwater/runoff depths: {name}')
            rasters[name] = values.astype(float)
        recharge, baseflow, runoff = (rasters[name] for name in (RECHARGE, BASEFLOW, 'runoff_annual_mm'))
        errors = {name: _precision(values) for name, values in rasters.items()}
        arithmetic = 64 * np.finfo(float).eps * np.maximum(recharge, baseflow)
        mismatch = np.abs(recharge - baseflow) > errors[RECHARGE] + errors[BASEFLOW] + arithmetic
        if mismatch.any():
            raise ValueError(f'Repeating-year groundwater recharge/baseflow disagree in {int(mismatch.sum())} cells')
        excess = baseflow - runoff > errors[BASEFLOW] + errors['runoff_annual_mm'] + arithmetic
        if excess.any():
            raise ValueError(f'Groundwater baseflow exceeds total runoff in {int(excess.sum())} cells')
        if graph is not None:
            if (not isinstance(flux, dict) or not _integer(flux.get('schema_version'), 1)
                    or flux.get('recharge_field') != RECHARGE or flux.get('baseflow_field') != BASEFLOW
                    or not _integer(groundwater.get('model_version'), 2)):
                raise ValueError('Hydrology graph does not identify the recorded groundwater fluxes')
        verified_bodies = ambiguous_renewal = 0
        if survey is not None or 'aquifer_id' in names:
            if (survey is None or not isinstance(provenance, dict)
                    or not _integer(provenance.get('schema_version'), 1)
                    or provenance.get('field') != RECHARGE):
                raise ValueError('Aquifer report does not identify the recorded recharge source')
            bodies = survey.get('aquifers')
            if not isinstance(bodies, list) or not _integer(survey.get('aquifer_count'), len(bodies)):
                raise ValueError('Aquifer body count is inconsistent')
            indexes = np.asarray(fields['aquifer_id'])
            thickness = np.asarray(fields['aquifer_thickness_m'])
            if (indexes.shape != land.shape or indexes.dtype.kind not in 'iu'
                    or (indexes < -1).any() or (indexes >= len(bodies)).any()
                    or np.any(indexes[~land] != -1)):
                raise ValueError('Aquifer footprint/index is malformed')
            if (thickness.shape != land.shape or thickness.dtype.kind not in 'iuf'
                    or not np.isfinite(thickness).all() or (thickness < 0).any()
                    or (thickness >= np.finfo(np.float32).max / 2).any()):
                raise ValueError('Aquifer thickness is malformed')
            cfg = _read(root / 'world_config.json')
            radius = cfg['radius_km']
            h, w = land.shape
            if (isinstance(radius, bool) or not isinstance(radius, (float, int))
                    or not np.isfinite(radius) or radius <= 0
                    or not _integer(cfg.get('width'), w) or not _integer(cfg.get('height'), h)):
                raise ValueError('Aquifer source volume requires the recorded native grid/radius')
            # Match Grid's existing cell-centre metric, including its polar floor,
            # without allocating the full simulation grid or invoking a producer.
            lat = np.deg2rad(90. - (np.arange(h) + .5) * (180. / h))
            row_area = (np.pi * radius / h) * np.maximum(2. * np.pi * radius / w * np.cos(lat), 1e-6)
            area = np.broadcast_to(row_area[:, None], land.shape)
            if not np.isfinite(area).all() or (area <= 0).any():
                raise ValueError('Aquifer cell metric exceeds finite numeric range')
            for index, body in enumerate(bodies):
                mask = indexes == index
                count = int(mask.sum())
                if (not isinstance(body, dict) or body.get('id') != f'aq_{index:04d}'
                        or not count or not _integer(body.get('cells'), count)):
                    raise ValueError(f'Aquifer {index} does not match its saved footprint')
                expected = float(np.sum(recharge[mask] * area[mask]) / 1e6)
                q_error = float(np.sum(errors[RECHARGE][mask] * area[mask]) / 1e6)
                q_error += 64 * np.finfo(float).eps * expected
                # Existing heuristic uses specific yield .14 and a renewal
                # threshold .002/year. Check its source arithmetic, not whether
                # those assumptions describe a real deep aquifer or fossil age.
                volume = float(np.sum(thickness[mask].astype(float) * .14 * area[mask]) / 1000.)
                v_error = float(np.sum(_precision(thickness[mask]) * .14 * area[mask]) / 1000.)
                v_error += 64 * np.finfo(float).eps * volume
                for key, target, tolerance in (('annual_recharge_km3', expected, .0005 + q_error),
                                               ('stored_water_km3', volume, .005 + v_error)):
                    value = body.get(key)
                    if (type(value) not in (int, float) or not np.isfinite(value) or value < 0
                            or not np.isfinite(target) or not np.isfinite(tolerance)
                            or abs(value - target) > tolerance):
                        raise ValueError(f'Aquifer {index} {key} differs from its native source')
                renewable = body.get('renewable')
                if type(renewable) is not bool:
                    raise ValueError(f'Aquifer {index} renewal verdict is missing')
                decision = expected - .002 * max(volume, 1e-9)
                decision_error = q_error + .002 * v_error
                if volume == 0:
                    correct = True
                elif abs(decision) <= decision_error:
                    ambiguous_renewal += 1
                    correct = renewable  # Archive quantization straddles this threshold.
                else:
                    correct = decision > 0
                if renewable != correct:
                    raise ValueError(f'Aquifer {index} renewal verdict differs from its native source')
                verified_bodies += 1
            if not _integer(survey.get('fossil_aquifer_count'), sum(b['renewable'] is False for b in bodies)):
                raise ValueError('Aquifer renewal summary is inconsistent')
    except (ValueError, OSError, KeyError, TypeError, IndexError, OverflowError) as error:
        return InvariantResult(identifier, 'error', str(error), {})
    return InvariantResult(identifier, 'pass',
        'Recorded shallow recharge, baseflow and aquifer source summaries agree at archive precision',
        {'schema_version': 1, 'groundwater_model_version': 2, 'cells': int(land.size),
         'verified_aquifers': verified_bodies, 'renewal_threshold_ambiguous': ambiguous_renewal,
         'scope': 'Local annual shallow fluxes before surface routing/source exclusions; '
                  'not infiltration replay, deep recharge, pumping or lake-seepage return'})
