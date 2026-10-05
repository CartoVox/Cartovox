/* Blank canvas vector normalization, bounds and polygon geometry. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasVectors = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function vectorsModule() {
    'use strict';
    const {
      CANVAS_HEIGHT, CANVAS_WIDTH, CITY_KINDS, COVER_TOOLS, LABEL_KINDS, MAX_CITIES, MAX_LABELS,
      MAX_LABEL_CHARS, MAX_OUTLINES, MAX_OUTLINE_POINTS, MAX_RANGES, MAX_RANGE_POINTS, MAX_REALMS,
      MAX_REGIONS, MAX_REGION_POINTS, MAX_RIVERS, MAX_RIVER_POINTS, MAX_ROADS, MAX_ROAD_POINTS,
      REALM_PALETTE, RIVER_DEPTH, RIVER_FALL_PER_PX, RIVER_WIDTH_PX, ROAD_RANKS, SEA_LEVEL,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { clamp01, sampleField, wrapX } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const { stamp } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-brushes.js') : globalThis.AtlasWorldCanvasBrushes;
    const { raiseRange } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;


    /** Points every `spacing` canvas pixels along a polyline, ends included. */
    function resamplePolyline(points, spacing = 1) {
      const out = [];
      if (!points.length) return out;
      out.push([points[0][0], points[0][1]]);
      let carry = 0;
      for (let i = 1; i < points.length; i += 1) {
        const [ax, ay] = points[i - 1];
        const [bx, by] = points[i];
        const length = Math.hypot(bx - ax, by - ay);
        if (length === 0) continue;
        let distance = spacing - carry;
        while (distance <= length) {
          const t = distance / length;
          out.push([ax + (bx - ax) * t, ay + (by - ay) * t]);
          distance += spacing;
        }
        carry = length - (distance - spacing);
      }
      const last = points[points.length - 1];
      const tail = out[out.length - 1];
      if (Math.hypot(last[0] - tail[0], last[1] - tail[1]) > 1e-6) {
        out.push([last[0], last[1]]);
      }
      return out;
    }


    /** Keep at most `limit` vertices, always including both ends. */
    function decimatePoints(points, limit) {
      if (points.length <= limit) return points.map(point => [point[0], point[1]]);
      const out = [];
      const step = (points.length - 1) / (limit - 1);
      for (let i = 0; i < limit; i += 1) {
        const point = points[Math.round(i * step)];
        out.push([point[0], point[1]]);
      }
      return out;
    }


    /** Carve a channel along a drawn river, source first. The bed is the
        running minimum of the ground from source to mouth minus the carve
        depth, so it never climbs; cells already under the sea are left as
        they are. Returns the dirty rectangle, or null if nothing changed. */
    function carveRiver(field, width, height, points, options = {}) {
      const samples = resamplePolyline(points, 1);
      if (samples.length < 2) return null;
      const radius = Math.max(1, Number(options.width ?? RIVER_WIDTH_PX) / 2 + 0.5);
      const depth = Number(options.depth ?? RIVER_DEPTH);
      const floor = SEA_LEVEL + 0.006;
      const targets = new Float32Array(samples.length);
      let bed = Infinity;
      let previousLand = false;
      for (let i = 0; i < samples.length; i += 1) {
        const surface = sampleField(field, width, height, samples[i][0], samples[i][1]);
        bed = Math.min(bed, surface);
        if (surface > SEA_LEVEL) {
          // A gentle, strictly falling bed even across flat ground, so the
          // solver never meets a level stretch it has to guess across.
          let target = bed - depth;
          if (previousLand) target = Math.min(target, targets[i - 1] - RIVER_FALL_PER_PX);
          targets[i] = Math.max(floor, target);
          previousLand = true;
        } else {
          targets[i] = surface;
          previousLand = false;
        }
      }
      let dirty = null;
      for (let i = 0; i < samples.length; i += 1) {
        const rect = stamp(field, width, height, {
          tool: 'carve', x: samples[i][0], y: samples[i][1],
          radius, strength: 1, hardness: 0.35, target: targets[i],
        });
        if (!rect.changed) continue;
        dirty = dirty ? {
          x0: Math.min(dirty.x0, rect.x0), y0: Math.min(dirty.y0, rect.y0),
          x1: Math.max(dirty.x1, rect.x1), y1: Math.max(dirty.y1, rect.y1),
          changed: true,
        } : rect;
      }
      return dirty;
    }


    function normaliseOutlines(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      const outlines = [];
      for (const outline of raw) {
        const source = Array.isArray(outline?.points) ? outline.points : [];
        const points = [];
        for (const point of source) {
          const x = Number(point?.[0]);
          const y = Number(point?.[1]);
          if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
          points.push([Math.round(x * 100) / 100,
            Math.round(Math.min(height, Math.max(0, y)) * 100) / 100]);
        }
        if (points.length >= 3) outlines.push({ points: decimatePoints(points, MAX_OUTLINE_POINTS) });
        if (outlines.length >= MAX_OUTLINES) break;
      }
      return outlines;
    }


    function normaliseRivers(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      const rivers = [];
      for (const river of raw) {
        const source = Array.isArray(river?.points) ? river.points : [];
        const points = [];
        for (const point of source) {
          const x = Number(point?.[0]);
          const y = Number(point?.[1]);
          if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
          points.push([Math.round(x * 100) / 100,
            Math.round(Math.min(height, Math.max(0, y)) * 100) / 100]);
        }
        if (points.length >= 2) rivers.push({ points: decimatePoints(points, MAX_RIVER_POINTS) });
        if (rivers.length >= MAX_RIVERS) break;
      }
      return rivers;
    }


    function normaliseLabels(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      const labels = [];
      for (const label of raw) {
        const text = String(label?.text ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const x = Number(label?.x);
        const y = Number(label?.y);
        if (!text || !Number.isFinite(x) || !Number.isFinite(y)) continue;
        labels.push({
          text,
          kind: LABEL_KINDS[label?.kind] ? label.kind : 'place',
          x: Math.round(wrapX(x, width) * 100) / 100,
          y: Math.round(Math.min(height, Math.max(0, y)) * 100) / 100,
        });
        if (labels.length >= MAX_LABELS) break;
      }
      return labels;
    }


    /* ---- cover, realms, cities and roads: pure helpers ------------------ */

    function normaliseRealms(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      return raw.slice(0, MAX_REALMS).map((realm, index) => {
        const points = normaliseOutlines([{ points: realm?.points }], width, height)[0]?.points;
        if (!points || points.length < 3) return null;
        return {
          name: String(realm?.name || `Realm ${index + 1}`).trim().slice(0, MAX_LABEL_CHARS) || `Realm ${index + 1}`,
          colour: /^#[0-9a-fA-F]{6}$/.test(String(realm?.colour || ''))
            ? String(realm.colour).toLowerCase() : REALM_PALETTE[index % REALM_PALETTE.length],
          points,
        };
      }).filter(Boolean);
    }


    function normaliseCities(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      return raw.slice(0, MAX_CITIES).map(city => {
        const x = Number(city?.x); const y = Number(city?.y);
        const name = String(city?.name || '').trim().slice(0, MAX_LABEL_CHARS);
        if (!name || !Number.isFinite(x) || !Number.isFinite(y)) return null;
        return {
          name,
          kind: CITY_KINDS[city?.kind] ? city.kind : 'town',
          realm: String(city?.realm || '').trim().slice(0, MAX_LABEL_CHARS),
          x: wrapX(x, width), y: Math.min(height, Math.max(0, y)),
        };
      }).filter(Boolean);
    }


    /* Mountain ranges: a spine with its breadth and height, kept as a
       vector so it can be moved, lengthened and reshaped after it is
       raised. The heightfield the range makes is rebuilt from it. */
    function normaliseRanges(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      const ranges = [];
      for (const range of raw) {
        const source = Array.isArray(range?.points) ? range.points : [];
        const points = [];
        for (const point of source) {
          const x = Number(point?.[0]);
          const y = Number(point?.[1]);
          if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
          points.push([Math.round(x * 100) / 100,
            Math.round(Math.min(height, Math.max(0, y)) * 100) / 100]);
        }
        if (points.length < 2) continue;
        ranges.push({
          points: decimatePoints(points, MAX_RANGE_POINTS),
          halfWidth: Math.min(400, Math.max(4, Number(range.halfWidth) || 30)),
          strength: clamp01(Number(range.strength ?? 0.7)),
          seed: Number.isInteger(range.seed) ? range.seed : 1,
          joinStart: Boolean(range.joinStart),
          joinEnd: Boolean(range.joinEnd),
        });
        if (ranges.length >= MAX_RANGES) break;
      }
      return ranges;
    }


    /* Cover regions: a closed outline holding one cover class. */
    function normaliseRegions(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      if (!Array.isArray(raw)) return [];
      const regions = [];
      for (const region of raw) {
        const source = Array.isArray(region?.points) ? region.points : [];
        const points = [];
        for (const point of source) {
          const x = Number(point?.[0]);
          const y = Number(point?.[1]);
          if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
          points.push([Math.round(x * 100) / 100,
            Math.round(Math.min(height, Math.max(0, y)) * 100) / 100]);
        }
        if (points.length < 3 || !COVER_TOOLS.includes(region.cover)) continue;
        regions.push({ cover: region.cover, points: decimatePoints(points, MAX_REGION_POINTS) });
        if (regions.length >= MAX_REGIONS) break;
      }
      return regions;
    }


    /* The uplift every range makes, as its own layer: the world shows the
       sculpted ground plus this, so brushes still reach under a range. */
    function buildRangeLayer(ranges, width, height) {
      const layer = new Float32Array(width * height);
      ranges.forEach(range => raiseRange(layer, width, height, range.points, {
        halfWidth: range.halfWidth, strength: range.strength, seed: range.seed,
        joinStart: range.joinStart, joinEnd: range.joinEnd,
      }));
      return layer;
    }


    function pointsBounds(points, margin, height) {
      let x0 = Infinity; let y0 = Infinity; let x1 = -Infinity; let y1 = -Infinity;
      for (const point of points) {
        x0 = Math.min(x0, point[0]); x1 = Math.max(x1, point[0]);
        y0 = Math.min(y0, point[1]); y1 = Math.max(y1, point[1]);
      }
      if (!Number.isFinite(x0)) return null;
      return {
        x0: Math.floor(x0 - margin), x1: Math.ceil(x1 + margin),
        y0: Math.max(0, Math.floor(y0 - margin)), y1: Math.min(height - 1, Math.ceil(y1 + margin)),
      };
    }


    function rangeBounds(range, height) {
      return pointsBounds(range.points, range.halfWidth * 1.9 + 2, height);
    }


    function riverBounds(river, height) {
      return pointsBounds(river.points, RIVER_WIDTH_PX + 3, height);
    }


    function unionRect(a, b) {
      if (!a) return b; if (!b) return a;
      return {
        x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1),
        y1: Math.max(a.y1, b.y1),
      };
    }


    function rectsTouch(a, b) {
      return a && b && a.x0 <= b.x1 && b.x0 <= a.x1 && a.y0 <= b.y1 && b.y0 <= a.y1;
    }


    function normaliseRoads(raw, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      const roads = [];
      for (const entry of Array.isArray(raw) ? raw : []) {
        // A road's line is read as a river's is; its name and rank ride along.
        const [line] = normaliseRivers([entry], width, height);
        if (!line) continue;
        const name = String(entry.name || '').trim().slice(0, MAX_LABEL_CHARS);
        roads.push({ points: decimatePoints(line.points, MAX_ROAD_POINTS),
          ...(name ? { name } : {}),
          road_class: ROAD_RANKS.includes(entry.road_class) ? entry.road_class : 'spur' });
        if (roads.length >= MAX_ROADS) break;
      }
      return roads;
    }


    /* Ray casting in canvas space; the polygon's longitudes are unwrapped
       from the point's side so a border across the seam still contains. */
    /* Ray casting on a ring that may cross the seam: the ring is unwrapped
       so no edge jumps more than half the width, then the point is tested
       in each of its three images. */
    function pointInPolygon(x, y, points, width) {
      if (!points || points.length < 3) return false;
      const xs = [];
      let previous = Number(points[0][0]);
      for (const point of points) {
        let px = Number(point[0]);
        if (width) {
          while (px - previous > width / 2) px -= width;
          while (previous - px > width / 2) px += width;
        }
        xs.push(px);
        previous = px;
      }
      const test = (tx) => {
        let inside = false;
        for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
          const xi = xs[i]; const yi = Number(points[i][1]);
          const xj = xs[j]; const yj = Number(points[j][1]);
          if ((yi > y) !== (yj > y) && tx < xi + (y - yi) * (xj - xi) / ((yj - yi) || 1e-9)) {
            inside = !inside;
          }
        }
        return inside;
      };
      if (test(x)) return true;
      return Boolean(width) && (test(x - width) || test(x + width));
    }


    function polygonCentroid(points) {
      const n = points.length || 1;
      return [points.reduce((sum, p) => sum + p[0], 0) / n,
        points.reduce((sum, p) => sum + p[1], 0) / n];
    }
    return {
      resamplePolyline, decimatePoints, carveRiver, normaliseOutlines, normaliseRivers,
      normaliseLabels, normaliseRealms, normaliseCities, normaliseRanges, normaliseRegions,
      buildRangeLayer, pointsBounds, rangeBounds, riverBounds, unionRect, rectsTouch,
      normaliseRoads, pointInPolygon, polygonCentroid,
    };
}));
