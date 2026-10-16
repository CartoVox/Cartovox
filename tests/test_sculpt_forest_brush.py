"""The Forest and Clearing brushes paint where trees grow, not where the
ground is.

The tester asked for forest generation "in the world brief and also in
sculpt if it makes sense". The brief half is ``forest_cover``; the brushes
are ordinary stroke records that ride the pending list, undo and the rebuild,
and become a per-cell multiplier on ``forest_cover`` that ``classify`` reads.
They never move a cell of elevation, so the live terrain shows nothing and
the trees appear in Quick look and after Apply.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from test_forest_cover import FOREST, _world as _biome_world
from world.biomes import BIOME_INDEX, classify
from world.config import CONFIG, apply_dict_overrides
from world.override import apply_elevation_nudges
from world.sculpt_stroke import (
    CLEARING_FLOOR, FOREST_GAIN, apply_stroke, combine_woodland, stroke_mask,
    woodland_from_strokes,
)
from world.sphere import Grid


def _stroke(tool, lon=0.0, **extra):
    """A meridional stroke down the 48 x 24 biome world at ``lon``."""
    op = {"id": f"edit_{tool}", "mode": "stroke", "tool": tool, "radius_km": 1500,
          "hardness": 0.5, "strength": 1.0, "enabled": True,
          "path": [{"lat": -40, "lon": lon}, {"lat": 40, "lon": lon}]}
    op.update(extra)
    return op


def test_the_woodland_field_rises_under_a_forest_and_falls_under_a_clearing():
    grid = Grid(48, 24, 6371.0)
    assert woodland_from_strokes(grid, []) is None
    assert woodland_from_strokes(grid, [dict(_stroke("raise"), delta_m=300)]) is None

    forest = woodland_from_strokes(grid, [_stroke("forest")])
    clearing = woodland_from_strokes(grid, [_stroke("clearing")])
    under = stroke_mask(grid, _stroke("forest"))
    assert forest.shape == (24, 48) and under.any()
    assert forest[under].max() == pytest.approx(FOREST_GAIN)
    assert clearing[under].min() == pytest.approx(CLEARING_FLOOR)
    assert np.all(forest[~under] == 1.0) and np.all(clearing[~under] == 1.0)
    assert np.all(forest >= 1.0) and np.all(clearing <= 1.0)

    # Half strength goes half way; strokes compose in record order; a
    # disabled record and one aimed at the sea do nothing.
    half = woodland_from_strokes(grid, [_stroke("forest", strength=0.5)])
    assert half[under].max() == pytest.approx(1.0 + (FOREST_GAIN - 1.0) * 0.5)
    both = woodland_from_strokes(grid, [_stroke("forest"), _stroke("clearing")])
    assert np.allclose(both, forest * clearing)
    assert woodland_from_strokes(grid, [_stroke("forest", enabled=False)]) is None
    assert woodland_from_strokes(grid, [_stroke("forest", affect="sea")]) is None
    assert combine_woodland(None, None) is None
    assert np.allclose(combine_woodland(None, forest, clearing), both)


def test_a_forest_stroke_raises_forest_and_canopy_and_the_deserts_stay():
    grid, elev, land, climate, hydro = _biome_world()
    cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0})
    before, canopy_before, _ = classify(grid, cfg, elev, land, climate, hydro)
    # The stroke runs down the steppe of the rainfall ramp (aridity 0.5 to
    # 1 lies between 146 W and 101 W): dry enough to be open, not desert.
    forest = _stroke("forest", lon=-120.0)
    field = woodland_from_strokes(grid, [forest])
    after, canopy_after, _ = classify(grid, cfg, elev, land, climate, hydro,
                                      woodland=field)
    forested = np.isin(after, FOREST)
    assert forested.mean() > np.isin(before, FOREST).mean()
    assert canopy_after.mean() > canopy_before.mean()
    desert = np.isin(before, [BIOME_INDEX[key] for key in
                              ("hot_desert", "cold_desert", "polar_desert")])
    assert desert.any()
    assert np.array_equal(after[desert], before[desert]), "deserts are never touched"
    # Cells the stroke never reached are exactly as they were.
    untouched = ~stroke_mask(grid, forest)
    assert np.array_equal(after[untouched], before[untouched])

    # A clearing through forest the climate only just carries opens it.
    cleared, canopy_cleared, _ = classify(
        grid, cfg, elev, land, climate, hydro,
        woodland=woodland_from_strokes(grid, [_stroke("clearing", lon=20.0)]))
    assert np.isin(cleared, FOREST).mean() < np.isin(before, FOREST).mean()
    assert canopy_cleared.mean() < canopy_before.mean()


def test_forest_and_clearing_move_no_ground():
    grid = Grid(48, 24, 6371.0)
    rng = np.random.default_rng(3)
    elevation = rng.normal(0.0, 500.0, size=(24, 48))
    out = elevation.copy()
    apply_stroke(grid, out, _stroke("forest"))
    apply_stroke(grid, out, _stroke("clearing", keep_coast=True, affect="land"))
    assert np.array_equal(out, elevation)
    rebuilt = apply_elevation_nudges(
        grid, elevation.copy(), [_stroke("forest"), _stroke("clearing")])
    assert np.array_equal(rebuilt, elevation)
    # And yet the mask names the footprint, so a partial rebuild knows the
    # biomes there are the ones that change.
    assert stroke_mask(grid, _stroke("forest")).any()


def test_quick_look_shows_the_painted_forest(tmp_path):
    from world import quick_look as ql
    height, width = 72, 144
    rows, cols = np.mgrid[0:height, 0:width]
    elevation = np.full((height, width), -3500.0)
    # The wide continent the quick look used to dry out in the middle
    # (tests/test_sculpt_quick_look.py): the painted forest must show there.
    continent = ((rows - 36) / 18.0) ** 2 + ((cols - 72) / 40.0) ** 2 < 1.0
    elevation[continent] = 300.0
    np.savez_compressed(os.path.join(tmp_path, "world_data.npz"),
                        elevation=elevation.astype(np.float32))
    with open(os.path.join(tmp_path, "world_config.json"), "w") as handle:
        json.dump({"radius_km": 6100.0, "width": width, "height": height}, handle)
    forest = _stroke("forest", radius_km=900,
                     path=[{"lat": -25.0, "lon": 0.0}, {"lat": 25.0, "lon": 0.0}])
    nothing = ql.quick_look(str(tmp_path), "w", [], width=72)
    look = ql.quick_look(str(tmp_path), "w", [forest], width=72)
    assert look["operation_count"] == 1
    assert look["before"] == nothing["before"]
    assert look["after"] != look["before"], "the trees show in the picture"
    assert look["changes"]["land_km2_change"] == 0, "no ground moved"
    cleared = ql.quick_look(str(tmp_path), "w", [forest, _stroke("clearing", radius_km=900,
                            path=forest["path"])], width=72)
    assert cleared["after"] != look["after"]


# --- What the Sculptor shows while forest is painted ------------------------
#
# A tester asked "Is there supposed to be some indication when you brush
# forests on?" The live terrain could not show one: the brush moves no
# ground. The browser now computes the same multiplier on forest_cover the
# rebuild hands the classifier, hatches the land it reaches, and measures
# that land for the status line, the message and the pending list.

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "web" / "sculpt-engine.js"
LIVE = ROOT / "web" / "sculpt-live.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _node(script, payload):
    source = textwrap.dedent(f"""
        const engine = require({json.dumps(ENGINE.as_posix())});
        globalThis.AtlasSculptEngine = engine;
        const {{ LiveSculpt, WOODLAND_MIN_REACH }} = require({json.dumps(LIVE.as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          {textwrap.indent(textwrap.dedent(script), '          ').strip()}
        }});
    """)
    process = subprocess.run([NODE, "-e", source], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=120)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def _terrain(width=120, height=60, seed=5):
    """Land in the west, sea in the east: a woodland stroke across the coast
    asks for trees on only part of its reach."""
    grid = Grid(width, height, 6371.0)
    rng = np.random.default_rng(seed)
    elevation = (np.where(grid.lon2d < 0.0, 400.0, -2500.0)
                 + rng.normal(0.0, 30.0, (height, width)))
    return grid, elevation


WOODLAND_RECORDS = [
    _stroke("forest", radius_km=900, hardness=0.3, pressure="both",
            path=[{"lat": -20, "lon": -90}, {"lat": 10, "lon": -40, "p": 0.6},
                  {"lat": 25, "lon": 20}]),
    _stroke("clearing", lon=-60.0, radius_km=700, strength=0.6),
    _stroke("forest", lon=-120.0, enabled=False),
    _stroke("forest", lon=-150.0, affect="sea"),
    _stroke("raise", lon=-100.0, delta_m=500),
    _stroke("forest", fill="polygon", path=[
        {"lat": 30, "lon": -170}, {"lat": 30, "lon": -140}, {"lat": 50, "lon": -150}]),
]


@needs_node
def test_the_browser_woodland_field_is_the_rebuilds():
    grid, _ = _terrain()
    expected = woodland_from_strokes(grid, WOODLAND_RECORDS)
    actual = _node("""
        const grid = engine.createGrid(data.w, data.h, data.radius);
        const field = engine.woodlandField(grid, data.ops);
        const none = engine.woodlandField(grid, data.none);
        process.stdout.write(JSON.stringify({ field: Array.from(field), none }));
    """, {"w": grid.w, "h": grid.h, "radius": grid.radius_km, "ops": WOODLAND_RECORDS,
          "none": [_stroke("raise", delta_m=300), _stroke("forest", enabled=False)]})
    field = np.array(actual["field"]).reshape(grid.h, grid.w)
    assert actual["none"] is None
    assert float(np.abs(field - expected).max()) < 1e-9
    # All three kinds are in it: planted, cleared and a filled polygon.
    assert field.max() > 1.5 and field.min() < 0.8


@needs_node
def test_painting_forest_hatches_the_land_it_reaches_and_moves_no_ground():
    grid, elevation = _terrain()
    template = {"mode": "stroke", "tool": "forest", "radius_km": 800,
                "hardness": 0.35, "strength": 1.0}
    # West to east across the coast at 0 degrees.
    nodes = [{"lat": -10 + i, "lon": -60 + i * 6} for i in range(16)]
    result = _node("""
        const header = { width: data.w, height: data.h, radius_km: data.radius, protections: [] };
        const live = new LiveSculpt({ engine });
        live.adopt(header, Float64Array.from(data.elevation));
        const bare = new LiveSculpt({ engine });
        bare.adopt(header, Float64Array.from(data.elevation));
        bare.colourRows(0, data.h - 1);
        live.beginStroke(data.template);
        for (const node of data.nodes.slice(0, 8)) live.addNode(node);
        const during = live.summary();
        live.colour = null;
        live.colourRows(0, data.h - 1);
        const duringColour = Array.from(live.colour);
        for (const node of data.nodes.slice(8)) live.addNode(node);
        const record = live.endStroke();
        record.id = 'edit_forest';
        live.adoptId(record);
        live.summaryCache = null;
        const after = live.summary();
        live.colour = null;
        live.colourRows(0, data.h - 1);
        // The pending list's own measure, and the same stroke out at sea.
        const sea = { ...record, id: 'edit_sea',
          path: [{ lat: 0, lon: 120 }, { lat: 10, lon: 150 }] };
        // A replay (Undo, Hide) rebuilds the same field from the records.
        const replay = new LiveSculpt({ engine });
        replay.adopt(header, Float64Array.from(data.elevation));
        replay.setOperations([record]);
        process.stdout.write(JSON.stringify({
          during, after, record,
          area: live.woodlandAreaKm2(record), seaArea: live.woodlandAreaKm2(sea),
          notReady: new LiveSculpt({ engine }).woodlandAreaKm2(record),
          field: Array.from(live.current()), woodland: Array.from(live.woodland),
          replay: Array.from(replay.woodland),
          colour: Array.from(live.colour), bare: Array.from(bare.colour), duringColour,
          minReach: WOODLAND_MIN_REACH,
        }));
    """, {"w": grid.w, "h": grid.h, "radius": grid.radius_km,
          "elevation": elevation.ravel().tolist(), "template": template, "nodes": nodes})

    record = result["record"]
    assert record["tool"] == "forest" and len(record["path"]) == 16
    # No ground moves, and the terrain summary says so.
    assert np.array_equal(np.array(result["field"]).reshape(grid.h, grid.w), elevation)
    assert result["after"]["affected_cells"] == 0
    # The woodland the author watched is the rebuild's, and a replay agrees.
    expected = woodland_from_strokes(grid, [record])
    woodland = np.array(result["woodland"]).reshape(grid.h, grid.w)
    assert float(np.abs(woodland - expected).max()) < 1e-9
    assert np.allclose(np.array(result["replay"]).reshape(grid.h, grid.w), expected)

    # The counts are of land only: the stroke crosses the coast, and the sea
    # half asks for nothing.
    land = elevation >= 0.0
    share = np.minimum(1.0, (expected - 1.0) / (FOREST_GAIN - 1.0))
    painted = share >= result["minReach"]
    assert (painted & ~land).any(), "the stroke must reach the sea for this test"
    assert result["after"]["forest_cells"] == int((painted & land).sum())
    assert result["after"]["clearing_cells"] == 0
    assert result["after"]["forest_area_km2"] > 0
    assert result["area"] == pytest.approx(result["after"]["forest_area_km2"], rel=0.02)
    assert 0 < result["during"]["stroke_land_km2"] < result["after"]["forest_area_km2"]
    assert result["during"]["forest_cells"] > 0, "the hatch shows while painting"
    assert result["seaArea"] == 0
    assert result["notReady"] is None

    # The hatch is on the land the stroke reaches, and nowhere else.
    colour = np.array(result["colour"]).reshape(grid.h, grid.w, 4)
    bare = np.array(result["bare"]).reshape(grid.h, grid.w, 4)
    during = np.array(result["duringColour"]).reshape(grid.h, grid.w, 4)
    changed = np.any(colour != bare, axis=2)
    tinted = painted & land
    assert changed[tinted].mean() > 0.95
    assert not changed[~land].any(), "sea is never hatched"
    assert not changed[~painted].any()
    # Greener where it is hatched; and it was already there mid-stroke.
    assert (colour[..., 1][tinted] - colour[..., 0][tinted]).mean() > \
        (bare[..., 1][tinted] - bare[..., 0][tinted]).mean()
    assert np.any(during != bare, axis=2).any()


@needs_node
def test_a_clearing_hatches_in_its_own_colour_and_the_change_view_shows_it():
    grid, elevation = _terrain()
    clearing = _stroke("clearing", lon=-60.0, radius_km=900)
    result = _node("""
        const live = new LiveSculpt({ engine });
        live.adopt({ width: data.w, height: data.h, radius_km: data.radius, protections: [] },
                   Float64Array.from(data.elevation));
        live.setOperations(data.ops);
        const summary = live.summary();
        live.setView('change');
        live.colour = null;
        live.colourRows(0, data.h - 1);
        process.stdout.write(JSON.stringify({ summary, change: Array.from(live.colour) }));
    """, {"w": grid.w, "h": grid.h, "radius": grid.radius_km,
          "elevation": elevation.ravel().tolist(), "ops": [clearing]})
    assert result["summary"]["clearing_cells"] > 0
    assert result["summary"]["forest_cells"] == 0
    change = np.array(result["change"]).reshape(grid.h, grid.w, 4)
    under = stroke_mask(grid, clearing) & (elevation >= 0.0)
    # Nothing else moved, so in the Change view the only colour is the hatch
    # -- brown, red over blue -- and only on the land it clears.
    visible = change[..., 3] > 0
    assert visible.any() and not visible[~under].any()
    assert (change[..., 0][visible] > change[..., 2][visible]).all()
