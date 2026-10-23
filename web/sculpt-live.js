/* CartoVox — the live terrain under the Sculptor's brush.

   `sculpt-engine.js` is the arithmetic; this is the part an author sees.
   It holds the saved elevation (loaded once per revision from
   `GET /api/worlds/{id}/sculpt-field`), the pending edits applied on top of
   it, and the stroke being painted right now, and it draws the result into a
   canvas registered over the map plate:

   * "Terrain" — the saved relief with the pending edits painted on it:
     hypsometric colour, hillshade and coastline, the same palette the
     server's terrain preview used, so nothing about the look changes except
     that it is live. It is a preview on the saved map, not the ground the
     rebuild starts from: applying re-simulates the planet from its seed and
     replays the edits. Built by the generator that made the world, that is
     the same ground; built by another, the continents themselves can move
     (world/build_stamp.py), and the Sculptor says so.
   * "Change" — warm where ground rises, cool where it falls, over the map
     the author was already reading.

   Forest and Clearing strokes move no ground, so neither view would show
   them. Both views hatch the land a woodland stroke reaches -- green where
   forest is asked for, brown where it is cleared, stronger where the brush
   was stronger -- from the same multiplier on `forest_cover` the rebuild
   hands the biome classifier (sculpt-engine.js woodlandField). The hatch is
   the request, not the result: whether trees grow there is the climate's
   answer, which Quick look and the rebuild give.

   A painted stroke is applied as the pointer moves: each new segment of the
   path is evaluated only where it can reach, the touched rows are recoloured,
   and only the canvas pixels those rows feed are repainted. That is what
   makes it feel like a brush rather than a request.

   The canvas is in the sheet's own projection. For the plain equirectangular
   sheet it is simply the grid, CSS-scaled; for any other projection a lookup
   table, built once per projection and size, says which grid cell each
   canvas pixel shows, and an inverse index by grid row lets a repaint touch
   only the pixels whose cells changed. */
(function attachAtlasSculptLive(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptLive = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptLive(root) {
  'use strict';

  /* world/preview.py LAND_STOPS / SEA_STOPS. */
  const LAND_STOPS = [
    [0.0, [128, 158, 106]], [150.0, [150, 172, 112]], [400.0, [176, 184, 122]],
    [900.0, [192, 176, 122]], [1600.0, [186, 154, 112]], [2400.0, [168, 132, 104]],
    [3200.0, [150, 124, 112]], [4200.0, [176, 168, 168]], [5200.0, [238, 242, 246]],
    [9000.0, [255, 255, 255]],
  ];
  const SEA_STOPS = [
    [-11000.0, [6, 18, 46]], [-6000.0, [12, 32, 70]], [-4000.0, [20, 50, 96]],
    [-2000.0, [30, 72, 124]], [-600.0, [44, 98, 152]], [-200.0, [66, 130, 176]],
    [-60.0, [108, 168, 200]], [0.0, [146, 196, 216]],
  ];
  /* Land below sea level -- a dry hollow the ocean does not reach -- in its
     own band, as every saved map draws it:
     world/map_appearance.below_sea_land_colour(LAND_STOPS). */
  const BELOW_SEA_LAND = [96, 125, 74];
  /* world/sea_basins.py INLAND_SEA_MIN_AREA_KM2: an enclosed basin this
     large stays sea; smaller water the ocean does not reach is land. */
  const INLAND_SEA_MIN_AREA_KM2 = 90000.0;
  /* How long the field must rest before the sea is flooded again. */
  const WATER_DELAY_MS = 120;
  const MAX_LUT_WIDTH = 1600;
  const CHANGE_EPSILON_M = 0.05;
  const HILLSHADE_EXAGGERATION = 4.5;
  const SUN_AZIMUTH = (360.0 - 315.0 + 90.0) * Math.PI / 180;
  const SUN_ALTITUDE = 42.0 * Math.PI / 180;
  /* A woodland stroke counts where it moves forest_cover by at least this
     much of its full effect: the soft rim of a brush is not "painted". */
  const WOODLAND_MIN_REACH = 0.05;
  const FOREST_TONE = [34, 112, 56];
  const CLEARING_TONE = [150, 90, 38];

  function rampTable(stops, low, high, step) {
    const count = Math.ceil((high - low) / step) + 1;
    const table = new Float32Array(count * 3);
    for (let k = 0; k < count; k += 1) {
      const value = low + k * step;
      let a = stops[0];
      let b = stops[stops.length - 1];
      if (value <= stops[0][0]) { a = b = stops[0]; }
      else if (value >= stops[stops.length - 1][0]) { a = b = stops[stops.length - 1]; }
      else {
        for (let s = 1; s < stops.length; s += 1) {
          if (value <= stops[s][0]) { a = stops[s - 1]; b = stops[s]; break; }
        }
      }
      const t = b[0] === a[0] ? 0 : (value - a[0]) / (b[0] - a[0]);
      for (let c = 0; c < 3; c += 1) table[k * 3 + c] = a[1][c] + (b[1][c] - a[1][c]) * t;
    }
    return { table, low, step, last: count - 1 };
  }
  // Ten-metre steps: finer than any colour change the eye can see.
  const LAND_RAMP = rampTable(LAND_STOPS, 0, 9000, 10);
  const SEA_RAMP = rampTable(SEA_STOPS, -11000, 0, 10);

  function rampIndex(ramp, value) {
    const k = Math.round((value - ramp.low) / ramp.step);
    return (k < 0 ? 0 : k > ramp.last ? ramp.last : k) * 3;
  }

  /** Parse the packed body of GET sculpt-field. */
  function decodeField(buffer) {
    const bytes = new Uint8Array(buffer);
    const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
    if (magic !== 'CVSF') throw new Error('The saved terrain came back in an unknown format');
    const view = new DataView(buffer);
    const headerLength = view.getUint32(4, true);
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + headerLength)));
    const count = header.width * header.height;
    const start = 8 + headerLength;
    const floats = new Float32Array(buffer.slice(start, start + count * 4));
    return { header, elevation: Float64Array.from(floats) };
  }

  /** The saved land below the datum, from the header's [start, length] runs. */
  function hollowMask(header) {
    const runs = Array.isArray(header.below_sea_land) ? header.below_sea_land : [];
    if (!runs.length) return null;
    const mask = new Uint8Array(header.width * header.height);
    for (const [start, length] of runs) mask.fill(1, start, start + length);
    return mask;
  }

  /** Which water is sea on ``field``, by the rule the rebuild draws land
      with (world/sea_basins.land_mask): ground at or under the datum is sea
      only where the ocean reaches it -- the largest body on the
      surface-water graph (eight neighbours, longitude wrapping, the poles
      folded, world/surface_topology.py) -- or where it lies in an enclosed
      basin as large as an inland sea. Per cell: 0 above the datum, 1 sea,
      2 land below the datum. ``scratch`` reuses buffers between floods. */
  function seaWater(grid, field, scratch = {}) {
    const { w, h, size } = grid;
    if (!(scratch.label?.length === size)) {
      scratch.label = new Int32Array(size);
      scratch.stack = new Int32Array(size);
    }
    const { label, stack } = scratch;
    label.fill(-1);
    const half = Math.trunc(w / 2);
    // Across a pole a row meets itself half a turn round; at an odd width
    // the reciprocal graph has a fourth such neighbour.
    const polar = [-half - 1, -half, -half + 1, ...(w % 2 ? [half - 1] : [])];
    const areas = [];
    for (let seed = 0; seed < size; seed += 1) {
      if (label[seed] !== -1 || field[seed] > 0) continue;
      const body = areas.length;
      let area = 0;
      let top = 0;
      label[seed] = body;
      stack[top++] = seed;
      while (top) {
        const i = stack[--top];
        const r = (i / w) | 0;
        const c = i - r * w;
        area += grid.cellAreaKm2[r];
        for (let dr = -1; dr <= 1; dr += 1) {
          const rr = r + dr;
          if (rr < 0 || rr >= h) {
            for (const offset of polar) {
              const j = r * w + ((c + offset) % w + w) % w;
              if (label[j] === -1 && !(field[j] > 0)) { label[j] = body; stack[top++] = j; }
            }
            continue;
          }
          for (let dc = -1; dc <= 1; dc += 1) {
            if (!dr && !dc) continue;
            const cc = c + dc;
            const j = rr * w + (cc < 0 ? cc + w : cc >= w ? cc - w : cc);
            if (label[j] === -1 && !(field[j] > 0)) { label[j] = body; stack[top++] = j; }
          }
        }
      }
      areas.push(area);
    }
    // The ocean is the largest body whatever its size; equal areas keep the
    // first found, as world/sea_basins.water_components numbers them.
    let ocean = -1;
    for (let k = 0; k < areas.length; k += 1) if (ocean < 0 || areas[k] > areas[ocean]) ocean = k;
    const sea = areas.map((area, k) => k === ocean || area >= INLAND_SEA_MIN_AREA_KM2);
    const out = new Uint8Array(size);
    for (let i = 0; i < size; i += 1) {
      const body = label[i];
      if (body >= 0) out[i] = sea[body] ? 1 : 2;
    }
    return out;
  }

  class LiveSculpt {
    constructor(options = {}) {
      this.engine = options.engine || root.AtlasSculptEngine;
      this.projection = options.projection || (() => root.AtlasMapProjection);
      this.fetchImpl = options.fetch || ((...args) => root.fetch(...args));
      this.canvas = options.canvas || null;
      this.onChange = options.onChange || (() => {});
      this.worldId = null;
      this.revision = null;
      this.loading = null;
      this.grid = null;
      this.saved = null;
      this.hollow = null;
      // The sea flooded on the live field once an edit moves ground across
      // the datum (seaWater codes), or null while the saved hollows hold.
      this.water = null;
      this.waterScratch = {};
      this.waterDelay = options.waterDelay ?? WATER_DELAY_MS;
      this.waterTimer = 0;
      this.protections = [];
      this.committed = null;
      this.sequence = null;
      this.ops = [];
      this.opKeys = [];
      this.stroke = null;
      this.view = 'terrain';
      this.colour = null;
      this.lut = null;
      this.dirty = null;
      this.frame = 0;
      this.summaryCache = null;
      this.error = null;
      // The multiplier on forest_cover from the committed woodland strokes
      // (null when there are none), and each stroke's painted land area.
      this.woodland = null;
      this.woodlandAreas = new Map();
    }

    get ready() { return Boolean(this.grid && this.committed); }

    /** Load (or reuse) the saved field for a world revision. */
    load(worldId, revision) {
      const key = `${worldId}:${revision}`;
      if (this.worldId === worldId && this.revision === revision
          && (this.ready || this.loading)) {
        return this.loading || Promise.resolve(this);
      }
      this.worldId = worldId;
      this.revision = revision;
      this.grid = null;
      this.committed = null;
      this.error = null;
      const url = `/api/worlds/${encodeURIComponent(worldId)}/sculpt-field`;
      this.loading = this.fetchImpl(url).then(async response => {
        if (!response.ok) {
          let message = 'The saved terrain could not be loaded';
          try { message = (await response.json()).error || message; } catch (_) { /* binary */ }
          throw new Error(message);
        }
        return response.arrayBuffer();
      }).then(buffer => {
        if (`${this.worldId}:${this.revision}` !== key) return this;
        const { header, elevation } = decodeField(buffer);
        const pending = this.ops;
        this.adopt(header, elevation);
        this.loading = null;
        this.setOperations(pending);
        this.onChange('loaded');
        return this;
      }).catch(error => {
        if (`${this.worldId}:${this.revision}` === key) {
          this.error = error;
          this.loading = null;
          this.onChange('error');
        }
        throw error;
      });
      return this.loading;
    }

    /** Take a decoded field (the load path, and tests). */
    adopt(header, elevation) {
      this.grid = this.engine.createGrid(header.width, header.height, header.radius_km);
      this.saved = elevation;
      this.hollow = hollowMask(header);
      this.water = null;
      this.protections = Array.isArray(header.protections) ? header.protections : [];
      this.fieldRevision = header.active_revision;
      this.ops = [];
      this.opKeys = [];
      this.stroke = null;
      this.lut = null;
      this.colour = null;
      this.woodland = null;
      this.woodlandAreas = new Map();
      this.recompute();
    }

    unload() {
      this.worldId = null;
      this.revision = null;
      this.grid = null;
      this.saved = null;
      this.hollow = null;
      this.water = null;
      this.cancelWater();
      this.committed = null;
      this.stroke = null;
      this.lut = null;
      this.colour = null;
      this.woodland = null;
      this.woodlandAreas = new Map();
      this.clearCanvas();
    }

    /* ----- the pending batch ------------------------------------------ */

    static opKey(op) {
      return op?.id ? `${op.id}:${op.enabled === false ? 0 : 1}` : JSON.stringify(op);
    }

    /** Make the live field describe exactly this list of pending edits.
        An append is applied incrementally; anything else replays. */
    setOperations(operations) {
      const list = (operations || []).filter(op => op && typeof op === 'object');
      const keys = list.map(op => LiveSculpt.opKey(op));
      if (!this.ready) { this.ops = list; this.opKeys = keys; return; }
      const prefix = this.opKeys.length <= keys.length
        && this.opKeys.every((key, index) => key === keys[index]);
      if (prefix && keys.length === this.opKeys.length) return;
      // Preserve (terrain-scope protection) restores the saved ground over
      // every brush, earlier ones included -- the rebuild gathers all of its
      // caps first -- so appending one is not an append: replay.
      // A soft edge is blended once every edit is made, so with one anywhere
      // in the list every change replays.
      // A built island holds its height the same way, over earlier brushes too.
      const reachesBack = list.slice(this.opKeys.length).some(op =>
        ((op.mode === 'protect' && op.protection_scope === 'terrain') || op.mode === 'built_island')
        && op.enabled !== false) || this.engine.hasSoftEdge(list);
      if (prefix && !reachesBack) {
        for (let index = this.opKeys.length; index < list.length; index += 1) {
          const span = this.engine.applyOperation(this.sequence, this.committed, list[index]);
          if (span) this.markDirty(span[0], span[1]);
          this.foldWoodland(list[index]);
        }
        this.ops = list;
        this.opKeys = keys;
        this.fieldChanged();
      } else {
        this.ops = list;
        this.opKeys = keys;
        this.recompute();
      }
      this.summaryCache = null;
    }

    recompute() {
      if (!this.grid) return;
      const all = [...this.protections, ...this.ops];
      const result = this.engine.applyOperations(this.grid, this.saved, all);
      this.committed = result.field;
      this.sequence = result.sequence;
      this.woodland = this.engine.woodlandField?.(this.grid, this.ops) || null;
      this.woodlandAreas = new Map();
      this.summaryCache = null;
      this.colour = null;
      this.markDirty(0, this.grid.h - 1);
      this.fieldChanged();
    }

    /* ----- the sea on the live field ---------------------------------- */

    /** The field moved: flood the sea again once it rests. */
    fieldChanged() {
      if (!this.grid) return;
      this.cancelWater();
      this.waterTimer = root.setTimeout(() => { this.waterTimer = 0; this.settleWater(); }, this.waterDelay);
    }

    cancelWater() {
      if (!this.waterTimer) return;
      root.clearTimeout(this.waterTimer);
      this.waterTimer = 0;
    }

    /** Decide the sea on the field the author sees now. Until an edit moves
        ground across the datum the saved land holds, hollows included, as
        the server's preview summary reads it (world/sculpt_preview.py);
        after, a hollow dug where the ocean does not reach is land in its
        band and a cut the ocean reaches is sea, as the rebuild will draw. */
    settleWater() {
      if (!this.grid) return;
      const field = this.current();
      const saved = this.saved;
      let crossed = false;
      for (let i = 0; i < field.length; i += 1) {
        if ((field[i] > 0) !== (saved[i] > 0)) { crossed = true; break; }
      }
      const previous = this.water;
      const next = crossed ? seaWater(this.grid, field, this.waterScratch) : null;
      this.water = next;
      if (!previous && !next) return;
      if (!previous || !next) { this.markDirty(0, this.grid.h - 1); return; }
      const w = this.grid.w;
      let first = -1;
      let last = -1;
      for (let i = 0; i < next.length; i += 1) {
        if (next[i] !== previous[i]) { if (first < 0) first = i; last = i; }
      }
      if (first >= 0) this.markDirty((first / w) | 0, (last / w) | 0);
    }

    /* ----- painted woodland ------------------------------------------- */

    /** Multiply one appended record into the woodland field, if it is a
        forest or clearing, and repaint the rows it reaches. */
    foldWoodland(op) {
      if (!this.engine.isWoodlandStroke?.(op)) return;
      if (!this.woodland) this.woodland = new Float64Array(this.grid.size).fill(1);
      const span = this.engine.applyWoodland(this.grid, this.woodland, op);
      if (span) this.markDirty(span[0], span[1]);
    }

    /** The woodland stroke being painted right now, or null. */
    woodlandStroke() {
      const stroke = this.stroke;
      if (!stroke || !this.engine.WOODLAND_TOOLS?.includes(stroke.params.tool)) return null;
      return stroke.template.affect === 'sea' ? null : stroke;
    }

    /** The multiplier on forest_cover at cell i, the live stroke included. */
    woodlandAt(i) {
      let value = this.woodland ? this.woodland[i] : 1;
      const stroke = this.woodlandStroke();
      if (stroke) {
        const weight = stroke.weights[i];
        if (weight > 0) {
          value *= this.engine.woodlandFactor(
            stroke.params.tool, weight * stroke.params.strength);
        }
      }
      return value;
    }

    /** How strongly cell i is painted: +1 a full forest, -1 a full clearing. */
    woodlandShare(i) {
      const value = this.woodlandAt(i);
      if (value === 1) return 0;
      const engine = this.engine;
      return value > 1
        ? Math.min(1, (value - 1) / (engine.FOREST_GAIN - 1))
        : -Math.min(1, (1 - value) / (1 - engine.CLEARING_FLOOR));
    }

    /** Land a woodland record paints, in km² (cached by record). Measured
        on the ground the author sees: forest over the sea asks for nothing,
        because the biomes read forest cover on land alone. Null until the
        saved terrain has loaded: an unknown area is not an empty one. */
    woodlandAreaKm2(op) {
      if (!this.ready) return null;
      // A hidden stroke still has an area; it is just not asked for now.
      if (!this.engine.isWoodlandStroke?.({ ...op, enabled: true })) return 0;
      const key = LiveSculpt.opKey(op);
      if (this.woodlandAreas.has(key)) return this.woodlandAreas.get(key);
      const { grid, engine } = this;
      const params = engine.strokeParams(op);
      let area = 0;
      if (params.nodes.length) {
        const weights = new Float64Array(grid.size);
        const span = engine.strokeWeights(grid, params, weights, 0, null);
        const field = this.committed;
        if (span) {
          for (let i = span[0] * grid.w; i < (span[1] + 1) * grid.w; i += 1) {
            if (weights[i] * params.strength >= WOODLAND_MIN_REACH && field[i] > 0) {
              area += grid.cellAreaKm2[Math.floor(i / grid.w)];
            }
          }
        }
      }
      this.woodlandAreas.set(key, area);
      return area;
    }

    /** Land hatched as forest and as clearing, the live stroke included,
        and the land the stroke being painted has reached so far. */
    woodlandSummary() {
      const { grid } = this;
      const field = this.current();
      const stroke = this.woodlandStroke();
      let forestCells = 0;
      let clearingCells = 0;
      let forestArea = 0;
      let clearingArea = 0;
      let strokeLand = 0;
      if (this.woodland || stroke) {
        for (let i = 0; i < grid.size; i += 1) {
          if (!(field[i] > 0)) continue;
          const share = this.woodlandShare(i);
          const area = grid.cellAreaKm2[Math.floor(i / grid.w)];
          if (share >= WOODLAND_MIN_REACH) { forestCells += 1; forestArea += area; }
          else if (share <= -WOODLAND_MIN_REACH) { clearingCells += 1; clearingArea += area; }
          if (stroke && stroke.weights[i] * stroke.params.strength >= WOODLAND_MIN_REACH) {
            strokeLand += area;
          }
        }
      }
      return {
        forest_cells: forestCells,
        forest_area_km2: forestArea,
        clearing_cells: clearingCells,
        clearing_area_km2: clearingArea,
        stroke_land_km2: strokeLand,
      };
    }

    /** The field the author is looking at, stroke included. */
    current() {
      return this.stroke ? this.stroke.display : this.committed;
    }

    /* ----- painting ----------------------------------------------------- */

    beginStroke(template) {
      if (!this.ready) return false;
      const params = this.engine.strokeParams({ ...template, path: [] });
      this.stroke = {
        template: { ...template },
        nodes: [],
        base: this.committed,
        display: Float64Array.from(this.committed),
        weights: new Float64Array(this.grid.size),
        // A cliff's nearest-segment side lives across the whole stroke.
        side: this.engine.strokeSide(this.grid, params),
        params,
        extras: null,
        touched: null,
      };
      return true;
    }

    /** Add a node {lat, lon, p}; evaluates only what the new segment reaches. */
    addNode(node) {
      const stroke = this.stroke;
      if (!stroke) return;
      stroke.nodes.push({ lat: node.lat, lon: node.lon, p: node.p });
      // The derived seed counts the points, so a live stroke would change
      // its own texture with every new one. Pin it at the first point; the
      // record carries it and the rebuild reads it back.
      if (stroke.template.detail_seed === undefined) {
        stroke.template.detail_seed = Math.floor(Math.random() * 2147483647);
      }
      const op = { ...stroke.template, path: stroke.nodes };
      const params = this.engine.strokeParams(op);
      stroke.params = params;
      if (!stroke.extras) stroke.extras = this.engine.strokeExtras(this.grid, params, stroke.base);
      let span;
      if (stroke.nodes.length === 2) {
        // A lone dab is not part of a two-point stroke (Python evaluates only
        // segments once there are two points), so the dab is withdrawn and
        // the first segment evaluated from scratch.
        stroke.weights.fill(0);
        stroke.side = this.engine.strokeSide(this.grid, params);
        span = this.engine.strokeWeights(this.grid, params, stroke.weights, 0,
          stroke.side);
        if (stroke.touched) span = unionSpan(span, stroke.touched);
      } else {
        span = this.engine.strokeWeights(this.grid, params, stroke.weights,
          Math.max(0, stroke.nodes.length - 2), stroke.side);
      }
      if (!span) return;
      stroke.touched = unionSpan(stroke.touched, span);
      this.repaintStrokeRows(span[0], span[1]);
    }

    repaintStrokeRows(r0, r1) {
      const stroke = this.stroke;
      const { grid, engine } = this;
      const { base, display, weights, params, extras } = stroke;
      for (let i = r0 * grid.w; i < (r1 + 1) * grid.w; i += 1) {
        const weight = weights[i];
        if (!(weight > 0)) { display[i] = base[i]; continue; }
        const next = engine.strokeCell(grid, params, base[i], weight, i,
          extras.soft, extras.noise, extras.freq, extras.offset);
        display[i] = Number.isNaN(next) ? base[i] : next;
      }
      engine.restoreProtection(this.sequence, display);
      this.summaryCache = null;
      this.markDirty(r0, r1);
      this.fieldChanged();
    }

    /** Finish the stroke; the record it returns is exactly what was drawn. */
    endStroke() {
      const stroke = this.stroke;
      if (!stroke) return null;
      this.stroke = null;
      if (!stroke.nodes.length) return null;
      const op = { ...stroke.template, path: stroke.nodes.map(node => {
        const out = { lat: node.lat, lon: node.lon };
        if (node.p !== undefined && node.p !== null && node.p < 1) out.p = node.p;
        return out;
      }) };
      this.committed = stroke.display;
      this.ops = [...this.ops, op];
      this.opKeys = [...this.opKeys, LiveSculpt.opKey(op)];
      if (this.engine.isWoodlandStroke?.(op)) {
        // The hatch the author watched becomes part of the committed field.
        if (!this.woodland) this.woodland = new Float64Array(this.grid.size).fill(1);
        const { weights, params } = stroke;
        for (let i = 0; i < weights.length; i += 1) {
          if (weights[i] > 0) {
            this.woodland[i] *= this.engine.woodlandFactor(
              params.tool, weights[i] * params.strength);
          }
        }
        this.summaryCache = null;
      }
      return op;
    }

    /** The editor gave the finished stroke its durable id. */
    adoptId(op) {
      if (!this.opKeys.length) return;
      this.ops[this.ops.length - 1] = op;
      this.opKeys[this.opKeys.length - 1] = LiveSculpt.opKey(op);
    }

    cancelStroke() {
      const stroke = this.stroke;
      this.stroke = null;
      if (stroke?.touched) {
        this.markDirty(stroke.touched[0], stroke.touched[1]);
        this.fieldChanged();
      }
    }

    heightAt(lat, lon) {
      if (!this.ready) return null;
      return this.engine.sampleAt(this.grid, this.current(), lat, lon);
    }

    savedHeightAt(lat, lon) {
      if (!this.ready) return null;
      return this.engine.sampleAt(this.grid, this.saved, lat, lon);
    }

    summary() {
      if (!this.ready) return null;
      if (!this.summaryCache) {
        this.summaryCache = {
          ...this.engine.summarise(this.grid, this.saved, this.current()),
          ...this.woodlandSummary(),
        };
      }
      return this.summaryCache;
    }

    /* ----- drawing ------------------------------------------------------ */

    setView(view) {
      const next = ['terrain', 'change', 'off'].includes(view) ? view : 'terrain';
      if (next === this.view) return;
      this.view = next;
      this.colour = null;
      if (this.grid) this.markDirty(0, this.grid.h - 1);
    }

    markDirty(r0, r1) {
      if (!this.grid) return;
      const a = Math.max(0, r0 - 1);
      const b = Math.min(this.grid.h - 1, r1 + 1);
      this.dirty = this.dirty ? [Math.min(this.dirty[0], a), Math.max(this.dirty[1], b)] : [a, b];
      this.scheduleRender();
    }

    scheduleRender() {
      if (this.frame || !root.requestAnimationFrame) return;
      this.frame = root.requestAnimationFrame(() => {
        this.frame = 0;
        this.render();
      });
    }

    clearCanvas() {
      const canvas = this.canvas;
      if (!canvas) return;
      const context = canvas.getContext?.('2d');
      context?.clearRect(0, 0, canvas.width, canvas.height);
    }

    /** Recolour grid rows r0..r1 into this.colour (RGBA per cell). */
    colourRows(r0, r1) {
      const { grid } = this;
      const field = this.current();
      if (!this.colour) {
        this.colour = new Uint8ClampedArray(grid.size * 4);
        r0 = 0;
        r1 = grid.h - 1;
      }
      const colour = this.colour;
      const { w, h } = grid;
      const half = Math.trunc(w / 2);
      const change = this.view === 'change';
      const woodland = Boolean(this.woodland || this.woodlandStroke());
      // Hatching a few cells apart, in grid cells so it stays on the ground
      // through every projection and zoom.
      const period = Math.max(4, Math.round(w / 240));
      const band = Math.max(2, Math.round(period / 2));
      // Land is above sea level, or a hollow the ocean does not reach
      // (world/sea_basins.py), drawn in its own band below 0 m: the saved
      // hollows, or the flood on the live field once one has run. Ground
      // that has sunk since the last flood reads by the saved hollows until
      // the next one.
      const hollow = this.hollow;
      const water = this.water;
      const wet = (index, height) => {
        if (!(height <= 0)) return false;
        const code = water ? water[index] : 0;
        if (code) return code === 1;
        return !(hollow && hollow[index] === 1);
      };
      for (let r = r0; r <= r1; r += 1) {
        const dxScale = 1 / (2 * grid.dlonKm[r] * 1000) * HILLSHADE_EXAGGERATION;
        const dyScale = 1 / (2 * grid.dlatKm * 1000) * HILLSHADE_EXAGGERATION;
        for (let c = 0; c < w; c += 1) {
          const i = r * w + c;
          const o = i * 4;
          const value = field[i];
          if (change) {
            const delta = value - this.saved[i];
            const magnitude = Math.abs(delta);
            if (magnitude <= CHANGE_EPSILON_M) colour[o + 3] = 0;
            else {
              const t = Math.min(1, Math.sqrt(magnitude / 1500));
              if (delta > 0) { colour[o] = 240; colour[o + 1] = 151; colour[o + 2] = 65; }
              else { colour[o] = 64; colour[o + 1] = 178; colour[o + 2] = 224; }
              colour[o + 3] = 60 + 170 * t;
            }
            if (woodland && value > 0) this.hatchWoodland(colour, o, i, r, c, period, band, true);
            continue;
          }
          const ie = r * w + (c + 1) % w;
          const iw = r * w + (c - 1 + w) % w;
          const is = r + 1 < h ? (r + 1) * w + c : r * w + (c - half + w) % w;
          const iN = r > 0 ? (r - 1) * w + c : r * w + (c - half + w) % w;
          const east = field[ie];
          const west = field[iw];
          const south = field[is];
          const north = field[iN];
          const dzdx = (east - west) * dxScale;
          const dzdy = (south - north) * dyScale;
          const slope = Math.atan(Math.hypot(dzdx, dzdy));
          const aspect = Math.atan2(dzdy, -dzdx);
          let shade = Math.sin(SUN_ALTITUDE) * Math.cos(slope)
            + Math.cos(SUN_ALTITUDE) * Math.sin(slope) * Math.cos(SUN_AZIMUTH - aspect);
          shade = shade < 0 ? 0 : shade > 1 ? 1 : shade;
          const land = !wet(i, value);
          const ramp = land ? LAND_RAMP : SEA_RAMP;
          const k = rampIndex(ramp, value);
          const tone = land && value < 0 ? BELOW_SEA_LAND : null;
          let factor = land ? (shade - 0.5) * 0.75 + 1 : (shade - 0.5) * 0.35 + 1;
          factor = land ? Math.min(1.4, Math.max(0.4, factor)) : Math.min(1.2, Math.max(0.7, factor));
          let red = (tone ? tone[0] : ramp.table[k]) * factor;
          let green = (tone ? tone[1] : ramp.table[k + 1]) * factor;
          let blue = (tone ? tone[2] : ramp.table[k + 2]) * factor;
          if (land && (wet(ie, east) || wet(iw, west) || wet(is, south) || wet(iN, north))) {
            red = red * 0.65 + 14; green = green * 0.65 + 10.5; blue = blue * 0.65 + 7;
          }
          colour[o] = red; colour[o + 1] = green; colour[o + 2] = blue; colour[o + 3] = 255;
          if (woodland && land) this.hatchWoodland(colour, o, i, r, c, period, band, false);
        }
      }
    }

    /** Tint one land cell a woodland stroke reaches: a wash, and a stronger
        diagonal hatch -- rising for forest, falling for a clearing -- so the
        two read apart even where colour alone would not. */
    hatchWoodland(colour, o, i, r, c, period, band, overlay) {
      const share = this.woodlandShare(i);
      const strength = Math.abs(share);
      if (strength < WOODLAND_MIN_REACH) return;
      const forest = share > 0;
      const tone = forest ? FOREST_TONE : CLEARING_TONE;
      const diagonal = forest ? r + c : r - c + period * 100000;
      const stripe = diagonal % period < band;
      const mix = strength * (stripe ? 0.82 : 0.34);
      if (overlay) {
        // Over the map itself (the Change view): the tone, at its own alpha.
        const alpha = 255 * mix;
        if (alpha > colour[o + 3]) {
          colour[o] = tone[0]; colour[o + 1] = tone[1]; colour[o + 2] = tone[2];
          colour[o + 3] = alpha;
        }
        return;
      }
      colour[o] += (tone[0] - colour[o]) * mix;
      colour[o + 1] += (tone[1] - colour[o + 1]) * mix;
      colour[o + 2] += (tone[2] - colour[o + 2]) * mix;
    }

    /** Size the canvas for the plate and the active projection. */
    layout(plate) {
      if (!this.canvas || !this.grid || !plate) return;
      const projection = this.projection();
      const projected = Boolean(projection?.isActive?.());
      const id = projected ? `${projection.activeId()}:${projection.centreLongitude?.() || 0}` : 'equirect';
      const width = projected
        ? Math.max(64, Math.min(MAX_LUT_WIDTH, Math.round(plate.width * (root.devicePixelRatio || 1))))
        : this.grid.w;
      const height = projected
        ? Math.max(32, Math.round(width * plate.height / plate.width))
        : this.grid.h;
      const key = `${id}:${width}x${height}:${this.grid.w}x${this.grid.h}`;
      if (this.lut?.key === key) return;
      this.canvas.width = width;
      this.canvas.height = height;
      this.lut = projected ? this.buildLut(projection, width, height, key)
        : { key, identity: true, width, height };
      this.image = null;
      this.markDirty(0, this.grid.h - 1);
    }

    /* Each canvas pixel remembers where it falls between four grid cells, so
       the terrain is sampled bilinearly: a 720-cell grid drawn 1,600 pixels
       wide reads as ground, not as a mosaic of squares. */
    buildLut(projection, width, height, key) {
      const { grid } = this;
      const u = new Float32Array(width * height).fill(-1);
      const v = new Float32Array(width * height);
      const rows = new Int32Array(width * height).fill(-1);
      const counts = new Int32Array(grid.h + 1);
      for (let y = 0; y < height; y += 1) {
        const fy = (y + 0.5) / height;
        for (let x = 0; x < width; x += 1) {
          const point = projection.activeFromFraction((x + 0.5) / width, fy);
          if (!point) continue;
          const p = y * width + x;
          const lon = ((point.lon + 180) % 360 + 360) % 360;
          const column = lon / 360 * grid.w - 0.5;
          const row = Math.min(grid.h - 1, Math.max(0, (90 - point.lat) / 180 * grid.h - 0.5));
          u[p] = column < 0 ? column + grid.w : column;
          v[p] = row;
          const r0 = Math.min(grid.h - 1, Math.floor(row));
          rows[p] = r0;
          counts[r0 + 1] += 1;
        }
      }
      // Pixels bucketed by the upper grid row that feeds them, so a repaint
      // of a few rows touches only their pixels (markDirty pads a row).
      for (let r = 0; r < grid.h; r += 1) counts[r + 1] += counts[r];
      const byRow = new Int32Array(counts[grid.h]);
      const cursor = counts.slice(0, grid.h);
      for (let p = 0; p < rows.length; p += 1) {
        if (rows[p] < 0) continue;
        byRow[cursor[rows[p]]++] = p;
      }
      return { key, identity: false, width, height, u, v, rowStart: counts, byRow };
    }

    render() {
      const canvas = this.canvas;
      if (!canvas || !this.grid || !this.lut || !this.dirty) return;
      const context = canvas.getContext('2d');
      if (!context) return;
      if (this.view === 'off') { this.dirty = null; this.clearCanvas(); return; }
      const [r0, r1] = this.dirty;
      this.dirty = null;
      this.colourRows(r0, r1);
      const lut = this.lut;
      if (!this.image || this.image.width !== lut.width || this.image.height !== lut.height) {
        this.image = context.createImageData(lut.width, lut.height);
        if (!lut.identity) this.paintPixels(0, this.grid.h - 1);
        else this.image.data.set(this.colour);
        context.putImageData(this.image, 0, 0);
        return;
      }
      if (lut.identity) {
        const w = this.grid.w;
        this.image.data.set(this.colour.subarray(r0 * w * 4, (r1 + 1) * w * 4), r0 * w * 4);
        this.putBox(context, [0, r0, w - 1, r1]);
        return;
      }
      const box = this.paintPixels(r0, r1);
      if (box) this.putBox(context, box);
    }

    /* The whole image goes up every frame; only the colouring is partial.
       Uploading just the changed box (either form of putImageData) left the
       rest of the canvas showing an older frame in Chromium's compositor:
       read back, every stroke was there; on screen, only the latest. A
       1,600-pixel frame uploads in a few milliseconds, well inside one
       animation frame, so correctness costs nothing an author can feel. */
    putBox(context) {
      context.putImageData(this.image, 0, 0);
    }

    paintPixels(r0, r1) {
      const lut = this.lut;
      const data = this.image.data;
      const colour = this.colour;
      const { w, h } = this.grid;
      let x0 = Infinity; let y0 = Infinity; let x1 = -1; let y1 = -1;
      for (let k = lut.rowStart[r0]; k < lut.rowStart[r1 + 1]; k += 1) {
        const p = lut.byRow[k];
        const cu = lut.u[p];
        const cv = lut.v[p];
        const c0 = Math.floor(cu);
        const tx = cu - c0;
        const ra = Math.floor(cv);
        const ty = cv - ra;
        const rb = ra + 1 < h ? ra + 1 : ra;
        const ca = c0 % w;
        const cb = (c0 + 1) % w;
        const a = (ra * w + ca) * 4;
        const b = (ra * w + cb) * 4;
        const c = (rb * w + ca) * 4;
        const d = (rb * w + cb) * 4;
        const wa = (1 - tx) * (1 - ty);
        const wb = tx * (1 - ty);
        const wc = (1 - tx) * ty;
        const wd = tx * ty;
        const o = p * 4;
        data[o] = colour[a] * wa + colour[b] * wb + colour[c] * wc + colour[d] * wd;
        data[o + 1] = colour[a + 1] * wa + colour[b + 1] * wb + colour[c + 1] * wc + colour[d + 1] * wd;
        data[o + 2] = colour[a + 2] * wa + colour[b + 2] * wb + colour[c + 2] * wc + colour[d + 2] * wd;
        data[o + 3] = colour[a + 3] * wa + colour[b + 3] * wb + colour[c + 3] * wc + colour[d + 3] * wd;
        const x = p % lut.width;
        const y = (p - x) / lut.width;
        if (x < x0) x0 = x; if (x > x1) x1 = x;
        if (y < y0) y0 = y; if (y > y1) y1 = y;
      }
      return x1 >= 0 ? [x0, y0, x1, y1] : null;
    }
  }

  function unionSpan(a, b) {
    if (!a) return b ? [b[0], b[1]] : null;
    if (!b) return [a[0], a[1]];
    return [Math.min(a[0], b[0]), Math.max(a[1], b[1])];
  }

  return { LiveSculpt, decodeField, seaWater, LAND_STOPS, SEA_STOPS, BELOW_SEA_LAND, WOODLAND_MIN_REACH };
}));
