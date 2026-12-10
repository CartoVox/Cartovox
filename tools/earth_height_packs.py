"""Cut the optional Real Earth close-zoom height packs (RD51).

ETOPO 2022 v1 ice-surface heights (NOAA NCEI, CC0) at three qualities, in
one-degree blocks: only blocks with land north of 60 S are kept (open ocean
and Antarctica, which Real Earth's measured coast never reads, are dropped).
Each block is int16 metres, delta-coded along its rows and zlib-compressed;
a pack is one ``.cvxh`` file (world/earth_heights.py reads it) and a JSON
manifest beside it. Packs are data only and are published on the public
releases repository, never shipped in the installer.

    python tools/earth_height_packs.py --raw DIR --out DIR [--reference DIR]

DIR (``--raw``) holds ETOPO_2022_v1_30s_N90W180_surface.nc (NetCDF4, read
with h5py, which the app does not need). ``--reference`` holds 15" tiles
(ETOPO_2022_v1_15s_*_surface.nc) to measure each quality's RMS difference
from the 15" source on land.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world.earth_heights import (  # noqa: E402
    BLOCK_COLUMNS, BLOCK_ROWS, CITATION, LICENSE, SOUTH_LIMIT_DEG, QUALITIES, encode_block, write_pack)

SOURCE_URL = ("https://www.ngdc.noaa.gov/thredds/fileServer/global/ETOPO2022/30s/"
              "30s_surface_elev_netcdf/ETOPO_2022_v1_30s_N90W180_surface.nc")
SOURCE_SAMPLES = 120  # 30 arc-seconds


#: Degrees of latitude read at a time: the source's own chunk height
#: (1440 rows of 30"), so each compressed chunk is read once.
SLAB_DEGREES = 12


def _bands(z, lat_ascending: bool, rows: int):
    """Each degree of latitude (block rows 0 .. ``rows`` - 1, 0 at the north
    pole) at 30", rows north to south, as float32 metres."""
    total = z.shape[0]
    for first in range(0, rows, SLAB_DEGREES):
        count = min(SLAB_DEGREES, rows - first)
        if lat_ascending:
            top = total - (first + count) * SOURCE_SAMPLES
            slab = np.asarray(z[top:top + count * SOURCE_SAMPLES], dtype=np.float32)[::-1]
        else:
            slab = np.asarray(z[first * SOURCE_SAMPLES:(first + count) * SOURCE_SAMPLES], dtype=np.float32)
        for index in range(count):
            yield first + index, slab[index * SOURCE_SAMPLES:(index + 1) * SOURCE_SAMPLES]


def _coarsen(band: np.ndarray, factor: int) -> np.ndarray:
    if factor == 1:
        return band
    rows, columns = band.shape
    return band.reshape(rows // factor, factor, columns // factor, factor).mean(axis=(1, 3))


def build(raw: Path, out: Path) -> dict:
    import h5py
    from world.earth_coast import COAST, LAND, bitmap
    coast = bitmap()
    path = raw / Path(SOURCE_URL).name
    out.mkdir(parents=True, exist_ok=True)
    blocks = {quality: {} for quality in QUALITIES}
    kept_rows = int(round(90 - SOUTH_LIMIT_DEG))
    with h5py.File(path, "r") as source:
        z = source["z"]
        lat = np.asarray(source["lat"])
        ascending = bool(lat[1] > lat[0])
        assert z.shape == (180 * SOURCE_SAMPLES, 360 * SOURCE_SAMPLES), z.shape
        for row, band in _bands(z, ascending, kept_rows):
            tiles = band.reshape(SOURCE_SAMPLES, 360, SOURCE_SAMPLES).swapaxes(0, 1)
            has_land = (tiles > 0).any(axis=(1, 2))
            if coast is not None:
                has_land |= np.isin(coast.state[row], (LAND, COAST))
            for quality, spec in QUALITIES.items():
                factor = SOURCE_SAMPLES // spec["samples_per_degree"]
                coarse = _coarsen(band, factor)
                side = spec["samples_per_degree"]
                for column in np.flatnonzero(has_land):
                    block = np.rint(coarse[:, column * side:(column + 1) * side]).astype(np.int16)
                    blocks[quality][(row, int(column))] = encode_block(block)
            if row % 10 == 0:
                print(f"  {row}/{kept_rows} degrees of latitude", flush=True)
    made = {}
    for quality, spec in QUALITIES.items():
        target = out / spec["filename"]
        header = {"quality": quality, "samples_per_degree": spec["samples_per_degree"],
                  "south_limit_deg": SOUTH_LIMIT_DEG, "source": SOURCE_URL}
        write_pack(target, header, blocks[quality])
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest = {
            "schema_version": 1, "pack": spec["id"], "version": 1, "quality": quality,
            "samples_per_degree": spec["samples_per_degree"], "filename": spec["filename"],
            "size": target.stat().st_size, "sha256": digest, "blocks": len(blocks[quality]),
            "block": f"{BLOCK_ROWS} x {BLOCK_COLUMNS} degree, rows north to south, columns west to east",
            "coverage": f"one-degree blocks with land north of {abs(SOUTH_LIMIT_DEG):g} S",
            "units": "metres above the EGM2008 geoid, int16",
            "dataset": "NOAA ETOPO 2022 v1, ice surface, 30 arc-second grid",
            "sampling": ("the 30\" grid itself" if spec["samples_per_degree"] == SOURCE_SAMPLES else
                         f"the mean of {SOURCE_SAMPLES // spec['samples_per_degree']} x "
                         f"{SOURCE_SAMPLES // spec['samples_per_degree']} 30\" samples, rounded to the metre"),
            "source": SOURCE_URL, "citation": CITATION, "license": LICENSE,
            "tool": "tools/earth_height_packs.py",
        }
        (out / (spec["filename"] + ".json")).write_text(json.dumps(manifest, indent=2) + "\n")
        made[quality] = manifest
        print(f"{spec['filename']}: {manifest['size'] / 1e6:.1f} MB, {manifest['blocks']} blocks, sha256 {digest}")
    return made


def reference_rms(out: Path, reference: Path) -> dict:
    """Each pack read bilinearly at the 15" samples of the reference tiles,
    against those samples, on land: the height detail the pack keeps."""
    import h5py
    from world.earth_heights import Pack
    result = {}
    for quality, spec in QUALITIES.items():
        pack = Pack(out / spec["filename"])
        squares, count = 0.0, 0
        for path in sorted(reference.glob("ETOPO_2022_v1_15s_*_surface.nc")):
            with h5py.File(path, "r") as tile:
                z = np.asarray(tile["z"], dtype=np.float32)
                lat = np.asarray(tile["lat"], dtype=np.float64)
                lon = np.asarray(tile["lon"], dtype=np.float64)
            lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
            heights, covered = pack.sample(lon2.ravel(), lat2.ravel())
            heights = heights.reshape(z.shape)
            use = covered.reshape(z.shape) & (z > 0)
            squares += float(np.sum((heights[use] - z[use]) ** 2))
            count += int(use.sum())
        result[quality] = round((squares / max(count, 1)) ** 0.5, 1)
        print(f"{quality}: RMS {result[quality]} m against 15\" on {count} land samples")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--rms-only", action="store_true")
    args = parser.parse_args()
    if not args.rms_only:
        build(args.raw, args.out)
    if args.reference is not None:
        rms = reference_rms(args.out, args.reference)
        for quality, spec in QUALITIES.items():
            path = args.out / (spec["filename"] + ".json")
            manifest = json.loads(path.read_text())
            manifest["rms_vs_15s_land_m"] = rms[quality]
            path.write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
