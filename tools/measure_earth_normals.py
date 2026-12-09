"""Compare saved Earth months to the 30 annual source files on a regular sample.

Read every seventh model row and column. Resolve each cell's footprint into
quarter-degree cells and bilinearly sample the original TerraClimate axes at
their centres. Use only land with complete observations at all four source
corners for all years. This intentionally omits the WorldClim fallback area.
"""
import argparse
from pathlib import Path
import json
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import observed_earth_data as cutter


def source_normals(raw, variable, rows, columns):
    lat = 90 - (rows + .5) * .25
    lon = -180 + (columns + .5) * .25
    y = (81.5165277777 - lat) / .2
    x = (lon + 179.9834722222) / .2
    r, c = np.floor(y).astype(int), np.floor(x).astype(int)
    result = np.zeros((12, rows.size, 4), dtype=np.float64)
    valid = np.ones_like(result, dtype=bool)
    for year in range(1991, 2021):
        plane = cutter.annual_samples(raw, variable, year)
        for i, (dy, dx) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))):
            corner = plane[:, np.clip(r + dy, 0, plane.shape[1] - 1), (c + dx) % plane.shape[2]]
            result[:, :, i] += corner
            valid[:, :, i] &= corner != (-2147483648 if variable == "ppt" else -32768)
    result *= (.1 if variable == "ppt" else .01) / 30
    if variable != "ppt":
        result -= 99.
    dy, dx = y - r, x - c
    weights = np.stack(((1-dy)*(1-dx), (1-dy)*dx, dy*(1-dx), dy*dx), axis=1)
    supported = valid.all(axis=-1) & (r >= 0) & (r < cutter.TERRACLIMATE_ROWS - 1)
    return np.where(supported, (result * weights).sum(axis=-1), np.nan)


def measure(world, raw):
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        land = saved["land"]
        h, w = land.shape
        if cutter.HEIGHT % h or cutter.WIDTH % w:
            raise ValueError("Expected an integer aggregation of the quarter-degree grid")
        rows, cols = np.meshgrid(np.arange(3, h, 7), np.arange(5, w, 7), indexing="ij")
        r, c = rows[land[rows, cols]], cols[land[rows, cols]]
        ny, nx = cutter.HEIGHT // h, cutter.WIDTH // w
        dy, dx = np.indices((ny, nx))
        qr = (r[:, None] * ny + dy.ravel()).ravel()
        qc = (c[:, None] * nx + dx.ravel()).ravel()
        def get(variable):
            values = source_normals(raw, variable, qr, qc)
            return values.reshape(12, r.size, ny * nx).mean(axis=-1)
        temp = (get("tmin") + get("tmax")) / 2
        rain = get("ppt")
        result = {}
        for key, expected in (("observed_temp_monthly", temp), ("observed_precip_monthly", rain)):
            actual = saved[key][:, r, c]
            valid = (actual != -9999.) & np.isfinite(expected)
            if not valid.any():
                raise ValueError("No source-supported months in sample")
            result[key] = dict(samples=int(valid.sum()),
                               rmse=float(np.sqrt(np.mean((actual[valid] - expected[valid])**2))))
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("--raw", type=Path, default=cutter.RAW_DEFAULT)
    args = parser.parse_args()
    cutter.OFFLINE = True
    print(json.dumps(measure(args.world, args.raw), indent=2))
