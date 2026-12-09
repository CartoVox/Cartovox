"""Saved remaining-basin policy proof, separate from lake and river physics."""
from pathlib import Path
import json
import numpy as np

from .manifest import load_json

EVIDENCE_FIELDS = frozenset({'hydrology_conditioning_schema', 'land', 'elevation',
    'depression_id', 'hydrology_filled_elevation_m', 'hydrology_routing_elevation_m'})


def saved_check(root, fields):
    from .scientific_validation import InvariantResult
    from .sphere import Grid
    identifier = 'hydrology.remaining_basins'
    try:
        root = Path(root)
        graph_path = root/'hydrology_graph.json'
        graph = load_json(graph_path) if graph_path.is_file() else {}
        model = graph.get('conditioning', {})
        marker = fields.get('hydrology_conditioning_schema')
        if marker is None:
            if model.get('model_version', 1) != 1:
                raise ValueError('Remaining-basin policy marker is missing')
            return InvariantResult(identifier, 'warning',
                'Legacy conditioning remains readable; remaining-basin policy is unverified', {})
        raw = np.asarray(marker)
        if raw.shape != () or raw.dtype.kind not in 'iu' or int(raw) not in (1,2):
            raise ValueError('Remaining-basin policy marker is invalid')
        if int(raw) == 1:
            if model.get('model_version', 1) != 1:
                raise ValueError('Remaining-basin policy marker differs from graph')
            return InvariantResult(identifier, 'warning',
                'Legacy conditioning remains readable; remaining-basin policy is unverified', {})
        if model.get('model_version') != 2 or model.get('mode') != 'remaining_depressions':
            raise ValueError('Saved hydrology uses repair proposals instead of remaining basins')
        if not EVIDENCE_FIELDS <= set(fields):
            raise ValueError('Remaining-basin policy evidence is incomplete')
        land = np.asarray(fields['land']); z = np.asarray(fields['elevation'])
        labels = np.asarray(fields['depression_id'])
        filled = np.asarray(fields['hydrology_filled_elevation_m'])
        routing = np.asarray(fields['hydrology_routing_elevation_m'])
        if (land.ndim != 2 or land.dtype.kind != 'b' or not land.size
                or labels.dtype.kind not in 'iu' or (labels < -1).any()
                or any(a.dtype.kind not in 'fiu' for a in (z,filled,routing))
                or any(a.shape != land.shape or not np.isfinite(a).all()
                       for a in (z,labels,filled,routing))):
            raise ValueError('Remaining-basin fields have invalid shapes, types or values')
        lake_model = fields.get('lake_routing_schema')
        observed = lake_model is not None and int(np.asarray(lake_model)) == 3
        settled = lake_model is not None and int(np.asarray(lake_model)) in (2,3)
        if settled:
            # Lake routing model 2 routes on the settled water surface: the
            # delivered ground, or the lake level over standing water. The
            # filled potential stays an inventory and is never a surface
            # water may cross as a dry breach.
            if not {'lake_id', 'lake_depth_m'} <= set(fields):
                raise ValueError('Settled routing evidence needs lake footprints and depths')
            wet = np.asarray(fields['lake_id']) >= 0
            depth = np.asarray(fields['lake_depth_m'], dtype=float)
            ground = z.astype(float)
            expected = np.where(wet, ground + depth, ground)
            # Ground, depth and (after stage checkpoints) the level itself are
            # each rounded to float32 once; allow exactly those spacings.
            allowance = (np.abs(np.spacing(z.astype(np.float32))).astype(float)
                         + np.abs(np.spacing(depth.astype(np.float32))).astype(float)
                         + np.abs(np.spacing(routing.astype(np.float32))).astype(float) + 1e-6)
            above = land & (routing > filled + allowance)
            if observed:
                # Prescribed lake levels may stand above the spill potential
                # of the coarse DEM. Verify each surface against its survey
                # record; an unexplained rise over dry land remains invalid.
                ids = np.asarray(fields['lake_id'])
                from .analysis import cells_by_label
                values, grouped, bounds = cells_by_label(ids)
                surveyed = {node['id']:node for node in graph.get('lakes',())}
                for k,id_ in enumerate(values):
                    if id_ < 0:
                        continue
                    node = surveyed[int(id_)]
                    if node['routing'].get('level_basis') != 'HydroLAKES':
                        raise ValueError('Missing surveyed lake level')
                    group = grouped[bounds[k]:bounds[k+1]]
                    if (abs(routing.ravel()[group]-node['level_m']) > allowance.ravel()[group]).any():
                        raise ValueError('Lake level differs from its recorded survey')
                above &= ~wet
            if above.any() and land.all():
                # With no ocean the filled potential is seeded at the planet's
                # lowest cell (hydrography._priority_flood_core), so the lake
                # standing there is the terminal reservoir no spill bounds
                # (depression_hierarchy) and rises above that potential.
                lake_id = np.asarray(fields['lake_id'])
                seed = filled == filled.min()
                above &= ~np.isin(lake_id, lake_id[seed & wet])
            if np.any(land & (np.abs(routing - expected) > allowance)) or above.any():
                raise ValueError('Settled routing differs from the saved water surface')
        elif not np.array_equal(routing, filled):
            raise ValueError('Remaining-basin routing claims a virtual terrain breach')
        depression_cells = labels >= 0
        ids,inverse,counts = np.unique(labels[depression_cells],return_inverse=True,return_counts=True)
        if ((labels >= 0) & ~land).any():
            raise ValueError('Ocean cannot belong to a remaining land depression')
        basins = graph.get('depressions')
        if not isinstance(basins,list) or any(not isinstance(b,dict) for b in basins):
            raise ValueError('Remaining-basin graph inventory is missing')
        if (any(type(b.get('id')) is not int for b in basins)
                or sorted(b['id'] for b in basins) != ids.tolist()):
            raise ValueError('Remaining-basin graph differs from saved depression IDs')
        cfg = json.loads((root/'world_config.json').read_text(encoding='utf-8'))
        if land.shape != (cfg['height'],cfg['width']):
            raise ValueError('Remaining-basin grid differs from settings')
        epsilon = float(cfg['hydro_depression_epsilon_m'])
        if not np.isfinite(epsilon) or epsilon < 0 or np.any(np.abs(z) > np.finfo(np.float32).max):
            raise ValueError('Remaining-basin terrain or depression threshold is invalid')
        # Native saved ground is float32; the routing potential is retained
        # float64. Require clear footprints without inventing sub-ULP certainty
        # at the original strict depression threshold.
        tolerance = np.maximum(1e-6,np.abs(np.spacing(z.astype(np.float32))).astype(float))
        depth = filled-z.astype(float)
        if (np.any(land & (depth < -tolerance))
                or np.any(land & (depth > epsilon+tolerance) & ~depression_cells)
                or np.any(land & (depth < epsilon-tolerance) & depression_cells)):
            raise ValueError('Remaining depression IDs disagree with saved ground and filled potential')
        grid = Grid(cfg['width'],cfg['height'],cfg['radius_km'])
        measured = dict(zip(ids.tolist(),counts.tolist()))
        areas = dict(zip(ids.tolist(),np.bincount(inverse,
                         weights=grid.cell_area_km2[depression_cells]).tolist()))
        proposals = {k:0 for k in ('fill','breach','preserve')}
        for basin in basins:
            bid = basin['id']
            if basin.get('conditioning') != 'preserve':
                raise ValueError('A remaining depression is falsely declared filled or breached')
            if (type(basin.get('cell_count')) is not int
                    or basin['cell_count'] != measured[bid]
                    or not np.isclose(basin.get('area_km2'),areas[bid],rtol=1e-12,atol=1e-6)):
                raise ValueError('Remaining-basin cell count or area differs from its saved footprint')
            pit = basin.get('pit')
            if (not isinstance(pit,dict) or type(pit.get('cell')) is not int
                    or not 0 <= pit['cell'] < land.size
                    or labels.ravel()[pit['cell']] != bid):
                raise ValueError('Remaining-basin pit is outside its saved footprint')
            proposal = basin.get('repair_proposal')
            if proposal not in proposals:
                raise ValueError('Remaining-basin repair recommendation is missing or invalid')
            proposals[proposal] += 1
        expected = {'depression_count':len(basins),'preserved_basins':len(basins),
                    'filled_micro_depressions':0,'breached_depressions':0}
        if any(type(model.get(k)) is not int or model[k] != v for k,v in expected.items()):
            raise ValueError('Remaining-basin diagnostics differ from saved inventory')
        hints = model.get('repair_candidates')
        if (not isinstance(hints,dict) or set(hints) != set(proposals)
                or any(type(value) is not int for value in hints.values())
                or hints != proposals):
            raise ValueError('Repair recommendation counts differ from remaining-basin graph')
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as error:
        return InvariantResult(identifier,'error',str(error),{})
    return InvariantResult(identifier,'pass',
        'Every saved remaining depression is a retained basin candidate, not a completed terrain repair',
        {**expected,'repair_candidates':proposals,
         'routing_surface':'settled water surface' if settled else 'filled potential',
         'scope':'Classification/footprint/routing-surface agreement; not finite-volume lake or dry-channel physics'})
