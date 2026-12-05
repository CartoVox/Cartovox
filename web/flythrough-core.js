/* Explore in 3D, the parts that need no graphics card (web/flythrough.js
   draws with them): the ground's chunks and their levels of detail, the
   camera's path through the kept views, the sun over the map, the frame
   budget that keeps the view smooth, and the city's model read back.

   Scene units are metres: x east and z south of the map's middle, y up
   from sea level. The ground is a grid of nodes spanning the map's frame
   edge to edge (world/flythrough.py), cut into square chunks of CHUNK
   quads. A chunk is drawn at a step of 1, 2, 4, 8 or 16 nodes by its
   distance; its edge always keeps its first and last node, so two chunks
   meeting at one step share every edge vertex, and a skirt hangs from
   every edge to hide the gap where steps differ.

   Loads with the World workspace (and with the city builder's Explore in
   3D), not at Library start. */
(function attachAtlasFlythroughCore(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlythroughCore = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flythroughCoreModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? globalThis.__atlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* Quads a chunk side. */
  const CHUNK = 64;
  /* The steps a chunk is drawn at, finest first. */
  const STEPS = Object.freeze([1, 2, 4, 8, 16]);
  /* world/flythrough.py water classes. */
  const LAND = 0, SEA = 1, INLAND = 2;
  const SEASON_DECLINATION = Object.freeze({ midwinter: -1, spring: 0, midsummer: 1, autumn: 0 });

  // -- the ground -----------------------------------------------------------

  /* world/flythrough.py's packed ground: {header, heights, water, rivers,
     riverCells}; rivers (null without) holds each line's first point and
     the end (`starts`) and four numbers a point (`points`: x and y in
     nodes, the width in metres, the narrowing toward the source);
     riverCells (null without: a flat world's or a ring's) the map's river,
     lake and sea cells, {width, height, rivers, lakes, sea} a bit a cell
     (unpaintWater). */
  function decodeGround(buffer) {
    const bytes = new Uint8Array(buffer);
    const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
    if (magic !== 'CVXT') throw new Error(t('Not a CartoVox 3D ground.'));
    const length = new DataView(buffer).getUint32(4, true);
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + length)));
    const count = header.width * header.height;
    const start = 8 + length;
    if (buffer.byteLength < start + count * 5) throw new Error(t('The 3D ground arrived cut short.'));
    const heights = new Float32Array(buffer.slice(start, start + count * 4));
    const water = new Uint8Array(buffer.slice(start + count * 4, start + count * 5));
    let rivers = null, riverCells = null;
    const lines = header.rivers?.lines || 0, points = header.rivers?.points || 0;
    if (lines > 0) {
      const at = start + count * 5 + (4 - count % 4) % 4, end = at + (lines + 1) * 4;
      if (buffer.byteLength < end + points * 16) throw new Error(t('The 3D ground arrived cut short.'));
      rivers = { starts: new Uint32Array(buffer.slice(at, end)), points: new Float32Array(buffer.slice(end, end + points * 16)) };
      const [cw, ch] = header.river_cells || [0, 0];
      if (cw > 0 && ch > 0) {
        // The river cells, the lake cells and the sea's, a bit a cell each.
        const from = end + points * 16, size = Math.ceil(cw * ch / 8);
        if (buffer.byteLength < from + 3 * size) throw new Error(t('The 3D ground arrived cut short.'));
        const mask = i => new Uint8Array(buffer.slice(from + i * size, from + (i + 1) * size));
        riverCells = { width: cw, height: ch, rivers: mask(0), lakes: mask(1), sea: mask(2) };
      }
    }
    return { header, heights, water, rivers, riverCells };
  }

  /* A ground from a plain grid (a city's), with the header the viewer reads. */
  function makeGround({ width, height, spacing, heights, water = null, latitude = 45, axialTilt = 23.5, name = '' }) {
    const sx = spacing[0], sz = spacing[1];
    let low = Infinity, high = -Infinity;
    for (const value of heights) { if (value < low) low = value; if (value > high) high = value; }
    return {
      header: {
        schema: 1, name, width, height, extent_m: [sx * (width - 1), sz * (height - 1)],
        spacing_m: [sx, sz], min_m: low, max_m: high, latitude, axial_tilt_deg: axialTilt,
      },
      heights, water: water || new Uint8Array(width * height),
    };
  }

  /* A node's scene position: x east and z south of the map's middle. */
  function nodeX(header, i) { return i * header.spacing_m[0] - header.extent_m[0] / 2; }
  function nodeZ(header, j) { return j * header.spacing_m[1] - header.extent_m[1] / 2; }

  /* What a height draws at: the vertical exaggeration on land and sea bed
     alike, so the coast stays at zero. */
  function lift(height, exaggeration) { return height * exaggeration; }

  /* Whether a ground's node grid closes round on itself: a doughnut
     planet's both ways (world/flythrough.py ``flat_payload``: its first
     and last columns are one seam and so are its first and last rows). */
  function wrapsBoth(header) { return Boolean(header?.torus); }

  /* A node position (fractional) brought round a seam of `nodes` nodes
     (the first and last on the seam), or held at the edge. */
  function onGrid(position, nodes, wrap) {
    if (!wrap) return Math.max(0, Math.min(nodes - 1, position));
    const period = nodes - 1;
    return (position % period + period) % period;
  }

  /* The ground's height in metres at scene (x, z), bilinear between nodes
     and held at the edge outside (on a doughnut, round its seams). */
  function heightAt(ground, x, z) {
    const h = ground.header, wrap = wrapsBoth(h);
    const fx = onGrid((x + h.extent_m[0] / 2) / h.spacing_m[0], h.width, wrap);
    const fz = onGrid((z + h.extent_m[1] / 2) / h.spacing_m[1], h.height, wrap);
    const i = Math.min(h.width - 2, Math.floor(fx)), j = Math.min(h.height - 2, Math.floor(fz));
    const u = fx - i, v = fz - j, w = h.width, a = ground.heights;
    const top = a[j * w + i] * (1 - u) + a[j * w + i + 1] * u;
    const bottom = a[(j + 1) * w + i] * (1 - u) + a[(j + 1) * w + i + 1] * u;
    return top * (1 - v) + bottom * v;
  }

  /* The ground under (x, z) as drawn: sea level over the sea. */
  function surfaceAt(ground, x, z, exaggeration) {
    return Math.max(0, lift(heightAt(ground, x, z), exaggeration));
  }

  /* The chunks of a ground: node ranges [x0, x1] × [y0, y1], inclusive,
     each CHUNK quads a side but the last in a row or column. */
  function chunkLayout(width, height, size = CHUNK) {
    const chunks = [];
    for (let y0 = 0, cy = 0; y0 < height - 1; y0 += size, cy++) {
      for (let x0 = 0, cx = 0; x0 < width - 1; x0 += size, cx++) {
        chunks.push({ cx, cy, x0, y0, x1: Math.min(x0 + size, width - 1), y1: Math.min(y0 + size, height - 1) });
      }
    }
    return chunks;
  }

  /* The nodes a chunk's side keeps at `step`: every step-th from the
     first, and always the last. */
  function sideNodes(first, last, step) {
    const nodes = [];
    for (let n = first; n < last; n += step) nodes.push(n);
    nodes.push(last);
    return nodes;
  }

  /* The ground's normal at node (i, j), from its neighbours' heights as
     drawn: the same at a chunk's edge whichever chunk asks. On a doughnut
     the neighbours of a seam node are across the seam, so the nodes either
     side of it (one place) share one normal and the light shows no join. */
  function nodeNormal(ground, i, j, exaggeration, out, at) {
    const h = ground.header, w = h.width, a = ground.heights;
    let l = Math.max(0, i - 1), r = Math.min(w - 1, i + 1);
    let u = Math.max(0, j - 1), d = Math.min(h.height - 1, j + 1);
    let across = r - l, down = d - u;
    if (wrapsBoth(h)) {
      // Round the seam: node 0 and node width - 1 are one.
      l = i > 0 ? i - 1 : w - 2; r = i < w - 1 ? i + 1 : 1;
      u = j > 0 ? j - 1 : h.height - 2; d = j < h.height - 1 ? j + 1 : 1;
      across = 2; down = 2;
    }
    const dx = (a[j * w + r] - a[j * w + l]) * exaggeration / (across * h.spacing_m[0]);
    const dz = (a[d * w + i] - a[u * w + i]) * exaggeration / (down * h.spacing_m[1]);
    const length = Math.hypot(dx, 1, dz);
    out[at] = -dx / length; out[at + 1] = 1 / length; out[at + 2] = -dz / length;
  }

  /* One chunk's mesh at `step`: positions, normals, picture coordinates
     and triangles, with a skirt `skirt` metres deep hung from every edge.
     The skirt's vertices follow the surface ones (`surface` of them). */
  function buildChunk(ground, chunk, step, { exaggeration = 1, skirt = null } = {}) {
    const h = ground.header;
    const xs = sideNodes(chunk.x0, chunk.x1, step), zs = sideNodes(chunk.y0, chunk.y1, step);
    const nx = xs.length, nz = zs.length, surface = nx * nz;
    const rim = 2 * (nx + nz) - 4;
    const total = surface + rim;
    const positions = new Float32Array(total * 3), normals = new Float32Array(total * 3), uvs = new Float32Array(total * 2);
    const depth = skirt ?? Math.max(5, (h.max_m - h.min_m) * exaggeration * 0.02, h.spacing_m[0] * step * 0.5);
    let v = 0;
    for (let b = 0; b < nz; b++) {
      for (let a = 0; a < nx; a++, v++) {
        const i = xs[a], j = zs[b];
        positions[3 * v] = nodeX(h, i);
        positions[3 * v + 1] = lift(ground.heights[j * h.width + i], exaggeration);
        positions[3 * v + 2] = nodeZ(h, j);
        nodeNormal(ground, i, j, exaggeration, normals, 3 * v);
        uvs[2 * v] = i / (h.width - 1);
        uvs[2 * v + 1] = j / (h.height - 1);
      }
    }
    // The rim, round the chunk: north edge west to east, east edge, south
    // edge east to west, west edge; each skirt vertex below its edge vertex.
    const ring = [];
    for (let a = 0; a < nx; a++) ring.push(a);
    for (let b = 1; b < nz; b++) ring.push(b * nx + nx - 1);
    for (let a = nx - 2; a >= 0; a--) ring.push((nz - 1) * nx + a);
    for (let b = nz - 2; b >= 1; b--) ring.push(b * nx);
    for (let k = 0; k < ring.length; k++, v++) {
      const s = ring[k];
      positions[3 * v] = positions[3 * s];
      positions[3 * v + 1] = positions[3 * s + 1] - depth;
      positions[3 * v + 2] = positions[3 * s + 2];
      normals.set(normals.subarray(3 * s, 3 * s + 3), 3 * v);
      uvs[2 * v] = uvs[2 * s]; uvs[2 * v + 1] = uvs[2 * s + 1];
    }
    const triangles = 2 * (nx - 1) * (nz - 1) + 2 * ring.length;
    const index = total < 65536 ? new Uint16Array(triangles * 3) : new Uint32Array(triangles * 3);
    let t = 0;
    for (let b = 0; b < nz - 1; b++) {
      for (let a = 0; a < nx - 1; a++) {
        const p = b * nx + a, q = p + 1, r = p + nx, s = r + 1;
        // Counter-clockwise seen from above (+y): north-west, south-west, north-east.
        index[t++] = p; index[t++] = r; index[t++] = q;
        index[t++] = q; index[t++] = r; index[t++] = s;
      }
    }
    for (let k = 0; k < ring.length; k++) {
      const top = ring[k], next = ring[(k + 1) % ring.length];
      const low = surface + k, lowNext = surface + (k + 1) % ring.length;
      // Both faces of the skirt are drawn (the material is two-sided).
      index[t++] = top; index[t++] = next; index[t++] = low;
      index[t++] = next; index[t++] = lowNext; index[t++] = low;
    }
    return { positions, normals, uvs, index, surface, step };
  }

  /* Where node (i, j) of a chunk drawn at `step` stands on that chunk's
     facets (buildChunk's: each quad split from its north-east corner to
     its south-west one), between the coarse nodes round it: the height in
     the scene, and its share `u` of the way along the coarse quad east to
     west and that quad's width in nodes `span` (a ring bends the floor
     along x, so its facets stand off the curve there). */
  function drawnAt(ground, chunk, step, i, j, exaggeration = 1) {
    const h = ground.header, w = h.width;
    // The coarse nodes either side of n (sideNodes' own: every step from
    // the first, and the last however near).
    const bracket = (first, last, n) => {
      let from = first + Math.floor((n - first) / step) * step;
      if (from >= last) from = last - step;
      const to = Math.min(from + step, last);
      return [from, to, (n - from) / (to - from)];
    };
    const [a0, a1, u] = bracket(chunk.x0, chunk.x1, i), [b0, b1, v] = bracket(chunk.y0, chunk.y1, j);
    const at = (a, b) => lift(ground.heights[b * w + a], exaggeration);
    const h00 = at(a0, b0), h10 = at(a1, b0), h01 = at(a0, b1), h11 = at(a1, b1);
    const height = u + v <= 1
      ? h00 + u * (h10 - h00) + v * (h01 - h00)
      : h11 + (1 - u) * (h01 - h11) + (1 - v) * (h10 - h11);
    return { height, u, span: a1 - a0 };
  }

  /* Lakes and rivers in a chunk: a quad wherever a corner is inland water,
     each corner just above the highest water node round it (so the quads
     meeting at a node meet there, with no crack between them), with each
     corner's wetness (1 water, 0 dry ground) so the water fades out
     between a wet node and a dry one instead of ending in a square.
     `floor(i, j)`, when given, is the lowest a corner may lie (the chunk's
     own ground as drawn at a coarser step, which would hide water at the
     nodes' own heights). Null when the chunk holds none. */
  function buildInlandWater(ground, chunk, step, exaggeration = 1, { floor = null } = {}) {
    const h = ground.header, w = h.width;
    const xs = sideNodes(chunk.x0, chunk.x1, step), zs = sideNodes(chunk.y0, chunk.y1, step);
    const positions = [], wet = [], index = [];
    for (let b = 0; b < zs.length - 1; b++) {
      for (let a = 0; a < xs.length - 1; a++) {
        const corners = [[xs[a], zs[b]], [xs[a + 1], zs[b]], [xs[a], zs[b + 1]], [xs[a + 1], zs[b + 1]]];
        if (!corners.some(([i, j]) => ground.water[j * w + i] === INLAND)) continue;
        const base = positions.length / 3;
        for (const [i, j] of corners) {
          let top = -Infinity;
          for (let jj = Math.max(0, j - step); jj <= Math.min(h.height - 1, j + step); jj += step) {
            for (let ii = Math.max(0, i - step); ii <= Math.min(w - 1, i + step); ii += step) {
              if (ground.water[jj * w + ii] === INLAND) top = Math.max(top, ground.heights[jj * w + ii]);
            }
          }
          const y = lift(top, exaggeration) + Math.max(1, exaggeration);
          positions.push(nodeX(h, i), floor ? Math.max(y, floor(i, j)) : y, nodeZ(h, j));
          wet.push(ground.water[j * w + i] === INLAND ? 1 : 0);
        }
        index.push(base, base + 2, base + 1, base + 1, base + 2, base + 3);
      }
    }
    if (!index.length) return null;
    return { positions: Float32Array.from(positions), wet: Float32Array.from(wet), index: Uint32Array.from(index) };
  }

  // -- the rivers -------------------------------------------------------------

  /* Nodes a side of the squares the rivers' segments are filed under. */
  const RIVER_BIN = 32;
  /* A river's samples along its line, a share of the chunk's step apart. */
  const RIVER_SAMPLE = 0.5;

  /* The ground's rivers (decodeGround's) filed for cutting by chunk:
     segment k runs from point k to point k + 1 of its line; `wrap` (a
     ring's nodes round, else 0) is the period a line crossing the seam
     repeats at, and `wrapRows` (a doughnut's nodes round its tube) the
     period north to south. `width` is each line's widest (its mouth's), and `widths`
     every line's, narrowest first (for keeping the larger ones far off).
     Null without rivers. */
  function riverIndex(ground, { wrap = 0, wrapRows = 0 } = {}) {
    const rivers = ground.rivers;
    if (!rivers || rivers.starts.length < 2) return null;
    const { starts, points } = rivers;
    const lines = starts.length - 1, count = points.length / 4;
    const lineOf = new Uint32Array(count), width = new Float32Array(lines);
    const bins = new Map();
    const key = (bx, by) => (bx + 4096) * 8192 + by + 4096;
    for (let line = 0; line < lines; line++) {
      for (let k = starts[line]; k < starts[line + 1]; k++) {
        lineOf[k] = line;
        width[line] = Math.max(width[line], points[4 * k + 2]);
        if (k + 1 >= starts[line + 1]) continue;
        const ax = points[4 * k], ay = points[4 * k + 1], bx = points[4 * k + 4], by = points[4 * k + 5];
        for (let gx = Math.floor(Math.min(ax, bx) / RIVER_BIN); gx <= Math.floor(Math.max(ax, bx) / RIVER_BIN); gx++) {
          for (let gy = Math.floor(Math.min(ay, by) / RIVER_BIN); gy <= Math.floor(Math.max(ay, by) / RIVER_BIN); gy++) {
            const id = key(gx, gy);
            if (!bins.has(id)) bins.set(id, []);
            bins.get(id).push(k);
          }
        }
      }
    }
    const widths = Float32Array.from(width).sort();
    /* The segments that may cross nodes [x0, x1] x [y0, y1], each with
       the shift (round a ring) and the rise (round a doughnut's tube)
       that bring it there. */
    function near({ x0, x1, y0, y1 }) {
      const found = [];
      for (const rise of wrapRows ? [0, -wrapRows, wrapRows] : [0]) {
        for (const shift of wrap ? [0, -wrap, wrap] : [0]) {
          const seen = new Set();
          for (let gx = Math.floor((x0 - shift) / RIVER_BIN); gx <= Math.floor((x1 - shift) / RIVER_BIN); gx++) {
            for (let gy = Math.floor((y0 - rise) / RIVER_BIN); gy <= Math.floor((y1 - rise) / RIVER_BIN); gy++) {
              for (const k of bins.get(key(gx, gy)) || []) seen.add(k);
            }
          }
          for (const k of [...seen].sort((a, b) => a - b)) found.push({ k, shift, rise });
        }
      }
      return found;
    }
    return { ground, wrap, wrapRows, lines, lineOf, width, widths, near };
  }

  /* The widest share of the rivers (by their mouths' widths) a chunk at
     `step` keeps: every one close by, the larger ones farther off. */
  const RIVER_SHARE = Object.freeze({ 1: 1, 2: 1, 4: 1, 8: 0.7, 16: 0.4 });
  function riverFloor(index, step) {
    const share = RIVER_SHARE[step] ?? 0.2, widths = index.widths;
    return share >= 1 ? 0 : widths[Math.min(widths.length - 1, Math.floor((1 - share) * widths.length))];
  }

  /* The rivers in a chunk drawn at `step`, as ribbons: each line cut at
     the chunk's edges (a line leaving one chunk enters the next at the
     same point, with the same direction, so the pieces meet), sampled
     every half a step along itself and laid on the finest ground (the
     nodes' own facets, the same whichever chunk asks, so where a line
     crosses from one chunk to the next its pieces meet), over its middle
     and its banks. `height(i, j)` (fractional nodes) is the chunk's own
     ground as drawn: where that stands higher, its facets would hide the
     line, so `lack` says by how much and the shader draws the line that
     much nearer the eye (RIVER_VERTEX), where it shows, without moving it.
     Each sample is two vertices at the line, pushed across it by the
     shader (`aside`, horizontal across the line, 1 long but longer at a
     bend; `side` -1 and 1) by `half` its width (metres) times `taper` (its narrowing to its
     source). Lines narrower at the mouth than `least` metres are left out.
     Null when the chunk has none. */
  function buildRivers(index, chunk, step, { height = null, least = 0, exaggeration = 1 } = {}) {
    if (!index) return null;
    const ground = index.ground, h = ground.header, points = ground.rivers.points;
    const sx = h.spacing_m[0], sz = h.spacing_m[1];
    const whole = { x0: 0, x1: h.width - 1, y0: 0, y1: h.height - 1 };
    const fine = (i, j) => Math.max(0, drawnAt(ground, whole, 1, i, j, exaggeration).height) + Math.max(1, exaggeration);
    const laid = height || fine;
    const clip = (ax, ay, bx, by) => {
      // Liang-Barsky against the chunk's nodes.
      let t0 = 0, t1 = 1;
      const dx = bx - ax, dy = by - ay;
      for (const [p, q] of [[-dx, ax - chunk.x0], [dx, chunk.x1 - ax], [-dy, ay - chunk.y0], [dy, chunk.y1 - ay]]) {
        if (p === 0) { if (q < 0) return null; continue; }
        const r = q / p;
        if (p < 0) { if (r > t1) return null; if (r > t0) t0 = r; } else { if (r < t0) return null; if (r < t1) t1 = r; }
      }
      return t0 < t1 || (t0 === t1 && dx === 0 && dy === 0) ? [t0, t1] : null;
    };
    const starts = ground.rivers.starts;
    // Segment k's way in metres, unit length; null past its line's ends.
    const direction = (k, line = index.lineOf[k]) => {
      if (k < starts[line] || k + 1 >= starts[line + 1]) return null;
      const dx = (points[4 * k + 4] - points[4 * k]) * sx, dz = (points[4 * k + 5] - points[4 * k + 1]) * sz;
      const along = Math.hypot(dx, dz) || 1;
      return [dx / along, dz / along];
    };
    const strips = [];
    let strip = null, last = null;
    for (const { k, shift, rise = 0 } of index.near(chunk)) {
      if (index.width[index.lineOf[k]] < least) continue;
      const ax = points[4 * k] + shift, ay = points[4 * k + 1] + rise;
      const bx = points[4 * k + 4] + shift, by = points[4 * k + 5] + rise;
      const cut = clip(ax, ay, bx, by);
      if (!cut) continue;
      const [t0, t1] = cut;
      // Joined to the piece before when this segment follows it on its
      // line and both run through the chunk's edge-free inside there.
      const joined = strip && last && last.k === k - 1 && last.shift === shift && last.rise === rise && last.t1 === 1 && t0 === 0
        && index.lineOf[k] === index.lineOf[k - 1];
      if (!joined) { strip = []; strips.push(strip); }
      const length = Math.hypot(bx - ax, by - ay) * (t1 - t0);
      const pieces = Math.max(1, Math.ceil(length / (RIVER_SAMPLE * step)));
      const own = direction(k);
      for (let n = joined ? 1 : 0; n <= pieces; n++) {
        const t = t0 + (t1 - t0) * n / pieces;
        const mix = (a, b) => a + (b - a) * t;
        // The line's way here: its segment's, and at a point of the line
        // the two segments' meeting there, so whichever chunk draws a
        // point (a line cut at a chunk's edge) turns it the same way; the
        // bend pushed out as far as keeps the river's width through it.
        let way = own;
        if (t === 0 || t === 1) {
          const other = direction(t === 0 ? k - 1 : k + 1, index.lineOf[k]);
          if (other) {
            const sum = [own[0] + other[0], own[1] + other[1]];
            const long = Math.max(1e-6, Math.hypot(sum[0], sum[1])), bend = Math.min(2.5, 2 / long);
            way = [sum[0] / long * bend, sum[1] / long * bend];
          }
        }
        strip.push([mix(ax, bx), mix(ay, by), mix(points[4 * k + 2], points[4 * k + 6]), mix(points[4 * k + 3], points[4 * k + 7]), way]);
      }
      last = { k, shift, rise, t1 };
    }
    const positions = [], aside = [], side = [], half = [], taper = [], lack = [], tris = [];
    for (const line of strips) {
      if (line.length < 2) continue;
      const base = positions.length / 3;
      for (let n = 0; n < line.length; n++) {
        // Across the line, as long as its bend asks (1 on a straight).
        const [i, j, width, narrow, [dx, dz]] = line[n];
        const long = Math.hypot(dx, dz) || 1, bend = Math.max(1, long);
        const ux = -dz / long * bend, uz = dx / long * bend;
        // Over the finest ground at its middle and its banks (as far as two
        // nodes out), which every chunk reads alike.
        const reach = Math.min(width / 2, 2 * Math.max(sx, sz));
        const at = (di, dj) => fine(Math.max(0, Math.min(h.width - 1, i + di)), Math.max(0, Math.min(h.height - 1, j + dj)));
        const y = Math.max(at(0, 0), at(ux * reach / sx, uz * reach / sz), at(-ux * reach / sx, -uz * reach / sz));
        const short = Math.max(0, laid(i, j) - y);
        const x = i * sx - h.extent_m[0] / 2, z = j * sz - h.extent_m[1] / 2;
        for (const s of [-1, 1]) {
          positions.push(x, y, z);
          aside.push(ux, 0, uz);
          side.push(s);
          half.push(width / 2);
          taper.push(narrow);
          lack.push(short);
        }
        if (n > 0) {
          const p = base + 2 * (n - 1);
          tris.push(p, p + 1, p + 2, p + 1, p + 3, p + 2);
        }
      }
    }
    if (!tris.length) return null;
    return { positions: Float32Array.from(positions), normals: Float32Array.from(aside), side: Float32Array.from(side),
      half: Float32Array.from(half), taper: Float32Array.from(taper), lack: Float32Array.from(lack),
      index: Uint32Array.from(tris) };
  }

  /* world/flat_world.py RIVER_RGB: the ink a flat world's map pictures
     paint its river cells (and its lakes) in. */
  const RIVER_INK = Object.freeze([52, 110, 184]);

  /* A flat world's map picture (`rgba`, `width` x `height` pixels, its
     cells scaled up to it, smoothly or not) without its water. `cells`
     (decodeGround's riverCells) holds the map's river cells, its lake
     cells and its sea's, a bit a cell. Each takes the colour of the
     ground beside it (its neighbours that are not water, cell by cell
     inward where the water is wider than a cell), and the pixels round it
     are drawn again from the cells round them, as the picture was scaled:
     a river's and the sea's own pixels and the land's, not a lake's (its
     surface covers its cells and half a cell more, world/flythrough.py
     ``grid``, so under it the picture keeps the lake's colour; the sea
     keeps the map's coast, opaque, and past it its cells read as land). Scaled
     smoothly, a pixel by the water holds some of the water's colour, so
     each cell's own colour is first read back with the scaling undone
     (the rivers' and lakes' ink known, the sea's read like the land's).
     The ribbons are the rivers in 3D and the water's surface the lakes
     and the sea, each with its own smooth shore: painted too, a river's
     cell-wide band read as a second, blurred river beside its line, and a
     lake's or the sea's colour bled past its shore as a pale blue fringe.
     The number of cells given the ground's colour. */
  function unpaintWater(rgba, width, height, cells) {
    const cw = cells.width, ch = cells.height, count = cw * ch;
    const bit = (bits, k) => (bits[k >> 3] >> (k & 7)) & 1;
    const has = (bits, k) => (bits ? bit(bits, k) : 0);
    // The rivers and lakes are painted in RIVER_INK, the sea in its depths;
    // a lake's own pixels stay (under: its surface covers them).
    const inked = new Uint8Array(count), wet = new Uint8Array(count), under = new Uint8Array(count);
    let pending = 0;
    for (let k = 0; k < count; k++) {
      inked[k] = has(cells.rivers, k) || has(cells.lakes, k);
      under[k] = has(cells.lakes, k) && !has(cells.sea, k);
      wet[k] = inked[k] || has(cells.sea, k);
      pending += wet[k];
    }
    if (!pending) return 0;
    const water = k => wet[k];
    const sx = width / cw, sy = height / ch;
    const pixelAt = (x, y) => [Math.max(0, Math.min(width - 1, Math.floor(x))), Math.max(0, Math.min(height - 1, Math.floor(y)))];
    // Scaled up smoothly (a relief) or cell by cell (a biomes map): cells'
    // pixels all alike say the second.
    let alike = 0, seen = 0;
    if (sx >= 3 && sy >= 3) {
      for (let k = 0; k < count && seen < 400; k += Math.max(1, Math.floor(count / 400))) {
        const r = Math.floor(k / cw), c = k - r * cw;
        const [ax, ay] = pixelAt((c + 0.5) * sx, (r + 0.5) * sy), [bx, by] = pixelAt((c + 0.2) * sx, (r + 0.8) * sy);
        const a = 4 * (ay * width + ax), b = 4 * (by * width + bx);
        seen += 1;
        if (rgba[a] === rgba[b] && rgba[a + 1] === rgba[b + 1] && rgba[a + 2] === rgba[b + 2]) alike += 1;
      }
    }
    const blocky = seen > 0 && alike > 0.9 * seen;
    // Each cell's colour at the pixel nearest its middle; scaled smoothly,
    // that pixel mixes the cell (most) with the cells round it, so the
    // mixing is undone a few times over (Jacobi), the inked cells held at
    // their ink.
    const colour = new Float32Array(count * 3), sample = new Float32Array(count * 3);
    const mix = [];
    for (let r = 0; r < ch; r++) {
      for (let c = 0; c < cw; c++) {
        const k = r * cw + c, [x, y] = pixelAt((c + 0.5) * sx, (r + 0.5) * sy), p = 4 * (y * width + x);
        for (let n = 0; n < 3; n++) sample[3 * k + n] = colour[3 * k + n] = inked[k] && !blocky ? RIVER_INK[n] : rgba[p + n];
        if (blocky || inked[k]) continue;
        const fx = (x + 0.5) / sx - 0.5, fy = (y + 0.5) / sy - 0.5;
        const c0 = Math.floor(fx), r0 = Math.floor(fy), u = fx - c0, v = fy - r0;
        let own = 0;
        const others = [];
        for (const [cc, rr, weight] of [[c0, r0, (1 - u) * (1 - v)], [c0 + 1, r0, u * (1 - v)], [c0, r0 + 1, (1 - u) * v], [c0 + 1, r0 + 1, u * v]]) {
          const q = Math.max(0, Math.min(ch - 1, rr)) * cw + Math.max(0, Math.min(cw - 1, cc));
          if (q === k) own += weight;
          else if (weight > 0) others.push(q, weight);
        }
        if (others.length && own > 0.5) mix.push(k, own, others);
      }
    }
    for (let round = 0; round < 4 && mix.length; round++) {
      const next = colour.slice();
      for (let i = 0; i < mix.length; i += 3) {
        const k = mix[i], own = mix[i + 1], others = mix[i + 2];
        for (let n = 0; n < 3; n++) {
          let rest = sample[3 * k + n];
          for (let j = 0; j < others.length; j += 2) rest -= others[j + 1] * colour[3 * others[j] + n];
          next[3 * k + n] = Math.max(0, Math.min(255, rest / own));
        }
      }
      colour.set(next);
    }
    // 0 kept, 1 to fill, 2 filled: from the shore inward, a ring of cells
    // a pass. The water hides all but its shore's cells, so eight rings
    // are enough (the far ground's smaller pictures, its mipmaps, mix
    // a few cells): past them a lake or the sea keeps its colour.
    const state = new Uint8Array(count);
    for (let k = 0; k < count; k++) if (water(k)) state[k] = 1;
    const filled = [];
    const neighbours = (k, visit) => {
      const r = Math.floor(k / cw), c = k - r * cw;
      for (let dr = -1; dr <= 1; dr++) {
        for (let dc = -1; dc <= 1; dc++) {
          const rr = r + dr, cc = c + dc;
          if ((dr || dc) && rr >= 0 && rr < ch && cc >= 0 && cc < cw) visit(rr * cw + cc);
        }
      }
    };
    let front = [];
    for (let k = 0; k < count; k++) {
      if (state[k] !== 1) continue;
      let dry = false;
      neighbours(k, q => { if (state[q] === 0) dry = true; });
      if (dry) front.push(k);
    }
    for (let pass = 0; pass < 8 && front.length; pass++) {
      const now = [];
      for (const k of front) {
        let n = 0, red = 0, green = 0, blue = 0;
        neighbours(k, q => {
          if (state[q] === 1) return;
          n += 1; red += colour[3 * q]; green += colour[3 * q + 1]; blue += colour[3 * q + 2];
        });
        if (n) now.push([k, red / n, green / n, blue / n]);
      }
      if (!now.length) break;
      const next = new Set();
      for (const [k, red, green, blue] of now) {
        colour[3 * k] = red; colour[3 * k + 1] = green; colour[3 * k + 2] = blue;
        state[k] = 2; filled.push(k);
      }
      for (const [k] of now) neighbours(k, q => { if (state[q] === 1) next.add(q); });
      front = [...next];
    }
    const at = (c, r, n) => colour[3 * (Math.max(0, Math.min(ch - 1, r)) * cw + Math.max(0, Math.min(cw - 1, c))) + n];
    // The pixels to draw again: each filled cell's own, or (smooth) every
    // pixel whose mix reaches a filled cell or a cell read back.
    let redraw = filled.filter(k => !under[k]);
    if (!blocky) {
      const marked = new Uint8Array(count);
      for (const k of filled) {
        marked[k] = 1;
        neighbours(k, q => { if (state[q] === 0) marked[q] = 1; });
      }
      redraw = [];
      for (let k = 0; k < count; k++) if (marked[k]) redraw.push(k);
    }
    for (const k of redraw) {
      const r = Math.floor(k / cw), c = k - r * cw;
      const x0 = Math.max(0, Math.floor((blocky ? c : c - 0.5) * sx)), x1 = Math.min(width, Math.ceil((blocky ? c + 1 : c + 1.5) * sx));
      const y0 = Math.max(0, Math.floor((blocky ? r : r - 0.5) * sy)), y1 = Math.min(height, Math.ceil((blocky ? r + 1 : r + 1.5) * sy));
      for (let y = y0; y < y1; y++) {
        for (let x = x0; x < x1; x++) {
          const p = 4 * (y * width + x);
          if (under[Math.min(ch - 1, Math.floor(y / sy)) * cw + Math.min(cw - 1, Math.floor(x / sx))]) continue;
          if (blocky) {
            if (Math.floor(x / sx) !== c || Math.floor(y / sy) !== r) continue;
            for (let n = 0; n < 3; n++) rgba[p + n] = colour[3 * k + n];
            continue;
          }
          const fx = (x + 0.5) / sx - 0.5, fy = (y + 0.5) / sy - 0.5;
          const c0 = Math.floor(fx), r0 = Math.floor(fy), u = fx - c0, v = fy - r0;
          for (let n = 0; n < 3; n++) {
            const top = at(c0, r0, n) * (1 - u) + at(c0 + 1, r0, n) * u;
            const bottom = at(c0, r0 + 1, n) * (1 - u) + at(c0 + 1, r0 + 1, n) * u;
            rgba[p + n] = Math.round(top * (1 - v) + bottom * v);
          }
        }
      }
    }
    return filled.length;
  }

  /* A chunk's middle and half its diagonal, in the scene, for choosing its step. */
  function chunkBounds(ground, chunk, exaggeration = 1) {
    const h = ground.header;
    let low = Infinity, high = -Infinity;
    for (let j = chunk.y0; j <= chunk.y1; j += 4) {
      for (let i = chunk.x0; i <= chunk.x1; i += 4) {
        const value = lift(ground.heights[j * h.width + i], exaggeration);
        if (value < low) low = value;
        if (value > high) high = value;
      }
    }
    const x0 = nodeX(h, chunk.x0), x1 = nodeX(h, chunk.x1), z0 = nodeZ(h, chunk.y0), z1 = nodeZ(h, chunk.y1);
    return { min: [x0, Math.min(low, 0), z0], max: [x1, Math.max(high, 0), z1],
      centre: [(x0 + x1) / 2, (low + high) / 2, (z0 + z1) / 2], size: Math.max(x1 - x0, z1 - z0) };
  }

  /* The distance from a point to a box. */
  function boxDistance(bounds, point) {
    let sum = 0;
    for (let k = 0; k < 3; k++) {
      const d = Math.max(bounds.min[k] - point[k], 0, point[k] - bounds.max[k]);
      sum += d * d;
    }
    return Math.sqrt(sum);
  }

  /* The step a chunk `distance` away is drawn at: finest within a chunk's
     width, one step coarser each doubling beyond; `bias` (1 the default)
     above one coarsens the whole view. */
  function stepFor(distance, chunkSize, bias = 1) {
    const ratio = distance * bias / Math.max(1e-6, chunkSize * 1.5);
    const level = ratio <= 1 ? 0 : Math.floor(Math.log2(ratio)) + 1;
    return STEPS[Math.max(0, Math.min(STEPS.length - 1, level))];
  }

  // -- the camera path ------------------------------------------------------

  /* A kept view: where the camera stands and where it looks. */
  function pose(x, y, z, yaw, pitch) { return { x, y, z, yaw, pitch }; }

  function catmull(a, b, c, d, t) {
    const t2 = t * t, t3 = t2 * t;
    return 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (3 * b - a - 3 * c + d) * t3);
  }

  const KEYS = ['x', 'y', 'z', 'yaw', 'pitch'];

  /* The path through `views` in order taking `seconds`: each leg's share
     of the time is its share of the distance flown (with a floor, so a
     turn on the spot still takes a moment), and the camera passes through
     each view exactly at its time. {duration, times, at(seconds)}. */
  function cameraPath(views, seconds) {
    if (!Array.isArray(views) || views.length < 2) throw new Error(t('A flight needs two kept views.'));
    const stops = views.map(view => ({ ...view }));
    // Headings unwrapped so each leg turns the short way round.
    for (let i = 1; i < stops.length; i++) {
      const turn = stops[i].yaw - stops[i - 1].yaw;
      stops[i].yaw -= Math.round(turn / (2 * Math.PI)) * 2 * Math.PI;
    }
    const legs = [];
    for (let i = 1; i < stops.length; i++) {
      const a = stops[i - 1], b = stops[i];
      legs.push(Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z));
    }
    const longest = Math.max(...legs, 1);
    const weights = legs.map(length => Math.max(length, longest * 0.15));
    const sum = weights.reduce((total, value) => total + value, 0);
    const times = [0];
    for (const weight of weights) times.push(times[times.length - 1] + seconds * weight / sum);
    times[times.length - 1] = seconds;
    const at = time => {
      const t = Math.max(0, Math.min(seconds, time));
      if (t >= seconds) return { ...stops[stops.length - 1] };
      let i = 0;
      while (i < stops.length - 2 && t >= times[i + 1]) i++;
      if (t === times[i]) return { ...stops[i] };
      const u = (t - times[i]) / (times[i + 1] - times[i]);
      const a = stops[Math.max(0, i - 1)], b = stops[i], c = stops[i + 1], d = stops[Math.min(stops.length - 1, i + 2)];
      const out = {};
      for (const key of KEYS) out[key] = catmull(a[key], b[key], c[key], d[key], u);
      return out;
    };
    return { duration: seconds, times, at };
  }

  /* world/animation_exports.py: frame i of a flight at `fps` shows the
     path at i / fps; the frame count is the length times the rate. */
  function frameCount(seconds, fps) { return Math.round(seconds * fps); }
  function frameTime(index, fps) { return index / fps; }

  // -- the sun --------------------------------------------------------------

  /* The sun's direction in the scene (x east, y up, z south) at
     `latitude` degrees, a season of the local year and `hour` of the
     local day (12 is noon), for a planet tilted `tilt` degrees. Midsummer
     is the hemisphere's own: the sun stands highest then. */
  function sunDirection({ latitude = 45, tilt = 23.5, season = 'midsummer', hour = 12 } = {}) {
    const lat = latitude * Math.PI / 180;
    const hemisphere = latitude < 0 ? -1 : 1;
    const dec = hemisphere * (SEASON_DECLINATION[season] ?? 0) * Math.abs(tilt) * Math.PI / 180;
    const angle = (hour - 12) * Math.PI / 12;
    const east = -Math.cos(dec) * Math.sin(angle);
    const north = Math.cos(lat) * Math.sin(dec) - Math.sin(lat) * Math.cos(dec) * Math.cos(angle);
    const up = Math.sin(lat) * Math.sin(dec) + Math.cos(lat) * Math.cos(dec) * Math.cos(angle);
    return { x: east, y: up, z: -north, elevation: Math.asin(Math.max(-1, Math.min(1, up))) };
  }

  function mix(a, b, t) { return a.map((value, k) => value + (b[k] - value) * t); }
  function smooth(low, high, value) {
    const t = Math.max(0, Math.min(1, (value - low) / (high - low)));
    return t * t * (3 - 2 * t);
  }

  const NIGHT = { zenith: [0.02, 0.03, 0.08], horizon: [0.06, 0.08, 0.15], sun: [0.55, 0.62, 0.85] };
  const DUSK = { zenith: [0.16, 0.2, 0.36], horizon: [0.92, 0.55, 0.32], sun: [1.0, 0.62, 0.38] };
  const DAY = { zenith: [0.2, 0.42, 0.78], horizon: [0.72, 0.82, 0.92], sun: [1.0, 0.97, 0.9] };

  /* The sky's colours (linear RGB, 0-1) and the light for a sun
     `elevation` radians above the horizon. */
  function skyFor(elevation) {
    const degrees = elevation * 180 / Math.PI;
    const dusk = smooth(-12, 2, degrees), day = smooth(2, 25, degrees);
    const blend = key => mix(mix(NIGHT[key], DUSK[key], dusk), DAY[key], day);
    return {
      zenith: blend('zenith'), horizon: blend('horizon'), sun: blend('sun'),
      // Sunlight fades out over the last degrees above the horizon; the
      // sky's own light never goes quite dark.
      sunIntensity: 3.2 * smooth(-2, 10, degrees),
      ambient: 0.15 + 0.85 * smooth(-12, 20, degrees),
    };
  }

  // -- keeping it smooth ----------------------------------------------------

  /* The frame budget: over each second of frames, a view slower than
     `target` fps draws coarser (detail bias up, then fewer pixels); a view
     well inside it draws finer again, one notch at a time. */
  function createQuality({ target = 60, maxBias = 4, minScale = 0.5 } = {}) {
    const state = { bias: 1, scale: 1, frames: 0, elapsed: 0, fps: target };
    return {
      state,
      sample(ms) {
        state.frames += 1;
        state.elapsed += Math.min(ms, 250);
        if (state.elapsed < 1000) return false;
        state.fps = state.frames * 1000 / state.elapsed;
        state.frames = 0; state.elapsed = 0;
        if (state.fps < target * 0.85) {
          if (state.bias < maxBias) state.bias = Math.min(maxBias, state.bias * 1.5);
          else if (state.scale > minScale) state.scale = Math.max(minScale, state.scale - 0.125);
          else return false;
          return true;
        }
        if (state.fps > target * 0.97) {
          if (state.scale < 1) state.scale = Math.min(1, state.scale + 0.125);
          else if (state.bias > 1) state.bias = Math.max(1, state.bias / 1.5);
          else return false;
          return true;
        }
        return false;
      },
    };
  }

  /* How fast the camera flies, metres a second, at `clearance` metres
     above the ground: quicker the higher it is. */
  function flySpeed(clearance, extent) {
    return Math.max(12, Math.min(extent * 0.08, Math.max(0, clearance) * 0.9 + 12));
  }

  /* A pin's opacity at `distance`: whole near, gone past `far`. */
  function pinOpacity(distance, far) {
    if (distance >= far) return 0;
    return Math.min(1, (far - distance) / (far * 0.35));
  }

  /* Whether the ground stands between `from` and `to` (scene points), by
     `samples` heights along the line. */
  function hidden(ground, from, to, exaggeration, samples = 12) {
    for (let k = 1; k < samples; k++) {
      const t = k / samples;
      const x = from[0] + (to[0] - from[0]) * t, y = from[1] + (to[1] - from[1]) * t, z = from[2] + (to[2] - from[2]) * t;
      if (surfaceAt(ground, x, z, exaggeration) > y + 1) return true;
    }
    return false;
  }

  // -- the city's model -----------------------------------------------------

  /* The meshes of a GLB the city builder writes (web/cartovox-city-glb.js):
     [{name, positions, primitives: [{material, colour, index}]}], every
     node with a mesh, its children's too. */
  function readGlb(bytes) {
    const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
    if (view.getUint32(0, true) !== 0x46546c67) throw new Error(t('Not a GLB model.'));
    const jsonLength = view.getUint32(12, true);
    const json = JSON.parse(new TextDecoder().decode(data.subarray(20, 20 + jsonLength)));
    let binary = null;
    const at = 20 + jsonLength;
    if (at + 8 <= data.byteLength) {
      const length = view.getUint32(at, true);
      binary = data.subarray(at + 8, at + 8 + length);
    }
    const read = (index, Type) => {
      const accessor = json.accessors[index];
      const bufferView = json.bufferViews[accessor.bufferView];
      const size = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 }[accessor.type];
      const start = binary.byteOffset + (bufferView.byteOffset || 0) + (accessor.byteOffset || 0);
      return new Type(binary.buffer.slice(start, start + accessor.count * size * Type.BYTES_PER_ELEMENT));
    };
    const types = { 5125: Uint32Array, 5123: Uint16Array, 5126: Float32Array };
    const meshes = [];
    const visit = (index, path) => {
      const node = json.nodes[index];
      const name = node.name || '';
      if (node.mesh !== undefined) {
        const mesh = json.meshes[node.mesh];
        const first = mesh.primitives[0];
        meshes.push({
          name, path: [...path, name], positions: read(first.attributes.POSITION, Float32Array),
          primitives: mesh.primitives.map(primitive => ({
            material: primitive.material,
            colour: json.materials?.[primitive.material]?.pbrMetallicRoughness?.baseColorFactor || [0.8, 0.8, 0.8, 1],
            name: json.materials?.[primitive.material]?.name || '',
            index: read(primitive.indices, types[json.accessors[primitive.indices].componentType]),
          })),
        });
      }
      for (const child of node.children || []) visit(child, [...path, name]);
    };
    for (const index of json.scenes[json.scene || 0].nodes) visit(index, []);
    return meshes;
  }

  /* The ground of a city's model (its 'Ground' node: a grid of the plan's
     heights, rows of vertices west to east, north first, its last row and
     column on the area's edge) on an even grid of as many nodes. */
  function groundFromGrid(positions, { latitude = 45, axialTilt = 23.5, name = '' } = {}) {
    const count = positions.length / 3;
    let across = 1;
    while (across < count && positions[3 * across + 2] === positions[2]) across++;
    const down = Math.round(count / across);
    if (across < 2 || down < 2 || across * down !== count) throw new Error(t('The city’s ground is not a grid.'));
    const xs = Array.from({ length: across }, (_, i) => positions[3 * i]);
    const zs = Array.from({ length: down }, (_, j) => positions[3 * j * across + 2]);
    const spacing = [(xs[across - 1] - xs[0]) / (across - 1), (zs[down - 1] - zs[0]) / (down - 1)];
    const find = (list, value) => {
      let i = 0;
      while (i < list.length - 2 && list[i + 1] < value) i++;
      const span = list[i + 1] - list[i];
      return [i, span > 0 ? Math.max(0, Math.min(1, (value - list[i]) / span)) : 0];
    };
    const heights = new Float32Array(count);
    const height = (i, j) => positions[3 * (j * across + i) + 1];
    for (let j = 0; j < down; j++) {
      const [b, v] = find(zs, zs[0] + j * spacing[1]);
      for (let i = 0; i < across; i++) {
        const [a, u] = find(xs, xs[0] + i * spacing[0]);
        const top = height(a, b) * (1 - u) + height(a + 1, b) * u;
        const bottom = height(a, b + 1) * (1 - u) + height(a + 1, b + 1) * u;
        heights[j * across + i] = top * (1 - v) + bottom * v;
      }
    }
    return makeGround({ width: across, height: down, spacing, heights, latitude, axialTilt, name });
  }

  /* A city model's meshes merged by material, so a metropolis is a few
     draw calls: [{name, colour, water, positions, index}]. Nodes named in
     `skip` are left out. */
  function mergeModels(meshes, { skip = [] } = {}) {
    const groups = new Map();
    for (const mesh of meshes) {
      if (skip.includes(mesh.name)) continue;
      const remap = new Int32Array(mesh.positions.length / 3).fill(-1);
      for (const primitive of mesh.primitives) {
        let group = groups.get(primitive.material);
        if (!group) {
          group = { name: primitive.name, colour: primitive.colour, water: primitive.name === 'Water', positions: [], index: [] };
          groups.set(primitive.material, group);
        }
        remap.fill(-1);
        for (const old of primitive.index) {
          if (remap[old] < 0) {
            remap[old] = group.positions.length / 3;
            group.positions.push(mesh.positions[3 * old], mesh.positions[3 * old + 1], mesh.positions[3 * old + 2]);
          }
          group.index.push(remap[old]);
        }
      }
    }
    return [...groups.values()].map(group => ({ ...group, positions: Float32Array.from(group.positions),
      index: Uint32Array.from(group.index) }));
  }

  /* A pin a district of a city's model, at the middle of its buildings,
     as shares of the ground's extent. */
  function districtPins(meshes, extent) {
    const found = new Map();
    for (const mesh of meshes) {
      if (mesh.path[1] !== 'Districts' || !mesh.path[2]) continue;
      const name = mesh.path[2];
      const row = found.get(name) || { sx: 0, sz: 0, n: 0 };
      for (let k = 0; k < mesh.positions.length; k += 30) {
        row.sx += mesh.positions[k]; row.sz += mesh.positions[k + 2]; row.n += 1;
      }
      found.set(name, row);
    }
    return [...found].filter(([, row]) => row.n).map(([name, row], index) => ({
      id: `district-${index}`, name, kind: 'district', rank: 1,
      fx: row.sx / row.n / extent[0] + 0.5, fy: row.sz / row.n / extent[1] + 0.5,
    }));
  }

  return {
    CHUNK, STEPS, LAND, SEA, INLAND,
    decodeGround, makeGround, nodeX, nodeZ, lift, heightAt, surfaceAt, wrapsBoth,
    chunkLayout, sideNodes, buildChunk, drawnAt, buildInlandWater, chunkBounds, boxDistance, stepFor,
    riverIndex, riverFloor, buildRivers, unpaintWater,
    pose, cameraPath, frameCount, frameTime,
    sunDirection, skyFor, createQuality, flySpeed, pinOpacity, hidden,
    readGlb, groundFromGrid, mergeModels, districtPins,
  };
}));
