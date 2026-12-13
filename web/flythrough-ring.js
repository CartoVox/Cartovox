/* Explore in 3D on a ringworld, the parts that need no graphics card
   (web/flythrough.js draws with them): the unrolled floor bent onto the
   inside of its cylinder, the floor cut into arcs, the rim walls, the
   lamp's day and the shadow screens' night, and the Arch seen from the
   floor.

   The viewer keeps the camera and every map position in the flat scene of
   web/flythrough-core.js: x east (along the ring, spinward on the map),
   z south (across the belt), y the height drawn above sea level, the map's
   middle at x = 0. A flat point is drawn on the ring by `bend`: the ring's
   axis runs along z through (0, R, ·), so the floor at x = 0 stays at the
   origin and the floor ahead and behind curves up toward the axis, R the
   radius the floor's own length closes into (circumference over two pi,
   world/flythrough.py ``flat_payload``). Near the camera the bent scene is
   the flat one; a full turn of x returns to the same place.

   The light follows world/ringworld.py: ``clock_offset`` and ``lit_at``
   decide where it is night at an hour (`litAt`), as the map's Day & night
   does, and the shadow screens are placed where they cast those bands.

   Loads with the World workspace, beside flythrough-core.js. */
(function attachAtlasFlythroughRing(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlythroughRing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flythroughRingModule() {
  'use strict';
  const TAU = 2 * Math.PI;
  /* Quads an arc or a band of the floor is cut at, at most. */
  const PIECE = 64;
  /* The floor is cut into this many arcs at least and at most. */
  const ARCS = Object.freeze([12, 24]);
  /* Where the shadow screens circle, as a share of the radius. */
  const SCREEN_RADIUS = 0.2;
  /* The screens' soft edge, as a share of the lighting cycle. */
  const PENUMBRA = 0.004;
  /* The highest anything stands over the floor, the camera too, as a share
     of the radius: past the axis a point comes out on the far side. A
     small habitat's rims reach the axis (its end walls). */
  const CEILING = 0.97;
  /* How high the eye stands over the floor in the Arch view, metres drawn,
     on a ring large enough (`limits`). */
  const ARCH_EYE = 200;

  /* The ring a ground is bent into, from its header (null on a flat ground). */
  function ringOf(header) {
    const ring = header?.ring;
    if (!ring || !(ring.radius_m > 0)) return null;
    return {
      radius: ring.radius_m,
      circumference: header.extent_m[0],
      width: header.extent_m[1],
      rimHeight: Math.max(0, Number(ring.rim_height_m) || 0),
      airHolder: ring.air_holder || 'walls',
      /* A field set in from each edge (world/ringworld.py airless): metres
         in from the belt's edge, 0 where it stands at the edge. */
      fieldInset: ring.air_holder === 'field'
        ? Math.max(0, Math.min(Number(ring.field_inset_m) || 0, 0.4 * header.extent_m[1])) : 0,
      worn: Boolean(ring.wall_wear && ring.wall_wear !== 'none'),
      light: ring.light || 'central',
      daylight: Math.max(0, Math.min(1, Number(ring.daylight) || 0.5)),
      screens: Math.max(1, Math.round(Number(ring.screens) || 1)),
      direction: ring.direction < 0 ? -1 : 1,
      cycleHours: Number(ring.cycle_hours) > 0 ? Number(ring.cycle_hours) : 24,
    };
  }

  /* The field set in from the edge on `side` (-1 north, 1 south): a sheet
     standing `height` over the floor at z = side (W/2 - inset), all the way
     round, and the points of its foot for a line. Null where the field
     stands at the edge (no inset), or the air is held otherwise. */
  function fieldSheet(ring, side, height, segments = 512, floorAt = null) {
    if (!(ring.fieldInset > 0)) return null;
    const z = side * (ring.width / 2 - ring.fieldInset);
    const count = segments + 1;
    const positions = new Float32Array(count * 2 * 3), foot = new Float32Array(count * 3);
    const index = [];
    for (let k = 0; k < count; k++) {
      const x = -ring.circumference / 2 + ring.circumference * k / segments;
      // The foot rides the ground (or the sea) along the field's line.
      const base = floorAt ? Math.max(0, Number(floorAt(x, z)) || 0) : 0;
      bend(ring, x, base, z, positions, k * 6);
      bend(ring, x, base + height, z, positions, k * 6 + 3);
      bend(ring, x, base, z, foot, k * 3);
      if (k < segments) {
        const a = 2 * k, b = a + 1, c = a + 2, d = a + 3;
        index.push(a, c, b, b, c, d);
      }
    }
    return { z, positions, index: new Uint32Array(index), foot };
  }

  /* x east brought into [-C/2, C/2): one place has one position. */
  function wrapX(ring, x) {
    const c = ring.circumference;
    return ((x + c / 2) % c + c) % c - c / 2;
  }

  /* The short way from x `a` to x `b` round the ring. */
  function deltaX(ring, a, b) { return wrapX(ring, b - a); }

  /* The angle round the ring of flat x. */
  function angleOf(ring, x) { return x / ring.radius; }

  /* A flat point (x east, y drawn height, z south) on the ring. */
  function bend(ring, x, y, z, out = [0, 0, 0], at = 0) {
    const angle = x / ring.radius, reach = Math.max(ring.radius - y, ring.radius * (1 - CEILING));
    out[at] = reach * Math.sin(angle);
    out[at + 1] = ring.radius - reach * Math.cos(angle);
    out[at + 2] = z;
    return out;
  }

  /* A point of the ring's scene back on the flat scene: x round the ring
     (in [-C/2, C/2)), y the height above the floor's sea level, z across. */
  function unbend(ring, px, py, pz) {
    const reach = Math.hypot(px, ring.radius - py);
    return { x: wrapX(ring, Math.atan2(px, ring.radius - py) * ring.radius), y: ring.radius - reach, z: pz };
  }

  /* The floor's frame at flat x: along (spinward), up (toward the axis)
     and across (z), as scene vectors. */
  function frameAt(ring, x) {
    const angle = x / ring.radius, c = Math.cos(angle), s = Math.sin(angle);
    return { along: [c, s, 0], up: [-s, c, 0], across: [0, 0, 1] };
  }

  /* A flat direction (or normal) at x turned into the ring's scene. */
  function turn(ring, x, dx, dy, dz, out = [0, 0, 0], at = 0) {
    const angle = x / ring.radius, c = Math.cos(angle), s = Math.sin(angle);
    out[at] = dx * c - dy * s;
    out[at + 1] = dx * s + dy * c;
    out[at + 2] = dz;
    return out;
  }

  /* A mesh of flat positions (and normals) bent onto the ring in place. */
  function bendMesh(ring, mesh) {
    const p = mesh.positions, n = mesh.normals;
    for (let k = 0; k < p.length; k += 3) {
      const x = p[k];
      if (n) turn(ring, x, n[k], n[k + 1], n[k + 2], n, k);
      bend(ring, x, p[k + 1], p[k + 2], p, k);
    }
    return mesh;
  }

  /* The viewer's distances for a ring of this size, from its radius and
     width: rings thousands of km round keep the values they were tuned
     with, and a habitat a few km across gets its own (a 200 m eye or a
     2 km thick wall on a 4 km radius was a fifth of the way to the axis).
     `top` the highest height the ground holds (the rims, header.max_m).
       ceiling: the highest the camera flies, metres over sea level;
       wall: a rim wall's thickness; eye: the Arch's eye height;
       start: how high the view opens over the spot;
       exaggeration: the relief's opening exaggeration (1 to 2), so the
         rims stand at most half way to the axis where they can. */
  function limits(ring, top = ring.rimHeight) {
    const R = ring.radius, W = ring.width;
    const span = Math.min(ring.circumference, W);
    const highest = Math.max(1, Number(top) || 0);
    return {
      ceiling: R * CEILING,
      wall: Math.min(Math.max(2000, W * 0.004), R * 0.05),
      eye: Math.min(ARCH_EYE, R * 0.01),
      // A twentieth of the radius at most: the 40,000 km preset opens where it did.
      start: Math.min(span * 0.04, R * 0.051),
      exaggeration: Math.max(1, Math.min(2, Math.floor(R / highest) / 2)),
    };
  }

  /* A map cell (column, row of a `columns` x `rows` sheet, centres at whole
     numbers) at `height` metres drawn, in the ring's scene. */
  function cellToScene(ring, columns, rows, column, row, height = 0) {
    const x = ((column + 0.5) / columns - 0.5) * ring.circumference;
    const z = ((row + 0.5) / rows - 0.5) * ring.width;
    return bend(ring, x, height, z);
  }

  /* The cell under a point of the ring's scene, and its height drawn. */
  function sceneToCell(ring, columns, rows, px, py, pz) {
    const flat = unbend(ring, px, py, pz);
    const fx = flat.x / ring.circumference + 0.5, fy = flat.z / ring.width + 0.5;
    return { column: Math.min(columns - 1, Math.floor(fx * columns)), row: Math.max(0, Math.min(rows - 1, Math.floor(fy * rows))),
      height: flat.y, fx, fy };
  }

  /* The floor's node grid (`width` x `height` nodes, the first and last
     columns both on the seam) cut into arcs along the ring and bands across
     it: every quad in exactly one piece. Between ARCS arcs (fewer only when
     the floor has fewer quads), each at most PIECE quads long where the
     floor is fine enough; bands of at most PIECE quads. */
  function chunkLayout(width, height, piece = PIECE) {
    const along = width - 1, across = height - 1;
    const arcs = Math.max(1, Math.min(along, Math.max(ARCS[0], Math.min(ARCS[1], Math.ceil(along / piece)))));
    const bands = Math.max(1, Math.ceil(across / piece));
    const cut = (count, parts, k) => Math.round(k * count / parts);
    const chunks = [];
    for (let cy = 0; cy < bands; cy++) {
      for (let cx = 0; cx < arcs; cx++) {
        chunks.push({ cx, cy, x0: cut(along, arcs, cx), x1: cut(along, arcs, cx + 1),
          y0: cut(across, bands, cy), y1: cut(across, bands, cy + 1) });
      }
    }
    return { arcs, bands, chunks };
  }

  /* A piece's sphere in the ring's scene (for its level of detail) and its
     longer side in metres. */
  function chunkSphere(ring, ground, chunk, exaggeration = 1) {
    const h = ground.header, w = h.width;
    const nodeX = i => i * h.spacing_m[0] - h.extent_m[0] / 2;
    const nodeZ = j => j * h.spacing_m[1] - h.extent_m[1] / 2;
    let low = 0, high = 0;
    for (let j = chunk.y0; j <= chunk.y1; j += 4) {
      for (let i = chunk.x0; i <= chunk.x1; i += 4) {
        const value = ground.heights[j * w + i] * exaggeration;
        if (value < low) low = value;
        if (value > high) high = value;
      }
    }
    const xm = (nodeX(chunk.x0) + nodeX(chunk.x1)) / 2, zm = (nodeZ(chunk.y0) + nodeZ(chunk.y1)) / 2;
    const centre = bend(ring, xm, (low + high) / 2, zm);
    let radius = 0;
    for (const i of [chunk.x0, chunk.x1]) {
      for (const j of [chunk.y0, chunk.y1]) {
        for (const y of [low, high]) {
          const corner = bend(ring, nodeX(i), y, nodeZ(j));
          radius = Math.max(radius, Math.hypot(corner[0] - centre[0], corner[1] - centre[1], corner[2] - centre[2]));
        }
      }
    }
    // An arc bows out past its corners by its sagitta.
    const span = nodeX(chunk.x1) - nodeX(chunk.x0);
    radius += ring.radius * (1 - Math.cos(span / (2 * ring.radius)));
    return { centre, radius, size: Math.max(span, nodeZ(chunk.y1) - nodeZ(chunk.y0)) };
  }

  /* The distance from a scene point to a piece's sphere. */
  function sphereDistance(sphere, point) {
    return Math.max(0, Math.hypot(point[0] - sphere.centre[0], point[1] - sphere.centre[1], point[2] - sphere.centre[2]) - sphere.radius);
  }

  /* How far each node of the floor stands from the coast, in nodes, up to
     `reach`: positive at sea, negative ashore, the coast (0) between a sea
     node and the land node beside it. The sea's shore is drawn along it
     at any level of detail (a smooth curve through it, web/flythrough.js
     SHORE_AT), where the plain sea-or-not mask stepped at every node.
     `sea[k]` true where node k is the open sea; the first and last columns
     are both the seam, and the distance runs round it. Two chamfer passes
     (steps of 1 and the square root of 2) each way, twice so the seam is
     crossed; then a binomial blur a node wide rounds the map's staircase
     coasts into curves, every node kept on its own side (a tenth of a
     node in), so the coast still passes between the nodes the map's does
     and every one-node pond or islet stays. `wrap` false for a flat
     sheet: every column its own, the distance stopping at the edges.
     `keep` how far in a water node is kept at least: a river a node wide
     is that wide again. `bridge` joins water that only touches corner to
     corner (a river running diagonally across the grid) through one of
     the two dry nodes between, or the river broke into a row of dots.
     `wrapRows` (a doughnut planet's sheet, web/flythrough-torus.js) joins
     the first and last rows as `wrap` joins the columns: both are the
     seam round the tube, and the distance runs round it too. */
  function shoreDistance(sea, width, height, reach = 8, { wrap = true, keep = 0.1, bridge = false, wrapRows = false } = {}) {
    const along = wrap ? Math.max(1, width - 1) : width, far = reach + 1;
    const total = height;
    height = wrapRows ? Math.max(1, total - 1) : total;
    const column = i => (wrap ? (i % along + along) % along : Math.max(0, Math.min(along - 1, i)));
    const row = j => (wrapRows ? (j % height + height) % height : Math.max(0, Math.min(height - 1, j)));
    const water = new Uint8Array(along * height);
    for (let j = 0; j < height; j++) for (let i = 0; i < along; i++) water[j * along + i] = sea[j * width + i] ? 1 : 0;
    if (bridge) {
      const source = water.slice();
      for (let j = 0; j < (wrapRows ? height : height - 1); j++) {
        for (let i = 0; i < (wrap ? along : along - 1); i++) {
          const a = j * along + i, b = j * along + column(i + 1), c = row(j + 1) * along + i, d = row(j + 1) * along + column(i + 1);
          if (source[a] && source[d] && !source[b] && !source[c]) water[b] = 1;
          else if (source[b] && source[c] && !source[a] && !source[d]) water[a] = 1;
        }
      }
    }
    const toLand = new Float32Array(along * height), toSea = new Float32Array(along * height);
    for (let k = 0; k < water.length; k++) {
      toLand[k] = water[k] ? far : 0;
      toSea[k] = water[k] ? 0 : far;
    }
    const steps = [[-1, -1, Math.SQRT2], [0, -1, 1], [1, -1, Math.SQRT2], [-1, 0, 1]];
    const relax = (field, i, j, sign) => {
      let best = field[j * along + i];
      for (const [di, dj, cost] of steps) {
        const jj = j + dj * sign, ii = i + di * sign;
        if ((!wrapRows && (jj < 0 || jj >= height)) || (!wrap && (ii < 0 || ii >= along))) continue;
        best = Math.min(best, field[row(jj) * along + column(ii)] + cost);
      }
      field[j * along + i] = best;
    };
    for (let round = 0; round < 2; round++) {
      for (const field of [toLand, toSea]) {
        for (let j = 0; j < height; j++) for (let i = 0; i < along; i++) relax(field, i, j, 1);
        for (let j = height - 1; j >= 0; j--) for (let i = along - 1; i >= 0; i--) relax(field, i, j, -1);
      }
    }
    const signed = new Float32Array(along * height);
    for (let k = 0; k < signed.length; k++) signed[k] = toLand[k] > 0 ? toLand[k] - 0.5 : 0.5 - toSea[k];
    const taps = [1 / 16, 4 / 16, 6 / 16, 4 / 16, 1 / 16];
    const across = new Float32Array(along * height), blurred = new Float32Array(along * height);
    for (let j = 0; j < height; j++) {
      for (let i = 0; i < along; i++) {
        let sum = 0;
        for (let t = 0; t < 5; t++) sum += taps[t] * signed[j * along + column(i + t - 2)];
        across[j * along + i] = sum;
      }
    }
    for (let j = 0; j < height; j++) {
      for (let i = 0; i < along; i++) {
        let sum = 0;
        for (let t = 0; t < 5; t++) sum += taps[t] * across[row(j + t - 2) * along + i];
        blurred[j * along + i] = sum;
      }
    }
    const out = new Float32Array(width * total);
    for (let j = 0; j < total; j++) {
      for (let i = 0; i < width; i++) {
        const k = row(j) * along + column(i);
        const value = signed[k] > 0 ? Math.max(keep, blurred[k]) : Math.min(-0.1, blurred[k]);
        out[j * width + i] = Math.max(-reach, Math.min(reach, value));
      }
    }
    return out;
  }

  /* One rim wall, flat, bent by the caller: an inner face standing at the
     belt's edge from `bottom` (below the deepest floor) to `top`, a cap
     `thickness` thick and the outer face down again, round the whole ring
     at every `step`-th node. `side` -1 the north rim, 1 the south. */
  function wallStrip(ring, ground, side, { exaggeration = 1, step = 2, thickness = null } = {}) {
    const h = ground.header;
    const edge = side < 0 ? 0 : h.height - 1;
    const z = (side < 0 ? -1 : 1) * h.extent_m[1] / 2;
    const thick = thickness ?? limits(ring).wall;
    const open = ring.rimHeight === 0;
    const zOut = open ? z : z + side * thick;
    let edgeTop = 0;
    for (let i = 0; i < h.width; i++) edgeTop = Math.max(edgeTop, ground.heights[edge * h.width + i]);
    const terraces = ring.airHolder === 'terraces' && !open;
    const top = open ? edgeTop * exaggeration
      : terraces || ring.worn || ring.airHolder === 'dome' ? ring.rimHeight * exaggeration
      : Math.max(ring.rimHeight, edgeTop) * exaggeration + Math.max(200, thick * 0.25);
    const bottom = Math.min(0, h.min_m) * exaggeration - thick;
    const columns = [];
    for (let i = 0; i < h.width - 1; i += step) columns.push(i);
    columns.push(h.width - 1);
    // A cliff ends at the ground or water along its lip. A built wall has
    // an inner face, a cap and an outer face above the floor.
    const lines = open ? [[bottom, z], [top, z]]
      : [[bottom, z], [top, z], [top, zOut], [bottom, zOut]];
    let crestRow = 1;
    if (terraces) {
      // The four equal treads occupy the outer 8% of the belt. Terrain
      // measures that distance from the centre of its outermost cell.
      const halfCell = ring.width / (2 * h.cells[1]);
      const tread = .02 * ring.width;
      lines.length = 0;
      for (let level = 1; level <= 4; level++) {
        const inner = z - side * (halfCell + (5 - level) * tread);
        lines.push([top * (level - 1) / 4, inner], [top * level / 4, inner]);
      }
      crestRow = lines.length;
      lines.push([top, z], [top, zOut], [bottom, zOut]);
    }
    const count = columns.length;
    const positions = new Float32Array(count * lines.length * 3);
    let v = 0;
    for (const [y, zz] of lines) {
      for (const column of columns) {
        const x = column === h.width - 1 ? h.extent_m[0] / 2 : column * h.spacing_m[0] - h.extent_m[0] / 2;
        const height = open && y === top ? Math.max(0, ground.heights[edge * h.width + column]) * exaggeration : y;
        bend(ring, x, height, zz, positions, 3 * v);
        v++;
      }
    }
    const index = [];
    for (let face = 0; face < lines.length - 1; face++) {
      for (let k = 0; k < count - 1; k++) {
        const a = face * count + k, b = a + 1, c = a + count, d = c + 1;
        index.push(a, c, b, b, c, d);
      }
    }
    return { positions, index: Uint32Array.from(index), top, bottom, z, zOut, open, crestStart: 3 * count * crestRow, crestLength: 3 * count };
  }

  /* A band of a cylinder round the ring's axis, `reach` metres from it,
     from z0 to z1 and over the angles `from`..`to` (radians round the ring,
     0 under the map's middle), in `segments` steps: positions (around the
     axis, so a mesh placed at the axis turns it round the ring by its z
     rotation, or `onAxis` false for scene positions), normals toward the
     axis, picture coordinates and triangles. The ring's sea is one at the
     radius; a shadow screen is a short one nearer the axis. */
  function cylinder(ring, reach, z0, z1, segments, { from = -Math.PI, to = Math.PI, onAxis = false, endReach = reach } = {}) {
    const count = (segments + 1) * 2;
    const positions = new Float32Array(count * 3), normals = new Float32Array(count * 3), uvs = new Float32Array(count * 2);
    const lift = onAxis ? ring.radius : 0;
    for (let k = 0, v = 0; k <= segments; k++) {
      const angle = from + (to - from) * k / segments;
      for (const [z, side] of [[z0, 0], [z1, 1]]) {
        bend(ring, angle * ring.radius, ring.radius - (side ? endReach : reach), z, positions, 3 * v);
        positions[3 * v + 1] -= lift;
        normals[3 * v] = -Math.sin(angle); normals[3 * v + 1] = Math.cos(angle); normals[3 * v + 2] = 0;
        uvs[2 * v] = k / segments; uvs[2 * v + 1] = side;
        v++;
      }
    }
    const index = new Uint32Array(segments * 6);
    for (let k = 0; k < segments; k++) {
      const a = 2 * k, b = a + 1, c = a + 2, d = a + 3;
      index.set([a, c, b, b, c, d], 6 * k);
    }
    return { positions, normals, uvs, index };
  }

  /* The edge of a strip `cylinder` built, once round and closed: along
     its first side, back along its second. */
  function outline(strip) {
    const p = strip.positions, count = p.length / 6, order = [];
    for (let k = 0; k < count; k++) order.push(2 * k);
    for (let k = count - 1; k >= 0; k--) order.push(2 * k + 1);
    order.push(0);
    const points = new Float32Array(order.length * 3);
    order.forEach((v, n) => points.set(p.subarray(3 * v, 3 * v + 3), 3 * n));
    return points;
  }

  /* A line through `points` (a flat Float32Array of scene points) as a
     ribbon the viewer widens on the screen: every point twice, one a side
     (aSide -1 and 1), each knowing the point after it (aNext; the last the
     one it continues from), so the ribbon keeps a width in pixels however
     far away it is. The rim walls' tops are drawn with it. */
  function ribbon(points) {
    const count = points.length / 3;
    const positions = new Float32Array(count * 6), next = new Float32Array(count * 6), side = new Float32Array(count * 2);
    for (let k = 0; k < count; k++) {
      const n = k + 1 < count ? k + 1 : k - 1;
      const sign = k + 1 < count ? 1 : -1;
      for (let s = 0; s < 2; s++) {
        const v = 2 * k + s;
        for (let c = 0; c < 3; c++) {
          positions[3 * v + c] = points[3 * k + c];
          next[3 * v + c] = points[3 * n + c];
        }
        // The last point looks back, so its sides swap to stay on the same edge.
        side[v] = (s ? 1 : -1) * sign;
      }
    }
    const index = new Uint32Array((count - 1) * 6);
    for (let k = 0; k < count - 1; k++) {
      const a = 2 * k, b = a + 1, c = a + 2, d = a + 3;
      index.set([a, c, b, b, c, d], 6 * k);
    }
    return { positions, next, side, index };
  }

  // -- the light ------------------------------------------------------------

  /* world/ringworld.py ``clock_offset``: the screens' turn at flat x. */
  function clockOffset(ring, x) {
    const screens = ring.light === 'orbital' ? 1 : ring.screens;
    return ring.direction * screens * (x / ring.circumference);
  }

  /* world/ringworld.py ``lit_at`` at flat x and the hour of the cycle. */
  function litAt(ring, x, hour) {
    const daylight = ring.light === 'orbital' ? 0.5 : ring.daylight;
    const phase = (((hour / ring.cycleHours + clockOffset(ring, x)) % 1) + 1) % 1;
    return Math.abs(phase - 0.5) <= daylight / 2 + 1e-12;
  }

  /* How lit flat x is (0 night, 1 day) with the screens' soft edge. */
  function lightAt(ring, x, hour, soft = PENUMBRA) {
    const daylight = ring.light === 'orbital' ? 0.5 : ring.daylight;
    const phase = (((hour / ring.cycleHours + clockOffset(ring, x)) % 1) + 1) % 1;
    const d = Math.abs(phase - 0.5) - daylight / 2;
    if (d <= -soft) return 1;
    if (d >= soft) return 0;
    const t = (soft - d) / (2 * soft);
    return t * t * (3 - 2 * t);
  }

  /* The night bands at an hour: [{centre, half}] in radians round the ring
     (x = centre * R), one a screen, the bands' middle where the phase is 0. */
  function nightBands(ring, hour) {
    const screens = ring.light === 'orbital' ? 1 : ring.screens;
    const daylight = ring.light === 'orbital' ? 0.5 : ring.daylight;
    const rate = ring.direction * screens;
    const clock = hour / ring.cycleHours;
    const bands = [];
    for (let k = 0; k < screens; k++) {
      // phase = clock + rate * share = k  ->  share = (k - clock) / rate.
      const share = ((((k - clock) / rate) + 0.5) % 1 + 1) % 1 - 0.5;
      bands.push({ centre: share * TAU, half: (1 - daylight) / screens * Math.PI });
    }
    return bands;
  }

  /* Where an orbiting habitat's distant star stands at an hour: a unit
     scene vector 45 degrees above the ring's plane over the floor at noon. */
  function starDirection(ring, hour) {
    const clock = hour / ring.cycleHours;
    const share = ((((0.5 - clock) / ring.direction) + 0.5) % 1 + 1) % 1 - 0.5;
    const up = frameAt(ring, share * ring.circumference).up;
    const lean = Math.SQRT1_2;
    return [up[0] * lean, up[1] * lean, lean];
  }

  // -- the Arch -------------------------------------------------------------

  /* How far above the floor's horizon, in radians, a point of the floor
     `dx` metres along the ring stands as seen from the floor: half the
     angle at the axis between them (the inscribed angle), so the floor
     rises from both horizons and meets overhead (pi / 2) half a turn away. */
  function archElevation(ring, dx) {
    const from = bend(ring, 0, 0, 0), to = bend(ring, dx, 0, 0);
    const ahead = Math.sign(dx) || 1;
    const along = (to[0] - from[0]) * ahead, up = to[1] - from[1];
    return Math.atan2(up, along);
  }

  /* The pose the Arch is seen from at flat (x, z): standing on the floor,
     facing spinward along the ring (east on the map, yaw a quarter turn as
     web/flythrough.js turns it) and looking up, so the floor ahead climbs
     the sky with a rim wall's line down each side. */
  function archPose(ring, ground, x, z, exaggeration = 1, eye = limits(ring).eye) {
    const h = ground.header;
    const zz = Math.max(-h.extent_m[1] / 2, Math.min(h.extent_m[1] / 2, z));
    return { x: wrapX(ring, x), z: zz, eyeHeight: eye, yaw: Math.PI / 2, pitch: 0.95 };
  }

  return {
    TAU, PIECE, ARCS, SCREEN_RADIUS, PENUMBRA, CEILING, ARCH_EYE,
    ringOf, limits, wrapX, deltaX, angleOf, bend, unbend, frameAt, turn, bendMesh, cellToScene, sceneToCell,
    chunkLayout, chunkSphere, sphereDistance, shoreDistance, wallStrip, fieldSheet, cylinder, outline, ribbon,
    clockOffset, litAt, lightAt, nightBands, starDirection, archElevation, archPose,
  };
}));
