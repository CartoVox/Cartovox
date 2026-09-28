/* Isometric scenes: the plan an author drew, stood up and seen from a corner.

   A scene is edited in plan, as it always has been. This turns the same
   document -- no copy, no second model -- into a 2:1 dimetric picture: walls
   rise to the heights the author gave them, doors open in them, the floor
   above sits on the floor below, and one sun (the scene's own) lights every
   face and throws every shadow the same way. Nothing here writes to the
   document. A scene that never opens this view renders exactly as before,
   because nothing else reads this module.

   Projection
   ----------
   True 2:1 dimetric: a camera 30 degrees above the ground and 45 degrees
   round from the plan's axes, orthographic. In plan metres (x east, y south,
   z up) a point lands at

       screen x = x - y,   screen y = (x + y) / 2 - z * sqrt(6) / 2

   so the ground grid comes out as the familiar 2:1 diamonds and a metre of
   height is sqrt(6)/2 of a ground diagonal step -- the same camera whatever
   the scene, so two scenes at one size are drawn at one scale. Turning the
   view rotates the plan a quarter turn before projecting; the sun turns with
   the scene, because the sun belongs to the place.

   Depth
   -----
   Everything is drawn back to front, and "back" is decided exactly rather
   than by a sort key, because a sort key is the classic way an isometric
   renderer puts a wall in front of the chair standing in front of it.
   Everything is cut into convex vertical prisms (a wall is one per segment,
   mitred so neighbours meet without overlapping; a concave building is split
   into convex pieces), and for any two whose pictures overlap the one nearer
   the viewer is found from a separating plane: a horizontal one when one is
   wholly above the other, else a vertical one between their footprints. Along
   one line of sight the order across a separating plane cannot change, so the
   answer is right wherever the two overlap on screen. Where two solids truly
   interpenetrate -- a partition wall run into an outer wall, as authors
   always draw them -- the lower one gives up the shared volume first, so
   there is never a pair without a plane between them. A true cycle (three
   sticks lying over one another in a ring) cannot be painted by any order;
   it is broken at the piece farthest away and counted. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSceneIso = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const isNode = typeof module !== 'undefined' && module.exports;
  const kit = isNode ? require('./scene-iso-kit.js') : globalThis.AtlasSceneIsoKit;
  const transforms = isNode ? require('./render-transforms.js') : globalThis.AtlasRenderTransforms;
  const curves = isNode ? require('./render-curves.js') : globalThis.AtlasRenderCurves;
  // Read when a picture is fogged, so a page without the fog still loads this.
  const fogPainter = () => (isNode ? require('./scene-fog-paint.js') : globalThis.AtlasFogPaint);

  /* Screen height of one metre up, against a ground x step of 1 by 1/2. */
  const KZ = Math.sqrt(6) / 2;
  /* Toward the viewer, in plan metres and up: cos 30 / sqrt 2 on each plan
     axis and sin 30 up. A unit vector. */
  const VIEW = [Math.cos(Math.PI / 6) / Math.SQRT2, Math.cos(Math.PI / 6) / Math.SQRT2, 0.5];
  /* Distance toward the viewer, per metre of height, in units of (x + y). */
  const DEPTH_Z = VIEW[2] / VIEW[0];
  /* One metre of scene per unit an author can choose; the same constants as
     world/scene_height.py, so a height means the same thing in both views. */
  const UNIT_METRES = {m: 1, ft: 0.3048, squares: 1.524};
  const CANVASES = {wide: [2, 1], landscape: [3, 2], square: [1, 1], portrait: [2, 3], tall: [1, 2]};
  const SCENE_DEFAULT = {background: '#ddd3bd', grid: 'square', columns: 40, color: '#6f6657', opacity: 0.3,
    cell_size: 5, unit: 'ft', canvas: 'wide', level: 0};
  const SUN_DEFAULT = {enabled: false, azimuth: 315, altitude: 40, strength: 0.7, shade: '#1b1a17'};
  /* What the author sees before choosing anything. The sun is the scene's
     own; these are only how surfaces are finished. */
  const DEFAULTS = Object.freeze({view: 'auto', ground: 'earth', floors: 'planks', walls: 'stone', roofs: true,
    windows: true, shadows: true, floorsBelow: true, grid: true, cutaway: 'cut', frame: 'content',
    // The scene's own lamps and dark, and its captions, as the plan has them.
    lamps: true, captions: true,
    // Fog of war steps (world/scene_fog.py) for the floor shown, or null.
    fog: null});
  /* Where a lamp hangs, and how big its flame is drawn, in metres. */
  const LAMP_M = 1.7, FLAME_M = 0.12;
  /* Where the viewer stands, per quarter turn of the plan. */
  const CORNERS = ['south-east', 'north-east', 'north-west', 'south-west'];
  /* Walls between the viewer and a room are cut down to this, so the room
     can be seen: knee height, where a table still reads as behind it. */
  const CUTAWAY_M = 1.0;
  /* The quarter turn that puts the scene's sun at the viewer's front left.
     The plan convention is a north-west sun; seen from the south-east, as an
     unturned plan is, that light comes from straight behind the picture and
     every face the reader can see is in shade, both the same shade. */
  function bestTurn(azimuth) {
    const want = 235;
    let best = 0, gap = Infinity;
    for (let k = 0; k < 4; k += 1) {
      const turned = ((Number(azimuth) + 90 * k) % 360 + 360) % 360;
      const d = Math.min(Math.abs(turned - want), 360 - Math.abs(turned - want));
      if (d < gap - 1e-9) { gap = d; best = k; }
    }
    return best;
  }
  /* A storey with no wall on it still has to be somewhere. */
  const STOREY_M = 3.0, SLAB_M = 0.25, DOOR_M = 2.1;
  const EPS = 1e-7, ZEPS = 1e-6;
  /* Paint that is a floor, by name: it takes the floor finish, and it says
     where indoors is. */
  const FLOORISH = /\b(floor|floors|room|hall|boards|planks)\b/i;

  // ---------------------------------------------------------------- geometry
  function project(x, y, z) { return [x - y, (x + y) / 2 - z * KZ]; }
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
  const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
  const scale = (a, k) => [a[0] * k, a[1] * k];
  const cross = (a, b) => a[0] * b[1] - a[1] * b[0];
  const length = a => Math.hypot(a[0], a[1]);
  const unit = a => { const l = length(a) || 1; return [a[0] / l, a[1] / l]; };

  function signedArea(poly) {
    let total = 0;
    for (let i = 0; i < poly.length; i += 1) total += cross(poly[i], poly[(i + 1) % poly.length]);
    return total / 2;
  }
  /* Positive area, with each edge's "is this a real edge" flag carried along
     when the winding has to be turned round. */
  function oriented(poly, real) {
    const flags = real || poly.map(() => true);
    if (signedArea(poly) >= 0) return {poly, real: flags};
    const n = poly.length;
    return {poly: [...poly].reverse(), real: poly.map((_, j) => flags[((n - 2 - j) % n + n) % n])};
  }
  /* Outward normals of a positively wound polygon (x east, y south). */
  function normals(poly) {
    return poly.map((p, i) => {
      const q = poly[(i + 1) % poly.length];
      return unit([q[1] - p[1], -(q[0] - p[0])]);
    });
  }
  function hull(points) {
    const pts = points.map(p => [p[0], p[1]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    if (pts.length < 3) return pts;
    const turn = (o, a, b) => cross(sub(a, o), sub(b, o));
    const lower = [], upper = [];
    for (const p of pts) {
      while (lower.length >= 2 && turn(lower[lower.length - 2], lower[lower.length - 1], p) <= EPS) lower.pop();
      lower.push(p);
    }
    for (let i = pts.length - 1; i >= 0; i -= 1) {
      const p = pts[i];
      while (upper.length >= 2 && turn(upper[upper.length - 2], upper[upper.length - 1], p) <= EPS) upper.pop();
      upper.push(p);
    }
    const out = lower.slice(0, -1).concat(upper.slice(0, -1));
    return signedArea(out) < 0 ? out.reverse() : out;
  }
  function inside(point, poly) {
    let hit = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i, i += 1) {
      const [xi, yi] = poly[i], [xj, yj] = poly[j];
      if ((yi > point[1]) !== (yj > point[1]) && point[0] < (xj - xi) * (point[1] - yi) / (yj - yi) + xi) hit = !hit;
    }
    return hit;
  }
  function project1(poly, axis) {
    let lo = Infinity, hi = -Infinity;
    for (const p of poly) { const d = dot(p, axis); if (d < lo) lo = d; if (d > hi) hi = d; }
    return [lo, hi];
  }
  /* Whether two convex polygons share more than a sliver of area. */
  function overlaps(a, b, tolerance = 1e-5) {
    for (const poly of [a, b]) {
      for (const axis of normals(poly)) {
        const [a0, a1] = project1(a, axis), [b0, b1] = project1(b, axis);
        if (a1 <= b0 + tolerance || b1 <= a0 + tolerance) return false;
      }
    }
    return true;
  }
  /* Which of two convex footprints is nearer the viewer, from a vertical
     separating plane: -1 when `a` is behind, 1 in front, 0 when they overlap
     in plan or no line of sight can cross both. Of the separating axes the
     one most square to the view is used, so a near-parallel plane never
     decides on rounding error. */
  function separation(a, b) {
    let best = 0, weight = 1e-9;
    for (const poly of [a, b]) {
      for (const axis of normals(poly)) {
        const [a0, a1] = project1(a, axis), [b0, b1] = project1(b, axis);
        const toward = axis[0] + axis[1];
        if (a1 <= b0 + 1e-6 && Math.abs(toward) > weight) { weight = Math.abs(toward); best = toward > 0 ? -1 : 1; }
        else if (b1 <= a0 + 1e-6 && Math.abs(toward) > weight) { weight = Math.abs(toward); best = toward > 0 ? 1 : -1; }
      }
    }
    return best;
  }
  /* Keep the part of a polygon with n.p <= d. Vertices carry `r`, whether
     the edge leaving them is real; the edge along the cut line takes `line`. */
  function clipHalf(poly, n, d, line) {
    const out = [];
    for (let i = 0; i < poly.length; i += 1) {
      const cur = poly[i], next = poly[(i + 1) % poly.length];
      const dc = dot(n, cur.p) - d, dn = dot(n, next.p) - d;
      const cin = dc <= 1e-9, nin = dn <= 1e-9;
      const cut = () => { const t = dc / (dc - dn); return add(cur.p, scale(sub(next.p, cur.p), t)); };
      if (cin) {
        out.push({p: cur.p, r: cur.r});
        if (!nin) out.push({p: cut(), r: line});
      } else if (nin) {
        out.push({p: cut(), r: cur.r});
      }
    }
    return out.length >= 3 ? out : [];
  }
  /* A convex polygon minus a convex cutter, as convex pieces. The new edges
     lie against the cutter and are not real: nobody drew them. */
  function subtract(poly, real, cutter) {
    const pieces = [];
    let rest = poly.map((p, i) => ({p, r: real ? real[i] : true}));
    const ns = normals(cutter);
    for (let i = 0; i < cutter.length && rest.length; i += 1) {
      const n = ns[i], d = dot(n, cutter[i]);
      const outside = clipHalf(rest, [-n[0], -n[1]], -d, false);
      if (outside.length && Math.abs(signedArea(outside.map(v => v.p))) > 1e-6) {
        pieces.push({poly: outside.map(v => v.p), real: outside.map(v => v.r)});
      }
      rest = clipHalf(rest, n, d, false);
    }
    return pieces;
  }
  function convex(poly) {
    let sign = 0;
    for (let i = 0; i < poly.length; i += 1) {
      const c = cross(sub(poly[(i + 1) % poly.length], poly[i]), sub(poly[(i + 2) % poly.length], poly[(i + 1) % poly.length]));
      if (Math.abs(c) < 1e-12) continue;
      if (sign && Math.sign(c) !== sign) return false;
      sign = Math.sign(c);
    }
    return true;
  }
  /* A simple polygon as convex pieces: ear clipping, then neighbouring
     triangles merged back while the merge stays convex (Hertel-Mehlhorn),
     so an L-shaped hall is two boxes and not eight slivers. */
  function convexPieces(polygon) {
    const {poly} = oriented(polygon);
    if (poly.length < 3) return [];
    if (convex(poly)) return [{poly, real: poly.map(() => true)}];
    const index = poly.map((_, i) => i), triangles = [];
    let guard = 0;
    while (index.length > 3 && guard < 10000) {
      guard += 1;
      let clipped = false;
      for (let i = 0; i < index.length; i += 1) {
        const a = index[(i + index.length - 1) % index.length], b = index[i], c = index[(i + 1) % index.length];
        if (cross(sub(poly[b], poly[a]), sub(poly[c], poly[b])) <= 1e-12) continue;
        const tri = [poly[a], poly[b], poly[c]];
        if (index.some(j => j !== a && j !== b && j !== c && inside(poly[j], tri))) continue;
        triangles.push([a, b, c]);
        index.splice(i, 1);
        clipped = true;
        break;
      }
      if (!clipped) break;
    }
    if (index.length === 3) triangles.push([...index]);
    const n = poly.length;
    const boundary = (i, j) => (j - i + n) % n === 1;
    let pieces = triangles.map(t => [...t]);
    let merged = true;
    while (merged) {
      merged = false;
      outer: for (let x = 0; x < pieces.length; x += 1) {
        for (let y = x + 1; y < pieces.length; y += 1) {
          const A = pieces[x], B = pieces[y];
          for (let i = 0; i < A.length; i += 1) {
            const p = A[i], q = A[(i + 1) % A.length];
            const j = B.findIndex((v, k) => v === q && B[(k + 1) % B.length] === p);
            if (j < 0) continue;
            // A from q round to p, then B from after p round to before q.
            const candidate = [...rotate(A, i + 1), ...rotate(B, j + 1).slice(1, -1)];
            if (convex(candidate.map(v => poly[v]))) { pieces[x] = candidate; pieces.splice(y, 1); merged = true; break outer; }
          }
        }
      }
    }
    return pieces.map(piece => ({poly: piece.map(v => poly[v]),
      real: piece.map((v, i) => boundary(v, piece[(i + 1) % piece.length]))}));
  }
  const rotate = (list, k) => [...list.slice(k % list.length), ...list.slice(0, k % list.length)];

  /* A wall's footprint as one convex quadrilateral per segment. Neighbours
     meet on the mitre line, so they touch without overlapping and without a
     notch at the corner; a corner too sharp to mitre gets square ends and a
     post. `cuts[i]` lists door openings on segment i as [from, to] metres
     along it. */
  function wallQuads(points, half, closed, extend, cuts = []) {
    const pts = [];
    for (const p of points) if (!pts.length || length(sub(p, pts[pts.length - 1])) > 1e-6) pts.push(p);
    if (closed && pts.length > 2 && length(sub(pts[0], pts[pts.length - 1])) < 1e-6) pts.pop();
    const n = pts.length, count = closed ? n : n - 1;
    if (n < 2 || count < 1) return [];
    const dirs = [], perps = [];
    for (let i = 0; i < count; i += 1) {
      const d = unit(sub(pts[(i + 1) % n], pts[i]));
      dirs.push(d); perps.push([-d[1], d[0]]);
    }
    // Mitre at each join: the offset of the corner along the bisector.
    const joins = pts.map((p, j) => {
      const before = closed ? (j - 1 + count) % count : j - 1, after = closed ? j % count : j;
      if (!closed && (j === 0 || j === n - 1)) return null;
      const m = unit(add(perps[before], perps[after]));
      const cos = dot(m, perps[after]);
      if (cos < 0.3 || !Number.isFinite(cos)) return {sharp: true};
      return {m, reach: half / cos};
    });
    const quads = [];
    for (let i = 0; i < count; i += 1) {
      const a = pts[i], b = pts[(i + 1) % n], d = dirs[i], p = perps[i];
      const L = length(sub(b, a));
      const startJoin = joins[i], endJoin = joins[(i + 1) % n];
      const startExtend = !closed && i === 0 ? extend : 0, endExtend = !closed && i === count - 1 ? extend : 0;
      const corners = (point, join, outward) => {
        // A mitre face is hidden by the neighbour it is shared with, unless
        // the neighbour was cut lower; so it is drawn but never outlined.
        if (join && !join.sharp) return [add(point, scale(join.m, join.reach)), sub(point, scale(join.m, join.reach)), 'mitre'];
        const q = add(point, scale(d, outward));
        return [add(q, scale(p, half)), sub(q, scale(p, half)), true];
      };
      const gaps = (cuts[i] || []).map(([t0, t1]) => [Math.max(0, Math.min(t0, t1)), Math.min(L, Math.max(t0, t1))])
        .filter(([t0, t1]) => t1 - t0 > 1e-3).sort((x, y) => x[0] - y[0]);
      const spans = [];
      let from = 0;
      for (const [t0, t1] of gaps) { if (t0 > from) spans.push([from, t0]); from = Math.max(from, t1); }
      if (from < L) spans.push([from, L]);
      for (const [s0, s1] of spans) {
        if (s1 - s0 < 1e-3) continue;
        const [sl, sr, sReal] = s0 <= 1e-9 ? corners(a, startJoin, -startExtend) : [add(add(a, scale(d, s0)), scale(p, half)), sub(add(a, scale(d, s0)), scale(p, half)), true];
        const [el, er, eReal] = s1 >= L - 1e-9 ? corners(b, endJoin, endExtend) : [add(add(a, scale(d, s1)), scale(p, half)), sub(add(a, scale(d, s1)), scale(p, half)), true];
        // Edges: side, far end, side, near end. An end is real unless it is
        // a mitre shared with the next segment.
        let quad = [sl, el, er, sr], real = [true, eReal, true, sReal];
        if (!convex(quad) || Math.abs(signedArea(quad)) < 1e-9) {
          const q0 = add(a, scale(d, s0)), q1 = add(a, scale(d, s1));
          quad = [add(q0, scale(p, half)), add(q1, scale(p, half)), sub(q1, scale(p, half)), sub(q0, scale(p, half))];
          real = [true, true, true, true];
        }
        const fixed = oriented(quad, real);
        quads.push({poly: fixed.poly, real: fixed.real, segment: i, a, b, dir: d, from: s0, to: s1});
      }
    }
    // A post where a corner was too sharp to mitre, so the gap is filled.
    joins.forEach((join, j) => {
      if (!join || !join.sharp) return;
      const before = closed ? (j - 1 + count) % count : j - 1;
      const d = dirs[before], p = perps[before], c = pts[j];
      const quad = [add(add(c, scale(d, -half)), scale(p, half)), add(add(c, scale(d, half)), scale(p, half)),
        sub(add(c, scale(d, half)), scale(p, half)), sub(add(c, scale(d, -half)), scale(p, half))];
      const fixed = oriented(quad);
      quads.push({poly: fixed.poly, real: fixed.real, segment: -1});
    });
    return quads;
  }

  // ------------------------------------------------------------------- order
  /* -1 when `a` is drawn first (it is behind), 1 when after, 0 undecided. */
  function compare(a, b) {
    if (a.on && a.on === b.id) return 1;
    if (b.on && b.on === a.id) return -1;
    if (a.z1 <= b.z0 + ZEPS) return -1;
    if (b.z1 <= a.z0 + ZEPS) return 1;
    const s = separation(a.poly, b.poly);
    if (s) return s;
    // They occupy the same space. Nearest-first by the middle of each.
    return Math.sign(a.key - b.key) || Math.sign(a.index - b.index);
  }
  function screenHull(unit) {
    const pts = [];
    for (const p of unit.poly) { pts.push(project(p[0], p[1], unit.z0)); pts.push(project(p[0], p[1], unit.z1)); }
    return hull(pts);
  }
  function bounds(poly) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of poly) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; }
    return [x0, y0, x1, y1];
  }
  function depthKey(unit) {
    const [x0, y0, x1, y1] = bounds(unit.poly);
    return (x0 + x1) / 2 + (y0 + y1) / 2 + DEPTH_Z * (unit.z0 + unit.z1) / 2;
  }
  class Heap {
    constructor(less) { this.items = []; this.less = less; }
    get size() { return this.items.length; }
    push(value) {
      const a = this.items; a.push(value);
      let i = a.length - 1;
      while (i > 0) { const p = (i - 1) >> 1; if (!this.less(a[i], a[p])) break; [a[i], a[p]] = [a[p], a[i]]; i = p; }
    }
    pop() {
      const a = this.items, top = a[0], last = a.pop();
      if (a.length) {
        a[0] = last;
        let i = 0;
        for (;;) {
          const l = i * 2 + 1, r = l + 1;
          let m = i;
          if (l < a.length && this.less(a[l], a[m])) m = l;
          if (r < a.length && this.less(a[r], a[m])) m = r;
          if (m === i) break;
          [a[i], a[m]] = [a[m], a[i]]; i = m;
        }
      }
      return top;
    }
  }
  /* Grid buckets over bounding boxes; yields each overlapping pair once. */
  function pairs(boxes, visit) {
    if (!boxes.length) return;
    let span = 0;
    for (const b of boxes) span += (b[2] - b[0]) + (b[3] - b[1]);
    const cell = Math.max(1e-3, span / boxes.length);
    const grid = new Map();
    boxes.forEach((b, i) => {
      for (let gx = Math.floor(b[0] / cell); gx <= Math.floor(b[2] / cell); gx += 1) {
        for (let gy = Math.floor(b[1] / cell); gy <= Math.floor(b[3] / cell); gy += 1) {
          const key = gx + ',' + gy;
          let list = grid.get(key);
          if (!list) grid.set(key, list = []);
          list.push(i);
        }
      }
    });
    const seen = new Set();
    for (const list of grid.values()) {
      for (let x = 0; x < list.length; x += 1) {
        for (let y = x + 1; y < list.length; y += 1) {
          const i = Math.min(list[x], list[y]), j = Math.max(list[x], list[y]);
          const key = i * boxes.length + j;
          if (seen.has(key)) continue;
          seen.add(key);
          const a = boxes[i], b = boxes[j];
          if (a[2] < b[0] || b[2] < a[0] || a[3] < b[1] || b[3] < a[1]) continue;
          visit(i, j);
        }
      }
    }
  }
  /* Back to front. Returns the units in drawing order and how many cycles
     had to be broken to get there. */
  function order(units) {
    units.forEach((u, i) => {
      u.index = u.index ?? i;
      u.key = u.key ?? depthKey(u);
      u.hull = screenHull(u);
    });
    const n = units.length, after = units.map(() => []), degree = new Array(n).fill(0);
    let edges = 0;
    pairs(units.map(u => bounds(u.hull)), (i, j) => {
      const a = units[i], b = units[j];
      if (!overlaps(a.hull, b.hull, 1e-4)) return;
      const c = compare(a, b);
      if (c < 0) { after[i].push(j); degree[j] += 1; edges += 1; }
      else if (c > 0) { after[j].push(i); degree[i] += 1; edges += 1; }
    });
    const less = (i, j) => units[i].key < units[j].key || (units[i].key === units[j].key && units[i].index < units[j].index);
    const heap = new Heap(less), done = new Array(n).fill(false), out = [];
    degree.forEach((d, i) => { if (!d) heap.push(i); });
    let cycles = 0;
    while (out.length < n) {
      if (!heap.size) {
        // A ring of mutual overlaps: start from the farthest piece in it.
        let pick = -1;
        for (let i = 0; i < n; i += 1) if (!done[i] && (pick < 0 || less(i, pick))) pick = i;
        degree[pick] = 0; heap.push(pick); cycles += 1;
      }
      const i = heap.pop();
      if (done[i]) continue;
      done[i] = true; out.push(units[i]);
      for (const j of after[i]) { degree[j] -= 1; if (degree[j] === 0 && !done[j]) heap.push(j); }
    }
    return {units: out, cycles, edges};
  }

  /* How high along the line of sight through screen point (sx, sy) -- at
     unit scale, no offset -- a unit's footprint prism is met, or null.
     Along one line of sight a higher point is always nearer the viewer. */
  function hitHeight(unit, sx, sy) {
    const origin = [(sx + 2 * sy) / 2, (2 * sy - sx) / 2], step = [KZ, KZ];
    let lo = unit.z0, hi = unit.z1;
    const ns = normals(unit.poly);
    for (let i = 0; i < unit.poly.length; i += 1) {
      const n = ns[i], d = dot(n, unit.poly[i]);
      const base = dot(n, origin) - d, rate = dot(n, step);
      if (Math.abs(rate) < 1e-12) { if (base > 1e-9) return null; continue; }
      const z = -base / rate;
      if (rate > 0) hi = Math.min(hi, z); else lo = Math.max(lo, z);
    }
    return hi >= lo - 1e-9 ? hi : null;
  }
  /* The unit a reader actually sees at a screen point. */
  function nearest(units, sx, sy) {
    let best = null, height = -Infinity;
    for (const u of units) {
      const z = hitHeight(u, sx, sy);
      if (z !== null && z > height + 1e-9) { height = z; best = u; }
    }
    return best;
  }

  // ---------------------------------------------------------------- document
  function ratio(canvas) {
    if (CANVASES[canvas]) return CANVASES[canvas];
    const match = /^([1-9][0-9]?):([1-9][0-9]?)$/.exec(String(canvas || ''));
    return match ? [Number(match[1]), Number(match[2])] : CANVASES.wide;
  }
  const groupRoot = item => (Array.isArray(item.group_path) && item.group_path[0]) || item.group || '';

  /* An object's drawing in sheet units (1000 across), curves flattened. */
  function sheetPaths(item, catalog, height) {
    let paths;
    if (['path', 'polygon'].includes(item.kind) && item.points?.length) {
      const points = item.handles?.length && curves ? curves.sample(item, 160) : item.points;
      paths = [{points, closed: item.kind === 'polygon', fill: item.kind === 'polygon'}];
    } else {
      paths = catalog?.object_symbols?.[item.kind]?.paths
        || [{points: [[-1, -1], [1, -1], [1, 1], [-1, 1]], closed: true, fill: true}];
    }
    return paths.map(p => ({closed: !!p.closed, fill: !!p.fill,
      points: p.points.map(point => { const s = transforms.toSheet(item, point, height); return [s.x, s.y]; })}));
  }
  function localBounds(item, catalog) {
    const pts = ['path', 'polygon'].includes(item.kind) && item.points?.length ? item.points
      : (catalog?.object_symbols?.[item.kind]?.paths || []).flatMap(p => p.points);
    if (!pts.length) return [-1, -1, 1, 1];
    return bounds(pts);
  }

  /* Whether fog covers a point of the sheet (x, y in sheet percent), from a
     scene's fog steps: the last step whose area holds the point says, a
     reveal clearing it and a cover laying it back; a point no step reached is
     covered. The same rule scene-fog-paint.js paints, as an exact test. */
  function fogCover(steps) {
    const areas = (steps || []).filter(step => (step.points || []).length >= 3)
      .map(step => ({reveal: step.op === 'reveal', ring: step.points, box: bounds(step.points)}));
    return (x, y) => {
      for (let i = areas.length - 1; i >= 0; i -= 1) {
        const {box, ring, reveal} = areas[i];
        if (x < box[0] || x > box[2] || y < box[1] || y > box[3] || !inside([x, y], ring)) continue;
        return !reveal;
      }
      return true;
    };
  }

  /* Everything the picture needs, from the document and the view choices.
     Pure: no canvas, no clock. The same settings give the same model. */
  function model(settings, catalog, options = {}) {
    const o = {...DEFAULTS, ...options};
    const appearance = settings?.appearance || settings || {};
    const scene = {...SCENE_DEFAULT, ...(appearance.scene || {})};
    const [rx, ry] = ratio(scene.canvas);
    const H = 1000 * ry / rx;
    const perUnit = UNIT_METRES[scene.unit] || 1;
    const m = Number(scene.columns) * Number(scene.cell_size) * perUnit / 1000;
    const sun = {...SUN_DEFAULT, ...(appearance.scene_sun || {})};
    const turn = o.view === 'auto' ? bestTurn(sun.azimuth) : ((Math.round(Number(o.view) || 0) % 4) + 4) % 4;
    const cos = [1, 0, -1, 0][turn], sin = [0, 1, 0, -1][turn];
    const centre = [500 * m, H / 2 * m];
    const vec = (x, y) => [cos * x - sin * y, sin * x + cos * y];
    const toView = (u, v) => { const r = vec(u * m - centre[0], v * m - centre[1]); return [centre[0] + r[0], centre[1] + r[1]]; };
    // View metres back to sheet units: the turn undone, then the scale.
    const fromView = (x, y) => {
      const dx = x - centre[0], dy = y - centre[1];
      return [(centre[0] + cos * dx + sin * dy) / m, (centre[1] - sin * dx + cos * dy) / m];
    };
    // Fogged, the picture is the players' view: only what is revealed of
    // the one floor the fog belongs to.
    const fog = Array.isArray(o.fog) ? fogCover(o.fog) : null;
    const az = Number(sun.azimuth) * Math.PI / 180, alt = Math.max(5, Math.min(89, Number(sun.altitude))) * Math.PI / 180;
    const sunPlan = vec(Math.sin(az) * Math.cos(alt), -Math.cos(az) * Math.cos(alt));
    const S = [sunPlan[0], sunPlan[1], Math.sin(alt)];
    const layers = Array.isArray(appearance.object_layers) && appearance.object_layers.length
      ? appearance.object_layers : [{id: 'base', level: 0, visible: true}];
    const layerIndex = new Map(layers.map((layer, i) => [layer.id, i]));
    const groups = appearance.object_groups || {};
    const hidden = item => (Array.isArray(item.group_path) && item.group_path.length ? item.group_path : item.group ? [item.group] : [])
      .some(id => groups[id]?.visible === false);
    const objects = (appearance.objects || []).map((item, i) => ({item, i}))
      .filter(({item}) => layerIndex.has(item.layer || 'base'))
      .sort((a, b) => layerIndex.get(a.item.layer || 'base') - layerIndex.get(b.item.layer || 'base') || a.i - b.i)
      .map(({item}) => item);
    const levelOf = item => Number(layers[layerIndex.get(item.layer || 'base')]?.level || 0);
    const layerShown = item => layers[layerIndex.get(item.layer || 'base')]?.visible !== false;

    // Which floors are drawn, and how high each one stands.
    const shown = Number(scene.level) || 0;
    const levels = new Set(objects.filter(item => item.visible !== false && layerShown(item) && !hidden(item)).map(levelOf));
    const allLevels = new Set(layers.map(layer => Number(layer.level || 0)));
    let drawn;
    if (shown < 0 || !o.floorsBelow || fog) drawn = [shown];
    else drawn = [...new Set([0, ...[...levels].filter(l => l >= 0 && l <= shown), shown])].sort((a, b) => a - b);
    const base = drawn[0];
    const visible = objects.filter(item => item.visible !== false && layerShown(item) && !hidden(item) && drawn.includes(levelOf(item)));
    const tallestWall = new Map();
    const geometry = new Map();
    const info = new Map();
    for (const item of visible) {
      const paths = sheetPaths(item, catalog, H);
      geometry.set(item, paths);
      const closed = paths.some(p => p.closed), filled = item.fill !== 'none' && paths.some(p => p.closed && p.fill);
      const role = kit.roleOf(item, {closed, filled, open: !closed});
      info.set(item, role);
      if (role.role === 'wall') {
        const level = levelOf(item);
        tallestWall.set(level, Math.max(tallestWall.get(level) || 0, Number(item.height) * perUnit));
      }
    }
    const storey = level => Math.max(2.2, Math.min(12, tallestWall.get(level) || STOREY_M));
    const elevation = new Map([[base, 0]]);
    for (let level = base + 1; level <= shown; level += 1) {
      elevation.set(level, elevation.get(level - 1) + storey(level - 1) + SLAB_M);
    }
    const floorZ = item => elevation.get(levelOf(item)) || 0;

    const toViewPoly = pts => pts.map(p => toView(p[0], p[1]));
    const centreOf = item => {
      const [x0, y0, x1, y1] = bounds(geometry.get(item).flatMap(p => p.points));
      return toView((x0 + x1) / 2, (y0 + y1) / 2);
    };
    const areaOf = item => { const [x0, y0, x1, y1] = bounds(geometry.get(item).flatMap(p => p.points)); return (x1 - x0) * (y1 - y0) * m * m; };
    /* An object's own frame: centre, axes and half-extents in view metres,
       taken from where its drawing actually reaches. */
    function frame(item) {
      const [lx0, ly0, lx1, ly1] = localBounds(item, catalog);
      const c = transforms.toSheet(item, [(lx0 + lx1) / 2, (ly0 + ly1) / 2], H);
      const ex = transforms.toSheet(item, [(lx0 + lx1) / 2 + (lx1 - lx0) / 2, (ly0 + ly1) / 2], H);
      const ey = transforms.toSheet(item, [(lx0 + lx1) / 2, (ly0 + ly1) / 2 + (ly1 - ly0) / 2], H);
      const vx = vec((ex.x - c.x) * m, (ex.y - c.y) * m), vy = vec((ey.x - c.x) * m, (ey.y - c.y) * m);
      const hw = Math.max(0.05, length(vx)), hd = Math.max(0.05, length(vy));
      return {c: toView(c.x, c.y), ux: unit(vx), uy: unit(vy), hw, hd, z: floorZ(item)};
    }
    const frameBox = f => [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y]) => kit.framePoint(f, x * f.hw, y * f.hd));

    // ---- classify, in drawing order: what stands, what lies on what.
    const solids = [], walls = [], doors = [], groundDecals = new Map(), stats = {objects: visible.length, walls: 0,
      blocks: 0, props: 0, doors: 0, decals: 0, draped: 0, absorbed: 0};
    const decalFloor = level => { if (!groundDecals.has(level)) groundDecals.set(level, []); return groundDecals.get(level); };
    const supportOf = (item, point, area) => {
      for (let i = solids.length - 1; i >= 0; i -= 1) {
        const s = solids[i];
        if (s.level !== levelOf(item) || s.group !== groupRoot(item)) continue;
        if (!inside(point, s.footprint)) continue;
        if (area !== null && area > s.area * 1.1) continue;
        return s;
      }
      return null;
    };
    for (const item of visible) {
      const role = info.get(item), level = levelOf(item);
      if (role.role === 'skip') continue;
      if (role.role === 'door') { doors.push(item); continue; }
      if (role.role === 'wall') {
        walls.push({item, level, z0: floorZ(item), height: Math.max(0.1, Number(item.height) * perUnit),
          half: Math.max(0.075, Math.min(1.5, Number(item.width || 1) * m / 2)),
          extend: ['square', 'round'].includes(item.cap) || (item.cap === 'auto' || !item.cap) && item.kind === 'path' && (item.dash || 'solid') === 'solid',
          paths: geometry.get(item).map(p => ({closed: p.closed, points: toViewPoly(p.points)})), cuts: [], windows: []});
        continue;
      }
      // Flat paint on something of its own group that stands lies on it,
      // whatever it is called: the interiors kit's "Bed linen" is the bed's
      // linen, not a second bed. Only battlements and chimneys climb.
      const flat = !(Number(item.height) > 0) && !(role.role === 'prop' && kit.STACKS.has(role.prop));
      const support = role.role === 'decal' || (flat && role.role === 'prop') ? supportOf(item, centreOf(item), areaOf(item)) : null;
      if (role.role === 'decal' || support) {
        const s = support;
        if (s) {
          if (s.drape) { s.drape.push(item); stats.draped += 1; } else stats.absorbed += 1;
          if (/\broof\b/i.test(item.name || '') && kit.rgb(item.fill)) s.roofFills.push(item.fill);
          continue;
        }
        decalFloor(level).push(item);
        stats.decals += 1;
        continue;
      }
      const f = frame(item);
      const record = {item, role, level, group: groupRoot(item), footprint: null, area: 0, drape: null,
        roofFills: [], on: null, frame: f};
      if (role.role === 'block') {
        const closedPaths = geometry.get(item).filter(p => p.closed);
        const outline = closedPaths.length === 1 ? toViewPoly(closedPaths[0].points)
          : hull(closedPaths.flatMap(p => toViewPoly(p.points)));
        record.footprint = oriented(outline).poly;
        record.drape = [];
      } else {
        const round = item.kind === 'ellipse';
        record.round = round;
        record.footprint = round ? kit.ring(f, 0, 0, 1, 20).map(p => {
          const d = sub(p, f.c), lx = dot(d, f.ux), ly = dot(d, f.uy);
          return kit.framePoint(f, lx * f.hw, ly * f.hd);
        }) : ['rock', 'rampart'].includes(role.prop) && item.kind === 'polygon'
          ? hull(geometry.get(item).flatMap(p => toViewPoly(p.points))) : frameBox(f);
        record.drape = kit.TOPPED.has(role.prop) ? [] : null;
        if (kit.STACKS.has(role.prop)) {
          const s = supportOf(item, f.c, null);
          if (s) record.on = s;
        }
      }
      const [x0, y0, x1, y1] = bounds(record.footprint);
      record.area = (x1 - x0) * (y1 - y0);
      solids.push(record);
    }

    // ---- build the standing things.
    const units = [];
    let serial = 0;
    const newUnit = (kind, parts, extra = {}) => {
      const polys = parts.map(partPoly);
      const poly = hull(polys.flat());
      const u = {id: 'u' + (serial += 1), kind, parts, poly, z0: Math.min(...parts.map(p => p.z0)),
        z1: Math.max(...parts.map(p => p.z1)), index: units.length, ...extra};
      units.push(u);
      return u;
    };
    for (const record of solids) {
      const {item, role, frame: f} = record;
      const seed = item.id || item.name || String(record.area);
      if (role.role === 'block') {
        const z0 = floorZ(item), z1 = z0 + Number(item.height) * perUnit;
        const colour = kit.authored(item.fill, kit.MATERIAL.stone), ink = kit.authored(item.stroke, kit.MATERIAL.ink);
        const pieces = convexPieces(record.footprint);
        record.top = {z: z1};
        record.units = pieces.map(piece => newUnit('block', [{type: 'prism', poly: piece.poly, real: piece.real, z0, z1,
          side: colour, top: colour, ink, finish: z1 - z0 >= 2 ? o.walls : null, seed,
          drape: {decals: record.drape, clip: record.footprint}}], {architecture: true, level: record.level, object: item.id}));
        stats.blocks += 1;
        continue;
      }
      let frameAt = f;
      let ridge = null;
      if (record.on) {
        const baseRecord = record.on;
        let z = baseRecord.top ? baseRecord.top.z : frameAt.z;
        if (baseRecord.roofAt) {
          const corners = frameBox(f);
          const front = corners.reduce((a, b) => (b[0] + b[1] > a[0] + a[1] ? b : a));
          z = baseRecord.roofAt(front);
          ridge = baseRecord.ridge;
        }
        frameAt = {...f, z};
      }
      const built = kit.build(role.prop, frameAt, {fill: item.fill, stroke: item.stroke}, {
        height: Number(item.height) > 0 ? Number(item.height) * perUnit : 0, roofs: o.roofs, wallFinish: o.walls,
        seed, shape: record.round ? 'round' : 'box', footprint: role.prop === 'rock' || role.prop === 'rampart'
          ? (item.kind === 'polygon' ? record.footprint : null) : null, variant: role.variant,
        crenellate: !solids.some(s => s.on === record && s.role.prop === 'merlon'),
        storey: storey(record.level), rise: allLevels.has(record.level + 1) ? storey(record.level) + SLAB_M : 0,
        roofColour: record.roofFills.length ? record.roofFills.reduce((a, b) => (kit.luminance(b) < kit.luminance(a) ? b : a)) : null,
        ridge: ridge ?? null});
      if (!built.parts.length) continue;
      record.top = built.top;
      record.roofAt = built.roofAt;
      record.ridge = built.ridge;
      if (built.top && record.drape) built.top.part.drape = {decals: record.drape, clip: built.top.poly};
      record.units = [newUnit('prop', built.parts, {level: record.level, object: item.id, prop: role.prop,
        on: record.on?.units?.[0]?.id || null})];
      stats.props += 1;
    }

    // A wall's top is the line the author drew; its faces are that ink
    // weathered toward the paper, so the plan still reads from above.
    for (const wall of walls) {
      wall.top = kit.authored(wall.item.stroke, kit.MATERIAL.ink);
      wall.side = kit.mix(wall.top, scene.background, 0.62);
      wall.ink = kit.mix(wall.top, '#000000', 0.35);
      stats.walls += 1;
    }

    // ---- which side of a wall is indoors. A room is a closed wall outline,
    // an outline the author left a doorway's gap in, or a shape called a floor.
    const rooms = new Map();
    const roomsOf = level => { if (!rooms.has(level)) rooms.set(level, []); return rooms.get(level); };
    for (const wall of walls) {
      for (const path of wall.paths) {
        const pts = path.points;
        if (pts.length < 3) continue;
        let perimeter = 0;
        for (let i = 1; i < pts.length; i += 1) perimeter += length(sub(pts[i], pts[i - 1]));
        const gap = length(sub(pts[0], pts[pts.length - 1]));
        if (path.closed || gap <= Math.max(3, perimeter * 0.25)) roomsOf(wall.level).push(pts);
      }
    }
    for (const [level, list] of groundDecals) {
      for (const item of list) {
        if (!FLOORISH.test(item.name || '')) continue;
        for (const p of geometry.get(item)) if (p.closed && p.points.length >= 3) roomsOf(level).push(toViewPoly(p.points));
      }
    }
    const indoors = (level, point) => roomsOf(level).some(ring => inside(point, ring));
    /* Whether a wall stands between the viewer and a room: the side of it
       the viewer sees is outdoors. A wall running along the line of sight
       hides almost nothing and stays. */
    const lowered = (level, mid, dir, half) => {
      if (o.cutaway === 'low') return true;
      if (o.cutaway !== 'cut') return false;
      const perp = [-dir[1], dir[0]], toward = perp[0] + perp[1];
      if (Math.abs(toward) < 0.2) return false;
      const sample = add(mid, scale(perp, Math.sign(toward) * (half + 0.6)));
      return !indoors(level, sample);
    };

    // ---- doors: find the wall each one stands in, and cut it.
    const doorParts = [];
    for (const item of doors) {
      const level = levelOf(item), z0 = floorZ(item);
      const A0 = transforms.toSheet(item, [-1, 0.89], H), B0 = transforms.toSheet(item, [1, 0.89], H);
      const swing0 = transforms.toSheet(item, [-1, -0.11], H);
      const A = toView(A0.x, A0.y), B = toView(B0.x, B0.y), swing = unit(sub(toView(swing0.x, swing0.y), A));
      const w = length(sub(B, A));
      if (w < 0.05) continue;
      const along = scale(sub(B, A), 1 / w), mid = scale(add(A, B), 0.5);
      let best = null;
      for (const wall of walls) {
        if (wall.level !== level) continue;
        wall.paths.forEach((path, pi) => {
          const pts = path.points, count = path.closed ? pts.length : pts.length - 1;
          for (let i = 0; i < count; i += 1) {
            const a = pts[i], b = pts[(i + 1) % pts.length], L = length(sub(b, a));
            if (L < 1e-6) continue;
            const u = scale(sub(b, a), 1 / L);
            if (Math.abs(dot(u, along)) < Math.cos(25 * Math.PI / 180)) continue;
            const distance = Math.abs(cross(u, sub(mid, a))), t = dot(u, sub(mid, a));
            if (distance > wall.half + Math.max(0.3, w * 0.3) || t < -w / 2 || t > L + w / 2) continue;
            if (!best || distance < best.distance) best = {wall, path: pi, segment: i, a, u, distance};
          }
        });
      }
      const state = item.door_state || 'closed';
      let height = Number(item.height) > 0 ? Number(item.height) * perUnit : DOOR_M;
      let host = best?.wall || null, line = [A, B], half = host ? host.half : 0.1;
      if (best) {
        const tA = dot(best.u, sub(A, best.a)), tB = dot(best.u, sub(B, best.a));
        if (state !== 'secret') {
          (best.wall.cuts[best.path] ||= [])[best.segment] ||= [];
          best.wall.cuts[best.path][best.segment].push([Math.min(tA, tB), Math.max(tA, tB)]);
        }
        line = [add(best.a, scale(best.u, tA)), add(best.a, scale(best.u, tB))];
      } else {
        // A door drawn in a gap the author left: the walls either side of it
        // hold the lintel.
        for (const wall of walls) {
          if (wall.level !== level) continue;
          for (const path of wall.paths) {
            const ends = path.closed ? [] : [path.points[0], path.points[path.points.length - 1]];
            if (ends.some(e => Math.min(length(sub(e, A)), length(sub(e, B))) <= wall.half * 2 + 0.4)) {
              host = !host || wall.height < host.height ? wall : host;
            }
          }
        }
        half = host ? host.half : 0.1;
      }
      if (state === 'secret') { stats.doors += 1; continue; }
      if (host) height = Math.min(height, host.height - 0.05);
      const [L0, L1] = line, dir = unit(sub(L1, L0)), perp = [-dir[1], dir[0]];
      // A door in a wall cut away for the view is cut with it.
      const cut = host && lowered(level, scale(add(L0, L1), 0.5), dir, half);
      if (cut) height = Math.min(height, CUTAWAY_M);
      const leafColour = kit.authored(item.fill, kit.MATERIAL.wood), ink = kit.authored(item.stroke, kit.MATERIAL.ink);
      if (host && !cut && host.height > height + 0.05) {
        const lintel = oriented([add(L0, scale(perp, half)), add(L1, scale(perp, half)), sub(L1, scale(perp, half)), sub(L0, scale(perp, half))]);
        doorParts.push({kind: 'lintel', level, architecture: true, part: {type: 'prism', poly: lintel.poly, real: lintel.real,
          z0: z0 + height, z1: z0 + host.height, side: host.side, top: host.top, ink: host.ink, finish: o.walls, seed: item.id}});
      }
      const t = Math.min(0.07, half);
      const leaf = state === 'open'
        ? [L0, add(L0, scale(swing, w)), add(add(L0, scale(swing, w)), scale(dir, t)), add(L0, scale(dir, t))]
        : [add(L0, scale(perp, t / 2)), add(L1, scale(perp, t / 2)), sub(L1, scale(perp, t / 2)), sub(L0, scale(perp, t / 2))];
      const fixed = oriented(leaf);
      doorParts.push({kind: 'door', level, object: item.id, part: {type: 'prism', poly: fixed.poly, real: fixed.real, z0, z1: z0 + height * 0.98,
        side: leafColour, top: leafColour, ink, finish: state === 'locked' ? 'straps' : null, seed: item.id}});
      stats.doors += 1;
    }

    // ---- walls, cut round their doors, one unit per mitred segment.
    for (const wall of walls) {
      wall.paths.forEach((path, pi) => {
        const quads = wallQuads(path.points, wall.half, path.closed, wall.extend ? wall.half : 0, wall.cuts[pi] || []);
        for (const q of quads) {
          const windows = [];
          const mid = q.segment >= 0 ? add(q.a, scale(q.dir, (q.from + q.to) / 2))
            : scale(q.poly.reduce((acc, v) => add(acc, v), [0, 0]), 1 / q.poly.length);
          const low = lowered(wall.level, mid, q.segment >= 0 ? q.dir : [Math.SQRT1_2, -Math.SQRT1_2], wall.half);
          const height = low ? Math.min(wall.height, CUTAWAY_M) : wall.height;
          if (o.windows && !low && wall.height >= 2.4 && q.segment >= 0) {
            const span = q.to - q.from, count = Math.floor((span - 1.2) / 3.0);
            for (let i = 0; i < count; i += 1) {
              const at = q.from + span * (i + 1) / (count + 1);
              windows.push({mid: add(q.a, scale(q.dir, at)), dir: q.dir, half: wall.half, width: 0.75, v0: 0.95,
                v1: Math.min(2.0, wall.height - 0.35)});
            }
          }
          newUnit('wall', [{type: 'prism', poly: q.poly, real: q.real, z0: wall.z0, z1: wall.z0 + height,
            side: wall.side, top: wall.top, ink: wall.ink, finish: o.walls, windows, seed: (wall.item.id || '') + pi + q.segment}],
          {architecture: true, level: wall.level, object: wall.item.id});
        }
      });
    }
    for (const door of doorParts) {
      door.part.side = door.part.side || kit.MATERIAL.stone;
      door.part.top = door.part.top || door.part.side;
      newUnit(door.kind, [door.part], {architecture: door.architecture, level: door.level, object: door.object});
    }

    // ---- floors above the lowest: a slab each, with that floor's paint on it.
    const slabs = [];
    for (const level of drawn) {
      if (level === base) continue;
      const own = visible.filter(item => levelOf(item) === level);
      const anchor = own.filter(item => info.get(item)?.role === 'wall');
      const pts = (anchor.length ? anchor : own).flatMap(item => geometry.get(item).flatMap(p => p.points));
      if (!pts.length) continue;
      const pad = 0.3 / m;
      let [x0, y0, x1, y1] = bounds(pts);
      x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad); x1 = Math.min(1000, x1 + pad); y1 = Math.min(H, y1 + pad);
      const rect = oriented(toViewPoly([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])).poly;
      const z = elevation.get(level);
      // Stairs from the floor below come up through a stairwell.
      let pieces = [{poly: rect, real: rect.map(() => true)}];
      for (const u of units) {
        if (u.prop !== 'stairs' || u.level !== level - 1 || u.z1 <= z - SLAB_M + 1e-6) continue;
        pieces = pieces.flatMap(piece => (overlaps(piece.poly, u.poly, 1e-4) ? subtract(piece.poly, piece.real, u.poly)
          // The stairwell's rim is a real edge: it is looked down into.
          .map(cut => ({poly: cut.poly, real: cut.real.map(() => true)})) : [piece]));
      }
      for (const piece of pieces) {
        const fixed = oriented(piece.poly, piece.real);
        slabs.push(newUnit('slab', [{type: 'prism', poly: fixed.poly, real: fixed.real, z0: z - SLAB_M, z1: z,
          side: kit.mix(scene.background, kit.MATERIAL.ink, 0.3), top: scene.background,
          ink: kit.mix(scene.background, kit.MATERIAL.ink, 0.6), slab: {level, sheet: {x0, y0, x1, y1}}}], {level}));
      }
    }

    // Under the fog a piece is left out unless some of it is revealed: its
    // corners, the middles of its sides and a few points inside, tried on
    // the sheet. Its shadow goes with it.
    let fogged = 0;
    if (fog) {
      const seen = u => {
        const [x0, y0, x1, y1] = bounds(u.poly), points = [...u.poly];
        u.poly.forEach((a, i) => points.push(scale(add(a, u.poly[(i + 1) % u.poly.length]), 0.5)));
        for (let i = 1; i < 4; i += 1) for (let j = 1; j < 4; j += 1) {
          const q = [x0 + (x1 - x0) * i / 4, y0 + (y1 - y0) * j / 4];
          if (inside(q, u.poly)) points.push(q);
        }
        return points.some(([x, y]) => { const [a, b] = fromView(x, y); return !fog(a / 10, b * 100 / H); });
      };
      for (let i = units.length - 1; i >= 0; i -= 1) if (!seen(units[i])) { units.splice(i, 1); fogged += 1; }
    }
    resolveOverlaps(units);
    units.forEach((u, i) => { u.index = i; u.key = depthKey(u); });

    // ---- shadows, per floor surface.
    const shadows = new Map();
    const sunLength = 1 / Math.tan(alt);
    const away = unit([-sunPlan[0], -sunPlan[1]]);
    if (o.shadows) {
      for (const u of units) {
        if (u.kind === 'slab') continue;
        const level = u.level, fz = elevation.get(level) ?? 0;
        const list = shadows.get(level) || [];
        for (const part of u.parts) {
          if (part.type === 'mark' || part.z1 <= fz + 0.02) continue;
          const poly = partPoly(part);
          const lift = h => scale(away, Math.max(0, h - fz) * sunLength);
          let lo = part.z0, hi = part.z1;
          if (part.type === 'ball') { lo = part.z0 + (part.z1 - part.z0) * 0.3; hi = part.z1 - (part.z1 - part.z0) * 0.3; }
          const top = part.type === 'cone' ? [part.c] : poly;
          list.push(hull([...poly.map(p => add(p, lift(lo))), ...top.map(p => add(p, lift(hi)))]));
        }
        shadows.set(level, list);
      }
    }

    // The ground plate: the whole canvas, or only as much of it as is drawn
    // on, with two grid squares of margin and its edges on grid lines, so a
    // room drawn on a large canvas is not a speck on an empty field.
    let plate = {x0: 0, y0: 0, x1: 1000, y1: H};
    const drawnPoints = visible.flatMap(item => geometry.get(item).flatMap(p => p.points));
    if (o.frame === 'content' && drawnPoints.length) {
      const cell = 1000 / Number(scene.columns), [bx0, by0, bx1, by1] = bounds(drawnPoints);
      plate = {x0: Math.max(0, Math.floor(bx0 / cell - 2) * cell), y0: Math.max(0, Math.floor(by0 / cell - 2) * cell),
        x1: Math.min(1000, Math.ceil(bx1 / cell + 2) * cell), y1: Math.min(H, Math.ceil(by1 / cell + 2) * cell)};
    }
    const ground = oriented(toViewPoly([[plate.x0, plate.y0], [plate.x1, plate.y0], [plate.x1, plate.y1], [plate.x0, plate.y1]])).poly;
    const extent = Math.max(plate.x1 - plate.x0, plate.y1 - plate.y0) * m;
    // The scene's lamps, where they stand on the floor shown, and its dark.
    const rig = appearance.lighting;
    const lighting = o.lamps && rig?.enabled ? {darkness: Math.max(0, Math.min(0.95, Number(rig.darkness ?? 0.45))),
      shade: kit.rgb(rig.shade) ? rig.shade : '#172033',
      lights: (rig.lights || []).filter(light => !fog || !fog(Number(light.x), Number(light.y))).map(light => ({c: toView(Number(light.x) * 10, Number(light.y) * H / 100),
        r: Math.max(0.5, Number(light.radius ?? 14)) * 10 * m, intensity: Math.max(0, Math.min(1, Number(light.intensity ?? 0.8))),
        softness: Math.max(0, Math.min(1, Number(light.softness ?? 0.7))), color: kit.rgb(light.color) ? light.color : '#ffd58a',
        name: light.name || 'Light'}))} : null;
    // Captions that name a place stand on the ground where they are; titles
    // and plain captions stay on the page, where the author put them.
    const captions = o.captions ? (appearance.page_labels || []).filter(c => c && String(c.text || '').trim()
      && (!fog || !fog(Number(c.x) || 0, Number(c.y) || 0))).map(c => ({
      text: String(c.text).trim(), role: c.role || 'caption', size: Math.max(0.25, Math.min(4, Number(c.size) || 1)),
      font: c.font || 'layer', page: [Number(c.x) || 0, Number(c.y) || 0],
      at: (c.role || 'caption') === 'caption' ? null : toView(Number(c.x) * 10, Number(c.y) * H / 100)})) : [];
    return {
      version: 1, options: o, scene, sheet: {width: 1000, height: H, m}, turn, corner: CORNERS[turn], toView, fromView, vec, centre,
      lighting, captions, fog: fog ? {steps: o.fog, at: fog, hidden: fogged} : null,
      sun: {...sun, S, alt, shade: kit.rgb(sun.shade) ? sun.shade : SUN_DEFAULT.shade, strength: Number(sun.strength) || 0.7},
      ground: {poly: ground, sheet: plate, z: 0, thickness: Math.max(0.25, Math.min(3, extent * 0.012)), level: base,
        decals: groundDecals.get(base) || []},
      slabs, units, shadows, groundDecals, geometry, elevation, drawn, shown, base, stats,
    };
  }

  function partPoly(part) {
    if (part.type === 'prism' || part.type === 'mark') return part.poly;
    if (part.type === 'solid') return hull(part.faces.flatMap(face => face.pts.map(p => [p[0], p[1]])));
    const steps = 16, r = part.r;
    return Array.from({length: steps}, (_, i) => [part.c[0] + Math.cos(i * Math.PI * 2 / steps) * r,
      part.c[1] + Math.sin(i * Math.PI * 2 / steps) * r]);
  }

  /* Where two architectural solids on one floor share space, the lower one
     (or, at equal height, the one drawn later) gives it up, leaving convex
     pieces that touch the survivor but do not overlap it. */
  function resolveOverlaps(units) {
    const candidates = units.filter(u => u.architecture && u.parts.length === 1 && u.parts[0].type === 'prism');
    if (candidates.length < 2) return;
    const ordered = [...candidates].sort((a, b) => b.z1 - a.z1 || a.index - b.index);
    const kept = [], cell = 4, grid = new Map();
    const keys = poly => {
      const [x0, y0, x1, y1] = bounds(poly), out = [];
      for (let gx = Math.floor(x0 / cell); gx <= Math.floor(x1 / cell); gx += 1) {
        for (let gy = Math.floor(y0 / cell); gy <= Math.floor(y1 / cell); gy += 1) out.push(gx + ',' + gy);
      }
      return out;
    };
    const replaced = new Map();
    for (const u of ordered) {
      let pieces = [{poly: u.parts[0].poly, real: u.parts[0].real}];
      const near = new Set();
      for (const key of keys(u.poly)) for (const other of grid.get(key) || []) near.add(other);
      for (const other of near) {
        if (Math.abs(other.z0 - u.z0) > 1e-6 || other.level !== u.level) continue;
        const next = [];
        for (const piece of pieces) {
          if (overlaps(piece.poly, other.poly, 1e-4)) next.push(...subtract(piece.poly, piece.real, other.poly));
          else next.push(piece);
        }
        pieces = next;
        if (!pieces.length) break;
      }
      const made = pieces.filter(p => Math.abs(signedArea(p.poly)) > 1e-5).map(piece => {
        const fixed = oriented(piece.poly, piece.real);
        return {...u, parts: [{...u.parts[0], poly: fixed.poly, real: fixed.real}], poly: fixed.poly};
      });
      replaced.set(u, made);
      for (const piece of made) {
        kept.push(piece);
        for (const key of keys(piece.poly)) { if (!grid.has(key)) grid.set(key, []); grid.get(key).push(piece); }
      }
    }
    const out = [];
    for (const u of units) {
      if (!replaced.has(u)) { out.push(u); continue; }
      replaced.get(u).forEach((piece, i) => out.push(i ? {...piece, id: u.id + '.' + i} : piece));
    }
    units.splice(0, units.length, ...out);
  }

  // ------------------------------------------------------------------ canvas
  /* The picture's extent at unit scale, for fitting it to a canvas. */
  function extent(scene) {
    const pts = [];
    for (const p of scene.ground.poly) { pts.push(project(p[0], p[1], 0)); pts.push(project(p[0], p[1], -scene.ground.thickness)); }
    for (const u of scene.units) for (const p of u.poly) { pts.push(project(p[0], p[1], u.z0)); pts.push(project(p[0], p[1], u.z1)); }
    return bounds(pts);
  }
  /* Pixel size for an export whose longer side is `edge`. */
  function size(scene, edge) {
    const [x0, y0, x1, y1] = extent(scene), w = x1 - x0, h = y1 - y0;
    return w >= h ? {width: Math.round(edge), height: Math.max(1, Math.round(edge * h / w))}
      : {width: Math.max(1, Math.round(edge * w / h)), height: Math.round(edge)};
  }

  function pen(scene, width, height, margin) {
    const [x0, y0, x1, y1] = extent(scene);
    const pad = Math.round(Math.min(width, height) * margin);
    const s = Math.min((width - pad * 2) / Math.max(1e-6, x1 - x0), (height - pad * 2) / Math.max(1e-6, y1 - y0));
    const ox = (width - (x1 - x0) * s) / 2 - x0 * s, oy = (height - (y1 - y0) * s) / 2 - y0 * s;
    const {S, shade, strength} = scene.sun;
    const lift = Math.max(S[2], 0.2);
    return {s, ox, oy, S, shade, strength, ink: Math.max(0.6, Math.min(3, s * 0.025)),
      P: (x, y, z) => [(x - y) * s + ox, ((x + y) / 2 - z * KZ) * s + oy],
      /* One sun for every surface: a face turned to it is lighter, a face
         turned away darker, toward the scene's own shadow colour. */
      light(colour, n) {
        const l = Math.hypot(n[0], n[1], n[2]) || 1;
        const f = Math.max(0, Math.min(1.25, (n[0] * S[0] + n[1] * S[1] + n[2] * S[2]) / l / lift));
        return f >= 1 ? kit.mix(colour, '#ffffff', (f - 1) * 0.55 * strength)
          : kit.mix(colour, shade, (1 - f) * 0.5 * strength);
      }};
  }
  function path(ctx, pts) {
    ctx.beginPath();
    pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
  }
  /* Sheet units at height z, as a canvas transform. */
  function planeTransform(ctx, scene, p, z) {
    const {m} = scene.sheet, t = scene.turn;
    const r00 = [1, 0, -1, 0][t], r10 = [0, 1, 0, -1][t], r01 = -r10, r11 = r00;
    const c = scene.centre;
    const tx = c[0] - r00 * c[0] - r01 * c[1], ty = c[1] - r10 * c[0] - r11 * c[1];
    const sm = p.s * m;
    ctx.setTransform(sm * (r00 - r10), sm * (r00 + r10) / 2, sm * (r01 - r11), sm * (r01 + r11) / 2,
      p.s * (tx - ty) + p.ox, p.s * ((tx + ty) / 2 - z * KZ) + p.oy);
  }

  /* One plan object, exactly as drawn, under whatever plane transform is set. */
  function drawDecal(ctx, scene, item, images) {
    const paths = scene.geometry.get(item);
    if (!paths) return;
    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, Number(item.opacity ?? 1)));
    if (item.kind === 'art' && item.asset && images?.get(item.asset)) {
      const m = transforms.linear(item), H = scene.sheet.height;
      ctx.transform(m[0][0], m[1][0], m[0][1], m[1][1], item.x * 10, item.y * H / 100);
      try { ctx.drawImage(images.get(item.asset), -1, -1, 2, 2); } catch (_error) { /* an image still decoding draws next time */ }
      ctx.restore();
      return;
    }
    const width = Number(item.width) || 1;
    const cap = item.cap && item.cap !== 'auto' ? item.cap : item.kind === 'path' && (item.dash || 'solid') === 'solid' ? 'round' : 'butt';
    ctx.lineCap = cap;
    ctx.lineJoin = item.join || 'round';
    ctx.lineWidth = width;
    ctx.setLineDash(item.dash === 'dashed' ? [width * 5, width * 3] : item.dash === 'dotted' ? [width, width * 2] : []);
    for (const p of paths) {
      ctx.beginPath();
      p.points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      if (p.closed) ctx.closePath();
      if (p.closed && p.fill && kit.rgb(item.fill)) { ctx.fillStyle = item.fill; ctx.fill(); }
      if (kit.rgb(item.stroke) && width > 0) { ctx.strokeStyle = item.stroke; ctx.stroke(); }
    }
    ctx.restore();
  }
  function drawPlane(ctx, scene, p, z, clip, content) {
    ctx.save();
    path(ctx, clip.map(q => p.P(q[0], q[1], z)));
    ctx.clip();
    planeTransform(ctx, scene, p, z);
    content();
    ctx.restore();
  }
  function drawDecals(ctx, scene, p, decals, images, finish) {
    for (const item of decals) {
      drawDecal(ctx, scene, item, images);
      if (finish && finish !== 'none' && FLOORISH.test(item.name || '') && kit.rgb(item.fill)) {
        const pts = scene.geometry.get(item).filter(q => q.closed);
        if (!pts.length) continue;
        ctx.save();
        ctx.beginPath();
        for (const q of pts) { q.points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath(); }
        ctx.clip();
        const [x0, y0, x1, y1] = bounds(pts.flatMap(q => q.points));
        kit.floorFinish(ctx, finish, {x0, y0, x1, y1}, scene.sheet.m, p.s * scene.sheet.m, item.fill, kit.MATERIAL.ink, item.id || 'floor');
        ctx.restore();
      }
    }
  }
  function drawGrid(ctx, scene, p, rect) {
    const spec = scene.scene;
    if (spec.grid === 'none' || !scene.options.grid) return;
    const step = 1000 / Number(spec.columns);
    ctx.strokeStyle = kit.rgba(spec.color, Math.max(0, Math.min(1, Number(spec.opacity))));
    ctx.lineWidth = Math.max(0.6 / (p.s * scene.sheet.m), 1);
    ctx.beginPath();
    if (spec.grid === 'square') {
      for (let x = 0; x <= 1000 + 1e-6; x += step) { if (x < rect.x0 - 1e-6 || x > rect.x1 + 1e-6) continue; ctx.moveTo(x, rect.y0); ctx.lineTo(x, rect.y1); }
      for (let y = 0; y <= scene.sheet.height + 1e-6; y += step) { if (y < rect.y0 - 1e-6 || y > rect.y1 + 1e-6) continue; ctx.moveTo(rect.x0, y); ctx.lineTo(rect.x1, y); }
    } else {
      const radius = step / Math.sqrt(3);
      for (let row = -1; row < Math.ceil(scene.sheet.height / (radius * 1.5)) + 2; row += 1) {
        for (let col = -1; col < Number(spec.columns) + 2; col += 1) {
          const x = (col + (row % 2 ? 0.5 : 0)) * step, y = row * radius * 1.5;
          for (let i = 0; i <= 6; i += 1) {
            const a = (60 * i - 30) * Math.PI / 180, px = x + radius * Math.cos(a), py = y + radius * Math.sin(a);
            if (i) ctx.lineTo(px, py); else ctx.moveTo(px, py);
          }
        }
      }
    }
    ctx.stroke();
  }
  function drawShadows(ctx, scene, p, level, z) {
    const list = scene.shadows.get(level);
    if (!list || !list.length) return;
    ctx.beginPath();
    for (const poly of list) {
      poly.forEach(([x, y], i) => { const [sx, sy] = p.P(x, y, z); if (i) ctx.lineTo(sx, sy); else ctx.moveTo(sx, sy); });
      ctx.closePath();
    }
    ctx.fillStyle = kit.rgba(p.shade, 0.42 * p.strength);
    ctx.fill('nonzero');
  }

  function faceTransform(ctx, p, a, b, z0) {
    const O = p.P(a[0], a[1], z0), E = p.P(b[0], b[1], z0), L = length(sub(b, a)) || 1;
    ctx.setTransform((E[0] - O[0]) / L, (E[1] - O[1]) / L, 0, -KZ * p.s, O[0], O[1]);
  }
  function drawPrism(ctx, scene, p, part, images) {
    const {poly, z0, z1} = part, real = part.real || poly.map(() => true), ns = normals(poly);
    for (let i = 0; i < poly.length; i += 1) {
      const n = ns[i];
      if (real[i] === false || n[0] + n[1] <= 1e-9) continue;
      const a = poly[i], b = poly[(i + 1) % poly.length];
      const quad = [p.P(a[0], a[1], z0), p.P(b[0], b[1], z0), p.P(b[0], b[1], z1), p.P(a[0], a[1], z1)];
      if (real[i] !== true) {
        path(ctx, quad);
        ctx.fillStyle = p.light(part.side, [n[0], n[1], 0]);
        ctx.fill();
        continue;
      }
      path(ctx, quad);
      ctx.fillStyle = p.light(part.side, [n[0], n[1], 0]);
      ctx.fill();
      const finish = part.faces?.[i] || part.finish;
      const L = length(sub(b, a));
      const along = unit(sub(b, a));
      // A wall's windows are placed on its centre line before any cutting;
      // a face shows the ones that run along it, on either side of the wall.
      const windows = (part.windows || []).filter(w => (w.edge !== undefined ? w.edge === i
        : Math.abs(cross(w.dir, along)) < 1e-3 && Math.abs(cross(along, sub(w.mid, a))) <= w.half + 0.05));
      const doors = (part.doors || []).filter(d => d.edge === i);
      if ((finish || windows.length || doors.length) && (z1 - z0) * p.s * KZ > 6) {
        ctx.save();
        path(ctx, quad);
        ctx.clip();
        faceTransform(ctx, p, a, b, z0);
        const px = p.s;
        if (finish) kit.wallFinish(ctx, finish, {length: L, z0: 0, z1: z1 - z0, base: part.side, ink: part.ink, px, seed: part.seed + ':' + i});
        for (const w of windows) {
          let spec = w;
          if (w.edge === undefined) {
            const at = dot(along, sub(w.mid, a));
            if (at - w.width / 2 < 0.05 || at + w.width / 2 > L - 0.05) continue;
            spec = {u0: at - w.width / 2, u1: at + w.width / 2, v0: w.v0, v1: w.v1};
          }
          kit.drawWindow(ctx, spec, part.side, part.ink, px);
        }
        for (const d of doors) kit.doorway(ctx, d, part.side, part.ink, px);
        ctx.restore();
      }
      path(ctx, quad);
      ctx.strokeStyle = part.ink;
      ctx.lineWidth = p.ink;
      ctx.stroke();
    }
    const top = poly.map(q => p.P(q[0], q[1], z1));
    path(ctx, top);
    const topColour = p.light(part.top, [0, 0, 1]);
    ctx.fillStyle = topColour;
    ctx.fill();
    // Neighbouring tops meet on shared edges; a hairline of their own colour
    // keeps the antialiasing seam from showing as a crack.
    ctx.strokeStyle = topColour;
    ctx.lineWidth = 0.75;
    ctx.stroke();
    if (part.slab) {
      const {level, sheet} = part.slab;
      drawPlane(ctx, scene, p, z1, poly, () => {
        kit.floorFinish(ctx, scene.options.floors, sheet, scene.sheet.m, p.s * scene.sheet.m, part.top, kit.MATERIAL.ink, 'slab' + level);
        drawDecals(ctx, scene, p, scene.groundDecals.get(level) || [], images, scene.options.floors);
        if (level === scene.shown) drawGrid(ctx, scene, p, sheet);
      });
      ctx.save();
      path(ctx, top);
      ctx.clip();
      drawShadows(ctx, scene, p, level, z1);
      ctx.restore();
    }
    if (part.drape && part.drape.decals.length) {
      drawPlane(ctx, scene, p, z1, poly, () => drawDecals(ctx, scene, p, part.drape.decals, images, null));
    }
    ctx.strokeStyle = part.ink;
    ctx.lineWidth = p.ink;
    ctx.beginPath();
    for (let i = 0; i < poly.length; i += 1) {
      if (real[i] !== true) continue;
      const [x0, y0] = top[i], [x1, y1] = top[(i + 1) % top.length];
      ctx.moveTo(x0, y0); ctx.lineTo(x1, y1);
    }
    ctx.stroke();
  }
  /* Shade across a round thing's visible side: its normals sweep from the
     left silhouette, through the one facing the viewer, to the right one. */
  function sideGradient(ctx, p, colour, x0, x1, y, tilt = 0) {
    const g = ctx.createLinearGradient(x0, y, x1, y);
    const toward = [Math.SQRT1_2, Math.SQRT1_2], right = [Math.SQRT1_2, -Math.SQRT1_2];
    for (let i = 0; i <= 6; i += 1) {
      const t = -1 + i / 3, c = Math.sqrt(Math.max(0, 1 - t * t));
      const n = [toward[0] * c + right[0] * t, toward[1] * c + right[1] * t];
      g.addColorStop(i / 6, p.light(colour, [n[0] * Math.cos(tilt), n[1] * Math.cos(tilt), Math.sin(tilt)]));
    }
    return g;
  }
  function drawCylinder(ctx, scene, p, part, images) {
    const T = p.P(part.c[0], part.c[1], part.z1), B = p.P(part.c[0], part.c[1], part.z0);
    const rx = part.r * Math.SQRT2 * p.s, ry = rx / 2;
    ctx.beginPath();
    ctx.moveTo(T[0] - rx, T[1]);
    ctx.lineTo(B[0] - rx, B[1]);
    ctx.ellipse(B[0], B[1], rx, ry, 0, Math.PI, 0, true);
    ctx.lineTo(T[0] + rx, T[1]);
    ctx.ellipse(T[0], T[1], rx, ry, 0, 0, Math.PI, false);
    ctx.closePath();
    ctx.fillStyle = sideGradient(ctx, p, part.side, T[0] - rx, T[0] + rx, T[1]);
    ctx.fill();
    ctx.strokeStyle = part.ink;
    ctx.lineWidth = p.ink;
    ctx.stroke();
    const rings = (part.bands || []).map(t => ({t, colour: part.bandColour || part.ink, width: Math.max(p.ink * 1.6, 0.035 * p.s)}));
    if (part.finish === 'stone' && 0.42 * p.s * KZ > 4) {
      for (let v = 0.42; v < part.z1 - part.z0 - 0.05; v += 0.42) rings.push({t: v / (part.z1 - part.z0), colour: kit.rgba(kit.mix(part.side, part.ink, 0.45), 0.55), width: p.ink * 0.8});
    }
    for (const ring of rings) {
      const y = B[1] + (T[1] - B[1]) * ring.t;
      ctx.beginPath();
      ctx.ellipse(B[0], y, rx, ry, 0, 0, Math.PI, false);
      ctx.strokeStyle = ring.colour;
      ctx.lineWidth = ring.width;
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.ellipse(T[0], T[1], rx, ry, 0, 0, Math.PI * 2);
    ctx.fillStyle = p.light(part.top || part.side, [0, 0, 1]);
    ctx.fill();
    if (part.drape && part.drape.decals.length) {
      drawPlane(ctx, scene, p, part.z1, part.drape.clip, () => drawDecals(ctx, scene, p, part.drape.decals, images, null));
    }
    ctx.beginPath();
    ctx.ellipse(T[0], T[1], rx, ry, 0, 0, Math.PI * 2);
    ctx.strokeStyle = part.ink;
    ctx.lineWidth = p.ink;
    ctx.stroke();
  }
  function drawCone(ctx, p, part) {
    const B = p.P(part.c[0], part.c[1], part.z0), A = p.P(part.c[0], part.c[1], part.z1);
    const rx = part.r * Math.SQRT2 * p.s, ry = rx / 2, h = B[1] - A[1];
    const tilt = Math.atan2(part.r, Math.max(1e-6, part.z1 - part.z0));
    ctx.beginPath();
    if (h > ry * 1.001) {
      const t1 = Math.asin(-ry / h), t2 = Math.PI - t1;
      ctx.moveTo(A[0], A[1]);
      ctx.lineTo(B[0] + rx * Math.cos(t1), B[1] + ry * Math.sin(t1));
      ctx.ellipse(B[0], B[1], rx, ry, 0, t1, t2, false);
      ctx.closePath();
    } else {
      ctx.ellipse(B[0], B[1], rx, ry, 0, 0, Math.PI * 2);
    }
    ctx.fillStyle = sideGradient(ctx, p, part.color, B[0] - rx, B[0] + rx, B[1], tilt);
    ctx.fill();
    ctx.strokeStyle = part.ink;
    ctx.lineWidth = p.ink;
    ctx.stroke();
  }
  function drawBall(ctx, p, part) {
    const zc = (part.z0 + part.z1) / 2, C = p.P(part.c[0], part.c[1], zc), R = part.r * Math.SQRT2 * p.s;
    const S = p.S, toward = [S[0] - S[1], (S[0] + S[1]) / 2 - S[2] * KZ], l = Math.hypot(...toward) || 1;
    const g = ctx.createRadialGradient(C[0] + toward[0] / l * R * 0.35, C[1] + toward[1] / l * R * 0.35, R * 0.05, C[0], C[1], R);
    g.addColorStop(0, p.light(part.color, S));
    g.addColorStop(1, p.light(part.color, [-S[0], -S[1], 0.15]));
    ctx.beginPath();
    ctx.arc(C[0], C[1], R, 0, Math.PI * 2);
    ctx.fillStyle = g;
    ctx.fill();
    ctx.strokeStyle = part.ink;
    ctx.lineWidth = p.ink;
    ctx.stroke();
  }
  function drawSolid(ctx, p, part) {
    const all = part.faces.flatMap(f => f.pts);
    const centre = [0, 1, 2].map(k => all.reduce((s, q) => s + q[k], 0) / all.length);
    for (const face of part.faces) {
      if (face.hidden) continue;
      const q = face.pts, n = [0, 0, 0];
      for (let i = 0; i < q.length; i += 1) {
        const a = q[i], b = q[(i + 1) % q.length];
        n[0] += (a[1] - b[1]) * (a[2] + b[2]); n[1] += (a[2] - b[2]) * (a[0] + b[0]); n[2] += (a[0] - b[0]) * (a[1] + b[1]);
      }
      const fc = [0, 1, 2].map(k => q.reduce((s, v) => s + v[k], 0) / q.length);
      if (n[0] * (fc[0] - centre[0]) + n[1] * (fc[1] - centre[1]) + n[2] * (fc[2] - centre[2]) < 0) { n[0] = -n[0]; n[1] = -n[1]; n[2] = -n[2]; }
      if (n[0] * VIEW[0] + n[1] * VIEW[1] + n[2] * VIEW[2] <= 1e-9) continue;
      const screen = q.map(v => p.P(v[0], v[1], v[2]));
      path(ctx, screen);
      const colour = p.light(face.color, n);
      ctx.fillStyle = colour;
      ctx.fill();
      if (face.finish === 'tiles' && q.length === 4) {
        // Courses of tiles, eave to ridge.
        const [e0, e1, r1, r0] = q, slope = Math.hypot(r0[0] - e0[0], r0[1] - e0[1], r0[2] - e0[2]);
        const courses = Math.floor(slope / 0.32);
        if (courses > 1 && 0.32 * p.s > 3) {
          ctx.save();
          path(ctx, screen); ctx.clip();
          ctx.strokeStyle = kit.rgba(kit.mix(face.color, part.ink, 0.5), 0.5);
          ctx.lineWidth = p.ink * 0.8;
          ctx.beginPath();
          for (let i = 1; i < courses; i += 1) {
            const t = i / courses, a = e0.map((v, k) => v + (r0[k] - v) * t), b = e1.map((v, k) => v + (r1[k] - v) * t);
            const A = p.P(...a), Bp = p.P(...b);
            ctx.moveTo(A[0], A[1]); ctx.lineTo(Bp[0], Bp[1]);
          }
          ctx.stroke();
          ctx.restore();
        }
      }
      path(ctx, screen);
      ctx.strokeStyle = part.ink;
      ctx.lineWidth = p.ink;
      ctx.stroke();
    }
  }
  function drawPart(ctx, scene, p, part, images) {
    if (part.type === 'prism') drawPrism(ctx, scene, p, part, images);
    else if (part.type === 'cyl') drawCylinder(ctx, scene, p, part, images);
    else if (part.type === 'cone') drawCone(ctx, p, part);
    else if (part.type === 'ball') drawBall(ctx, p, part);
    else if (part.type === 'solid') drawSolid(ctx, p, part);
    else if (part.type === 'mark') kit.drawMark(ctx, p, part);
  }
  function drawGround(ctx, scene, p, images) {
    const g = scene.ground, bg = scene.scene.background, ink = kit.MATERIAL.ink;
    const ns = normals(g.poly);
    for (let i = 0; i < g.poly.length; i += 1) {
      const n = ns[i];
      if (n[0] + n[1] <= 1e-9) continue;
      const a = g.poly[i], b = g.poly[(i + 1) % g.poly.length];
      const quad = [p.P(a[0], a[1], -g.thickness), p.P(b[0], b[1], -g.thickness), p.P(b[0], b[1], 0), p.P(a[0], a[1], 0)];
      path(ctx, quad);
      ctx.fillStyle = p.light(kit.mix(bg, ink, 0.28), [n[0], n[1], 0]);
      ctx.fill();
      ctx.strokeStyle = kit.mix(bg, ink, 0.6);
      ctx.lineWidth = p.ink;
      ctx.stroke();
    }
    const top = g.poly.map(q => p.P(q[0], q[1], 0));
    path(ctx, top);
    ctx.fillStyle = bg;
    ctx.fill();
    const sheet = g.sheet;
    drawPlane(ctx, scene, p, 0, g.poly, () => {
      kit.floorFinish(ctx, scene.options.ground, sheet, scene.sheet.m, p.s * scene.sheet.m, bg, ink, 'ground');
      drawDecals(ctx, scene, p, g.decals, images, scene.options.floors);
      if (scene.shown === g.level) drawGrid(ctx, scene, p, sheet);
    });
    ctx.save();
    path(ctx, top);
    ctx.clip();
    drawShadows(ctx, scene, p, g.level, 0);
    ctx.restore();
    path(ctx, top);
    ctx.strokeStyle = kit.mix(bg, ink, 0.6);
    ctx.lineWidth = p.ink;
    ctx.stroke();
  }

  /* Draw a model onto a 2D canvas context of `width` by `height` pixels.
     `background` is a colour, or null for a transparent sheet. */
  function render(ctx, scene, {width, height, background = null, images = null, margin = 0.04, now = null, selected = null} = {}) {
    const clock = now || (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()));
    const started = clock();
    if (!scene.ordered) scene.ordered = order(scene.units);
    const p = pen(scene, width, height, margin);
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (background) { ctx.fillStyle = background; ctx.fillRect(0, 0, width, height); }
    ctx.lineJoin = 'round';
    drawGround(ctx, scene, p, images);
    if (scene.fog) drawFog(ctx, scene, p);
    for (const u of scene.ordered.units) {
      // A piece of furniture is several solids; they are ordered among
      // themselves the same way the pieces are ordered among each other.
      u.drawParts ||= u.parts.length > 1 ? order(u.parts.map((part, i) => ({id: u.id + ':' + i, part,
        poly: partPoly(part), z0: part.z0, z1: part.z1, index: i}))).units.map(v => v.part) : u.parts;
      for (const part of u.drawParts) {
        ctx.save();
        drawPart(ctx, scene, p, part, images);
        ctx.restore();
      }
    }
    if (scene.lighting) drawLighting(ctx, scene, p, width, height);
    if (scene.captions.length) drawCaptions(ctx, scene, p, width, height);
    if (selected?.size) drawSelection(ctx, scene, p, selected);
    ctx.restore();
    return {ms: clock() - started, units: scene.units.length, cycles: scene.ordered.cycles, scale: p.s};
  }

  /* The fog lying on the floor, painted in the sheet's own plane: what the
     players have not seen of the floor and whatever lies flat on it. The
     standing pieces under it were left out of the model. */
  function drawFog(ctx, scene, p) {
    const painter = fogPainter();
    if (!painter) return;
    const H = scene.sheet.height;
    // About a pixel of fog per pixel of floor, so an 8K export has clean edges.
    const across = Math.max(256, Math.min(4096, Math.round(1000 * p.s * scene.sheet.m)));
    const mask = sheetLike(ctx, across, Math.max(1, Math.round(across * H / 1000)));
    painter.paint(mask.getContext('2d'), mask.width, mask.height, scene.fog.steps);
    drawPlane(ctx, scene, p, 0, scene.ground.poly, () => ctx.drawImage(mask, 0, 0, 1000, H));
  }
  /* A canvas the size of the picture, for a layer composited onto it. */
  function sheetLike(ctx, width, height) {
    if (typeof OffscreenCanvas !== 'undefined') return new OffscreenCanvas(width, height);
    const made = ctx.canvas.ownerDocument.createElement('canvas');
    made.width = width; made.height = height;
    return made;
  }
  /* The plan's lighting, stood up: the dark over the whole picture, lifted
     where each lamp's pool lies on the floor shown (the same smooth falloff
     as world/map_lighting.py), a warm glow in the pool, and the lamp itself. */
  function drawLighting(ctx, scene, p, width, height) {
    const L = scene.lighting, z = scene.elevation.get(scene.shown) ?? 0;
    // The dark is smooth, so it is worked out at most 2,048 pixels across and
    // stretched: an 8K export does not need a second 8K canvas for it.
    const k = Math.min(1, 2048 / Math.max(width, height));
    const layer = sheetLike(ctx, Math.max(1, Math.round(width * k)), Math.max(1, Math.round(height * k)));
    const dark = layer.getContext('2d');
    dark.fillStyle = kit.rgba(L.shade, L.darkness);
    dark.fillRect(0, 0, layer.width, layer.height);
    // A circle on the floor is an ellipse in the picture: draw it in the
    // floor's own plane, radius r across and r / 2 down after projection.
    const pool = (target, light, stops, scale = 1) => {
      const [cx, cy] = p.P(light.c[0], light.c[1], z);
      const rx = light.r * p.s * Math.SQRT2, ry = rx / 2;
      target.save();
      target.setTransform(scale, 0, 0, scale * ry / rx, 0, scale * (cy - cy * ry / rx));
      const gradient = target.createRadialGradient(cx, cy, 0, cx, cy, rx);
      for (const [at, colour] of stops) gradient.addColorStop(at, colour);
      target.fillStyle = gradient;
      target.beginPath(); target.arc(cx, cy, rx, 0, Math.PI * 2); target.fill();
      target.restore();
    };
    const falloff = (light, step) => {
      const inner = 1 - light.softness;
      if (step <= inner) return 1;
      if (!light.softness) return 0;
      const t = (step - inner) / light.softness;
      return 1 - t * t * (3 - 2 * t);
    };
    dark.globalCompositeOperation = 'destination-out';
    for (const light of L.lights) {
      pool(dark, light, [0, .2, .4, .6, .8, .9, 1].map(step => [step, `rgba(0,0,0,${falloff(light, step) * light.intensity})`]), k);
    }
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    // Only over what is drawn: a transparent export stays transparent.
    ctx.globalCompositeOperation = 'source-atop';
    ctx.drawImage(layer, 0, 0, width, height);
    ctx.globalCompositeOperation = 'source-over';
    for (const light of L.lights) {
      pool(ctx, light, [0, .5, 1].map(step => [step, kit.rgba(light.color, Math.min(.32, .24 * falloff(light, step) * light.intensity))]));
      // The lamp: a small flame where it hangs, and its halo.
      const [lx, ly] = p.P(light.c[0], light.c[1], z + LAMP_M);
      const flame = Math.max(2, FLAME_M * p.s * KZ * 2);
      const halo = ctx.createRadialGradient(lx, ly, 0, lx, ly, flame * 4);
      halo.addColorStop(0, kit.rgba(light.color, .85 * light.intensity + .15));
      halo.addColorStop(1, kit.rgba(light.color, 0));
      ctx.fillStyle = halo;
      ctx.beginPath(); ctx.arc(lx, ly, flame * 4, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = kit.mix(light.color, '#ffffff', .6);
      ctx.strokeStyle = kit.mix(light.color, kit.MATERIAL.ink, .5);
      ctx.lineWidth = Math.max(0.6, p.ink * .6);
      ctx.beginPath(); ctx.arc(lx, ly, flame, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    ctx.restore();
  }
  const CAPTION_FONTS = {serif: 'Georgia, "Times New Roman", serif', italic: 'italic Georgia, serif',
    display: '"Archivo", "Helvetica Neue", Arial, sans-serif', layer: 'Georgia, "Times New Roman", serif'};
  /* Captions on the picture: a place's name upright over the ground it
     names, a title where the author put it on the page. */
  function drawCaptions(ctx, scene, p, width, height) {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round';
    for (const caption of scene.captions) {
      const px = Math.max(8, Math.min(width, height) * 0.028 * caption.size);
      const face = CAPTION_FONTS[caption.font] || CAPTION_FONTS.layer;
      ctx.font = face.startsWith('italic') ? `italic ${Math.round(px)}px ${face.slice(7)}` : `${Math.round(px)}px ${face}`;
      const [x, y] = caption.at ? p.P(caption.at[0], caption.at[1], 0.4)
        : [caption.page[0] / 100 * width, caption.page[1] / 100 * height];
      ctx.lineWidth = Math.max(2, px * 0.22);
      ctx.strokeStyle = 'rgba(247,241,226,0.85)';
      ctx.strokeText(caption.text, x, y);
      ctx.fillStyle = {region: '#3d3328', terrain: '#44513a', river: '#355f78', road: '#5b4635'}[caption.role] || kit.MATERIAL.ink;
      ctx.fillText(caption.text, x, y);
    }
    ctx.restore();
  }
  /* The picked objects, outlined where they stand. */
  function drawSelection(ctx, scene, p, selected) {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.strokeStyle = '#2879cd';
    ctx.lineWidth = Math.max(1.5, p.ink * 1.4);
    ctx.setLineDash([6, 4]);
    for (const u of scene.units) {
      if (!u.object || !selected.has(u.object)) continue;
      const pts = [];
      for (const [x, y] of u.poly) { pts.push(p.P(x, y, u.z0)); pts.push(p.P(x, y, u.z1)); }
      path(ctx, hull(pts));
      ctx.stroke();
    }
    for (const [level, decals] of scene.groundDecals) {
      const z = scene.elevation.get(level) ?? 0;
      for (const item of decals) {
        if (!selected.has(item.id)) continue;
        for (const q of scene.geometry.get(item) || []) {
          const pts = q.points.map(([u, v]) => { const w = scene.toView(u, v); return p.P(w[0], w[1], z); });
          ctx.beginPath();
          pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
          if (q.closed) ctx.closePath();
          ctx.stroke();
        }
      }
    }
    ctx.restore();
  }

  /* The object a reader sees at a pixel of a picture drawn at `width` by
     `height`: the piece met highest along the line of sight through it --
     `hitHeight`, the same exact test the depth order is proved against --
     or, where that is a floor, the drawing lying on that floor under the
     point, the topmost first. Null when the pixel shows neither. */
  function pick(scene, {width, height, margin = 0.04}, px, py) {
    const p = pen(scene, width, height, margin);
    const sx = (px - p.ox) / p.s, sy = (py - p.oy) / p.s;
    const hit = nearest(scene.units, sx, sy);
    if (hit?.object) return hit.object;
    const slab = hit?.kind === 'slab' ? hit.parts[0].slab : null;
    const level = slab ? slab.level : scene.base;
    const z = hit ? hit.z1 : 0;
    if (hit && !slab) return null;
    // The point on that floor, in sheet units.
    const [u, v] = scene.fromView(sy + z * KZ + sx / 2, sy + z * KZ - sx / 2);
    if (scene.fog?.at(u / 10, v * 100 / scene.sheet.height)) return null;
    const decals = level === scene.base ? scene.ground.decals : scene.groundDecals.get(level) || [];
    const reach = 4 / (p.s * scene.sheet.m);
    for (let i = decals.length - 1; i >= 0; i -= 1) {
      const item = decals[i];
      for (const q of scene.geometry.get(item) || []) {
        if (q.closed && inside([u, v], q.points)) return item.id;
        const tolerance = Math.max(reach, Number(item.width || 1) / 2);
        for (let j = 0; j + 1 < q.points.length + (q.closed ? 1 : 0); j += 1) {
          const a = q.points[j], b = q.points[(j + 1) % q.points.length];
          const d = sub(b, a), t = Math.max(0, Math.min(1, dot(sub([u, v], a), d) / (dot(d, d) || 1)));
          if (Math.hypot(u - a[0] - d[0] * t, v - a[1] - d[1] * t) <= tolerance) return item.id;
        }
      }
    }
    return null;
  }

  /* A drag across a picture drawn at `width` by `height`, as a move on the
     plan in sheet percent. On a level floor a step across the picture is a
     step along the floor whatever the floor's height, so the inverse of the
     projection is exact: screen x = x - y and screen y = (x + y) / 2 give
     x = sy + sx / 2 and y = sy - sx / 2, then the turn is undone. */
  function dragDelta(scene, {width, height, margin = 0.04}, dpx, dpy) {
    const p = pen(scene, width, height, margin), sx = dpx / p.s, sy = dpy / p.s;
    const [cx, cy] = scene.centre, a = scene.fromView(cx, cy), b = scene.fromView(cx + sy + sx / 2, cy + sy - sx / 2);
    return {x: (b[0] - a[0]) / 10, y: (b[1] - a[1]) * 100 / scene.sheet.height};
  }
  /* Where an object's standing pieces are in the picture, in pixels: one
     outline each, for showing a piece being dragged. */
  function outline(scene, {width, height, margin = 0.04}, id) {
    const p = pen(scene, width, height, margin), result = [];
    for (const u of scene.units) {
      if (u.object !== id) continue;
      const pts = [];
      for (const [x, y] of u.poly) { pts.push(p.P(x, y, u.z0)); pts.push(p.P(x, y, u.z1)); }
      result.push(hull(pts));
    }
    return result;
  }

  return {KZ, VIEW, DEPTH_Z, UNIT_METRES, DEFAULTS, project, hull, overlaps, separation, subtract, convexPieces,
    wallQuads, compare, order, hitHeight, nearest, pick, model, size, extent, render, signedArea, oriented, bestTurn, CORNERS,
    fogCover, dragDelta, outline};
}));
