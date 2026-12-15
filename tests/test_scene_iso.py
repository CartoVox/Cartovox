"""Isometric scenes: the projection, what stands up, and the order it is drawn in.

The depth order is checked against an exact reference rather than against
expected lists: for a grid of screen points, the piece a reader actually sees
there (the one met highest along the line of sight, `hitHeight`) must be the
last piece drawn over that point. That is the definition of a correct painter's
order, so a sort that merely looks plausible cannot pass it.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import map_objects

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node required")
WEB = Path(__file__).parents[1] / "web"
CATALOG = {"object_symbols": map_objects.SYMBOLS, "object_defaults": map_objects.DEFAULT}

PRELUDE = r"""
const assert = require('node:assert/strict');
const iso = require(process.argv[1] + '/scene-iso.js');
const kit = require(process.argv[1] + '/scene-iso-kit.js');
const catalog = JSON.parse(process.argv[2]);
const D = catalog.object_defaults;
let serial = 0;
const obj = o => ({...D, id: 'o' + (++serial), ...o});
const close = (a, b, e = 1e-9) => assert.ok(Math.abs(a - b) < e, `${a} != ${b}`);
const scene = (objects, extra = {}) => ({appearance: {objects, scene: {columns: 20, cell_size: 5, unit: 'ft',
  canvas: 'square', level: 0, ...(extra.scene || {})}, ...(extra.appearance || {})}});
/* The painter's order is right when, wherever pieces overlap on screen, the
   last one drawn is the one met highest along the line of sight. */
function painterMismatches(units, samples = 90) {
  const ordered = iso.order(units).units, rank = new Map(ordered.map((u, i) => [u, i]));
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const u of ordered) for (const [x, y] of u.hull) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  let bad = 0, checked = 0;
  for (let i = 0; i < samples; i += 1) for (let j = 0; j < samples; j += 1) {
    // Irrational offsets keep samples off shared edges.
    const sx = x0 + (x1 - x0) * (i + 0.5 + 0.1414) / samples, sy = y0 + (y1 - y0) * (j + 0.5 + 0.1732) / samples;
    const hits = ordered.map(u => [u, iso.hitHeight(u, sx, sy)]).filter(([, h]) => h !== null);
    if (hits.length < 2) continue;
    hits.sort((a, b) => b[1] - a[1]);
    if (Math.abs(hits[0][1] - hits[1][1]) < 1e-6) continue;
    checked += 1;
    const last = hits.reduce((a, b) => (rank.get(b[0]) > rank.get(a[0]) ? b : a));
    if (last[0] !== hits[0][0]) bad += 1;
  }
  return {bad, checked};
}
"""


def run(script):
    result = subprocess.run([NODE, "-e", PRELUDE + script, str(WEB), json.dumps(CATALOG)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else None


def test_projection_is_true_two_to_one_dimetric():
    run(r"""
      close(iso.KZ, Math.sqrt(6) / 2);
      // Ground axes land on the 2:1 diagonals; up is straight up.
      assert.deepEqual(iso.project(1, 0, 0), [1, 0.5]);
      assert.deepEqual(iso.project(0, 1, 0), [-1, 0.5]);
      assert.deepEqual(iso.project(0, 0, 1), [0, -iso.KZ]);
      // A 30-degree orthographic camera, scaled by sqrt 2: every axis keeps
      // the length that camera gives it, so a metre up and a metre across
      // are drawn consistently.
      const e = Math.PI / 6;
      close(Math.hypot(...iso.project(1, 0, 0)), Math.SQRT2 * Math.sqrt(0.5 + 0.5 * Math.sin(e) ** 2));
      close(Math.hypot(...iso.project(0, 0, 1)), Math.SQRT2 * Math.cos(e));
      // The view vector is a unit vector toward the viewer, and a step along
      // it lands on the same screen point.
      close(Math.hypot(...iso.VIEW), 1);
      const a = iso.project(3, 4, 5), b = iso.project(3 + iso.VIEW[0], 4 + iso.VIEW[1], 5 + iso.VIEW[2]);
      close(a[0], b[0]); close(a[1], b[1]);
      // The best-lit corner for the plan convention's north-west sun is
      // the south-west one: sun at the viewer's front left.
      assert.equal(iso.bestTurn(315), 3);
      assert.equal(iso.CORNERS[iso.bestTurn(315)], 'south-west');
      assert.equal(iso.CORNERS[iso.bestTurn(225)], 'south-east');
    """)


def test_what_stands_up_is_read_from_how_it_was_drawn_and_named():
    run(r"""
      const role = (o, info) => kit.roleOf({...D, ...o}, info).role + ':' + (kit.roleOf({...D, ...o}, info).prop || '');
      const wall = {closed: true, filled: false}, solid = {closed: true, filled: true}, line = {open: true};
      assert.equal(role({kind: 'rectangle', fill: 'none', height: 10}, wall), 'wall:');
      assert.equal(role({kind: 'path', height: 3}, line), 'wall:');
      assert.equal(role({kind: 'rectangle', height: 3}, solid), 'block:');
      assert.equal(role({kind: 'rectangle'}, solid), 'decal:');
      assert.equal(role({kind: 'rectangle', name: 'Bed frame'}, solid), 'prop:bed');
      assert.equal(role({kind: 'rectangle', name: 'Oak table'}, solid), 'prop:table');
      assert.equal(role({kind: 'rectangle', name: 'Garden soil bed'}, solid), 'decal:');
      assert.equal(role({kind: 'line', name: 'Bench seat seam'}, line), 'decal:');
      assert.equal(role({kind: 'tree'}, solid), 'prop:tree');
      assert.equal(role({kind: 'house', name: 'Mill'}, solid), 'prop:building');
      assert.equal(role({kind: 'door'}, solid), 'door:');
      assert.equal(role({kind: 'rectangle', name: 'Stair flight'}, solid), 'prop:stairs');
      assert.equal(role({kind: 'rectangle', blend: 'erase'}, solid), 'skip:');
    """)


def test_kit_parts_lie_on_their_own_piece_and_the_model_never_edits_the_document():
    run(r"""
      const objects = [
        obj({kind: 'rectangle', name: 'Bed frame', x: 50, y: 50, size: 4, aspect: .6, group: 'g'}),
        obj({kind: 'rectangle', name: 'Bed linen', x: 50, y: 50.5, size: 3.4, aspect: .6, fill: '#ead9b5', group: 'g'}),
        obj({kind: 'rectangle', name: 'Linen pillow', x: 50, y: 48, size: .8, aspect: 1.4, group: 'g'}),
        obj({kind: 'rectangle', name: 'Rug', x: 30, y: 30, size: 6}),
      ];
      const settings = scene(objects), before = JSON.stringify(settings);
      const m = iso.model(settings, catalog);
      assert.equal(JSON.stringify(settings), before);
      assert.equal(m.stats.props, 1);
      assert.equal(m.stats.draped, 2);
      assert.equal(m.stats.decals, 1);
      const bed = m.units.find(u => u.prop === 'bed');
      const top = bed.parts.find(p => p.drape);
      assert.deepEqual(top.drape.decals.map(d => d.name), ['Bed linen', 'Linen pillow']);
      // The same document gives the same picture.
      const again = iso.model(JSON.parse(before), catalog);
      assert.equal(JSON.stringify(again.units.map(u => [u.poly, u.z0, u.z1])), JSON.stringify(m.units.map(u => [u.poly, u.z0, u.z1])));
    """)


def test_a_door_opens_in_its_wall_with_a_lintel_over_it():
    run(r"""
      // A 10 ft room; a 5 ft door on its south wall.
      const room = obj({kind: 'rectangle', name: 'Walls', x: 50, y: 50, size: 20, fill: 'none', stroke: '#4a3f33', width: 8, height: 10});
      const half = 25, door = obj({kind: 'door', x: 50, y: (500 + 100 - .89 * half) / 10, size: half / 5});
      const m = iso.model(scene([room, door]), catalog, {cutaway: 'full', view: 0});
      const [dx, dy] = m.toView(500, 600);
      const walls = m.units.filter(u => u.kind === 'wall');
      assert.ok(walls.length >= 5, 'the south wall is split in two');
      assert.ok(!walls.some(u => iso.hitHeight !== null && inside([dx, dy], u.poly)), 'no wall stands in the doorway');
      const lintel = m.units.find(u => u.kind === 'lintel'), leaf = m.units.find(u => u.kind === 'door');
      close(lintel.z0, 2.1, 1e-6); close(lintel.z1, 10 * 0.3048, 1e-6);
      assert.ok(leaf.z1 < lintel.z0);
      // A secret door leaves its wall whole.
      const hidden = iso.model(scene([room, {...door, door_state: 'secret'}]), catalog, {cutaway: 'full'});
      assert.equal(hidden.units.filter(u => u.kind === 'wall').length, 4);
      assert.ok(!hidden.units.some(u => u.kind === 'door' || u.kind === 'lintel'));
      function inside(p, poly) { let hit = false; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        const [xi, yi] = poly[i], [xj, yj] = poly[j];
        if ((yi > p[1]) !== (yj > p[1]) && p[0] < (xj - xi) * (p[1] - yi) / (yj - yi) + xi) hit = !hit; } return hit; }
    """)


def test_walls_between_the_viewer_and_the_room_are_cut_away():
    run(r"""
      const room = obj({kind: 'rectangle', name: 'Walls', x: 50, y: 50, size: 20, fill: 'none', width: 8, height: 10});
      for (const view of [0, 1, 2, 3]) {
        const cut = iso.model(scene([room]), catalog, {view}), full = iso.model(scene([room]), catalog, {view, cutaway: 'full'});
        const heights = cut.units.map(u => +(u.z1 - u.z0).toFixed(3)).sort();
        // Two walls face the viewer from outside and are lowered; the two at
        // the back keep their height, whichever corner the viewer stands at.
        assert.deepEqual(heights, [1, 1, 3.048, 3.048], 'view ' + view);
        assert.ok(full.units.every(u => Math.abs(u.z1 - 3.048) < 1e-6));
      }
      const low = iso.model(scene([room]), catalog, {cutaway: 'low'});
      assert.ok(low.units.every(u => Math.abs(u.z1 - 1) < 1e-6));
    """)


def test_depth_order_matches_the_line_of_sight_for_overlapping_walls():
    out = run(r"""
      // A plus-shaped crossing, a T-junction run into an outer wall, an
      // L-shaped wall and walls of different heights meeting at a corner:
      // every one interpenetrates as drawn.
      const path = (points, height, width = 6) => obj({kind: 'path', x: 50, y: 50, size: 60, points, height, width, fill: 'none'});
      const objects = [
        path([[-.5, 0], [.5, 0]], 10), path([[0, -.5], [0, .5]], 12),
        path([[-.8, -.8], [.8, -.8]], 10), path([[.3, -.8], [.3, -.55]], 8),
        path([[-.8, .3], [-.8, .8], [-.3, .8]], 9), path([[-.3, .8], [-.3, .4]], 14),
        obj({kind: 'rectangle', name: 'Crate', x: 56, y: 56, size: 3}),
        obj({kind: 'rectangle', name: 'Chest', x: 43, y: 58, size: 2}),
      ];
      const results = [];
      for (const view of [0, 1, 2, 3]) {
        const m = iso.model(scene(objects), catalog, {view, cutaway: 'full'});
        // After cutting, no two architectural pieces share volume.
        const arch = m.units.filter(u => u.architecture);
        for (let i = 0; i < arch.length; i += 1) for (let j = i + 1; j < arch.length; j += 1) {
          const a = arch[i], b = arch[j];
          const zApart = a.z1 <= b.z0 + 1e-6 || b.z1 <= a.z0 + 1e-6;
          assert.ok(zApart || !iso.overlaps(a.poly, b.poly, 1e-4), `pieces ${a.id} and ${b.id} interpenetrate`);
        }
        results.push(painterMismatches(m.units));
      }
      console.log(JSON.stringify(results));
    """)
    assert all(row["bad"] == 0 for row in out), out
    assert sum(row["checked"] for row in out) > 1000


def test_depth_order_matches_the_line_of_sight_across_floors_and_concave_blocks():
    out = run(r"""
      const layers = [{id: 'base', name: 'Ground', visible: true, locked: false, level: 0},
        {id: 'up', name: 'Upper', visible: true, locked: false, level: 1},
        {id: 'up2', name: 'Top', visible: true, locked: false, level: 2}];
      const objects = [
        obj({kind: 'rectangle', name: 'Walls', x: 50, y: 50, size: 25, fill: 'none', width: 8, height: 10}),
        // An L-shaped hall, concave, with a crate standing in its notch.
        obj({kind: 'polygon', name: 'Hall', x: 20, y: 20, size: 12, height: 14,
          points: [[-1, -1], [1, -1], [1, 0], [0, 0], [0, 1], [-1, 1]]}),
        obj({kind: 'rectangle', name: 'Crate', x: 23, y: 23, size: 2}),
        obj({kind: 'rectangle', name: 'Pillar', x: 80, y: 80, size: 2, height: 30}),
        obj({kind: 'rectangle', name: 'Stairs', x: 40, y: 60, size: 6, aspect: .5}),
        obj({kind: 'rectangle', name: 'Walls', layer: 'up', x: 50, y: 50, size: 25, fill: 'none', width: 8, height: 9}),
        obj({kind: 'rectangle', name: 'Table', layer: 'up', x: 55, y: 45, size: 3}),
        obj({kind: 'rectangle', name: 'Walls', layer: 'up2', x: 50, y: 50, size: 25, fill: 'none', width: 8, height: 9}),
        obj({kind: 'rectangle', name: 'Chest', layer: 'up2', x: 45, y: 55, size: 2}),
      ];
      const out = [];
      for (const view of [0, 1, 2, 3]) {
        const m = iso.model(scene(objects, {scene: {level: 2}, appearance: {object_layers: layers}}), catalog, {view});
        assert.deepEqual(m.drawn, [0, 1, 2]);
        // Each floor stands above the last: a slab over the ground floor's
        // walls, another over the first floor's.
        const slabs = m.units.filter(u => u.kind === 'slab');
        assert.ok(slabs.length >= 2);
        assert.ok(m.elevation.get(1) >= 10 * .3048 && m.elevation.get(2) > m.elevation.get(1) + 2);
        // The stairs reach the floor above, through a stairwell in its slab.
        const stairs = m.units.find(u => u.prop === 'stairs');
        close(stairs.z1, m.elevation.get(1), 1e-6);
        assert.ok(slabs.filter(u => Math.abs(u.z1 - m.elevation.get(1)) < 1e-6).length > 1);
        out.push(painterMismatches(m.units.filter(u => u.parts.every(p => p.type === 'prism') && u.prop !== 'stairs')));
      }
      console.log(JSON.stringify(out));
    """)
    assert all(row["bad"] == 0 for row in out), out
    assert sum(row["checked"] for row in out) > 1000


def test_depth_order_matches_the_line_of_sight_for_a_dense_random_field():
    out = run(r"""
      // Seeded boxes and walls of every height, packed so their pictures
      // overlap in every combination.
      let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
      const objects = [];
      for (let i = 0; i < 12; i += 1) for (let j = 0; j < 12; j += 1) {
        if (rnd() < 0.25) continue;
        const x = 8 + i * 7 + rnd() * 1.5, y = 8 + j * 7 + rnd() * 1.5;
        if (rnd() < 0.5) objects.push(obj({kind: 'rectangle', x, y, size: 1.5 + rnd() * 2.5, aspect: .5 + rnd(), angle: rnd() * 90, height: 1 + rnd() * 40}));
        else objects.push(obj({kind: 'path', x, y, size: 6, points: [[-1, 0], [1, 0.3 * rnd()]], width: 3 + rnd() * 4, height: 2 + rnd() * 40, angle: rnd() * 180}));
      }
      const m = iso.model(scene(objects), catalog, {cutaway: 'full'});
      const result = painterMismatches(m.units, 140);
      console.log(JSON.stringify({...result, units: m.units.length, cycles: iso.order(m.units).cycles}));
    """)
    assert out["bad"] == 0, out
    assert out["checked"] > 1000 and out["units"] > 80


def test_a_ring_of_mutual_overlaps_is_broken_and_counted_not_looped():
    run(r"""
      // Three pieces each told to stand on the next: no order satisfies all
      // three, and the sort must still finish with every piece drawn once.
      const box = (id, x, on) => ({id, on, poly: [[x, 0], [x + 2, 0], [x + 2, 2], [x, 2]], z0: 0, z1: 3});
      const units = [box('a', 0, 'b'), box('b', 1, 'c'), box('c', 0.5, 'a')];
      const result = iso.order(units);
      assert.equal(result.units.length, 3);
      assert.equal(new Set(result.units.map(u => u.id)).size, 3);
      assert.ok(result.cycles >= 1);
    """)


def test_convex_pieces_and_subtraction_keep_area_and_mark_cut_edges():
    run(r"""
      const L = [[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]];
      const pieces = iso.convexPieces(L);
      // Hertel-Mehlhorn is within a small factor of the fewest pieces, not
      // exact: two or three here, never the four triangles.
      assert.ok(pieces.length >= 2 && pieces.length <= 3, String(pieces.length));
      assert.ok(pieces.every(p => iso.signedArea(p.poly) > 0));
      close(pieces.reduce((s, p) => s + Math.abs(iso.signedArea(p.poly)), 0), 12, 1e-9);
      // Only the diagonals between pieces are not drawn edges, one per side.
      assert.equal(pieces.flatMap(p => p.real).filter(r => !r).length, 2 * (pieces.length - 1));
      const cut = iso.subtract([[0, 0], [4, 0], [4, 1], [0, 1]], null, [[1, -1], [2, -1], [2, 2], [1, 2]]);
      close(cut.reduce((s, p) => s + Math.abs(iso.signedArea(p.poly)), 0), 3, 1e-9);
      assert.ok(cut.every(p => p.real.some(r => r === false)), 'the cut faces are marked');
    """)


def test_fog_leaves_out_what_the_players_have_not_seen():
    run(r"""
      // The same rule the fog painter uses: the last step holding a point says.
      const cover = iso.fogCover([
        {op: 'reveal', points: [[0, 0], [50, 0], [50, 100], [0, 100]]},
        {op: 'cover', points: [[20, 20], [30, 20], [30, 30], [20, 30]]},
        {op: 'reveal', points: [[1, 1], [2, 1]]}]);  // too few points: ignored, as painted
      assert.equal(cover(10, 10), false);
      assert.equal(cover(25, 25), true);
      assert.equal(cover(75, 50), true, 'no step reached it');
      assert.equal(iso.fogCover([])(10, 10), true, 'a new fog covers everything');

      const seen = obj({kind: 'rectangle', name: 'Crate', x: 25, y: 60, size: 3, height: 1});
      const hidden = obj({kind: 'rectangle', name: 'Chest', x: 75, y: 60, size: 3, height: 1});
      const upstairs = obj({kind: 'rectangle', name: 'Crate', x: 25, y: 40, size: 3, height: 1, layer: 'up'});
      const extra = {scene: {level: 1}, appearance: {
        object_layers: [{id: 'base', level: 0, visible: true}, {id: 'up', level: 1, visible: true}],
        lighting: {enabled: true, darkness: .5, lights: [{x: 25, y: 60, radius: 5}, {x: 75, y: 60, radius: 5}]},
        page_labels: [{text: 'Seen', role: 'terrain', x: 25, y: 60}, {text: 'Unseen', role: 'terrain', x: 75, y: 60}]}};
      // The fog below is for the floor shown (1): the floor under it goes.
      const settings = scene([{...seen, layer: 'up'}, {...hidden, layer: 'up'}, {...upstairs, id: 'o-up'}, seen], extra);
      const steps = [{op: 'reveal', points: [[0, 0], [50, 0], [50, 100], [0, 100]]}];
      const open = iso.model(settings, catalog, {});
      const fogged = iso.model(settings, catalog, {fog: steps});
      const objects = model => new Set(model.units.map(u => u.object));
      assert.ok(objects(open).has(hidden.id) && open.drawn.length === 2);
      assert.ok(objects(fogged).has(seen.id) && objects(fogged).has('o-up'));
      assert.ok(!objects(fogged).has(hidden.id), 'a piece wholly under the fog is left out');
      assert.deepEqual(fogged.drawn, [1], 'the players see the one floor the fog is for');
      assert.equal(fogged.fog.hidden, 1);
      assert.equal(fogged.lighting.lights.length, 1);
      assert.deepEqual(fogged.captions.map(c => c.text), ['Seen']);
      // A piece half under the fog is still drawn: the players see part of it.
      const straddle = obj({kind: 'rectangle', name: 'Crate', x: 50, y: 60, size: 6, height: 1, layer: 'up'});
      assert.ok(objects(iso.model(scene([straddle], extra), catalog, {fog: steps})).has(straddle.id));
      // Without fog the model is the one it always was.
      assert.equal(JSON.stringify(iso.model(settings, catalog, {fog: null}).units),
                   JSON.stringify(iso.model(settings, catalog, {}).units));
      assert.equal(open.fog, null);
    """)


def test_a_drag_across_the_picture_is_the_same_move_on_the_plan_from_every_corner():
    run(r"""
      const pixels = {width: 1200, height: 800};
      for (const view of [0, 1, 2, 3]) {
        const at = (x, y) => scene([obj({id: 'box', kind: 'rectangle', name: 'Crate', x, y, size: 3, height: 1}),
          obj({kind: 'rectangle', name: 'Walls', x: 50, y: 50, size: 90, fill: 'none', width: 4, height: 3})]);
        const before = iso.model(at(40, 45), catalog, {view, frame: 'canvas'});
        const after = iso.model(at(46, 41), catalog, {view, frame: 'canvas'});
        const centre = model => {
          const pts = iso.outline(model, pixels, 'box').flat();
          return [pts.reduce((a, p) => a + p[0], 0) / pts.length, pts.reduce((a, p) => a + p[1], 0) / pts.length];
        };
        const [x0, y0] = centre(before), [x1, y1] = centre(after);
        const move = iso.dragDelta(before, pixels, x1 - x0, y1 - y0);
        close(move.x, 6, 1e-6); close(move.y, -4, 1e-6);
      }
    """)


def test_iso_faces_use_material_ids_in_the_look_and_preserve_sheet_metres():
    run(r"""
      const materials = require(process.argv[1] + '/cartovox-materials.js');
      const calls = [];
      materials.iso = (id, ctx, face, {look}) => calls.push([id, face, look.ink]);
      const first = {ink:'#6e533d'}, second = {ink:'#324159'};
      const face = {length:6, z0:0, z1:3, px:50, base:'#ab957a', seed:1};
      kit.wallFinish({}, 'stone', {...face, look:first});
      kit.wallFinish({}, 'wall.ashlar', {...face, look:second});
      const rect = {x0:-3, y0:4, x1:20, y1:30};
      for(const name of ['planks', 'floor.planks'])
        kit.floorFinish({}, name, rect, .25, 12.5, face.base, first.ink, 1, first);
      assert.deepEqual(calls.map(c=>c[0]), ['wall.ashlar','wall.ashlar','floor.planks','floor.planks']);
      assert.deepEqual(calls.map(c=>c[2]), [first.ink,second.ink,first.ink,first.ink]);
      assert.deepEqual(calls[2], calls[3]);
      assert.deepEqual(calls[2][1].points[0],[-3,4]);
      assert.deepEqual(calls.map(c=>c[1].pxPerM),[50,50,50,50]);
    """)
