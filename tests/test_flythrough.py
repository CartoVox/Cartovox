"""Explore in 3D (web/flythrough.js, web/flythrough-core.js, world/flythrough.py):
the ground's chunks meet without seams at every level of detail, the camera
path passes through every kept view exactly, the sun stands where the
latitude puts it, and the flight's frames reach the video encoder."""
import json
import struct
import threading
from dataclasses import replace

import numpy as np
import pytest

from node_helpers import WEB, run_commonjs, run_node
from test_globe_turntable import frame
from world import animation_exports as animations
from world import flythrough
from world.engine_pack import Ground
from world.jobs import JobRegistry
from studio_routes.jobs import dispatch_job_route

CORE = WEB / "flythrough-core.js"

#: A small ground with hills, a sea and a lake, as world/flythrough.py packs it.
GROUND = r'''
  const width = 150, height = 97;
  const heights = new Float32Array(width * height), water = new Uint8Array(width * height);
  for (let j = 0; j < height; j++) for (let i = 0; i < width; i++) {
    const k = j * width + i;
    heights[k] = 400 * Math.sin(i / 9) * Math.cos(j / 7) + 120 - i * 2;
    water[k] = heights[k] <= 0 ? api.SEA : (i > 20 && i < 26 && j > 30 && j < 40) ? api.INLAND : api.LAND;
  }
  const ground = api.makeGround({width, height, spacing: [90, 110], heights, water, latitude: 52});
'''


def test_chunk_edges_share_their_vertices_at_one_step_and_sit_on_the_grid():
    result = run_commonjs(CORE, GROUND + r'''
      const chunks = api.chunkLayout(width, height);
      const out = {chunks: chunks.length, last: chunks[chunks.length - 1], mismatched: 0, offGrid: 0, normals: 0, steps: {}};
      const exaggeration = 2.5;
      const byKey = new Map(chunks.map(c => [`${c.cx},${c.cy}`, c]));
      const edge = (mesh, test) => {
        const found = new Map();
        for (let v = 0; v < mesh.surface; v++) {
          const x = mesh.positions[3 * v], z = mesh.positions[3 * v + 2];
          if (test(x, z)) found.set(`${x.toFixed(4)},${z.toFixed(4)}`, [mesh.positions[3 * v + 1], ...mesh.normals.subarray(3 * v, 3 * v + 3)]);
        }
        return found;
      };
      for (const step of api.STEPS) {
        let compared = 0;
        for (const c of chunks) {
          const mesh = api.buildChunk(ground, c, step, {exaggeration});
          // Every surface vertex is a node of the grid at its own height.
          for (let v = 0; v < mesh.surface; v++) {
            const i = Math.round((mesh.positions[3 * v] + ground.header.extent_m[0] / 2) / 90);
            const j = Math.round((mesh.positions[3 * v + 2] + ground.header.extent_m[1] / 2) / 110);
            if (Math.abs(mesh.positions[3 * v + 1] - heights[j * width + i] * exaggeration) > 1e-3) out.offGrid++;
          }
          // The skirt hangs below the edge it follows.
          for (let v = mesh.surface; v < mesh.positions.length / 3; v++) if (!(mesh.positions[3 * v + 1] < 1e9)) out.offGrid++;
          const east = byKey.get(`${c.cx + 1},${c.cy}`), south = byKey.get(`${c.cx},${c.cy + 1}`);
          for (const [other, line, mine] of [[east, (x) => x, api.nodeX(ground.header, c.x1)], [south, (x, z) => z, api.nodeZ(ground.header, c.y1)]]) {
            if (!other) continue;
            const meshB = api.buildChunk(ground, other, step, {exaggeration});
            const near = (x, z) => Math.abs(line(x, z) - mine) < 1e-6;
            const a = edge(mesh, near), b = edge(meshB, near);
            if (a.size !== b.size) out.mismatched++;
            for (const [key, values] of a) {
              compared++;
              const twin = b.get(key);
              if (!twin || Math.abs(twin[0] - values[0]) > 0) out.mismatched++;
              else if (values.slice(1).some((n, k) => Math.abs(n - twin[k + 1]) > 0)) out.normals++;
            }
          }
          if (c === chunks[0]) out.steps[step] = mesh.positions.length / 3;
        }
        out[`compared${step}`] = compared;
      }
      out.corner = api.buildChunk(ground, chunks[0], 16).positions.length / 3;
      return out;
    ''')
    # 150 x 97 nodes: 149 x 96 quads in 3 x 2 chunks, the last ones narrower.
    assert result["chunks"] == 6 and result["last"] == {"cx": 2, "cy": 1, "x0": 128, "y0": 64, "x1": 149, "y1": 96}
    assert result["mismatched"] == 0 and result["offGrid"] == 0 and result["normals"] == 0
    assert all(result[f"compared{step}"] > 0 for step in (1, 2, 4, 8, 16))
    # Coarser steps hold fewer vertices: 65 x 65 + rim at step 1, 5 x 5 + rim at 16.
    steps = result["steps"]
    assert steps["1"] == 65 * 65 + 4 * 64 and steps["16"] == 5 * 5 + 16
    assert steps["1"] > steps["2"] > steps["4"] > steps["8"] > steps["16"]


def test_lake_water_lies_over_the_ground_as_a_coarse_chunk_draws_it():
    # web/flythrough.js builds every chunk's lakes and rivers at every step
    # and lifts each corner over the chunk's own facets, so the ground
    # never rises through the water in straight edges and the shore the
    # water's shader draws is the only edge it has.
    result = run_commonjs(CORE, GROUND + r'''
      const chunk = api.chunkLayout(width, height)[0], out = {};
      for (const step of [1, 4, 16]) {
        const mesh = api.buildChunk(ground, chunk, step);
        const xs = api.sideNodes(chunk.x0, chunk.x1, step), zs = api.sideNodes(chunk.y0, chunk.y1, step);
        // At every coarse node the drawn height is the node's own; between
        // them it lies on the chunk's facet.
        let atNodes = 0;
        for (const j of zs) for (const i of xs) {
          atNodes = Math.max(atNodes, Math.abs(api.drawnAt(ground, chunk, step, i, j).height - heights[j * width + i]));
        }
        const p = mesh.positions, n = xs.length;
        let onFacets = 0;
        for (let b = 0; b < zs.length - 1; b++) for (let a = 0; a < n - 1; a++) {
          const corner = (aa, bb) => p[3 * (bb * n + aa) + 1];
          for (const [i, j] of [[xs[a], zs[b]], [xs[a + 1], zs[b + 1]], [(xs[a] + xs[a + 1]) / 2, zs[b]]]) {
            if (!Number.isInteger(i)) continue;
            const u = (i - xs[a]) / (xs[a + 1] - xs[a]), v = (j - zs[b]) / (zs[b + 1] - zs[b]);
            const want = u + v <= 1
              ? corner(a, b) + u * (corner(a + 1, b) - corner(a, b)) + v * (corner(a, b + 1) - corner(a, b))
              : corner(a + 1, b + 1) + (1 - u) * (corner(a, b + 1) - corner(a + 1, b + 1)) + (1 - v) * (corner(a + 1, b) - corner(a + 1, b + 1));
            onFacets = Math.max(onFacets, Math.abs(api.drawnAt(ground, chunk, step, i, j).height - want));
          }
        }
        const floor = (i, j) => api.drawnAt(ground, chunk, step, i, j).height + 2;
        const plain = api.buildInlandWater(ground, chunk, 1);
        const lifted = api.buildInlandWater(ground, chunk, 1, 1, { floor });
        let under = 0, below = 0, crack = 0;
        const seen = new Map();
        for (let v = 0; v < lifted.positions.length / 3; v++) {
          const key = `${lifted.positions[3 * v]},${lifted.positions[3 * v + 2]}`;
          if (seen.has(key)) crack = Math.max(crack, Math.abs(seen.get(key) - lifted.positions[3 * v + 1]));
          seen.set(key, lifted.positions[3 * v + 1]);
          const i = Math.round((lifted.positions[3 * v] + ground.header.extent_m[0] / 2) / 90);
          const j = Math.round((lifted.positions[3 * v + 2] + ground.header.extent_m[1] / 2) / 110);
          under = Math.max(under, floor(i, j) - lifted.positions[3 * v + 1]);
          below = Math.max(below, plain.positions[3 * v + 1] - lifted.positions[3 * v + 1]);
        }
        out[step] = { atNodes, onFacets, under, below, crack, quads: lifted.index.length / 6, same: plain.index.length / 6 };
      }
      return out;
    ''')
    for row in result.values():
        assert row["atNodes"] < 1e-3 and row["onFacets"] < 1e-3
        # Every corner over the drawn ground, none lower than the flat water.
        assert row["under"] <= 1e-3 and row["below"] <= 1e-3
        # Quads meeting at a node meet at one height: no crack between them.
        assert row["crack"] == 0
        assert row["quads"] == row["same"] > 0


def test_detail_falls_with_distance_and_the_bias_coarsens_it():
    result = run_commonjs(CORE, r'''
      const near = [0, 100, 1000, 5000, 20000, 1e6].map(d => api.stepFor(d, 1000));
      return {near, biased: api.stepFor(1000, 1000, 4), sideNodes: api.sideNodes(0, 21, 8),
              box: api.boxDistance({min: [0, 0, 0], max: [10, 10, 10]}, [13, 14, 5])};
    ''')
    assert result["near"] == [1, 1, 1, 4, 16, 16]
    assert result["biased"] > result["near"][2]
    assert result["sideNodes"] == [0, 8, 16, 21]
    assert result["box"] == pytest.approx(5.0)


def test_the_camera_path_passes_through_every_kept_view_exactly():
    result = run_commonjs(CORE, r'''
      const views = [api.pose(0, 500, 0, 0.2, -0.4), api.pose(3000, 900, -200, 3.0, -0.2),
                     api.pose(3500, 300, 2500, -2.9, -0.6), api.pose(-800, 1200, 1500, 1.0, -0.9)];
      const path = api.cameraPath(views, 12);
      const hits = path.times.map((time, k) => {
        const at = path.at(time), want = views[k];
        const yawTurns = (at.yaw - want.yaw) / (2 * Math.PI);
        return ['x', 'y', 'z', 'pitch'].every(key => at[key] === want[key]) && Math.abs(yawTurns - Math.round(yawTurns)) < 1e-12;
      });
      // Smooth: no jump between neighbouring frames at 60 fps.
      let jump = 0;
      for (let i = 1; i <= 12 * 60; i++) {
        const a = path.at((i - 1) / 60), b = path.at(i / 60);
        jump = Math.max(jump, Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z));
      }
      // The heading from 3.0 to -2.9 turns the short way (about 0.38 rad), not 5.9.
      const turn = path.at(path.times[2]).yaw - path.at(path.times[1]).yaw;
      let refused = false;
      try { api.cameraPath(views.slice(0, 1), 4); } catch (error) { refused = true; }
      return {hits, times: path.times, end: path.at(12), jump, turn, refused,
              frames: api.frameCount(2, 30), lastFrame: api.frameTime(api.frameCount(2, 30) - 1, 30)};
    ''')
    assert result["hits"] == [True, True, True, True]
    assert result["times"][0] == 0 and result["times"][-1] == 12
    assert result["end"]["x"] == -800 and result["end"]["pitch"] == -0.9
    assert result["jump"] < 40
    assert abs(result["turn"]) < 0.5
    assert result["refused"]
    assert result["frames"] == 60 and result["lastFrame"] == pytest.approx(59 / 30)


def test_the_sun_stands_where_the_latitude_season_and_hour_put_it():
    result = run_commonjs(CORE, r'''
      const deg = r => r * 180 / Math.PI;
      const noon = api.sunDirection({latitude: 45, tilt: 23.5, season: 'midsummer', hour: 12});
      const winter = api.sunDirection({latitude: 45, tilt: 23.5, season: 'midwinter', hour: 12});
      const south = api.sunDirection({latitude: -30, tilt: 23.5, season: 'midsummer', hour: 12});
      const dawn = api.sunDirection({latitude: 45, tilt: 23.5, season: 'spring', hour: 6});
      const morning = api.sunDirection({latitude: 45, tilt: 23.5, season: 'spring', hour: 9});
      const night = api.skyFor(-0.5), day = api.skyFor(1);
      return {noon: deg(noon.elevation), winter: deg(winter.elevation), south: deg(south.elevation),
              noonZ: noon.z, southZ: south.z, dawn: deg(dawn.elevation), morningX: morning.x,
              night: night.sunIntensity, day: day.sunIntensity, nightZenith: night.zenith, dayZenith: day.zenith};
    ''')
    assert result["noon"] == pytest.approx(68.5, abs=1e-6)
    assert result["winter"] == pytest.approx(21.5, abs=1e-6)
    # A southern midsummer is the south's own: the sun high in the north (-z is north).
    assert result["south"] == pytest.approx(83.5, abs=1e-6) and result["southZ"] < 0 < result["noonZ"]
    assert abs(result["dawn"]) < 1e-6 and result["morningX"] > 0
    assert result["night"] == 0 and result["day"] > 3
    assert sum(result["dayZenith"]) > sum(result["nightZenith"])


def test_the_frame_budget_draws_coarser_when_slow_and_finer_when_there_is_room():
    result = run_commonjs(CORE, r'''
      const quality = api.createQuality({target: 60});
      const trace = [];
      for (let second = 0; second < 6; second++) {
        for (let k = 0; k < 30; k++) quality.sample(1000 / 30);
        trace.push([quality.state.bias, quality.state.scale]);
      }
      for (let second = 0; second < 12; second++) for (let k = 0; k < 60; k++) quality.sample(1000 / 60);
      return {trace, after: [quality.state.bias, quality.state.scale]};
    ''')
    biases = [bias for bias, _ in result["trace"]]
    assert biases[0] > 1 and biases == sorted(biases)
    assert result["trace"][-1][1] < 1
    assert result["after"] == [1, 1]


def test_pins_fade_with_distance_and_hide_behind_hills():
    result = run_commonjs(CORE, GROUND + r'''
      const ridge = api.makeGround({width: 3, height: 3, spacing: [100, 100],
        heights: Float32Array.from([0, 500, 0, 0, 500, 0, 0, 500, 0])});
      return {near: api.pinOpacity(10, 1000), mid: api.pinOpacity(800, 1000), far: api.pinOpacity(1200, 1000),
              behind: api.hidden(ridge, [-100, 50, 0], [100, 50, 0], 1),
              over: api.hidden(ridge, [-100, 900, 0], [100, 900, 0], 1),
              height: api.heightAt(ground, api.nodeX(ground.header, 10), api.nodeZ(ground.header, 7)),
              node: heights[7 * width + 10], sea: api.surfaceAt(ground, api.nodeX(ground.header, 149), 0, 1)};
    ''')
    assert result["near"] == 1 and 0 < result["mid"] < 1 and result["far"] == 0
    assert result["behind"] and not result["over"]
    assert result["height"] == pytest.approx(result["node"], abs=1e-3)
    assert result["sea"] >= 0


def test_a_city_model_comes_back_as_its_ground_and_merged_meshes():
    """The city builder's GLB (cartovox-city-glb.js glbFromModel) read back:
    the ground grid on an even grid of its heights, buildings merged by
    material, districts as pins."""
    script = f'''
      const core = require({json.dumps(str(CORE))});
      import({json.dumps((WEB / "cartovox-city-glb.js").as_uri())}).then(glb => {{
        class Mesh {{ constructor() {{ this.pos = []; this.tris = new Map(); }}
          vertex(x, y, z) {{ this.pos.push(x, y, z); return this.pos.length / 3 - 1; }}
          get empty() {{ return !this.tris.size; }} }}
        const ground = new Mesh();
        // 4 x 3 cells over [-50, 50] x [-30, 30]: the last column clamped short.
        const xs = [-50, -20, 10, 40, 50], zs = [-30, -10, 10, 30];
        for (const z of zs) for (const x of xs) ground.vertex(x, x * 0.1 + z * 0.2, z);
        ground.tris.set(4, [0, 5, 1]);
        const house = (dx) => {{ const m = new Mesh(); m.vertex(dx, 1, 0); m.vertex(dx + 4, 1, 0); m.vertex(dx, 6, 4);
          m.tris.set(0, [0, 1, 2]); m.tris.set(1, [2, 1, 0]); return m; }};
        const bytes = glb.glbFromModel({{name: 'Town', nodes: [{{name: 'Ground', mesh: ground}},
          {{name: 'Districts', children: [{{name: 'Old town', children: [{{name: 'lot 1', mesh: house(0)}}, {{name: 'lot 2', mesh: house(10)}}]}}]}}]}});
        const meshes = core.readGlb(bytes);
        const grid = core.groundFromGrid(meshes.find(m => m.name === 'Ground').positions);
        const merged = core.mergeModels(meshes, {{skip: ['Ground']}});
        const pins = core.districtPins(meshes, grid.header.extent_m);
        process.stdout.write(JSON.stringify({{names: meshes.map(m => m.path.join('/')), header: grid.header,
          corner: grid.heights[0], east: grid.heights[4], centre: core.heightAt(grid, 0, 0),
          merged: merged.map(m => [m.name, m.positions.length / 3, m.index.length]), pins}}));
      }}).catch(error => {{ console.error(error); process.exitCode = 1; }});
    '''
    result = run_node(script)
    assert result["names"] == ["Town/Ground", "Town/Districts/Old town/lot 1", "Town/Districts/Old town/lot 2"]
    assert result["header"]["width"] == 5 and result["header"]["height"] == 4
    assert result["header"]["extent_m"] == [100, 60]
    assert result["corner"] == pytest.approx(-5 - 6) and result["east"] == pytest.approx(5 - 6)
    assert result["centre"] == pytest.approx(0, abs=1e-6)
    assert result["merged"] == [["Facade", 6, 6], ["Roof, tiled", 6, 6]]
    assert len(result["pins"]) == 1 and result["pins"][0]["name"] == "Old town"
    assert 0.5 < result["pins"][0]["fx"] < 0.65


def _ground(cols=40, rows=30):
    ys, xs = np.mgrid[0:rows, 0:cols]
    elevation = (xs * 10.0 - 100.0).astype(np.float32)
    land = elevation > 0
    water = np.zeros_like(land)
    water[10:12, 25:28] = True
    return Ground(name="Testland", scope="region", elevation=elevation, land=land, cell_m=500.0,
                  water=water, frame={"lat0": -33.5, "lon0": 10.0})


def test_the_ground_is_packed_on_nodes_spanning_the_frame_edge_to_edge():
    body = flythrough.payload(_ground(), 17, 21.0)
    assert body[:4] == b"CVXT"
    length = struct.unpack("<I", body[4:8])[0]
    header = json.loads(body[8:8 + length])
    assert (8 + length) % 4 == 0
    assert header["width"] == 17 and header["height"] == 13
    assert header["extent_m"] == [20000.0, 15000.0]
    assert header["spacing_m"] == [1250.0, 1250.0]
    assert header["latitude"] == -33.5 and header["axial_tilt_deg"] == 21.0 and not header["flat"]
    count = 17 * 13
    heights = np.frombuffer(body[8 + length:8 + length + 4 * count], dtype="<f4").reshape(13, 17)
    water = np.frombuffer(body[8 + length + 4 * count:], dtype=np.uint8).reshape(13, 17)
    # The edge nodes hold the edge cells; sea below zero, land above.
    assert heights[0, 0] == pytest.approx(-100.0) and heights[0, -1] == pytest.approx(290.0)
    assert (water[:, 0] == flythrough.SEA).all() and (water[:, -1] == flythrough.LAND).all()
    assert (water == flythrough.INLAND).any()
    assert header["min_m"] == pytest.approx(-100.0) and header["max_m"] == pytest.approx(290.0)


def test_a_small_frame_gets_a_node_a_cell_and_the_choices_are_bounded():
    assert flythrough.node_shape(40, 30, 1025) == (41, 31)
    assert flythrough.node_shape(4000, 1000, 1025) == (1025, 257)
    assert flythrough.choose_nodes(None) == 1025
    with pytest.raises(ValueError):
        flythrough.choose_nodes("4000")


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "worlds"
    (root / "world_flying").mkdir(parents=True)
    return root


def test_a_flight_is_a_video_of_its_length_at_its_rate(library):
    spec = animations.prepare(library / "world_flying", library / ".animations", "animation_" + "1" * 32, {
        "kind": "flythrough", "format": "webm", "size": "720p", "fps": 30, "seconds": 2})
    assert (spec.kind, spec.width, spec.options["height"], spec.frames) == ("flythrough", 1280, 720, 60)
    for bad in ({"format": "gif"}, {"size": "square"}, {"fps": 25}, {"seconds": 1}):
        with pytest.raises(ValueError):
            animations.prepare(library / "world_flying", library / ".animations", "animation_" + "2" * 32,
                               {"kind": "flythrough", "format": "mp4", "size": "1080p", "fps": 30, "seconds": 4, **bad})


def test_the_flights_frames_are_encoded_as_they_arrive(library):
    spec = animations.prepare(library / "world_flying", library / ".animations", "animation_" + "3" * 32, {
        "kind": "flythrough", "format": "webm", "size": "720p", "fps": 24, "seconds": 2})
    spec = replace(spec, width=48, frames=6, options={**spec.options, "height": 32})
    animations.open_frames(spec)
    try:
        sender = threading.Thread(target=lambda: [animations.offer_frame(spec.animation_id, i, frame(i))
                                                  for i in range(spec.frames)])
        sender.start()
        result = animations.export_animation(spec)
        sender.join()
    finally:
        animations.close_frames(spec.animation_id)
    assert result["frames"] == 6 and result["animation"].endswith("file=animation.webm")
    info = json.loads((library / ".animations" / spec.animation_id / "animation.json").read_text())
    assert info["kind"] == "flythrough" and info["frames"] == 6


def test_the_route_takes_a_flight_with_or_without_a_world(library):
    registry = JobRegistry()
    context = {"worlds_root": lambda: str(library), "launch": registry.launch}
    for world in ("world_flying", ""):
        response = dispatch_job_route("/api/animations", worlds_root=str(library), body={
            "kind": "flythrough", "world_id": world, "format": "mp4", "size": "720p", "fps": 30,
            "seconds": 2}, context=context)
        # The second waits behind the first: one export job runs at a time.
        assert response.status in (200, 202), response.body
        assert response.body["frames"] == 60 and "axial_tilt_deg" not in response.body
        registry.request_cancel(response.body["world_id"])


def _rivers(body):
    length = struct.unpack("<I", body[4:8])[0]
    header = json.loads(body[8:8 + length])
    count = header["width"] * header["height"]
    at = 8 + length + 5 * count
    at += (-count) % 4
    lines, points = header["rivers"]["lines"], header["rivers"]["points"]
    starts = np.frombuffer(body[at:at + 4 * (lines + 1)], dtype="<u4")
    values = np.frombuffer(body[at + 4 * (lines + 1):], dtype="<f4").reshape(points, 4)
    water = np.frombuffer(body[8 + length + 4 * count:8 + length + 5 * count], dtype=np.uint8)
    return header, starts, values, water


def test_rivers_travel_as_lines_on_the_nodes_and_leave_the_water_nodes_to_the_lakes():
    # A river read from its cells a node apart was a row of dots: it is
    # packed as its line, on the node grid, narrowing to its source, and
    # only the lakes are water nodes.
    ground = _ground()
    lake = np.zeros_like(ground.land)
    lake[20:22, 30:33] = True
    ground = replace(ground, water=ground.water | lake, lake=lake, rivers=[
        {"id": "main", "cols": [12.0, 20.0, 30.0, 39.0], "rows": [5.0, 6.0, 8.0, 9.0],
         "discharge_m3s": 400.0},
        {"id": "trib", "cols": [25.0, 30.0], "rows": [20.0, 8.0], "discharge_m3s": 25.0}])
    header, starts, points, water = _rivers(flythrough.payload(ground, 17, 21.0))
    assert header["rivers"] == {"lines": 2, "points": int(starts[-1])}
    assert starts[0] == 0 and (np.diff(starts) >= 2).all()
    # The largest first; a cell's centre at (col + 0.5) of the frame's
    # 40 cells over its 16 quads.
    main = points[starts[0]:starts[1]]
    assert main[0, :2] == pytest.approx([12.5 * 16 / 40, 5.5 * 12 / 30], abs=1e-4)
    assert main[-1, :2] == pytest.approx([39.5 * 16 / 40, 9.5 * 12 / 30], abs=1e-4)
    # Thinned to two points a node at most.
    assert (np.hypot(*np.diff(main[:, :2], axis=0).T)[:-1] >= 0.5 - 1e-4).all()
    # Its width from its flow (world/city_site.py river_width_m, 80 m),
    # but the largest river at least a quarter of a 500 m cell, and the
    # tributary (25 m3/s, 20 m) a quarter of a cell times the root of its
    # share of that flow.
    assert main[-1, 2] == pytest.approx(flythrough.MAP_WIDTH_SHARE * 500.0)
    assert points[starts[2] - 1, 2] == pytest.approx(flythrough.MAP_WIDTH_SHARE * 500.0 * 0.25)
    lines = flythrough.river_lines(ground.rivers, 40, 30, 17, 13)
    assert lines["points"][lines["starts"][1] - 1, 2] == pytest.approx(80.0)
    # Narrowing to the source; the tributary starts where no line ends,
    # so it narrows too, and both are whole at their mouths.
    assert main[0, 3] == pytest.approx(flythrough.SOURCE_SHARE) and main[-1, 3] == 1.0
    assert points[starts[1], 3] < 1.0 and points[starts[2] - 1, 3] == 1.0
    water = water.reshape(header["height"], header["width"])
    assert (water == flythrough.INLAND).sum() > 0
    # Only the lakes' nodes are water: the river cells' are not.
    plain = flythrough.grid(ground.elevation, ground.land, lake, 17)["water"]
    assert (water == plain).all()


def test_a_ring_river_crossing_the_seam_is_one_line():
    lines = flythrough.river_lines([{"cols": [37.0, 39.0, 1.0, 3.0], "rows": [5.0, 5.0, 5.0, 5.0],
                                     "discharge_m3s": 9.0}], 40, 30, 41, 31, wrap=True)
    x = lines["points"][:, 0]
    # Unwrapped past the seam, not jumping back across the whole ring.
    assert (np.diff(x) > 0).all() and x[-1] == pytest.approx(43.5)


def test_a_flat_world_draws_its_reaches_from_source_to_mouth(tmp_path):
    # A flat world's rivers are its reaches (world/flat_atlas.py), from
    # its receivers and flows, eased; a confluence does not narrow.
    rows, cols = 6, 8
    river = np.zeros((rows, cols), dtype=bool)
    down = np.full(rows * cols, -1, dtype=np.int32)
    flow = np.zeros(rows * cols, dtype=np.float32)
    for c in range(1, 6):
        river[2, c] = True
        down[2 * cols + c] = 2 * cols + c + 1
        flow[2 * cols + c] = 10.0 * c
    river[0, 3] = river[1, 3] = True
    down[0 * cols + 3], down[1 * cols + 3] = 1 * cols + 3, 2 * cols + 3
    np.savez(tmp_path / "world_data.npz", channel_receiver=down, discharge_mean_m3s=flow)
    reaches = flythrough.flat_rivers(str(tmp_path), river)
    assert len(reaches) == 3
    lines = flythrough.river_lines(reaches, cols, rows, cols + 1, rows + 1)
    # The main stem runs on through the confluence as one line, from its
    # source (2, 1) to the mouth cell (2, 6); the tributary ends on it.
    assert lines["starts"].tolist() == [0, lines["starts"][1], lines["starts"][2]]
    main = lines["points"][:lines["starts"][1]]
    trib = lines["points"][lines["starts"][1]:]
    assert main[0, :2] == pytest.approx([1.5, 2.5]) and main[-1, :2] == pytest.approx([6.5, 2.5])
    assert trib[0, :2] == pytest.approx([3.5, 0.5]) and trib[-1, :2] == pytest.approx([3.5, 2.5])
    # Both start at sources, so both narrow to them.
    assert main[0, 3] < 1.0 and trib[0, 3] < 1.0


def test_rivers_are_cut_by_chunk_and_lie_on_the_ground_as_drawn():
    # web/flythrough-core.js cuts each river at the chunks' edges, samples
    # it every half a step and lays it on the finest ground, so the pieces
    # meet at one point at one height whatever step each chunk is drawn
    # at; where its chunk's own facets stand higher, `lack` says by how
    # much (the shader draws it that much nearer the eye). Far off it
    # keeps the larger ones.
    result = run_commonjs(CORE, GROUND + r'''
      const xs = [], points = [];
      for (let n = 0; n <= 60; n++) points.push(10 + n * 2, 20 + n * 0.9 + 3 * Math.sin(n / 4), 30 + n, n < 4 ? 0.15 + 0.2 * n : 1);
      points.push(60, 5, 12, 0.15, 60, 30, 12, 1);
      ground.rivers = { starts: Uint32Array.from([0, 61, 63]), points: Float32Array.from(points) };
      const index = api.riverIndex(ground);
      const out = { lines: index.lines, floor16: api.riverFloor(index, 16), floor1: api.riverFloor(index, 1) };
      const chunks = api.chunkLayout(width, height);
      const ends = [];
      let under = 0, samples = 0;
      for (const chunk of chunks) {
        for (const step of [1, 4]) {
          const height = (i, j) => api.drawnAt(ground, chunk, step, i, j).height + 2;
          const built = api.buildRivers(index, chunk, step, { height });
          if (!built) continue;
          const p = built.positions;
          for (let v = 0; v < p.length / 3; v++) {
            const i = (p[3 * v] + ground.header.extent_m[0] / 2) / 90, j = (p[3 * v + 2] + ground.header.extent_m[1] / 2) / 110;
            under = Math.max(under, height(i, j) - p[3 * v + 1] - built.lack[v]);
            if (i < chunk.x0 - 1e-6 || i > chunk.x1 + 1e-6 || j < chunk.y0 - 1e-6 || j > chunk.y1 + 1e-6) out.outside = true;
            // Level, across the line: 1 long, longer at a bend.
            const a = built.normals, long = Math.hypot(a[3 * v], a[3 * v + 2]);
            if (long < 1 - 1e-5 || long > 2.5 + 1e-5 || a[3 * v + 1] !== 0) out.aside = true;
          }
          if (step === (chunk.cx % 2 ? 4 : 1)) {
            if (step === 1) samples += p.length / 6;
            for (let v = 0; v < p.length / 3; v += 2) {
              const i = (p[3 * v] + ground.header.extent_m[0] / 2) / 90;
              if (Math.abs(i - chunk.x1) < 1e-6 || Math.abs(i - chunk.x0) < 1e-6) ends.push([i, p[3 * v + 2], built.normals[3 * v], built.normals[3 * v + 2], p[3 * v + 1]]);
            }
          }
        }
      }
      out.under = under; out.samples = samples; out.ends = ends;
      const far = api.buildRivers(index, chunks[0], 16, { least: out.floor16 });
      out.farLines = far ? new Set(Array.from(far.half)).size : 0;
      return out;
    ''')
    assert result["lines"] == 2 and not result.get("outside") and not result.get("aside")
    assert result["under"] <= 1e-3
    # About two samples a node along the main line (about 2.3 nodes a segment).
    assert result["samples"] > 60 * 2.3 * 2 * 0.9 * 0.3
    # Where the line leaves one chunk it enters the next at the same point,
    # pointing the same way.
    ends = result["ends"]
    for a in ends:
        twins = [b for b in ends if b is not a and abs(b[0] - a[0]) < 1e-6 and abs(b[1] - a[1]) < 1e-3]
        assert twins and all(abs(b[2] - a[2]) < 1e-4 and abs(b[3] - a[3]) < 1e-4 for b in twins)
        assert all(abs(b[4] - a[4]) < 1e-3 for b in twins)
    assert result["floor1"] == 0 and result["floor16"] > 12


def test_a_flat_ground_carries_its_river_cells_after_its_lines():
    # A flat world's map pictures paint its river cells; the viewer takes
    # them out of the picture it lays on the ground (the lines are the
    # rivers), so they travel a bit a cell after the lines.
    cells = np.zeros((30, 40), dtype=bool)
    cells[5, 3:29] = True
    cells[29, 39] = True
    lines = flythrough.river_lines([{"cols": [3.0, 28.0], "rows": [5.0, 5.0], "discharge_m3s": 9.0}],
                                   40, 30, 17, 13)
    heights = np.zeros((13, 17), dtype=np.float32)
    lakes = np.zeros_like(cells)
    lakes[20:23, 10:14] = True
    sea = np.zeros_like(cells)
    sea[25:, :8] = True
    body = flythrough._pack({"width": 17, "height": 13}, heights, np.zeros((13, 17), np.uint8), lines,
                            cells, lakes, sea)
    header, starts, points, _water = _rivers(body[:len(body) - 450])
    assert header["river_cells"] == [40, 30]
    # The river cells, the lake cells, then the sea's.
    bits = np.unpackbits(np.frombuffer(body[-450:], dtype=np.uint8), bitorder="little").reshape(3, 30, 40)
    assert (bits[0] == cells).all() and (bits[1] == lakes).all() and (bits[2] == sea).all()
    # Without lines there are none to take out.
    plain = flythrough._pack({"width": 17, "height": 13}, heights, np.zeros((13, 17), np.uint8), None, cells)
    assert b"river_cells" not in plain


def test_a_flat_worlds_picture_gives_its_water_cells_back_to_the_ground():
    # A flat world's map picture paints its river and lake cells in the
    # river's ink (world/flat_world.py RIVER_RGB) and its sea in its
    # depths, cells whole and bled further where scaled smoothly; under
    # the ribbons and the water's own smooth shores they read as a second
    # river and a blue fringe, so the viewer paints them as the ground
    # beside them, with the water the scaling mixed into that ground taken
    # out.
    result = run_commonjs(CORE, r'''
      const cw = 12, ch = 8, scale = 5, width = cw * scale, height = ch * scale;
      const ink = [52, 110, 184], land = [120, 160, 90], deep = [30, 70, 140], lake = 5 * cw + 9;
      const isSea = k => Math.floor(k / cw) >= 6 && k % cw <= 3;
      const cellColour = k => isSea(k) ? deep : (Math.floor(k / cw) === 3 && k % cw >= 2 && k % cw <= 7) || k === lake ? ink : land;
      const out = {};
      for (const blocky of [true, false]) {
        const rgba = new Uint8ClampedArray(width * height * 4);
        for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
          let colour;
          if (blocky) colour = cellColour(Math.floor(y / scale) * cw + Math.floor(x / scale));
          else {
            // Bilinear between the cells' centres, as the saved relief is.
            const fx = Math.max(0, Math.min(cw - 1, (x + 0.5) / scale - 0.5)), fy = Math.max(0, Math.min(ch - 1, (y + 0.5) / scale - 0.5));
            const c0 = Math.min(cw - 2, Math.floor(fx)), r0 = Math.min(ch - 2, Math.floor(fy)), u = fx - c0, v = fy - r0;
            colour = [0, 1, 2].map(n => cellColour(r0 * cw + c0)[n] * (1 - u) * (1 - v) + cellColour(r0 * cw + c0 + 1)[n] * u * (1 - v)
              + cellColour((r0 + 1) * cw + c0)[n] * (1 - u) * v + cellColour((r0 + 1) * cw + c0 + 1)[n] * u * v);
          }
          rgba.set([...colour, 255], 4 * (y * width + x));
        }
        const bits = new Uint8Array(Math.ceil(cw * ch / 8));
        const flag = k => { bits[k >> 3] |= 1 << (k & 7); };
        for (let c = 2; c <= 7; c++) flag(3 * cw + c);
        flag(1 * cw + 1);  // a river cell the picture does not ink
        const lakes = new Uint8Array(bits.length);
        lakes[lake >> 3] |= 1 << (lake & 7);
        const sea = new Uint8Array(bits.length);
        for (let k = 0; k < cw * ch; k++) if (isSea(k)) sea[k >> 3] |= 1 << (k & 7);
        const changed = api.unpaintWater(rgba, width, height, { width: cw, height: ch, rivers: bits, lakes, sea });
        const px = (x, y) => Array.from(rgba.slice(4 * (y * width + x), 4 * (y * width + x) + 3));
        let blue = 0;
        for (let y = 2 * scale; y < 5 * scale; y++) for (let x = 0; x < 9 * scale; x++) {
          const [r, g, b] = px(x, y);
          blue = Math.max(blue, b - g);
        }
        // The land's pixels by the lake and the sea, and the sea's (its
        // coast the map's); under the lake's surface its own colour stays.
        const under = (x, y) => Math.floor(y / scale) * cw + Math.floor(x / scale) === lake;
        let shore = 0;
        for (let y = 4 * scale; y < height; y++) for (let x = 0; x < 11 * scale; x++) {
          if (!under(x, y)) shore = Math.max(shore, ...px(x, y).map((value, n) => Math.abs(value - land[n])));
        }
        out[blocky ? 'blocky' : 'smooth'] = { changed, blue, shore, still: px(1 * scale + 2, 1 * scale + 2),
          lake: px(9 * scale + 2, 5 * scale + 2), sea: px(1 * scale + 2, 7 * scale + 2) };
      }
      return out;
    ''')
    for row in result.values():
        assert row["changed"] == 16
        # No ink left where the river and the sea were, nor bled round
        # them or the lake: the land's own colour.
        assert row["blue"] <= 0 and row["shore"] <= 1
        assert row["still"] == [120, 160, 90]
    # Under the lake's surface, its own colour.
    assert result["blocky"]["lake"] == [52, 110, 184]


def test_lake_water_reaches_every_node_touching_a_lake_cell():
    # Nodes stand on the cells' corners (a frame of n cells has n + 1);
    # read from the nearest cell (a tie rounds to even), a lake's nodes
    # fell half a cell short of its painted cells on alternate sides, so
    # its blue showed past the water's shore.
    lake = np.zeros((6, 8), dtype=bool)
    lake[2:4, 3:5] = True
    reach = flythrough.touching(lake, 9, 7)
    assert reach.sum() == 9 and reach[2:5, 3:6].all()
    land = np.ones((6, 8), dtype=bool)
    spread = flythrough.grid(np.ones((6, 8)), land, lake, 9, spread=True)["water"]
    assert ((spread == flythrough.INLAND) == reach).all()
    # The sea keeps the map's coast: an island of one cell still stands.
    coast = np.zeros((6, 8), dtype=bool)
    coast[2, 2] = True
    island = flythrough.grid(np.ones((6, 8)), coast, None, 9, spread=True)["water"]
    assert (island == flythrough.LAND).sum() == 4
    # Round a ring the first and last columns are one meridian.
    edge = np.zeros((6, 8), dtype=bool)
    edge[2, 7] = True
    ring = flythrough.touching(edge, 9, 7, wrap=True)
    assert ring[2, 0] and ring[2, 8] and ring[2, 7]
