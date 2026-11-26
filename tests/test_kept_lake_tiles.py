"""A stamped crater lake, cenote or maar keeps its bowl on a continent or
region map's tiles as the World map's rebuild keeps it (world/craters.py
``kept_on``): the tiles' erosion, river corridors and coast forms leave the
bowl and its rim as laid, and their water holds the lake in it."""

import base64
from types import SimpleNamespace

import numpy as np

from tests.test_region_maps import _room, small_levels  # noqa: F401  (a fixture)
from tests.test_region_sculpt import _apply_to_world, _built, _steps
from world import continent_hydrology as ch
from world import craters
from world import region_generation as rg
from world import region_sculpt as rsc
from world.region_steps import read_window
from world.sculpt_stamp import LAKE_SHAPES
from world.regional_refinement_hydrology import priority_flood

RADIUS = 6100.0
LAT, LON = 2.04, 178.98


def _lake_stamp(shape="crater_lake", **extra):
    return {"tool": "stamp", "path": [{"lat": LAT, "lon": LON}], "radius_km": 20.0,
            "delta_m": 300.0, "bearing_deg": 0.0, "hardness": 0.75, "strength": 1.0,
            "stamp_shape": shape, "stamp_blend": "add", **extra}


def _closed_depth(z, known, frame, reach_km):
    """The deepest closed hollow within ``reach_km`` of the stamp: how far the
    ground there lies below the level its water spills at."""
    lat, lon = np.nan_to_num(frame.lat_deg), np.nan_to_num(frame.lon_deg)
    a, b = np.radians(lat), np.radians(lon)
    c0, c1 = np.radians(LAT), np.radians(LON)
    cosine = np.sin(a) * np.sin(c0) + np.cos(a) * np.cos(c0) * np.cos(b - c1)
    km = RADIUS * np.arccos(np.clip(cosine, -1.0, 1.0))
    edge = np.zeros_like(known)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    filled = priority_flood(z, known, edge & known)[0]
    near = known & (km < reach_km)
    assert near.any()
    return float((filled - z)[near].max())


def test_kept_on_holds_a_stamped_lakes_bowl_and_rim_on_a_tile():
    lat, lon = np.meshgrid(np.linspace(LAT - 0.3, LAT + 0.3, 61),
                           np.linspace(LON - 0.3, LON + 0.3, 61), indexing="ij")
    held = craters.kept_on([_lake_stamp()], lat, lon, RADIUS)
    a, b = np.radians(lat), np.radians(lon)
    cosine = (np.sin(a) * np.sin(np.radians(LAT))
              + np.cos(a) * np.cos(np.radians(LAT)) * np.cos(b - np.radians(LON)))
    km = RADIUS * np.arccos(np.clip(cosine, -1.0, 1.0))
    reach = 20.0 * LAKE_SHAPES["crater_lake"]
    assert held is not None and held.any()
    assert (km[held] <= reach + 1e-6).all() and held[km < reach - 1.0].all()
    # A dry landform, a lake dug in as a dome, a rim alone, a disabled one.
    for op in (_lake_stamp("volcano"), _lake_stamp(delta_m=-300.0),
               _lake_stamp(stamp_blend="max"), _lake_stamp(enabled=False)):
        assert craters.kept_on([op], lat, lon, RADIUS) is None
        assert not craters.keeps_lake(op)
    assert craters.keeps_lake(_lake_stamp("cenote")) and craters.keeps_lake(_lake_stamp("maar"))


def test_a_stamped_crater_lake_on_a_region_keeps_its_bowl_through_the_tile_rebuild(
        tmp_path, small_levels):  # noqa: F811
    """Painted on a region, the bowl is laid on the painting step's ground;
    after the world takes the fold and the region's tiles are built again,
    the bowl is as deep as it was laid (the tiles' erosion cut its rim by a
    seventh before it was held)."""
    world, rid = _built(tmp_path)
    steps = _steps(world, rid)
    folded = rsc.fold(str(world), rid, "standard", _lake_stamp())
    sf = steps[folded["summary"]["step"]]
    tiles = rg._step_tiles(str(world), rid, "standard", sf)
    fields, known = read_window(tiles, (0, sf.frame.h, 0, sf.frame.w), ["elevation"])
    laid = fields["elevation"].astype(float)
    preview = folded["preview"]
    row0, col0, span = rsc.finest_offset(steps, sf)
    r, c = (preview["row0"] - row0) // span, (preview["col0"] - col0) // span
    change = np.frombuffer(base64.b64decode(preview["delta_f32"]), "<f4").reshape(
        preview["rows"], preview["cols"])
    laid[r:r + preview["rows"], c:c + preview["cols"]] += change
    reach = 20.0 * LAKE_SHAPES["crater_lake"]
    as_laid = _closed_depth(laid, known, sf.frame, reach)
    assert as_laid > 100.0

    _apply_to_world(world, [folded["record"]])
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    fields, known_after = read_window(rg._step_tiles(str(world), rid, "standard", sf),
                                      (0, sf.frame.h, 0, sf.frame.w), ["elevation"])
    assert (known_after == known).all()
    kept = _closed_depth(fields["elevation"].astype(float), known, sf.frame, reach)
    assert kept >= 0.97 * as_laid, (kept, as_laid)


def _bowl_ground(depth_m=40.0, size=24):
    rows, cols = np.indices((size, size))
    r = np.hypot(rows - size / 2, cols - size / 2)
    z = 100.0 - depth_m * np.clip(1.0 - r / 3.5, 0.0, 1.0)
    land = np.ones(z.shape, dtype=bool)
    edge = np.zeros(z.shape, dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    filled = priority_flood(z, land, edge)[0]
    return z, land, filled, r <= 4.0


def test_a_kept_bowl_holds_its_lake_at_its_sill_however_small(monkeypatch):
    """A small shallow hollow of the tile's own ground is breached by the
    world's conditioning rule and holds no lake; the same hollow as a
    stamped lake's bowl is a basin, and overflowing, stands at its sill."""
    z, land, filled, bowl = _bowl_ground()
    shape = z.shape
    monkeypatch.setattr(ch, "open_water_mm", lambda *a, **k: np.zeros(int(a[4].sum())))
    window = SimpleNamespace(cell_km=1.0, factor=10, lat=np.zeros(shape), lon=np.zeros(shape))
    crop = SimpleNamespace(fields={"elevation": np.full((1, 1), 100.0)},
                           neighbourhood=lambda field, reducer: np.asarray(field),
                           cell_of=lambda lat, lon: (np.zeros(np.shape(lat), dtype=int),
                                                     np.zeros(np.shape(lat), dtype=int)))
    ground = {"precip_annual": np.full(shape, 1200.0), "aridity": np.full(shape, 1.2),
              "temp_annual": np.full(shape, 12.0)}

    def lakes(kept):
        return ch.hollow_lakes(z, land, filled, np.full(z.size, -1), np.full(shape, 2.0),
                               np.full(shape, 50.0), SimpleNamespace(), window, crop, ground,
                               weights=[0.25] * 4, samples={}, seconds_year=3.15e7, kept=kept)

    lake, _level, records = lakes(None)
    assert not lake.any() and not records
    lake, level, records = lakes(bowl)
    assert lake.any() and len(records) == 1
    sill = float(filled[lake].max())
    assert records[0]["regime"] == "open" and records[0]["level"] == sill
    assert np.allclose(level[lake], sill)
