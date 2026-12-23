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
   only the pixels whose cells changed.

   That whole-plate canvas is never finer than the grid, so a zoomed-in map
   showed each cell as a magnified, browser-smoothed blob over base tiles
   that grew sharper as they zoomed. A second canvas covers only the part of
   the plate on screen, at the screen's own resolution, and is laid out
   again when a zoom or pan comes to rest, as the base map asks for sharper
   tiles. Its pixels are shaded the way the server shades a tile: the height
   and the slope are sampled between the four nearest cells and coloured and
   lit per pixel through the same ramps and sun, so the coast is a line
   rather than a staircase and the light falls smoothly across a cell. It
   cannot invent ground finer than the cells: the shapes in it are the
   shapes the rebuild will be able to hold. The whole-plate canvas stays
   underneath (clipped where the window covers it) so a pan never uncovers
   a plate without the pending edits. */
(function attachAtlasSculptLive(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptLive = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptLive(root) {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* world/preview.py LAND_STOPS / SEA_STOPS. */
  const LAND_STOPS = [
    [0.0, [127, 159, 128]], [150.0, [163, 179, 140]],
    [400.0, [194, 194, 155]], [900.0, [211, 197, 163]],
    [1600.0, [196, 170, 136]], [2400.0, [170, 141, 120]],
    [3200.0, [163, 154, 145]], [4200.0, [185, 188, 181]],
    [5200.0, [203, 212, 212]], [9000.0, [222, 229, 228]],
  ];
  const SEA_STOPS = [
    [-11000.0, [16, 31, 53]], [-6000.0, [25, 55, 74]],
    [-4000.0, [34, 84, 106]], [-2000.0, [48, 115, 135]],
    [-600.0, [80, 143, 156]], [-200.0, [118, 172, 180]],
    [-60.0, [156, 196, 198]], [0.0, [183, 213, 210]],
  ];
  /* Land below sea level -- a dry hollow the ocean does not reach -- in its
     own band, as every saved map draws it:
     world/map_appearance.below_sea_land_colour(LAND_STOPS). */
  const BELOW_SEA_LAND = [124, 117, 86];
  /* How long the field must rest before the sea is flooded again. */
  const WATER_DELAY_MS = 120;
  const MAX_LUT_WIDTH = 1600;
  /* The screen-resolution window: at most this many canvas pixels (a
     shaped projection holds a lookup per pixel, so it gets fewer), and
     only drawn when it is clearly finer than the whole-plate canvas. */
  const MAX_DETAIL_PIXELS = 4200000;
  const MAX_PROJECTED_DETAIL_PIXELS = 2400000;
  const DETAIL_MIN_GAIN = 1.5;
  /* Darker shore ink on land beside the sea, as wide as this many device
     pixels at a pixel ratio of 1 (more on a denser screen). */
  const COAST_INK_PX = 0.75;
  const CHANGE_EPSILON_M = 0.05;
  const HILLSHADE_EXAGGERATION = 4.5;
  const SUN_AZIMUTH = (360.0 - 315.0 + 90.0) * Math.PI / 180;
  const SUN_ALTITUDE = 42.0 * Math.PI / 180;
  /* The same sun, for a slope given as its two gradients: with g the
     steepness, cos(atan g) = 1 / sqrt(1 + g^2) and sin(atan g) = g / sqrt(1 +
     g^2), so the lit fraction needs one square root and no angles. */
  const SUN_SIN = Math.sin(SUN_ALTITUDE);
  const SUN_COS = Math.cos(SUN_ALTITUDE);
  const SUN_COS_AZ = Math.cos(SUN_AZIMUTH);
  const SUN_SIN_AZ = Math.sin(SUN_AZIMUTH);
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
    if (magic !== 'CVSF') throw new Error(t('The saved terrain came back in an unknown format'));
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

  /** Which water is sea on ``field`` (sculpt-engine.js seaWater, the rule
      the rebuild draws land with): per cell 0 above the datum, 1 sea, 2 land
      below the datum. */
  function seaWater(grid, field, scratch = {}) {
    const engine = root.AtlasSculptEngine
      || (typeof require === 'function' ? require('./sculpt-engine.js') : null);
    return engine.seaWater(grid, field, scratch);
  }

  class LiveSculpt {
    constructor(options = {}) {
      this.engine = options.engine || root.AtlasSculptEngine;
      this.projection = options.projection || (() => root.AtlasMapProjection);
      this.fetchImpl = options.fetch || ((...args) => root.fetch(...args));
      this.canvas = options.canvas || null;
      // The screen-resolution window over the visible part of the plate
      // (layoutDetail), its lookup, picture and per-pixel water mask.
      this.detailCanvas = options.detailCanvas || null;
      this.detail = null;
      this.detailImage = null;
      this.detailMask = null;
      this.detailShare = null;
      this.detailFull = false;
      // Per cell, beside the colour: the lit slope, whether ground at or
      // under the datum here is sea, and how strongly it is painted with
      // woodland -- what a window pixel samples between four cells.
      this.cells = null;
      this.onChange = options.onChange || (() => {});
      // After every repaint: the layers over the edits follow the ground.
      this.onPaint = options.onPaint || (() => {});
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
      // One edit shown where it would land, not yet added (showDraft).
      this.draft = null;
      // One edit's change for the Change view (compareEdit), or null.
      this.compare = null;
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
      // Painted biome index per cell (255 unpainted), or null.
      this.biomes = null;
      // Held for Before/After (sculpt-changes.js): draw the saved ground,
      // without the pending edits, in the same colours and light.
      this.before = false;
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
      this.grid = this.engine.createGrid(header.width, header.height, header.radius_km,
        header.gravity_ms2, header.sheet);
      this.saved = elevation;
      this.families = header.island_families || [];
      this.pickable = null;
      this.hollow = hollowMask(header);
      this.water = null;
      this.protections = Array.isArray(header.protections) ? header.protections : [];
      this.fieldRevision = header.active_revision;
      this.ops = [];
      this.opKeys = [];
      this.stroke = null;
      this.draft = null;
      this.lut = null;
      this.colour = null;
      this.cells = null;
      this.detail = null;
      this.woodland = null;
      this.woodlandAreas = new Map();
      this.biomes = null;
      this.recompute();
    }

    /** The ground an island is picked up from and the authored islands on it:
        the saved ground, or with an archipelago drawn and not applied yet,
        the ground every pending edit makes, its islands among them. */
    islandGround() {
      const fresh = this.ops.some(op => op.mode === 'archipelago' && op.group_id && op.enabled !== false);
      if (!fresh) return { field: this.saved, families: this.families || [] };
      const key = this.opKeys.join('|');
      if (this.pickable?.key !== key) {
        this.pickable = { key, field: this.committed, families: this.engine.islandFamilies(
          this.grid, this.saved, [...this.protections, ...this.ops], this.families || []) };
      }
      return this.pickable;
    }

    unload() {
      this.families = [];
      this.pickable = null;
      this.worldId = null;
      this.revision = null;
      this.grid = null;
      this.saved = null;
      this.hollow = null;
      this.water = null;
      this.cancelWater();
      this.committed = null;
      this.stroke = null;
      this.draft = null;
      this.compare = null;
      this.lut = null;
      this.colour = null;
      this.cells = null;
      this.detail = null;
      this.woodland = null;
      this.woodlandAreas = new Map();
      this.biomes = null;
      this.clearCanvas();
    }

    /* ----- the pending batch ------------------------------------------ */

    static opKey(op) {
      // A measured stroke (an Erode, sculpt-engine applyMeasured) is a new
      // edit to the field each time the server measures it again.
      const measured = op?.measured?.pending_digest ? `:${op.measured.pending_digest}` : '';
      // An Archipelago can be redrawn in place by its controls (look, seed,
      // count, sizes...), so its content is part of its key even when it has
      // a durable id.
      const archipelago = op?.mode === 'archipelago' ? `:${JSON.stringify(op)}` : '';
      return op?.id ? `${op.id}:${op.enabled === false ? 0 : 1}${measured}${archipelago}`
        : JSON.stringify(op);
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
      // A draft stood on the edits as they were; the pointer shows it again.
      this.dropDraft();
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

    /* One edit's own change, for the Change view: the field after the edit
       at ``index`` of the pending list less the field before it, so the
       shading shows what that stroke did and not every edit against the
       saved ground. Null shows every edit again. Measured again whenever
       the list changes; an edit no longer in it drops the comparison. */
    compareEdit(index) {
      const wanted = Number.isInteger(index) && index >= 0 && index < this.ops.length
        && this.grid ? this.opKeys[index] : null;
      if (!wanted && !this.compare) return;
      if (wanted && this.compare?.key === wanted && this.compare.index === index
          && this.compare.list === this.opKeys.join('|')) return;
      if (!wanted) {
        this.compare = null;
      } else {
        const lead = [...this.protections, ...this.ops.slice(0, index)];
        const before = this.engine.applyOperations(this.grid, this.saved, lead).field;
        const after = this.engine.applyOperations(this.grid, this.saved,
          [...lead, this.ops[index]]).field;
        this.compare = { index, key: wanted, list: this.opKeys.join('|'), before, after };
      }
      this.colour = null;
      this.markDirty(0, this.grid.h - 1);
    }

    recompute() {
      if (!this.grid) return;
      const all = [...this.protections, ...this.ops];
      const result = this.engine.applyOperations(this.grid, this.saved, all);
      this.committed = result.field;
      this.sequence = result.sequence;
      this.woodland = this.engine.woodlandField?.(this.grid, this.ops) || null;
      this.woodlandAreas = new Map();
      this.biomes = this.engine.biomeField?.(this.grid, this.ops, this.committed) || null;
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

    /** The biome stroke being painted right now, or null. */
    biomeStroke() {
      const stroke = this.stroke;
      if (!stroke || stroke.params.tool !== 'biome') return null;
      return stroke.template.affect === 'sea' ? null : stroke;
    }

    /** The painted biome index at cell i, the live stroke included. 255 is none. */
    biomeAt(i) {
      const stroke = this.biomeStroke();
      if (stroke && stroke.weights[i] > 0) {
        const ground = this.current();
        if (!ground || ground[i] > 0) return this.engine.biomeId(stroke.template.biome) ?? 255;
      }
      return this.biomes ? this.biomes[i] : 255;
    }

    /** Wash a land cell with the painted biome's colour. */
    tintBiome(colour, o, index) {
      if (!(index >= 0) || index === 255) return;
      const rgb = this.engine.BIOME_RGB;
      if (!rgb) return;
      const mix = 0.72;
      colour[o] += (rgb[index * 3] - colour[o]) * mix;
      colour[o + 1] += (rgb[index * 3 + 1] - colour[o + 1]) * mix;
      colour[o + 2] += (rgb[index * 3 + 2] - colour[o + 2]) * mix;
      colour[o + 3] = Math.max(colour[o + 3], 210);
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
      const biome = this.biomeStroke();
      if (biome) {
        for (let i = 0; i < grid.size; i += 1) {
          if (field[i] > 0 && biome.weights[i] > 0) {
            strokeLand += grid.cellAreaKm2[Math.floor(i / grid.w)];
          }
        }
      }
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

    /** The field the author is looking at, stroke or draft included. */
    current() {
      if (this.stroke) return this.stroke.display;
      return this.draft ? this.draft.display : this.committed;
    }

    /* ----- a draft: one edit shown where it would land ----------------- */

    /** Show `op`, a painted record of one centre (a stamp under the pointer
        or being dragged out), over the pending edits without adding it:
        only the rows it reaches are worked again. Null takes it away. */
    showDraft(op) {
      if (!this.ready || this.stroke) return false;
      const { grid } = this;
      const previous = this.draft;
      let field = previous ? previous.display : null;
      if (previous?.span) {
        const [r0, r1] = previous.span;
        field.set(this.committed.subarray(r0 * grid.w, (r1 + 1) * grid.w), r0 * grid.w);
      }
      let span = null;
      if (op) {
        if (!field) field = Float64Array.from(this.committed);
        if (op.mode === 'archipelago') {
          // Archipelago's shelf pass can colour rows beyond its islands;
          // repaint the whole field for this one draft.
          span = this.engine.applyOperation(this.sequence, field, op) || [0, grid.h - 1];
          span = [0, grid.h - 1];
        } else {
          span = this.engine.applyStroke(grid, field, op);
        }
        this.engine.restoreProtection(this.sequence, field);
        this.draft = { display: field, span };
      } else {
        this.draft = null;
      }
      const dirty = unionSpan(previous?.span || null, span);
      this.summaryCache = null;
      if (dirty) {
        this.markDirty(dirty[0], dirty[1]);
        this.fieldChanged();
      }
      return Boolean(span);
    }

    dropDraft() {
      if (this.draft) this.showDraft(null);
    }

    /** The field drawn: the saved ground while Before is held. */
    displayField() {
      return this.before ? this.saved : this.current();
    }

    /** Draw the saved ground (true) or the ground with the edits (false). */
    setBefore(before) {
      const next = Boolean(before);
      if (next === this.before) return;
      this.before = next;
      this.colour = null;
      if (!this.grid) return;
      if (this.detail) this.detailFull = true;
      this.markDirty(0, this.grid.h - 1);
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
      // The columns whose ground moved (or, for a woodland stroke, that the
      // brush reaches), so the window repaints a box rather than a band
      // the width of the screen.
      const woodland = Boolean(this.woodlandStroke() || this.biomeStroke());
      const w = grid.w;
      let c0 = w;
      let c1 = -1;
      for (let i = r0 * w; i < (r1 + 1) * w; i += 1) {
        const weight = weights[i];
        const before = display[i];
        if (!(weight > 0)) display[i] = base[i];
        else {
          const next = engine.strokeCell(grid, params, base[i], weight, i,
            extras.soft, extras.noise, extras.freq, extras.offset);
          display[i] = Number.isNaN(next) ? base[i] : next;
        }
        if (display[i] !== before || (woodland && weight > 0)) {
          const c = i % w;
          if (c < c0) c0 = c;
          if (c > c1) c1 = c;
        }
      }
      engine.restoreProtection(this.sequence, display);
      this.summaryCache = null;
      if (c1 >= 0) this.markDirty(r0, r1, c0, c1);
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
      if (this.engine.isBiomeStroke?.(op)) {
        if (!this.biomes) {
          this.biomes = new Uint8Array(this.grid.size);
          this.biomes.fill(255);
        }
        const index = this.engine.biomeId(op.biome);
        const { weights } = stroke;
        const ground = stroke.display;
        if (index != null) {
          for (let i = 0; i < weights.length; i += 1) {
            if (weights[i] > 0 && ground[i] > 0) this.biomes[i] = index;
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

    /** The highest ground within `reachKm` of a point, as the terrain now
        stands: where a caldera snaps (world/craters.py). */
    summitNear(lat, lon, reachKm) {
      if (!this.ready) return null;
      return this.engine.summitNear(this.grid, this.current(), lat, lon, reachKm);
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

    /** Rows r0..r1 need recolouring and repainting; with c0..c1, only
        those columns of them. A row and two columns of padding cover the
        slope and the sampling between cells a changed cell feeds. */
    markDirty(r0, r1, c0 = null, c1 = null) {
      if (!this.grid) return;
      const a = Math.max(0, r0 - 1);
      const b = Math.min(this.grid.h - 1, r1 + 1);
      // A box reaching the seam takes whole rows: either edge column's
      // slope reads the other edge.
      const boxed = c0 !== null && c1 !== null && c0 - 2 >= 0 && c1 + 2 <= this.grid.w - 1;
      const left = boxed ? c0 - 2 : -1;
      const right = boxed ? c1 + 2 : -1;
      const old = this.dirty;
      this.dirty = !old ? [a, b, left, right]
        : [Math.min(old[0], a), Math.max(old[1], b),
          old[2] < 0 || left < 0 ? -1 : Math.min(old[2], left),
          old[2] < 0 || left < 0 ? -1 : Math.max(old[3], right)];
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
      for (const canvas of [this.canvas, this.detailCanvas]) {
        if (!canvas) continue;
        const context = canvas.getContext?.('2d');
        context?.clearRect(0, 0, canvas.width, canvas.height);
      }
    }

    /** Recolour grid rows r0..r1 into this.colour (RGBA per cell); with
        c0..c1, only those columns of them. */
    colourRows(r0, r1, c0 = -1, c1 = -1) {
      const { grid } = this;
      const field = this.displayField();
      if (!this.colour) {
        this.colour = new Uint8ClampedArray(grid.size * 4);
        this.cells = {
          gx: new Float32Array(grid.size),
          gy: new Float32Array(grid.size),
          lowWet: new Uint8Array(grid.size),
          reliefAlpha: new Uint8ClampedArray(grid.size),
          share: new Float32Array(grid.size),
        };
        r0 = 0;
        r1 = grid.h - 1;
        c0 = -1;
      }
      const colour = this.colour;
      const { gx, gy, lowWet, share } = this.cells;
      const first = c0 >= 0 ? c0 : 0;
      const last = c0 >= 0 ? c1 : grid.w - 1;
      const { w, h } = grid;
      const half = Math.trunc(w / 2);
      const change = this.view === 'change';
      const woodland = !this.before && Boolean(this.woodland || this.woodlandStroke());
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
      const water = this.before ? null : this.water;
      const wet = (index, height) => {
        if (!(height <= 0)) return false;
        const code = water ? water[index] : 0;
        if (code) return code === 1;
        return !(hollow && hollow[index] === 1);
      };
      for (let r = r0; r <= r1; r += 1) {
        const dxScale = 1 / (2 * grid.dlonKm[r] * 1000) * HILLSHADE_EXAGGERATION;
        const dyScale = 1 / (2 * grid.dlatKm * 1000) * HILLSHADE_EXAGGERATION;
        for (let c = first; c <= last; c += 1) {
          const i = r * w + c;
          const o = i * 4;
          const value = field[i];
          // Read only where the ground is at or under the datum.
          lowWet[i] = wet(i, -1) ? 1 : 0;
          share[i] = woodland ? this.woodlandShare(i) : 0;
          if (change) {
            const delta = this.compare ? this.compare.after[i] - this.compare.before[i]
              : value - this.saved[i];
            const magnitude = Math.abs(delta);
            if (magnitude <= CHANGE_EPSILON_M) colour[o + 3] = 0;
            else {
              const t = Math.min(1, Math.sqrt(magnitude / 1500));
              if (delta > 0) { colour[o] = 240; colour[o + 1] = 151; colour[o + 2] = 65; }
              else { colour[o] = 64; colour[o + 1] = 178; colour[o + 2] = 224; }
              colour[o + 3] = 60 + 170 * t;
            }
            if (woodland && value > 0) this.hatchWoodland(colour, o, share[i], r + c, r - c, period, band, true);
            if (value > 0 && !this.before) this.tintBiome(colour, o, this.biomeAt(i));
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
          gx[i] = dzdx;
          gy[i] = dzdy;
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
          colour[o] = red; colour[o + 1] = green; colour[o + 2] = blue;
          // Leave the lit relief and its vector ink visible outside the edit.
          // A shoreline that changed sides needs the full new land or water.
          const wasLand = this.saved[i] > 0 || Boolean(hollow && hollow[i]);
          const moved = Math.abs(value - this.saved[i]);
          const reliefAlpha = land !== wasLand ? 255
            : moved > CHANGE_EPSILON_M ? Math.min(220, 60 + 5 * Math.sqrt(moved)) : 0;
          this.cells.reliefAlpha[i] = reliefAlpha;
          colour[o + 3] = reliefAlpha;
          if (woodland && land) this.hatchWoodland(colour, o, share[i], r + c, r - c, period, band, false);
          if (land && !this.before) this.tintBiome(colour, o, this.biomeAt(i));
        }
      }
    }

    /** Tint one land cell (or window pixel) a woodland stroke reaches: a
        wash, and a stronger diagonal hatch -- rising for forest, falling for
        a clearing -- so the two read apart even where colour alone would
        not. `rising` and `falling` are row + column and row - column, in
        grid cells, so the hatch stays on the ground at any zoom. */
    hatchWoodland(colour, o, share, rising, falling, period, band, overlay) {
      const strength = Math.abs(share);
      if (strength < WOODLAND_MIN_REACH) return;
      const forest = share > 0;
      const tone = forest ? FOREST_TONE : CLEARING_TONE;
      const diagonal = forest ? rising : falling + period * 100000;
      const stripe = (diagonal % period + period) % period < band;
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
      colour[o + 3] = Math.max(colour[o + 3], 190 * Math.min(1, strength));
      colour[o] += (tone[0] - colour[o]) * mix;
      colour[o + 1] += (tone[1] - colour[o + 1]) * mix;
      colour[o + 2] += (tone[2] - colour[o + 2]) * mix;
    }

    /** Size the canvas for the plate and the active projection. */
    layout(plate) {
      if (!this.canvas || !this.grid || !plate) return;
      const lens = this.projection();
      const projection = this.grid?.sheet && lens?.activeId?.() !== 'equirectangular' ? null : lens;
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
      // The window was sampled for the old sheet; the editor lays it out
      // again once the map is at rest.
      this.detail = null;
      this.markDirty(0, this.grid.h - 1);
    }

    /** Lay out the screen-resolution window. `view` is the part of the plate
        on screen, as fractions of it (x0, y0, x1, y1), that part's size in
        device pixels (width, height) and the screen's pixelRatio. Returns
        whether the window is drawn: not when it would be no finer than the
        whole-plate canvas under it. */
    layoutDetail(view) {
      const canvas = this.detailCanvas;
      if (!canvas || !this.grid || !this.lut || !view
          || !(view.x1 > view.x0 && view.y1 > view.y0 && view.width >= 1 && view.height >= 1)) {
        this.detail = null;
        return false;
      }
      const lens = this.projection();
      const projection = this.grid?.sheet && lens?.activeId?.() !== 'equirectangular' ? null : lens;
      const projected = Boolean(projection?.isActive?.());
      // An equirectangular sheet, turned or not, keeps longitude on columns
      // and latitude on rows, so its lookup is two short axes.
      const separable = !projected || projection.activeId?.() === 'equirectangular';
      const budget = separable ? MAX_DETAIL_PIXELS : MAX_PROJECTED_DETAIL_PIXELS;
      const shrink = Math.min(1, Math.sqrt(budget / (view.width * view.height)));
      const width = Math.max(1, Math.round(view.width * shrink));
      const height = Math.max(1, Math.round(view.height * shrink));
      if (width / (view.x1 - view.x0) < this.lut.width * DETAIL_MIN_GAIN) {
        this.detail = null;
        return false;
      }
      const id = projected ? `${projection.activeId()}:${projection.centreLongitude?.() || 0}` : 'equirect';
      const key = [id, width, height, view.x0, view.y0, view.x1, view.y1,
        this.grid.w, this.grid.h].join(':');
      if (this.detail?.key === key) return true;
      canvas.width = width;
      canvas.height = height;
      this.detail = separable
        ? this.buildAxes(projected ? projection : null, width, height, key, view)
        : this.buildLut(projection, width, height, key, view);
      // Shore ink about three quarters of a CSS pixel wide, at least one.
      this.detail.coast = Math.max(1, Math.round(COAST_INK_PX * (view.pixelRatio || 1) * shrink));
      this.detailImage = null;
      this.detailMask = null;
      this.detailShare = null;
      this.detailFull = true;
      this.scheduleRender();
      return true;
    }

    /* The window on an equirectangular sheet: per canvas column, the grid
       column left of it, the one right of it and the share between them;
       per canvas row, the same for grid rows; and for each grid row the
       first canvas row it feeds, so a repaint of a few rows is one band. */
    buildAxes(projection, width, height, key, view) {
      const { w, h } = this.grid;
      const ca = new Int32Array(width);
      const cb = new Int32Array(width);
      const tx = new Float32Array(width);
      const u = new Float32Array(width);
      for (let x = 0; x < width; x += 1) {
        const fx = view.x0 + (x + 0.5) / width * (view.x1 - view.x0);
        const lon = projection ? projection.activeFromFraction(fx, 0.5)?.lon ?? 0 : fx * 360 - 180;
        let column = ((lon + 180) % 360 + 360) % 360 / 360 * w - 0.5;
        if (column < 0) column += w;
        const c0 = Math.floor(column);
        ca[x] = c0 % w;
        cb[x] = (c0 + 1) % w;
        tx[x] = column - c0;
        u[x] = column;
      }
      const ra = new Int32Array(height);
      const rb = new Int32Array(height);
      const ty = new Float32Array(height);
      const v = new Float32Array(height);
      for (let y = 0; y < height; y += 1) {
        const fy = view.y0 + (y + 0.5) / height * (view.y1 - view.y0);
        const row = Math.min(h - 1, Math.max(0, fy * h - 0.5));
        const top = Math.min(h - 1, Math.floor(row));
        ra[y] = top;
        rb[y] = top + 1 < h ? top + 1 : top;
        ty[y] = row - top;
        v[y] = row;
      }
      // rowStart[r]: the first canvas row fed from grid row r or below it.
      const rowStart = new Int32Array(h + 1);
      let y = 0;
      for (let r = 0; r <= h; r += 1) {
        while (y < height && ra[y] < r) y += 1;
        rowStart[r] = y;
      }
      return { key, separable: true, width, height, ca, cb, tx, u, ra, rb, ty, v, rowStart };
    }

    /* Each canvas pixel remembers where it falls between four grid cells, so
       the terrain is sampled bilinearly: a 720-cell grid drawn 1,600 pixels
       wide reads as ground, not as a mosaic of squares. `view` is the part
       of the plate the canvas covers, the whole of it unless given. */
    buildLut(projection, width, height, key, view = { x0: 0, y0: 0, x1: 1, y1: 1 }) {
      const { grid } = this;
      const u = new Float32Array(width * height).fill(-1);
      const v = new Float32Array(width * height);
      const cells = new Int32Array(width * height).fill(-1);
      const counts = new Int32Array(grid.size + 1);
      const spanX = view.x1 - view.x0;
      const spanY = view.y1 - view.y0;
      for (let y = 0; y < height; y += 1) {
        const fy = view.y0 + (y + 0.5) / height * spanY;
        for (let x = 0; x < width; x += 1) {
          const point = projection.activeFromFraction(view.x0 + (x + 0.5) / width * spanX, fy);
          if (!point) continue;
          const p = y * width + x;
          const lon = ((point.lon + 180) % 360 + 360) % 360;
          const column = lon / 360 * grid.w - 0.5;
          const row = Math.min(grid.h - 1, Math.max(0, (90 - point.lat) / 180 * grid.h - 0.5));
          u[p] = column < 0 ? column + grid.w : column;
          v[p] = row;
          const r0 = Math.min(grid.h - 1, Math.floor(row));
          const cell = r0 * grid.w + Math.min(grid.w - 1, Math.floor(u[p]));
          cells[p] = cell;
          counts[cell + 1] += 1;
        }
      }
      // Pixels bucketed by the upper-left grid cell that feeds them, row by
      // row, so a repaint of a few rows -- or of a box of them -- touches
      // only their pixels (markDirty pads a row and two columns).
      for (let i = 0; i < grid.size; i += 1) counts[i + 1] += counts[i];
      const byRow = new Int32Array(counts[grid.size]);
      const cursor = counts.slice(0, grid.size);
      for (let p = 0; p < cells.length; p += 1) {
        if (cells[p] < 0) continue;
        byRow[cursor[cells[p]]++] = p;
      }
      const rowStart = new Int32Array(grid.h + 1);
      for (let r = 0; r <= grid.h; r += 1) rowStart[r] = counts[r * grid.w];
      return { key, identity: false, width, height, u, v, rowStart, cellStart: counts, byRow };
    }

    /** The runs of lookup entries [start, end, start, end, ...] fed by grid
        rows r0..r1 and, given c0..c1, only by those columns. */
    lookupRuns(lut, r0, r1, c0, c1) {
      if (c0 < 0) return [lut.rowStart[r0], lut.rowStart[r1 + 1]];
      const w = this.grid.w;
      const runs = [];
      for (let r = r0; r <= r1; r += 1) {
        runs.push(lut.cellStart[r * w + c0], lut.cellStart[r * w + c1 + 1]);
      }
      return runs;
    }

    render() {
      const canvas = this.canvas;
      if (!canvas || !this.grid || !this.lut || !(this.dirty || this.detailFull)) return;
      const context = canvas.getContext('2d');
      if (!context) return;
      if (this.view === 'off') {
        this.dirty = null;
        this.detailFull = false;
        this.clearCanvas();
        return;
      }
      if (this.dirty) {
        const [r0, r1, c0, c1] = this.dirty;
        this.dirty = null;
        this.colourRows(r0, r1, c0, c1);
        this.paintPlate(context, r0, r1, c0, c1);
        if (this.detail && !this.detailFull) this.paintDetail(r0, r1, c0, c1);
      }
      if (this.detail && this.detailFull) {
        this.detailFull = false;
        this.paintDetail(0, this.grid.h - 1);
      }
      this.onPaint();
    }

    /** Repaint the whole-plate canvas for grid rows r0..r1 (and, given
        c0..c1, only by those columns). */
    paintPlate(context, r0, r1, c0 = -1, c1 = -1) {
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
      const box = this.paintPixels(r0, r1, c0, c1);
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

    paintPixels(r0, r1, first = -1, last = -1) {
      const lut = this.lut;
      const data = this.image.data;
      const colour = this.colour;
      const { w, h } = this.grid;
      let x0 = Infinity; let y0 = Infinity; let x1 = -1; let y1 = -1;
      const runs = this.lookupRuns(lut, r0, r1, first, last);
      for (let run = 0; run < runs.length; run += 2) {
        for (let k = runs[run]; k < runs[run + 1]; k += 1) {
          const p = lut.byRow[k];
          const cu = lut.u[p];
          const c0 = Math.floor(cu);
          const cv = lut.v[p];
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
      }
      return x1 >= 0 ? [x0, y0, x1, y1] : null;
    }

    /** Repaint the window pixels fed by grid rows r0..r1 (and, given
        c0..c1, only by those columns): shaded per pixel, then finished with
        shore ink where land meets the sea and the woodland hatch, in the
        order the cells are coloured in. */
    paintDetail(r0, r1, c0 = -1, c1 = -1) {
      const detail = this.detail;
      const context = this.detailCanvas?.getContext?.('2d');
      if (!detail || !context || !this.cells) return;
      const { width, height } = detail;
      if (!this.detailImage || this.detailImage.width !== width || this.detailImage.height !== height) {
        this.detailImage = context.createImageData(width, height);
        this.detailMask = new Uint8Array(width * height);
        r0 = 0;
        r1 = this.grid.h - 1;
        c0 = -1;
      }
      const boxed = c0 >= 0;
      const ink = this.view !== 'change';
      const woodland = !this.before && Boolean(this.woodland || this.woodlandStroke());
      if (ink && woodland && this.detailShare?.length !== width * height) {
        this.detailShare = new Float32Array(width * height);
      }
      const shade = this.pixelShader();
      const finish = ink ? this.pixelFinisher(woodland) : null;
      const { w, h } = this.grid;
      if (detail.separable) {
        const { ca, cb, tx, u, ra, rb, ty, v, rowStart } = detail;
        // The runs of canvas columns the box feeds: one, or two when the
        // window spans the seam.
        const runs = [];
        if (!boxed) runs.push(0, width);
        else {
          for (let x = 0; x < width; x += 1) {
            if (ca[x] < c0 || ca[x] > c1) continue;
            if (runs.length && runs[runs.length - 1] === x) runs[runs.length - 1] = x + 1;
            else runs.push(x, x + 1);
          }
        }
        const y0 = rowStart[r0];
        const y1 = rowStart[r1 + 1];
        for (let y = y0; y < y1; y += 1) {
          const top = ra[y] * w;
          const bottom = rb[y] * w;
          const row = y * width;
          for (let run = 0; run < runs.length; run += 2) {
            for (let x = runs[run]; x < runs[run + 1]; x += 1) {
              shade(row + x, top + ca[x], top + cb[x], bottom + ca[x], bottom + cb[x], tx[x], ty[y], u[x], v[y]);
            }
          }
        }
        if (finish) {
          for (let y = y0; y < y1; y += 1) {
            for (let run = 0; run < runs.length; run += 2) {
              for (let x = runs[run]; x < runs[run + 1]; x += 1) finish(y * width + x, x, y, u[x], v[y]);
            }
          }
        }
      } else {
        const { u, v, byRow } = detail;
        const runs = this.lookupRuns(detail, r0, r1, c0, c1);
        for (let run = 0; run < runs.length; run += 2) {
          for (let k = runs[run]; k < runs[run + 1]; k += 1) {
            const p = byRow[k];
            const cu = u[p];
            const left = Math.floor(cu);
            const ca = left % w;
            const cv = v[p];
            const top = Math.floor(cv);
            const bottom = top + 1 < h ? top + 1 : top;
            const cb = (left + 1) % w;
            shade(p, top * w + ca, top * w + cb, bottom * w + ca, bottom * w + cb,
              cu - left, cv - top, cu, cv);
          }
        }
        if (finish) {
          for (let run = 0; run < runs.length; run += 2) {
            for (let k = runs[run]; k < runs[run + 1]; k += 1) {
              const p = byRow[k];
              const x = p % width;
              finish(p, x, (p - x) / width, u[p], v[p]);
            }
          }
        }
      }
      // Off the sheet of a shaped projection the pixels are never written
      // and stay clear.
      context.putImageData(this.detailImage, 0, 0);
    }

    /** A function shading one window pixel from its four cells (a above
        left, b above right, c below left, d below right), its place between
        them (tx, ty) and its grid coordinates (u, v). The height and the
        slope are sampled between the cells, then coloured and lit per pixel
        through the ramps and the sun the cells use, as the server lights a
        sharp tile. Over the map (the Change view) the woodland hatch is laid
        here; on the terrain it waits for the shore ink (pixelFinisher). */
    pixelShader() {
      const field = this.displayField();
      const saved = this.saved;
      const { gx, gy, lowWet, share } = this.cells;
      const data = this.detailImage.data;
      const mask = this.detailMask;
      const change = this.view === 'change';
      const woodland = !this.before && Boolean(this.woodland || this.woodlandStroke());
      const painted = woodland && !change ? this.detailShare : null;
      const period = Math.max(4, Math.round(this.grid.w / 240));
      const band = Math.max(2, Math.round(period / 2));
      return (p, a, b, c, d, tx, ty, u, v) => {
        const wa = (1 - tx) * (1 - ty);
        const wb = tx * (1 - ty);
        const wc = (1 - tx) * ty;
        const wd = tx * ty;
        const height = field[a] * wa + field[b] * wb + field[c] * wc + field[d] * wd;
        const o = p * 4;
        mask[p] = 0;
        if (change) {
          const delta = height - (saved[a] * wa + saved[b] * wb + saved[c] * wc + saved[d] * wd);
          const magnitude = Math.abs(delta);
          if (magnitude <= CHANGE_EPSILON_M) data[o + 3] = 0;
          else {
            const t = Math.min(1, Math.sqrt(magnitude / 1500));
            if (delta > 0) { data[o] = 240; data[o + 1] = 151; data[o + 2] = 65; }
            else { data[o] = 64; data[o + 1] = 178; data[o + 2] = 224; }
            data[o + 3] = 60 + 170 * t;
          }
          if (woodland && height > 0) {
            const reach = share[a] * wa + share[b] * wb + share[c] * wc + share[d] * wd;
            this.hatchWoodland(data, o, reach, u + v, v - u, period, band, true);
          }
          if (height > 0 && !this.before) this.tintBiome(data, o, this.biomeAt(a));
          return;
        }
        // Ground at or under the datum is sea, or a dry hollow, as the
        // nearest such cell says (seaWater, the saved hollows).
        let wet = false;
        if (height <= 0) {
          let weight = -1;
          let code = 0;
          if (field[a] <= 0 && wa > weight) { weight = wa; code = lowWet[a]; }
          if (field[b] <= 0 && wb > weight) { weight = wb; code = lowWet[b]; }
          if (field[c] <= 0 && wc > weight) { weight = wc; code = lowWet[c]; }
          if (field[d] <= 0 && wd > weight) { weight = wd; code = lowWet[d]; }
          wet = code === 1;
        }
        const sx = gx[a] * wa + gx[b] * wb + gx[c] * wc + gx[d] * wd;
        const sy = gy[a] * wa + gy[b] * wb + gy[c] * wc + gy[d] * wd;
        let lit = (SUN_SIN + SUN_COS * (SUN_SIN_AZ * sy - SUN_COS_AZ * sx))
          / Math.sqrt(1 + sx * sx + sy * sy);
        lit = lit < 0 ? 0 : lit > 1 ? 1 : lit;
        const land = !wet;
        const ramp = land ? LAND_RAMP : SEA_RAMP;
        const k = rampIndex(ramp, height);
        const tone = land && height < 0 ? BELOW_SEA_LAND : null;
        let factor = land ? (lit - 0.5) * 0.75 + 1 : (lit - 0.5) * 0.35 + 1;
        factor = land ? Math.min(1.4, Math.max(0.4, factor)) : Math.min(1.2, Math.max(0.7, factor));
        data[o] = (tone ? tone[0] : ramp.table[k]) * factor;
        data[o + 1] = (tone ? tone[1] : ramp.table[k + 1]) * factor;
        data[o + 2] = (tone ? tone[2] : ramp.table[k + 2]) * factor;
        // Terrain opacity interpolates across cells. Woodland is applied
        // after the pixel has been identified as land or water.
        const alpha = this.cells.reliefAlpha;
        data[o + 3] = alpha[a] * wa + alpha[b] * wb + alpha[c] * wc + alpha[d] * wd;
        if (wet) mask[p] = 1;
        if (painted) painted[p] = wet ? 0 : share[a] * wa + share[b] * wb + share[c] * wc + share[d] * wd;
        if (land && !this.before) this.tintBiome(data, o, this.biomeAt(a));
      };
    }

    /** A function finishing one land pixel of the window at (x, y), grid
        coordinates (u, v): darker where the sea is within the shore ink's
        width, as a coastal cell is darkened, then the woodland hatch. */
    pixelFinisher(woodland) {
      const mask = this.detailMask;
      const data = this.detailImage.data;
      const painted = woodland ? this.detailShare : null;
      const { width, height, coast } = this.detail;
      const period = Math.max(4, Math.round(this.grid.w / 240));
      const band = Math.max(2, Math.round(period / 2));
      return (p, x, y, u, v) => {
        if (mask[p] !== 0) return;
        const o = p * 4;
        for (let step = 1; step <= coast; step += 1) {
          if ((x >= step && mask[p - step] === 1) || (x + step < width && mask[p + step] === 1)
              || (y >= step && mask[p - step * width] === 1)
              || (y + step < height && mask[p + step * width] === 1)) {
            data[o] = data[o] * 0.65 + 14;
            data[o + 1] = data[o + 1] * 0.65 + 10.5;
            data[o + 2] = data[o + 2] * 0.65 + 7;
            break;
          }
        }
        if (painted) this.hatchWoodland(data, o, painted[p], u + v, v - u, period, band, false);
      };
    }
  }

  function unionSpan(a, b) {
    if (!a) return b ? [b[0], b[1]] : null;
    if (!b) return [a[0], a[1]];
    return [Math.min(a[0], b[0]), Math.max(a[1], b[1])];
  }

  /* The ramps and the sun the cells are shaded with, for the fine patch
     over edited ground (sculpt-fine-patch.js), so it reads as the same map. */
  const palette = Object.freeze({
    LAND_RAMP, SEA_RAMP, BELOW_SEA_LAND, rampIndex, HILLSHADE_EXAGGERATION,
    SUN_SIN, SUN_COS, SUN_SIN_AZ, SUN_COS_AZ,
  });

  return { LiveSculpt, decodeField, seaWater, LAND_STOPS, SEA_STOPS, BELOW_SEA_LAND, WOODLAND_MIN_REACH, palette };
}));
