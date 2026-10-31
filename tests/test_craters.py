"""Craters an author places (world/craters.py): their shapes, the bowl that
closes, the summit a caldera snaps to, a kept lake's ground, and an impact
crater laid on a region map with its rim and central peak."""

import json

import numpy as np
import pytest

from tests.test_region_maps import _room, _world, small_levels  # noqa: F401
from world import craters
from world import region_generation as rg
from world import region_maps as rm
from world import region_sculpt as rsc
from world.override import apply_elevation_nudges
from world.sculpt_stroke import validate_stroke
from world.sphere import Grid


def _crater(kind, lat=0.0, lon=0.0, rim_km=500.0, **extra):
    return {"mode": "stroke", "tool": "crater", "crater_kind": kind,
            "radius_km": rim_km * craters.REACH, "path": [{"lat": lat, "lon": lon}], **extra}


def _profile_along_equator(grid, field, lon0=0.0):
    row = grid.h // 2
    return grid.lon_deg - lon0, field[row]


def _volcano(grid, lat=0.0, lon=0.0, height=3000.0, width_km=700.0, base=300.0):
    a, b = np.radians(lat), np.radians(lon)
    centre = np.array([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)])
    d = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, centre), -1, 1)) * grid.radius_km
    return base + (height - base) * np.exp(-0.5 * (d / width_km) ** 2), d


def _flooded(z, start, level):
    """The cells water at ``level`` reaches from ``start`` (8 neighbours)."""
    seen = np.zeros(z.shape, dtype=bool)
    stack = [start]
    while stack:
        row, col = stack.pop()
        if seen[row, col] or z[row, col] > level:
            continue
        seen[row, col] = True
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                r, c = row + dr, (col + dc) % z.shape[1]
                if 0 <= r < z.shape[0] and not seen[r, c]:
                    stack.append((r, c))
    return seen


def test_an_impact_crater_has_a_raised_rim_a_flat_floor_and_a_central_peak():
    grid = Grid(360, 180, 6371.0)
    flat = np.full((grid.h, grid.w), 400.0)
    out = apply_elevation_nudges(grid, flat, [_crater("impact", lat=-0.5, lon=0.5,
                                                      rim_km=600.0)])
    lon, z = _profile_along_equator(grid, out, lon0=0.5)
    km = np.radians(np.abs(lon)) * grid.radius_km
    centre = z[np.argmin(km)]
    floor = z[(km > 120) & (km < 250)].mean()
    rim = z[(km > 520) & (km < 680)].max()
    assert rim > 400.0 + 500.0, "the rim stands well above the plain"
    assert floor < 400.0 - 1500.0, "the floor is far below the plain"
    assert centre > floor + 800.0, "a large crater raises a central peak"
    assert centre < rim
    assert np.allclose(z[km > 600.0 * craters.REACH + 120.0], 400.0)


def test_a_small_impact_crater_is_a_simple_bowl_without_a_peak():
    z = craters._profile("impact", 2.0, np.linspace(0.0, 1.0, 11))
    assert np.all(np.diff(z) > 0.0), "a simple bowl deepens to its centre"
    assert z[0] == pytest.approx(0.036 * 2000.0 - 0.2 * 2000.0)


def test_a_caldera_floor_is_a_share_of_the_summit_below_it_and_the_bowl_closes():
    grid = Grid(360, 180, 6371.0)
    ground, _d = _volcano(grid)
    out = apply_elevation_nudges(grid, ground, [_crater("caldera", rim_km=350.0,
                                                        depth_share=0.4)])
    summit = ground.max()
    floor = out[grid.h // 2, grid.w // 2]
    assert floor == pytest.approx(summit - 0.4 * summit, abs=60.0)
    # Closed: every way out of the floor crosses ground above it.
    assert _flooded(out, (grid.h // 2, grid.w // 2), floor + 50.0).sum() < 200, \
        "the floor is a closed hollow, not open to the plain"


def test_a_caldera_wider_than_its_mountain_gets_a_rim_round_it():
    grid = Grid(360, 180, 6371.0)
    ground, distance = _volcano(grid, width_km=150.0, base=100.0)
    out = apply_elevation_nudges(grid, ground, [_crater("caldera", rim_km=400.0)])
    floor = out[grid.h // 2, grid.w // 2]
    ring = (distance > 380.0) & (distance < 420.0)
    assert out[ring].min() > floor + 15.0


def test_a_maar_is_shallow_and_a_drowned_crater_stays_at_sea():
    grid = Grid(360, 180, 6371.0)
    flat = np.full((grid.h, grid.w), 200.0)
    maar = apply_elevation_nudges(grid, flat, [_crater("maar", rim_km=300.0)])
    assert maar.min() >= 200.0 - 250.0 - 1e-6 and maar.max() <= 200.0 + 60.0 + 1e-6
    sea = np.full((grid.h, grid.w), -3000.0)
    drowned = apply_elevation_nudges(grid, sea, [_crater("impact", rim_km=400.0)])
    assert drowned.max() < 0.0 and drowned.min() < -4000.0


def test_a_crater_is_one_centre_and_its_kinds_are_checked():
    with pytest.raises(ValueError):
        validate_stroke(_crater("volcano"))
    with pytest.raises(ValueError):
        validate_stroke({**_crater("impact"), "path": [{"lat": 0, "lon": 0}, {"lat": 1, "lon": 1}]})
    params = validate_stroke(_crater("caldera", depth_share=5))
    assert params["depth_share"] == craters.MAX_DEPTH_SHARE and params["affect"] == "all"


def test_a_kept_crater_lake_holds_its_bowl_as_placed():
    grid = Grid(360, 180, 6371.0)
    ground, _d = _volcano(grid)
    keep = _crater("caldera", rim_km=350.0, keep_lake=True)
    placed = apply_elevation_nudges(grid, ground, [keep])
    held = craters.hold_kept(grid, [keep, _crater("impact", lat=40.0)], placed)
    assert held.mask[grid.h // 2, grid.w // 2]
    assert held.mask.sum() == craters.kept_ground(grid, [keep]).sum()
    worn = placed - 100.0
    held.restore(worn)
    assert np.array_equal(worn[held.mask], placed[held.mask])
    assert craters.hold_kept(grid, [_crater("impact")], placed) is None


def test_an_impact_crater_on_a_region_map_shows_its_rim_and_central_peak(
        tmp_path, small_levels):  # noqa: F811
    world = _world(tmp_path)
    from tests.test_region_maps import EXTENT
    made = rm.create_region(str(world), EXTENT, "Crater Fells", room=_room())
    rid = made["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    steps = rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")["steps"]
    k = rsc.paint_step(steps)
    sf = steps[k]
    before, known = rsc.stored_ground(str(world), rid, "standard", sf, (0, sf.frame.h, 0, sf.frame.w))
    rim_km = 18.0
    raw = {"tool": "crater", "crater_kind": "impact", "radius_km": rim_km * craters.REACH,
           "path": [{"lat": 2.04, "lon": 178.98}]}
    folded = rsc.fold(str(world), rid, "standard", raw)
    record = folded["record"]
    assert record["mode"] == "fold" and record["tool"] == "crater"
    import base64
    preview = folded["preview"]
    change = np.frombuffer(base64.b64decode(preview["delta_f32"]), "<f4").astype(float)
    assert change.max() > 100.0 and change.min() < -500.0
    # Laid on the region's own ground: a rim, a floor and a central peak.
    lat, lon = rsc._cell_centres(sf.frame, slice(0, sf.frame.h), slice(0, sf.frame.w))
    from world.continent_sculpt import edit_params, lay_record
    params = edit_params(record, 6100.0)
    after, _ = lay_record(params, before, np.nan_to_num(lat), np.nan_to_num(lon), sf.frame.cell_km,
                          reached=known)
    a, b = np.radians(2.04), np.radians(178.98)
    centre = np.array([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)])
    la, lo = np.radians(np.nan_to_num(lat)), np.radians(np.nan_to_num(lon))
    xyz = np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], axis=-1)
    r = np.arccos(np.clip(xyz @ centre, -1, 1)) * 6100.0 / rim_km
    peak = after[r < 0.08].mean()
    floor = after[(r > 0.3) & (r < 0.45)].mean()
    rim = after[(r > 0.92) & (r < 1.08)].mean()
    assert rim > floor + 1000.0 and peak > floor + 400.0 and rim > peak
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [record]}))


@pytest.mark.parametrize("text,kind,keep", [
    ("a crater lake", "caldera", True),
    ("an old volcanic caldera", "caldera", False),
    ("an impact crater", "impact", False),
    ("a maar", "maar", False),
])
def test_a_described_region_places_the_crater_its_words_name(text, kind, keep):
    from world.region_briefs import read_region, terrain_operations
    region = {"id": "r1", "shape": "circle", "lat": 10.0, "lon": 20.0, "radius_km": 300.0,
              "text": text}
    [operation] = terrain_operations([region])
    assert operation["tool"] == "crater" and operation["crater_kind"] == kind
    assert operation["keep_lake"] is keep
    assert operation["radius_km"] == pytest.approx(300.0 * craters.REACH)
    validate_stroke(operation)
    assert not read_region(region)["unread"] or text == "an old volcanic caldera"


def _crater_section(gravity_ms2, diameter_km=6.0):
    """Heights along a radius of an impact crater ``diameter_km`` across,
    laid on flat ground at 500 m on a planet of ``gravity_ms2``, through the
    record's own parameters (as a continent or region map lays it)."""
    from world.continent_sculpt import stroke_params
    rim_km = diameter_km / 2.0
    params = stroke_params(_crater("impact", rim_km=rim_km), 6371.0, gravity_ms2)
    distance = np.linspace(0.0, rim_km * craters.REACH, 241)
    return distance / rim_km, craters.crater_heights(params, np.full(distance.shape, 500.0),
                                                     distance, 0.01)


def test_the_simple_to_complex_transition_follows_the_planets_gravity():
    assert craters.transition_km(None) == craters.SIMPLE_COMPLEX_KM
    assert craters.transition_km(craters.EARTH_GRAVITY_MS2) == craters.SIMPLE_COMPLEX_KM
    # Melosh: on Mars, at 0.38 of Earth's gravity, the transition is near 10 km.
    assert craters.transition_km(3.71) == pytest.approx(10.57, abs=0.01)
    assert craters.transition_km(2.0 * craters.EARTH_GRAVITY_MS2) == pytest.approx(2.0)
    r, light = _crater_section(3.7)
    inside = light[r <= 1.0]
    # A light world: a 6 km crater is still a simple bowl, deepest at its centre.
    assert np.all(np.diff(inside) >= -1e-9) and inside[0] == inside.min()
    r, heavy = _crater_section(20.0)
    floor = heavy[(r > 0.3) & (r < 0.45)]
    # A heavy world: the same crater is complex, a central peak on a flat floor.
    assert heavy[0] > floor.mean() + 100.0
    assert floor.max() - floor.min() < 1.0


def test_a_world_reads_its_own_gravity(tmp_path):
    from world.config import CONFIG
    assert craters.world_gravity_ms2(str(tmp_path)) == CONFIG.gravity
    (tmp_path / "world_config.json").write_text(json.dumps({"gravity": 3.7}))
    assert craters.world_gravity_ms2(str(tmp_path)) == 3.7


def test_a_continent_caldera_takes_the_depth_the_author_set():
    from world.continent_sculpt import stroke_params
    grid = Grid(360, 180, 6371.0)
    ground, distance = _volcano(grid)
    depths = []
    for share in (0.3, 0.6):
        params = stroke_params(_crater("caldera", rim_km=350.0, depth_share=share), 6371.0)
        out = craters.crater_heights(params, ground.ravel(), distance.ravel(), 111.0)
        depths.append(ground.max() - out[int(np.argmax(ground))])
    assert depths[1] == pytest.approx(2.0 * depths[0], rel=0.02)
