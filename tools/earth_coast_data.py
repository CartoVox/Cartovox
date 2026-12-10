"""Cut the Real Earth coastline bitmap shipped with the app.

Natural Earth's 1:10m land and minor islands, filled into a north-up
equirectangular bitmap of 1/128 degree (about 0.9 km at the equator), one bit
a sample, land set. Map tiles of a Real Earth world draw their coast from it
(world/earth_coast.py), so straits and islands narrower than a build cell
(Vancouver Island and the Strait of Georgia at 0.5 degrees) keep their shape.

    python3 tools/earth_coast_data.py --raw DIR

DIR holds (or receives) ne_10m_land.geojson and ne_10m_minor_islands.geojson.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world.earth_coast import BUNDLE, COAST, LAND, SAMPLES_PER_DEGREE  # noqa: E402

VECTORS = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
LAYERS = ("ne_10m_land", "ne_10m_minor_islands")
OUT = ROOT / "web" / "assets" / "reference" / BUNDLE


def _fetch(raw: Path, layer: str) -> Path:
    path = raw / f"{layer}.geojson"
    if not path.exists():
        raw.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(VECTORS + path.name,
                                         headers={"User-Agent": "CartoVox reference data cutter"})
        with urllib.request.urlopen(request, timeout=300) as response:
            path.write_bytes(response.read())
    return path


def bitmap(paths) -> np.ndarray:
    """The land bitmap, rows north to south, a sample's centre at (i + .5) / SAMPLES_PER_DEGREE.

    Each polygon is filled in its own box and added: OpenCV's fill left
    one-sample seams of water across land at whole-globe coordinates.
    """
    from PIL import Image, ImageDraw
    rows, columns = 180 * SAMPLES_PER_DEGREE, 360 * SAMPLES_PER_DEGREE
    land = np.zeros((rows, columns), bool)
    for path in paths:
        for feature in json.loads(Path(path).read_text())["features"]:
            geometry = feature["geometry"]
            polygons = (geometry["coordinates"] if geometry["type"] == "MultiPolygon"
                        else [geometry["coordinates"]])
            for polygon in polygons:
                rings = [np.column_stack(((np.asarray(ring)[:, 0] + 180.0) * SAMPLES_PER_DEGREE,
                                          (90.0 - np.asarray(ring)[:, 1]) * SAMPLES_PER_DEGREE))
                         for ring in polygon]
                x0, y0 = np.floor(rings[0].min(axis=0)).astype(int) - 1
                x1, y1 = np.ceil(rings[0].max(axis=0)).astype(int) + 1
                x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, columns), min(y1, rows)
                if x0 >= x1 or y0 >= y1:
                    continue
                image = Image.new("1", (int(x1 - x0), int(y1 - y0)), 0)
                draw = ImageDraw.Draw(image)
                for k, ring in enumerate(rings):
                    draw.polygon([tuple(point) for point in ring - [x0, y0]], fill=0 if k else 1)
                land[y0:y1, x0:x1] |= np.asarray(image, dtype=bool)
    return land.astype(np.uint8)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw", type=Path, required=True)
    args = parser.parse_args()
    land = bitmap([_fetch(args.raw, layer) for layer in LAYERS])
    side = SAMPLES_PER_DEGREE
    tiles = land.reshape(180, side, 360, side).swapaxes(1, 2)
    share = tiles.mean(axis=(2, 3))
    state = np.where(share == 1, LAND, np.where(share == 0, 0, COAST)).astype(np.uint8)
    index = np.full(state.shape, -1, np.int32)
    coast = state == COAST
    index[coast] = np.arange(int(coast.sum()), dtype=np.int32)
    blocks = np.packbits(tiles[coast], axis=2, bitorder="little")
    np.savez_compressed(OUT, state=state, index=index, blocks=blocks)
    manifest = {
        "schema_version": 1,
        "name": "Real Earth coastline",
        "dataset": "Natural Earth 1:10m land and minor islands, v5.1.2",
        "source": [VECTORS + layer + ".geojson" for layer in LAYERS],
        "license": "Public domain",
        "license_source": "https://www.naturalearthdata.com/about/terms-of-use/",
        "samples_per_degree": SAMPLES_PER_DEGREE,
        "width": int(land.shape[1]), "height": int(land.shape[0]),
        "row_order": "north to south", "column_order": "west to east",
        "packing": ("one-degree blocks: state 0 water, 1 land, 2 coast; a coast block's "
                    "samples at blocks[index], numpy.packbits along rows, little bit order, 1 is land"),
        "coast_blocks": int(coast.sum()),
        "land_share": round(float(land.mean()), 6),
        "tool": "tools/earth_coast_data.py",
    }
    OUT.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"{OUT.name}: {OUT.stat().st_size / 1e6:.1f} MB, land {manifest['land_share']:.4f}")


if __name__ == "__main__":
    main()
