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
        {"kind": "canyon", "lat": 5.0, "lon": 6.0, "elevation_m": 900, "length_km": 53},
        {"kind": "salt_flat", "lat": 7.0, "lon": 6.0, "elevation_m": 900},
        {"kind": "karst_towers", "lat": "x", "lon": 6.0}]})
    assert [(s["kind"], s["lat"]) for s in found] == [("tepui", 1.0), ("canyon", 5.0)]
    assert found[1]["length_km"] == 53.0
    # A canyon has no shape of its own: it is laid along the carried rivers.
    lat, lon, _x, _y, z = _grid()
    assert lr.relief([found[1]], lat, lon, z, 0.1, RADIUS, land=np.ones(z.shape, bool)) is None


# -- canyons: a gorge along a carried river's valley -------------------------

def _valley_ground(rows=61, cols=160, factor=8, gorge=None, bend=False):
    """A plateau about 900 m high cut by one carried river's valley, its floor
    falling 0.8 m a cell from 600 m, eastward along the middle row (a bend
    in it when asked), with ``gorge`` weights along its points."""
    from world.continent_terrain import course_valleys
    mid = rows // 2
    cs = np.arange(cols)
    ys = mid + 0.5 + (8.0 * np.sin(cs / 25.0) if bend else 0.0 * cs)
    points = list(zip(np.floor(ys).astype(float) + 0.5, cs + 0.5))
    heights = 600.0 - 0.8 * cs
    # A plateau tilted gently east, so it holds no hollow of its own.
    z = 900.0 - 0.3 * cs[None, :] + 0.0 * np.arange(rows)[:, None]
    valleys = [(points, 0, 1, False)]
    weights = None if gorge is None else [gorge(cs)]
    out, floors = course_valleys(z, valleys, factor, 0.5, profiles=[heights], gorge=weights)
    return out, floors, points, heights


def _reach_weights(cs):
    """A canyon's reach in the middle of the course, easing in and out."""
    from world.landform_relief import _smoothstep
    d = np.abs(cs - 80.0)
    return 1.0 - _smoothstep(30.0, 50.0, d)


def _d8_next(z, r, c):
    best, to = 0.0, None
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if (dr or dc) and 0 <= r + dr < z.shape[0] and 0 <= c + dc < z.shape[1]:
                drop = (z[r, c] - z[r + dr, c + dc]) / np.hypot(dr, dc)
                if drop > best:
                    best, to = drop, (r + dr, c + dc)
    return to


@pytest.mark.parametrize("bend", [False, True])
def test_a_canyon_is_a_gorge_whose_bed_only_falls_and_leaves_no_hollow(bend):
    valley, _f, points, heights = _valley_ground(bend=bend)
    gorge, floors, _p, _h = _valley_ground(gorge=_reach_weights, bend=bend)
    rows = np.array([int(y) for y, _x in points])
    cols = np.array([int(x) for _y, x in points])
    # The bed is the valley's: the course's cells keep their falling floor.
    assert np.allclose(gorge[rows, cols], valley[rows, cols])
    assert np.all(np.diff(gorge[rows, cols]) <= 1e-9)
    # No hollow the valley did not have, at the reach's ends or anywhere.
    edge = np.zeros(gorge.shape, dtype=bool)
    edge[:, -1] = True
    land = np.ones(gorge.shape, dtype=bool)
    for ground in (valley, gorge):
        filled = priority_flood(ground, land, edge)[0]
        assert float((filled - ground).max()) < 1e-6
    # The water runs down the course: in the gorge each course cell drains
    # to the course, never onto the floor beside it; where the valley holds
    # its flat bed, as it did.
    on_course = set(zip(rows.tolist(), cols.tolist()))
    weights = _reach_weights(np.arange(len(points)))
    for k in range(len(points) - 1):
        if weights[k] >= 0.9:
            assert _d8_next(gorge, rows[k], cols[k]) in on_course
        elif weights[k] == 0.0:
            assert _d8_next(gorge, rows[k], cols[k]) == _d8_next(valley, rows[k], cols[k])
    # Away from the reach the valley is as it was.
    assert np.array_equal(gorge[:, :25], valley[:, :25])
    assert np.array_equal(gorge[:, 140:], valley[:, 140:])
    assert floors[:, 70:90].sum() > _f[:, 70:90].sum()


def test_a_canyons_gorge_has_a_wide_floor_sheer_walls_and_a_bench():
    valley, _f, _p, heights = _valley_ground()
    gorge, _floors, _p, _h = _valley_ground(gorge=_reach_weights)
    from world.continent_terrain import valley_bed_cells
    from world.landform_relief import gorge_cells
    floor, slot, bench, rim = gorge_cells(valley_bed_cells(8), 4.0)
    mid, c = gorge.shape[0] // 2, 80
    across = gorge[mid:, c] - heights[c]
    d = np.arange(across.size)
    # A floor wider than the valley's bed, within a metre or two of the bed.
    assert floor > valley_bed_cells(8)
    assert np.all(across[d < floor] < 2.0)
    assert float(valley[mid + 1, c] - heights[c]) < 2.0 < float(valley[mid + 2, c] - heights[c])
    # A bench at half the walls' height between two sheer walls, each
    # rising within a cell; the valley's sides rose over three.
    walls = 900.0 - 0.3 * c - heights[c]
    benched = across[(d >= slot) & (d <= bench)]
    assert benched.size and np.all(np.abs(benched - 0.5 * walls) < 0.1 * walls)
    steps = np.diff(across)
    assert int((steps > 0.4 * walls).sum()) == 2
    assert float(np.sort(steps)[-3]) < 0.1 * walls
    sides = np.diff(valley[mid:, c] - heights[c])
    assert int((sides > 0.1 * walls).sum()) >= 3
    assert abs(float(across[int(rim) + 1]) - walls) < 10.0
    # It takes out about what the valley did: the means put back move the
    # ground round it by little.
    assert abs(float(np.sum(across[:8])) - float(np.sum(valley[mid:mid + 8, c] - heights[c]))) \
        < 0.15 * walls * 8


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


def test_a_landform_on_a_ring_world_is_measured_on_its_sheet():
    """A ring world's latitude and longitude chart a 40,000 x 2,000 km sheet;
    its saved radius is only a proxy. Measured on the sphere, a round dome
    came out about 16 times wider east-west than north-south."""
    import numpy as np
    from world import landform_relief
    from world.planar_grid import Sheet, measuring

    site = {"lat": 10.0, "lon": 20.0}
    lat = np.array([10.0, 10.0, 10.0 + 0.09])
    lon = np.array([20.0, 20.0 + 0.0045, 20.0])
    sheet = Sheet(40000.0, 2000.0, wraps=True)
    with measuring(sheet):
        east, north, near = landform_relief._local_km(site, lat, lon, 637.7)
    # 0.0045 degrees of 40,000 km is 0.5 km east; 0.09 degrees of 2,000 km
    # is 1 km north: the sheet's own kilometres, the same in both directions.
    assert np.allclose(east, [0.0, 0.5, 0.0])
    assert np.allclose(north, [0.0, 0.0, 1.0])
    assert near.all()
    # A spherical world is measured exactly as before.
    e_sphere, n_sphere, _ = landform_relief._local_km(site, lat, lon, 6371.0)
    assert abs(e_sphere[1] - 6371.0 * np.radians(0.0045) * np.cos(np.radians(10.0))) < 1e-3
