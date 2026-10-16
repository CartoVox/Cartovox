"""Independent visible channel evidence shared by health and saved validation.

Conditioned routing potential is not a surface river's water level. A dry
depression, authored ground or a salt pan cannot excuse an uphill dry channel.
Wet contacts are counted separately; this check does not solve their water head.
"""
from collections.abc import Mapping

import numpy as np

from .ui_text import Text


HEIGHT_TOLERANCE_M = .001
CHECK_ID = 'hydrology.dry_channel_heights'


def channel_height_check(elevation, land, lake, reaches):
    """Read native ``path`` or portable ``cells``; never infer interior cells.

    Compare delivered float32 heights so live and saved findings agree. Count
    directed edges once even when two reaches share them. Missing paths/masks
    remain unverified, and malformed supplied evidence is an error.
    """
    from .scientific_validation import InvariantResult

    scope = ('Directed native river edges between two land cells outside the '
             'saved lake mask. Depression IDs, salt pans and terrain protection '
             'are not exceptions. Wet contacts require separate water-head checks.')
    try:
        if elevation is None or land is None:
            return InvariantResult(CHECK_ID, 'warning',
                Text('Dry channel heights are unverified: terrain or land mask is missing'),
                {'scope': scope})
        z = np.asarray(elevation)
        ground = np.asarray(land)
        if (z.ndim != 2 or not z.size or z.dtype.kind not in 'fiu'
                or not np.isfinite(z).all() or ground.shape != z.shape
                or ground.dtype.kind != 'b'):
            raise ValueError('Channel heights need finite native terrain and a matching boolean land mask')
        with np.errstate(over='raise', invalid='raise'):
            height = z.astype(np.float32).astype(float).ravel()
        wet = None if lake is None else np.asarray(lake)
        if wet is not None and (wet.shape != z.shape or wet.dtype.kind != 'b'):
            raise ValueError('Channel heights need a matching boolean lake mask')
        ground = ground.ravel()
        wet = None if wet is None else wet.ravel()
        edges = {}
        missing = 0
        for index, reach in enumerate(reaches):
            if not isinstance(reach, Mapping):
                raise ValueError('River reaches must be objects with native cell paths')
            key = 'cells' if 'cells' in reach else 'path' if 'path' in reach else None
            if key is None:
                missing += 1
                continue
            cells = np.asarray(reach[key])
            if (cells.ndim != 1 or (cells.size and cells.dtype.kind not in 'iu')
                    or np.any(cells < 0) or np.any(cells >= height.size)):
                raise ValueError(f'River reach {index} has an invalid native cell path')
            for source, target in zip(cells[:-1], cells[1:]):
                edges.setdefault((int(source), int(target)), reach.get('id', index))
        assessed = contacts = climbs = 0
        worst = None
        for (source, target), reach_id in edges.items():
            if not (ground[source] and ground[target]):
                contacts += 1
                continue
            if wet is None:
                continue
            if wet[source] or wet[target]:
                contacts += 1
                continue
            assessed += 1
            rise = float(height[target] - height[source])
            if rise > HEIGHT_TOLERANCE_M:
                climbs += 1
                if worst is None or rise > worst['rise_m']:
                    worst = {'reach_id': reach_id, 'source_cell': source,
                             'target_cell': target, 'rise_m': rise}
        incomplete = missing > 0 or wet is None or not edges
        evidence = {'scope': scope, 'height_precision': 'float32 archive heights',
                    'failure_kind': 'physical_contradiction' if climbs else None,
                    'height_tolerance_m': HEIGHT_TOLERANCE_M,
                    'unique_channel_edges': len(edges), 'assessed_dry_edges': assessed,
                    'water_contact_edges': contacts, 'missing_path_reaches': missing,
                    'lake_mask_available': wet is not None,
                    'uphill_dry_edges': climbs,
                    'maximum_dry_edge_rise_m': worst['rise_m'] if worst else 0.,
                    'complete': not incomplete}
        location = None
        if worst:
            evidence['worst_edge'] = worst
            row, column = divmod(worst['source_cell'], z.shape[1])
            location = {'row': row, 'column': column}
        status = 'error' if climbs else 'warning' if incomplete else 'pass'
        message = (Text('{count} dry river edges climb the delivered terrain', count=climbs)
                   if climbs else Text('Dry channel heights are incompletely verified')
                   if incomplete else Text('Assessed dry river edges do not climb the delivered terrain'))
        return InvariantResult(CHECK_ID, status, message, evidence, location)
    except (ValueError, TypeError, IndexError, OverflowError, FloatingPointError) as error:
        return InvariantResult(CHECK_ID, 'error', str(error), {'scope': scope})
