"""The world's tepuis, tower karst, mesa country, inselbergs and badlands
take their shapes in a continent or region map's ground
(world/landform_relief.py)."""

import numpy as np
import pytest

from tests.test_region_maps import EXTENT, _room, _world, small_levels  # noqa: F401
from world import landform_relief as lr
from world import region_generation as rg
from world import region_maps as rm
from world.region_steps import read_window
from world.regional_refinement_hydrology import priority_flood

RADIUS = 6371.0
LAT, LON = 10.0, 20.0


def _grid(cell_km=0.1, n=241):
    """A fine square of cells round the site, with a plain falling east at
    3 m a km, and each cell's km east and north of the site."""
    k = np.arange(n) - n // 2
    lat = LAT - k[:, None] * cell_km / RADIUS * 180.0 / np.pi + 0.0 * k[None, :]
    lon = LON + k[None, :] * cell_km / (RADIUS * np.cos(np.radians(LAT))) * 180.0 / np.pi \
        + 0.0 * k[:, None]
    x = k[None, :] * cell_km + 0.0 * k[:, None]
    y = -k[:, None] * cell_km + 0.0 * k[None, :]
    z = 800.0 - 3.0 * x
    return lat, lon, x, y, z


def _site(kind, **extra):
    return {"kind": kind, "lat": LAT, "lon": LON, "elevation_m": 800.0, "relief_m": 600.0,
            **extra}


def _relief(kind, cell_km=0.1, **extra):
    lat, lon, x, y, z = _grid(cell_km)
    change = lr.relief([_site(kind, **extra)], lat, lon, z, cell_km, RADIUS,
                       land=np.ones(z.shape, dtype=bool))
    assert change is not None
    return change, x, y, z


def _deepest_hollow(z):
    land = np.ones(z.shape, dtype=bool)
    edge = np.zeros(z.shape, dtype=bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    return float((priority_flood(z, land, edge)[0] - z).max())


def _peaks(field, floor):
    inner = field[1:-1, 1:-1]
    peak = inner > floor
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                peak &= inner >= field[1 + dr:field.shape[0] - 1 + dr,
                                       1 + dc:field.shape[1] - 1 + dc]
    return int(peak.sum())


def test_a_tepui_is_a_flat_top_over_sheer_walls():
    change, x, y, z = _relief("tepui")
    ground = z + change
    r = np.hypot(x, y)
    top = 800.0 + lr.TEPUI_TOP_SHARE * 600.0
    inside = r < 0.6 * lr.TEPUI_RADIUS_KM
    # Flat but for its knobs, at the top's level, over a falling plain.
    assert abs(float(np.median(ground[inside])) - top) < 5.0
    assert float(np.ptp(ground[inside])) < 4.0 * lr.TEPUI_ROUGH_M
    # The walls: most of the rise is lost within a kilometre of the rim.
    outside = (r > lr.TEPUI_RADIUS_KM * 1.3) & (r < lr.TEPUI_RADIUS_KM * 1.5)
    assert float(np.median(ground[outside] - z[outside])) < 0.3 * float(
        np.median(ground[inside] - z[inside]))
    assert change[r > lr.REACH_KM["tepui"]].max() == 0.0
    assert _deepest_hollow(ground) < 2.0 * lr.TEPUI_ROUGH_M


def test_tower_karst_is_a_field_of_steep_narrow_towers():
    change, x, y, z = _relief("karst_towers")
    assert change.min() >= 0.0 and change.max() <= lr.TOWER_HEIGHT_M[1] + 1e-6
    assert _peaks(change, 50.0) >= 40
    # Narrow: towers stand on a small share of the field.
    field = np.hypot(x, y) < 0.5 * lr.REACH_KM["karst_towers"]
    assert 0.1 < float((change[field] > 20.0).mean()) < 0.5
    assert _deepest_hollow(z + change) < 28.0


def test_mesa_country_is_tables_at_a_shared_cap():
    change, x, y, z = _relief("mesa_country")
    assert change.min() >= 0.0
    cap = 800.0 + lr.MESA_CAP_SHARE * 600.0
    tops = (change > 50.0)
    import cv2
    count = cv2.connectedComponents(tops.astype(np.uint8), connectivity=8)[0] - 1
    assert count >= 6
    ground = (z + change)[change > 0.9 * change.max()]
    assert abs(float(np.median(ground)) - cap) < 0.15 * 600.0


def test_an_inselberg_is_one_smooth_dome():
    change, x, y, z = _relief("inselberg")
    assert change.min() >= 0.0
    assert _peaks(change, 1.0) == 1
    assert change.max() == pytest.approx(lr.DOME_SHARE * 600.0, rel=0.05)
    assert _deepest_hollow(z + change) < 1.0


def test_badlands_are_fine_shallow_rills():
    change, x, y, z = _relief("badlands")
    assert change.max() <= 0.0 and change.min() >= -lr.RILL_MAX_M - 1e-6
    row = change[change.shape[0] // 2, 60:180]
    # A rill every grain or so along a line across them.
    assert _peaks(-change, 2.0) >= 50 and np.count_nonzero(np.diff(np.sign(np.diff(row)))) >= 8


def test_a_landform_is_laid_only_where_the_cells_see_it_and_is_measured_finer():
    assert lr.laid("tepui", 1.0) and not lr.laid("tepui", 25.0)
    assert lr.laid("karst_towers", 0.2) and not lr.laid("karst_towers", 6.0)
    assert lr.subsamples("karst_towers", 0.1) == 1 and lr.subsamples("karst_towers", 2.0) > 1
    # A coarse cell takes the towers' mean over it, not a sample of one.
    coarse, *_ = _relief("karst_towers", cell_km=2.0)
    fine, *_ = _relief("karst_towers")
    assert 0.0 < coarse.max() < 0.6 * fine.max()


def test_the_same_site_is_the_same_ground_and_sites_are_read_from_the_world():
    a, *_ = _relief("karst_towers")
    b, *_ = _relief("karst_towers")
    assert np.array_equal(a, b)
    other, *_ = _relief("karst_towers", lat=LAT + 0.0001)
    assert not np.array_equal(a, other)
    found = lr.sites_of({"sites": [
        {"kind": "tepui", "lat": 1.0, "lon": 2.0, "elevation_m": 900, "relief_m": 600},
        {"kind": "tepui", "lat": 3.0, "lon": 4.0, "elevation_m": 900, "authored": True},
        {"kind": "canyon", "lat": 5.0, "lon": 6.0, "elevation_m": 900},
        {"kind": "karst_towers", "lat": "x", "lon": 6.0}]})
    assert [(s["kind"], s["lat"]) for s in found] == [("tepui", 1.0)]


def _finest(world, rid):
    plan = rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")
    sf = plan["steps"][-1]
    fields, known = read_window(rg._step_tiles(str(world), rid, "standard", sf),
                                (0, sf.frame.h, 0, sf.frame.w), ["elevation"])
    lat, lon = np.nan_to_num(sf.frame.lat_deg), np.nan_to_num(sf.frame.lon_deg)
    a, b = np.radians(lat), np.radians(lon)
    c0, c1 = np.radians(EXTENT["lat"]), np.radians(EXTENT["lon"])
    cosine = np.sin(a) * np.sin(c0) + np.cos(a) * np.cos(c0) * np.cos(b - c1)
    km = 6100.0 * np.arccos(np.clip(cosine, -1.0, 1.0))
    return fields["elevation"].astype(float), known, km


def test_a_region_lays_a_tepui_where_the_world_found_one(tmp_path, small_levels,
                                                       monkeypatch):  # noqa: F811
    """With no site the region is as before; with a tepui found at its
    middle its finest step holds a flat table there, and its ground well
    away from the site moves only by the few metres the world cell's mean
    takes back."""
    plain = _world(tmp_path / "plain")
    made = rm.create_region(str(plain), EXTENT, room=_room())
    rg.generate(str(plain), made["id"], "standard", workers=1, room=_room())
    z0, known, km = _finest(plain, made["id"])
    near = known & (km < 2.0)
    site = {"kind": "tepui", "lat": EXTENT["lat"], "lon": EXTENT["lon"],
            "elevation_m": float(np.median(z0[near])), "relief_m": 600.0}
    monkeypatch.setattr(lr, "world_sites", lambda world_dir: [dict(site)])
    shaped = _world(tmp_path / "shaped")
    made = rm.create_region(str(shaped), EXTENT, room=_room())
    rg.generate(str(shaped), made["id"], "standard", workers=1, room=_room())
    z1, known1, _km = _finest(shaped, made["id"])
    assert (known1 == known).all()
    top = site["elevation_m"] + lr.TEPUI_TOP_SHARE * 600.0
    table = known & (km < 0.5 * lr.TEPUI_RADIUS_KM)
    assert abs(float(np.median(z1[table])) - top) < 60.0
    assert float(np.percentile(z1[table], 90) - np.percentile(z1[table], 10)) < 80.0
    assert float(np.median(z1[table] - z0[table])) > 150.0
    far = known & (km > 3.0 * lr.REACH_KM["tepui"])
    assert float(np.median(np.abs(z1[far] - z0[far]))) < 30.0
