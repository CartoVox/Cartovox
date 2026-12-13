"""Explore in 3D on a ringworld (web/flythrough-ring.js, world/flythrough.py
``flat_payload``, the ring's day-and-night animation): a cell bent onto the
cylinder comes back as the same cell, the floor's chunks cover the ring
exactly once, the Arch rises from the horizon to overhead half a turn away,
the browser's light matches world/ringworld.py, and the packed floor closes
round its seam."""
import json
import math
import os

import numpy as np
import pytest
from PIL import Image

from node_helpers import WEB, run_commonjs
from world import animation_exports as animations
from world import flythrough, ringworld
from world.config import PlanetConfig

RING = WEB / "flythrough-ring.js"

#: A ring 12,000 km round and 2,000 km wide, with four shadow screens.
HEADER = r'''
  const header = {extent_m: [12000000, 2000000], width: 73, height: 13,
    ring: {radius_m: 12000000 / (2 * Math.PI), rim_height_m: 1500, light: 'central',
           daylight: 0.6, screens: 4, direction: 1, cycle_hours: 24}};
  const ring = api.ringOf(header);
'''


def _ring_world(root, **raw):
    """A tiny saved ringworld: its settings, heights and relief map."""
    os.makedirs(root / "maps")
    with open(root / "world_config.json", "w", encoding="utf-8") as handle:
        json.dump(ringworld.settings({"ring_screens": 4, "ring_daylight": 0.6, **raw}), handle)
    with open(root / "world.json", "w", encoding="utf-8") as handle:
        json.dump({"name": "Hoop"}, handle)
    rows, cols = 12, 72
    yy, xx = np.mgrid[0:rows, 0:cols]
    elevation = (np.sin(xx / 5.0) * 800 + yy * 20 + 100).astype(np.float32)
    np.savez(root / "world_data.npz", elevation=elevation, land=elevation > 0,
             lake=np.zeros((rows, cols), bool), flat_inside=np.ones((rows, cols), bool))
    Image.new("RGB", (cols * 4, rows * 4), (90, 140, 80)).save(root / "maps" / "relief.png")
    return root


def _header(body):
    length = int.from_bytes(body[4:8], "little")
    return json.loads(body[8:8 + length]), 8 + length


def test_a_cell_bent_onto_the_ring_comes_back_as_the_same_cell():
    result = run_commonjs(RING, HEADER + r'''
      const columns = 624, rows = 104, misses = [];
      let worstRadius = 0;
      for (const column of [0, 1, 155, 311, 312, 500, 623]) {
        for (const row of [0, 17, 52, 103]) {
          for (const height of [-3000, 0, 4200]) {
            const p = api.cellToScene(ring, columns, rows, column, row, height);
            const back = api.sceneToCell(ring, columns, rows, p[0], p[1], p[2]);
            if (back.column !== column || back.row !== row || Math.abs(back.height - height) > 1e-3) {
              misses.push([column, row, height, back]);
            }
            // The floor is the inside of the cylinder: higher ground sits nearer the axis.
            worstRadius = Math.max(worstRadius, Math.abs(Math.hypot(p[0], ring.radius - p[1]) - (ring.radius - height)));
          }
        }
      }
      return {misses, worstRadius, radius: ring.radius};
    ''')
    assert result["misses"] == []
    assert result["worstRadius"] < 1e-6 * result["radius"]


def test_a_direction_turned_with_the_floor_stays_unit_and_up_points_at_the_axis():
    result = run_commonjs(RING, HEADER + r'''
      const out = [];
      for (const x of [-5000000, -1, 0, 2500000, 5999999]) {
        const up = api.turn(ring, x, 0, 1, 0);
        const foot = api.bend(ring, x, 0, 0);
        const toAxis = [-foot[0], ring.radius - foot[1]];
        const length = Math.hypot(toAxis[0], toAxis[1]);
        out.push({dot: (up[0] * toAxis[0] + up[1] * toAxis[1]) / length, size: Math.hypot(...up)});
      }
      return out;
    ''')
    for row in result:
        assert row["dot"] == pytest.approx(1.0, abs=1e-9)
        assert row["size"] == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize("width,height", [(625, 105), (1025, 173), (73, 13), (2049, 345), (20, 9)])
def test_the_floor_chunks_cover_the_ring_exactly_once(width, height):
    result = run_commonjs(RING, f'''
      const width = {width}, height = {height};
      const layout = api.chunkLayout(width, height);
      const counts = new Uint8Array((width - 1) * (height - 1));
      for (const chunk of layout.chunks) {{
        for (let j = chunk.y0; j < chunk.y1; j++) for (let i = chunk.x0; i < chunk.x1; i++) counts[j * (width - 1) + i] += 1;
      }}
      let min = 255, max = 0;
      for (const value of counts) {{ min = Math.min(min, value); max = Math.max(max, value); }}
      const longest = Math.max(...layout.chunks.map(c => c.y1 - c.y0));
      return {{arcs: layout.arcs, bands: layout.bands, chunks: layout.chunks.length, min, max, longest}};
    ''')
    assert result["min"] == 1 and result["max"] == 1
    assert result["chunks"] == result["arcs"] * result["bands"]
    assert result["longest"] <= 64
    if width - 1 >= 12:
        assert 12 <= result["arcs"] <= 24
    else:
        assert result["arcs"] == width - 1


def test_the_arch_rises_from_the_horizon_to_overhead_half_a_turn_away():
    result = run_commonjs(RING, HEADER + r'''
      const C = ring.circumference;
      const shares = [0.001, 0.05, 0.125, 0.25, 0.375, 0.5 - 1e-9];
      return {
        rising: shares.map(share => api.archElevation(ring, share * C)),
        behind: api.archElevation(ring, -0.25 * C),
        pose: api.archPose(ring, {header}, 0.75 * C, 5e6, 1, 200),
      };
    ''')
    rising = result["rising"]
    assert all(a < b for a, b in zip(rising, rising[1:]))
    assert rising[0] == pytest.approx(0.0, abs=0.01)
    # The inscribed angle: a point a share s round the ring stands pi * s high.
    assert rising[3] == pytest.approx(math.pi / 4, abs=1e-9)
    assert rising[-1] == pytest.approx(math.pi / 2, abs=1e-6)
    # Behind the viewer the floor climbs the same way.
    assert result["behind"] == pytest.approx(math.pi / 4, abs=1e-9)
    pose = result["pose"]
    assert pose["x"] == pytest.approx(-0.25 * 12000000)
    assert pose["z"] == pytest.approx(1000000)
    assert pose["eyeHeight"] == 200 and 0 < pose["pitch"] < math.pi / 2


@pytest.mark.parametrize("light,direction", [("central", 1), ("distributed", -1), ("orbital", 1)])
def test_the_viewer_lights_the_floor_as_the_ringworld_does(light, direction):
    cfg = PlanetConfig(**ringworld.settings({
        "ring_screens": 4, "ring_daylight": 0.6, "ring_light_source": light,
        "rotation_direction": "retrograde" if direction < 0 else "prograde"}))
    daylight = 0.5 if light == "orbital" else 0.6
    xs = np.linspace(-0.5, 0.5, 97, endpoint=False)
    hours = [0.0, 3.5, 11.0, 17.25]
    result = run_commonjs(RING, HEADER + f'''
      ring.light = {json.dumps(light)}; ring.direction = {direction};
      const xs = {json.dumps(xs.tolist())}, hours = {json.dumps(hours)};
      return hours.map(hour => xs.map(share => {{
        const x = share * ring.circumference;
        const lit = api.litAt(ring, x, hour);
        const inBand = api.nightBands(ring, hour).some(band =>
          Math.abs(api.wrapX(ring, x - band.centre * ring.radius)) < band.half * ring.radius - 1);
        return [lit, api.lightAt(ring, x, hour, 1e-9) > 0.5, inBand];
      }}));
    ''')
    for hour, row in zip(hours, result):
        expected = ringworld.lit_at(ringworld.clock_offset(cfg, xs), hour / 24.0, daylight)
        assert [cell[0] for cell in row] == expected.tolist()
        assert [cell[1] for cell in row] == expected.tolist()
        # Every point inside a night band is dark.
        assert not any(cell[2] and cell[0] for cell in row)


def test_the_packed_floor_closes_round_its_seam_and_carries_the_ring(tmp_path):
    world = _ring_world(tmp_path / "hoop")
    body = flythrough.flat_payload(str(world), 257)
    header, start = _header(body)
    assert body[:4] == flythrough.MAGIC and header["scope"] == "ring"
    across, down = header["width"], header["height"]
    heights = np.frombuffer(body, dtype="<f4", count=across * down, offset=start).reshape(down, across)
    water = np.frombuffer(body, dtype=np.uint8, count=across * down, offset=start + 4 * across * down).reshape(down, across)
    assert np.array_equal(heights[:, 0], heights[:, -1])
    assert np.array_equal(water[:, 0], water[:, -1])
    ring = header["ring"]
    assert ring["radius_m"] == pytest.approx(header["extent_m"][0] / (2 * math.pi), rel=1e-6)
    assert ring["screens"] == 4 and ring["daylight"] == pytest.approx(0.6)
    assert ring["light"] == "central" and ring["direction"] == 1


def test_a_flat_sheet_does_not_wrap_and_a_world_without_heights_says_so(tmp_path):
    world = _ring_world(tmp_path / "sheet")
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["flat_edge"] = "edge"
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    header, _start = _header(flythrough.flat_payload(str(world), 257))
    assert header["scope"] == "flat" and "ring" not in header
    os.remove(world / "world_data.npz")
    with pytest.raises(FileNotFoundError, match="no saved heights"):
        flythrough.flat_payload(str(world))


def test_the_terrain_route_answers_for_flat_worlds():
    from studio_routes import flat_worlds
    assert ("world_read", "flat-world/terrain3d") in flat_worlds.FLAT_ANSWERS


def test_the_ring_night_animation_steps_through_one_lighting_cycle(tmp_path):
    world = _ring_world(tmp_path / "hoop")
    spec = animations.prepare(str(world), str(tmp_path / "out"), "night1",
                              {"kind": animations.RING_NIGHT, "format": "gif", "width": 640, "frames": 6, "fps": 4})
    frames = list(animations.source_frames(spec, lambda: None))
    assert len(frames) == 6
    assert len({frame.size for frame in frames}) == 1
    pixels = [np.asarray(frame.convert("RGB"), dtype=np.int32) for frame in frames]
    # The night moves: no two hours look alike.
    assert all(np.abs(a - b).sum() > 0 for a, b in zip(pixels, pixels[1:]))
    with pytest.raises(ValueError):
        animations.prepare(str(world), str(tmp_path / "out"), "night2", {"kind": animations.RING_NIGHT, "frames": 2})


def test_the_ring_night_animation_needs_a_ringworld(tmp_path):
    world = _ring_world(tmp_path / "sheet")
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["flat_edge"] = "edge"
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="ringworld"):
        animations.prepare(str(world), str(tmp_path / "out"), "night", {"kind": animations.RING_NIGHT})


#: The create panel's scales (web/ringworld-create.js SCALES): a small
#: habitat cylinder, the 12,000 km ring and the 40,000 km one, with their
#: rims (header.max_m holds the rims' tops).
SCALES = {
    "habitat": {"circumference": 25132.7412, "width": 12000, "rim": 4000},
    "ring": {"circumference": 12000000, "width": 2000000, "rim": 50000},
    "huge": {"circumference": 40000000, "width": 8000000, "rim": 50000},
}


def _limits(scale):
    row = SCALES[scale]
    return run_commonjs(RING, f'''
      const header = {{extent_m: [{row["circumference"]}, {row["width"]}], width: 73, height: 13,
        ring: {{radius_m: {row["circumference"]} / (2 * Math.PI), rim_height_m: {row["rim"]}}}}};
      const ring = api.ringOf(header);
      const limits = api.limits(ring, {row["rim"]});
      // The floor's highest point and the camera's ceiling bent and read back.
      const top = api.bend(ring, 0, {row["rim"]} * 10, 0);
      return {{...limits, radius: ring.radius, width: ring.width,
               topReach: Math.hypot(top[0], ring.radius - top[1]),
               wall: api.wallStrip(ring, {{header: {{...header, height: 2, min_m: -2000,
                 spacing_m: [header.extent_m[0] / 72, header.extent_m[1]]}}, heights: new Float32Array(146)}}, 1),
               arch: api.archPose(ring, {{header}}, 0, 0)}};
    ''')


@pytest.mark.parametrize("scale", ["ring", "huge"])
def test_large_rings_keep_the_camera_they_were_tuned_with(scale):
    row, result = SCALES[scale], _limits(scale)
    radius = result["radius"]
    assert result["ceiling"] == pytest.approx(radius * 0.97)
    assert result["eye"] == 200
    assert result["start"] == pytest.approx(min(row["circumference"], row["width"]) * 0.04)
    assert result["exaggeration"] == 2
    wall = result["wall"]
    assert abs(wall["zOut"] - wall["z"]) == pytest.approx(max(2000, row["width"] * 0.004))
    assert result["arch"]["eyeHeight"] == 200


def test_a_small_habitat_scales_its_camera_from_its_radius():
    result = _limits("habitat")
    radius = result["radius"]
    assert radius == pytest.approx(4000, rel=1e-6)
    # Its rims reach its axis: the relief opens true to scale, and nothing
    # drawn, the camera neither, crosses the axis to the far side.
    assert result["exaggeration"] == 1
    assert result["ceiling"] == pytest.approx(radius * 0.97)
    assert result["topReach"] == pytest.approx(radius * 0.03)
    # The Arch's eye, the opening height and the walls are shares of the radius.
    assert result["eye"] == pytest.approx(radius * 0.01) and result["arch"]["eyeHeight"] == result["eye"]
    assert result["start"] == pytest.approx(radius * 0.051)
    wall = result["wall"]
    assert abs(wall["zOut"] - wall["z"]) == pytest.approx(radius * 0.05)
    assert wall["top"] > result["ceiling"]


def test_the_shore_distance_keeps_every_node_on_its_side_and_wraps_the_seam():
    # A coast stepping a node across every two rows, a one-node pond inland
    # and a one-node bay at the seam: web/flythrough.js draws the ring's
    # sea shore where this distance crosses 0 (and cuts the floor there).
    result = run_commonjs(RING, r'''
      const width = 41, height = 16, along = width - 1, sea = new Uint8Array(width * height);
      for (let j = 0; j < height; j++) {
        for (let i = 0; i < along; i++) sea[j * width + i] = i >= 8 && i < 14 + (j >> 1) ? 1 : 0;
        sea[j * width + along] = sea[j * width];
      }
      sea[3 * width + 30] = 1;
      sea[12 * width + 0] = 1; sea[12 * width + along] = 1;
      const d = api.shoreDistance(sea, width, height, 8);
      // Where each row's coast (east of the sea) crosses 0, between nodes.
      const crossings = [];
      for (let j = 0; j < height; j++) {
        for (let i = 9; i < 30; i++) {
          const a = d[j * width + i], b = d[j * width + i + 1];
          if (a > 0 && b <= 0) { crossings.push(i + a / (a - b)); break; }
        }
      }
      return {d: Array.from(d), sea: Array.from(sea), width, height, crossings};
    ''')
    width, height = result["width"], result["height"]
    d = np.array(result["d"]).reshape(height, width)
    sea = np.array(result["sea"]).reshape(height, width).astype(bool)
    # Every node keeps the map's side, a tenth of a node in at least: the
    # coast passes between the nodes the map's coast passes between.
    assert np.all(d[sea] >= 0.1) and np.all(d[~sea] <= -0.1)
    assert np.all(np.abs(d) <= 8)
    # The seam's two columns are one, and the distance runs round it: the
    # bay at column 0 is as near the column before the seam as the one after.
    assert np.array_equal(d[:, 0], d[:, width - 1])
    assert d[12, width - 2] == pytest.approx(d[12, 1], abs=1e-6)
    assert d[12, 1] > d[2, 1]
    # The one-node pond stays.
    assert d[3, 30] > 0
    # The staircase coast comes out as a slope: each row's crossing within
    # a node of the map's (halfway between its last sea and first land
    # node), and no two neighbouring rows a full node apart as the steps are.
    crossings = np.array(result["crossings"])
    assert len(crossings) == height
    stepped = np.array([13 + (j >> 1) + 0.5 for j in range(height)])
    assert np.all(np.abs(crossings - stepped) < 1.0)
    inner = crossings[2:-2]
    assert np.max(np.abs(np.diff(inner))) < 0.9


def test_a_flat_sheets_shore_distance_stops_at_its_edges():
    # A flat world's lakes are read the same way, without the ring's seam:
    # a lake against the west edge says nothing at the east edge.
    result = run_commonjs(RING, r'''
      const width = 30, height = 10, sea = new Uint8Array(width * height);
      for (let j = 3; j < 7; j++) { sea[j * width] = 1; sea[j * width + 1] = 1; }
      return Array.from(api.shoreDistance(sea, width, height, 8, { wrap: false }));
    ''')
    d = np.array(result).reshape(10, 30)
    assert np.all(d[3:7, :2] >= 0.1) and np.all(d[:, 2:] <= -0.1) and np.all(d[:3] <= -0.1)
    assert d[5, 29] == pytest.approx(-8)
    assert d[5, 2] > d[5, 3] > d[5, 4]


def test_a_river_running_diagonally_stays_one_line():
    # Lakes and rivers are read joined corner to corner (web/flythrough.js
    # seaTexture): a river stepping diagonally across the grid is one line
    # of water, not a row of dots, and every river node stays in it.
    result = run_commonjs(RING, r'''
      const width = 20, height = 20, river = new Uint8Array(width * height);
      for (let k = 2; k < 17; k++) river[k * width + k] = 1;
      const joined = api.shoreDistance(river, width, height, 8, { wrap: false, keep: 0.2, bridge: true });
      const apart = api.shoreDistance(river, width, height, 8, { wrap: false });
      // Halfway between two diagonal river nodes, where a bilinear read of
      // the four nodes round it lands.
      const mid = (d, k) => (d[k * width + k] + d[(k + 1) * width + k + 1] + d[k * width + k + 1] + d[(k + 1) * width + k]) / 4;
      return {
        joined: Array.from({length: 13}, (_, n) => mid(joined, n + 3)),
        apart: Array.from({length: 13}, (_, n) => mid(apart, n + 3)),
        nodes: Array.from({length: 15}, (_, n) => joined[(n + 2) * width + n + 2]),
      };
    ''')
    assert min(result["joined"]) > 0
    assert max(result["apart"]) < 0
    assert min(result["nodes"]) >= 0.2



def test_the_field_cliff_has_no_cap_or_height_above_the_saved_rim(tmp_path):
    world = _ring_world(tmp_path / "field", ring_air_holder="field")
    body = flythrough.flat_payload(str(world))
    header, _offset = _header(body)
    assert header["ring"]["air_holder"] == "field" and header["ring"]["rim_height_m"] == 0
    result = run_commonjs(RING, r'''
      const header = {extent_m:[6283.185,400], spacing_m:[1570.79625,400], width:5,
        height:2, min_m:-100, ring:{radius_m:1000, rim_height_m:0, air_holder:'field'}};
      const ring = api.ringOf(header);
      const heights = [-100,50,80,0,-100,0,0,0,0,0];
      const edge = api.wallStrip(ring, {header, heights}, -1, {step:1});
      const heightsAtLip = Array.from({length:5}, (_,i) => {
        const k = (i+5)*3;
        return ring.radius - Math.hypot(edge.positions[k], ring.radius-edge.positions[k+1]);
      });
      return {open:edge.open, top:edge.top, depth:edge.zOut-edge.z, indices:edge.index.length, heightsAtLip};
    ''')
    assert result["open"] and result["top"] == 80 and result["depth"] == 0
    assert result["indices"] == 24
    assert result["heightsAtLip"] == pytest.approx([0, 50, 80, 0, 0], abs=1e-4)


def test_flythrough_terrace_treads_match_the_saved_profile(tmp_path):
    world = _ring_world(tmp_path / 'terraces', ring_air_holder='terraces', ring_wall_wear='ancient',
                        ring_rim_height_m=10000)
    header, _offset = _header(flythrough.flat_payload(str(world)))
    assert header['ring']['rim_height_m'] == 7000
    result = run_commonjs(RING, f'const header = {json.dumps(header)};' + r'''
      const ring = api.ringOf(header);
      const ground = {header, heights: new Float32Array(header.width * header.height)};
      const wall = api.wallStrip(ring, ground, 1, {step:1});
      const rows = [];
      for (let j = 0; j < 8; j++) {
        const k = 3 * header.width * j;
        rows.push(api.unbend(ring, ...wall.positions.slice(k, k + 3)));
      }
      return {heights: rows.map(p => p.y), inset: rows.map(p => ring.width / 2 - p.z)};
    ''')
    assert result['heights'] == pytest.approx([0, 1750, 1750, 3500, 3500, 5250, 5250, 7000], abs=.25)
    width = header['extent_m'][1]
    half_cell = width / (2 * header['cells'][1])
    assert result['inset'] == pytest.approx(
        [half_cell + step * .02 * width for step in (4, 4, 3, 3, 2, 2, 1, 1)], abs=.25)


def test_a_field_set_in_from_the_edge_freezes_its_strip_and_reaches_the_viewer(tmp_path):
    world = _ring_world(tmp_path / "inset", ring_air_holder="field")
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    width_km = float(config["flat_height_km"])
    config["ring_field_inset_km"] = round(width_km * 0.25, 3)
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    with np.load(world / "world_data.npz") as data:
        saved = dict(data)
    rows = saved["elevation"].shape[0]
    saved["elevation"][0] = -500.0  # a sea out in the strip
    saved["land"] = saved["elevation"] > 0
    saved["flat_y_km"] = ((np.arange(rows) + 0.5) / rows - 0.5) * width_km
    np.savez(world / "world_data.npz", **saved)
    body = flythrough.flat_payload(str(world))
    header, start = _header(body)
    assert header["ring"]["field_inset_m"] == pytest.approx(width_km * 250.0)
    across, down = header["width"], header["height"]
    heights = np.frombuffer(body, dtype="<f4", count=across * down, offset=start).reshape(down, across)
    water = np.frombuffer(body, dtype=np.uint8, count=across * down, offset=start + 4 * across * down).reshape(down, across)
    # The strip's sea is ice: no water, nothing below sea level.
    assert not water[0].any() and heights[0].min() >= 0.0
    result = run_commonjs(RING, f'const header = {json.dumps(header)};' + r'''
      const ring = api.ringOf(header);
      const flat = api.fieldSheet({...ring, fieldInset: 0}, 1, 1000);
      const sheets = [-1, 1].map(side => api.fieldSheet(ring, side, 1000, 8, () => 50));
      const at = (sheet, k) => api.unbend(ring, ...sheet.positions.slice(3 * k, 3 * k + 3));
      return {inset: ring.fieldInset, none: flat === null,
              zs: sheets.map(s => s.z), foot: at(sheets[0], 0), top: at(sheets[0], 1),
              feet: sheets[1].foot.length / 3, triangles: sheets[1].index.length / 3};
    ''')
    width_m = header["extent_m"][1]
    assert result["inset"] == pytest.approx(width_km * 250.0) and result["none"]
    assert result["zs"] == pytest.approx([-(width_m / 2 - result["inset"]), width_m / 2 - result["inset"]])
    assert result["foot"]["y"] == pytest.approx(50, abs=1)  # float32 at ring radius
    assert result["top"]["y"] == pytest.approx(1050, abs=1)
    assert result["feet"] == 9 and result["triangles"] == 16
    # A field without an inset, or walls, carries none.
    config["ring_air_holder"] = "walls"
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    header, _start = _header(flythrough.flat_payload(str(world)))
    assert "field_inset_m" not in header["ring"]
