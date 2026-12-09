"""Compare saved Earth months to the 30 annual source files on a regular sample.

Read every seventh model row and column. Resolve each cell's footprint into
quarter-degree cells and bilinearly sample the original TerraClimate axes at
their centres. Use only land with complete observations at all four source
corners for all years. This intentionally omits the NOAA fallback area.
"""

import argparse
from pathlib import Path
import json
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import observed_earth_data as cutter


def source_normals(raw, variable, rows, columns):
    lat = 90 - (rows + 0.5) * 0.25
    lon = -180 + (columns + 0.5) * 0.25
    y = (81.5165277777 - lat) / 0.2
    x = (lon + 179.9834722222) / 0.2
    r, c = np.floor(y).astype(int), np.floor(x).astype(int)
    result = np.zeros((12, rows.size, 4), dtype=np.float64)
    valid = np.ones_like(result, dtype=bool)
    for year in range(1991, 2021):
        plane = cutter.annual_samples(raw, variable, year)
        for i, (dy, dx) in enumerate(((0, 0), (0, 1), (1, 0), (1, 1))):
            corner = plane[:, np.clip(r + dy, 0, plane.shape[1] - 1), (c + dx) % plane.shape[2]]
            result[:, :, i] += corner
            valid[:, :, i] &= corner != (-2147483648 if variable == "ppt" else -32768)
    result *= (0.1 if variable == "ppt" else 0.01) / 30
    if variable != "ppt":
        result -= 99.0
    dy, dx = y - r, x - c
    weights = np.stack(((1 - dy) * (1 - dx), (1 - dy) * dx, dy * (1 - dx), dy * dx), axis=1)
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
            valid = (actual != -9999.0) & np.isfinite(expected)
            if not valid.any():
                raise ValueError("No source-supported months in sample")
            result[key] = dict(
                samples=int(valid.sum()),
                rmse=float(np.sqrt(np.mean((actual[valid] - expected[valid]) ** 2))),
            )
        return result


def polar_normals(world, raw):
    """Verify land beyond the TerraClimate axes against the original NOAA Gaussian grid."""
    import h5py

    with np.load(world / "world_data.npz") as saved:
        land = saved["land"]
        h, w = land.shape
        yy, xx = np.indices(land.shape)
        use = (
            land
            & ((yy % 7) == 3)
            & ((xx % 7) == 5)
            & ((90 - (yy + 0.5) * 180 / h < -58) | (90 - (yy + 0.5) * 180 / h > 83))
        )
        r, c = np.nonzero(use)
        scale = 720 // h
        y, x = np.indices((scale, scale))
        sr = (r[:, None] * scale + y.ravel()).ravel()
        sc = (c[:, None] * scale + x.ravel()).ravel()
        with np.load(cutter.ROOT / "web/assets/reference/earth-etopo2022-025deg.npz") as etopo:
            source_land = etopo["elevation"][sr, sc] >= 0

        def get(var):
            name = cutter.NOAA_VARIABLES[var]
            with h5py.File(raw / (name + ".mon.ltm.1991-2020.nc")) as nc:
                field = nc[name.split(".")[0]]
                values = field[:].astype(float) * field.attrs.get("scale_factor", 1.0) + field.attrs.get(
                    "add_offset", 0.0
                )
                lat = nc["lat"][:][::-1]
                lon = nc["lon"][:]
                if var == "ppt":
                    values *= (
                        86400
                        * np.array([31, 28 + 8 / 30, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])[:, None, None]
                    )
                else:
                    values -= 273.15
                vals = values[:, ::-1]
                yp = np.clip(90 - (sr + 0.5) * 0.25, lat[0], lat[-1])
                xp = (-180 + (sc + 0.5) * 0.25) % 360
                jy = np.clip(np.searchsorted(lat, yp), 1, len(lat) - 1)
                ix = (np.searchsorted(lon, xp) - 1) % len(lon)
                fy = (yp - lat[jy - 1]) / (lat[jy] - lat[jy - 1])
                fx = (xp - lon[ix]) % 360 / (360 / len(lon))
                top = vals[:, jy, ix] * (1 - fx) + vals[:, jy, (ix + 1) % len(lon)] * fx
                bot = vals[:, jy - 1, ix] * (1 - fx) + vals[:, jy - 1, (ix + 1) % len(lon)] * fx
                sub = np.where(source_land, top * fy + bot * (1 - fy), 0).reshape(12, len(r), -1)
                count = source_land.reshape(len(r), -1).sum(axis=1)
                return np.divide(
                    sub.sum(axis=-1), count, out=np.full((12, len(r)), np.nan), where=count > 0
                )

        result = {}
        for key, expected in [
            ("observed_temp_monthly", (get("tmin") + get("tmax")) / 2),
            ("observed_precip_monthly", get("ppt")),
        ]:
            actual = saved[key][:, r, c]
            supported = np.isfinite(expected) & (actual != -9999.0)
            result[key] = dict(
                samples=int(supported.sum()),
                rmse=float(np.sqrt(np.mean((actual[supported] - expected[supported]) ** 2))),
            )
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("--raw", type=Path, default=cutter.RAW_DEFAULT)
    args = parser.parse_args()
    cutter.OFFLINE = True
    result = measure(args.world, args.raw)
    result["polar_noaa"] = polar_normals(args.world, args.raw)
    print(json.dumps(result, indent=2))
