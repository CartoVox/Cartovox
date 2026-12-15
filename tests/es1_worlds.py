"""Small saved worlds of every shape for the ES-1 geometry tests: a folder
with the ``world_config.json`` keys the real readers read and a
``world_data.npz`` of land, realms and heights (plus a seasonal frame)."""

import json
import os

import numpy as np


def write_world(folder, config, arrays):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    np.savez_compressed(os.path.join(folder, "world_data.npz"), **arrays)
    return str(folder)


def arrays_for(land, realm, *, extra=None):
    h, w = land.shape
    rows = np.arange(h, dtype=np.float32)[:, None]
    cols = np.arange(w, dtype=np.float32)[None, :]
    out = {
        "elevation": np.where(land, 100.0 + rows + cols, -200.0).astype(np.float32),
        "land": land.astype(bool),
        "realm": np.where(land, realm, -1).astype(np.int16),
        "season_spring_temperature": (rows[::2, :1] + cols[:, ::2]).astype(np.float16),
        "archive_schema_version": np.int16(3),
        "orbital_obliquity_deg": np.array([23.4], dtype=np.float32),
    }
    out.update(extra or {})
    return out


def globe_land(h=32, w=64):
    """Two lands: one across the date line (two realms), one round the
    north pole's opposite cells, and a strait in the first."""
    land = np.zeros((h, w), dtype=bool)
    realm = np.full((h, w), -1, dtype=np.int16)
    land[10:20, 58:64] = True
    land[10:20, 0:6] = True
    realm[10:20, 58:64] = 1
    realm[10:20, 0:6] = 2
    # A strait: column 2 is sea, so 0..1 and 3..5 are apart.
    land[10:20, 2] = False
    realm[10:20, 2] = -1
    land[0:2, 5:8] = True
    land[0:2, 5 + w // 2:8 + w // 2] = True
    realm[0:2, 5:8] = 3
    realm[0:2, 5 + w // 2:8 + w // 2] = 3
    return land, realm


def globe(folder):
    land, realm = globe_land()
    return write_world(folder, {"seed": 1, "radius_km": 6371.0, "width": 64, "height": 32},
                       arrays_for(land, realm))


def sheet(folder, *, edge="sea", outline="rectangle", w=60, h=40, torus=False):
    land = np.zeros((h, w), dtype=bool)
    realm = np.full((h, w), -1, dtype=np.int16)
    land[5:15, 0:10] = True
    land[5:15, w - 10:w] = True
    land[0:4, 20:30] = True
    land[h - 4:h, 20:30] = True
    land[18:26, 25:40] = True
    realm[land] = 1
    realm[18:26, 25:40] = 2
    config = {"seed": 2, "world_shape": "flat", "flat_edge": edge, "flat_outline": outline,
              "flat_width_km": 6000.0, "flat_height_km": 4000.0, "width": w, "height": h}
    extra = {}
    if outline != "rectangle":
        from world.planar_grid import outline_mask
        inside = outline_mask(outline, w, h)
        extra["flat_inside"] = inside
        land &= inside
        realm[~inside] = -1
    if torus:
        config.update({"flat_edge": "torus", "torus_major_km": 3000.0, "torus_minor_km": 1000.0})
    return write_world(folder, config, arrays_for(land, realm, extra=extra))


def disc(folder, *, faces=2, h=32, w=64):
    land = np.zeros((h, w), dtype=bool)
    realm = np.full((h, w), -1, dtype=np.int16)
    # The front's hub: the north pole rows, both sides of the pole.
    land[0:3, 0:8] = True
    land[0:3, w // 2:w // 2 + 8] = True
    realm[0:3, :] = 4
    # A land on each face that touches the other across the equator rows,
    # which are past the rim.
    land[8:24, 40:44] = True
    realm[8:16, 40:44] = 5
    realm[16:24, 40:44] = 6
    config = {"seed": 3, "world_shape": "disc", "disc_faces": faces, "disc_rim_deg": 60.0,
              "radius_km": 6371.0, "width": w, "height": h}
    return write_world(folder, config, arrays_for(land, realm))


def ring(folder, *, w=80, h=20):
    land = np.zeros((h, w), dtype=bool)
    realm = np.full((h, w), -1, dtype=np.int16)
    land[:, 0:6] = True
    land[:, w - 6:w] = True
    land[8:12, 30:50] = True
    realm[land] = 7
    config = {"seed": 4, "world_shape": "flat", "flat_edge": "ring",
              "flat_width_km": 40000.0, "flat_height_km": 4000.0, "width": w, "height": h,
              "ring_air_holder": "walls", "ring_rim_height_m": 1500.0}
    return write_world(folder, config, arrays_for(land, realm))


def ring_system(folder, members=("alpha", "beta")):
    os.makedirs(os.path.join(folder, "rings"), exist_ok=True)
    rings = []
    for k, member in enumerate(members):
        ring(os.path.join(folder, "rings", member), w=80 + 10 * k)
        rings.append({"id": member, "name": member.title()})
    with open(os.path.join(folder, "ring_system.json"), "w", encoding="utf-8") as handle:
        json.dump({"schema_version": 1, "rings": rings, "primary_ring_id": members[0]}, handle)
    return str(folder)
