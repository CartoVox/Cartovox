"""Rasterize local Natural Earth 1:10m physical GeoJSON layers for Real Earth."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

LAYERS = {
    'geography_regions_polys': ({'range/mtn': 'ranges', 'desert': 'deserts'}, 4),
    'geography_marine_polys': ({'ocean': 'oceans', 'sea': 'waters', 'gulf': 'waters',
                               'bay': 'waters', 'strait': 'waters'}, 4),
    'lakes': ({'lake': 'lakes', 'alkaline lake': 'lakes'}, 3),
    'rivers_lake_centerlines': ({'river': 'rivers', 'lake centerline': 'rivers'}, 3),
}
TARGET = Path(__file__).resolve().parents[1] / 'web/assets/reference/earth-physical-names.npz'


def pixels(ring):
    return [((lon + 180) * 4, (90 - lat) * 4) for lon, lat, *_ in ring]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    masks, names = {}, {}
    for layer, (kinds, rank) in LAYERS.items():
        records = json.loads((args.directory / f'ne_10m_{layer}.geojson').read_text())['features']
        for feature in records:
            props = {k.lower(): v for k, v in feature['properties'].items()}
            bucket = kinds.get(props['featurecla'].lower())
            name = (props.get('name_en') or '').strip() or (props.get('name') or '').strip()
            if not bucket or not name or props['scalerank'] > rank:
                continue
            if bucket not in masks:
                masks[bucket] = Image.new('I', (1440, 720))
                names[bucket] = ['']
            if name not in names[bucket]:
                names[bucket].append(name)
            index = names[bucket].index(name)
            draw = ImageDraw.Draw(masks[bucket])
            geom = feature['geometry']
            parts = geom['coordinates'] if geom['type'].startswith('Multi') else [geom['coordinates']]
            for part in parts:
                if bucket == 'rivers':
                    # One source cell to each side of the observed centreline.
                    draw.line(pixels(part), fill=index, width=3)
                else:
                    draw.polygon(pixels(part[0]), fill=index)
                    for hole in part[1:]:
                        draw.polygon(pixels(hole), fill=0)
    provenance = {
        'source': 'Natural Earth 1:10m physical vectors',
        'url': 'https://www.naturalearthdata.com/downloads/10m-physical-vectors/',
        'feature_service': ('https://services.arcgis.com/0xnwbwUttaTjns4i/ArcGIS/rest/services/'
                            'Natural_Earth_quick_start/FeatureServer'),
        'layer_ids': {'geography_regions_polys': 73, 'geography_marine_polys': 75,
                      'lakes': 85, 'rivers_lake_centerlines': 11},
        'query': {'outSR': 4326, 'maxAllowableOffset': 0.035, 'geometryPrecision': 3,
                  'orderByFields': 'scalerank DESC,FID'},
        'license': 'Public domain',
        'versions': {key: ('5.1.0' if key == 'geography_marine_polys' else '5.0.0') for key in LAYERS},
        'projection': 'equirectangular', 'row_order': 'north to south', 'column_order': 'west to east',
    }
    np.savez_compressed(TARGET, provenance=json.dumps(provenance), names=json.dumps(names, ensure_ascii=False),
                        **{k: np.asarray(v, dtype='<u2') for k, v in masks.items()})


if __name__ == '__main__':
    main()
