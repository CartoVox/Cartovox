"""A landmass that reaches all the way round the world can be moved
(world/island_moves.py ``wraps``): the Sculptor and the world trace it as a
band between its north and south sides, closed along the pole where it
reaches one, and move it east or west by a roll of the sphere and north or
south by the same latitude everywhere, in both engines alike."""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from world import island_moves
from world import region_island_moves as rim
from world.override import apply_elevation_nudges
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _band_world(width=96, height=48, cap=False):
    """Sea everywhere but a ragged band round the world at 20-35 N (or, with
    ``cap``, a ragged cap over the south pole), with an islet beside it."""
    grid = Grid(width, height, 6371.0)
    lat = grid.lat2d * 180.0 / np.pi
    lon = grid.lon2d * 180.0 / np.pi
    z = np.full((height, width), -2500.0)
    wobble = 4.0 * np.sin(np.radians(3.0 * lon)) + 2.0 * np.cos(np.radians(7.0 * lon))
    if cap:
        land = lat < -55.0 + wobble
    else:
        land = (lat > 20.0 + wobble) & (lat < 35.0 + wobble)
    z = np.where(land, 300.0 + 40.0 * np.cos(np.radians(lon)), z)
    z[(np.abs(lat - 5.0) < 3.0) & (np.abs(lon - 40.0) < 4.0)] = 120.0
    return grid, z


def _browser_trace(grid, z, lat, lon):
    source = textwrap.dedent(f"""
        const engine = require({json.dumps((ROOT / 'web' / 'sculpt-engine.js').as_posix())});
        const preview = require({json.dumps((ROOT / 'web' / 'sculpt-preview.js').as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grid = engine.createGrid(data.w, data.h, data.radius);
          const trace = engine.traceLandmass(grid, Float64Array.from(data.z), data.lat, data.lon);
          process.stdout.write(JSON.stringify({{trace: {{error: trace.error || null,
            wraps: Boolean(trace.wraps)}}, record: preview.islandMoveRecord(trace)}}));
        }});
    """)
    payload = json.dumps({"w": grid.w, "h": grid.h, "radius": grid.radius_km,
                          "z": z.ravel().tolist(), "lat": lat, "lon": lon})
    done = subprocess.run([NODE, "-e", source], input=payload, capture_output=True, text=True,
                          timeout=60, check=True)
    return json.loads(done.stdout)


def _browser_apply(grid, z, operations):
    source = textwrap.dedent(f"""
        const engine = require({json.dumps((ROOT / 'web' / 'sculpt-engine.js').as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grid = engine.createGrid(data.w, data.h, data.radius);
          const result = engine.applyOperations(grid, Float64Array.from(data.z), data.operations);
          process.stdout.write(JSON.stringify(Array.from(result.field)));
        }});
    """)
    payload = json.dumps({"w": grid.w, "h": grid.h, "radius": grid.radius_km,
                          "z": z.ravel().tolist(), "operations": operations})
    done = subprocess.run([NODE, "-e", source], input=payload, capture_output=True, text=True,
                          timeout=120, check=True)
    return np.array(json.loads(done.stdout)).reshape(grid.h, grid.w)


def _record(trace, target):
    source = {"lat": rim._js_round(trace["centre"]["lat"]),
              "lon": rim._js_round(trace["centre"]["lon"])}
    return {"mode": island_moves.MODE, "id": "edit_wrapmove01", "polygon": trace["outline"],
            "source": source, "target": target(source), "rotation_deg": 0, "wraps": True}


@pytest.mark.parametrize("cap", [False, True])
def test_a_landmass_round_the_world_is_traced_as_a_band_in_both_engines(cap):
    grid, z = _band_world(cap=cap)
    lat, lon = (-70.0 if cap else 27.5), 100.0
    python = rim.trace_landmass(grid, z, lat, lon)
    assert python.get("wraps") and "error" not in python
    lons = [p["lon"] for p in python["outline"]]
    assert min(lons) == -180.0 and max(lons) == 180.0
    if cap:
        # Closed along the pole it covers.
        assert min(p["lat"] for p in python["outline"]) == -90.0
    corners = island_moves.validate(_record(python, dict))["corners"]
    from world.terrain_protection import polygon_mask
    inside = polygon_mask(grid, corners)
    land = z > 0.0
    band = np.zeros(land.size, dtype=bool)
    band[python["cells"]] = True
    band = band.reshape(land.shape)
    # Every cell of the band is inside its outline, and the islet is not.
    assert inside[band].all()
    assert not inside[land & ~band].any()
    if NODE:
        browser = _browser_trace(grid, z, lat, lon)
        assert browser["trace"]["wraps"]
        record = browser["record"]
        assert record["wraps"] is True and record["polygon"] == python["outline"]
        assert record["source"] == {"lat": rim._js_round(python["centre"]["lat"]),
                                    "lon": rim._js_round(python["centre"]["lon"])}


def test_moving_a_band_east_is_a_roll_of_its_ground():
    grid, z = _band_world()
    trace = rim.trace_landmass(grid, z, 27.5, 100.0)
    step = 360.0 / grid.w
    record = _record(trace, lambda s: {"lat": s["lat"], "lon": rim._js_round(s["lon"] + 12 * step)})
    moved = apply_elevation_nudges(grid, z.copy(), [record])
    band = np.zeros(z.size, dtype=bool)
    band[trace["cells"]] = True
    band = band.reshape(z.shape)
    # Its land stands twelve columns east, height for height.
    rolled = np.roll(np.where(band, z, -np.inf), 12, axis=1)
    on = np.isfinite(rolled)
    assert np.allclose(moved[on], rolled[on], atol=1e-6)


@pytest.mark.parametrize("shift", [(-12.0, 0.0), (8.0, 47.0), (0.0, -100.0)])
def test_a_band_moved_north_south_east_or_west_is_the_same_ground_in_both_engines(shift):
    grid, z = _band_world(180, 90)
    trace = rim.trace_landmass(grid, z, 27.5, 100.0)
    record = _record(trace, lambda s: {"lat": s["lat"] + shift[0],
                                       "lon": ((s["lon"] + shift[1] + 180.0) % 360.0) - 180.0})
    expected = apply_elevation_nudges(grid, z.copy(), [record])
    assert float(np.abs(expected - z).max()) > 1.0
    lat = grid.lat2d * 180.0 / np.pi
    if shift[0]:
        # The band now stands where it was taken north or south.
        land = expected > 0.0
        mean_lat = float(lat[land & (np.abs(lat) > 10)].mean())
        assert mean_lat == pytest.approx(27.5 + shift[0], abs=3.0)
    if NODE:
        actual = _browser_apply(grid, z, [record])
        assert float(np.abs(expected - actual).max()) < 1e-6


def test_a_band_is_not_turned():
    grid, z = _band_world()
    trace = rim.trace_landmass(grid, z, 27.5, 100.0)
    record = dict(_record(trace, dict), rotation_deg=20.0)
    with pytest.raises(ValueError, match="cannot be turned"):
        island_moves.validate(record)


def test_places_on_a_band_follow_its_shift():
    grid, z = _band_world()
    trace = rim.trace_landmass(grid, z, 27.5, 100.0)
    record = _record(trace, lambda s: {"lat": s["lat"] - 10.0, "lon": s["lon"]})
    carry = island_moves.carrier([], island_moves.moves([record]))
    lat, lon, made = carry(28.0, 150.0)
    assert made == [True] and (lat, lon) == pytest.approx((18.0, 150.0))
    # Off the band, a place stays.
    assert carry(5.0, 40.0)[2] == [False]


@pytest.mark.skipif(not NODE, reason="node runs the Sculptor's engine")
def test_the_sculptor_carries_points_by_a_turn_or_a_shift():
    """``moveOf`` gives a rotation for an island and a shift for a band, and
    ``movePoint`` reads either (a rotation is an array, which has a
    ``shift`` method of its own)."""
    source = textwrap.dedent(f"""
        const engine = require({json.dumps((ROOT / 'web' / 'sculpt-engine.js').as_posix())});
        const record = {{source: {{lat: 10, lon: 20}}, target: {{lat: 12, lon: 30}},
                         rotation_deg: 0}};
        const turned = engine.movePoint(engine.moveOf(record), 10, 20);
        const band = {{...record, wraps: true}};
        const shifted = engine.movePoint(engine.moveOf(band), 10, 175);
        const back = engine.movePoint(engine.moveOf(band), 12, -175, true);
        process.stdout.write(JSON.stringify({{turned, shifted, back}}));
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60,
                          check=True)
    out = json.loads(done.stdout)
    assert out["turned"]["lat"] == pytest.approx(12.0)
    assert out["turned"]["lon"] == pytest.approx(30.0)
    assert out["shifted"] == pytest.approx({"lat": 12.0, "lon": -175.0})
    assert out["back"] == pytest.approx({"lat": 10.0, "lon": 175.0})


def _open_world(width=96, height=48):
    """A long landmass that every column holds some of but that does not
    close round the world: a strip climbing from 5 N at the date line to
    40 N back at it, its ends apart, with an islet beside it."""
    grid = Grid(width, height, 6371.0)
    lat = grid.lat2d * 180.0 / np.pi
    lon = grid.lon2d * 180.0 / np.pi
    middle = 5.0 + 35.0 * (lon + 180.0) / 360.0
    land = np.abs(lat - middle) < 5.0
    z = np.where(land, 250.0 + 30.0 * np.sin(np.radians(2.0 * lon)), -2500.0)
    z[(np.abs(lat + 30.0) < 4.0) & (np.abs(lon - 40.0) < 5.0)] = 120.0
    return grid, z


def test_a_landmass_across_every_column_that_does_not_close_is_an_island_in_both_engines():
    """It held every column, so it read as round the world; it is no band,
    and was refused as one piece. It is laid out flat as its cells join and
    outlined as any island: moved and turned as one."""
    grid, z = _open_world()
    python = rim.trace_landmass(grid, z, 22.5, 0.0)
    assert "error" not in python and not python.get("wraps")
    record = {"mode": island_moves.MODE, "id": "edit_openmove01", "polygon": python["outline"],
              "source": {"lat": rim._js_round(python["centre"]["lat"]),
                         "lon": rim._js_round(python["centre"]["lon"])},
              "rotation_deg": 0}
    record["target"] = {"lat": record["source"]["lat"] - 6.0,
                        "lon": rim._js_round(record["source"]["lon"] + 20.0)}
    corners = island_moves.validate(record)["corners"]
    assert len(python["outline"]) <= island_moves.MAX_CORNERS
    from world.terrain_protection import polygon_mask
    inside = polygon_mask(grid, corners)
    land = z > 0.0
    strip = np.zeros(land.size, dtype=bool)
    strip[python["cells"]] = True
    strip = strip.reshape(land.shape)
    assert inside[strip].all()
    assert not inside[land & ~strip].any()
    moved = apply_elevation_nudges(grid, z.copy(), [record])
    assert float(np.abs(moved - z).max()) > 1.0
    if NODE:
        browser = _browser_trace(grid, z, 22.5, 0.0)
        assert browser["trace"]["error"] is None and not browser["trace"]["wraps"]
        assert browser["record"]["polygon"] == python["outline"]
        actual = _browser_apply(grid, z, [record])
        assert float(np.abs(moved - actual).max()) < 1e-6


def test_a_landmass_that_closes_round_the_world_is_still_a_band():
    """Laid out flat, a ring's cells meet themselves a world apart: it is
    not an open strip (and is traced as a band)."""
    grid, z = _band_world()
    inside = np.zeros(z.size, dtype=bool)
    inside[rim.trace_landmass(grid, z, 27.5, 100.0)["cells"]] = True
    assert rim._open_strip(island_moves._grow(inside.reshape(z.shape))) is None


def test_four_turn_spiral_moves_with_its_far_tips_in_both_engines():
    from world.terrain_protection import polygon_mask
    grid = Grid(144, 96, 6371.0)
    land = np.zeros((grid.h, grid.w), dtype=bool)
    for step in range(4 * grid.w):
        row = 12 + step * 16 // grid.w
        land[row:row + 3, step % grid.w] = True
    z = np.where(land, 270.0, -3100.0)
    picked = (float(grid.lat_deg[13]), float(grid.lon_deg[0]))
    trace = rim.trace_landmass(grid, z, *picked)
    assert 'error' not in trace and not trace.get('wraps')
    op = {'mode': island_moves.MODE, 'id': 'spiral', 'source': trace['centre'],
          'target': {**trace['centre'], 'lon': trace['centre']['lon'] + 9},
          'polygon': trace['outline']}
    corners = island_moves.validate(op)['corners']
    assert np.ptp([x for _, x in corners]) > 3 * 360
    region = polygon_mask(grid, corners)
    assert region[land].all() and not region[3, 4]
    for row, col in ((13, 0), (75, 143)):
        assert island_moves.inside(corners, grid.lat_deg[row], grid.lon_deg[col])
    if NODE:
        preview = _browser_trace(grid, z, *picked)
        assert preview['record']['polygon'] == trace['outline']
        actual = _browser_apply(grid, z, [op])
        moved = apply_elevation_nudges(grid, z.copy(), [op])
        assert np.max(np.abs(moved - actual)) < 1e-6
