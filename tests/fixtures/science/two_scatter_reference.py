"""Frozen two-scatter numerical reference retained for optimization comparisons.

Projection and reduced geometry are unchanged by the oriented scatter change.
This preserves the prior update, not a second production implementation.
"""
import numpy as np
from world.moisture_transport import _reduced_geometry, _project_face_flow


def two_scatter_sampler(grid, u, v, dt):
    """Positive, bounded fixed-column transport on a reduced polar mesh.

    Native humidity/source mass is area-averaged within each local carrier
    group. Projected native face flows are aggregated with internal links
    cancelled. Every coarse group therefore retains balanced carrier inflow
    and outflow. Actual full timestep is advanced with uncapped CFL substeps.
    """
    if dt < 0:
        raise ValueError('moisture timestep must be nonnegative')
    cells, area, src, dst, inverse, mask, geometry = _reduced_geometry(grid)
    fx, fy, diagnostics = _project_face_flow(grid, u, v, dt)
    flow = np.bincount(inverse, weights=np.r_[fx[mask], fy.ravel()],
                       minlength=len(src)).astype(float, copy=False)
    forward, reverse = np.maximum(flow, 0), np.maximum(-flow, 0)
    outgoing = (np.bincount(src, weights=forward, minlength=len(area))
                + np.bincount(dst, weights=reverse, minlength=len(area)))
    incoming = (np.bincount(dst, weights=forward, minlength=len(area))
                + np.bincount(src, weights=reverse, minlength=len(area)))
    courant = float(np.max(outgoing/area))
    substeps = max(1, int(np.ceil(courant)))
    forward /= substeps
    reverse /= substeps
    keep = 1-outgoing/(substeps*area)
    diagnostics.update(geometry)
    diagnostics.update({
        'maximum_transport_outgoing_courant': courant,
        'cfl_substeps': substeps,
        'cached_flow_bytes': forward.nbytes+reverse.nbytes+keep.nbytes,
        'maximum_transport_carrier_divergence_fraction': float(np.max(np.abs(incoming-outgoing)/area)),
    })

    def apply(field):
        if not np.any(field):
            return np.zeros_like(field, dtype=float)
        q = np.bincount(cells.ravel(),
                        weights=(np.asarray(field, dtype=float)*grid.cell_area_km2).ravel(),
                        minlength=len(area))/area
        for _ in range(substeps):
            mass = (np.bincount(dst, weights=forward*q[src], minlength=len(area))
                    + np.bincount(src, weights=reverse*q[dst], minlength=len(area)))
            q = keep*q+mass/area
        return q[cells]
    apply.diagnostics = diagnostics
    return apply
