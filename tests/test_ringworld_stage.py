"""The ringworld workshop's pictures (web/ringworld-stage.js) agree with the
model: two points picked on a saved globe give the great circle
world/ringworld.py copies, a click for the seam gives the phase that puts
the map's edge there, and the cross-section is drawn to one scale."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests.node_helpers import run_node
from world import ringworld

STAGE = Path(__file__).resolve().parents[1] / "web" / "ringworld-stage.js"


def _stage(script):
    return run_node(f"""
      require({json.dumps(str(STAGE))});
      const api = globalThis.AtlasRingworldStage;
      process.stdout.write(JSON.stringify(({script})(api)));
    """)


def _centreline(cfg, samples=7200):
    width = 7200.0
    x = (np.arange(samples) + 0.5) * width / samples - width / 2
    grid = SimpleNamespace(x2d_km=x[None, :], y2d_km=np.zeros((1, samples)), width_km=width, height_km=1000.0)
    lon, lat = ringworld.globe_coordinates(grid, cfg)
    return np.degrees(lon[0]), np.degrees(lat[0])


def _turn(degrees):
    """An angle's difference from nought, the short way round."""
    return (degrees + 180) % 360 - 180


def _nearest(lons, lats, point):
    phi, lam = np.radians(lats), np.radians(lons)
    p_phi, p_lam = math.radians(point["lat"]), math.radians(point["lon"])
    cosine = np.sin(phi) * math.sin(p_phi) + np.cos(phi) * math.cos(p_phi) * np.cos(lam - p_lam)
    index = int(np.argmax(cosine))
    return index, math.degrees(math.acos(min(1.0, float(cosine[index]))))


PAIRS = [({"lat": -18, "lon": -52}, {"lat": 24, "lon": 48}), ({"lat": 10, "lon": 170}, {"lat": -5, "lon": -170}),
         ({"lat": 60, "lon": 0}, {"lat": -60, "lon": 10}), ({"lat": 0, "lon": 30}, {"lat": 0, "lon": 100}),
         ({"lat": 0, "lon": 100}, {"lat": 0, "lon": 30}), ({"lat": 89, "lon": 45}, {"lat": -30, "lon": -120})]


def test_two_points_give_the_great_circle_the_server_copies():
    circles = _stage(f"api => {json.dumps(PAIRS)}.map(([a, b]) => api.greatCircle(a, b))")
    for (a, b), circle in zip(PAIRS, circles):
        assert 0 <= circle["inclination_deg"] <= 180 and -180 <= circle["node_deg"] <= 180
        cfg = SimpleNamespace(ring_globe_mode="great_circle", ring_globe_phase_deg=0.0,
                              ring_inclination_deg=circle["inclination_deg"], ring_node_deg=circle["node_deg"])
        lons, lats = _centreline(cfg)
        (at_a, off_a), (at_b, off_b) = _nearest(lons, lats, a), _nearest(lons, lats, b)
        # Both points lie on the belt's centreline (to the fields' 0.01 degree) ...
        assert off_a < 0.05 and off_b < 0.05, (a, b, circle)
        # ... and the map's east runs from A toward B, the short way round.
        assert 0 < (at_b - at_a) % lons.size < lons.size / 2, (a, b, circle)
    # One place twice, or two opposite places, has no single circle.
    assert _stage("api => [api.greatCircle({lat: 5, lon: 5}, {lat: 5, lon: 5}),"
                  " api.greatCircle({lat: 20, lon: 40}, {lat: -20, lon: -140})]") == [None, None]


def test_the_picker_draws_the_line_the_fields_set():
    rows = _stage("""api => [[0, 0, 0], [35, -40, 0], [35, -40, 90], [120, 170, 200]].map(
      ([i, node, along]) => api.circlePoint(i, node, along))""")
    for (inclination, node, along), point in zip([(0, 0, 0), (35, -40, 0), (35, -40, 90), (120, 170, 200)], rows):
        cfg = SimpleNamespace(ring_globe_mode="great_circle", ring_globe_phase_deg=0.0,
                              ring_inclination_deg=inclination, ring_node_deg=node)
        lons, lats = _centreline(cfg)
        index, off = _nearest(lons, lats, point)
        assert off < 0.05
        # ``along`` degrees past the node is that far along the map from its middle.
        assert _turn((index + 0.5) / lons.size * 360 - 180 - along) == pytest.approx(0, abs=0.1)


def test_the_picker_belt_edges_match_the_globe_sampler():
    cases = [(0, 0, 12000, 2000, 15, 0), (37, -61, 40000, 17500, -40, 130),
             (130, 175, 40000, 5, 74, -160), (90, 0, 12000, 6000, 0, -90)]
    footprints = _stage(f"api => {json.dumps(cases)}.map(([i, n, l, w, lat, lon]) => "
                        "api.beltFootprint(i, n, w, l, lat, lon))")
    for (inclination, node, length, width, view_lat, view_lon), footprint in zip(cases, footprints):
        across = np.array([1, 0.65, 0, -0.65, -1])[:, None] * width / 2
        along = np.array([-0.5, -0.24, 0, 0.19, 0.5])[None, :] * length
        grid = SimpleNamespace(x2d_km=along, y2d_km=across, width_km=length, height_km=width)
        cfg = SimpleNamespace(ring_globe_mode="great_circle", ring_globe_phase_deg=93,
                              ring_inclination_deg=inclination, ring_node_deg=node)
        lon, lat = ringworld.globe_coordinates(grid, cfg)
        lat0, lon0 = np.radians([view_lat, view_lon])
        west_east = np.cos(lat) * np.sin(lon - lon0)
        meridian = np.cos(lat) * np.cos(lon - lon0)
        north = np.cos(lat0) * np.sin(lat) - np.sin(lat0) * meridian
        depth = np.sin(lat0) * np.sin(lat) + np.cos(lat0) * meridian
        signed = np.stack([west_east, north, depth], axis=-1) @ footprint["normal"]
        assert signed == pytest.approx(np.broadcast_to(np.sin(across * math.tau / length), signed.shape))
        assert abs(signed[[0, -1]]) == pytest.approx(np.full((2, 5), footprint["edge"]))
        assert np.all(abs(signed[1:-1]) < footprint["edge"])


def test_a_seam_click_puts_the_map_edge_on_that_longitude():
    clicks = [0, 75.5, -179, 180, -32.25]
    cases = [(lon, node) for lon in clicks for node in (0, 43.25)]
    phases = _stage(f"api => {json.dumps(cases)}.map(([lon, node]) => "
                    "api.seamPhase({lat: 56, lon}, {mode: 'full_wrap', node, inclination: 81}))")
    for (lon, node), phase in zip(cases, phases):
        assert -180 <= phase <= 180
        cfg = SimpleNamespace(ring_globe_mode="full_wrap", ring_globe_phase_deg=phase,
                              ring_inclination_deg=81, ring_node_deg=node)
        grid = SimpleNamespace(x2d_km=np.array([[-3600.0]]), y2d_km=np.zeros((1, 1)), width_km=7200.0,
                               height_km=1000.0)
        seam, _ = ringworld.globe_coordinates(grid, cfg)
        assert _turn(math.degrees(float(seam[0, 0])) - lon) == pytest.approx(0, abs=1e-9)


def test_a_great_circle_seam_click_uses_the_same_meridian_across_the_belt():
    grid = SimpleNamespace(x2d_km=np.array([[-6000.0]]), y2d_km=np.array([[-1000], [0], [1000]]),
                           width_km=12000.0, height_km=2000.0)
    settings = [(0, 0, -179.8), (37, -61, 124.57), (140, 175, 32.36), (90, 90, 90)]
    cases = []
    for inclination, node, phase in settings:
        cfg = SimpleNamespace(ring_globe_mode="great_circle", ring_globe_phase_deg=phase,
                              ring_inclination_deg=inclination, ring_node_deg=node)
        lons, lats = ringworld.globe_coordinates(grid, cfg)
        clicks = [{"lat": lat, "lon": _turn(lon)} for lat, lon in zip(np.degrees(lats[:, 0]), np.degrees(lons[:, 0]))]
        cases.append([inclination, node, clicks])
    phases = _stage(f"api => {json.dumps(cases)}.map(([inclination, node, clicks]) => "
                    "clicks.map(point => api.seamPhase(point, {mode: 'great_circle', inclination, node})))")
    for (_, _, expected), along in zip(settings, phases):
        assert all(_turn(phase - expected) == pytest.approx(0) for phase in along)
    assert _stage("api => api.seamPhase({lat: 90, lon: 0}, {mode: 'great_circle', inclination: 0, node: 0})") is None


def test_the_cross_section_is_drawn_to_one_scale():
    habitat, ring, tall = _stage("""api => [
      api.sectionGeometry({width_km: 12, radius_km: 4, rim_km: 4, field: false, air_km: 8.4, sea_share: 0.02,
        lamp: {offset_deg: 0, swing_deg: 0}}),
      api.sectionGeometry({width_km: 2000, radius_km: 1909.86, rim_km: 50, field: false, air_km: 8.4, sea_share: 0.02,
        lamp: {offset_deg: 10, swing_deg: 5}}),
      api.sectionGeometry({width_km: 2000, radius_km: 149597870, rim_km: 1000, field: true, air_km: 8.4})]""")
    floor = habitat["right"] - habitat["left"]
    # The habitat's axis is a third of its floor's width above it, and its
    # end walls reach the axis: the cylinder is closed.
    assert (habitat["floorY"] - habitat["axisY"]) / floor == pytest.approx(4 / 12)
    assert habitat["wall"] == pytest.approx(habitat["floorY"] - habitat["axisY"]) and habitat["closed"]
    assert not habitat["broken"] and habitat["sea"] / floor == pytest.approx(0.02)
    # A 2,000 km belt: its 50 km walls and 8.4 km of air at the floor's scale,
    # its axis too far up to draw and so broken off.
    assert ring["broken"] and not ring["closed"]
    assert ring["wall"] / ring["scale"] == pytest.approx(50) and ring["air"] / ring["scale"] == pytest.approx(8.4)
    # The lamp stands R tan(offset) north of the middle, its swing either side.
    middle = (ring["left"] + ring["right"]) / 2
    assert (ring["lamp"]["x"] - middle) / ring["scale"] == pytest.approx(1909.86 * math.tan(math.radians(10)))
    assert ring["lamp"]["from"] < ring["lamp"]["x"] < ring["lamp"]["to"]
    # A field instead of walls has none; a sun-sized radius is broken off.
    assert tall["wall"] == 0 and tall["broken"] and tall["lamp"] is None


def test_the_loupe_and_cutaway_share_the_rim_dimensions_at_one_au():
    result = _stage("""api => {
      const dims = {width_km: 8000, radius_km: 149597870.7, rim_km: 9, holder: 'terraces',
        edge: 'shelves', sea_share: .02, air_km: 8.4, keel_km: .125};
      const profile = api.rimProfile(dims);
      const section = api.sectionGeometry(dims, profile);
      const inset = api.rimInset(profile, section.scale);
      const {mesh} = api.cutawayMesh(profile, dims.radius_km);
      const angle = dims.width_km / (2 * dims.radius_km);
      const middle = (profile.crest - profile.depth - profile.keel) / 2;
      const cap = [];
      for (let i = 0; i < mesh.length; i += 9) {
        // Read positions on the right-hand cut face back into kilometres.
        if (mesh[i + 3] < .99) continue;
        cap.push([mesh[i + 8], mesh[i + 2] * dims.width_km + dims.width_km / 2,
          (mesh[i + 1] * dims.width_km + middle - 2 * dims.radius_km * Math.sin(angle / 2) ** 2) / Math.cos(angle)]);
      }
      return {profile, section, inset, cap};
    }""")
    profile, section, inset = (result[key] for key in ("profile", "section", "inset"))
    assert inset["scale"] > section["scale"]
    assert 12 <= inset["bar"] * inset["scale"] <= 120
    assert inset["scale"] / section["scale"] == pytest.approx(inset["magnification"])
    # The panel fits three scale heights of air over the 9 km wall, and every
    # layer is drawn at the one inset scale: nothing is clamped on its own.
    assert profile["air"] == 8.4 and profile["depth"] == .06
    assert inset["above"] == pytest.approx(8.4 * 3)
    assert inset["scale"] == pytest.approx(min(328 / inset["span"],
      126 / (inset["above"] + profile["depth"] + profile["keel"])))
    assert profile["strips"][:4] == [
        {"kind": "wall", "x0": i * 160, "x1": (i + 1) * 160,
         "top": [9 - i * 2.25] * 2, "bottom": [0, 0]} for i in range(4)]
    assert profile["sea"] == 160 and profile["reach"] == 640
    cap = np.array(result["cap"])
    for strip, kind in zip(profile["strips"], [1, 1, 1, 1, 3, 4]):
        for x, height in zip([strip["x0"], strip["x1"]] * 2, strip["top"] + strip["bottom"]):
            expected = np.array([kind, x, height])
            assert np.any(np.all(np.isclose(cap, expected, atol=0.00025, rtol=0), axis=1))
    keel = cap[cap[:, 0] == 5, 2]
    assert keel.max() == pytest.approx(-.06, abs=1e-6)
    assert np.ptp(keel) == pytest.approx(.125, abs=1e-6)


def test_the_inset_names_walls_air_terrain_seas_and_the_keel_with_model_dimensions():
    labels = run_node(f"""
      globalThis.AtlasFormatting = {{localeString: (value, options) => Number(value).toLocaleString('en-US', options)}};
      globalThis.AtlasInterfaceLanguage = {{t: (key, values) => key.replace(
        /\\{{(\\w+)\\}}/g, (_, name) => values[name] ?? '')}};
      require({json.dumps(str(STAGE))});
      process.stdout.write(JSON.stringify(globalThis.AtlasRingworldStage.layerLabels(
        globalThis.AtlasRingworldStage.rimProfile({{width_km: 12000, radius_km: 1909.86, rim_km: 50,
          holder: 'walls', edge: 'shelves', sea_share: .02, air_km: 8.4, keel_km: 1.25}}))));
    """)
    assert labels == [
        ['wall', 'Rim walls 50 km'],
        ['air', 'Air thins by half every 5.822 km'],
        ['terrain', 'Terrain 60 m deep below the floor'],
        ['sea', 'Rim sea at least 240 km wide'],
        ['shore', 'Shelf 960 km wide, 60 m deep at its outer edge'],
        ['keel', 'Keel 1.25 km thick'],
    ]


def test_the_section_has_no_keel_or_wall_under_a_field_by_default():
    result = _stage("""api => {
      const dims = {width_km: 5, radius_km: 4, rim_km: 2, holder: 'field', field: true, air_km: 8.4};
      return [api.rimProfile(dims), api.rimProfile({...dims, keel_km: 2000})];
    }""")
    plain, with_keel = result
    assert plain["strips"] == with_keel["strips"] == []
    assert plain["keel"] == 0 and with_keel["keel"] == 2000


def test_system_bands_mesh_builds_nested_tilted_rings():
    result = _stage("""api => {
      const rings = [
        {name: 'Inner', radius_km: 2000, width_km: 1200, rim_km: 50, tilt_deg: 0, node_deg: 0},
        {name: 'Primary', radius_km: 4000, width_km: 2000, rim_km: 50, tilt_deg: 35, node_deg: 60},
        {name: 'Outer', radius_km: 6000, width_km: 2400, rim_km: 50, tilt_deg: 0, node_deg: 0},
      ];
      const built = api.systemBandsMesh(rings, 1, 24);
      const kinds = new Set();
      let maxAbsY = 0;
      let finite = true;
      for (let i = 0; i < built.mesh.length; i += 9) {
        for (let k = 0; k < 9; k++) if (!Number.isFinite(built.mesh[i + k])) finite = false;
        maxAbsY = Math.max(maxAbsY, Math.abs(built.mesh[i + 1]));
        kinds.add(built.mesh[i + 8]);
      }
      return {count: built.mesh.length / 9, reach: built.reach, kinds: [...kinds].sort(), maxAbsY, finite};
    }""")
    assert result["finite"] is True
    assert result["count"] > 0
    assert result["reach"] >= 1.0
    # Active ring draws textured floor (0), siblings and rims use 1 and 2.
    assert result["kinds"] == [0, 1, 2]
    # Tilted ring lifts vertices well past a flat band's half-width.
    assert result["maxAbsY"] > 0.35


def test_create_system_presets_match_python_definitions():
    from world import ring_system

    create_js = Path(__file__).resolve().parents[1] / "web" / "ringworld-create.js"
    js_presets = run_node(f"""
      globalThis.window = globalThis;
      require({json.dumps(str(create_js))});
      process.stdout.write(JSON.stringify(globalThis.AtlasRingworldCreate.presets));
    """)
    py_presets = ring_system.preset_definitions()
    assert set(js_presets.keys()) == set(py_presets.keys()) == {"coplanar", "crossed", "roles"}
    for key, py_spec in py_presets.items():
        js_rings = js_presets[key]
        py_rings = py_spec["rings"]
        assert len(js_rings) == len(py_rings), key
        for js_r, py_r in zip(js_rings, py_rings):
            assert js_r["id"] == py_r["id"]
            assert js_r["name"] == py_r["name"]
            assert js_r["role"] == py_r["role"]
            assert js_r["tilt_deg"] == py_r["plane"]["tilt_deg"]
            assert js_r["node_deg"] == py_r["plane"]["node_deg"]
            assert js_r["precession_k"] == py_r["plane"]["precession_k"]
            for field in ("flat_width_km", "flat_height_km", "stellar_irradiance_wm2", "ring_landform", "target_land_fraction"):
                assert js_r["settings"][field] == pytest.approx(py_r["settings"][field])


def test_picker_agrees_with_the_built_belt_on_lengths_edges_and_folds():
    from world.ring_path import BeltPath

    cases = [[50, 0, 0, 0], [15] * 6, [60, 0, 0, 0, 0, 0], [2, -2] * 12]
    for seed in (11, 47, 203):
        cases.append(np.random.default_rng(seed).uniform(-10, 10, size=7).tolist())
    observed = _stage("""api => (%s).map(offsets => {
      const path = api.beltPath(offsets, Math.PI/20);
      return {length: path.length, safe: path.safe, edge: path.point(-0.3, Math.PI/20)};
    })""" % json.dumps(cases))
    for bends, actual in zip(cases, observed):
        try:
            path = BeltPath(bends, math.pi / 20)
        except ValueError as error:
            assert 'fold' in str(error) and not actual['safe']
            continue
        assert actual['safe']
        assert actual['length'] == pytest.approx(path.length, abs=1e-11)
        centre, normal = path.frame(0, math.pi - 0.3)
        edge = np.cos(math.pi/20)*np.array(centre) + np.sin(math.pi/20)*np.array(normal)
        np.testing.assert_allclose(actual['edge'], edge, atol=1e-11)
