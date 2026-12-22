/* CartoVox: islands from an SVG drawing (Sculpt › Add island › From an SVG file).

   A tester: "Still a svg import to add islands would be nice." An author
   who drew a coastline in Inkscape, Illustrator or Affinity could only trace
   it again by hand, corner by corner. Here the drawing is read once: every
   closed shape in it (paths, each of a path's separate parts, rectangles,
   circles, ellipses and polygons, through every group's transform) becomes
   an outline, and the author places the whole drawing on the map with one
   press: a click puts it at the size typed in the panel, a drag sizes it to
   the pointer and turns it. Each shape is then an ordinary drawn island
   (sculpt-preview.drawnIslandRecord), so Exact shape, the rebuild, Undo and
   the Edits list treat it like one drawn by hand.

   Nothing the file says is run or kept: its markup is read with DOMParser
   and only the geometry is copied into a hidden drawing of our own (the
   shape's outline attributes and transforms; no scripts, styles, links or
   event attributes), which the browser measures and which is then removed.
   A shape inside another (a lake in an island) is left out, as are open
   lines (a river drawn as a stroke) and specks, and the panel says so. */
(function attachAtlasSvgIslands(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSvgIslands = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function svgIslandsModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SVG_NS = 'http://www.w3.org/2000/svg';
  /** A drawn island's outline holds at most this many corners
      (world/terrain_protection.MAX_POLYGON_VERTICES is 200). */
  const MAX_CORNERS = 180;
  /** At most this many islands from one drawing, the largest first. */
  const MAX_ISLANDS = 40;
  /** A file larger than this is not read: an island drawing is small. */
  const MAX_BYTES = 8 * 1024 * 1024;
  /** A shape smaller than this share of the largest is a speck. */
  const SPECK_SHARE = 0.0005;
  /** Points measured along the drawing in all. */
  const SAMPLES = 6000;

  const SHAPES = new Set(['path', 'rect', 'circle', 'ellipse', 'polygon', 'polyline']);
  const CLOSED = new Set(['rect', 'circle', 'ellipse', 'polygon']);
  const GEOMETRY = {
    path: ['d'], rect: ['x', 'y', 'width', 'height', 'rx', 'ry'],
    circle: ['cx', 'cy', 'r'], ellipse: ['cx', 'cy', 'rx', 'ry'],
    polygon: ['points'], polyline: ['points'],
  };

  /* ----- plane geometry --------------------------------------------------- */

  function area(ring) {
    let sum = 0;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
      sum += (ring[j][0] + ring[i][0]) * (ring[j][1] - ring[i][1]);
    }
    return Math.abs(sum) / 2;
  }

  function inside(point, ring) {
    let hit = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      if ((yi > point[1]) !== (yj > point[1])
          && point[0] < (xj - xi) * (point[1] - yi) / ((yj - yi) || 1e-12) + xi) hit = !hit;
    }
    return hit;
  }

  function bounds(rings) {
    let x0 = Infinity; let y0 = Infinity; let x1 = -Infinity; let y1 = -Infinity;
    for (const ring of rings) {
      for (const [x, y] of ring) {
        x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
      }
    }
    return Number.isFinite(x0) ? { x0, y0, x1, y1, width: x1 - x0, height: y1 - y0 } : null;
  }

  function segmentDistance(p, a, b) {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const length = dx * dx + dy * dy;
    const t = length ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length)) : 0;
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
  }

  /** Douglas-Peucker on an open run of points, keeping both ends. */
  function reduce(points, tolerance) {
    if (points.length < 3) return points.slice();
    const keep = new Uint8Array(points.length);
    keep[0] = keep[points.length - 1] = 1;
    const stack = [[0, points.length - 1]];
    while (stack.length) {
      const [first, last] = stack.pop();
      let worst = -1; let at = -1;
      for (let i = first + 1; i < last; i += 1) {
        const d = segmentDistance(points[i], points[first], points[last]);
        if (d > worst) { worst = d; at = i; }
      }
      if (worst > tolerance && at > 0) {
        keep[at] = 1;
        stack.push([first, at], [at, last]);
      }
    }
    return points.filter((_point, i) => keep[i]);
  }

  /** A closed ring with at most ``limit`` corners, as true to it as that
      allows: the tolerance is the smallest that fits, found by halving, and
      never under ``floor`` (a thousandth of the ring's size by default), so
      the points measured along a straight side fold back into one side. */
  function simplify(ring, limit = MAX_CORNERS, floor = null) {
    const open = ring.slice();
    if (open.length > 1) {
      const [fx, fy] = open[0];
      const [lx, ly] = open[open.length - 1];
      if (fx === lx && fy === ly) open.pop();
    }
    if (open.length < 4) return open;
    // Split at the point farthest from the first, so both halves are open runs.
    let far = 1; let best = -1;
    for (let i = 1; i < open.length; i += 1) {
      const d = Math.hypot(open[i][0] - open[0][0], open[i][1] - open[0][1]);
      if (d > best) { best = d; far = i; }
    }
    const run = tolerance => {
      const a = reduce(open.slice(0, far + 1), tolerance);
      const b = reduce([...open.slice(far), open[0]], tolerance);
      return [...a, ...b.slice(1, -1)];
    };
    const box = bounds([open]);
    const least = floor ?? Math.hypot(box.width, box.height) * 0.001;
    const cleaned = run(least);
    if (cleaned.length <= limit) return cleaned.length >= 3 ? cleaned : open;
    let low = least; let high = Math.max(box.width, box.height) || 1;
    let fitted = run(high);
    for (let step = 0; step < 40; step += 1) {
      const middle = (low + high) / 2;
      const candidate = run(middle);
      if (candidate.length <= limit) { fitted = candidate; high = middle; } else low = middle;
    }
    return fitted;
  }

  /** Measured points split where the outline jumps (a path's next part). */
  function splitAtJumps(points, step) {
    const parts = [];
    let current = [];
    const gap = Math.max(step * 3, 1e-9);
    for (const point of points) {
      const last = current[current.length - 1];
      if (last && Math.hypot(point[0] - last[0], point[1] - last[1]) > gap) {
        parts.push(current);
        current = [];
      }
      current.push(point);
    }
    if (current.length) parts.push(current);
    return parts;
  }

  /** Whether a measured part closes on itself (its ends meet). */
  function closes(part) {
    if (part.length < 3) return false;
    const box = bounds([part]);
    const diagonal = Math.hypot(box.width, box.height) || 1;
    const [fx, fy] = part[0];
    const [lx, ly] = part[part.length - 1];
    return Math.hypot(fx - lx, fy - ly) <= diagonal * 0.05;
  }

  /** Islands from measured outlines: holes, open lines and specks left out,
      the largest first, each with at most MAX_CORNERS corners. */
  function islandsFrom(parts) {
    const skipped = { holes: 0, open: 0, specks: 0, over: 0 };
    const closed = [];
    for (const part of parts) {
      if (!part.closed) { skipped.open += 1; continue; }
      const size = area(part.points);
      if (size > 0) closed.push({ points: part.points, size });
    }
    closed.sort((a, b) => b.size - a.size);
    const largest = closed[0]?.size || 0;
    const kept = [];
    for (const ring of closed) {
      if (ring.size < largest * SPECK_SHARE) { skipped.specks += 1; continue; }
      if (kept.some(outer => inside(ring.points[0], outer.points))) { skipped.holes += 1; continue; }
      if (kept.length >= MAX_ISLANDS) { skipped.over += 1; continue; }
      kept.push(ring);
    }
    const rings = kept.map(ring => simplify(ring.points)).filter(ring => ring.length >= 3);
    return { rings, bounds: bounds(rings), skipped };
  }

  /* ----- reading the file ------------------------------------------------- */

  /** A clean copy of the drawing's geometry under ``host``: shapes and
      groups with their outline and transform attributes only. */
  function copyGeometry(source, host, doc) {
    for (const child of Array.from(source.children || [])) {
      const tag = String(child.localName || '').toLowerCase();
      if (child.getAttribute?.('display') === 'none') continue;
      if (tag === 'g' || tag === 'svg' || tag === 'a' || tag === 'switch') {
        const group = doc.createElementNS(SVG_NS, 'g');
        let transform = child.getAttribute('transform') || '';
        if (tag === 'svg') {
          const x = Number(child.getAttribute('x')) || 0;
          const y = Number(child.getAttribute('y')) || 0;
          if (x || y) transform = `translate(${x} ${y}) ${transform}`;
        }
        if (transform) group.setAttribute('transform', transform);
        host.appendChild(group);
        copyGeometry(child, group, doc);
      } else if (SHAPES.has(tag)) {
        const shape = doc.createElementNS(SVG_NS, tag);
        for (const name of [...GEOMETRY[tag], 'transform']) {
          const value = child.getAttribute(name);
          if (value !== null) shape.setAttribute(name, value);
        }
        host.appendChild(shape);
      }
    }
  }

  /** Read an SVG drawing's islands. ``doc`` is the page's document, used
      to measure the copied shapes; nothing of the file stays in it. */
  function readSvg(text, doc = globalThis.document) {
    if (typeof text !== 'string' || !text.trim()) throw new Error(t('This file is empty.'));
    if (text.length > MAX_BYTES) throw new Error(t('This SVG is too large to read as islands (over 8 MB).'));
    const parsed = new DOMParser().parseFromString(text, 'image/svg+xml');
    const root = parsed.documentElement;
    if (!root || root.localName !== 'svg' || parsed.getElementsByTagName('parsererror').length) {
      throw new Error(t('This file is not an SVG drawing CartoVox can read.'));
    }
    const sandbox = doc.createElementNS(SVG_NS, 'svg');
    sandbox.setAttribute('aria-hidden', 'true');
    sandbox.setAttribute('width', '0');
    sandbox.setAttribute('height', '0');
    sandbox.style.cssText = 'position:absolute;left:-10000px;top:0;width:0;height:0;overflow:hidden;visibility:hidden;pointer-events:none';
    copyGeometry(root, sandbox, doc);
    doc.body.appendChild(sandbox);
    try {
      const shapes = Array.from(sandbox.querySelectorAll('path,rect,circle,ellipse,polygon,polyline'));
      const lengths = shapes.map(shape => {
        try { return Math.max(0, Number(shape.getTotalLength()) || 0); } catch (_error) { return 0; }
      });
      const total = lengths.reduce((sum, value) => sum + value, 0);
      if (!(total > 0)) throw new Error(t('No shapes were found in this SVG: draw the islands as filled paths or shapes.'));
      const parts = [];
      shapes.forEach((shape, index) => {
        const length = lengths[index];
        if (!(length > 0)) return;
        const count = Math.max(48, Math.min(SAMPLES, Math.round(SAMPLES * length / total)));
        const step = length / count;
        const matrix = shape.getCTM?.() || null;
        const points = [];
        for (let i = 0; i <= count; i += 1) {
          const at = shape.getPointAtLength(Math.min(length, i * step));
          const placed = matrix ? new DOMPoint(at.x, at.y).matrixTransform(matrix) : at;
          points.push([placed.x, placed.y]);
        }
        const tag = shape.localName;
        // A rectangle, circle, ellipse or polygon is closed by its kind; a
        // path's parts each by whether their ends meet.
        const scale = matrix ? Math.hypot(matrix.a, matrix.b) || 1 : 1;
        const pieces = CLOSED.has(tag) ? [points] : splitAtJumps(points, step * scale);
        for (const piece of pieces) {
          parts.push({ points: piece, closed: CLOSED.has(tag) || closes(piece) });
        }
      });
      const result = islandsFrom(parts);
      if (!result.rings.length) {
        throw new Error(t('No closed shapes were found in this SVG: an island has to be a shape whose outline closes.'));
      }
      return result;
    } finally {
      sandbox.remove();
    }
  }

  /* ----- placing the drawing on the ground -------------------------------- */

  const DEG = Math.PI / 180;

  function destination(lat, lon, east, north, radiusKm) {
    const phi = lat * DEG;
    const distance = Math.hypot(east, north) / radiusKm;
    const azimuth = Math.atan2(east, north);
    const sinLat = Math.max(-1, Math.min(1, Math.sin(phi) * Math.cos(distance)
      + Math.cos(phi) * Math.sin(distance) * Math.cos(azimuth)));
    const outLon = lon * DEG + Math.atan2(Math.sin(azimuth) * Math.sin(distance) * Math.cos(phi),
      Math.cos(distance) - Math.sin(phi) * sinLat);
    const degrees = outLon / DEG;
    return {
      lat: Math.round(Math.asin(sinLat) / DEG * 10000) / 10000,
      lon: Math.round(((((degrees + 180) % 360) + 360) % 360 - 180) * 10000) / 10000,
    };
  }

  /** Each island's corners on the ground: the drawing's centre at
      ``lat``/``lon``, its longer side ``acrossKm`` long, turned clockwise
      by ``turnDeg`` (north up, as the drawing's top was). */
  function place(reading, { lat, lon, acrossKm, turnDeg = 0, radiusKm = 6371 } = {}) {
    const box = reading?.bounds;
    if (!box || !(acrossKm > 0)) return [];
    const longest = Math.max(box.width, box.height) || 1;
    const scale = acrossKm / longest;
    const cx = box.x0 + box.width / 2;
    const cy = box.y0 + box.height / 2;
    const cos = Math.cos(turnDeg * DEG);
    const sin = Math.sin(turnDeg * DEG);
    return reading.rings.map(ring => ring.map(([x, y]) => {
      const east = (x - cx) * scale;
      const north = (cy - y) * scale;
      return destination(lat, lon, east * cos + north * sin, -east * sin + north * cos, radiusKm);
    }));
  }

  return {
    readSvg, place, simplify, reduce, islandsFrom, splitAtJumps, closes, area, inside, bounds,
    MAX_CORNERS, MAX_ISLANDS, MAX_BYTES,
  };
}));
