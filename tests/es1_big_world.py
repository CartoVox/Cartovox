"""A 16,384 x 8,192 saved world for the ES-1 bounded-read proof, written
row block by row block so the test never holds a whole field either.

Its land and realms follow formulas (:func:`land_rows`, :func:`realm_rows`)
the test can evaluate for any block to know the answer."""

import json
import os
import zipfile

import numpy as np

H, W = 8192, 16384
ROWS = 256


def land_rows(r0, r1, w=W):
    r = np.arange(r0, r1)[:, None]
    c = np.arange(w)[None, :]
    islands = ((r % 512) - 256) ** 2 + ((c % 1024) - 512) ** 2 < 200 ** 2
    # A land across the date line, and one round the north pole.
    seam = ((c < 120) | (c >= w - 120)) & (r >= 1000) & (r < 3000)
    pole = (r < 40) & ((c // 2048) % 2 == 0)
    return islands | seam | pole


def realm_rows(r0, r1, w=W):
    r = np.arange(r0, r1)[:, None]
    c = np.arange(w)[None, :]
    realm = (c // 4096) + 4 * (r // 4096)
    return np.where(land_rows(r0, r1, w), realm, -1).astype(np.int16)


def elevation_rows(r0, r1, w=W):
    land = land_rows(r0, r1, w)
    return np.where(land, 300.0, -1000.0).astype(np.float32)


def season_rows(r0, r1, w=W // 2):
    r = np.arange(r0, r1, dtype=np.float32)[:, None]
    return np.broadcast_to((r / 4096.0).astype(np.float16), (r1 - r0, w)).copy()


MEMBERS = (
    ("elevation", np.float32, (H, W), elevation_rows),
    ("land", np.bool_, (H, W), land_rows),
    ("realm", np.int16, (H, W), realm_rows),
    ("season_spring_temperature", np.float16, (H // 2, W // 2), season_rows),
)


def write(folder, members=MEMBERS):
    """The world folder: its config and its streamed archive."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 16, "radius_km": 6371.0, "width": W, "height": H}, handle)
    path = os.path.join(folder, "world_data.npz")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1,
                         allowZip64=True) as archive:
        for name, dtype, shape, rows in members:
            with archive.open(f"{name}.npy", "w", force_zip64=True) as handle:
                np.lib.format.write_array_header_1_0(
                    handle, {"descr": np.lib.format.dtype_to_descr(np.dtype(dtype)),
                             "fortran_order": False, "shape": shape})
                for r0 in range(0, shape[0], ROWS):
                    handle.write(rows(r0, min(r0 + ROWS, shape[0]), shape[1]).tobytes())
    return str(folder)
