"""Natural Earth and HydroLAKES names at their measured features."""

import json

import numpy as np

from .name_continuity import FEATURE_LISTS
from .observed_earth import _labels, open_bundle


def apply(grid, measured, hydro, named):
    """Replace physical names before publishing a registry, dossier or map.

    An unlabeled survey cell has no known name. Remove its forged name and
    etymology. A people's language, a polity and an author's edits are separate.
    """
    with open_bundle() as bundle:
        names = json.loads(str(bundle['feature_names']))
        masks = {
            key: _labels(bundle[key], (grid.h, grid.w))
            for key in names
            if key in bundle and key not in ('lakes', 'rivers')
        }
        summits = json.loads(str(bundle['summits'])) if 'summits' in bundle else []
    masks['lakes'] = hydro.observed_shore_id
    masks['rivers'] = hydro.observed_named_rivers
    paths = {}
    for river in hydro.rivers:
        path = river.get('path')
        if path is not None and len(path):
            paths[int(path[len(path) // 2])] = np.asarray(path)
    sites = {'lakes': 'lake_sites', 'waters': 'water_sites', 'oceans': 'ocean_sites'}
    for bucket, records, prefix in FEATURE_LISTS:
        if bucket not in masks:
            continue
        named[bucket] = {}
        named.get('etymology', {}).pop(bucket, None)
        for i, feature in enumerate(measured.get(records, []), 1):
            row, col = feature['row'], feature['col']
            index = int(masks[bucket][row, col])
            labels = names[bucket]
            if bucket == 'continents' and 'islands' in masks and masks['islands'][row, col]:
                labels, index = names['islands'], int(masks['islands'][row, col])
            if bucket == 'rivers':
                path = paths.get(row * grid.w + col)
                if path is not None:
                    votes = np.bincount(masks[bucket].ravel()[path])
                    if len(votes) > 1 and votes[1:].max() >= max(1, 0.3 * len(path)):
                        index = 1 + votes[1:].argmax()
                    else:
                        index = 0
            if bucket == 'ranges' and not index and feature.get('summit'):
                summit = feature['summit']
                index = masks[bucket][summit['row'], summit['col']]
            label = labels[index] if index else ''
            if label:
                named[bucket][prefix + str(i)] = label
            if bucket in sites and i <= len(named.get(sites[bucket], ())):
                named[sites[bucket]][i - 1]['name'] = label
    named['rivers_far'] = {}
    named.get('etymology', {}).pop('rivers_far', None)
    named.get('etymology', {}).pop('peaks', None)
    named['peaks'] = {}
    # Keep a summit only when a named mountain lies in its measured cell.
    locations = {}
    for lon, lat, label in summits:
        point = (min(grid.h - 1, int((90 - lat) * grid.h / 180)), int((180 + lon) * grid.w / 360) % grid.w)
        locations.setdefault(point, []).append(label)
    peaks = []
    for site in named.get('peak_sites', ()):
        labels = locations.get((site['row'], site['col']), ())
        if len(labels) == 1:
            named['peaks'][site['id']] = labels[0]
            peaks.append(dict(site, name=labels[0]))
    named['peak_sites'] = peaks
