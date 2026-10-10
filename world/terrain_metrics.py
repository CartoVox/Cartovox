"""Resolution-dependent ground measurements, separate from hydraulic potential."""
import numpy as np

MODEL_VERSION = 1
FIELD = 'terrain_slope_m_m'
VERSION_FIELD = 'terrain_slope_schema'


def maximum_descent(grid, elevation):
    """Steepest positive D8 ground drop / local stencil length, in m/m.

    Preserve the existing production N/NE/E/... metric and polar stencil.
    This is a sampled ground measure, including underwater bed relief, not a
    lake's surface slope, channel head gradient or calibrated subcell slope.
    """
    z = np.asarray(elevation, dtype=float)
    if z.shape != (grid.h,grid.w) or not z.size or not np.isfinite(z).all():
        raise ValueError('Ground slope requires finite native-grid terrain')
    result = np.zeros(z.shape,dtype=float)
    for k,adjacent in enumerate(grid.neighbors8(z)):
        dx = (0,1,1,1,0,-1,-1,-1)[k]
        dy = (-1,-1,0,1,1,1,0,-1)[k]
        distance_m = np.maximum(np.hypot(dx*grid.dlon_km,dy*grid.dlat_km)*1000.,1e-9)
        if not np.isfinite(distance_m).all() or (distance_m <= 0).any():
            raise ValueError('Ground slope requires finite positive stencil lengths')
        np.maximum(result,(z-adjacent)/distance_m,out=result)
    if not np.isfinite(result).all():
        raise ValueError('Ground slope exceeds finite numeric range')
    return result


def saved_check(root, fields):
    """Independent saved-ground recurrence, allowing only declared precision."""
    import json
    from pathlib import Path
    from .sphere import Grid
    from .scientific_validation import InvariantResult
    identifier = 'terrain.ground_slope'
    try:
        if FIELD not in fields and VERSION_FIELD not in fields:
            return InvariantResult(identifier,'warning',
                'Legacy ground slope is unverified; no saved native measurement',{})
        if not {FIELD,VERSION_FIELD,'elevation'} <= set(fields):
            raise ValueError('Ground slope evidence is incomplete')
        marker = np.asarray(fields[VERSION_FIELD])
        if marker.shape != () or marker.dtype.kind not in 'iu' or int(marker) != MODEL_VERSION:
            raise ValueError('Ground slope model marker is invalid')
        cfg = json.loads((Path(root)/'world_config.json').read_text(encoding='utf-8'))
        if not np.isfinite(cfg['radius_km']) or cfg['radius_km'] <= 0:
            raise ValueError('Ground slope radius must be finite and positive')
        grid = Grid(cfg['width'],cfg['height'],cfg['radius_km'])
        z,saved = (np.asarray(fields[k]) for k in ('elevation',FIELD))
        if (z.shape != (grid.h,grid.w) or saved.shape != z.shape
                or any(a.dtype.kind not in 'fiu' or not np.isfinite(a).all() for a in (z,saved))
                or (saved < 0).any()
                or any(np.any(np.abs(a.astype(float)) >= np.finfo(np.float32).max) for a in (z,saved))):
            raise ValueError('Ground slope fields are malformed')
        # The delivered elevation and slope are float32. Both endpoint height
        # quantizations can perturb a descent. Bound them in the same m/m metric,
        # rather than accepting arbitrary relative drift or a routing surface.
        native = z.astype(float)
        height_error = np.abs(np.spacing(z.astype(np.float32))).astype(float)
        expected = np.zeros(z.shape)
        tolerance = np.zeros(z.shape)
        offsets = ((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))
        neighbor_heights = grid.neighbors8(native)
        neighbor_errors = grid.neighbors8(height_error)
        for k,(dx,dy) in enumerate(offsets):
            length = np.maximum(np.sqrt((dx*grid.dlon_km)**2+(dy*grid.dlat_km)**2)*1000.,1e-9)
            np.maximum(expected,(native-neighbor_heights[k])/length,out=expected)
            np.maximum(tolerance,(height_error+neighbor_errors[k])/length,out=tolerance)
        tolerance += np.abs(np.spacing(saved.astype(np.float32))).astype(float)+1e-12
        if not np.isfinite(expected).all() or not np.isfinite(tolerance).all():
            raise ValueError('Ground slope precision bound exceeds finite numeric range')
        difference = np.abs(saved.astype(float)-expected)
        bad = difference > tolerance
        if bad.any():
            row,col = map(int,np.argwhere(bad)[0])
            return InvariantResult(identifier,'error',
                'Saved ground slope differs from delivered terrain',
                {'mismatched_cells':int(bad.sum()),'maximum_error_m_m':float(difference.max()),
                 'scope':'Sampled native ground; not water-surface or subcell slope'},
                {'row':row,'column':col})
    except (ValueError,OSError,KeyError,TypeError,IndexError,OverflowError) as error:
        return InvariantResult(identifier,'error',str(error),{})
    return InvariantResult(identifier,'pass',
        'Saved ground slope agrees with delivered terrain at archive precision',
        {'model_version':MODEL_VERSION,'units':'m/m','cells':int(z.size),
         'scope':'Steepest positive native D8 ground descent; not routing-potential or water-surface slope'})
