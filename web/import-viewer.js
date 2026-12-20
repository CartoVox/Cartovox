/* CartoVox import viewer: zoom into an uploaded map, and trace a coastline
   over it by hand when the automatic reading is not acceptable. */
(function attachAtlasImportViewer(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportViewer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importViewerModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // Interface text in the reader's language (web/interface-language.js).
    const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const MIN_ZOOM = 0.05;
    const MAX_ZOOM = 40;
    const MAX_MASK_EDGE = 4096;
    const CLOSE_RADIUS_PX = 9;
    const FREEHAND_STEP_PX = 3;
    /* A freehand outline closes itself when its end meets its start, once
       it has gone somewhere: a wiggle around the first point is not a coast. */
    const MIN_OUTLINE_SPAN_PX = 3 * CLOSE_RADIUS_PX;
    const HANDLE_RADIUS_PX = 7;
    const MIDPOINT_RADIUS_PX = 6;
    /* Auto trace reads the coastline mask at this width at most: enough for
       every bay, few enough points to edit by hand. */
    const MAX_TRACE_EDGE = 2048;
    const MAX_TRACE_POLYGONS = 4096;
    const MAX_TRACE_POINTS = 4096;

    /* ---- pure geometry, shared with the node tests ---------------------- */

    function fitView(stageWidth, stageHeight, imageWidth, imageHeight) {
      const zoom = Math.max(MIN_ZOOM, Math.min(
        stageWidth / Math.max(imageWidth, 1),
        stageHeight / Math.max(imageHeight, 1)));
      return {
        zoom,
        x: (stageWidth - imageWidth * zoom) / 2,
        y: (stageHeight - imageHeight * zoom) / 2,
      };
    }

    function zoomAt(view, factor, screenX, screenY) {
      const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.zoom * factor));
      const ratio = zoom / view.zoom;
      return {
        zoom,
        x: screenX - (screenX - view.x) * ratio,
        y: screenY - (screenY - view.y) * ratio,
      };
    }

    function screenToImage(view, screenX, screenY) {
      return [(screenX - view.x) / view.zoom, (screenY - view.y) / view.zoom];
    }

    function imageToScreen(view, imageX, imageY) {
      return [imageX * view.zoom + view.x, imageY * view.zoom + view.y];
    }

    function maskSize(imageWidth, imageHeight) {
      const longest = Math.max(imageWidth, imageHeight, 1);
      const scale = longest > MAX_MASK_EDGE ? MAX_MASK_EDGE / longest : 1;
      return {
        width: Math.max(16, Math.round(imageWidth * scale)),
        height: Math.max(8, Math.round(imageHeight * scale)),
        scale,
      };
    }

    function signedArea(points) {
      let area = 0;
      for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
        area += (points[j][0] * points[i][1]) - (points[i][0] * points[j][1]);
      }
      return area / 2;
    }

    /* Douglas-Peucker on an open run of points. */
    function simplifyRun(points, tolerance) {
      if (points.length < 3 || tolerance <= 0) return points.slice();
      const keep = new Uint8Array(points.length);
      keep[0] = 1; keep[points.length - 1] = 1;
      const stack = [[0, points.length - 1]];
      while (stack.length) {
        const [start, end] = stack.pop();
        const [ax, ay] = points[start];
        const [bx, by] = points[end];
        const dx = bx - ax; const dy = by - ay;
        const len2 = dx * dx + dy * dy;
        let worst = -1; let worstDistance = tolerance;
        for (let i = start + 1; i < end; i += 1) {
          const [px, py] = points[i];
          const t = len2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
          const distance = Math.hypot(px - (ax + dx * t), py - (ay + dy * t));
          if (distance > worstDistance) { worstDistance = distance; worst = i; }
        }
        if (worst >= 0) { keep[worst] = 1; stack.push([start, worst], [worst, end]); }
      }
      return points.filter((_point, index) => keep[index]);
    }

    /* A closed ring: simplified as an open run that returns to its start,
       then the duplicated start dropped. The start itself always stays, so
       the ring is opened at its point of greatest reach from the first
       vertex, which a straight coast rarely wants to lose. */
    function simplifyRing(points, tolerance) {
      if (points.length < 4) return points.slice();
      let far = 0; let farDistance = -1;
      for (let i = 1; i < points.length; i += 1) {
        const distance = Math.hypot(points[i][0] - points[0][0], points[i][1] - points[0][1]);
        if (distance > farDistance) { farDistance = distance; far = i; }
      }
      const first = simplifyRun(points.slice(0, far + 1), tolerance);
      const second = simplifyRun(points.slice(far).concat([points[0]]), tolerance);
      return first.concat(second.slice(1, -1));
    }

    /* Marching squares over a land mask: every coastline as a closed ring
       of edge midpoints, walked with land on one fixed side, so a ring's
       turning direction says whether it encloses land or water. Rings are
       simplified and the tiniest dropped. Coordinates are mask pixels. */
    function traceMask(mask, width, height, options = {}) {
      const tolerance = Number(options.tolerance ?? 1);
      const minArea = Number(options.minArea ?? 6);
      const maxPolygons = Number(options.maxPolygons ?? MAX_TRACE_POLYGONS);
      const maxPoints = Number(options.maxPoints ?? MAX_TRACE_POINTS);
      const gw = width + 2; const gh = height + 2;   // corner grid, padded with water
      const corner = (i, j) => (i >= 1 && i <= width && j >= 1 && j <= height)
        ? (mask[(j - 1) * width + (i - 1)] ? 1 : 0) : 0;
      // Edge ids: horizontal edge (i, j) runs corner (i,j)-(i+1,j); vertical
      // edge (i, j) runs corner (i,j)-(i,j+1). Each holds one outgoing segment.
      const hId = (i, j) => (j * gw + i) * 2;
      const vId = (i, j) => (j * gw + i) * 2 + 1;
      const edgeOf = { T: (i, j) => hId(i, j), B: (i, j) => hId(i, j + 1), L: (i, j) => vId(i, j), R: (i, j) => vId(i + 1, j) };
      const midpoint = { T: [0.5, 0], B: [0.5, 1], L: [0, 0.5], R: [1, 0.5] };
      const CASES = {
        1: [['L', 'B']], 2: [['B', 'R']], 3: [['L', 'R']], 4: [['T', 'R']],
        5: [['T', 'R'], ['L', 'B']], 6: [['T', 'B']], 7: [['T', 'L']], 8: [['T', 'L']],
        9: [['T', 'B']], 10: [['T', 'L'], ['B', 'R']], 11: [['T', 'R']], 12: [['L', 'R']],
        13: [['B', 'R']], 14: [['L', 'B']],
      };
      const cornerAt = { tl: [0, 0], tr: [1, 0], br: [1, 1], bl: [0, 1] };
      const WRAPPED = { TL: 'tl', LT: 'tl', TR: 'tr', RT: 'tr', RB: 'br', BR: 'br', BL: 'bl', LB: 'bl' };
      const outgoing = new Map();
      for (let j = 0; j < gh - 1; j += 1) {
        for (let i = 0; i < gw - 1; i += 1) {
          const tl = corner(i, j); const tr = corner(i + 1, j);
          const br = corner(i + 1, j + 1); const bl = corner(i, j + 1);
          const index = tl * 8 + tr * 4 + br * 2 + bl;
          const segments = CASES[index];
          if (!segments) continue;
          const landCorners = { tl, tr, br, bl };
          for (let [a, b] of segments) {
            // Land stays on the left of travel (screen axes, y down). A
            // segment between two adjacent edges wraps the corner they
            // share: that corner sits on the left when it is land, on the
            // right when it is the one water corner of the cell. A segment
            // straight across the cell has one whole side of land.
            const [ax, ay] = midpoint[a]; const [bx, by] = midpoint[b];
            const mx = (ax + bx) / 2; const my = (ay + by) / 2;
            const dx = bx - ax; const dy = by - ay;
            const onLeft = ([cx, cy]) => dy * (cx - mx) - dx * (cy - my) > 0;
            const wrapped = WRAPPED[`${a}${b}`];
            let landOnLeft;
            if (wrapped) {
              landOnLeft = onLeft(cornerAt[wrapped]) === Boolean(landCorners[wrapped]);
            } else {
              const side = Object.entries(cornerAt).find(([, corner]) => onLeft(corner));
              landOnLeft = Boolean(landCorners[side[0]]);
            }
            if (!landOnLeft) [a, b] = [b, a];
            outgoing.set(edgeOf[a](i, j), { i, j, from: a, to: b });
          }
        }
      }
      const rings = [];
      const seen = new Set();
      for (const [startEdge, first] of outgoing) {
        if (seen.has(startEdge)) continue;
        const ring = [];
        let edge = startEdge; let segment = first;
        let guard = outgoing.size + 1;
        while (segment && !seen.has(edge) && guard-- > 0) {
          seen.add(edge);
          const [mx, my] = midpoint[segment.from];
          ring.push([segment.i + mx - 0.5, segment.j + my - 0.5]);
          edge = edgeOf[segment.to](segment.i, segment.j);
          segment = outgoing.get(edge);
        }
        if (ring.length >= 3) rings.push(ring);
      }
      const shaped = rings
        .map(ring => simplifyRing(ring, tolerance))
        .map(points => ({ points, area: signedArea(points) }))
        .filter(ring => ring.points.length >= 3 && Math.abs(ring.area) >= minArea)
        .sort((a, b) => Math.abs(b.area) - Math.abs(a.area));
      options.onSummary?.({ found: rings.length, kept: Math.min(shaped.length, maxPolygons),
        removed: rings.length - shaped.length, limited: shaped.length > maxPolygons || shaped.some(ring => ring.points.length > maxPoints) });
      shaped.splice(maxPolygons);
      if (!shaped.length) return [];
      // The largest ring is an outer coast: it cannot sit inside anything.
      const landSign = Math.sign(shaped[0].area) || 1;
      return shaped.map(ring => ({
        kind: Math.sign(ring.area) === landSign ? 'land' : 'water',
        points: ring.points.map(point => [Math.round(point[0] * 100) / 100, Math.round(point[1] * 100) / 100]),
      }));
    }

    /* Scanline fill, largest outline first: land paints 255, water paints
       0, and a smaller shape always lands on top of the bigger one around
       it, so a lake cuts a hole in its continent and an island still rises
       from its lake, whatever order they were drawn in. Rows are sampled
       at their centres. */
    function rasterizeLandMask(polygons, width, height, scale = 1) {
      const mask = new Uint8Array(width * height);
      const ordered = polygons.slice()
        .sort((a, b) => Math.abs(signedArea(b.points || [])) - Math.abs(signedArea(a.points || [])));
      for (const polygon of ordered) {
        const points = polygon.points || [];
        if (points.length < 3) continue;
        const value = polygon.kind === 'water' ? 0 : 255;
        const xs = points.map(point => point[0] * scale);
        const ys = points.map(point => point[1] * scale);
        const top = Math.max(0, Math.floor(Math.min(...ys)));
        const bottom = Math.min(height - 1, Math.ceil(Math.max(...ys)));
        for (let row = top; row <= bottom; row += 1) {
          const y = row + 0.5;
          const crossings = [];
          for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
            const yi = ys[i]; const yj = ys[j];
            if ((yi <= y) === (yj <= y)) continue;
            crossings.push(xs[i] + (y - yi) * (xs[j] - xs[i]) / (yj - yi));
          }
          crossings.sort((a, b) => a - b);
          for (let k = 0; k + 1 < crossings.length; k += 2) {
            const start = Math.max(0, Math.round(crossings[k]));
            const end = Math.min(width, Math.round(crossings[k + 1]));
            if (end > start) mask.fill(value, row * width + start, row * width + end);
          }
        }
      }
      return mask;
    }

    function maskSummary(mask) {
      let land = 0;
      for (let i = 0; i < mask.length; i += 1) if (mask[i]) land += 1;
      return { land_share: mask.length ? land / mask.length : 0 };
    }

    function polygonCounts(polygons) {
      return {
        land: polygons.filter(polygon => polygon.kind !== 'water').length,
        water: polygons.filter(polygon => polygon.kind === 'water').length,
      };
    }

    /* ---- swapping read regions between land and sea --------------------- */

    /* Region numbers from an RGBA readback of the reading's regions PNG
       (world/drawn_outline.encode_regions: low byte red). 0 is outside the
       sheet: neither land nor sea, and not something to click. */
    function regionIdsFromPixels(pixels, count) {
      const ids = new Int32Array(count);
      for (let i = 0; i < count; i += 1) {
        ids[i] = pixels[i * 4] | (pixels[i * 4 + 1] << 8) | (pixels[i * 4 + 2] << 16);
      }
      return ids;
    }

    /* The reading's land mask with whole regions swapped, one click at a
       time, and every swap undoable. A region is swapped to the opposite of
       what most of it is, so a region the river repair nibbled still flips
       as one piece. */
    function createRegionFix(ids, mask) {
      const current = Uint8Array.from(mask, value => (value ? 1 : 0));
      const history = [];
      let starts = null;
      let members = null;
      function index() {
        if (members) return;
        let top = 0;
        for (let i = 0; i < ids.length; i += 1) if (ids[i] > top) top = ids[i];
        const counts = new Uint32Array(top + 2);
        for (let i = 0; i < ids.length; i += 1) counts[ids[i] + 1] += 1;
        for (let i = 1; i < counts.length; i += 1) counts[i] += counts[i - 1];
        starts = counts;
        members = new Uint32Array(ids.length);
        const fill = counts.slice();
        for (let i = 0; i < ids.length; i += 1) members[fill[ids[i]]++] = i;
      }
      function pixelsOf(id) {
        index();
        return id > 0 && id + 1 < starts.length
          ? members.subarray(starts[id], starts[id + 1]) : new Uint32Array(0);
      }
      function isLand(pixels) {
        let land = 0;
        for (let k = 0; k < pixels.length; k += 1) land += current[pixels[k]];
        return land * 2 >= pixels.length;
      }
      function toggleAt(i) {
        const id = ids[i];
        const pixels = pixelsOf(id);
        if (!pixels.length) return null;
        const value = isLand(pixels) ? 0 : 1;
        const previous = new Uint8Array(pixels.length);
        for (let k = 0; k < pixels.length; k += 1) {
          previous[k] = current[pixels[k]];
          current[pixels[k]] = value;
        }
        history.push({ id, previous });
        return { id, land: value === 1, pixels: pixels.length };
      }
      function undo() {
        const step = history.pop();
        if (!step) return null;
        const pixels = pixelsOf(step.id);
        for (let k = 0; k < pixels.length; k += 1) current[pixels[k]] = step.previous[k];
        return { id: step.id, land: isLand(pixels), pixels: pixels.length };
      }
      return Object.freeze({
        mask: current, ids, toggleAt, undo,
        regionAt: i => ids[i] || 0,
        get steps() { return history.length; },
        get swapped() { return new Set(history.map(step => step.id)).size; },
      });
    }

    /* ---- names read off the map (world/map_text.py) --------------------- */

    /* What the review offers for each name, in the server's ids. */
    const NAME_KINDS = Object.freeze([
      ['settlement', 'Settlement'], ['region', 'Region'], ['sea', 'Sea or lake'],
      ['mountain', 'Mountains'], ['river', 'River'], ['realm', 'Realm'], ['other', 'Other name'],
    ]);
    /* A name read this surely is offered for acceptance in one click. */
    const SURE_NAME = 0.9;

    function insideQuad(quad, x, y) {
      let sign = 0;
      for (let i = 0; i < 4; i += 1) {
        const [ax, ay] = quad[i];
        const [bx, by] = quad[(i + 1) % 4];
        const cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax);
        if (cross === 0) continue;
        if (sign === 0) sign = Math.sign(cross);
        else if (Math.sign(cross) !== sign) return false;
      }
      return true;
    }

    /* The topmost name whose lettering covers a picture point (fractions). */
    function labelAt(labels, x, y) {
      for (let index = labels.length - 1; index >= 0; index -= 1) {
        const label = labels[index];
        const quads = Array.isArray(label.quads) && label.quads.length ? label.quads
          : [[[label.box[0], label.box[1]], [label.box[2], label.box[1]],
            [label.box[2], label.box[3]], [label.box[0], label.box[3]]]];
        if (quads.some(quad => insideQuad(quad, x, y))) return label.id;
      }
      return null;
    }

    /* Several readings joined into one name: a two-line realm, or a sea
       name the reader broke where its curve turned. Joined in reading
       order -- top to bottom for lines stacked, left to right along one. */
    function mergeLabels(labels, ids) {
      const chosen = labels.filter(label => ids.includes(label.id));
      if (chosen.length < 2) return null;
      const middle = label => [(label.box[0] + label.box[2]) / 2, (label.box[1] + label.box[3]) / 2];
      const ordered = chosen.slice().sort((a, b) => {
        const [ax, ay] = middle(a);
        const [bx, by] = middle(b);
        const height = Math.max(a.box[3] - a.box[1], b.box[3] - b.box[1]);
        return Math.abs(ay - by) > height * 0.6 ? ay - by : ax - bx;
      });
      const first = ordered[0];
      const box = [Math.min(...chosen.map(l => l.box[0])), Math.min(...chosen.map(l => l.box[1])),
        Math.max(...chosen.map(l => l.box[2])), Math.max(...chosen.map(l => l.box[3]))];
      const town = chosen.find(label => label.kind === 'settlement');
      return {
        ...first,
        id: `${first.id}+${ordered.length - 1}`,
        text: ordered.map(label => String(label.text || '').trim()).filter(Boolean).join(' '),
        box,
        quads: ordered.flatMap(label => label.quads || []),
        words: ordered.flatMap(label => label.words || []),
        confidence: Math.min(...chosen.map(label => Number(label.confidence) || 0)),
        // A merged town keeps its dot; anything else sits on its lettering.
        x: town ? town.x : (box[0] + box[2]) / 2,
        y: town ? town.y : (box[1] + box[3]) / 2,
        kind_reason: 'joined from several readings by you',
        status: 'pending',
        merged_from: ordered.map(label => label.id),
      };
    }

    /* One reading made two names: "Aldmere Karthos" read as one line when
       two towns sit side by side, or a sea and a realm run together. `at` is
       where in the text to cut (a character offset); without one the cut
       falls between the words nearest the middle. Each part keeps the word
       boxes it covers, or, for one word cut inside itself, its share of the
       box along the lettering. Both parts wait for review. */
    function splitLabel(label, at) {
      const text = String(label?.text || '');
      const spaces = [...text.matchAll(/ +/g)].map(match => match.index);
      let cut = Number.isFinite(at) ? Math.round(at) : null;
      if (cut === null) {
        if (!spaces.length) return null;
        cut = spaces.reduce((best, index) => (Math.abs(index - text.length / 2)
          < Math.abs(best - text.length / 2) ? index : best), spaces[0]);
      }
      const left = text.slice(0, cut).trim();
      const right = text.slice(cut).trim();
      if (!left || !right) return null;
      const quads = Array.isArray(label.quads) ? label.quads : [];
      const words = Array.isArray(label.words) ? label.words : [];
      let leftQuads = [];
      let rightQuads = [];
      if (quads.length > 1 && words.length === quads.length) {
        // Words go to the side their middle falls on.
        let start = 0;
        words.forEach((word, index) => {
          const found = text.indexOf(String(word.text || ''), start);
          const begin = found >= 0 ? found : start;
          const middle = begin + String(word.text || '').length / 2;
          start = begin + String(word.text || '').length;
          (middle < cut ? leftQuads : rightQuads).push(quads[index]);
        });
      }
      if (!leftQuads.length || !rightQuads.length) {
        // One word, or words that all fell on one side: cut the lettering's
        // outline where the text is cut, along its top and bottom edges.
        const outline = quads.length ? quads : [[[label.box[0], label.box[1]], [label.box[2], label.box[1]],
          [label.box[2], label.box[3]], [label.box[0], label.box[3]]]];
        const share = cut / Math.max(text.length, 1);
        const along = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
        const first = outline[0];
        const last = outline[outline.length - 1];
        const top = along(first[0], last[1], share);
        const bottom = along(first[3], last[2], share);
        leftQuads = [[first[0], top, bottom, first[3]]];
        rightQuads = [[top, last[1], last[2], bottom]];
      }
      const boxOf = rings => {
        const points = rings.flat();
        return [Math.min(...points.map(p => p[0])), Math.min(...points.map(p => p[1])),
          Math.max(...points.map(p => p[0])), Math.max(...points.map(p => p[1]))];
      };
      const part = (suffix, partText, partQuads, keepAnchor) => {
        const box = boxOf(partQuads);
        return {
          ...label,
          id: `${label.id}${suffix}`,
          text: partText,
          box,
          quads: partQuads,
          words: partText.split(/ +/).map(word => ({ text: word, confidence: label.confidence })),
          // A town keeps its dot on the part nearest it; the other part
          // sits on its own lettering.
          x: keepAnchor ? label.x : (box[0] + box[2]) / 2,
          y: keepAnchor ? label.y : (box[1] + box[3]) / 2,
          kind_reason: 'split from one reading by you',
          status: 'pending',
          split_from: label.id,
        };
      };
      const dot = [Number(label.x), Number(label.y)];
      const distance = rings => {
        const box = boxOf(rings);
        return Math.hypot(Math.max(box[0] - dot[0], 0, dot[0] - box[2]), Math.max(box[1] - dot[1], 0, dot[1] - box[3]));
      };
      const town = label.kind === 'settlement';
      const leftNearer = distance(leftQuads) <= distance(rightQuads);
      return [part('a', left, leftQuads, town && leftNearer), part('b', right, rightQuads, town && !leftNearer)];
    }

    /* A name the reader missed, where the author clicked: waiting for its
       text and kind, and accepted once it has a text, because adding it was
       the decision. `height` is the picture's usual lettering height. */
    function addedLabel(id, x, y, height = 0.02) {
      const h = Math.max(0.004, Number(height) || 0.02);
      const w = h * 4;
      const box = [x - w / 2, y - h / 2, x + w / 2, y + h / 2];
      return {
        id, text: '', kind: 'other', kind_reason: 'added by you', confidence: 1,
        box, quads: [[[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]],
        words: [], x, y, status: 'accepted', added: true,
      };
    }

    /* What generation receives: every accepted name with its text, kind and
       position on the picture. */
    function acceptedNames(labels) {
      return (labels || []).filter(label => label.status === 'accepted'
        && String(label.text || '').trim())
        .map(label => ({ text: String(label.text).trim(), kind: label.kind,
          x: Number(label.x), y: Number(label.y) }));
    }

    function nameCounts(labels) {
      const rows = labels || [];
      return {
        total: rows.length,
        accepted: rows.filter(label => label.status === 'accepted').length,
        rejected: rows.filter(label => label.status === 'rejected').length,
        pending: rows.filter(label => label.status !== 'accepted' && label.status !== 'rejected').length,
      };
    }

    /* ---- the browser controller ----------------------------------------- */

    function edgeField(pixels, width, height) {
      const cost = new Float32Array(width * height).fill(16);
      for (let y = 1; y < height - 1; y++) for (let x = 1; x < width - 1; x++) {
        const i = y * width + x;
        let strength = 0;
        for (let c = 0; c < 3; c++) strength += Math.abs(pixels[(i + 1) * 4 + c] - pixels[(i - 1) * 4 + c])
          + Math.abs(pixels[(i + width) * 4 + c] - pixels[(i - width) * 4 + c]);
        cost[i] = 1 + 15 * (1 - Math.min(1, strength / 220));
      }
      return { cost, width, height };
    }

    function imageEdges(image, createCanvas) {
      const scratch = createCanvas?.();
      if (!scratch?.getContext) return null;
      const w = image.naturalWidth || image.width, h = image.naturalHeight || image.height;
      const scale = Math.min(1, 1024 / Math.max(w, h));
      scratch.width = Math.max(2, Math.round(w * scale)); scratch.height = Math.max(2, Math.round(h * scale));
      const ctx = scratch.getContext('2d');
      ctx.drawImage(image, 0, 0, scratch.width, scratch.height);
      const pixels = ctx.getImageData(0, 0, scratch.width, scratch.height)?.data;
      return pixels?.length ? edgeField(pixels, scratch.width, scratch.height) : null;
    }

    function magneticPath(field, from, to, imageWidth, imageHeight) {
      if (!field) return [from, to];
      const { cost, width, height } = field;
      const sx = width / imageWidth, sy = height / imageHeight;
      const point = p => [Math.max(0, Math.min(width - 1, Math.round(p[0] * sx))),
        Math.max(0, Math.min(height - 1, Math.round(p[1] * sy)))];
      const a = point(from), b = point(to);
      const snap = p => {
        let chosen = p[1] * width + p[0], best = cost[chosen];
        for (let y = Math.max(0, p[1] - 8); y <= Math.min(height - 1, p[1] + 8); y++) {
          for (let x = Math.max(0, p[0] - 8); x <= Math.min(width - 1, p[0] + 8); x++) {
            const score = cost[y * width + x] + Math.hypot(x - p[0], y - p[1]) * 0.8;
            if (score < best) { best = score; chosen = y * width + x; }
          }
        }
        return chosen;
      };
      const start = snap(a), end = snap(b);
      if (cost[start] > 10 || cost[end] > 10) return [from, to];
      const left = Math.max(0, Math.min(a[0], b[0]) - 48), right = Math.min(width - 1, Math.max(a[0], b[0]) + 48);
      const top = Math.max(0, Math.min(a[1], b[1]) - 48), bottom = Math.min(height - 1, Math.max(a[1], b[1]) + 48);
      const distance = new Float32Array(cost.length).fill(Infinity), previous = new Int32Array(cost.length).fill(-1);
      const heap = [];
      const push = row => {
        let i = heap.length; heap.push(row);
        while (i > 0) { const parent = (i - 1) >> 1; if (heap[parent][0] <= row[0]) break;
          heap[i] = heap[parent]; i = parent; } heap[i] = row;
      };
      const pop = () => {
        const best = heap[0], last = heap.pop();
        if (heap.length) { let i = 0;
          while (2 * i + 1 < heap.length) { let child = 2 * i + 1;
            if (child + 1 < heap.length && heap[child + 1][0] < heap[child][0]) child++;
            if (heap[child][0] >= last[0]) break; heap[i] = heap[child]; i = child;
          } heap[i] = last; } return best;
      };
      distance[start] = 0; push([0, start, 0]);
      let remaining = 180000;
      while (heap.length && remaining-- > 0) {
        const [, i, travelled] = pop(); if (travelled > distance[i] + 0.001) continue;
        if (i === end) break;
        const x = i % width, y = Math.floor(i / width);
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          if (!dx && !dy || x + dx < left || x + dx > right || y + dy < top || y + dy > bottom) continue;
          const next = (y + dy) * width + x + dx;
          const step = Math.fround(travelled + Math.hypot(dx, dy) * (cost[i] + cost[next]) / 2);
          if (step < distance[next]) { distance[next] = step; previous[next] = i;
            push([step + Math.hypot(x + dx - end % width, y + dy - Math.floor(end / width)), next, step]); }
        }
      }
      if (previous[end] < 0 || remaining <= 0) return [from, to];
      const path = []; let i = end;
      while (i >= 0) { path.push([i % width / sx, Math.floor(i / width) / sy]); if (i === start) break; i = previous[i]; }
      path.reverse();
      return [from, ...simplifyRun(path, 0.8 / Math.max(sx, sy)), to];
    }

    function create(context = {}) {
      const doc = context.document || {};
      const escapeHtml = context.escapeHtml || (value => String(value));
      const ImageClass = context.Image;
      const createCanvas = context.createCanvas
        || (() => doc.createElement?.('canvas'));
      const raf = context.requestAnimationFrame
        || (callback => setTimeout(callback, 16));
      const win = context.window
        || (typeof globalThis !== 'undefined' ? globalThis : null);
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      const state = {
        open: false,
        mode: 'inspect',          // 'inspect' | 'trace' | 'labels'
        tool: 'pan',              // 'pan' | 'edit' | 'land' | 'water'
        edges: null,
        detectionSize: { width: 1024, height: 512 },
        // A picture combined from several files (import-mosaic.js): its
        // transparency is where no file reached, which the coastline panel
        // reads as no part of the map rather than as the coastline.
        gaps: false,
        traceSummary: null,
        landMask: '',             // the coastline CartoVox read, as a mask data URL
        view: { zoom: 1, x: 0, y: 0 },
        source: null,
        preview: null,
        sourceWidth: 0,
        sourceHeight: 0,
        opacity: 1,
        // How strongly the interpreted coastline is drawn over the upload.
        // Opening from the interpretation's own thumbnail makes it the
        // subject rather than an overlay.
        previewAlpha: 0.6,
        showPreview: true,
        polygons: [],
        active: null,             // polygon being drawn
        selected: -1,             // polygon chosen with a Pan click
        history: [],
        future: [],
        hover: null,              // pointer in image space while drawing
        drag: null,
        onTrace: null,
        // Told what closing left unused, so the import can say so.
        onClose: null,
        // The outlines last handed to the import, as JSON.
        appliedText: '',
        name: '',
        frame: 0,
        // The names review: every reading, its status, and which are chosen.
        labels: [],
        labelSelection: [],
        // Adding a name the reader missed: the next click on the map places it.
        addingName: false,
        // Where the cursor last stood in a name's text, for Split.
        nameCaret: null,
        onLabels: null,
        // Swapping regions of the reading between land and sea.
        regionFix: null,
        regionSize: null,
        regionOverlay: null,
        fixing: false,
        readingLabel: '',
      };
      const removeListeners = [];
      let initialized = false;
      let revision = 0;
      let pendingApply = null;
      let draftStore = null;
      const coast = context.coastlineDetection?.create({
        document: doc, Image: ImageClass, prefix: 'import-coast', createCanvas,
        AbortController: context.AbortController, fetch: (...args) => context.fetch(...args),
        requestConfirmation: context.requestConfirmation,
        getSize: () => state.detectionSize, redraw: requestDraw,
        readingOptions: () => (state.gaps ? { gaps: true } : {}),
        applyMask: (image, result) => traceImage(image, result.width, result.height),
      });

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler, options);
        removeListeners.push(() => target.removeEventListener?.(name, handler, options));
      }

      /* A big upload (IM-1 part B) is drawn from a working image no longer
         than 4,096 pixels, with the full-resolution tiles on screen fetched
         at the level the zoom needs, so the window never holds the whole
         picture. A small one, or a picture before its upload is stored,
         loads whole as before. */
      const TILE_CACHE = 192;

      async function loadTiledSource(uploadId) {
        if (!uploadId || typeof context.fetch !== 'function') return null;
        try {
          const response = await context.fetch(
            `/api/import-workshop/picture?upload=${encodeURIComponent(uploadId)}`);
          if (!response?.ok) return null;
          const record = await response.json();
          if (!record?.tiled || !record.key || !record.working) return null;
          const working = await loadImage(
            `/api/import-workshop/picture/working?key=${encodeURIComponent(record.key)}`);
          return working ? { record, working, cache: new Map(), waiting: new Set() } : null;
        } catch (error) {
          return null;
        }
      }

      function tileLevel(record, zoom) {
        // The coarsest level still at least as fine as the screen, and
        // finer than the working image (which is drawn underneath anyway).
        const wanted = Math.floor(Math.log2(1 / Math.max(zoom, 1e-6)));
        const levels = record.levels.map(entry => entry.level)
          .filter(level => level < record.working.level);
        if (!levels.length) return null;
        const finest = Math.min(...levels);
        const chosen = Math.max(finest, Math.min(wanted, Math.max(...levels)));
        return record.levels.find(entry => entry.level === chosen) || null;
      }

      function drawTiles(ctx, ox, oy, width, height) {
        const tiles = state.tiles;
        if (!tiles) return;
        const { record } = tiles;
        const zoom = state.view.zoom;
        // Past one screen pixel per working pixel the working image blurs.
        if (zoom * (record.width / record.working.width) <= 1.01) return;
        const entry = tileLevel(record, zoom);
        if (!entry) return;
        const size = record.tile;
        const sx = record.width / entry.width, sy = record.height / entry.height;
        const left = Math.max(0, -ox / zoom), top = Math.max(0, -oy / zoom);
        const right = Math.min(record.width, (width - ox) / zoom);
        const bottom = Math.min(record.height, (height - oy) / zoom);
        if (right <= left || bottom <= top) return;
        const c0 = Math.floor(left / (size * sx)), c1 = Math.min(entry.columns - 1, Math.floor(right / (size * sx)));
        const r0 = Math.floor(top / (size * sy)), r1 = Math.min(entry.rows - 1, Math.floor(bottom / (size * sy)));
        if ((c1 - c0 + 1) * (r1 - r0 + 1) > TILE_CACHE / 2) return;
        for (let row = r0; row <= r1; row += 1) {
          for (let column = c0; column <= c1; column += 1) {
            const key = `${entry.level}/${column}/${row}`;
            const image = tiles.cache.get(key);
            if (image) {
              tiles.cache.delete(key);
              tiles.cache.set(key, image);
              ctx.drawImage(image, ox + column * size * sx * zoom, oy + row * size * sy * zoom,
                image.width * sx * zoom, image.height * sy * zoom);
            } else if (!tiles.waiting.has(key)) {
              tiles.waiting.add(key);
              loadImage(`/api/import-workshop/picture/tile?key=${encodeURIComponent(record.key)}`
                + `&level=${entry.level}&column=${column}&row=${row}`).then((loaded) => {
                tiles.waiting.delete(key);
                if (!loaded || state.tiles !== tiles) return;
                tiles.cache.set(key, loaded);
                while (tiles.cache.size > TILE_CACHE) tiles.cache.delete(tiles.cache.keys().next().value);
                if (!state.frame) state.frame = raf(() => { state.frame = 0; draw(); });
              });
            }
          }
        }
      }

      function loadImage(dataUrl) {
        return new Promise((resolve) => {
          if (!dataUrl || !ImageClass) { resolve(null); return; }
          const image = new ImageClass();
          image.onload = () => resolve(image);
          image.onerror = () => resolve(null);
          image.src = dataUrl;
        });
      }

      function stageSize() {
        const stage = node('import-viewer-stage');
        const rect = stage?.getBoundingClientRect?.();
        return {
          width: Math.max(1, Math.floor(rect?.width || stage?.clientWidth || 800)),
          height: Math.max(1, Math.floor(rect?.height || stage?.clientHeight || 500)),
        };
      }

      function fit() {
        const { width, height } = stageSize();
        // The names review's list sits over the right of the stage; the map
        // fits the part it leaves open, so no name starts hidden under it.
        const panel = state.mode === 'labels' ? node('import-names-panel') : null;
        const inset = panel && !panel.hidden
          ? Math.min(width / 2, (panel.getBoundingClientRect?.().width || 0) + 24) : 0;
        state.view = fitView(width - inset, height, state.sourceWidth, state.sourceHeight);
        requestDraw();
      }

      function setZoom(factor, screenX, screenY) {
        const { width, height } = stageSize();
        state.view = zoomAt(state.view,
          factor, screenX ?? width / 2, screenY ?? height / 2);
        requestDraw();
      }

      function syncControls() {
        const zoomLabel = node('import-viewer-zoom-label');
        const stamp = node('import-viewer-meta');
        if (stamp) stamp.textContent = [`${Math.round(state.view.zoom * 100)}%`,
          state.mode === 'trace' ? node('tracing-draft-status')?.textContent : uiText('Preview')].filter(Boolean).join(' · ');

        if (zoomLabel) zoomLabel.textContent = `${Math.round(state.view.zoom * 100)}%`;
        const tracing = state.mode === 'trace';
        const reviewing = state.mode === 'labels';
        const namesPanel = node('import-names-panel');
        if (namesPanel) namesPanel.hidden = !reviewing;
        if (reviewing) syncNames();
        node('import-viewer-trace-tools')?.classList.toggle('hidden', !tracing);
        node('import-viewer-apply')?.classList.toggle('hidden', !tracing);
        TOOL_IDS.forEach((tool) => {
          node(`import-viewer-tool-${tool}`)?.classList.toggle('active', state.tool === tool);
          const button = node(`import-viewer-tool-${tool}`);
          if (button) button.setAttribute?.('aria-pressed', String(state.tool === tool));
        });
        const auto = node('import-viewer-auto-trace');
        if (auto) auto.disabled = !state.landMask || state.tracing;
        const undo = node('import-viewer-undo');
        if (undo) undo.disabled = !state.active && !state.history.length;
        const redo = node('import-viewer-redo');
        if (redo) redo.disabled = Boolean(state.active) || !state.future.length;
        const closeButton = node('import-viewer-close-outline');
        if (closeButton) closeButton.disabled = !state.active || state.active.points.length < 3;
        const deleteButton = node('import-viewer-delete');
        if (deleteButton) deleteButton.disabled = !state.polygons[state.selected];
        const clear = node('import-viewer-clear');
        if (clear) clear.disabled = !state.polygons.length && !state.active;
        const badge = node('import-viewer-outline-count');
        if (badge) {
          const total = state.polygons.length;
          badge.textContent = total ? String(total) : '';
          badge.hidden = total === 0;
        }
        const apply = node('import-viewer-apply');
        const counts = polygonCounts(state.polygons);
        const detected = tracing && !counts.land ? detectionOffer() : null;
        if (apply) {
          apply.disabled = counts.land === 0 && !detected;
          apply.textContent = counts.land
            ? uiText('Use traced coastline ({land} land, {water} water)', { land: counts.land, water: counts.water })
            : detected ? (detected.corrected ? uiText('Use corrected coastline') : uiText('Use detected coastline'))
              : uiText('Draw at least one land outline');
        }
        const canFix = state.mode === 'inspect' && Boolean(state.regionFix);
        node('import-viewer-region-tools')?.classList.toggle('hidden', !canFix);
        const fixButton = node('import-viewer-fix-regions');
        if (fixButton) fixButton.setAttribute?.('aria-pressed', String(canFix && state.fixing));
        const regionUndo = node('import-viewer-region-undo');
        if (regionUndo) regionUndo.disabled = !canFix || !state.regionFix.steps;
        const regionApply = node('import-viewer-region-apply');
        if (regionApply) {
          regionApply.classList.toggle('hidden', !canFix || !state.regionFix.steps);
          const swapped = canFix ? state.regionFix.swapped : 0;
          regionApply.textContent = swapped === 1 ? uiText('Use this coastline (1 region swapped)')
            : uiText('Use this coastline ({count} regions swapped)', { count: swapped });
        }
        const readingNote = node('import-viewer-reading');
        if (readingNote) readingNote.textContent = state.readingLabel || '';
        const status = node('import-viewer-status');
        if (status && state.statusOverride) {
          // A message about what just happened stays until the next action.
          status.textContent = state.statusOverride;
        } else if (status) {
          if (reviewing && state.addingName) {
            status.textContent = uiText('Click the map where the missing name is written, then type it · Esc cancels');
          } else if (reviewing) {
            const counts = nameCounts(state.labels);
            status.textContent = uiText('{accepted} accepted, {rejected} rejected, {pending} to review · Shift-click adds to the choice', counts);
          } else if (canFix && state.fixing) {
            status.textContent = uiText('Click a region to swap land and sea (green is land) · {count} swapped', {
              count: state.regionFix.swapped });
          } else if (!tracing) {
            status.textContent = '';
          } else if (state.active && state.tool === 'pan') {
            const count = state.active.points.length;
            status.textContent = state.active.kind === 'water'
              ? uiText('{count} points so far · choose Water to continue · Enter closes, Esc cancels', { count })
              : uiText('{count} points so far · choose Land to continue · Enter closes, Esc cancels', { count });
          } else if (state.active) {
            status.textContent = uiText('{count} points · Close outline, Enter or the first point closes it · Esc cancels', {
              count: state.active.points.length });
          } else if (state.tool === 'edit' && state.polygons[state.selected]) {
            const values = { number: state.selected + 1, count: state.polygons[state.selected].points.length };
            status.textContent = state.polygons[state.selected].kind === 'water'
              ? uiText('Water outline {number}, {count} points · drag a point to move it; a hollow midpoint adds one · Delete removes it', values)
              : uiText('Land outline {number}, {count} points · drag a point to move it; a hollow midpoint adds one · Delete removes it', values);
          } else if (state.tool === 'edit') {
            status.textContent = state.polygons.length
              ? uiText('Click an outline to show its points.')
              : detected
                ? (detected.corrected
                  ? uiText('Nothing to edit yet: draw an outline, press Auto trace, or use the corrected coastline.')
                  : uiText('Nothing to edit yet: draw an outline, press Auto trace, or use the detected coastline.'))
                : uiText('Nothing to edit yet: draw an outline or press Auto trace.');
          } else if (state.polygons[state.selected]) {
            status.textContent = state.polygons[state.selected].kind === 'water'
              ? uiText('Water outline {number} selected · Delete removes it', { number: state.selected + 1 })
              : uiText('Land outline {number} selected · Delete removes it', { number: state.selected + 1 });
          } else if (state.tool === 'pan') {
            status.textContent = '';
          } else {
            status.textContent = state.tool === 'water'
              ? uiText('Drawing water: click for corners, drag to sketch.')
              : state.tool === 'land' ? uiText('Drawing land: click for corners, drag to sketch.')
                : uiText('Drawing {tool}: click for corners, drag to sketch.', { tool: state.tool });
          }
        }
        const opacity = node('import-viewer-opacity');
        if (opacity && Number(opacity.value) !== state.opacity) {
          opacity.value = String(state.opacity);
        }
        const showPreview = node('import-viewer-show-preview');
        if (showPreview) {
          showPreview.checked = state.showPreview;
          showPreview.disabled = !state.preview;
        }
      }

      function requestDraw() {
        if (state.open && state.mode === 'trace') draftStore?.changed();
        if (state.frame) return;
        state.frame = raf(() => { state.frame = 0; draw(); });
      }

      function drawPolygon(ctx, polygon, closed, options = {}) {
        const points = polygon.points;
        if (!points.length) return;
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (closed) ctx.closePath();
        const water = polygon.kind === 'water';
        ctx.fillStyle = water
          ? `rgba(56, 132, 214, ${options.selected ? 0.5 : 0.32})`
          : `rgba(112, 196, 96, ${options.selected ? 0.48 : 0.30})`;
        ctx.strokeStyle = options.selected ? '#ffd27a' : water ? '#8ec5ff' : '#c8ff9a';
        ctx.lineWidth = options.selected ? 3 : 2;
        if (closed) ctx.fill();
        ctx.stroke();
        if (options.selected) {
          ctx.setLineDash?.([6, 4]);
          ctx.strokeStyle = 'rgba(255, 210, 122, 0.55)';
          ctx.lineWidth = 6;
          ctx.stroke();
          ctx.setLineDash?.([]);
        }
        if (!closed) {
          const [x, y] = imageToScreen(state.view, points[0][0], points[0][1]);
          if (points.length > 1) {
            // The closing edge, so the shape about to be made is visible.
            const [ax, ay] = imageToScreen(state.view,
              points[points.length - 1][0], points[points.length - 1][1]);
            ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(x, y);
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.4)';
            ctx.lineWidth = 1;
            ctx.setLineDash?.([2, 5]);
            ctx.stroke();
            ctx.setLineDash?.([]);
          }
          // The first point: a target that grows when the pointer can close
          // the outline on it.
          const near = state.hover && nearFirstPoint(state.hover);
          ctx.beginPath();
          ctx.arc(x, y, near ? CLOSE_RADIUS_PX : 5, 0, Math.PI * 2);
          ctx.fillStyle = near ? 'rgba(255, 233, 184, 0.9)' : '#ffffff';
          ctx.fill();
          if (near) {
            ctx.strokeStyle = '#ffe9b8';
            ctx.lineWidth = 2;
            ctx.stroke();
          }
        }
      }

      /* The selected outline's points as squares to drag, and hollow
         circles between them where a new point can be pulled out. */
      function drawHandles(ctx, polygon) {
        const points = polygon.points;
        ctx.save();
        ctx.lineWidth = 1.5;
        for (let i = 0; i < points.length; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = imageToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = imageToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) > MIDPOINT_RADIUS_PX * 4) {
            ctx.beginPath();
            ctx.arc((ax + bx) / 2, (ay + by) / 2, 3.5, 0, Math.PI * 2);
            ctx.fillStyle = 'rgba(13, 26, 46, 0.9)';
            ctx.fill();
            ctx.strokeStyle = '#ffd27a';
            ctx.stroke();
          }
        }
        points.forEach((point) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          ctx.fillStyle = '#ffd27a';
          ctx.strokeStyle = '#0d1a2e';
          ctx.beginPath();
          ctx.rect(x - 4, y - 4, 8, 8);
          ctx.fill();
          ctx.stroke();
        });
        ctx.restore();
      }

      function draw() {
        const canvas = node('import-viewer-canvas');
        const ctx = canvas?.getContext?.('2d');
        if (!canvas || !ctx) return;
        const { width, height } = stageSize();
        const ratio = (context.devicePixelRatio ?? win?.devicePixelRatio) || 1;
        if (canvas.width !== Math.round(width * ratio)
            || canvas.height !== Math.round(height * ratio)) {
          canvas.width = Math.round(width * ratio);
          canvas.height = Math.round(height * ratio);
          canvas.style.width = `${width}px`;
          canvas.style.height = `${height}px`;
        }
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = '#0d1a2e';
        ctx.fillRect(0, 0, width, height);
        ctx.imageSmoothingEnabled = state.view.zoom < 2;
        const [ox, oy] = imageToScreen(state.view, 0, 0);
        const drawWidth = state.sourceWidth * state.view.zoom;
        const drawHeight = state.sourceHeight * state.view.zoom;
        if (state.source) {
          ctx.globalAlpha = state.opacity;
          ctx.drawImage(state.source, ox, oy, drawWidth, drawHeight);
          drawTiles(ctx, ox, oy, width, height);
        }
        const swapping = state.mode === 'inspect' && state.regionFix && state.regionOverlay
          && (state.fixing || state.regionFix.steps);
        if (swapping && state.showPreview) {
          // The reading as it will be used, swaps included: the server's
          // preview no longer says what the author has changed.
          ctx.globalAlpha = 1;
          ctx.imageSmoothingEnabled = false;
          ctx.drawImage(state.regionOverlay, ox, oy, drawWidth, drawHeight);
          ctx.imageSmoothingEnabled = state.view.zoom < 2;
        } else if (state.preview && state.showPreview) {
          ctx.globalAlpha = state.mode === 'trace' ? 0.35 : state.previewAlpha;
          ctx.drawImage(state.preview, ox, oy, drawWidth, drawHeight);
        }
        ctx.globalAlpha = 1;
        ctx.strokeStyle = 'rgba(255,255,255,0.35)';
        ctx.lineWidth = 1;
        ctx.strokeRect(ox + 0.5, oy + 0.5, drawWidth, drawHeight);
        coast?.draw(ctx, state.view.x, state.view.y,
          state.sourceWidth * state.view.zoom, state.sourceHeight * state.view.zoom);
        if (state.mode === 'labels') drawLabels(ctx);
        state.polygons.forEach((polygon, index) => drawPolygon(ctx, polygon, true,
          { selected: index === state.selected }));
        if (state.active) drawPolygon(ctx, state.active, false);
        if (state.tool === 'edit' && state.polygons[state.selected]) {
          drawHandles(ctx, state.polygons[state.selected]);
        }
        syncControls();
      }

      /* ---- the names review ------------------------------------------------- */

      const NAME_COLOURS = { accepted: '#8fe388', rejected: 'rgba(255, 138, 128, 0.75)', pending: '#ffd27a' };

      /* Each reading drawn over the lettering it came from, in the colour of
         its status; the chosen ones filled, a town's dot marked. */
      function drawLabels(ctx) {
        ctx.save();
        state.labels.forEach((label) => {
          const chosen = state.labelSelection.includes(label.id);
          const colour = NAME_COLOURS[label.status] || NAME_COLOURS.pending;
          ctx.setLineDash?.(label.status === 'rejected' ? [4, 4] : []);
          ctx.strokeStyle = colour;
          ctx.lineWidth = chosen ? 3 : 1.5;
          (label.quads || []).forEach((quad) => {
            ctx.beginPath();
            quad.forEach(([fx, fy], index) => {
              const [x, y] = imageToScreen(state.view, fx * state.sourceWidth, fy * state.sourceHeight);
              if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
            });
            ctx.closePath();
            if (chosen) {
              ctx.fillStyle = 'rgba(255, 210, 122, 0.22)';
              ctx.fill();
            }
            ctx.stroke();
          });
          if (label.kind === 'settlement' && label.status !== 'rejected') {
            const [x, y] = imageToScreen(state.view, label.x * state.sourceWidth, label.y * state.sourceHeight);
            ctx.setLineDash?.([]);
            ctx.beginPath();
            ctx.arc(x, y, chosen ? 6 : 4, 0, Math.PI * 2);
            ctx.stroke();
          }
        });
        ctx.setLineDash?.([]);
        ctx.restore();
      }

      function kindOptions(kind) {
        return NAME_KINDS.map(([id, text]) =>
          `<option value="${id}"${id === kind ? ' selected' : ''}>${escapeHtml(uiText(text))}</option>`).join('');
      }

      /* The list beside the map, one row per reading. Rebuilt when the set
         or an order changes, never while a name is being typed. */
      function renderNames() {
        const list = node('import-names-list');
        if (!list) return;
        list.innerHTML = state.labels.map((label) => {
          const chosen = state.labelSelection.includes(label.id);
          const sure = Math.round((Number(label.confidence) || 0) * 100);
          return `<li class="import-name is-${escapeHtml(label.status || 'pending')}${chosen ? ' is-chosen' : ''}" data-name-id="${escapeHtml(label.id)}">
            <input type="text" class="import-name-text" data-name-text value="${escapeHtml(label.text)}" aria-label="Name as read" data-i18n-attrs="aria-label" spellcheck="false">
            <select data-name-kind aria-label="Kind of name" data-i18n-attrs="aria-label">${kindOptions(label.kind)}</select>
            <span class="import-name-why" title="${escapeHtml(label.kind_reason || '')}">${escapeHtml(uiText('{percent}% sure · {reason}', { percent: sure, reason: label.kind_reason || '' }))}</span>
            <span class="import-name-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-name-status="accepted" aria-pressed="${label.status === 'accepted'}" data-i18n="Accept">Accept</button>
              <button type="button" class="btn btn-ghost btn-sm" data-name-status="rejected" aria-pressed="${label.status === 'rejected'}" data-i18n="Reject">Reject</button>
            </span>
          </li>`;
        }).join('');
        syncNames();
      }

      function syncNames() {
        const counts = nameCounts(state.labels);
        const summary = node('import-names-summary');
        if (summary) {
          summary.textContent = counts.total
            ? (counts.total === 1
              ? uiText('1 name read: {accepted} accepted, {rejected} rejected, {pending} to review.', counts)
              : uiText('{total} names read: {accepted} accepted, {rejected} rejected, {pending} to review.', counts))
            : uiText('No names were read on this picture.');
        }
        const merge = node('import-names-merge');
        if (merge) merge.disabled = state.labelSelection.length < 2;
        const split = node('import-names-split');
        if (split) {
          const chosen = state.labels.find(label => label.id === state.labelSelection[0]);
          split.disabled = state.labelSelection.length !== 1 || !chosen
            || !(splitLabel(chosen, caretIn(chosen)) || splitLabel(chosen));
        }
        const add = node('import-names-add');
        if (add) {
          add.setAttribute?.('aria-pressed', String(state.addingName));
          add.classList?.toggle?.('active', state.addingName);
        }
        const sure = node('import-names-accept-sure');
        if (sure) {
          sure.disabled = !state.labels.some(label => label.status === 'pending'
            && Number(label.confidence) >= SURE_NAME);
        }
        Array.from(node('import-names-list')?.children || []).forEach((row) => {
          const label = state.labels.find(item => item.id === row.dataset?.nameId);
          if (!label) return;
          row.className = `import-name is-${label.status || 'pending'}${state.labelSelection.includes(label.id) ? ' is-chosen' : ''}`;
          row.querySelectorAll?.('[data-name-status]').forEach((button) => {
            button.setAttribute?.('aria-pressed', String(button.dataset.nameStatus === label.status));
          });
        });
      }

      function namesChanged() {
        if (typeof state.onLabels === 'function') {
          state.onLabels(state.labels.map(label => ({ ...label })));
        }
        syncNames();
        requestDraw();
      }

      function selectLabel(id, additive = false) {
        if (!id) {
          if (!additive) state.labelSelection = [];
        } else if (additive) {
          state.labelSelection = state.labelSelection.includes(id)
            ? state.labelSelection.filter(item => item !== id)
            : [...state.labelSelection, id];
        } else {
          state.labelSelection = [id];
        }
        syncNames();
        const row = id && node('import-names-list')?.querySelector?.(`[data-name-id="${id}"]`);
        row?.scrollIntoView?.({ block: 'nearest' });
        requestDraw();
        return state.labelSelection.slice();
      }

      function setLabel(id, changes) {
        let changed = false;
        state.labels = state.labels.map((label) => {
          if (label.id !== id) return label;
          changed = true;
          return { ...label, ...changes };
        });
        if (changed) namesChanged();
        return changed;
      }

      function setLabelStatus(ids, status) {
        const chosen = Array.isArray(ids) ? ids : [ids];
        state.labels = state.labels.map(label => (chosen.includes(label.id)
          ? { ...label, status: label.status === status ? 'pending' : status } : label));
        namesChanged();
      }

      function acceptSure() {
        state.labels = state.labels.map(label => (label.status === 'pending'
          && Number(label.confidence) >= SURE_NAME ? { ...label, status: 'accepted' } : label));
        namesChanged();
      }

      function caretIn(label) {
        return state.nameCaret && label && state.nameCaret.id === label.id ? state.nameCaret.at : undefined;
      }

      /* The chosen reading made two names, cut where the cursor stood in
         its text, or between its middle words. */
      function splitSelected() {
        if (state.labelSelection.length !== 1) return false;
        const at = state.labels.findIndex(label => label.id === state.labelSelection[0]);
        if (at < 0) return false;
        const parts = splitLabel(state.labels[at], caretIn(state.labels[at])) || splitLabel(state.labels[at]);
        if (!parts) return false;
        state.labels = [...state.labels.slice(0, at), ...parts, ...state.labels.slice(at + 1)];
        state.labelSelection = parts.map(part => part.id);
        state.nameCaret = null;
        renderNames();
        namesChanged();
        return true;
      }

      function setAddingName(on) {
        state.addingName = Boolean(on);
        state.statusOverride = '';
        syncControls();
        return state.addingName;
      }

      /* A missed name placed at a picture point (fractions): listed at the
         top of the review, chosen, with its text box ready to type in. */
      function addName(x, y) {
        const heights = state.labels.map(label => Number(label.height) || (label.box[3] - label.box[1]))
          .filter(value => value > 0).sort((a, b) => a - b);
        let number = 1;
        while (state.labels.some(label => label.id === `A${number}`)) number += 1;
        const label = addedLabel(`A${number}`, x, y, heights[Math.floor(heights.length / 2)]);
        state.labels = [label, ...state.labels];
        state.labelSelection = [label.id];
        state.addingName = false;
        renderNames();
        namesChanged();
        syncControls();
        node('import-names-list')?.querySelector?.(`[data-name-id="${label.id}"] [data-name-text]`)?.focus?.();
        return label;
      }

      function mergeSelected() {
        const merged = mergeLabels(state.labels, state.labelSelection);
        if (!merged) return false;
        const at = state.labels.findIndex(label => state.labelSelection.includes(label.id));
        const rest = state.labels.filter(label => !state.labelSelection.includes(label.id));
        rest.splice(Math.min(at, rest.length), 0, merged);
        state.labels = rest;
        state.labelSelection = [merged.id];
        renderNames();
        namesChanged();
        return true;
      }

      /* ---- tracing --------------------------------------------------------- */

      function beginPolygon(kind, point) {
        state.active = { kind, points: [point] };
        state.selected = -1;
      }

      function rememberPolygons() {
        state.history.push({ polygons: state.polygons.slice() });
        state.future = [];
      }

      /* Ray casting in image space. */
      function polygonContains(points, [px, py]) {
        let inside = false;
        for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
          const [xi, yi] = points[i];
          const [xj, yj] = points[j];
          if ((yi > py) !== (yj > py)
              && px < ((xj - xi) * (py - yi)) / ((yj - yi) || 1e-9) + xi) inside = !inside;
        }
        return inside;
      }

      /* The topmost outline under an image point: a lake drawn inside a
         coast comes later in the list, so it wins. */
      function polygonAt(point) {
        for (let index = state.polygons.length - 1; index >= 0; index -= 1) {
          if (polygonContains(state.polygons[index].points, point)) return index;
        }
        return -1;
      }

      function selectPolygon(index) {
        state.selected = state.polygons[index] ? index : -1;
        requestDraw();
        return state.selected;
      }

      function vertexAt(polygon, sx, sy) {
        let best = -1; let bestDistance = HANDLE_RADIUS_PX;
        polygon.points.forEach((point, index) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          const distance = Math.hypot(sx - x, sy - y);
          if (distance <= bestDistance) { bestDistance = distance; best = index; }
        });
        return best;
      }

      /* The segment whose midpoint handle is under the pointer. */
      function midpointAt(polygon, sx, sy) {
        const points = polygon.points;
        let best = -1; let bestDistance = MIDPOINT_RADIUS_PX;
        for (let i = 0; i < points.length; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = imageToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = imageToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) <= MIDPOINT_RADIUS_PX * 4) continue;
          const distance = Math.hypot(sx - (ax + bx) / 2, sy - (ay + by) / 2);
          if (distance <= bestDistance) { bestDistance = distance; best = i; }
        }
        return best;
      }

      function editablePoint(point) {
        return [Math.round(point[0] * 100) / 100, Math.round(point[1] * 100) / 100];
      }

      function removeVertex(polygonIndex, vertex) {
        const polygon = state.polygons[polygonIndex];
        if (!polygon || polygon.points.length <= 3 || !polygon.points[vertex]) return false;
        rememberPolygons();
        state.polygons = state.polygons.map((row, index) => index === polygonIndex
          ? { ...row, points: row.points.filter((_point, i) => i !== vertex) } : row);
        requestDraw();
        return true;
      }

      /* Auto trace: the coastline CartoVox read, as outlines to edit. It
         replaces what is drawn; Undo brings that back. */
      async function autoTrace() {
        if (!state.landMask || state.tracing) return false;
        const request = revision;
        const button = node('import-viewer-auto-trace');
        try {
          // Decoding the mask and walking its outlines is one long
          // synchronous stretch; the button says so from the first frame.
          return await trackWork(async () => {
            state.tracing = true;
            syncControls();
            const image = await loadImage(state.landMask);
            if (request !== revision) return false;
            await new Promise(resolve => raf(() => resolve()));
            const scratch = createCanvas();
            const ctx = scratch?.getContext?.('2d');
            if (!image || !scratch || !ctx) {
              setStatusOnce(uiText('The coastline mask could not be read.'));
              return false;
            }
            return traceImage(image, image.naturalWidth || image.width, image.naturalHeight || image.height);
          }, { control: button, working: 'Tracing…', notice: false });
        } finally {
          if (request === revision) { state.tracing = false; syncControls(); }
        }
      }

      function traceImage(image, sourceWidth, sourceHeight) {
        const scratch = createCanvas(), ctx = scratch?.getContext?.('2d');
        if (!ctx) return false;
        const scale = Math.min(1, MAX_TRACE_EDGE / Math.max(sourceWidth, sourceHeight));
        const mw = Math.max(1, Math.round(sourceWidth * scale)), mh = Math.max(1, Math.round(sourceHeight * scale));
        scratch.width = mw; scratch.height = mh; ctx.imageSmoothingEnabled = false;
        ctx.drawImage(image, 0, 0, mw, mh);
        const pixels = ctx.getImageData(0, 0, mw, mh).data, mask = new Uint8Array(mw * mh);
        for (let i = 0; i < mask.length; i++) mask[i] = pixels[i * 4] >= 128 ? 1 : 0;
        const sx = state.sourceWidth / mw, sy = state.sourceHeight / mh;
        const polygons = traceMask(mask, mw, mh, {
          tolerance: Number(node('import-viewer-detail')?.value || 0.75),
          minArea: Number(node('import-viewer-min-area')?.value || 1),
          onSummary: summary => { state.traceSummary = summary; },
        }).map(polygon => ({ kind: polygon.kind,
          points: polygon.points.map(point => editablePoint([point[0] * sx, point[1] * sy])) }));
        if (state.traceSummary?.limited) {
          setStatusOnce(uiText('Too many outlines or points to edit safely. Increase smoothing or the minimum island size and trace again. Your existing outlines are kept.')); return false;
        }
        if (!polygons.length) { setStatusOnce(uiText('No coastline remains at this detail. Lower the minimum island size.')); return false; }
        rememberPolygons(); state.polygons = polygons; state.active = null; state.selected = -1; state.tool = 'edit';
        const counts = polygonCounts(polygons);
        state.landMask = scratch.toDataURL?.('image/png') || state.landMask;
        requestDraw();
        setStatusOnce(uiText('Auto-traced {land} land and {water} water outlines at {width} × {height}; {removed} small ones removed.', {
          land: counts.land, water: counts.water, width: mw, height: mh, removed: state.traceSummary.removed }));
        return true;
      }

      /* A message that stays until the next action replaces it. */
      function setStatusOnce(message) {
        const status = node('import-viewer-status');
        if (status) status.textContent = message;
        state.statusOverride = message;
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }

      function deleteSelected() {
        if (!state.polygons[state.selected]) return false;
        rememberPolygons();
        state.polygons = state.polygons.filter((_polygon, index) => index !== state.selected);
        state.selected = -1;
        requestDraw();
        return true;
      }

      /* A freehand stroke that comes back to its own first point closes the
         outline, once it has been somewhere first. */
      function endsMeet() {
        const points = state.active?.points;
        if (!points || points.length < 3) return false;
        if (!nearFirstPoint(points[points.length - 1])) return false;
        const [fx, fy] = imageToScreen(state.view, points[0][0], points[0][1]);
        return points.some((point) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          return Math.hypot(x - fx, y - fy) >= MIN_OUTLINE_SPAN_PX;
        });
      }

      function addPoint(point) {
        if (!state.active) return;
        state.active.points.push(point);
      }

      function closeActive() {
        if (!state.active) return false;
        if (state.active.points.length >= 3) {
          if (node('import-viewer-magnetic')?.checked && state.edges) {
            const path = magneticPath(state.edges, state.active.points.at(-1), state.active.points[0], state.sourceWidth, state.sourceHeight);
            state.active.points.push(...path.slice(1, -1));
          }
          rememberPolygons();
          state.polygons = [...state.polygons, state.active];
        }
        state.active = null;
        state.hover = null;
        requestDraw();
        return true;
      }

      function cancelActive() {
        state.active = null;
        state.hover = null;
        requestDraw();
      }

      const TOOL_IDS = Object.freeze(['pan', 'edit', 'land', 'water']);
      const TOOL_KEYS = Object.freeze({ p: 'pan', e: 'edit', l: 'land', w: 'water' });

      function setTool(tool) {
        if (!TOOL_IDS.includes(tool)) return false;
        coast?.stopMarking();
        // Pan pauses the outline being traced; the coast continues from the
        // same point once Land (or Water) is chosen again. Only a change of
        // kind, land to water or back, closes it: an outline is one kind
        // from its first point. Pan used to close it too, so moving the map
        // to reach a hidden stretch of coast ended the outline with a
        // straight edge back to its start.
        if (state.active && tool !== 'pan' && tool !== state.active.kind) closeActive();
        state.tool = tool;
        state.statusOverride = '';
        const stage = node('import-viewer-stage');
        if (stage?.style) stage.style.cursor = tool === 'pan' ? 'grab' : tool === 'edit' ? 'default' : 'crosshair';
        requestDraw();
        return true;
      }

      function undo() {
        state.statusOverride = '';
        if (state.active) {
          state.active.points.pop();
          if (!state.active.points.length) state.active = null;
        } else if (state.history.length) {
          state.future.push({ polygons: state.polygons.slice() });
          state.polygons = state.history.pop().polygons;
          state.selected = -1;
        }
        requestDraw();
      }

      function redo() {
        if (state.active || !state.future.length) return false;
        state.history.push({ polygons: state.polygons.slice() });
        state.polygons = state.future.pop().polygons;
        state.selected = -1;
        requestDraw();
        return true;
      }

      function clearTrace() {
        if (state.polygons.length) rememberPolygons();
        state.polygons = [];
        state.active = null;
        state.selected = -1;
        requestDraw();
      }

      function nearFirstPoint(point) {
        const first = state.active?.points?.[0];
        if (!first || state.active.points.length < 3) return false;
        const [ax, ay] = imageToScreen(state.view, first[0], first[1]);
        const [bx, by] = imageToScreen(state.view, point[0], point[1]);
        return Math.hypot(ax - bx, ay - by) <= CLOSE_RADIUS_PX;
      }

      function maskDataUrl(mask, width, height) {
        const canvas = createCanvas();
        if (!canvas) return '';
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        const image = ctx.createImageData(width, height);
        for (let i = 0; i < mask.length; i += 1) {
          const value = mask[i];
          image.data[i * 4] = value;
          image.data[i * 4 + 1] = value;
          image.data[i * 4 + 2] = value;
          image.data[i * 4 + 3] = 255;
        }
        ctx.putImageData(image, 0, 0);
        return canvas.toDataURL('image/png');
      }

      function traceResult() {
        const size = maskSize(state.sourceWidth, state.sourceHeight);
        const mask = rasterizeLandMask(
          state.polygons, size.width, size.height, size.scale);
        return {
          polygons: state.polygons.map(polygon => ({
            kind: polygon.kind,
            points: polygon.points.map(point => [
              Math.round(point[0] * 100) / 100, Math.round(point[1] * 100) / 100]),
          })),
          width: size.width,
          height: size.height,
          source_width: state.sourceWidth,
          source_height: state.sourceHeight,
          counts: polygonCounts(state.polygons),
          ...maskSummary(mask),
          data_url: maskDataUrl(mask, size.width, size.height),
        };
      }

      /* ---- swapping regions -------------------------------------------------- */

      function readPixels(image) {
        const width = image?.naturalWidth || image?.width || 0;
        const height = image?.naturalHeight || image?.height || 0;
        const canvas = createCanvas();
        const ctx = canvas?.getContext?.('2d', { willReadFrequently: true });
        if (!width || !height || !ctx) return null;
        canvas.width = width;
        canvas.height = height;
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(image, 0, 0);
        return { width, height, data: ctx.getImageData(0, 0, width, height).data };
      }

      async function loadRegions(options) {
        state.regionFix = null; state.regionSize = null; state.regionOverlay = null;
        state.fixing = false;
        if (state.mode !== 'inspect' || !options.regionsDataUrl || !options.readingMaskDataUrl) return;
        const [regionsImage, maskImage] = await Promise.all([
          loadImage(options.regionsDataUrl), loadImage(options.readingMaskDataUrl)]);
        const regions = readPixels(regionsImage);
        const mask = readPixels(maskImage);
        if (!regions || !mask || regions.width !== mask.width || regions.height !== mask.height) return;
        const count = regions.width * regions.height;
        const land = new Uint8Array(count);
        for (let i = 0; i < count; i += 1) land[i] = mask.data[i * 4] >= 128 ? 1 : 0;
        state.regionFix = createRegionFix(regionIdsFromPixels(regions.data, count), land);
        state.regionSize = { width: regions.width, height: regions.height };
        state.fixing = Boolean(options.startSwapping);
        paintRegions();
      }

      /* Land green, sea a light blue wash, outside the sheet grey. */
      function paintRegions() {
        const fix = state.regionFix;
        if (!fix) return;
        const { width, height } = state.regionSize;
        const canvas = state.regionOverlay || createCanvas();
        const ctx = canvas?.getContext?.('2d');
        if (!ctx) return;
        canvas.width = width;
        canvas.height = height;
        const image = ctx.createImageData(width, height);
        const data = image.data;
        for (let i = 0; i < fix.mask.length; i += 1) {
          const o = i * 4;
          if (!fix.ids[i]) { data[o] = 96; data[o + 1] = 100; data[o + 2] = 108; data[o + 3] = 170; }
          else if (fix.mask[i]) { data[o] = 74; data[o + 1] = 222; data[o + 2] = 128; data[o + 3] = 120; }
          else { data[o] = 48; data[o + 1] = 118; data[o + 2] = 214; data[o + 3] = 60; }
        }
        ctx.putImageData(image, 0, 0);
        state.regionOverlay = canvas;
      }

      function setSwapping(on) {
        if (!state.regionFix) return false;
        state.fixing = Boolean(on);
        state.statusOverride = '';
        // The regions are judged against the picture, so it has to be seen.
        if (state.fixing && state.opacity < 0.6) state.opacity = 1;
        const stage = node('import-viewer-stage');
        if (stage?.style) stage.style.cursor = state.fixing ? 'pointer' : 'grab';
        requestDraw();
        return true;
      }

      /* Swap the region under an image point; returns what it became. */
      function swapRegionAt(point) {
        const fix = state.regionFix;
        if (!fix || !state.sourceWidth || !state.sourceHeight) return null;
        const { width, height } = state.regionSize;
        const x = Math.floor(point[0] / state.sourceWidth * width);
        const y = Math.floor(point[1] / state.sourceHeight * height);
        if (x < 0 || y < 0 || x >= width || y >= height) return null;
        const swapped = fix.toggleAt(y * width + x);
        if (!swapped) {
          setStatusOnce(uiText('That is outside the sheet: it is neither land nor sea.'));
          return null;
        }
        paintRegions();
        requestDraw();
        setStatusOnce(swapped.land
          ? uiText('Region swapped to land · {count} swapped. Undo swap reverses it; Use this coastline keeps the swaps.', { count: fix.swapped })
          : uiText('Region swapped to sea · {count} swapped. Undo swap reverses it; Use this coastline keeps the swaps.', { count: fix.swapped }));
        return swapped;
      }

      function undoSwap() {
        const undone = state.regionFix?.undo();
        if (!undone) return null;
        paintRegions();
        requestDraw();
        setStatusOnce(undone.land ? uiText('Swap undone: that region is land again.')
          : uiText('Swap undone: that region is sea again.'));
        return undone;
      }

      /* The reading with its swaps, in the shape a trace is applied in, so the
         workshop takes it exactly as it takes a hand-traced coastline. */
      function regionResult() {
        const fix = state.regionFix;
        if (!fix) return null;
        const { width, height } = state.regionSize;
        const values = new Uint8Array(fix.mask.length);
        for (let i = 0; i < values.length; i += 1) values[i] = fix.mask[i] ? 255 : 0;
        let summary = null;
        const sx = state.sourceWidth / width;
        const sy = state.sourceHeight / height;
        const polygons = traceMask(fix.mask, width, height, {
          tolerance: 0.75, minArea: 1, onSummary: (value) => { summary = value; },
        }).map(polygon => ({ kind: polygon.kind,
          points: polygon.points.map(point => [Math.round(point[0] * sx * 100) / 100,
            Math.round(point[1] * sy * 100) / 100]) }));
        return {
          // Too many outlines to edit by hand still makes a coastline.
          polygons: summary?.limited ? [] : polygons,
          width, height,
          source_width: state.sourceWidth, source_height: state.sourceHeight,
          counts: polygonCounts(polygons),
          swapped: fix.swapped,
          source: 'regions',
          ...maskSummary(fix.mask),
          data_url: maskDataUrl(values, width, height),
        };
      }

      async function applyRegions() {
        if (state.mode !== 'inspect' || !state.regionFix?.steps) return false;
        if (pendingApply?.revision === revision) return false;
        const token = { revision, fix: state.regionFix, steps: state.regionFix.steps,
          mask: state.regionFix.mask.slice() };
        const isCurrent = () => token.revision === revision && state.regionFix === token.fix
          && state.regionFix.steps === token.steps
          && token.mask.every((value, index) => state.regionFix.mask[index] === value);
        const result = regionResult();
        if (!result?.counts.land) {
          setStatusOnce(uiText('Every region is sea now: swap at least one region back to land.'));
          return false;
        }
        const callback = state.onTrace;
        pendingApply = token;
        try {
          if (typeof callback === 'function' && await callback(result, { isCurrent }) === false) return false;
          if (!isCurrent()) return false;
        } catch (error) { if (isCurrent()) setStatusOnce(error.message || uiText('Could not apply coastline.')); return false; }
        finally { if (pendingApply === token) pendingApply = null; }
        setStatusOnce(result.swapped === 1
          ? uiText('Coastline applied with 1 region swapped. Close this window to continue.')
          : uiText('Coastline applied with {count} regions swapped. Close this window to continue.', { count: result.swapped }));
        return true;
      }

      async function applyTrace() {
        if (state.mode !== 'trace' || !polygonCounts(state.polygons).land) return false;
        if (pendingApply?.revision === revision) return false;
        const token = { revision, polygons: JSON.stringify(state.polygons) };
        const isCurrent = () => token.revision === revision
          && JSON.stringify(state.polygons) === token.polygons;
        const result = traceResult();
        const callback = state.onTrace;
        pendingApply = token;
        try {
          if (typeof callback === 'function' && await callback(result, { isCurrent }) === false) return false;
          if (!isCurrent()) return false;
        } catch (error) { if (isCurrent()) setStatusOnce(error.message || uiText('Could not apply coastline.')); return false; }
        finally { if (pendingApply === token) pendingApply = null; }
        state.appliedText = token.polygons;
        setStatusOnce(uiText('Coastline applied.'));
        return true;
      }

      /* The detection preview, painted corrections included, as something
         the window can finish with. Painting changes only that preview, so
         without this an author who corrected it by hand had no way out but
         a button the painting tools fold away. */
      function detectionOffer() {
        const reading = coast?.state;
        return reading?.result && !reading.pending ? { corrected: Boolean(reading.hasEdits) } : null;
      }

      function finish() {
        if (state.mode !== 'trace') return false;
        if (polygonCounts(state.polygons).land) return applyTrace();
        // Outlines the corrected preview traces to; then used like any trace.
        if (!detectionOffer() || !coast.apply()) return false;
        return applyTrace();
      }

      /* What closing would leave unused: outlines that differ from the ones
         last applied, an outline still open, or corrections never traced. */
      function pendingWork() {
        if (state.mode !== 'trace') return null;
        const counts = polygonCounts(state.polygons);
        const corrected = Boolean(coast?.state.hasEdits);
        const outlines = counts.land + counts.water > 0
          && JSON.stringify(state.polygons) !== state.appliedText;
        if (!outlines && !state.active && !(corrected && !counts.land)) return null;
        return { land: counts.land, water: counts.water, open: Boolean(state.active),
          corrected: corrected && !counts.land };
      }

      /* ---- pointer handling ------------------------------------------------ */

      function pointerPosition(event) {
        const stage = node('import-viewer-stage');
        const rect = stage?.getBoundingClientRect?.() || { left: 0, top: 0 };
        return [event.clientX - rect.left, event.clientY - rect.top];
      }

      function panning(event) {
        return state.tool === 'pan' || event.button === 1 || event.button === 2
          || state.spaceHeld;
      }

      function onPointerDown(event) {
        if (!state.open) return;
        if (event.target?.closest?.('#import-coast-panel, #import-names-panel')) return;
        state.statusOverride = '';
        const [sx, sy] = pointerPosition(event);
        if (panning(event)) {
          state.drag = { kind: 'pan', startX: sx, startY: sy, moved: false,
            originX: state.view.x, originY: state.view.y,
            // A plain left click in Pan picks the outline under it, or in
            // the names review the name under it.
            select: ((state.mode === 'trace' || state.mode === 'labels')
              || (state.mode === 'inspect' && state.fixing))
              && state.tool === 'pan' && event.button === 0
              && !state.spaceHeld && !state.active,
            additive: Boolean(event.shiftKey || event.metaKey || event.ctrlKey) };
          event.preventDefault?.();
          return;
        }
        if (state.mode !== 'trace' || event.button !== 0) return;
        const point = screenToImage(state.view, sx, sy);
        if (coast?.sample(point[0] / state.sourceWidth * state.detectionSize.width,
          point[1] / state.sourceHeight * state.detectionSize.height)) {
          if (Number.isInteger(event.pointerId)) node('import-viewer-stage')?.setPointerCapture?.(event.pointerId);
          event.preventDefault?.(); return;
        }
        if (state.tool === 'edit') {
          const selected = state.polygons[state.selected];
          if (selected) {
            const vertex = vertexAt(selected, sx, sy);
            if (vertex >= 0) {
              state.drag = { kind: 'vertex', index: state.selected, vertex, moved: false };
              event.preventDefault?.();
              return;
            }
            const segment = midpointAt(selected, sx, sy);
            if (segment >= 0) {
              rememberPolygons();
              const points = selected.points.slice();
              points.splice(segment + 1, 0, editablePoint(point));
              state.polygons = state.polygons.map((row, index) => index === state.selected
                ? { ...row, points } : row);
              state.drag = { kind: 'vertex', index: state.selected, vertex: segment + 1, moved: true };
              event.preventDefault?.();
              requestDraw();
              return;
            }
          }
          const hit = polygonAt(point);
          if (hit >= 0) {
            selectPolygon(hit);
            state.drag = { kind: 'move', index: hit, startX: sx, startY: sy, moved: false,
              origin: state.polygons[hit].points.map(row => [row[0], row[1]]) };
          } else {
            selectPolygon(-1);
            state.drag = { kind: 'pan', startX: sx, startY: sy, moved: false,
              originX: state.view.x, originY: state.view.y, select: false };
          }
          event.preventDefault?.();
          return;
        }
        if (state.active && nearFirstPoint(point)) {
          closeActive();
          return;
        }
        if (!state.active) beginPolygon(state.tool, point);
        else if (node('import-viewer-magnetic')?.checked && state.edges) {
          const path = magneticPath(state.edges, state.active.points.at(-1), point, state.sourceWidth, state.sourceHeight);
          path.slice(1).forEach(p => addPoint(p));
        } else addPoint(point);
        state.drag = { kind: 'draw', startX: sx, startY: sy, lastX: sx, lastY: sy, moved: false };
        event.preventDefault?.();
        requestDraw();
      }

      function onPointerMove(event) {
        const [sx, sy] = pointerPosition(event);
        const p = screenToImage(state.view, sx, sy);
        if (coast?.move(p[0] / state.sourceWidth * state.detectionSize.width,
          p[1] / state.sourceHeight * state.detectionSize.height)) return;
        if (!state.drag) {
          if (state.active && state.tool !== 'pan') {
            // Track the pointer so the first point lights up when it can
            // close the outline; only redraw when that changes.
            const was = state.hover ? nearFirstPoint(state.hover) : false;
            state.hover = screenToImage(state.view, sx, sy);
            if (nearFirstPoint(state.hover) !== was) requestDraw();
          }
          return;
        }
        if (state.drag.kind === 'vertex') {
          const polygon = state.polygons[state.drag.index];
          if (!polygon) return;
          if (!state.drag.moved) { rememberPolygons(); state.drag.moved = true; }
          const points = polygon.points.slice();
          points[state.drag.vertex] = editablePoint(screenToImage(state.view, sx, sy));
          state.polygons = state.polygons.map((row, index) => index === state.drag.index
            ? { ...row, points } : row);
          requestDraw();
          return;
        }
        if (state.drag.kind === 'move') {
          if (!state.drag.moved && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < FREEHAND_STEP_PX) return;
          if (!state.drag.moved) { rememberPolygons(); state.drag.moved = true; }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          const points = state.drag.origin.map(point => editablePoint([point[0] + dx, point[1] + dy]));
          state.polygons = state.polygons.map((row, index) => index === state.drag.index
            ? { ...row, points } : row);
          requestDraw();
          return;
        }
        if (state.drag.kind === 'pan') {
          if (Math.hypot(sx - state.drag.startX, sy - state.drag.startY) >= FREEHAND_STEP_PX) {
            state.drag.moved = true;
          }
          state.view = { ...state.view,
            x: state.drag.originX + (sx - state.drag.startX),
            y: state.drag.originY + (sy - state.drag.startY) };
          requestDraw();
          return;
        }
        if (Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) < FREEHAND_STEP_PX) return;
        state.drag.moved = true;
        state.drag.lastX = sx;
        state.drag.lastY = sy;
        addPoint(screenToImage(state.view, sx, sy));
        requestDraw();
      }

      function onPointerUp() {
        coast?.endStroke();
        const drag = state.drag;
        state.drag = null;
        if (drag?.kind === 'pan' && drag.select && !drag.moved && state.mode === 'labels') {
          const [ix, iy] = screenToImage(state.view, drag.startX, drag.startY);
          const fx = ix / state.sourceWidth;
          const fy = iy / state.sourceHeight;
          if (state.addingName) {
            if (fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1) addName(fx, fy);
            return;
          }
          selectLabel(labelAt(state.labels, fx, fy), drag.additive);
          return;
        }
        if (drag?.kind === 'pan' && drag.select && !drag.moved && state.mode === 'inspect') {
          swapRegionAt(screenToImage(state.view, drag.startX, drag.startY));
          return;
        }
        if (drag?.kind === 'pan' && drag.select && !drag.moved) {
          selectPolygon(polygonAt(screenToImage(state.view, drag.startX, drag.startY)));
          return;
        }
        if (drag?.kind === 'draw' && drag.moved && endsMeet()) {
          closeActive();
          return;
        }
        requestDraw();
      }

      function onWheel(event) {
        if (event.target?.closest?.('#import-coast-panel, #import-names-panel')) return;
        if (!state.open) return;
        event.preventDefault?.();
        const [sx, sy] = pointerPosition(event);
        setZoom(event.deltaY < 0 ? 1.18 : 1 / 1.18, sx, sy);
      }

      function onDoubleClick(event) {
        if (event.target?.closest?.('#import-coast-panel, #import-names-panel')) return;
        if (!state.open) return;
        event.preventDefault?.();
        if (state.mode === 'trace' && state.tool === 'edit') {
          const selected = state.polygons[state.selected];
          const [sx, sy] = pointerPosition(event);
          const vertex = selected ? vertexAt(selected, sx, sy) : -1;
          if (vertex >= 0) removeVertex(state.selected, vertex);
          return;
        }
        if (state.mode === 'trace' && state.active) {
          // A double-click lands two identical points; drop the extra one.
          if (state.active.points.length > 3) state.active.points.pop();
          closeActive();
          return;
        }
        fit();
      }

      function onKeyDown(event) {
        if (!state.open) return;
        // The app's confirm dialog sits over the viewer; its keys are its own.
        const modal = doc.getElementById?.('text-input-modal');
        if (modal?.getAttribute?.('aria-hidden') === 'false' || event.defaultPrevented) return;
        const library = node('tracing-drafts-modal');
        if (library?.classList.contains('modal') && !library.classList.contains('hidden')) return;
        const editing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target?.tagName || '');
        if (event.key === 'Escape') {
          // Esc first stops placing a missed name, before it closes anything.
          if (state.addingName) setAddingName(false);
          else if (state.active) cancelActive();
          else if (state.polygons[state.selected]) selectPolygon(-1);
          else close();
          event.preventDefault?.();
        } else if (editing) {
          return;
        } else if (event.key === 'Enter' && state.active) {
          closeActive();
          event.preventDefault?.();
        } else if ((event.key === 'z' || event.key === 'Z') && (event.metaKey || event.ctrlKey)) {
          if (state.mode === 'inspect' && state.regionFix) undoSwap();
          else if (event.shiftKey) redo(); else undo();
          event.preventDefault?.();
        } else if ((event.key === 'y' || event.key === 'Y') && (event.metaKey || event.ctrlKey)) {
          redo();
          event.preventDefault?.();
        } else if (state.mode === 'labels' && !event.metaKey && !event.ctrlKey && !event.altKey
            && event.key.toLowerCase?.() === 'n') {
          // N places a name the reader missed with the next click.
          setAddingName(!state.addingName);
          event.preventDefault?.();
        } else if (state.mode === 'labels' && state.labelSelection.length
            && !event.metaKey && !event.ctrlKey && !event.altKey
            && ['a', 'r', 'm', 's'].includes(event.key.toLowerCase?.())) {
          // A accepts the chosen names, R rejects them, M joins them, S splits one.
          const key = event.key.toLowerCase();
          if (key === 'm') mergeSelected();
          else if (key === 's') splitSelected();
          else setLabelStatus(state.labelSelection, key === 'a' ? 'accepted' : 'rejected');
          event.preventDefault?.();
        } else if ((event.key === 'Delete' || event.key === 'Backspace') && !state.active
            && state.polygons[state.selected]) {
          deleteSelected();
          event.preventDefault?.();
        } else if (state.mode === 'trace' && !event.metaKey && !event.ctrlKey && !event.altKey
            && TOOL_KEYS[event.key.toLowerCase?.()]) {
          setTool(TOOL_KEYS[event.key.toLowerCase()]);
        } else if (event.key === ' ') {
          state.spaceHeld = true;
        } else if (event.key === '+' || event.key === '=') {
          setZoom(1.25);
        } else if (event.key === '-') {
          setZoom(1 / 1.25);
        } else if (event.key === '0') {
          fit();
        }
      }

      function onKeyUp(event) {
        if (event.key === ' ') state.spaceHeld = false;
      }

      /* ---- lifecycle -------------------------------------------------------- */

      async function open(options = {}) {
        const modal = node('import-viewer');
        if (!modal) return false;
        init();
        if (state.open && state.mode === 'trace' && draftStore && !await draftStore.flush()) return false;
        // Closing the preview pauses even an unfinished outline. Reopening
        // the same source continues that session rather than starting over.
        const continuing = draftStore && options.mode === 'trace'
          && (state.mode === 'trace'
            ? state.sourceKey === options.sourceDataUrl
            : state.resumable?.source === options.sourceDataUrl);
        const carried = state.mode === 'trace'
          ? draft(true) : state.resumable?.draft;
        const restored = options.draft || (continuing && carried
          ? { ...carried, ...draftStore.identity() } : null);
        const opening = ++revision;
        const uploadId = String(options.sourceUploadId || options.draft?.source_upload_id || '');
        // The upload's tiles stand in for the picture only when that picture
        // is the upload itself: a framed crop read from it must not be
        // replaced by the whole uncropped upload.
        const named = String(options.sourceDataUrl || '');
        const tiled = uploadId
          && (!named || named.startsWith(`/api/uploads/${encodeURIComponent(uploadId)}/`))
          ? await loadTiledSource(uploadId) : null;
        const [source, preview] = await Promise.all([
          tiled ? tiled.working : loadImage(options.sourceDataUrl), loadImage(options.previewDataUrl)]);
        if (opening !== revision || !(source?.naturalWidth || source?.width)) return false;
        state.tracing = false;
        coast?.setReference(null);
        state.mode = ['trace', 'labels'].includes(options.mode) ? options.mode : 'inspect';
        state.tool = state.mode === 'trace' ? 'land' : 'pan';
        state.labels = state.mode === 'labels' && Array.isArray(options.labels)
          ? options.labels.map(label => ({ ...label, status: label.status || 'pending' })) : [];
        state.labelSelection = [];
        state.addingName = false;
        state.nameCaret = null;
        state.onLabels = state.mode === 'labels' ? (options.onLabels || null) : null;
        state.onTrace = options.onTrace || null;
        state.onClose = options.onClose || null;
        state.landMask = typeof options.landMaskDataUrl === 'string' ? options.landMaskDataUrl : '';
        state.gaps = Boolean(options.gaps || restored?.gaps);
        state.statusOverride = '';
        state.name = options.name || '';
        /* Which of the two thumbnails was clicked. Both open this one
           window, so it opens on the layer the author was looking at: the
           upload, or the coastline read from it. The opacity slider blends
           between them either way, which is the comparison this window is
           for -- it just no longer starts on the wrong side of it. */
        const onPreview = options.emphasis === 'preview';
        state.guideLegend = options.guideLegend || '';
        const link = node('import-guide-compare');
        if (link) link.hidden = !state.guideLegend;
        const coastLabel = node('import-coast-compare');
        if (coastLabel) coastLabel.hidden = Boolean(state.guideLegend);
        state.opacity = state.mode === 'trace' ? 0.55 : (onPreview ? 0.18 : 1);
        state.previewAlpha = onPreview || state.guideLegend ? 1 : 0.6;
        state.showPreview = state.mode === 'inspect' && !state.guideLegend;
        state.polygons = Array.isArray(options.polygons)
          ? options.polygons.map(polygon => ({
            kind: polygon.kind === 'water' ? 'water' : 'land',
            points: (polygon.points || []).map(point => [Number(point[0]), Number(point[1])]),
          })).filter(polygon => polygon.points.length >= 3)
          : [];
        // The outlines the import already uses, so closing can tell new work
        // from work that was applied. A resumed session keeps its own.
        if (options.draft) state.appliedText = '';
        else if (!(continuing && carried)) state.appliedText = JSON.stringify(state.polygons);
        state.history = [];
        state.future = [];
        state.active = null;
        state.selected = -1;
        state.hover = null;
        state.drag = null;
        const stage = node('import-viewer-stage');
        if (stage?.style) stage.style.cursor = state.tool === 'pan' ? 'grab' : 'crosshair';
        state.source = source;
        // A draft names the upload only when the picture traced over is that
        // upload (its tiles or its own file). A vector file, a grid or a
        // framed crop shows a picture read from it, which the draft embeds:
        // naming the upload made every save fail its size check.
        state.sourceUploadId = uploadId && (tiled
          || String(options.sourceDataUrl || '').startsWith(`/api/uploads/${encodeURIComponent(uploadId)}/`))
          ? uploadId : '';
        state.preview = preview;
        state.sourceWidth = source?.naturalWidth || source?.width || 0;
        state.sourceHeight = source?.naturalHeight || source?.height || 0;
        // A tiled upload is measured in its own pixels, not its working image's.
        state.tiles = tiled;
        state.sourceKey = options.sourceDataUrl || '';
        if (tiled) {
          state.sourceWidth = tiled.record.width;
          state.sourceHeight = tiled.record.height;
        }
        if (!state.sourceWidth || !state.sourceHeight) return false;
        state.edges = state.mode === 'trace' ? imageEdges(source, createCanvas) : null;
        state.readingLabel = state.mode === 'inspect' ? String(options.readingLabel || '') : '';
        await loadRegions(options);
        if (opening !== revision) return false;
        if (coast && state.mode === 'trace') {
          const ratio = Math.min(1, 2048 / Math.max(state.sourceWidth, state.sourceHeight));
          // Detection reads a working copy at most 2048 pixels on a side,
          // drawn here from the picture already on screen, whether that
          // picture arrived as an upload or inside a draft. The server's
          // own resampling of the full upload would read other pixels than
          // the ones the author's painted corrections were made against.
          const working = createCanvas();
          working.width = Math.max(8, Math.round(state.sourceWidth * ratio));
          working.height = Math.max(8, Math.round(state.sourceHeight * ratio));
          working.getContext('2d').drawImage(source, 0, 0, working.width, working.height);
          state.detectionSize = { width: working.width, height: working.height };
          // A resumed trace brings back its reading settings, marks and
          // painted corrections before the first detection runs.
          await coast.setReference(working.toDataURL('image/png'),
            restored?.detection || null);
          if (opening !== revision) return false;
        }
        const title = node('import-viewer-title');
        if (title) {
          title.textContent = state.mode === 'trace'
            ? uiText('Trace the coastline · {name}', { name: state.name })
            : state.mode === 'labels' ? uiText('Review the names · {name}', { name: state.name })
              : uiText('Inspect the reading · {name}', { name: state.name });
        }
        const help = node('import-viewer-help');
        if (help) {
          // One fact each mode cannot show, and nothing for inspecting.
          help.innerHTML = escapeHtml(state.guideLegend || (state.mode === 'trace'
            ? uiText('Water outlines cut lakes out of land; everything outside is ocean.')
            : state.mode === 'labels'
              ? uiText('Accepted settlements become towns at their dots.')
              : ''));
        }
        modal.classList.remove('hidden');
        state.open = true;
        if (restored && state.mode === 'trace') {
          state.landMask = restored.land_mask_data_url;
          state.polygons = restored.polygons;
          state.active = restored.active;
          state.history = restored.history || [];
          state.future = restored.future || [];
          state.tool = restored.tool;
          state.opacity = restored.opacity;
          state.view = { ...restored.view };
          if (node('import-viewer-magnetic')) node('import-viewer-magnetic').checked = restored.magnetic;
          if (node('import-viewer-detail')) node('import-viewer-detail').value = String(restored.smoothing);
          if (node('import-viewer-min-area')) node('import-viewer-min-area').value = String(restored.min_area);
        }
        node('tracing-draft-controls')?.classList.toggle('hidden', state.mode !== 'trace');
        if (state.mode === 'trace') draftStore?.start(restored || {});
        if (state.mode === 'labels') renderNames();
        syncControls();
        if (restored) requestDraw(); else fit();
        return true;
      }

      /* Closing tries to keep the trace as a draft first, but a draft is a
         convenience: when it cannot be kept the window still closes. It used
         to stay open on a failed save with no word as to why, so an author
         whose local service had stopped answering could neither close the
         trace nor go on to build the map they had just traced. */
      const CLOSE_SAVE_WAIT_MS = 10000;
      let closing = null;
      function close() {
        if (closing) return closing;
        if (!(draftStore && state.open && state.mode === 'trace')) return finishClose();
        let timer = null;
        const waited = new Promise(resolve => { timer = setTimeout(() => resolve(false), CLOSE_SAVE_WAIT_MS); });
        closing = Promise.race([draftStore.flush(), waited])
          .then(saved => (saved ? finishClose() : closeUnsaved()), () => closeUnsaved())
          .finally(() => { clearTimeout(timer); closing = null; });
        return closing;
      }

      /* The trace could not be kept on this device: say why, offer the
         draft file, and close either way unless the author stays. */
      async function closeUnsaved() {
        if (!state.open || state.mode !== 'trace') return finishClose();
        const ask = context.requestConfirmation;
        if (typeof ask !== 'function') return finishClose();
        const reason = draftStore?.problem?.() || '';
        const choice = await ask({
          eyebrow: 'Trace the coastline',
          title: 'This trace is not saved as a draft',
          description: reason
            ? uiText('CartoVox could not keep it on this device: {reason}. A coastline you used stays in your import either way. To come back to this trace later, save a draft file and open it from Resume tracing › Load draft file.', { reason })
            : uiText('CartoVox could not keep it on this device. A coastline you used stays in your import either way. To come back to this trace later, save a draft file and open it from Resume tracing › Load draft file.'),
          confirmLabel: 'Save draft file and close',
          alternativeLabel: 'Close without a draft',
          actionHelp: {
            confirm: uiText('Download this trace with its picture as a .cartovox-trace.json file, then close the window.'),
            cancel: uiText('Stay in the trace window.'),
          },
        });
        if (choice === 'alternative') return finishClose();
        if (choice === true) return draftStore?.download?.() === false ? false : finishClose();
        return false;
      }

      function finishClose() {
        // Read before the coastline panel lets go of its reference, which
        // clears the painted corrections the draft carries.
        const carried = state.mode === 'trace' ? draft(true) : null;
        const pending = pendingWork();
        const onClose = state.onClose;
        state.onClose = null;
        revision++; coast?.setReference(null);
        const modal = node('import-viewer');
        modal?.classList.add('hidden');
        state.open = false;
        state.drag = null;
        state.tiles = null;
        if (!draftStore) state.active = null;
        state.selected = -1;
        state.hover = null;
        state.onTrace = null;
        state.onLabels = null;
        state.labelSelection = [];
        state.addingName = false;
        const namesPanel = node('import-names-panel');
        if (namesPanel) namesPanel.hidden = true;
        /* Two things have to be true at once here, and holding only one of
           them costs the author their outline.

           A closed window has no trace *in progress*: `draft()` reads
           `state.mode`, and leaving it on 'trace' meant a closed viewer went
           on answering with a live draft, so the draft store believed there
           was always something to save and `settle()` went on asking.

           But reopening the same image has to continue that outline rather
           than start a blank one, and `open()` used this same flag to decide
           that -- so releasing the mode here quietly stopped every resume.
           Keep what was traced beside the flag instead of inside it. */
        if (state.mode === 'trace') {
          state.resumable = carried
            ? { source: state.sourceKey || '', draft: carried } : null;
        }
        state.mode = 'inspect';
        if (typeof onClose === 'function') onClose(pending);
        return true;
      }

      function draft(includeImages = true) {
        if (state.mode !== 'trace' || !state.sourceWidth) return null;
        const detection = coast?.snapshot?.() || null;
        let remaining = 1000000 - state.polygons.reduce((n, p) => n + p.points.length, 0)
          - (state.active?.points.length || 0);
        const history = rows => {
          const kept = [];
          for (const row of rows.slice(-20).reverse()) {
            const points = row.polygons.reduce((n, p) => n + p.points.length, 0);
            if (points > remaining) break;
            remaining -= points; kept.unshift(row);
          }
          return kept;
        };
        return {
          format: 'cartovox-tracing-draft', version: 1, name: state.name,
          source_width: state.sourceWidth, source_height: state.sourceHeight,
          ...(state.sourceUploadId
            ? { source_upload_id: state.sourceUploadId }
            : (includeImages ? { source_data_url: state.source.src } : {})),
          land_mask_data_url: state.landMask,
          polygons: state.polygons, active: state.active,
          history: history(state.history), future: history(state.future),
          view: state.view, tool: state.tool, opacity: state.opacity,
          magnetic: Boolean(node('import-viewer-magnetic')?.checked),
          smoothing: Number(node('import-viewer-detail')?.value) || .75,
          min_area: Number(node('import-viewer-min-area')?.value) || 1,
          // A combined picture's gaps are read as no part of the map again.
          ...(state.gaps ? { gaps: true } : {}),
          // Painting corrects only the detection preview; a draft without
          // it lost every correction the moment the window closed.
          ...(detection ? { detection } : {}),
        };
      }

      function init() {
        if (initialized) return true;
        const modal = node('import-viewer');
        const stage = node('import-viewer-stage');
        if (!modal || !stage) return false;
        initialized = true;
        listen(stage, 'pointerdown', onPointerDown);
        listen(stage, 'pointermove', onPointerMove);
        listen(stage, 'pointerup', onPointerUp);
        listen(stage, 'pointercancel', onPointerUp);
        listen(stage, 'pointerleave', onPointerUp);
        listen(stage, 'wheel', onWheel, { passive: false });
        listen(stage, 'dblclick', onDoubleClick);
        listen(stage, 'contextmenu', event => event.preventDefault?.());
        listen(doc, 'keydown', onKeyDown);
        listen(doc, 'keyup', onKeyUp);
        listen(node('import-viewer-close'), 'click', close);
        listen(node('import-viewer-zoom-in'), 'click', () => setZoom(1.25));
        listen(node('import-viewer-zoom-out'), 'click', () => setZoom(1 / 1.25));
        listen(node('import-viewer-zoom-fit'), 'click', fit);
        listen(node('import-viewer-undo'), 'click', undo);
        listen(node('import-viewer-clear'), 'click', () => {
          if (!state.polygons.length && !state.active) return;
          const counts = polygonCounts(state.polygons);
          confirmThen({
            eyebrow: 'Trace the coastline',
            title: 'Discard every outline?',
            description: counts.land + counts.water === 1
              ? (state.active
                ? uiText('{land} land and {water} water outline go, and the one being drawn. Undo brings them back.', counts)
                : uiText('{land} land and {water} water outline go. Undo brings them back.', counts))
              : (state.active
                ? uiText('{land} land and {water} water outlines go, and the one being drawn. Undo brings them back.', counts)
                : uiText('{land} land and {water} water outlines go. Undo brings them back.', counts)),
            confirmLabel: 'Clear outlines',
          }, clearTrace);
        });
        listen(node('import-viewer-apply'), 'click', finish);
        listen(node('import-viewer-fix-regions'), 'click', () => setSwapping(!state.fixing));
        listen(node('import-viewer-region-undo'), 'click', undoSwap);
        listen(node('import-viewer-region-apply'), 'click', applyRegions);
        TOOL_IDS.forEach((tool) => {
          listen(node(`import-viewer-tool-${tool}`), 'click', () => setTool(tool));
        });
        listen(node('import-viewer-auto-trace'), 'click', () => { autoTrace(); });
        listen(node('import-viewer-close-outline'), 'click', () => closeActive());
        listen(node('import-viewer-redo'), 'click', redo);
        listen(node('import-viewer-delete'), 'click', () => {
          const polygon = state.polygons[state.selected];
          if (!polygon) return;
          confirmThen({
            eyebrow: 'Trace the coastline',
            title: polygon.kind === 'water' ? uiText('Delete this water outline?') : uiText('Delete this land outline?'),
            description: uiText('{count} points go. Undo brings it back.', { count: polygon.points.length }),
            confirmLabel: 'Delete outline',
          }, deleteSelected);
        });
        listen(node('import-viewer-opacity'), 'input', (event) => {
          state.opacity = Math.min(1, Math.max(0.05, Number(event.target.value) || 1));
          requestDraw();
        });
        listen(node('import-viewer-show-preview'), 'change', (event) => {
          state.showPreview = !!event.target.checked;
          requestDraw();
        });
        ['import-viewer-magnetic', 'import-viewer-detail', 'import-viewer-min-area'].forEach(id => {
          listen(node(id), 'change', () => draftStore?.changed());
        });
        const names = node('import-names-list');
        listen(names, 'input', (event) => {
          const row = event.target?.closest?.('[data-name-id]');
          if (row && event.target.matches?.('[data-name-text]')) {
            // Typed straight into the reading; the list is not rebuilt, so
            // the caret stays where the author is typing.
            state.labels = state.labels.map(label => (label.id === row.dataset.nameId
              ? { ...label, text: event.target.value } : label));
            namesChanged();
          }
        });
        listen(names, 'change', (event) => {
          const row = event.target?.closest?.('[data-name-id]');
          if (row && event.target.matches?.('[data-name-kind]')) {
            setLabel(row.dataset.nameId, { kind: event.target.value });
          }
        });
        listen(names, 'click', (event) => {
          const row = event.target?.closest?.('[data-name-id]');
          if (!row) return;
          const button = event.target.closest?.('[data-name-status]');
          if (button) {
            setLabelStatus(row.dataset.nameId, button.dataset.nameStatus);
            return;
          }
          if (event.target.matches?.('input, select')) return;
          selectLabel(row.dataset.nameId, Boolean(event.shiftKey || event.metaKey || event.ctrlKey));
        });
        listen(names, 'focusin', (event) => {
          const row = event.target?.closest?.('[data-name-id]');
          if (row && !state.labelSelection.includes(row.dataset.nameId)) {
            state.labelSelection = [row.dataset.nameId];
            syncNames();
            requestDraw();
          }
        });
        listen(node('import-names-merge'), 'click', mergeSelected);
        listen(node('import-names-split'), 'click', splitSelected);
        listen(node('import-names-add'), 'click', () => setAddingName(!state.addingName));
        // Where the cursor stands in a name's text is where Split cuts it.
        const noteCaret = (event) => {
          const row = event.target?.closest?.('[data-name-id]');
          if (!row || !event.target.matches?.('[data-name-text]')) return;
          const at = Number(event.target.selectionStart);
          state.nameCaret = Number.isFinite(at) ? { id: row.dataset.nameId, at } : null;
          syncNames();
        };
        ['keyup', 'click', 'select'].forEach(type => listen(names, type, noteCaret));
        listen(node('import-names-accept-sure'), 'click', acceptSure);
        listen(win, 'resize', () => { if (state.open) requestDraw(); });
        return true;
      }

      function dispose() {
        revision++; coast?.dispose();
        removeListeners.splice(0).forEach(remove => remove());
        initialized = false;
        state.open = false;
      }

      return Object.freeze({
        open,
        close,
        init,
        dispose,
        applyTrace,
        traceResult,
        draft,
        setDraftStore: store => { draftStore = store; },
        undo,
        redo,
        clearTrace,
        closeActive,
        deleteSelected,
        selectPolygon,
        removeVertex,
        autoTrace,
        setTool,
        selectLabel,
        setLabel,
        setLabelStatus,
        acceptSure,
        mergeSelected,
        splitSelected,
        addName,
        setAddingName,
        acceptedNames: () => acceptedNames(state.labels),
        setSwapping,
        swapRegionAt,
        undoSwap,
        applyRegions,
        regionResult,
        get state() { return state; },
      });
    }

    return {
      create,
      fitView,
      zoomAt,
      screenToImage,
      imageToScreen,
      maskSize,
      rasterizeLandMask,
      traceMask,
      simplifyRing, edgeField, imageEdges, magneticPath,
      signedArea,
      maskSummary,
      polygonCounts,
      labelAt, mergeLabels, splitLabel, addedLabel, acceptedNames, nameCounts, NAME_KINDS,
      regionIdsFromPixels, createRegionFix,
      MAX_MASK_EDGE,
    };
  }));
