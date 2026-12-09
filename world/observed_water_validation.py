"""Independently audit modelled seasonal fluxes on the fixed observed river and lake geography."""

import numpy as np

from .scientific_validation import InvariantResult
from .sphere import Grid


def check(fields, graph, model, radius_km):
    from .lake_validation import _budget_closes
    from .surface_flow import forest_layers

    down = np.asarray(fields['channel_receiver'])
    h, w = down.shape
    area = Grid(w, h, radius_km).cell_area_km2.ravel()
    land = np.asarray(fields['hydrology_runoff_source']).ravel()
    labels = np.asarray(fields['lake_id']).ravel()
    wet = labels >= 0
    down = down.ravel()
    if (
        down.dtype.kind not in 'iu'
        or (down >= down.size).any()
        or (down < -1).any()
        or ((down >= 0) & ~land).any()
    ):
        raise ValueError('Invalid observed river receiver')
    forest_layers(down)
    nodes = {node['id']: node for node in graph['lakes']}
    if set(nodes) != set(np.unique(labels[wet])) or len(nodes) != model['solved_basins']:
        raise ValueError('Surveyed lake identities differ between graph and raster')
    send = down >= 0
    from_lake = send & wet & (labels != labels[np.maximum(down, 0)])
    into_lake = send & (labels[np.maximum(down, 0)] >= 0) & (labels != labels[np.maximum(down, 0)])
    seasons = graph['season_names']
    durations = np.asarray(model['season_weights']) * model['seconds_per_year']
    if (
        len(durations) != len(seasons)
        or (durations <= 0).any()
        or not np.isfinite(durations).all()
        or not np.isclose(sum(model['season_weights']), 1.0)
    ):
        raise ValueError('Invalid observed seasonal duration')
    dry_errors = 0
    incoming = np.zeros(down.size)
    failed = set()
    for k, (season, duration) in enumerate(zip(seasons, durations)):
        amount = np.asarray(fields[f'discharge_{season}_m3s'], dtype=float).ravel() * duration
        local = np.asarray(fields[f'runoff_{season}_mm'], dtype=float).ravel() * 1000 * area
        received = np.bincount(down[send], weights=amount[send], minlength=down.size)
        dry_errors += int(np.sum(~wet & ~np.isclose(received + local, amount, rtol=1e-5, atol=0.01)))
        incoming += np.bincount(labels[down[into_lake]], weights=amount[into_lake], minlength=down.size)
        out = np.bincount(labels[from_lake], weights=amount[from_lake], minlength=down.size)
        for lid, node in nodes.items():
            if not np.isclose(out[lid], node['seasonal_outflow_m3'][k], rtol=1e-5, atol=0.01):
                failed.add(lid)
    for lid, node in nodes.items():
        budget = node['annual_water_balance_m3']
        if (
            not _budget_closes(budget)
            or not np.isclose(incoming[lid], budget['inflow'], rtol=1e-5, atol=0.01)
            or not np.isclose(sum(node['seasonal_outflow_m3']), budget['outflow'], rtol=1e-5, atol=0.01)
        ):
            failed.add(lid)
    errors = bool(failed or dry_errors)
    return InvariantResult(
        'hydrology.lake_flux',
        'error' if errors else 'pass',
        'Observed lake budgets or channel fluxes disagree'
        if errors
        else 'Surveyed lakes and channels conserve modelled seasonal water',
        {
            'model_version': 3,
            'dry_cell_mismatches': dry_errors,
            'failed_lakes': sorted(failed),
            'lake_count': len(nodes),
        },
    )
