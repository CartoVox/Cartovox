"""Rasterize local Natural Earth 1:10m physical GeoJSON layers for Real Earth.

The name archive holds, for each bucket, a 1440x720 equirectangular label
image, the label->name list, and the label->Natural Earth class list. Rivers
also get a mouth mask (their nearest reach to sea or lake), peaks their
elevations, and peaks the range label they stand in, so a summit can take its
own range's principal peak.

    python tools/build_earth_names.py /path/to/ne_10m_geojson_folder

The folder holds these Natural Earth (public domain) layers, as downloaded
from the ArcGIS Natural Earth quick start FeatureServer:

    ne_10m_geography_regions_polys.geojson
    ne_10m_geography_marine_polys.geojson
    ne_10m_lakes.geojson
    ne_10m_rivers_lake_centerlines.geojson
    ne_10m_geography_regions_elevation_points.geojson
    ne_10m_geography_regions_points.geojson
    ne_10m_glaciated_areas.geojson
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

WIDTH, HEIGHT = 1440, 720
TARGET = Path(__file__).resolve().parents[1] / 'web/assets/reference/earth-physical-names.npz'

#: layer -> {bucket: (feature classes, largest scalerank kept)}
LAYERS = {
    'geography_regions_polys': {
        'continents': ({'continent'}, 9),
        'ranges': ({'range/mtn'}, 4),
        'deserts': ({'desert'}, 4),
        'regions': ({'plateau', 'basin', 'plain', 'lowland', 'peninsula', 'pen/cape',
                     'isthmus', 'gorge', 'valley', 'delta', 'foothills', 'coast',
                     'tundra', 'wetlands', 'depression', 'geoarea'}, 6),
        'islands': ({'island', 'island group'}, 5),
    },
    'geography_marine_polys': {
        'oceans': ({'ocean'}, 9),
        'waters': ({'sea', 'gulf', 'bay', 'strait', 'sound', 'channel', 'inlet',
                    'lagoon', 'fjord'}, 4),
    },
    'lakes': {'lakes': ({'lake', 'alkaline lake'}, 3)},
    'rivers_lake_centerlines': {'rivers': ({'river', 'lake centerline'}, 3)},
    'geography_regions_elevation_points': {'peaks': ({'mountain'}, 5)},
    'geography_regions_points': {
        'islands': ({'island', 'island group'}, 6),
        'capes': ({'cape'}, 6),
    },
    'glaciated_areas': {'glaciers': ({'glaciated areas'}, 5)},
}
LAYER_IDS = {
    'geography_regions_polys': 73, 'geography_marine_polys': 75, 'lakes': 85,
    'rivers_lake_centerlines': 11, 'geography_regions_elevation_points': 2,
    'geography_regions_points': 1, 'glaciated_areas': 69,
}
#: How near the sea or a lake, in source cells, a river's lowest point must
#: lie to count as its mouth. Five source cells is about 139 km at the equator.
MOUTH_DILATION = 5
#: Marine classes that are water for a river's mouth, including the wide
#: river polygons the marine layer carries in an estuary or delta.
MARINE_WATER = frozenset(('ocean', 'sea', 'gulf', 'bay', 'strait', 'sound', 'channel',
                          'inlet', 'lagoon', 'fjord', 'river', 'reef', 'generic'))


def pixels(ring):
    return [((lon + 180) * WIDTH / 360.0, (90 - lat) * HEIGHT / 180.0)
            for lon, lat, *_ in ring]


def pixel(lon, lat):
    return (float((lon + 180) * WIDTH / 360.0), float((90 - lat) * HEIGHT / 180.0))


def label_of(masks, names, kinds, ranks, bucket, name, cls, rank):
    if bucket not in masks:
        masks[bucket] = Image.new('I', (WIDTH, HEIGHT))
        names[bucket] = ['']
        kinds[bucket] = ['']
        ranks[bucket] = [99]
    if name not in names[bucket]:
        names[bucket].append(name)
        kinds[bucket].append(cls)
        ranks[bucket].append(rank)
    else:
        index = names[bucket].index(name)
        ranks[bucket][index] = min(ranks[bucket][index], rank)
    return names[bucket].index(name)


def parts_of(geometry):
    if geometry['type'].startswith('Multi'):
        return geometry['coordinates']
    return [geometry['coordinates']]


def draw_feature(masks, names, kinds, ranks, bucket, name, cls, rank, geometry):
    index = label_of(masks, names, kinds, ranks, bucket, name, cls, rank)
    draw = ImageDraw.Draw(masks[bucket])
    for part in parts_of(geometry):
        if bucket == 'rivers':
            draw.line(pixels(part), fill=index, width=3)
        elif geometry['type'].endswith('LineString'):
            draw.line(pixels(part), fill=index, width=3)
        elif geometry['type'].endswith('Point') or isinstance(part, (list, tuple)) and len(part) == 2 \
                and all(isinstance(v, (int, float)) for v in part):
            x, y = pixel(*part)
            draw.ellipse([x - 1, y - 1, x + 1, y + 1], fill=index)
        else:
            draw.polygon(pixels(part[0]), fill=index)
            for hole in part[1:]:
                draw.polygon(pixels(hole), fill=0)
    return index


def fetch_rank(props):
    try:
        return int(props.get('scalerank') or 0)
    except (TypeError, ValueError):
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    masks, names, kinds, ranks = {}, {}, {}, {}
    mouth_water = Image.new('1', (WIDTH, HEIGHT))
    peak_elevations = []
    for layer, buckets in LAYERS.items():
        path = args.directory / f'ne_10m_{layer}.geojson'
        if not path.is_file():
            raise SystemExit(f'missing Natural Earth layer: {path}')
        records = json.loads(path.read_text())['features']
        # Lower scaleranks are the more important features: draw them last so
        # they win a shared pixel, as the first archive was cut. Rivers draw
        # their longest line last, so a main stem keeps the delta a branch
        # would otherwise paint over.
        def order(row):
            props = {k.lower(): v for k, v in row['properties'].items()}
            rank = -fetch_rank(props)
            if layer != 'rivers_lake_centerlines':
                return rank, int(row['properties'].get('FID') or 0)
            length = 0.0
            for part in parts_of(row['geometry']):
                for first, second in zip(part, part[1:]):
                    length += abs(first[0] - second[0]) + abs(first[1] - second[1])
            return rank, length
        records.sort(key=order)
        for feature in records:
            props = {k.lower(): v for k, v in feature['properties'].items()}
            cls = str(props.get('featurecla') or '').strip().lower()
            name = (props.get('name_en') or '').strip() or (props.get('name') or '').strip()
            if not name:
                continue
            rank = fetch_rank(props)
            geometry = feature.get('geometry')
            if not geometry:
                continue
            if layer == 'geography_marine_polys' and cls in MARINE_WATER:
                draw = ImageDraw.Draw(mouth_water)
                for part in parts_of(geometry):
                    draw.polygon(pixels(part[0]), fill=1)
                    for hole in part[1:]:
                        draw.polygon(pixels(hole), fill=0)
            for bucket, (classes, max_rank) in buckets.items():
                if cls not in classes or rank > max_rank:
                    continue
                index = draw_feature(masks, names, kinds, ranks, bucket, name, cls, rank, geometry)
                if bucket == 'peaks':
                    elevation = props.get('elevation')
                    if isinstance(elevation, (int, float)):
                        if len(peak_elevations) <= index:
                            peak_elevations.extend([0] * (index - len(peak_elevations) + 1))
                        peak_elevations[index] = int(round(float(elevation)))
    # A river's mouth is its lowest point near the sea or a lake. The nearest
    # water cell is found from the whole line, not only its endpoints: a delta
    # branch can otherwise hide the main stem's last reach.
    water = np.array(mouth_water, dtype=bool)
    for bucket in ('oceans', 'waters', 'lakes'):
        if bucket in masks:
            water |= np.asarray(masks[bucket]) > 0
    distance_to_water = cv2.distanceTransform((~water).astype(np.uint8), cv2.DIST_L2, 5)
    mouths = np.zeros((HEIGHT, WIDTH), dtype='<u2')
    if 'rivers' in masks:
        river_pixels = np.asarray(masks['rivers'])
        for label in range(1, len(names['rivers'])):
            rows, cols = np.nonzero(river_pixels == label)
            if not len(rows):
                continue
            distance = distance_to_water[rows, cols]
            nearest = int(np.argmin(distance))
            if distance[nearest] > MOUTH_DILATION:
                continue
            row, col = int(rows[nearest]), int(cols[nearest])
            mouths[max(0, row - 1):row + 2, max(0, col - 1):col + 2] = label
    # Each peak stands in a range when the range mask covers it.
    peak_ranges = [0]
    if 'peaks' in names:
        ranges = np.asarray(masks['ranges']) if 'ranges' in masks else np.zeros((HEIGHT, WIDTH), dtype=np.int32)
        # Peak points were drawn last-wins; sample the range mask at the
        # point itself again from the layer, where two peaks share a pixel.
        ranges_by_peak = [0] * len(names['peaks'])
        layer = args.directory / 'ne_10m_geography_regions_elevation_points.geojson'
        for feature in json.loads(layer.read_text())['features']:
            props = {k.lower(): v for k, v in feature['properties'].items()}
            if str(props.get('featurecla') or '').lower() != 'mountain':
                continue
            if fetch_rank(props) > LAYERS['geography_regions_elevation_points']['peaks'][1]:
                continue
            name = (props.get('name_en') or '').strip() or (props.get('name') or '').strip()
            if not name or name not in names['peaks']:
                continue
            index = names['peaks'].index(name)
            lon, lat = feature['geometry']['coordinates'][:2]
            x, y = pixel(lon, lat)
            row = min(max(int(y), 0), HEIGHT - 1)
            col = min(max(int(x), 0), WIDTH - 1)
            ranges_by_peak[index] = int(ranges[row, col])
        peak_ranges = ranges_by_peak
    if len(peak_elevations) < len(names.get('peaks', [''])):
        peak_elevations.extend([0] * (len(names['peaks']) - len(peak_elevations)))
    weights = {}
    for bucket, image in masks.items():
        values = np.asarray(image)
        counts = np.bincount(values.ravel())
        weights[bucket] = [int(counts[index]) if index < len(counts) else 0
                           for index in range(len(names[bucket]))]
    provenance = {
        'source': 'Natural Earth 1:10m physical vectors',
        'url': 'https://www.naturalearthdata.com/downloads/10m-physical-vectors/',
        'feature_service': ('https://services.arcgis.com/0xnwbwUttaTjns4i/ArcGIS/rest/services/'
                            'Natural_Earth_quick_start/FeatureServer'),
        'layer_ids': LAYER_IDS,
        'query': {'outSR': 4326, 'maxAllowableOffset': 0.035, 'geometryPrecision': 3,
                  'orderByFields': 'scalerank DESC,FID'},
        'license': 'Public domain',
        'versions': {key: ('5.1.0' if key == 'geography_marine_polys' else '5.0.0')
                     for key in LAYERS},
        'projection': 'equirectangular', 'row_order': 'north to south',
        'column_order': 'west to east',
        'buckets': {bucket: len(rows) - 1 for bucket, rows in names.items()},
        'river_mouths': 'each river line nearest the sea or a lake, within five source cells',
    }
    arrays = {k: np.asarray(v, dtype='<u2') for k, v in masks.items()}
    arrays['river_mouths'] = mouths
    np.savez_compressed(
        TARGET, provenance=json.dumps(provenance),
        names=json.dumps(names, ensure_ascii=False),
        kinds=json.dumps(kinds, ensure_ascii=False),
        ranks=json.dumps(ranks),
        weights=json.dumps(weights),
        peak_elevations=json.dumps(peak_elevations),
        peak_ranges=json.dumps(peak_ranges),
        **arrays,
    )


if __name__ == '__main__':
    main()
