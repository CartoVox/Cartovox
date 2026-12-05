"""Explore in 3D on a doughnut planet (web/flythrough-torus.js, world/flythrough.py
``flat_payload``): a cell wrapped onto the torus comes back as the same cell,
both seams close with no edge, the frame is the ground's own, the pieces cover
the sheet exactly once, the far side of the ring hides the sun from the inner
equator only, and the packed sheet closes round both seams."""
import json
import math
import os

import numpy as np
import pytest
from PIL import Image

from node_helpers import WEB, run_commonjs
from world import flythrough, torus_world

TORUS = WEB / "flythrough-torus.js"

#: The default doughnut: R 6,000 km, r 2,000 km, a 3.2-hour day.
HEADER = r'''
  const R = 6000000, r = 2000000;
  const header = {extent_m: [2 * Math.PI * R, 2 * Math.PI * r], width: 97, height: 33,
    spacing_m: [2 * Math.PI * R / 96, 2 * Math.PI * r / 32], axial_tilt_deg: 0,
    torus: {major_m: R, minor_m: r, day_hours: 3.2}};
  const torus = api.torusOf(header);
'''


def _torus_world(root):
    """A tiny saved doughnut planet: its settings, heights and relief map."""
    os.makedirs(root / "maps")
    with open(root / "world_config.json", "w", encoding="utf-8") as handle:
        json.dump(torus_world.settings({}), handle)
    with open(root / "world.json", "w", encoding="utf-8") as handle:
        json.dump({"name": "Bagel"}, handle)
    rows, cols = 16, 48
    yy, xx = np.mgrid[0:rows, 0:cols]
    elevation = (np.sin(xx / 4.0) * 900 + np.cos(yy / 2.5) * 700 + 50).astype(np.float32)
    river = np.zeros((rows, cols), bool)
    np.savez(root / "world_data.npz", elevation=elevation, land=elevation > 0,
             lake=np.zeros((rows, cols), bool), is_river=river, flat_inside=np.ones((rows, cols), bool))
    Image.new("RGB", (cols * 4, rows * 4), (90, 140, 80)).save(root / "maps" / "relief.png")
    return root


def _header(body):
    length = int.from_bytes(body[4:8], "little")
    return json.loads(body[8:8 + length]), 8 + length


def test_a_cell_wrapped_onto_the_doughnut_comes_back_as_the_same_cell():
    result = run_commonjs(TORUS, HEADER + r'''
      const columns = 480, rows = 160, misses = [];
      let worst = 0;
      for (const column of [0, 1, 119, 239, 240, 400, 479]) {
        for (const row of [0, 1, 40, 79, 80, 120, 159]) {
          for (const height of [-3000, 0, 4200]) {
            const p = api.cellToScene(torus, columns, rows, column, row, height);
            const back = api.sceneToCell(torus, columns, rows, p[0], p[1], p[2]);
            if (back.column !== column || back.row !== row || Math.abs(back.height - height) > 1e-3) {
              misses.push([column, row, height, back]);
            }
            // Every point stands its height off the tube's sea-level surface.
            worst = Math.max(worst, Math.abs(api.distance(torus, ...p) - height));
          }
        }
      }
      return {misses, worst};
    ''')
    assert result["misses"] == []
    assert result["worst"] < 1e-3


def test_both_seams_close_and_the_map_middle_stays_at_the_origin():
    result = run_commonjs(TORUS, HEADER + r'''
      const C = torus.circumference, W = torus.width, gaps = [];
      for (const z of [-W / 2, -W / 4, 0, 0.3 * W]) {
        const a = api.bend(torus, -C / 2, 120, z), b = api.bend(torus, C / 2, 120, z);
        gaps.push(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]));
      }
      for (const x of [-C / 2, 0, 0.2 * C]) {
        const a = api.bend(torus, x, 120, -W / 2), b = api.bend(torus, x, 120, W / 2);
        gaps.push(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]));
      }
      const origin = api.bend(torus, 0, 0, 0);
      const frame = api.frameAt(torus, 0, 0);
      // The inner equator faces the axis: its up points at the hole's middle.
      const inner = api.frameAt(torus, 0, W / 2).up;
      return {gaps, origin, frame, inner, wrapped: [api.wrapX(torus, C * 0.75), api.wrapZ(torus, -W * 0.75)]};
    ''')
    assert max(result["gaps"]) < 1e-3
    assert result["origin"] == pytest.approx([0, 0, 0], abs=1e-6)
    assert result["frame"]["up"] == pytest.approx([0, 1, 0])
    assert result["frame"]["along"] == pytest.approx([1, 0, 0])
    assert result["frame"]["across"] == pytest.approx([0, 0, 1])
    assert result["inner"] == pytest.approx([0, -1, 0], abs=1e-12)
    circumference, width = 2 * math.pi * 6e6, 2 * math.pi * 2e6
    assert result["wrapped"] == pytest.approx([-0.25 * circumference, 0.25 * width])


def test_the_frame_is_the_grounds_own_and_a_normal_keeps_its_true_slope():
    result = run_commonjs(TORUS, HEADER + r'''
      const rows = [];
      for (const [x, z] of [[0, 0], [1e6, 3e6], [-2e7, -6e6], [3e7, 6.2e6]]) {
        const f = api.frameAt(torus, x, z);
        const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
        // A step east along the frame is a step east on the doughnut.
        const step = 10;
        const a = api.bend(torus, x, 0, z), b = api.bend(torus, x + step / api.stretch(torus, z), 0, z);
        const east = [(b[0] - a[0]) / step, (b[1] - a[1]) / step, (b[2] - a[2]) / step];
        const c = api.bend(torus, x, 0, z + step);
        const south = [(c[0] - a[0]) / step, (c[1] - a[1]) / step, (c[2] - a[2]) / step];
        rows.push({units: [dot(f.along, f.along), dot(f.up, f.up), dot(f.across, f.across)],
          right: [dot(f.along, f.up), dot(f.up, f.across), dot(f.along, f.across)],
          east: dot(east, f.along), south: dot(south, f.across)});
      }
      // A 45 degree slope east drawn on the inner equator is gentler there:
      // the column is (R - r) / R as wide as drawn... the ground under it
      // narrower, so the true slope is steeper.
      const mesh = {positions: new Float32Array([0, 0, torus.width / 2]), normals: new Float32Array([-Math.SQRT1_2, Math.SQRT1_2, 0])};
      api.bendMesh(torus, mesh);
      const up = api.frameAt(torus, 0, torus.width / 2).up;
      const tilt = Math.acos(mesh.normals[0] * up[0] + mesh.normals[1] * up[1] + mesh.normals[2] * up[2]);
      return {rows, tilt, stretch: api.stretch(torus, torus.width / 2)};
    ''')
    for row in result["rows"]:
        assert row["units"] == pytest.approx([1, 1, 1])
        assert row["right"] == pytest.approx([0, 0, 0], abs=1e-12)
        assert row["east"] == pytest.approx(1, abs=1e-5) and row["south"] == pytest.approx(1, abs=1e-5)
    assert result["stretch"] == pytest.approx(4 / 6)
    assert math.tan(result["tilt"]) == pytest.approx(1.5, rel=1e-6)


@pytest.mark.parametrize("width,height", [(1025, 343), (513, 173), (97, 33), (2049, 685), (20, 9)])
def test_the_pieces_cover_the_doughnut_exactly_once(width, height):
    result = run_commonjs(TORUS, f'''
      const width = {width}, height = {height};
      const layout = api.chunkLayout(width, height);
      const counts = new Uint8Array((width - 1) * (height - 1));
      for (const chunk of layout.chunks) {{
        for (let j = chunk.y0; j < chunk.y1; j++) for (let i = chunk.x0; i < chunk.x1; i++) counts[j * (width - 1) + i] += 1;
      }}
      let min = 255, max = 0;
      for (const value of counts) {{ min = Math.min(min, value); max = Math.max(max, value); }}
      return {{arcs: layout.arcs, bands: layout.bands, chunks: layout.chunks.length, min, max}};
    ''')
    assert result["min"] == 1 and result["max"] == 1
    assert result["chunks"] == result["arcs"] * result["bands"]
    if height - 1 >= 8:
        assert 8 <= result["bands"] <= 24


def test_a_pieces_sphere_holds_every_node_it_draws():
    result = run_commonjs(TORUS, HEADER + r'''
      const heights = new Float32Array(header.width * header.height);
      for (let k = 0; k < heights.length; k++) heights[k] = 3000 * Math.sin(k * 0.37);
      const ground = {header, heights};
      const layout = api.chunkLayout(header.width, header.height, 16);
      let worst = -Infinity;
      for (const chunk of layout.chunks) {
        const sphere = api.chunkSphere(torus, ground, chunk, 2);
        for (let j = chunk.y0; j <= chunk.y1; j++) {
          for (let i = chunk.x0; i <= chunk.x1; i++) {
            const p = api.bend(torus, i * header.spacing_m[0] - header.extent_m[0] / 2, heights[j * header.width + i] * 2,
              j * header.spacing_m[1] - header.extent_m[1] / 2);
            const off = Math.hypot(p[0] - sphere.centre[0], p[1] - sphere.centre[1], p[2] - sphere.centre[2]) - sphere.radius;
            worst = Math.max(worst, off);
          }
        }
      }
      return worst;
    ''')
    assert result <= 1.0


def test_the_ring_hides_the_sun_from_the_inner_equator_only():
    result = run_commonjs(TORUS, HEADER + r'''
      const W = torus.width;
      const out = {outer: 0, poles: 0, innerShadow: 0, innerUp: 0};
      for (let step = 0; step < 96; step++) {
        const hour = step / 96 * torus.dayHours;
        const sun = api.sunDirection(torus, hour, 'midsummer');
        for (const [name, z] of [['outer', 0], ['poles', -W / 4], ['inner', W / 2]]) {
          const up = api.frameAt(torus, 0, z).up;
          if (up[0] * sun[0] + up[1] * sun[1] + up[2] * sun[2] <= 0.01) continue;
          const blocked = api.sunBlocked(torus, api.bend(torus, 0, 0, z), sun);
          if (name === 'inner') { out.innerUp += 1; out.innerShadow += blocked ? 1 : 0; }
          else out[name] += blocked ? 1 : 0;
        }
      }
      const tilted = {...torus, tilt: 23.44};
      let tiltedUp = 0, tiltedShadow = 0;
      for (let step = 0; step < 96; step++) {
        const sun = api.sunDirection(tilted, step / 96 * tilted.dayHours, 'midsummer');
        const up = api.frameAt(tilted, 0, W / 2).up;
        if (up[0] * sun[0] + up[1] * sun[1] + up[2] * sun[2] <= 0.01) continue;
        tiltedUp += 1;
        tiltedShadow += api.sunBlocked(tilted, api.bend(tilted, 0, 0, W / 2), sun) ? 1 : 0;
      }
      return {...out, tiltedUp, tiltedShadow, noon: api.noonAt(torus, torus.circumference / 4)};
    ''')
    assert result["outer"] == 0 and result["poles"] == 0
    # Under no tilt the inner equator's sun is always behind the ring.
    assert result["innerShadow"] == result["innerUp"]
    # Under a tilt it sees the sun for part of the day, and is hidden for part.
    assert 0 < result["tiltedShadow"] < result["tiltedUp"]
    assert result["noon"] == pytest.approx(0.25 * 3.2)


def test_the_overview_sees_the_whole_doughnut():
    result = run_commonjs(TORUS, HEADER + r'''
      const pose = api.overviewPose(torus);
      const eye = api.bend(torus, pose.x, pose.y, pose.z);
      const forward = [Math.sin(pose.yaw) * Math.cos(pose.pitch), Math.sin(pose.pitch), -Math.cos(pose.yaw) * Math.cos(pose.pitch)];
      const way = api.turn(torus, pose.x, pose.z, ...forward);
      // The widest angle off the line of sight to any point of the outer equator.
      let widest = 0;
      for (let k = 0; k < 64; k++) {
        const p = api.bend(torus, (k / 64 - 0.5) * torus.circumference, 0, 0);
        const d = [p[0] - eye[0], p[1] - eye[1], p[2] - eye[2]];
        const cos = (d[0] * way[0] + d[1] * way[1] + d[2] * way[2]) / Math.hypot(...d);
        widest = Math.max(widest, Math.acos(cos));
      }
      return {widest, height: pose.y, ceiling: api.limits(torus).ceiling};
    ''')
    assert result["height"] <= result["ceiling"]
    assert math.degrees(result["widest"]) < 27.5


def test_the_packed_sheet_closes_round_both_seams_and_carries_the_doughnut(tmp_path):
    world = _torus_world(tmp_path / "bagel")
    body = flythrough.flat_payload(str(world), 257)
    header, start = _header(body)
    assert body[:4] == flythrough.MAGIC and header["scope"] == "torus" and "ring" not in header
    across, down = header["width"], header["height"]
    heights = np.frombuffer(body, dtype="<f4", count=across * down, offset=start).reshape(down, across)
    water = np.frombuffer(body, dtype=np.uint8, count=across * down, offset=start + 4 * across * down).reshape(down, across)
    assert np.array_equal(heights[:, 0], heights[:, -1]) and np.array_equal(heights[0], heights[-1])
    assert np.array_equal(water[:, 0], water[:, -1]) and np.array_equal(water[0], water[-1])
    torus = header["torus"]
    assert torus["major_m"] == pytest.approx(header["extent_m"][0] / (2 * math.pi), rel=1e-6)
    # The sheet's height is the way round the tube's level section.
    assert torus["minor_m"] * torus["tube"]["perimeter"] == pytest.approx(header["extent_m"][1], rel=1e-6)
    assert len(torus["tube"]["polar"]) > 1 and torus["tube"]["theta_of_v"]
    assert torus["day_hours"] == pytest.approx(torus_world.equilibrium_hours(6000.0, 2000.0, 5.5), abs=0.01)


def test_a_river_crossing_the_tube_seam_stays_one_line():
    river = {"cols": np.array([5.0, 5.0, 5.0, 5.0]), "rows": np.array([13.0, 14.0, 15.0, 0.0]),
             "discharge": np.array([10.0, 20.0, 30.0, 40.0])}
    lines = flythrough.river_lines([river], 48, 16, 97, 33, wrap=True, wrap_rows=True)
    assert lines["starts"].tolist() == [0, lines["points"].shape[0]]
    rows = lines["points"][:, 1]
    # It runs on past the bottom edge, not back up the sheet.
    assert np.all(np.diff(rows) > 0) and rows[-1] > 32


def _egg_header():
    """The default doughnut on its level, egg-shaped section."""
    series = torus_world.tube_shape(6000.0, 2000.0, 5.5).series()
    return series, r'''
  const R = 6000000, r = 2000000;
  const tube = ''' + json.dumps(series) + r''';
  const W = r * tube.perimeter;
  const header = {extent_m: [2 * Math.PI * R, W], width: 97, height: 33,
    spacing_m: [2 * Math.PI * R / 96, W / 32], axial_tilt_deg: 23.44,
    torus: {major_m: R, minor_m: r, day_hours: 3.56, tube}};
  const torus = api.torusOf(header);
'''


def test_the_egg_tube_bends_onto_the_level_section_and_back():
    series, header = _egg_header()
    tube = torus_world.tube_shape(6000.0, 2000.0, 5.5)
    v = np.linspace(-math.pi, math.pi, 13)[:-1]
    result = run_commonjs(TORUS, header + "const vs = " + json.dumps([float(x) for x in v]) + ";\n" + r'''
      const columns = 480, rows = 160, misses = [];
      let worst = 0, over = 0;
      for (const column of [0, 1, 119, 239, 240, 400, 479]) {
        for (const row of [0, 1, 40, 79, 80, 120, 159]) {
          for (const height of [-3000, 0, 4200]) {
            const p = api.cellToScene(torus, columns, rows, column, row, height);
            const back = api.sceneToCell(torus, columns, rows, p[0], p[1], p[2]);
            if (back.column !== column || back.row !== row || Math.abs(back.height - height) > 1e-3) {
              misses.push([column, row, height, back]);
            }
            // The distance bound never says more than the height.
            const d = api.distance(torus, ...p);
            if (height > 0 && d > height + 1e-3) over += 1;
            if (height === 0) worst = Math.max(worst, Math.abs(d));
          }
        }
      }
      // Sea-level points round the tube at u = 0, in (outward, up) from the
      // tube's centre: the scene's y is outward there, its z up.
      const points = vs.map(v => {
        const p = api.bend(torus, 0, 0, v / (2 * Math.PI) * torus.width);
        return [(p[1] + api.axisOffset(torus) - R) / r, p[2] / r];
      });
      // The frame is the ground's own: orthonormal, up the section's normal.
      const frame = api.frameAt(torus, 1234567, torus.width * 0.17);
      const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
      return {misses, worst, over, points, round: torus.tube.round,
        frame: [dot(frame.up, frame.up), dot(frame.up, frame.across), dot(frame.along, frame.up),
          dot(frame.across, frame.across)],
        poleZ: api.overviewPose(torus).z, pole: torus.tube.poleV};
    ''')
    assert not result["round"]
    assert result["misses"] == []
    assert result["worst"] < 2.0 and result["over"] == 0
    points = np.array(result["points"])
    assert np.allclose(points[:, 0], tube.x(v), atol=2e-4) and np.allclose(points[:, 1], tube.z(v), atol=2e-4)
    assert result["frame"] == pytest.approx([1, 0, 0, 1], abs=1e-9)
    assert result["pole"] == pytest.approx(tube.pole_v, abs=1e-6)
    width = 2000000 * series["perimeter"]
    assert result["poleZ"] == pytest.approx(-width * tube.pole_v / (2 * math.pi), rel=1e-6)


def test_the_egg_tubes_far_side_still_hides_the_sun_from_the_inner_equator_only():
    _series, header = _egg_header()
    result = run_commonjs(TORUS, header + r'''
      const count = (z) => {
        let up = 0, hidden = 0;
        for (let k = 0; k < 96; k++) {
          const sun = api.sunDirection(torus, (k + 0.5) / 96 * torus.dayHours, 'midsummer');
          const p = api.bend(torus, 0, 0, z);
          const f = api.frameAt(torus, 0, z);
          if (f.up[0] * sun[0] + f.up[1] * sun[1] + f.up[2] * sun[2] <= 0) continue;
          up += 1;
          if (api.sunBlocked(torus, p, sun)) hidden += 1;
        }
        return [up, hidden];
      };
      return {outer: count(0), inner: count(torus.width / 2 - 1)};
    ''')
    assert result["outer"][0] > 0 and result["outer"][1] == 0
    assert 0 < result["inner"][1] < result["inner"][0]
