"""The browser's sculpt engine and the rebuild's are the same arithmetic.

The Sculptor paints terrain live under the pointer with `web/sculpt-engine.js`
and the rebuild applies the saved records with
`world.override.apply_elevation_nudges`. If the two ever disagree, the author
watches one landform appear and gets another after a half-hour rebuild --
the exact complaint this engine exists to answer. So every mode is applied
in both languages to the same synthetic world and the fields are compared
cell for cell.

The loops differ on purpose (NumPy sweeps the planet; the browser visits only
the cells a footprint can reach), so agreement is to floating-point noise,
not bit for bit: libm's and V8's trigonometry differ in the last place.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "web" / "sculpt-engine.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")

TOLERANCE_M = 1e-6


def _world(width=180, height=90, seed=11):
    """Continents, a shelf, an abyss and a ridge: every regime a brush meets."""
    grid = Grid(width, height, 6371.0)
    rng = np.random.default_rng(seed)
    lat = grid.lat2d
    lon = grid.lon2d
    elevation = (-3800.0 + 2600.0 * np.cos(lat) ** 2
                 + 1900.0 * np.sin(2.0 * lon) * np.cos(lat)
                 + 900.0 * np.sin(3.0 * lat + lon)
                 + rng.normal(0.0, 60.0, size=lat.shape))
    return grid, elevation


def _browser(grid, elevation, operations, gravity_ms2=None):
    sheet = None
    if getattr(grid, "plane", False):
        from world.sculpt_preview import _runs
        sheet = dict(width_km=grid.width_km, height_km=grid.height_km,
                     wraps=grid.wraps, wraps_y=grid.wraps_y, edge=grid.edge, outside=_runs(~grid.inside))
    payload = json.dumps({
        "sheet": sheet,
        "w": grid.w, "h": grid.h, "radius": grid.radius_km, "gravity": gravity_ms2,
        "elevation": elevation.ravel().tolist(), "operations": operations,
    })
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grid = engine.createGrid(data.w, data.h, data.radius, data.gravity, data.sheet);
          const result = engine.applyOperations(
            grid, Float64Array.from(data.elevation), data.operations);
          process.stdout.write(JSON.stringify(Array.from(result.field)));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return np.array(json.loads(process.stdout)).reshape(grid.h, grid.w)


def _python(grid, elevation, operations, gravity_ms2=None):
    return apply_elevation_nudges(grid, elevation.copy(), operations, gravity_ms2=gravity_ms2)


def _assert_same(operations, width=180, height=90, gravity_ms2=None):
    grid, elevation = _world(width, height)
    expected = _python(grid, elevation, operations, gravity_ms2)
    actual = _browser(grid, elevation, operations, gravity_ms2)
    difference = np.abs(expected - actual)
    worst = np.unravel_index(int(np.argmax(difference)), difference.shape)
    assert float(difference.max()) < TOLERANCE_M, (
        f"browser and engine disagree by {float(difference.max()):.3g} m at "
        f"row {worst[0]}, column {worst[1]}")
    # And the operations did something: agreement on an untouched field
    # would prove nothing.
    assert float(np.abs(expected - elevation).max()) > 1.0


STROKE = {"mode": "stroke", "radius_km": 420, "hardness": 0.3,
          "delta_m": 900, "strength": 0.8,
          "path": [{"lat": 12, "lon": -40}, {"lat": 18, "lon": -20, "p": 0.6},
                   {"lat": 10, "lon": 5}, {"lat": 14, "lon": 30, "p": 0.3}]}


@pytest.mark.parametrize("tool", [
    "raise", "lower", "smooth", "flatten", "noise", "mountains", "coast",
    "land", "sea", "terrace", "cliff", "canyon", "mesa", "weather", "shore"])
def test_every_painted_tool_is_the_same_landform_in_both_engines(tool):
    stroke = dict(STROKE, tool=tool, target_m=250.0 if tool == "land" else
                  (-600.0 if tool == "sea" else 400.0), step_m=300.0,
                  scale_km=900.0 if tool == "noise" else 0.0)
    _assert_same([stroke])


@pytest.mark.parametrize("tool", ["forest", "clearing"])
def test_forest_and_clearing_move_no_ground_in_either_engine(tool):
    """They paint the biomes (woodland_from_strokes), so the field a raise
    stroke leaves is the same with or without them, in both engines."""
    grid, elevation = _world()
    woodland = dict(STROKE, tool=tool, strength=1.0)
    alone = _python(grid, elevation, [woodland])
    assert np.array_equal(alone, elevation)
    assert np.array_equal(_browser(grid, elevation, [woodland]), elevation)
    _assert_same([woodland, dict(STROKE, tool="raise"), woodland])


def test_a_cliff_rises_on_the_same_side_in_both_engines():
    """Both sides, a sharp corner (where the nearest-segment rule decides),
    a flipped stroke under pressure, and a directionless dab."""
    _assert_same([
        dict(STROKE, tool="cliff", delta_m=500,
             path=[{"lat": 10, "lon": -30}, {"lat": 10, "lon": 0},
                   {"lat": 30, "lon": 0}]),
        dict(STROKE, tool="cliff", side="right", pressure="both", delta_m=300,
             path=[{"lat": -20, "lon": 40, "p": 0.5}, {"lat": -10, "lon": 60}]),
        dict(STROKE, tool="cliff", delta_m=250, keep_coast=True,
             path=[{"lat": -40, "lon": -100}]),
    ])


@pytest.mark.parametrize("options", [
    {"affect": "land"}, {"affect": "sea"}, {"keep_coast": True},
    {"pressure": "size"}, {"pressure": "both"}, {"hardness": 1.0},
    {"hardness": 0.0}])
def test_filters_pressure_and_hardness_agree(options):
    _assert_same([dict(STROKE, tool="raise", **options),
                  dict(STROKE, tool="lower", delta_m=1500, **options)])


def test_a_single_dab_and_a_stroke_over_the_pole_and_seam_agree():
    _assert_same([
        dict(STROKE, tool="raise", path=[{"lat": 40, "lon": 70}]),
        dict(STROKE, tool="lower", path=[
            {"lat": 70, "lon": 170}, {"lat": 88, "lon": -175},
            {"lat": 75, "lon": -10}]),
    ])


@pytest.mark.parametrize("mode", [
    {"mode": "delta", "delta_m": 1800},
    {"mode": "delta", "delta_m": -1500, "aspect": 3.5, "bearing_deg": 60},
    {"mode": "island", "delta_m": 1200, "aspect": 2, "bearing_deg": 20,
     "irregularity": 0.6},
    {"mode": "plateau", "delta_m": 900, "aspect": 1.8, "bearing_deg": 45,
     "strength": 0.82},
    {"mode": "basin", "delta_m": -1400, "aspect": 2.4, "strength": 0.84},
    {"mode": "coast", "strength": 0.82},
    {"mode": "flatten", "strength": 0.78},
    {"mode": "smooth", "strength": 0.7},
    {"mode": "roughen", "delta_m": 500, "strength": 0.72},
])
def test_every_shaped_brush_agrees(mode):
    _assert_same([dict({"lat": 20.0, "lon": 10.0, "radius_km": 600}, **mode)])


def test_shaped_brushes_over_a_pole_and_the_seam_agree():
    """Laid out on the ground, a long brush near a pole reaches over it and
    round onto the far meridians; the browser must visit those cells too."""
    _assert_same([
        {"mode": "delta", "lat": 78.0, "lon": 175.0, "radius_km": 600,
         "delta_m": -1500, "aspect": 4.0, "bearing_deg": 10},
        {"mode": "island", "lat": -84.0, "lon": -60.0, "radius_km": 500,
         "delta_m": 1200, "aspect": 2.5, "bearing_deg": 95,
         "irregularity": 0.7},
    ])


@pytest.mark.parametrize("island", [
    {"crisp": True, "aspect": 1.6, "bearing_deg": 35, "irregularity": 0.5},
    {"shape": "ring", "crisp": True, "inner_share": 0.45},
    {"shape": "ring", "aspect": 2.0, "bearing_deg": 80},
    {"shape": "polygon", "crisp": True, "polygon": [
        {"lat": 28, "lon": 0}, {"lat": 28, "lon": 22}, {"lat": 12, "lon": 22},
        {"lat": 12, "lon": 0}]},
    {"shape": "polygon", "polygon": [
        {"lat": 30, "lon": 170}, {"lat": 25, "lon": -170}, {"lat": 10, "lon": -175},
        {"lat": 14, "lon": 175}, {"lat": 20, "lon": 178}]},
    # A Draw canvas Exact shape fill (world/recipe_coasts.py): only its edge.
    {"shape": "polygon", "crisp": True, "ground_drawn": True, "open_sea": True, "polygon": [
        {"lat": 28, "lon": 0}, {"lat": 28, "lon": 22}, {"lat": 12, "lon": 22},
        {"lat": 12, "lon": 0}]},
    {"shape": "polygon", "crisp": True, "ground_drawn": True, "polygon": [
        {"lat": 28, "lon": 0}, {"lat": 28, "lon": 22}, {"lat": 12, "lon": 22},
        {"lat": 12, "lon": 0}]},
    {"shape": "polygon", "crisp": True, "ground_drawn": True, "overwrite": True,
     "overwrite_group": "canvas_drawing", "polygon": [
        {"lat": 28, "lon": 0}, {"lat": 28, "lon": 22}, {"lat": 12, "lon": 22},
        {"lat": 12, "lon": 0}]},
])
def test_an_outlined_island_is_the_same_in_both_engines(island):
    """A crisp island, a ring and a drawn polygon (world/crisp_coasts.py),
    one across the date line."""
    _assert_same([dict({"mode": "island", "lat": 20.0, "lon": 10.0, "radius_km": 700,
                        "delta_m": 1300}, **island)])


def test_ranges_combine_by_their_highest_crest_in_both_engines():
    first = {"mode": "range", "radius_km": 250, "delta_m": 2200,
             "roughness": 0.5,
             "path": [{"lat": 0, "lon": -30}, {"lat": 8, "lon": 0},
                      {"lat": 0, "lon": 30}]}
    second = {"mode": "range", "radius_km": 200, "delta_m": 1800,
              "roughness": 0.3,
              "path": [{"lat": -25, "lon": 0}, {"lat": 8, "lon": 0,
                                                "height_m": 2600},
                       {"lat": 30, "lon": 5}]}
    carved = {"mode": "range", "radius_km": 150, "delta_m": -700,
              "path": [{"lat": -30, "lon": -60}, {"lat": -20, "lon": -40}]}
    _assert_same([first, second, carved])


def test_protection_holds_in_both_engines():
    _assert_same([
        {"mode": "protect", "lat": 10, "lon": 0, "radius_km": 500},
        {"mode": "protect", "protection_scope": "terrain", "lat": -20,
         "lon": 60, "radius_km": 700},
        dict(STROKE, tool="raise", delta_m=2000),
        {"mode": "delta", "lat": -20, "lon": 55, "radius_km": 800,
         "delta_m": 1500},
    ])


@pytest.mark.parametrize("height", [200.0, 1500.0])
def test_levelled_land_is_the_same_plain_in_both_engines(height):
    """"Flatten my generated map so I can add my own elevations": the whole
    of the land levelled, then edits made on the plain, then a kept area
    that holds its saved ground through the levelling."""
    _assert_same([{"mode": "level", "target_m": height}])
    _assert_same([
        {"mode": "protect", "protection_scope": "terrain", "lat": -20,
         "lon": 60, "radius_km": 700},
        dict(STROKE, tool="raise", delta_m=600),
        {"mode": "level", "target_m": height},
        {"mode": "range", "radius_km": 200, "delta_m": 2400,
         "path": [{"lat": 30, "lon": 20}, {"lat": 40, "lon": 50}]},
        dict(STROKE, tool="lower", delta_m=300),
    ], width=360, height=180)


def test_levelling_keeps_the_coast_and_the_sea_and_drains():
    grid, elevation = _world()
    levelled = _python(grid, elevation, [{"mode": "level", "target_m": 200.0}])
    land = elevation > 0.0
    assert np.array_equal(levelled > 0.0, land), "the coastline stays"
    assert np.array_equal(levelled[~land], elevation[~land]), "the sea stays"
    assert float(levelled[land].max()) < 200.0 + 0.02 * float(elevation[land].max()) + 1e-6
    assert float(levelled[land].min()) >= 10.0
    # The plain rises inland, so it is not one height water cannot leave.
    assert float(np.ptp(levelled[land])) > 50.0


@pytest.mark.parametrize("bad", [5.0, 3500.0, "high", float("nan")])
def test_a_level_height_out_of_range_is_refused(bad):
    grid, elevation = _world()
    with pytest.raises(ValueError):
        _python(grid, elevation, [{"mode": "level", "target_m": bad}])


def test_a_long_mixed_sequence_agrees_on_a_finer_grid():
    _assert_same([
        # A shaped Detail brush first: it once clobbered the whole-grid
        # vectors every later brush in the same pass reads.
        {"mode": "roughen", "lat": 5, "lon": -30, "radius_km": 500,
         "delta_m": 600, "strength": 0.7},
        {"mode": "delta", "lat": 0, "lon": 40, "radius_km": 400, "delta_m": 900},
        dict(STROKE, tool="raise"),
        {"mode": "island", "lat": -40, "lon": 120, "radius_km": 350,
         "delta_m": 900, "irregularity": 0.4},
        dict(STROKE, tool="smooth", strength=0.9),
        {"mode": "range", "radius_km": 180, "delta_m": 2400,
         "path": [{"lat": 30, "lon": 90}, {"lat": 45, "lon": 110}]},
        dict(STROKE, tool="terrace", step_m=450),
    ], width=360, height=180)


LIVE = ROOT / "web" / "sculpt-live.js"


def _painted_live(grid, elevation, template, nodes, earlier=()):
    """Paint a stroke point by point through the live layer, as the pointer
    does, and return (final field, the record the stroke produced)."""
    payload = json.dumps({
        "w": grid.w, "h": grid.h, "radius": grid.radius_km,
        "elevation": elevation.ravel().tolist(), "template": template,
        "nodes": nodes, "earlier": list(earlier),
    })
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        globalThis.AtlasSculptEngine = engine;
        const {{ LiveSculpt }} = require({json.dumps(LIVE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const live = new LiveSculpt({{ engine }});
          live.adopt({{ width: data.w, height: data.h, radius_km: data.radius,
                       protections: [] }}, Float64Array.from(data.elevation));
          live.setOperations(data.earlier);
          live.beginStroke(data.template);
          for (const node of data.nodes) live.addNode(node);
          const record = live.endStroke();
          process.stdout.write(JSON.stringify({{
            field: Array.from(live.current()), record }}));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    data = json.loads(process.stdout)
    return np.array(data["field"]).reshape(grid.h, grid.w), data["record"]


@pytest.mark.parametrize("tool", ["raise", "smooth", "mountains", "sea", "cliff", "canyon", "mesa"])
def test_a_stroke_painted_point_by_point_is_the_record_the_rebuild_applies(tool):
    """What the author watches appear is what the saved record rebuilds."""
    grid, elevation = _world()
    template = {"mode": "stroke", "tool": tool, "radius_km": 380,
                "hardness": 0.25, "delta_m": 1200, "strength": 0.9,
                "target_m": -500, "pressure": "both"}
    nodes = [{"lat": 5 + i * 0.7, "lon": -50 + i * 3.1,
              "p": round(0.35 + 0.6 * abs(float(np.sin(i))), 3)}
             for i in range(24)]
    earlier = [{"mode": "island", "lat": 10, "lon": -20, "radius_km": 500,
                "delta_m": 900, "id": "edit_earlierisland"}]
    painted, record = _painted_live(grid, elevation, template, nodes, earlier)
    assert record["mode"] == "stroke" and len(record["path"]) == 24
    assert isinstance(record["detail_seed"], int)
    expected = _python(grid, elevation, earlier + [record])
    assert float(np.abs(expected - painted).max()) < TOLERANCE_M
    assert float(np.abs(expected - elevation).max()) > 1.0


def test_appending_preserve_reaches_back_over_earlier_brushes():
    """Preserve restores the saved ground under every brush, earlier ones too.

    The live layer applies an appended edit on top of the field it holds,
    which is right for every edit but this one: the rebuild gathers all the
    preserve caps first. Appended incrementally, a preserve placed over a
    pending peak left the peak standing on screen.
    """
    grid, elevation = _world()
    peak = {"mode": "mountain", "lat": 0, "lon": 20, "radius_km": 800,
            "delta_m": 2500, "id": "edit_peak"}
    preserve = {"mode": "protect", "protection_scope": "terrain", "lat": 0,
                "lon": 20, "radius_km": 400, "id": "edit_preserve"}
    payload = json.dumps({
        "w": grid.w, "h": grid.h, "radius": grid.radius_km,
        "elevation": elevation.ravel().tolist(), "first": [peak],
        "then": [peak, preserve],
    })
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        globalThis.AtlasSculptEngine = engine;
        const {{ LiveSculpt }} = require({json.dumps(LIVE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const live = new LiveSculpt({{ engine }});
          live.adopt({{ width: data.w, height: data.h, radius_km: data.radius,
                       protections: [] }}, Float64Array.from(data.elevation));
          live.setOperations(data.first);
          live.setOperations(data.then);
          process.stdout.write(JSON.stringify(Array.from(live.current())));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    assert not process.returncode, process.stderr
    live = np.array(json.loads(process.stdout)).reshape(grid.h, grid.w)
    expected = _python(grid, elevation, [peak, preserve])
    assert float(np.abs(expected - live).max()) < TOLERANCE_M
    alone = _python(grid, elevation, [peak])
    assert float(np.abs(alone - expected).max()) > 1.0, "preserve changed nothing"


@pytest.mark.parametrize("text, shape", [
    ("a strait", {"shape": "rect", "lat": 5.0, "lon": 45.0,
                  "lat_span_deg": 40.0, "lon_span_deg": 5.0}),
    ("a strait running east to west", {"shape": "circle", "lat": 10.0,
                                       "lon": 45.0, "radius_km": 1400.0}),
    ("reserve a lowland", {"shape": "circle", "lat": 20.0, "lon": 40.0,
                           "radius_km": 900.0}),
])
def test_a_described_strait_or_lowland_is_the_same_ground_in_both_engines(text, shape):
    # A drawn region's words compile to ordinary stroke records, so the
    # Sculptor's live view of "a strait" is the ground the rebuild cuts.
    from world.region_briefs import terrain_operations
    operations = terrain_operations([dict(shape, id="r", text=text, enabled=True)])
    assert operations and operations[0]["mode"] == "stroke"
    _assert_same(operations)


def test_a_kept_coast_holds_in_both_engines():
    from world.region_briefs import terrain_operations
    kept = terrain_operations([{"id": "k", "shape": "rect", "lat": 10.0,
                                "lon": 0.0, "lat_span_deg": 3.0,
                                "lon_span_deg": 30.0, "enabled": True,
                                "text": "keep this coastline"}])
    assert len(kept) > 1
    _assert_same(kept + [{"lat": 10.0, "lon": 0.0, "radius_km": 1800.0,
                          "mode": "delta", "delta_m": 1200.0, "strength": 0.9}])


POLYGONS = {
    "concave": [{"lat": 30, "lon": -40}, {"lat": 30, "lon": 20}, {"lat": 0, "lon": 20},
                {"lat": 10, "lon": -5}, {"lat": -20, "lon": -10}, {"lat": -25, "lon": -45}],
    "over the date line": [{"lat": 15, "lon": 160}, {"lat": 20, "lon": -165},
                           {"lat": -10, "lon": -170}, {"lat": -15, "lon": 170}],
    "near a pole": [{"lat": 70, "lon": -60}, {"lat": 85, "lon": 0}, {"lat": 72, "lon": 70}],
    "on cell edges": [{"lat": 10, "lon": 10}, {"lat": 10, "lon": 20}, {"lat": 0, "lon": 20},
                      {"lat": 0, "lon": 10}],
}


@pytest.mark.parametrize("name", POLYGONS)
@pytest.mark.parametrize("size", [(180, 90), (1024, 512)])
def test_a_drawn_area_keeps_the_same_cells_in_both_engines(name, size):
    from world.terrain_protection import polygon_mask, protection_polygon
    grid = Grid(*size, 6371.0)
    points = POLYGONS[name]
    expected = np.flatnonzero(polygon_mask(grid, protection_polygon({"polygon": points})))
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        const grid = engine.createGrid({grid.w}, {grid.h}, 6371);
        process.stdout.write(JSON.stringify(engine.capCells(grid, {{polygon: {json.dumps(points)}}})));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=120)
    assert process.returncode == 0, process.stderr
    assert expected.size and sorted(json.loads(process.stdout)) == expected.tolist()


@pytest.mark.parametrize("scope", ["sculpt", "terrain"])
def test_a_drawn_kept_area_holds_in_both_engines(scope):
    _assert_same([
        {"mode": "protect", "protection_scope": scope, "polygon": POLYGONS["concave"],
         "lat": 2.5, "lon": -12.5},
        {"mode": "delta", "lat": 5, "lon": -10, "radius_km": 1500, "delta_m": 1800},
    ])


@pytest.mark.parametrize("tool", [
    "raise", "lower", "smooth", "flatten", "noise", "mountains", "coast",
    "land", "sea", "terrace"])
def test_a_filled_polygon_is_the_same_ground_in_both_engines(tool):
    """A polygon stroke fills the cells a drawn kept area keeps, hard-edged,
    with every brush that moves ground."""
    stroke = dict(STROKE, tool=tool, fill="polygon", path=POLYGONS["concave"],
                  target_m=250.0 if tool == "land" else
                  (-600.0 if tool == "sea" else 400.0), step_m=300.0,
                  scale_km=900.0 if tool == "noise" else 0.0)
    _assert_same([stroke])


@pytest.mark.parametrize("name", ["over the date line", "near a pole"])
def test_a_filled_polygon_over_the_seam_or_near_a_pole_agrees(name):
    _assert_same([dict(STROKE, tool="raise", fill="polygon", path=POLYGONS[name],
                       affect="land", keep_coast=True),
                  dict(STROKE, tool="flatten", fill="polygon", target_m=1200,
                       path=POLYGONS[name])])


def _valley_footprint(width=180, height=90):
    """A winding channel two cells wide, crossing the seam, as a kept valley."""
    from world.terrain_footprint import encode_mask
    mask = np.zeros((height, width), dtype=bool)
    for col in range(-20, 40):
        row = int(height / 2 + 8 * np.sin(col / 6.0))
        mask[row:row + 2, col % width] = True
    return encode_mask(mask)


@pytest.mark.parametrize("scope", ["sculpt", "terrain"])
def test_a_kept_valley_footprint_holds_in_both_engines(scope):
    keep = {"mode": "protect", "protection_scope": scope, "footprint": _valley_footprint(),
            "lat": 0.0, "lon": 20.0, "radius_km": 900.0}
    operations = [
        keep,
        {"mode": "delta", "lat": 2, "lon": 30, "radius_km": 1500, "delta_m": 2000},
        dict(STROKE, tool="raise", delta_m=1500),
    ]
    _assert_same(operations)
    # A footprint is span-encoded at its own resolution and scales to others.
    _assert_same(operations, width=360, height=180)


def test_a_polygon_described_as_kept_ground_is_one_exact_protection():
    from world.region_briefs import terrain_operations
    kept = terrain_operations([{"id": "p", "shape": "polygon", "lat": 0, "lon": 0,
                                "points": POLYGONS["concave"], "enabled": True,
                                "text": "keep this ground as it is"}])
    assert len(kept) == 1 and kept[0]["polygon"] == POLYGONS["concave"]
    assert kept[0]["mode"] == "protect" and kept[0]["protection_scope"] == "terrain"
    _assert_same(kept + [{"lat": 5.0, "lon": -10.0, "radius_km": 1800.0,
                          "mode": "delta", "delta_m": 1200.0, "strength": 0.9}])


@pytest.mark.parametrize("keep", [
    {"lat": 0, "lon": 20, "radius_km": 700},
    {"footprint": _valley_footprint(), "lat": 0.0, "lon": 20.0, "radius_km": 900.0},
    {"polygon": POLYGONS["concave"], "lat": 2.5, "lon": -12.5},
    {"polygon": POLYGONS["over the date line"], "lat": 5, "lon": 177.5},
])
@pytest.mark.parametrize("blend_km", [150, 480])
def test_a_soft_edge_blends_the_same_ground_in_both_engines(keep, blend_km):
    operations = [
        dict(keep, mode="protect", protection_scope="terrain", blend_km=blend_km),
        {"mode": "delta", "lat": keep["lat"], "lon": keep["lon"] + 10, "radius_km": 2200,
         "delta_m": 2500},
        dict(STROKE, tool="raise", delta_m=1500),
    ]
    _assert_same(operations)
    _assert_same(operations, width=360, height=180)


def test_a_soft_edge_eases_the_step_and_leaves_the_kept_ground_alone():
    from world.terrain_protection import polygon_mask, protection_polygon
    grid, elevation = _world(360, 180)
    keep = {"mode": "protect", "protection_scope": "terrain", "polygon": POLYGONS["concave"],
            "lat": 2.5, "lon": -12.5}
    lift = {"mode": "delta", "lat": 2.5, "lon": -12.5, "radius_km": 3000, "delta_m": 2500}
    hard = _python(grid, elevation, [keep, lift])
    soft = _python(grid, elevation, [dict(keep, blend_km=300), lift])
    inside = polygon_mask(grid, protection_polygon(keep))
    assert np.array_equal(hard[inside], elevation[inside]) and np.array_equal(soft[inside], elevation[inside])
    # The step across the edge: the biggest jump between a kept cell and its neighbour.
    def step(field):
        east = np.roll(field, -1, axis=1); east_inside = np.roll(inside, -1, axis=1)
        edge = inside & ~east_inside
        return float(np.abs(east[edge] - field[edge]).max())
    assert step(soft) < step(hard) / 3
    # Far from the edge the lift is untouched.
    near = inside.copy()
    for _ in range(5):          # the band is 3 steps at this size; stay clear of it
        grown = near.copy()
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            grown |= np.roll(np.roll(near, dr, axis=0), dc, axis=1)
        near = grown
    assert np.array_equal(soft[~near], hard[~near])
    assert not np.array_equal(soft[near & ~inside], hard[near & ~inside])


@pytest.mark.parametrize("bad", [
    {"mode": "protect", "protection_scope": "terrain", "lat": 0, "lon": 0, "radius_km": 200, "blend_km": 900},
    {"mode": "protect", "protection_scope": "terrain", "lat": 0, "lon": 0, "radius_km": 200, "blend_km": "wide"},
    {"mode": "protect", "lat": 0, "lon": 0, "radius_km": 200, "blend_km": 100},
])
def test_a_soft_edge_is_checked(bad):
    from world.terrain_protection import validate_sculpt_protection
    with pytest.raises(ValueError):
        validate_sculpt_protection(bad)


# ---------------------------------------------------------------------------
# Built islands (world/built_islands.py): one record, a hard-edged platform
# at its height, held there over every brush before and after it.

BUILT = {"mode": "built_island", "id": "edit_builtparity1", "height_m": 4.0,
         "polygon": [{"lat": 10, "lon": -60}, {"lat": 10, "lon": -40},
                     {"lat": -5, "lon": -40}, {"lat": -2, "lon": -52},
                     {"lat": -8, "lon": -62}]}


@pytest.mark.parametrize("name", ["concave", "over the date line", "near a pole"])
def test_a_built_island_is_the_same_platform_in_both_engines(name):
    island = dict(BUILT, polygon=POLYGONS[name], height_m=6.0)
    _assert_same([
        {"mode": "delta", "lat": 5, "lon": -10, "radius_km": 1500, "delta_m": -900},
        island,
        dict(STROKE, tool="raise", delta_m=1500),
        {"mode": "delta", "lat": 5, "lon": -10, "radius_km": 1500, "delta_m": 2000},
    ])


def test_a_built_island_holds_over_a_preserve_in_both_engines():
    preserve = {"mode": "protect", "protection_scope": "terrain",
                "polygon": POLYGONS["concave"], "lat": 2.5, "lon": -12.5}
    _assert_same([preserve, dict(BUILT, polygon=POLYGONS["concave"]),
                  dict(STROKE, tool="lower", delta_m=800)])


def test_appending_a_built_island_reaches_back_in_the_live_layer():
    """A built island appended after a brush holds its platform over it, as
    the rebuild does: the live layer has to replay, not just append."""
    grid, elevation = _world()
    peak = {"mode": "mountain", "lat": 0, "lon": -50, "radius_km": 900,
            "delta_m": 2500, "id": "edit_peakbefore"}
    island = dict(BUILT)
    payload = json.dumps({
        "w": grid.w, "h": grid.h, "radius": grid.radius_km,
        "elevation": elevation.ravel().tolist(), "first": [peak],
        "then": [peak, island],
    })
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        globalThis.AtlasSculptEngine = engine;
        const {{ LiveSculpt }} = require({json.dumps(LIVE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const live = new LiveSculpt({{ engine }});
          live.adopt({{ width: data.w, height: data.h, radius_km: data.radius,
                       protections: [] }}, Float64Array.from(data.elevation));
          live.setOperations(data.first);
          live.setOperations(data.then);
          process.stdout.write(JSON.stringify(Array.from(live.current())));
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=payload,
                             capture_output=True, text=True, timeout=120)
    assert not process.returncode, process.stderr
    live = np.array(json.loads(process.stdout)).reshape(grid.h, grid.w)
    expected = _python(grid, elevation, [peak, island])
    assert float(np.abs(expected - live).max()) < TOLERANCE_M
    from world.built_islands import island_mask
    assert np.allclose(expected[island_mask(grid, island)], 4.0)


# ---------------------------------------------------------------------------
# Moved islands (world/island_moves.py): one rotation of the sphere, the old
# site sunk to the floor round it and the ground read through the inverse.

MOVE = {"mode": "island_move", "id": "edit_moveparity01",
        "polygon": [{"lat": 22, "lon": 30}, {"lat": 24, "lon": 52}, {"lat": 8, "lon": 60},
                    {"lat": -4, "lon": 48}, {"lat": 2, "lon": 34}],
        "source": {"lat": 10, "lon": 45}}


@pytest.mark.parametrize("target, turn", [
    ({"lat": 12, "lon": 172}, 0.0),      # over the date line
    ({"lat": 74, "lon": -120}, 40.0),    # near a pole
    ({"lat": 90, "lon": 0}, -15.0),      # on the pole
    ({"lat": -10, "lon": -135}, 180.0),  # antipodal, turned round
])
def test_a_moved_island_is_the_same_ground_in_both_engines(target, turn):
    _assert_same([dict(MOVE, target=target, rotation_deg=turn)])


def test_a_moved_island_among_brushes_agrees_on_a_finer_grid():
    _assert_same([
        {"mode": "delta", "lat": 10, "lon": 45, "radius_km": 600, "delta_m": 1200},
        dict(MOVE, target={"lat": -30, "lon": -20}, rotation_deg=25.0),
        dict(STROKE, tool="raise", delta_m=700),
        dict(MOVE, id="edit_moveparity02", target={"lat": 40, "lon": 120}),
    ], width=360, height=180)


@pytest.mark.parametrize("kind,lat,lon,rim_km", [
    ("caldera", 30.0, 20.0, 450.0),     # on high ground
    ("caldera", -50.0, -120.0, 400.0),  # a seamount's summit at sea
    ("impact", 5.0, -60.0, 700.0),      # complex: flat floor, central peak
    ("impact", -35.0, 100.0, 600.0),    # drowned at sea
    ("maar", 40.0, -10.0, 300.0),
])
def test_a_crater_is_the_same_landform_in_both_engines(kind, lat, lon, rim_km):
    from world.craters import REACH
    crater = {"mode": "stroke", "tool": "crater", "crater_kind": kind,
              "depth_share": 0.4, "keep_lake": True,
              "radius_km": rim_km * REACH, "path": [{"lat": lat, "lon": lon}]}
    _assert_same([crater, dict(STROKE, tool="raise"), crater])


@pytest.mark.parametrize("gravity", [1.6, 3.71, 24.8])
def test_an_impact_crater_reads_the_planets_gravity_in_both_engines(gravity):
    """The transition moves with the planet's gravity, and both engines move
    it alike: a complex crater's depth and rim follow it."""
    from world.craters import REACH
    crater = {"mode": "stroke", "tool": "crater", "crater_kind": "impact",
              "radius_km": 700.0 * REACH, "path": [{"lat": 5.0, "lon": -60.0}]}
    _assert_same([crater], gravity_ms2=gravity)
    grid, elevation = _world()
    assert not np.allclose(_python(grid, elevation, [crater], gravity),
                           _python(grid, elevation, [crater]))


def test_the_planets_gravity_moves_no_ground_but_a_craters():
    """Only an impact crater reads the gravity: every other tool, a caldera
    and a maar lay the same bytes on any planet."""
    from world.craters import REACH
    grid, elevation = _world()
    operations = [dict(STROKE, tool=tool) for tool in (
        "raise", "lower", "smooth", "flatten", "noise", "mountains", "coast",
        "land", "sea", "terrace", "cliff", "canyon", "mesa")]
    operations += [{"mode": "stroke", "tool": "crater", "crater_kind": kind,
                    "radius_km": 400.0 * REACH, "path": [{"lat": 30.0, "lon": 20.0}]}
                   for kind in ("caldera", "maar")]
    assert np.array_equal(_python(grid, elevation, operations, 3.71),
                          _python(grid, elevation, operations))


def test_the_browser_snaps_a_caldera_to_the_summit_python_would():
    from world.craters import summit_near
    grid, elevation = _world()
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grid = engine.createGrid(data.w, data.h, data.radius);
          const hit = engine.summitNear(grid, Float64Array.from(data.elevation), 30, 20, 600);
          process.stdout.write(JSON.stringify(hit));
        }});
    """)
    payload = json.dumps({"w": grid.w, "h": grid.h, "radius": grid.radius_km,
                          "elevation": elevation.ravel().tolist()})
    process = subprocess.run([NODE, "-e", source], input=payload, capture_output=True,
                             text=True, timeout=60)
    hit = json.loads(process.stdout)
    lat, lon = np.radians(30.0), np.radians(20.0)
    centre = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    distance = np.arccos(np.clip(np.einsum("ijk,k->ij", grid.xyz, centre), -1, 1)) * grid.radius_km
    row, col = divmod(summit_near(elevation, distance, 600.0), grid.w)
    assert abs(hit["lat"] - grid.lat_deg[row]) < 1e-9
    assert abs(hit["lon"] - grid.lon_deg[col]) < 1e-9


@pytest.mark.parametrize("scope", ["sculpt", "terrain"])
def test_a_kept_area_on_a_moved_island_goes_with_it_in_both_engines(scope):
    kept = {"mode": "protect", "id": "edit_keptparity01", "protection_scope": scope,
            "polygon": [{"lat": 16, "lon": 38}, {"lat": 18, "lon": 50},
                        {"lat": 4, "lon": 52}, {"lat": 2, "lon": 40}]}
    operations = [kept, dict(MOVE, target={"lat": -30, "lon": -20}, rotation_deg=25.0),
                  dict(STROKE, tool="raise", delta_m=700)]
    _assert_same(operations)
    grid, elevation = _world(180, 90)
    moved = _python(grid, elevation, operations)
    from world.terrain_protection import sculpt_protection_mask
    # The old site is let go: it sank with the rest of the island's ground.
    assert moved[sculpt_protection_mask(grid, kept)].max() <= 0.0


def test_an_erode_stroke_is_the_change_the_server_measured_in_both_engines():
    """Erode routes the whole planet's water, which the browser does not
    run: the server measures the stroke after the edits before it
    (sculpt_preview.stroke_change) and the browser adds that change in the
    stroke's place. The field then matches the rebuild's, edits after it
    included."""
    from world.sculpt_preview import stroke_change
    grid, elevation = _world()
    before = [dict(STROKE, tool="raise", id="edit_a")]
    erode = {"mode": "stroke", "tool": "erode", "id": "edit_b", "radius_km": 500,
             "hardness": 0.4, "strength": 1.0,
             "path": [{"lat": 14, "lon": -30}, {"lat": 14, "lon": 10}]}
    after = [dict(STROKE, tool="smooth", id="edit_c")]
    measured = stroke_change(grid, elevation, before + [erode])
    assert measured["cells"] and min(measured["delta_m"]) < -1.0
    operations = before + [dict(erode, measured=measured)] + after
    expected = _python(grid, elevation, before + [erode] + after)
    actual = _browser(grid, elevation, operations)
    assert float(np.abs(expected - actual).max()) < TOLERANCE_M
    # Unmeasured, the browser moves nothing for it; nor for another grid's.
    alone = _browser(grid, elevation, [erode])
    assert float(np.abs(alone - elevation).max()) == 0.0
    elsewhere = dict(erode, measured=dict(measured, grid=[grid.h * 2, grid.w * 2]))
    assert float(np.abs(_browser(grid, elevation, [elsewhere]) - elevation).max()) == 0.0


# ---------------------------------------------------------------------------
# Overwrite (world/crisp_coasts.py, world/sculpt_stroke.OVERWRITE_TOOLS): the
# new land replaces the ground instead of building on it.

@pytest.mark.parametrize("tool, target", [("land", 250.0), ("sea", -600.0)])
def test_an_overwriting_paint_stroke_is_the_same_in_both_engines(tool, target):
    _assert_same([dict(STROKE, tool=tool, target_m=target, overwrite=True),
                  dict(STROKE, tool=tool, target_m=target, overwrite=True, fill="polygon",
                       path=POLYGONS["concave"])])


@pytest.mark.parametrize("island", [
    {"aspect": 2, "bearing_deg": 20, "irregularity": 0.6},
    {"crisp": True, "aspect": 1.6, "bearing_deg": 35},
    {"shape": "ring", "inner_share": 0.45},
    {"shape": "polygon", "crisp": True, "polygon": [
        {"lat": 28, "lon": 0}, {"lat": 28, "lon": 22}, {"lat": 12, "lon": 22},
        {"lat": 12, "lon": 0}]},
    {"shape": "polygon", "polygon": [
        {"lat": 30, "lon": 170}, {"lat": 25, "lon": -170}, {"lat": 10, "lon": -175},
        {"lat": 14, "lon": 175}, {"lat": 20, "lon": 178}]},
])
def test_an_overwriting_island_is_the_same_in_both_engines(island):
    _assert_same([dict({"mode": "island", "lat": 20.0, "lon": 10.0, "radius_km": 700,
                        "delta_m": 1300, "overwrite": True}, **island)])


def test_islands_of_one_drawing_spare_each_other_in_both_engines():
    """Two overwriting islands placed together share a group: the second's
    cleared margin leaves the first standing, in both engines."""
    first = {"mode": "island", "shape": "polygon", "overwrite": True,
             "overwrite_group": "svg_1", "radius_km": 500, "delta_m": 900,
             "lat": 20, "lon": 5, "polygon": [
                 {"lat": 24, "lon": 0}, {"lat": 24, "lon": 9}, {"lat": 16, "lon": 9},
                 {"lat": 16, "lon": 0}]}
    second = dict(first, lon=14, polygon=[
        {"lat": 24, "lon": 10}, {"lat": 24, "lon": 19}, {"lat": 16, "lon": 19},
        {"lat": 16, "lon": 10}])
    _assert_same([first, second])


@pytest.mark.parametrize("land_outside", [False, True])
def test_drawn_water_cut_and_its_bank_match_the_rebuild(land_outside):
    op = {"mode": "cut_water", "crisp": True, "ground_drawn": True, "shape": "polygon",
          "surrounding_land": land_outside, "lat": 20, "lon": 10, "radius_km": 1200,
          "polygon": [{"lat": 28, "lon": 0}, {"lat": 28, "lon": 22},
                      {"lat": 12, "lon": 22}, {"lat": 12, "lon": 0}]}
    _assert_same([op])


@pytest.mark.parametrize("edge", ["ring", "torus", "sea", "wrap"])
def test_sheet_brush_is_round_at_the_rim_and_middle_and_follows_the_pointer(edge):
    from world.planar_grid import PlanarGrid, TorusGrid
    grid = (TorusGrid(240, 60, 1200 / np.pi, 300 / np.pi) if edge == "torus"
            else PlanarGrid(240, 60, 10, edge=edge))
    elevation = np.zeros((grid.h, grid.w))
    for lat in (0, 66):
        op = dict(STROKE, tool="raise", radius_km=60, path=[dict(lat=lat, lon=0)])
        expected = _python(grid, elevation, [op])
        rr, cc = np.nonzero(expected)
        assert len(rr) and np.ptp(rr) == np.ptp(cc) == 11
        np.testing.assert_allclose(_browser(grid, elevation, [op]), expected, atol=TOLERANCE_M, rtol=0)
    for op in [
        dict(STROKE, tool="raise", radius_km=55, pressure='both',
             path=[dict(lat=68, lon=176), dict(lat=74, lon=-165, p=.75)]),
        dict(STROKE, tool="lower", radius_km=65, path=[dict(lat=87, lon=0)]),
        dict(STROKE, tool="stamp", stamp_shape="volcano", bearing_deg=33, radius_km=75,
             path=[dict(lat=63, lon=177)]),
        dict(STROKE, tool="mountains", radius_km=75, detail_seed=11, path=[dict(lat=63, lon=177)]),
        dict(mode="range", radius_km=55, delta_m=1200, detail_seed=11,
             path=[dict(lat=68, lon=176), dict(lat=74, lon=-165)]),
        dict(mode="delta", lat=67, lon=170, radius_km=70, aspect=1.75, bearing_deg=68, delta_m=540),
    ]:
        expected = _python(grid, elevation, [op])
        np.testing.assert_allclose(_browser(grid, elevation, [op]), expected, atol=TOLERANCE_M, rtol=0)
        if op.get('tool') == 'raise':
            assert bool(expected[:, 0].any()) == grid.wraps
            assert bool(expected[:, grid.w // 2].any()) != grid.wraps
        if op.get('tool') == 'lower':
            assert bool(expected[-1].any()) == grid.wraps_y


def test_sheet_brush_stops_at_a_cut_out_disc_rim():
    from world.planar_grid import PlanarGrid
    y, x = np.ogrid[-50:50, -50:50]
    inside = np.hypot(y + .5, x + .5) <= 50
    grid = PlanarGrid(100, 100, 10, edge="sea", inside=inside)
    elevation = np.zeros((grid.h, grid.w))
    op = dict(STROKE, tool="raise", radius_km=120, path=[dict(lat=62, lon=122)])
    expected = _python(grid, elevation, [op])
    assert expected[inside].any() and not expected[~inside].any()
    np.testing.assert_allclose(_browser(grid, elevation, [op]), expected, atol=TOLERANCE_M, rtol=0)


@pytest.mark.parametrize("look", ["volcanic", "skerries", "atolls", "fragments"])
@pytest.mark.parametrize("follow", ["arc", "line", "cluster"])
def test_every_archipelago_look_and_follow_is_the_same_family_in_both_engines(look, follow):
    _assert_same([{
        "mode": "archipelago",
        "path": [{"lat": 10, "lon": -30}, {"lat": 16, "lon": -5},
                 {"lat": 12, "lon": 25}],
        "count": 6, "min_size_km": 80, "max_size_km": 180,
        "spacing": 1.1, "follow": follow, "look": look,
        "shelf_amount": 0.7, "seed": 41,
    }])
