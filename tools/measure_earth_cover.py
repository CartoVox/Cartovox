"""Compare saved Earth classes to area-majority cells in the original source rasters.

Sample every seventh model row and column. Work directly from the Beck GeoTIFF
and the indexed NASA GIBS tiles. Neither the installer bundle nor its resampler
is used to determine which source classes occupy a model cell.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.observed_earth_data import MODIS_COLOURS


def modis_classes(raw):
    """Read the GIBS palette by colour; each PNG has its own palette index order."""
    mosaic = np.zeros((5*512, 10*512), np.uint8)
    rgb = {colour: code for code, colour in MODIS_COLOURS}
    for row in range(5):
        for col in range(10):
            with Image.open(raw / "modis3" / f"{row}_{col}.png") as tile:
                palette = np.asarray(tile.getpalette()).reshape(-1, 3)
                lut = np.array([rgb.get(tuple(entry), 0) for entry in palette], dtype=np.uint8)
                image = np.asarray(tile)
                alpha = tile.info.get("transparency")
                if isinstance(alpha, bytes):
                    lut[np.flatnonzero(np.frombuffer(alpha, np.uint8) == 0)] = 0
                elif isinstance(alpha, int):
                    lut[alpha] = 0
                mosaic[row*512:(row+1)*512, col*512:(col+1)*512] = lut[image]
    mosaic[mosaic == 17] = 0
    return mosaic


def majority_at(source, shape, rows, cols):
    """Exact spherical area of each source class in each regular model cell."""
    h, w = shape
    sh, sw = source.shape
    classes = np.empty(len(rows), np.uint8)
    for i, (r, c) in enumerate(zip(rows, cols)):
        top, bottom = r*sh/h, (r+1)*sh/h
        left, right = c*sw/w, (c+1)*sw/w
        ys = np.arange(int(np.floor(top)), int(np.ceil(bottom)))
        xs = np.arange(int(np.floor(left)), int(np.ceil(right)))
        north = np.radians(90 - 180*np.maximum(ys, top)/sh)
        south = np.radians(90 - 180*np.minimum(ys + 1, bottom)/sh)
        height = np.sin(north) - np.sin(south)
        width = np.minimum(xs + 1, right) - np.maximum(xs, left)
        weights = height[:, None] * width[None, :]
        values = source[np.ix_(ys, xs)]
        classes[i] = np.bincount(values.ravel(), weights=weights.ravel()).argmax()
    return classes


def agreement(actual, expected, valid, domain):
    return dict(agreement_percent=100*float(np.mean(actual[valid] == expected[valid])),
                source_cells=int(valid.sum()), sampled_cells=int(domain.sum()))


def measure(world, raw):
    from world.biomes import BIOME_INDEX
    from world.koppen import KOPPEN_CLASSES
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        land = saved["land"]
        rr, cc = np.meshgrid(np.arange(3, land.shape[0], 7), np.arange(5, land.shape[1], 7), indexing="ij")
        rows, cols = rr[land[rr, cc]], cc[land[rr, cc]]
        domain = np.ones(len(rows), bool)
        dry = ~saved["lake"][rows, cols]
        with Image.open(raw / "1991_2020/koppen_geiger_0p1.tif") as image:
            if image.tag_v2[33550][:2] != (.1, .1) or image.tag_v2[33922][3:5] != (-180., 90.):
                raise ValueError("Unexpected Beck grid coordinates")
            beck = majority_at(np.asarray(image), land.shape, rows, cols)
        # Beck lists Aw as tropical savanna. CartoVox has a separate As index after Aw.
        codes = [row[0] for row in KOPPEN_CLASSES]
        expected_koppen = np.array([-1] + [codes.index(code) for code in codes if code != "As"])[beck]
        report = {"koppen": agreement(saved["observed_koppen"][rows, cols], expected_koppen, beck > 0, domain)}
        igbp = majority_at(modis_classes(raw), land.shape, rows, cols)
        valid = dry & (igbp > 0)
        if "observed_land_cover" in saved:
            report["igbp"] = agreement(saved["observed_land_cover"][rows, cols], igbp, valid, dry)
        keys = ("ocean", "taiga", "tropical_rain", "taiga", "temperate_forest", "temperate_forest",
                "semi_arid", "semi_arid", "savanna", "savanna", "temperate_grass", "marsh",
                "temperate_grass", "built_ground", "temperate_grass", "ice_cap", "hot_desert")
        expected_biome = np.array([BIOME_INDEX[key] for key in keys])[igbp]
        temp = saved["temp_annual"][rows, cols]
        expected_biome[(igbp == 16) & (temp < 10)] = BIOME_INDEX["cold_desert"]
        expected_biome[(igbp == 7) & (temp < 2)] = BIOME_INDEX["tundra"]
        report["biome"] = agreement(saved["biome_id"][rows, cols], expected_biome, valid, dry)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("--raw", type=Path, default=Path.home()/".cache/cartovox/observed-earth/raw")
    options = parser.parse_args()
    print(json.dumps(measure(options.world, options.raw), indent=2))
