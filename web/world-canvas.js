/* CartoVox blank canvas: an empty ocean the author raises land out of.

   The drawing is a heightfield, not a picture. Land, Water, Raise, Lower,
   Smooth and Flatten brushes edit one Float32 surface whose sea level sits at
   0.5, and "Use this drawing" hands that surface to the import workshop as a
   grayscale PNG. From there it is read, previewed, confirmed and simulated
   exactly like an uploaded heightmap, so the provenance, the coastline check
   and every downstream stage are shared rather than duplicated. */
(function attachAtlasWorldCanvas(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvas = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldCanvasModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    const CANVAS_WIDTH = 1024;
    const CANVAS_HEIGHT = 512;
    /** The exported heightfield's sea level. Fixed, so a drawing never
        depends on whatever sea-level fraction a preset happens to carry. */
    const SEA_LEVEL = 0.5;
    /** Open ocean floor, and the lowland the Land brush raises it to. */
    const OCEAN_LEVEL = 0.30;
    const LAND_LEVEL = 0.58;
    const ABYSS_LEVEL = 0.12;
    /** How much one full-strength Raise or Lower dab moves the surface.
        Dabs along a stroke overlap about nine deep, so one pass at full
        strength adds roughly 0.1: lowland to hills, and mountains after
        three or four passes over the same ground. */
    const RELIEF_STEP = 0.012;
    const MIN_ZOOM = 0.1;
    const MAX_ZOOM = 24;
    const HISTORY_LIMIT = 24;
    const DRAFT_KEY = 'cartovox.worldCanvasDraft';
    const DRAFT_VERSION = 4;
    const MAX_RANGES = 48;
    const MAX_REGIONS = 64;
    const MAX_REGION_POINTS = 400;
    const HANDLE_PX = 7;
    const MIDPOINT_PX = 6;
    const DRAFT_DELAY_MS = 1200;
    const MIN_LAND_SHARE = 0.005;
    const MAX_LAND_SHARE = 0.995;
    /** A drawn river is carved this wide (canvas pixels) and this deep
        (surface units, about 130 m at the default 6.5 km range) below the
        running minimum of the ground it crosses, so the channel only ever
        descends and the hydrology solver has a lowest path to follow. */
    const RIVER_WIDTH_PX = 3;
    const RIVER_DEPTH = 0.02;
    const RIVER_FALL_PER_PX = 0.00015;
    const RIVER_HIT_PX = 7;
    const LABEL_HIT_PX = 14;
    const MAX_RIVERS = 64;
    const MAX_RIVER_POINTS = 500;
    const MAX_LABELS = 200;
    const MAX_LABEL_CHARS = 80;

    const TOOLS = Object.freeze({
      land: Object.freeze({
        label: 'Land', key: '1',
        hint: 'Raise open ocean into lowland. Drag to paint continents; edges become shelves and beaches.',
      }),
      water: Object.freeze({
        label: 'Water', key: '2',
        hint: 'Return land to open ocean. Cut seas, bays, straits and lakes.',
      }),
      raise: Object.freeze({
        label: 'Raise', key: '3',
        hint: 'Build hills and mountains. Keep painting the same place to go higher.',
      }),
      lower: Object.freeze({
        label: 'Lower', key: '4',
        hint: 'Carve valleys and basins. Lowered ground below sea level becomes water.',
      }),
      smooth: Object.freeze({
        label: 'Smooth', key: '5',
        hint: 'Soften relief toward its surroundings.',
      }),
      flatten: Object.freeze({
        label: 'Flatten', key: '6',
        hint: 'Level ground to the height where the stroke began: plateaus, plains and shelves.',
      }),
      mountains: Object.freeze({
        label: 'Mountains', key: 'u',
        hint: 'Paint rugged, ridged high ground: ranges, hills and badlands in one motion. Keep painting to build them higher.',
      }),
      roughen: Object.freeze({
        label: 'Roughen', key: 'y',
        hint: 'Break up smooth ground into knolls and hollows without moving the landform.',
      }),
      river: Object.freeze({
        label: 'River', key: '7',
        hint: 'Click or drag from source to sea; Enter or double-click finishes and carves a valley the simulation routes water along. Click a river to select it, Delete removes the line (Undo also restores the ground).',
      }),
      islands: Object.freeze({
        label: 'Islands', key: 'i',
        hint: 'Scatter islets under the brush: click for a few, drag for a chain. Islets that touch grow into one island. Size sets the spread, strength how many and how high, Rough edge how ragged their coasts are.',
      }),
      range: Object.freeze({
        label: 'Range', key: 'm',
        hint: 'Draw the spine of a mountain range: click for bends, drag for detail; Enter or a double-click raises it. Brush size is its breadth, strength its height.',
      }),
      outline: Object.freeze({
        label: 'Outline', key: '9',
        hint: 'Trace a coast: click for corners, drag for detail; Enter, a double-click, or clicking the first point closes it. Draw as many as you like, then fill them all with land, or cut them as water.',
      }),
      label: Object.freeze({
        label: 'Label', key: '8',
        hint: 'Click to name a place, region, sea, range, river or landmark. Drag a label to move it; click one to edit or delete it.',
      }),
      forest: Object.freeze({ label: 'Forest', key: 'f', cover: 'forest',
        hint: 'Paint forest over land. The climate is steered wetter here and the canopy closes; nothing is forced.' }),
      grassland: Object.freeze({ label: 'Grassland', key: 'g', cover: 'grassland',
        hint: 'Paint grassland and farmland over land: open country the settlement model favours.' }),
      desert: Object.freeze({ label: 'Desert', key: 'd', cover: 'desert',
        hint: 'Paint desert and steppe. Rainfall is steered drier here, never below the bounds the model keeps.' }),
      wetland: Object.freeze({ label: 'Wetland', key: 'w', cover: 'wetland',
        hint: 'Paint wetland. The climate picks the kind: bog where it is cool and wet, swamp forest where summers are hot, marsh elsewhere.' }),
      tundra: Object.freeze({ label: 'Tundra', key: 't', cover: 'tundra',
        hint: 'Paint tundra and cold steppe: the temperature is steered colder here.' }),
      ice: Object.freeze({ label: 'Ice', key: 'n', cover: 'ice',
        hint: 'Paint ice and snow: cold, and sitting on higher ground.' }),
      uncover: Object.freeze({ label: 'Clear cover', key: 'x', cover: null,
        hint: 'Erase painted cover so the simulation decides what grows here.' }),
      realm: Object.freeze({
        label: 'Realm', key: 'k',
        hint: 'Draw a kingdom\'s border: click for corners, drag for detail; Enter, a double-click, or clicking the first point closes it. Land inside belongs to that realm at the default full border strength; enclosed water is ignored.',
      }),
      city: Object.freeze({
        label: 'City', key: 'c',
        hint: 'Click to place a capital or town and name it. A capital anchors its realm\'s homeland; every name is locked in the nation brief. Drag to move, click to edit.',
      }),
      road: Object.freeze({
        label: 'Road', key: 'r',
        hint: 'Draw a road: click or drag, Enter or double-click finishes. Roads are yours: each is built as drawn, not solved, and joins the towns at its ends. The Sculptor can remove or redraw it later.',
      }),
      region: Object.freeze({
        label: 'Region', key: 'b',
        hint: 'Outline a region of cover: click for corners, drag for detail; Enter, a double-click, or the first point closes it. It takes the cover chosen beside it, and can be moved and reshaped later.',
      }),
    });
    const TOOL_IDS = Object.freeze(Object.keys(TOOLS));
    const COVER_TOOLS = Object.freeze(['forest', 'grassland', 'desert', 'wetland', 'tundra', 'ice']);
    const COVER_TOOL_IDS = Object.freeze([...COVER_TOOLS, 'uncover']);
    /* The rail: one group per kind of work, each tool in exactly one. */
    const TOOL_GROUPS = Object.freeze({
      pan: 'navigate', land: 'land', water: 'land', islands: 'land', outline: 'land',
      raise: 'relief', lower: 'relief', smooth: 'relief', flatten: 'relief', range: 'relief',
      mountains: 'relief', roughen: 'relief',
      forest: 'cover', grassland: 'cover', desert: 'cover', wetland: 'cover', tundra: 'cover',
      ice: 'cover', uncover: 'cover', region: 'cover', river: 'water', realm: 'territory', city: 'territory',
      road: 'territory', label: 'annotate',
    });
    const RAIL_GROUPS = Object.freeze(['navigate', 'land', 'relief', 'cover', 'water',
      'territory', 'annotate', 'world', 'reference']);
    /* Tints match the class colours the import reader uses, so a painted
       forest on the canvas and a read forest on a map look alike. */
    const COVER_COLOURS = Object.freeze({
      forest: [40, 110, 58], grassland: [150, 186, 88], desert: [222, 186, 110],
      wetland: [72, 150, 140], tundra: [172, 186, 176], ice: [236, 244, 250],
    });
    const COVER_NONE = 255;
    const REALM_PALETTE = Object.freeze([
      '#e4b85f', '#7fb7e6', '#d97b6c', '#8fd66a', '#c78be0', '#f2a25a',
      '#6ccbc1', '#e07aa6', '#b8b06a', '#8c9ce6',
    ]);
    const MAX_REALMS = 24;
    const MAX_REALM_POINTS = 400;
    const MAX_CITIES = 160;
    const MAX_ROADS = 64;
    const MAX_ROAD_POINTS = 500;
    const CITY_KINDS = Object.freeze({ capital: 'Capital', town: 'Town' });
    const MAX_OUTLINES = 64;
    /* How close (in screen pixels) a range's end must come to another range
       to snap onto it and join. */
    const RANGE_SNAP_PX = 14;
    const MAX_RANGE_POINTS = 400;
    const CANVAS_SIZES = Object.freeze({
      '1024x512': Object.freeze([1024, 512]),
      '2048x1024': Object.freeze([2048, 1024]),
      '3072x1536': Object.freeze([3072, 1536]),
    });
    const MAX_OUTLINE_POINTS = 600;
    /* The HD region: the visible patch of the canvas refined into a working
       grid this large at most, at this many cells per canvas cell at most. */
    const HD_MAX_WIDTH = 2048;
    const HD_MAX_HEIGHT = 1024;
    const HD_MAX_FACTOR = 8;
    const HD_MIN_SIDE = 24;

    /* --- brush size ------------------------------------------------------
       A brush is chosen on a ratio scale, not a linear one. Going from 4 to 8
       is a different brush; going from 180 to 184 is the same brush. The
       slider used to run from 3 to a fifth of the canvas width, linearly,
       across 76 pixels of track: 3..205 on the standard canvas, so a pixel of
       travel was worth about three radius units and, at the sizes anyone
       actually draws a coastline with, one pixel of the hand doubled the
       brush. The bracket keys have always stepped by a constant *ratio*
       (x1.25); the slider now agrees with them, so a pixel of travel is worth
       the same proportion of the brush wherever it is grabbed.

       The top is cut to half of what it was. A 205 px radius painted a circle
       410 px across on a 1024x512 canvas -- two fifths of the world in one
       dab -- so the upper half of the track produced results nobody could
       aim, and every pixel spent crossing it was a pixel stolen from the
       sizes below. The ceiling stays a share of the canvas rather than a
       fixed number, because the HD region doubles the grid under the same
       brush; it is a share of the *height* because that is the scarcer
       dimension of a 2:1 sheet. */
    const BRUSH_MIN_RADIUS = 3;
    const BRUSH_MAX_HEIGHT_SHARE = 0.2;
    /* Enough steps that a step is finer than a pixel of the track, few enough
       that an arrow key still crosses the slider in about the number of
       presses a slider normally takes. Each one is a little under 3% of the
       brush; below about a 30 px brush, rounding to whole pixels is the
       coarser limit of the two, which is the right way round. */
    const BRUSH_SLIDER_STEPS = 120;

    function brushMaxRadius(height) {
      return Math.max(BRUSH_MIN_RADIUS * 2,
        Math.round((Number(height) || CANVAS_HEIGHT) * BRUSH_MAX_HEIGHT_SHARE));
    }

    function clampRadius(radius, height) {
      return Math.max(BRUSH_MIN_RADIUS, Math.min(brushMaxRadius(height),
        Math.round(Number(radius) || BRUSH_MIN_RADIUS)));
    }

    /** Slider position (0..BRUSH_SLIDER_STEPS) -> brush radius in canvas px. */
    function radiusFromSlider(position, height) {
      const top = brushMaxRadius(height);
      const t = Math.min(1, Math.max(0,
        (Number(position) || 0) / BRUSH_SLIDER_STEPS));
      return Math.round(BRUSH_MIN_RADIUS * ((top / BRUSH_MIN_RADIUS) ** t));
    }

    /** The inverse, for putting the thumb where a radius says it belongs. */
    function sliderFromRadius(radius, height) {
      const top = brushMaxRadius(height);
      const value = Math.min(top, Math.max(BRUSH_MIN_RADIUS,
        Number(radius) || BRUSH_MIN_RADIUS));
      const span = Math.log(top / BRUSH_MIN_RADIUS);
      if (!(span > 0)) return 0;
      return Math.round(BRUSH_SLIDER_STEPS
        * Math.log(value / BRUSH_MIN_RADIUS) / span);
    }

    const PAINT_TOOLS = Object.freeze(
      ['land', 'water', 'raise', 'lower', 'smooth', 'flatten', 'mountains', 'roughen']);
    /* The relief brushes can be told to leave one side of the coast alone:
       raise or lower only the land, or only the sea floor, and optionally
       never push a cell across sea level. The land and water brushes cross
       the coast by definition, so the filter is theirs to ignore. */
    const RELIEF_TOOLS = Object.freeze(
      ['raise', 'lower', 'smooth', 'flatten', 'mountains', 'roughen']);
    /* Alt inverts the tools that have an opposite. */
    const INVERSE_TOOLS = Object.freeze({
      land: 'water', water: 'land', raise: 'lower', lower: 'raise',
    });
    const LABEL_KINDS = Object.freeze({
      place: Object.freeze({ label: 'Place', size: 13, weight: 600, italic: false,
        upper: false, family: 'Inter, system-ui, sans-serif', colour: '#f4ecd8', dot: true }),
      region: Object.freeze({ label: 'Region or realm', size: 16, weight: 700, italic: false,
        upper: true, family: 'Cinzel, Georgia, serif', colour: '#f7e6b0', dot: false }),
      water: Object.freeze({ label: 'Sea or lake', size: 13, weight: 500, italic: true,
        upper: false, family: 'Newsreader, Georgia, serif', colour: '#bfe3ff', dot: false }),
      range: Object.freeze({ label: 'Mountains', size: 13, weight: 600, italic: false,
        upper: true, family: 'Cinzel, Georgia, serif', colour: '#e9d4b4', dot: false }),
      river: Object.freeze({ label: 'River', size: 11, weight: 500, italic: true,
        upper: false, family: 'Newsreader, Georgia, serif', colour: '#a4d3ff', dot: false }),
      landmark: Object.freeze({ label: 'Landmark', size: 12, weight: 600, italic: false,
        upper: false, family: 'Inter, system-ui, sans-serif', colour: '#f0a48a', dot: true, diamond: true }),
    });
    const LABEL_KIND_IDS = Object.freeze(Object.keys(LABEL_KINDS));

    /* ---- pure surface maths, shared with the node tests ------------------ */

    function clamp01(value) {
      return value < 0 ? 0 : value > 1 ? 1 : value;
    }

    function wrapX(x, width) {
      return ((x % width) + width) % width;
    }

    function createField(width = CANVAS_WIDTH, height = CANVAS_HEIGHT,
                         level = OCEAN_LEVEL) {
      const field = new Float32Array(width * height);
      field.fill(level);
      return field;
    }

    /** Brush weight at a normalised distance from the centre. `hardness` 1
        is a flat disc; 0 fades smoothly from the centre to the rim. */
    function falloff(distance, hardness) {
      if (distance >= 1) return 0;
      const edge = Math.max(0.02, 1 - clamp01(hardness));
      if (distance <= 1 - edge) return 1;
      const u = (1 - distance) / edge;
      return u * u * (3 - 2 * u);
    }

    /** Separable box blur of one region, wrapping across the seam and
        clamping at the poles. Returns the blurred region row-major. */
    function regionBlur(field, width, height, x0, y0, x1, y1, radius) {
      const columns = x1 - x0 + 1;
      const rows = y1 - y0 + 1;
      const k = Math.max(1, Math.round(radius));
      const horizontal = new Float32Array(columns * rows);
      for (let row = 0; row < rows; row += 1) {
        const y = Math.min(height - 1, Math.max(0, y0 + row));
        for (let column = 0; column < columns; column += 1) {
          let total = 0;
          for (let dx = -k; dx <= k; dx += 1) {
            total += field[y * width + wrapX(x0 + column + dx, width)];
          }
          horizontal[row * columns + column] = total / (2 * k + 1);
        }
      }
      const blurred = new Float32Array(columns * rows);
      for (let row = 0; row < rows; row += 1) {
        for (let column = 0; column < columns; column += 1) {
          let total = 0;
          for (let dy = -k; dy <= k; dy += 1) {
            const sample = Math.min(rows - 1, Math.max(0, row + dy));
            total += horizontal[sample * columns + column];
          }
          blurred[row * columns + column] = total / (2 * k + 1);
        }
      }
      return blurred;
    }

    /** One dab of the brush. Mutates `field`; returns the dirty rectangle
        (inclusive, in canvas pixels, x possibly outside 0..width-1 where the
        dab crosses the seam).

        `affect` ('all' | 'land' | 'water') and `keepCoast` restrict the
        relief brushes; `rough` (0..1) frays the brush's edge with noise
        anchored to the canvas, so a stroke of dabs shares one ragged coast
        instead of every dab being its own clean circle. */
    function stamp(field, width, height, brush) {
      const tool = (PAINT_TOOLS.includes(brush.tool) || brush.tool === 'carve')
        ? brush.tool : 'land';
      const radius = Math.max(0.5, Number(brush.radius) || 1);
      const strength = clamp01(Number(brush.strength ?? 1));
      const hardness = clamp01(Number(brush.hardness ?? 0.5));
      const rough = clamp01(Number(brush.rough ?? 0));
      const relief = RELIEF_TOOLS.includes(tool);
      const affect = relief && ['land', 'water'].includes(brush.affect) ? brush.affect : 'all';
      const keepCoast = relief && Boolean(brush.keepCoast);
      const noiseSeed = (Number(brush.seed) || 1) >>> 0;
      const cx = Number(brush.x) || 0;
      const cy = Number(brush.y) || 0;
      // A frayed edge reaches a little past the nominal rim.
      const reach = radius * (1 + rough * 0.45);
      const y0 = Math.max(0, Math.floor(cy - reach));
      const y1 = Math.min(height - 1, Math.ceil(cy + reach));
      const x0 = Math.floor(cx - reach);
      const x1 = Math.ceil(cx + reach);
      if (y1 < y0) return { x0, y0, x1, y1, changed: false };
      const columns = x1 - x0 + 1;
      const blurred = tool === 'smooth'
        ? regionBlur(field, width, height, x0, y0, x1, y1,
          Math.max(1, radius / 5))
        : null;
      const target = clamp01(Number(brush.target ?? LAND_LEVEL));
      const wrap = brush.wrap !== false;
      // Noise scales follow the brush: ragged edges a fraction of its size,
      // mountain grain a little finer than the brush itself.
      const edgeScale = Math.max(2, radius * 0.45);
      const grainScale = Math.max(2.5, radius * 0.38);
      const period = Math.max(1, Math.round(width / edgeScale));
      let changed = false;
      for (let py = y0; py <= y1; py += 1) {
        const dy = py + 0.5 - cy;
        for (let px = x0; px <= x1; px += 1) {
          if (!wrap && (px < 0 || px >= width)) continue;
          const dx = px + 0.5 - cx;
          let distance = Math.hypot(dx, dy) / radius;
          const column = wrap ? wrapX(px, width) : px;
          if (rough > 0) {
            const u = column / edgeScale;
            const v = py / edgeScale;
            const n = valueNoise(u, v, period, noiseSeed + 7) * 0.65
              + valueNoise(u * 2.7, v * 2.7, period * 3, noiseSeed + 13) * 0.35;
            distance += rough * (n - 0.5) * 0.9;
          }
          const weight = falloff(distance, hardness);
          if (weight <= 0) continue;
          const amount = weight * strength;
          const index = py * width + column;
          const value = field[index];
          if (affect === 'land' && value < SEA_LEVEL) continue;
          if (affect === 'water' && value >= SEA_LEVEL) continue;
          let next = value;
          if (tool === 'land') {
            if (value < LAND_LEVEL) {
              next = value + (LAND_LEVEL - value) * Math.min(1, amount * 1.6);
            }
          } else if (tool === 'water') {
            if (value > OCEAN_LEVEL) {
              next = value - (value - OCEAN_LEVEL) * Math.min(1, amount * 1.6);
            }
          } else if (tool === 'raise') {
            next = value + amount * RELIEF_STEP;
          } else if (tool === 'lower') {
            next = value - amount * RELIEF_STEP;
          } else if (tool === 'smooth') {
            const mean = blurred[(py - y0) * columns + (px - x0)];
            next = value + (mean - value) * Math.min(1, amount);
          } else if (tool === 'flatten') {
            next = value + (target - value) * Math.min(1, amount);
          } else if (tool === 'carve') {
            if (value > target) next = value - (value - target) * Math.min(1, amount);
          } else if (tool === 'mountains' || tool === 'roughen') {
            const u = column / grainScale;
            const v = py / grainScale;
            const grainPeriod = Math.max(1, Math.round(width / grainScale));
            if (tool === 'mountains') {
              // Ridged: sharp crests where the noise crosses its middle.
              const a = 1 - Math.abs(valueNoise(u, v, grainPeriod, noiseSeed + 31) * 2 - 1);
              const b = 1 - Math.abs(valueNoise(u * 2.3, v * 2.3, grainPeriod * 2, noiseSeed + 37) * 2 - 1);
              const ridge = a * a * 0.7 + b * b * 0.3;
              next = value + amount * RELIEF_STEP * (0.35 + 2.4 * ridge);
            } else {
              const n = valueNoise(u * 1.6, v * 1.6, grainPeriod * 2, noiseSeed + 41) * 0.6
                + valueNoise(u * 4.1, v * 4.1, grainPeriod * 5, noiseSeed + 43) * 0.4;
              next = value + amount * RELIEF_STEP * 1.6 * (n - 0.5) * 2;
            }
          }
          if (keepCoast) {
            next = value >= SEA_LEVEL ? Math.max(next, SEA_LEVEL + 0.001)
              : Math.min(next, SEA_LEVEL - 0.001);
          }
          // Compare at the surface's own precision: a dab that only moves a
          // value by less than float32 can hold is no change, and must not
          // cost the author an undo step.
          next = Math.fround(clamp01(next));
          if (next !== value) {
            field[index] = next;
            changed = true;
          }
        }
      }
      return { x0, y0, x1, y1, changed };
    }

    /** Dabs along a segment so a fast drag still leaves a continuous stroke. */
    function strokeSegment(field, width, height, from, to, brush) {
      const spacing = Math.max(1, brush.radius * 0.22);
      const distance = Math.hypot(to[0] - from[0], to[1] - from[1]);
      const steps = Math.max(1, Math.ceil(distance / spacing));
      let dirty = null;
      for (let step = 1; step <= steps; step += 1) {
        const t = step / steps;
        const rect = stamp(field, width, height, {
          ...brush,
          x: from[0] + (to[0] - from[0]) * t,
          y: from[1] + (to[1] - from[1]) * t,
        });
        dirty = dirty ? {
          x0: Math.min(dirty.x0, rect.x0), y0: Math.min(dirty.y0, rect.y0),
          x1: Math.max(dirty.x1, rect.x1), y1: Math.max(dirty.y1, rect.y1),
          changed: dirty.changed || rect.changed,
        } : rect;
      }
      return dirty;
    }

    /* ---- rivers and labels ----------------------------------------------- */

    function canvasToGeo(x, y, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      const lon = (wrapX(x, width) / width) * 360 - 180;
      const lat = 90 - (Math.min(height, Math.max(0, y)) / height) * 180;
      return [Math.round(lon * 10000) / 10000, Math.round(lat * 10000) / 10000];
    }

    function sampleField(field, width, height, x, y) {
      const column = wrapX(Math.floor(x), width);
      const row = Math.min(height - 1, Math.max(0, Math.floor(y)));
      return field[row * width + column];
    }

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

    function pointToSegmentDistance(px, py, ax, ay, bx, by) {
      const dx = bx - ax;
      const dy = by - ay;
      const lengthSquared = dx * dx + dy * dy;
      const t = lengthSquared
        ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lengthSquared))
        : 0;
      return Math.hypot(px - (ax + dx * t), py - (ay + dy * t));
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

    /* Even-odd scanline fill of one closed outline into a byte mask. The
       canvas wraps east to west, so x is wrapped rather than clipped. */
    function rasterOutline(points, width, height, mask) {
      const n = points.length;
      if (n < 3) return;
      let minY = height; let maxY = -1;
      for (const point of points) { minY = Math.min(minY, point[1]); maxY = Math.max(maxY, point[1]); }
      const y0 = Math.max(0, Math.floor(minY));
      const y1 = Math.min(height - 1, Math.ceil(maxY));
      const crossings = [];
      for (let py = y0; py <= y1; py += 1) {
        const yc = py + 0.5;
        crossings.length = 0;
        for (let i = 0; i < n; i += 1) {
          const a = points[i];
          const b = points[(i + 1) % n];
          if ((a[1] <= yc && b[1] > yc) || (b[1] <= yc && a[1] > yc)) {
            crossings.push(a[0] + (yc - a[1]) / (b[1] - a[1]) * (b[0] - a[0]));
          }
        }
        crossings.sort((u, v) => u - v);
        for (let c = 0; c + 1 < crossings.length; c += 2) {
          const xs = Math.max(-width, Math.round(crossings[c]));
          const xe = Math.min(2 * width, Math.round(crossings[c + 1]) - 1);
          for (let px = xs; px <= xe; px += 1) mask[py * width + wrapX(px, width)] = 1;
        }
      }
    }

    /* A separable box blur of a mask, wrapping in x, returning 0..1. */
    function blurMask(mask, width, height, radius) {
      const r = Math.max(1, Math.round(radius));
      const tmp = new Float32Array(width * height);
      const out = new Float32Array(width * height);
      const span = 2 * r + 1;
      for (let y = 0; y < height; y += 1) {
        const row = y * width;
        let acc = 0;
        for (let k = -r; k <= r; k += 1) acc += mask[row + wrapX(k, width)];
        for (let x = 0; x < width; x += 1) {
          tmp[row + x] = acc / span;
          acc += mask[row + wrapX(x + r + 1, width)] - mask[row + wrapX(x - r, width)];
        }
      }
      for (let x = 0; x < width; x += 1) {
        let acc = 0;
        for (let k = -r; k <= r; k += 1) acc += tmp[Math.min(height - 1, Math.max(0, k)) * width + x];
        for (let y = 0; y < height; y += 1) {
          out[y * width + x] = acc / span;
          const add = Math.min(height - 1, y + r + 1);
          const drop = Math.max(0, y - r);
          acc += tmp[add * width + x] - tmp[drop * width + x];
        }
      }
      return out;
    }

    /* Fill closed outlines with land, or cut them as water, with the kernel
       the Land and Water brushes use: a soft band hugging the drawn line,
       and nothing beyond it touched. The first version raised a fixed
       16-pixel shelf around every fill and flattened any land near a cut,
       which left a ring no brush ever makes -- "removing land with the
       outline tool leaves marks behind, adding it leaves an extra line". */
    function fillOutlines(field, width, height, outlines, mode = 'land', seed = 1,
                          feather = 2.5) {
      const mask = new Uint8Array(width * height);
      outlines.forEach(outline => rasterOutline(outline.points, width, height, mask));
      const soft = blurMask(mask, width, height, Math.max(1, feather));
      let x0 = width; let y0 = height; let x1 = -1; let y1 = -1; let changed = false;
      // The depth the Water brush returns land to, so a cut reads as the
      // same sea as the ocean beside it rather than a paler patch.
      const waterFloor = OCEAN_LEVEL;
      for (let y = 0; y < height; y += 1) {
        for (let x = 0; x < width; x += 1) {
          const i = y * width + x;
          // The blurred mask is one half on the drawn line. The ramps are
          // offset so that open ocean filled to lowland (or lowland cut to
          // ocean) crosses sea level on the line itself: the coast lands
          // where it was traced, not a feather's width inside it.
          const weight = mode === 'land'
            ? smoothstep(0.1, 0.7, soft[i]) : smoothstep(0.3, 0.9, soft[i]);
          if (weight <= 0) continue;
          const current = field[i];
          let next = current;
          if (mode === 'land') {
            const texture = (valueNoise(x / width * 40, y / height * 20, 40, seed) - 0.5) * 0.05;
            const target = LAND_LEVEL + texture;
            if (current < target) next = current + (target - current) * weight;
          } else if (current > waterFloor) {
            next = current - (current - waterFloor) * weight;
          }
          if (next !== current) {
            field[i] = clamp01(next);
            changed = true;
            if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
          }
        }
      }
      return changed ? { x0, y0, x1, y1, changed } : null;
    }

    /* Break straight coasts into inlets and headlands: fractal noise, spent
       only in the band around sea level so the interior keeps its relief. */
    function roughenCoasts(field, width, height, seed = 1, amount = 12) {
      /* Domain warp: every cell near the shore reads its height from a
         nearby point chosen by low-frequency noise, so the coastline itself
         wanders into inlets and headlands instead of the ground merely
         getting bumpy. Two octaves so bays carry smaller notches. */
      const band = 0.2;
      const source = Float32Array.from(field);
      let changed = false;
      for (let y = 0; y < height; y += 1) {
        for (let x = 0; x < width; x += 1) {
          const i = y * width + x;
          const d = source[i] - SEA_LEVEL;
          if (Math.abs(d) >= band) continue;
          const weight = 1 - Math.abs(d) / band;
          const u = x / width; const v = y / height;
          const dx = (valueNoise(u * 36, v * 18, 36, seed) - 0.5) * 2 * amount
            + (valueNoise(u * 110, v * 55, 110, seed + 5) - 0.5) * amount * 0.6;
          const dy = (valueNoise(u * 36, v * 18 + 0.37, 36, seed + 11) - 0.5) * 2 * amount
            + (valueNoise(u * 110, v * 55 + 0.61, 110, seed + 17) - 0.5) * amount * 0.6;
          const sx = wrapX(Math.round(x + dx * weight), width);
          const sy = Math.min(height - 1, Math.max(0, Math.round(y + dy * weight)));
          const next = source[sy * width + sx];
          if (next !== field[i]) { field[i] = next; changed = true; }
        }
      }
      return changed;
    }

    /* A mountain range along a drawn spine, as uplift over the ground: a
       ridge across it, noise along it for peaks and passes, a low base that
       turns shallow sea along the range into land, and a taper at each free
       end. The ground itself is left alone -- the world is the ground plus
       this -- so every brush still reaches the land under a range, and a
       range drawn out to sea runs down into a submarine ridge and a string
       of islands instead of stamping a disc of land that nothing could
       edit. An end joined onto another range does not taper, so the two
       meet at full height instead of dipping into a notch, and ranges that
       overlap combine by their higher crest, never their sum. */
    const RANGE_BASE = 0.07;
    function raiseRange(layer, width, height, points, options = {}) {
      if (!Array.isArray(points) || points.length < 2) return null;
      const half = Math.max(4, Number(options.halfWidth) || 30);
      const reach = half * 1.9;
      const crest = 0.16 + 0.26 * clamp01(Number(options.strength ?? 0.7));
      const seed = Number(options.seed) || 1;
      const joinStart = Boolean(options.joinStart);
      const joinEnd = Boolean(options.joinEnd);
      const lengths = [0];
      for (let i = 1; i < points.length; i += 1) {
        lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
      }
      const total = lengths[lengths.length - 1] || 1;
      let bx0 = Infinity; let by0 = Infinity; let bx1 = -Infinity; let by1 = -Infinity;
      for (const point of points) {
        bx0 = Math.min(bx0, point[0]); bx1 = Math.max(bx1, point[0]);
        by0 = Math.min(by0, point[1]); by1 = Math.max(by1, point[1]);
      }
      const x0 = Math.floor(bx0 - reach); const x1 = Math.ceil(bx1 + reach);
      const y0 = Math.max(0, Math.floor(by0 - reach)); const y1 = Math.min(height - 1, Math.ceil(by1 + reach));
      let changed = false;
      for (let py = y0; py <= y1; py += 1) {
        for (let px = x0; px <= x1; px += 1) {
          const cx = px + 0.5; const cy = py + 0.5;
          let best = Infinity; let along = 0;
          for (let i = 1; i < points.length; i += 1) {
            const ax = points[i - 1][0]; const ay = points[i - 1][1];
            const dx = points[i][0] - ax; const dy = points[i][1] - ay;
            const len2 = dx * dx + dy * dy || 1;
            const t = Math.max(0, Math.min(1, ((cx - ax) * dx + (cy - ay) * dy) / len2));
            const d = Math.hypot(cx - (ax + dx * t), cy - (ay + dy * t));
            if (d < best) { best = d; along = (lengths[i - 1] + t * Math.sqrt(len2)) / total; }
          }
          if (best > reach) continue;
          const index = py * width + wrapX(px, width);
          const wobble = (valueNoise(px / width * 90, py / height * 45, 90, seed + 3) - 0.5) * half * 0.5;
          const u = clamp01((best + wobble) / half);
          const taper = (joinStart ? 1 : smoothstep(0, 0.1, along))
            * (joinEnd ? 1 : smoothstep(1, 0.9, along));
          const peaks = 0.65 + 0.7 * valueNoise(px / width * 70, py / height * 35, 70, seed);
          const ridge = u < 1 ? Math.pow(1 - u * u, 1.6) * crest * peaks : 0;
          const base = RANGE_BASE * Math.pow(1 - clamp01(best / reach), 1.5);
          const uplift = (ridge + base) * taper;
          if (uplift > layer[index]) { layer[index] = uplift; changed = true; }
        }
      }
      return changed ? { x0, y0, x1, y1, changed } : null;
    }

    /* The nearest point on any existing range spine, when one is within
       `tolerance` canvas pixels -- where a new range's end snaps to join. */
    function rangeSnapPoint(ranges, point, tolerance, except = -1) {
      let best = null;
      let bestDistance = tolerance;
      ranges.forEach((range, index) => {
        if (index === except) return;
        const spine = range.points || [];
        for (let i = 0; i < spine.length; i += 1) {
          const d = Math.hypot(spine[i][0] - point[0], spine[i][1] - point[1]);
          if (d < bestDistance) { bestDistance = d; best = [spine[i][0], spine[i][1]]; }
        }
        for (let i = 1; i < spine.length; i += 1) {
          const [ax, ay] = spine[i - 1];
          const dx = spine[i][0] - ax; const dy = spine[i][1] - ay;
          const len2 = dx * dx + dy * dy;
          if (!len2) continue;
          const t = Math.max(0, Math.min(1, ((point[0] - ax) * dx + (point[1] - ay) * dy) / len2));
          const x = ax + dx * t; const y = ay + dy * t;
          const d = Math.hypot(x - point[0], y - point[1]);
          // A vertex within reach wins over a segment only a little nearer.
          if (d < bestDistance * 0.7) {
            bestDistance = d;
            best = [Math.round(x * 100) / 100, Math.round(y * 100) / 100];
          }
        }
      });
      return best;
    }

    /* Islets scattered inside the brush. Each islet is a mound of "island
       mass" rather than a finished dome: the masses under a stroke add up,
       and the ground is the height that total mass stands for. Two islets
       close together therefore fill the water between them and rise into one
       island, as metaballs do, instead of stacking as a pile of separate
       coins with a channel round each (the tester's "patchy layers").

       The ground already there counts as mass too (islandMassOf inverts the
       same curve), so a new stroke over an old one, or beside a coast, joins
       it seamlessly. The curve saturates at ISLAND_TOP, so painting over the
       same spot again builds low hills, never a tower, and ground already
       above it -- mountains, a raised plateau -- is left exactly as it was.

       `rough` (0..1) frays every islet's coast with noise anchored to the
       canvas: at 0 the islets are smooth ovals, at 1 they are ragged, with
       inlets, headlands and more, smaller islets.

       `options.base` is the field before the stroke began and
       `options.mass` the stroke's running mass; a stroke passes both so its
       dabs never compound. Called without them, one call is its own stroke. */
    const ISLAND_FLOOR = SEA_LEVEL - 0.07;
    const ISLAND_TOP = SEA_LEVEL + 0.14;
    const ISLAND_GAIN = 0.85;
    function islandHeightOf(mass) {
      return ISLAND_FLOOR + (ISLAND_TOP - ISLAND_FLOOR) * (1 - Math.exp(-ISLAND_GAIN * mass));
    }
    function islandMassOf(height) {
      if (!(height > ISLAND_FLOOR)) return 0;
      const f = Math.min(0.995, (height - ISLAND_FLOOR) / (ISLAND_TOP - ISLAND_FLOOR));
      return -Math.log(1 - f) / ISLAND_GAIN;
    }
    function sprinkleIslands(field, width, height, cx, cy, radius, strength, seed, options = {}) {
      const random = mulberry32(seed);
      const rough = clamp01(Number(options.rough ?? 0));
      const wrap = options.wrap !== false;
      const base = options.base || Float32Array.from(field);
      const mass = options.mass || new Float32Array(width * height);
      const power = clamp01(Number(strength ?? 0.7));
      // Rougher brushes scatter more, smaller islets.
      const count = Math.max(1, Math.round((1 + radius / 18) * (0.5 + power) * (1 + rough * 0.8)));
      // Coast noise at the scale of the brush, shared by every islet in it,
      // so neighbouring islets fray along one coherent coastline.
      const edgeScale = Math.max(3, radius * 0.24);
      const period = Math.max(1, Math.round(width / edgeScale));
      const wobble = 0.1 + rough * 0.55;
      const noiseSeed = (Number(options.noiseSeed ?? seed) || 1) >>> 0;
      let bx0 = Infinity; let by0 = Infinity; let bx1 = -Infinity; let by1 = -Infinity;
      for (let k = 0; k < count; k += 1) {
        const angle = random() * Math.PI * 2;
        const distance = Math.sqrt(random()) * radius * 0.85;
        const size = Math.max(2.5, radius * (0.07 + random() * 0.14) * (1 - rough * 0.25));
        // The mound's reach: its coast sits a little past half of it.
        const reach = size * 1.8;
        const amplitude = (0.75 + 0.5 * power) * (0.8 + random() * 0.4);
        // Elongated a little, at a random bearing, so islets are not discs.
        const stretch = 1 + random() * (0.35 + rough * 0.5);
        const bearing = random() * Math.PI;
        const cosB = Math.cos(bearing); const sinB = Math.sin(bearing);
        const ix = cx + Math.cos(angle) * distance;
        const iy = cy + Math.sin(angle) * distance;
        const extent = reach * stretch * (1 + wobble);
        const x0 = Math.floor(ix - extent); const x1 = Math.ceil(ix + extent);
        const y0 = Math.max(0, Math.floor(iy - extent)); const y1 = Math.min(height - 1, Math.ceil(iy + extent));
        for (let py = y0; py <= y1; py += 1) {
          for (let px = x0; px <= x1; px += 1) {
            if (!wrap && (px < 0 || px >= width)) continue;
            const column = wrap ? wrapX(px, width) : px;
            const dx = px + 0.5 - ix; const dy = py + 0.5 - iy;
            const along = (dx * cosB + dy * sinB) / stretch;
            const across = -dx * sinB + dy * cosB;
            let t = Math.hypot(along, across) / reach;
            if (t >= 1 + wobble) continue;
            const u = column / edgeScale; const v = py / edgeScale;
            const n = valueNoise(u, v, period, noiseSeed + 71) * 0.6
              + valueNoise(u * 2.1, v * 2.1, period * 2, noiseSeed + 73) * 0.3
              + valueNoise(u * 4.3, v * 4.3, period * 4, noiseSeed + 79) * 0.1;
            t = Math.max(0, t + wobble * (n - 0.5) * 2);
            if (t >= 1) continue;
            const q = 1 - t * t;
            const index = py * width + column;
            mass[index] += amplitude * q * q;
            if (px < bx0) bx0 = px; if (px > bx1) bx1 = px;
            if (py < by0) by0 = py; if (py > by1) by1 = py;
          }
        }
      }
      if (!Number.isFinite(bx0)) {
        return { x0: Math.floor(cx), y0: Math.floor(cy), x1: Math.floor(cx), y1: Math.floor(cy), changed: false };
      }
      let changed = false;
      for (let py = by0; py <= by1; py += 1) {
        for (let px = bx0; px <= bx1; px += 1) {
          if (!wrap && (px < 0 || px >= width)) continue;
          const index = py * width + (wrap ? wrapX(px, width) : px);
          if (!(mass[index] > 0)) continue;
          const ground = base[index];
          const next = Math.fround(clamp01(Math.max(ground,
            islandHeightOf(islandMassOf(ground) + mass[index]))));
          if (next !== field[index]) {
            field[index] = next;
            changed = true;
          }
        }
      }
      return { x0: bx0, y0: by0, x1: bx1, y1: by1, changed };
    }

    /* Thermal weathering: ground steeper than the talus angle sheds material
       downhill. A few passes turn painted walls into slopes and give ranges
       their foothills, without touching the sea floor. */
    function weatherField(field, width, height, passes = 12, talus = null, rate = 0.6) {
      /* The talus angle is per cell, so it scales with the canvas: a finer
         canvas has gentler steps for the same slope. */
      const slopeLimit = talus == null ? 0.014 * (1024 / Math.max(1, width)) : talus;
      let changed = false;
      const delta = new Float32Array(width * height);
      for (let pass = 0; pass < passes; pass += 1) {
        delta.fill(0);
        for (let y = 0; y < height; y += 1) {
          for (let x = 0; x < width; x += 1) {
            const i = y * width + x;
            const h = field[i];
            if (h <= SEA_LEVEL - 0.02) continue;
            let lowest = h; let target = -1;
            const neighbours = [
              y > 0 ? i - width : -1, y < height - 1 ? i + width : -1,
              y * width + wrapX(x - 1, width), y * width + wrapX(x + 1, width),
            ];
            for (const n of neighbours) {
              if (n >= 0 && field[n] < lowest) { lowest = field[n]; target = n; }
            }
            const drop = h - lowest;
            if (target < 0 || drop <= slopeLimit) continue;
            const move = (drop - slopeLimit) * rate * 0.5;
            delta[i] -= move;
            delta[target] += move;
          }
        }
        for (let i = 0; i < field.length; i += 1) {
          if (delta[i] !== 0) { field[i] = clamp01(field[i] + delta[i]); changed = true; }
        }
      }
      return changed;
    }

    /* Bilinear resample of the heightfield to a new canvas size. */
    function resampleField(field, width, height, newWidth, newHeight) {
      const out = new Float32Array(newWidth * newHeight);
      for (let y = 0; y < newHeight; y += 1) {
        const sy = Math.min(height - 1, (y + 0.5) * height / newHeight - 0.5);
        const y0 = Math.max(0, Math.floor(sy)); const y1 = Math.min(height - 1, y0 + 1); const fy = sy - y0;
        for (let x = 0; x < newWidth; x += 1) {
          const sx = (x + 0.5) * width / newWidth - 0.5;
          const x0 = Math.floor(sx); const fx = sx - x0;
          const xa = wrapX(x0, width); const xb = wrapX(x0 + 1, width);
          const top = field[y0 * width + xa] * (1 - fx) + field[y0 * width + xb] * fx;
          const bottom = field[y1 * width + xa] * (1 - fx) + field[y1 * width + xb] * fx;
          out[y * newWidth + x] = top * (1 - fy) + bottom * fy;
        }
      }
      return out;
    }

    /* ---- HD region maths ------------------------------------------------ */

    /* A rectangle of a field. The HD patch is one piece of ground, so no
       edge of it wraps. */
    function cropField(field, width, x0, y0, w, h) {
      const out = new Float32Array(w * h);
      for (let y = 0; y < h; y += 1) {
        const start = (y0 + y) * width + x0;
        out.set(field.subarray(start, start + w), y * w);
      }
      return out;
    }

    /* Bilinear enlargement by a whole factor, clamped at the edges. */
    function enlargeField(field, w, h, factor) {
      const nw = w * factor;
      const nh = h * factor;
      const out = new Float32Array(nw * nh);
      for (let y = 0; y < nh; y += 1) {
        const sy = Math.min(h - 1, Math.max(0, (y + 0.5) / factor - 0.5));
        const y0 = Math.floor(sy); const y1 = Math.min(h - 1, y0 + 1); const fy = sy - y0;
        for (let x = 0; x < nw; x += 1) {
          const sx = Math.min(w - 1, Math.max(0, (x + 0.5) / factor - 0.5));
          const x0 = Math.floor(sx); const x1 = Math.min(w - 1, x0 + 1); const fx = sx - x0;
          const top = field[y0 * w + x0] * (1 - fx) + field[y0 * w + x1] * fx;
          const bottom = field[y1 * w + x0] * (1 - fx) + field[y1 * w + x1] * fx;
          out[y * nw + x] = top * (1 - fy) + bottom * fy;
        }
      }
      return out;
    }

    /* Detail the coarse canvas never held. Fractal noise, scaled by the
       relief already present in each coarse cell's neighbourhood (a plain
       stays a plain, a range gets crags) and faded to nothing along the
       coast, so the shoreline the author drew is exactly what folds back. */
    function amplifyDetail(fine, nw, nh, coarse, w, h, factor, seed) {
      const relief = new Float32Array(w * h);
      for (let y = 0; y < h; y += 1) {
        for (let x = 0; x < w; x += 1) {
          let lo = 1; let hi = 0;
          for (let dy = -1; dy <= 1; dy += 1) {
            const yy = Math.min(h - 1, Math.max(0, y + dy));
            for (let dx = -1; dx <= 1; dx += 1) {
              const xx = Math.min(w - 1, Math.max(0, x + dx));
              const value = coarse[yy * w + xx];
              if (value < lo) lo = value;
              if (value > hi) hi = value;
            }
          }
          relief[y * w + x] = hi - lo;
        }
      }
      const fineRelief = enlargeField(relief, w, h, factor);
      const period = 1 << 20;
      const base = 1 / (factor * 3);
      let changed = 0;
      for (let y = 0; y < nh; y += 1) {
        for (let x = 0; x < nw; x += 1) {
          const i = y * nw + x;
          const value = fine[i];
          const coast = smoothstep(0.015, 0.09, Math.abs(value - SEA_LEVEL));
          if (coast <= 0) continue;
          const amplitude = (value >= SEA_LEVEL ? 0.02 + 1.3 * fineRelief[i] : 0.008) * coast;
          let noise = 0; let weight = 0.5; let frequency = base;
          for (let octave = 0; octave < 3; octave += 1) {
            noise += (valueNoise(x * frequency, y * frequency, period, seed + octave * 17) - 0.5) * weight;
            weight *= 0.5;
            frequency *= 2;
          }
          const next = clamp01(value + noise * amplitude);
          if (next !== value) { fine[i] = next; changed += 1; }
        }
      }
      return changed;
    }

    /* Fold a fine patch back: each coarse cell becomes the mean of its
       factor x factor block. */
    function foldRegion(field, width, fine, x0, y0, w, h, factor) {
      const nw = w * factor;
      const count = factor * factor;
      for (let y = 0; y < h; y += 1) {
        for (let x = 0; x < w; x += 1) {
          let sum = 0;
          for (let dy = 0; dy < factor; dy += 1) {
            const row = (y * factor + dy) * nw + x * factor;
            for (let dx = 0; dx < factor; dx += 1) sum += fine[row + dx];
          }
          field[(y0 + y) * width + x0 + x] = sum / count;
        }
      }
      return field;
    }

    /* Put the coarse means back: every factor x factor block averages to
       the canvas cell it came from, so an HD region entered and left
       without a stroke folds back to exactly the world it came from. */
    function conserveBlocks(fine, coarse, w, h, factor) {
      const nw = w * factor;
      const count = factor * factor;
      for (let y = 0; y < h; y += 1) {
        for (let x = 0; x < w; x += 1) {
          let sum = 0;
          for (let dy = 0; dy < factor; dy += 1) {
            const row = (y * factor + dy) * nw + x * factor;
            for (let dx = 0; dx < factor; dx += 1) sum += fine[row + dx];
          }
          const shift = coarse[y * w + x] - sum / count;
          if (Math.abs(shift) < 1e-7) continue;
          for (let dy = 0; dy < factor; dy += 1) {
            const row = (y * factor + dy) * nw + x * factor;
            for (let dx = 0; dx < factor; dx += 1) fine[row + dx] = clamp01(fine[row + dx] + shift);
          }
        }
      }
      return fine;
    }

    function hdFactor(w, h) {
      return Math.min(HD_MAX_FACTOR,
        Math.floor(HD_MAX_WIDTH / Math.max(1, w)),
        Math.floor(HD_MAX_HEIGHT / Math.max(1, h)));
    }

    /* Starting-shape templates: a mask over the seeded noise field so the
       land gathers where the template says, with a noisy edge. */
    const TEMPLATES = Object.freeze({
      scatter: Object.freeze({ label: 'Scattered continents', landShare: 0.3 }),
      pangaea: Object.freeze({ label: 'Pangaea', landShare: 0.62 }),
      twin: Object.freeze({ label: 'Twin continents', landShare: 0.6 }),
      archipelago: Object.freeze({ label: 'Archipelago', landShare: 0.2, octaves: 8 }),
      inland: Object.freeze({ label: 'Inland sea', landShare: 0.7 }),
      ring: Object.freeze({ label: 'Ring of lands', landShare: 0.6 }),
      poles: Object.freeze({ label: 'Polar caps and equatorial sea', landShare: 0.55 }),
    });
    function smoothstep(edge0, edge1, x) {
      const t = clamp01((x - edge0) / (edge1 - edge0));
      return t * t * (3 - 2 * t);
    }
    function templateMask(kind, width, height, seed) {
      if (!TEMPLATES[kind] || kind === 'scatter' || kind === 'archipelago') return null;
      const mask = new Float32Array(width * height);
      const blob = (u, v, cx, cy, rx, ry) => Math.hypot((u - cx) / rx, (v - cy) / ry);
      for (let y = 0; y < height; y += 1) {
        const v = y / height;
        for (let x = 0; x < width; x += 1) {
          const u = x / width;
          const wobble = (valueNoise(u * 6, v * 3, 6, seed + 7) - 0.5) * 0.36;
          let r;
          if (kind === 'pangaea') r = blob(u, v, 0.5, 0.5, 0.33, 0.34);
          else if (kind === 'twin') r = Math.min(blob(u, v, 0.27, 0.46, 0.17, 0.3), blob(u, v, 0.73, 0.54, 0.17, 0.3));
          else if (kind === 'inland') r = 2.2 - blob(u, v, 0.5, 0.5, 0.26, 0.3);
          else if (kind === 'ring') r = 1 + Math.abs(blob(u, v, 0.5, 0.5, 0.36, 0.38) - 1) * 4 - 0.55;
          else r = 1.3 - Math.abs(v - 0.5) * 3.2;
          mask[y * width + x] = 1 - smoothstep(0.86, 1.14, r + wobble);
        }
      }
      return mask;
    }
    function templateField(kind, width, height, seed) {
      const spec = TEMPLATES[kind] || TEMPLATES.scatter;
      const field = starterField(width, height, seed, { landShare: spec.landShare, octaves: spec.octaves });
      const mask = templateMask(kind, width, height, seed);
      if (!mask) return field;
      for (let i = 0; i < field.length; i += 1) {
        const m = mask[i];
        field[i] = clamp01(OCEAN_LEVEL + (field[i] - OCEAN_LEVEL) * m);
      }
      return field;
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
      return { x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1) };
    }

    function rectsTouch(a, b) {
      return a && b && a.x0 <= b.x1 && b.x0 <= a.x1 && a.y0 <= b.y1 && b.y0 <= a.y1;
    }

    /* A road's rank, as the Sculptor's Road tool offers it
       (world/drawn_rivers.ROAD_RANKS), and a sea lane between harbours. */
    const ROAD_RANKS = Object.freeze(['trunk', 'spur', 'track', 'sea_lane']);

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

    /* Paint one disc of cover into the class raster; land only, hard edged
       at half the brush's falloff, wrapping east to west. */
    function stampCover(cover, field, width, height, x, y, radius, value, wrap = true) {
      const r = Math.max(1, radius);
      const x0 = Math.floor(x - r); const x1 = Math.ceil(x + r);
      const y0 = Math.max(0, Math.floor(y - r)); const y1 = Math.min(height - 1, Math.ceil(y + r));
      let changed = false;
      for (let py = y0; py <= y1; py += 1) {
        for (let px = x0; px <= x1; px += 1) {
          if (Math.hypot(px - x, py - y) > r) continue;
          const cx = wrap ? ((px % width) + width) % width : px;
          if (cx < 0 || cx >= width) continue;
          const index = py * width + cx;
          if (field[index] < SEA_LEVEL && value !== COVER_NONE) continue;
          if (cover[index] !== value) { cover[index] = value; changed = true; }
        }
      }
      return changed ? { x0, y0, x1, y1, changed } : null;
    }

    function coverDataUrl(cover, width, height, createCanvas) {
      const canvas = createCanvas?.();
      const ctx = canvas?.getContext?.('2d');
      if (!canvas || !ctx) return '';
      canvas.width = width; canvas.height = height;
      const image = ctx.createImageData(width, height);
      for (let i = 0; i < cover.length; i += 1) {
        const value = cover[i];
        image.data[i * 4] = value; image.data[i * 4 + 1] = value; image.data[i * 4 + 2] = value;
        image.data[i * 4 + 3] = 255;
      }
      ctx.putImageData(image, 0, 0);
      return canvas.toDataURL('image/png');
    }

    function coverSummary(cover) {
      const counts = {};
      let painted = 0;
      for (let i = 0; i < cover.length; i += 1) {
        const value = cover[i];
        if (value === COVER_NONE) continue;
        painted += 1;
        const id = COVER_TOOLS[value];
        if (id) counts[id] = (counts[id] || 0) + 1;
      }
      return { painted_share: cover.length ? painted / cover.length : 0, counts };
    }

    function fieldSummary(field) {
      let land = 0;
      let highest = 0;
      let lowest = 1;
      for (let i = 0; i < field.length; i += 1) {
        const value = field[i];
        if (value > SEA_LEVEL) land += 1;
        if (value > highest) highest = value;
        if (value < lowest) lowest = value;
      }
      return {
        land_share: field.length ? land / field.length : 0,
        highest,
        lowest,
      };
    }

    /* ---- a starting shape ------------------------------------------------ */

    function mulberry32(seed) {
      let a = seed >>> 0;
      return function next() {
        a = (a + 0x6D2B79F5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
    }

    function latticeHash(ix, iy, seed) {
      let h = Math.imul(ix, 374761393) + Math.imul(iy, 668265263)
        + Math.imul(seed, 2147483647 & 0x5bd1e995);
      h = Math.imul(h ^ (h >>> 13), 1274126177);
      return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    }

    /** Value noise with a whole-number period in x, so the seam matches. */
    function valueNoise(x, y, periodX, seed) {
      const ix = Math.floor(x);
      const iy = Math.floor(y);
      const fx = x - ix;
      const fy = y - iy;
      const sx = fx * fx * (3 - 2 * fx);
      const sy = fy * fy * (3 - 2 * fy);
      const x0 = ((ix % periodX) + periodX) % periodX;
      const x1 = (x0 + 1) % periodX;
      const a = latticeHash(x0, iy, seed);
      const b = latticeHash(x1, iy, seed);
      const c = latticeHash(x0, iy + 1, seed);
      const d = latticeHash(x1, iy + 1, seed);
      return (a + (b - a) * sx) * (1 - sy) + (c + (d - c) * sx) * sy;
    }

    /** A seeded starting planet: fractal noise cut at the percentile that
        gives the requested land share, with real relief above the coast. */
    function starterField(width = CANVAS_WIDTH, height = CANVAS_HEIGHT,
                          seed = 1, options = {}) {
      const landShare = clamp01(Number(options.landShare ?? 0.3));
      const octaves = Math.max(1, Math.min(8, Number(options.octaves) || 6));
      const basePeriod = 3;
      const noise = new Float32Array(width * height);
      const random = mulberry32(seed);
      const offsets = [];
      for (let octave = 0; octave < octaves; octave += 1) {
        offsets.push(random() * 1000);
      }
      for (let y = 0; y < height; y += 1) {
        const latitude = (0.5 - y / height) * 2;
        const polar = 1 - 0.35 * Math.pow(Math.abs(latitude), 6);
        for (let x = 0; x < width; x += 1) {
          let value = 0;
          let amplitude = 1;
          let total = 0;
          let period = basePeriod;
          for (let octave = 0; octave < octaves; octave += 1) {
            value += amplitude * valueNoise(
              (x / width) * period,
              (y / height) * (period / 2) + offsets[octave],
              period, seed + octave * 97);
            total += amplitude;
            amplitude *= 0.5;
            period *= 2;
          }
          noise[y * width + x] = (value / total) * polar;
        }
      }
      const sorted = Float32Array.from(noise).sort();
      const cut = sorted[Math.min(sorted.length - 1,
        Math.floor((1 - landShare) * sorted.length))];
      const lowest = sorted[0];
      const highest = sorted[sorted.length - 1];
      const field = new Float32Array(width * height);
      for (let i = 0; i < field.length; i += 1) {
        const value = noise[i];
        if (value < cut) {
          const depth = (cut - value) / Math.max(1e-6, cut - lowest);
          field[i] = SEA_LEVEL - 0.012 - Math.pow(depth, 0.8)
            * (SEA_LEVEL - 0.012 - ABYSS_LEVEL);
        } else {
          const rise = (value - cut) / Math.max(1e-6, highest - cut);
          field[i] = SEA_LEVEL + 0.012 + Math.pow(rise, 1.35) * 0.43;
        }
      }
      return field;
    }

    /* ---- rendering ------------------------------------------------------- */

    const RAMP = Object.freeze([
      [0.00, 4, 14, 38],
      [0.30, 16, 58, 112],
      [0.44, 40, 106, 160],
      [0.495, 112, 184, 204],
      [0.50, 214, 202, 156],
      [0.53, 168, 186, 118],
      [0.60, 104, 146, 82],
      [0.70, 152, 158, 92],
      [0.80, 142, 112, 74],
      [0.90, 128, 112, 100],
      [0.95, 226, 226, 228],
      [1.00, 255, 255, 255],
    ]);

    function colourTable() {
      const table = new Uint8ClampedArray(256 * 3);
      for (let i = 0; i < 256; i += 1) {
        const value = i / 255;
        let low = RAMP[0];
        let high = RAMP[RAMP.length - 1];
        for (let k = 0; k + 1 < RAMP.length; k += 1) {
          if (value >= RAMP[k][0] && value <= RAMP[k + 1][0]) {
            low = RAMP[k];
            high = RAMP[k + 1];
            break;
          }
        }
        const span = Math.max(1e-6, high[0] - low[0]);
        const t = clamp01((value - low[0]) / span);
        for (let channel = 0; channel < 3; channel += 1) {
          table[i * 3 + channel] = Math.round(
            low[channel + 1] + (high[channel + 1] - low[channel + 1]) * t);
        }
      }
      return table;
    }

    /** Colours one rectangle of `pixels` (RGBA, canvas-sized) from the
        surface: a hypsometric tint with a light hillshade from the
        north-west so relief reads while it is being sculpted. */
    function paintRegion(field, width, height, pixels, table, rect) {
      const y0 = Math.max(0, rect?.y0 ?? 0);
      const y1 = Math.min(height - 1, rect?.y1 ?? height - 1);
      const wraps = !rect || rect.x0 < 0 || rect.x1 >= width;
      const x0 = wraps ? 0 : Math.max(0, rect.x0);
      const x1 = wraps ? width - 1 : Math.min(width - 1, rect.x1);
      for (let y = y0; y <= y1; y += 1) {
        const up = Math.max(0, y - 1) * width;
        const down = Math.min(height - 1, y + 1) * width;
        for (let x = x0; x <= x1; x += 1) {
          const index = y * width + x;
          const value = field[index];
          const entry = Math.max(0, Math.min(255, Math.round(value * 255))) * 3;
          let shade = 1;
          if (value > SEA_LEVEL) {
            const slope = (field[up + x] - field[down + x])
              + (field[y * width + wrapX(x - 1, width)]
                - field[y * width + wrapX(x + 1, width)]);
            shade = Math.max(0.6, Math.min(1.35, 1 + slope * 9));
          }
          const offset = index * 4;
          pixels[offset] = table[entry] * shade;
          pixels[offset + 1] = table[entry + 1] * shade;
          pixels[offset + 2] = table[entry + 2] * shade;
          pixels[offset + 3] = 255;
        }
      }
    }

    /* ---- persistence and export ------------------------------------------ */

    function quantize(field) {
      const bytes = new Uint8Array(field.length);
      for (let i = 0; i < field.length; i += 1) {
        bytes[i] = Math.max(0, Math.min(255, Math.round(field[i] * 255)));
      }
      return bytes;
    }

    function toBase64(bytes) {
      if (typeof Buffer !== 'undefined' && Buffer.from) {
        return Buffer.from(bytes).toString('base64');
      }
      let binary = '';
      for (let i = 0; i < bytes.length; i += 0x8000) {
        binary += String.fromCharCode.apply(
          null, bytes.subarray(i, i + 0x8000));
      }
      return globalThis.btoa(binary);
    }

    function fromBase64(text) {
      if (typeof Buffer !== 'undefined' && Buffer.from) {
        return new Uint8Array(Buffer.from(text, 'base64'));
      }
      const binary = globalThis.atob(text);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      return bytes;
    }

    function serializeDraft(field, width, height, extra = {}) {
      return JSON.stringify({
        version: DRAFT_VERSION,
        width,
        height,
        strokes: Number(extra.strokes) || 0,
        tools: Array.isArray(extra.tools) ? extra.tools : [],
        starter_seed: Number.isInteger(extra.starterSeed) ? extra.starterSeed : null,
        rivers: normaliseRivers(extra.rivers, width, height),
        rivers_mode: extra.riversMode === 'generated' ? 'generated' : 'author',
        labels: normaliseLabels(extra.labels, width, height),
        outlines: normaliseOutlines(extra.outlines, width, height),
        realms: normaliseRealms(extra.realms, width, height),
        cities: normaliseCities(extra.cities, width, height),
        roads: normaliseRoads(extra.roads, width, height),
        ranges: normaliseRanges(extra.ranges, width, height),
        regions: normaliseRegions(extra.regions, width, height),
        cover: extra.cover && extra.cover.length === width * height
          && coverSummary(extra.cover).painted_share > 0 ? toBase64(extra.cover) : null,
        field: toBase64(quantize(field)),
      });
    }

    function deserializeDraft(text) {
      let draft = null;
      try {
        draft = JSON.parse(text);
      } catch (_error) {
        return null;
      }
      // Version 1 drafts carried the surface alone; they still open, with
      // no rivers or labels.
      if (!draft || ![1, 2, 3, DRAFT_VERSION].includes(draft.version)) return null;
      const width = Number(draft.width);
      const height = Number(draft.height);
      if (!Number.isInteger(width) || !Number.isInteger(height)
          || width < 16 || height < 8 || typeof draft.field !== 'string') {
        return null;
      }
      const bytes = fromBase64(draft.field);
      if (bytes.length !== width * height) return null;
      const field = new Float32Array(bytes.length);
      for (let i = 0; i < bytes.length; i += 1) field[i] = bytes[i] / 255;
      let cover = null;
      if (typeof draft.cover === 'string') {
        const coverBytes = fromBase64(draft.cover);
        if (coverBytes.length === width * height) cover = Uint8Array.from(coverBytes);
      }
      return {
        realms: normaliseRealms(draft.realms, width, height),
        cities: normaliseCities(draft.cities, width, height),
        roads: normaliseRoads(draft.roads, width, height),
        ranges: normaliseRanges(draft.ranges, width, height),
        regions: normaliseRegions(draft.regions, width, height),
        cover,
        width,
        height,
        field,
        strokes: Number(draft.strokes) || 0,
        tools: Array.isArray(draft.tools)
          ? draft.tools.filter(tool => TOOL_IDS.includes(tool)) : [],
        starterSeed: Number.isInteger(draft.starter_seed) ? draft.starter_seed : null,
        rivers: normaliseRivers(draft.rivers, width, height),
        // A draft saved before the choice existed had its rivers carved, so
        // that is the answer it kept.
        riversMode: draft.rivers_mode === 'generated' ? 'generated' : 'author',
        labels: normaliseLabels(draft.labels, width, height),
        outlines: normaliseOutlines(draft.outlines, width, height),
      };
    }

    /** The heightfield as a grayscale PNG data URL: exactly what the import
        workshop reads as `heightfield` with sea level 0.5. */
    function heightfieldDataUrl(field, width, height, createCanvas) {
      const canvas = createCanvas?.();
      if (!canvas) return '';
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      const image = ctx.createImageData(width, height);
      const bytes = quantize(field);
      for (let i = 0; i < bytes.length; i += 1) {
        const value = bytes[i];
        image.data[i * 4] = value;
        image.data[i * 4 + 1] = value;
        image.data[i * 4 + 2] = value;
        image.data[i * 4 + 3] = 255;
      }
      ctx.putImageData(image, 0, 0);
      return canvas.toDataURL('image/png');
    }

    /** Luminance of an RGBA buffer back into a surface, for reopening a
        saved drawing. */
    function fieldFromPixels(pixels, width, height) {
      const field = new Float32Array(width * height);
      for (let i = 0; i < field.length; i += 1) {
        const offset = i * 4;
        field[i] = (pixels[offset] * 0.299 + pixels[offset + 1] * 0.587
          + pixels[offset + 2] * 0.114) / 255;
      }
      return field;
    }

    /* ---- view geometry --------------------------------------------------- */

    function fitView(stageWidth, stageHeight, width, height) {
      const zoom = Math.max(MIN_ZOOM, Math.min(
        stageWidth / Math.max(width, 1), stageHeight / Math.max(height, 1)));
      return {
        zoom,
        x: (stageWidth - width * zoom) / 2,
        y: (stageHeight - height * zoom) / 2,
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

    function screenToCanvas(view, screenX, screenY) {
      return [(screenX - view.x) / view.zoom, (screenY - view.y) / view.zoom];
    }

    function canvasToScreen(view, x, y) {
      return [x * view.zoom + view.x, y * view.zoom + view.y];
    }

    /* ---- the browser controller ----------------------------------------- */

    function create(context = {}) {
      const doc = context.document || {};
      const storage = context.storage || null;
      const createCanvas = context.createCanvas
        || (() => doc.createElement?.('canvas'));
      const raf = context.requestAnimationFrame
        || (callback => setTimeout(callback, 16));
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const ImageClass = context.Image;
      const FileReaderClass = context.FileReader;
      const win = context.window
        || (typeof globalThis !== 'undefined' ? globalThis : null);
      const onApply = typeof context.onApply === 'function'
        ? context.onApply : null;
      const table = colourTable();
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      const state = {
        open: false,
        tool: 'land',
        group: 'land',
        groupTools: {},
        radius: 40,
        strength: 0.7,
        hardness: 0.5,
        affect: 'all',        // relief brushes: 'all' | 'land' | 'water'
        keepCoast: false,     // relief brushes never push a cell across sea level
        rough: 0,             // 0..1: how ragged the brush's edge is
        wrapEdges: false,     // brushes carry across the east-west seam
        altHeld: false,       // Alt inverts land/water and raise/lower
        width: CANVAS_WIDTH,
        height: CANVAS_HEIGHT,
        field: null,
        surface: null,        // offscreen canvas holding the coloured surface
        surfaceImage: null,   // its ImageData
        view: { zoom: 1, x: 0, y: 0 },
        drag: null,
        pointer: null,        // last pointer position in canvas pixels
        history: [],
        future: [],
        strokes: 0,
        tools: new Set(),
        starterSeed: null,
        rivers: [],
        labels: [],
        activeRiver: null,    // river being drawn
        outlines: [],         // closed coasts waiting to be filled
        activeOutline: null,  // outline being traced
        cover: null,          // one class per cell, COVER_NONE where unpainted
        coverSurface: null,   // its tinted image
        realms: [],           // { name, colour, points }
        activeRealm: null,    // border being drawn
        cities: [],           // { name, kind, realm, x, y }
        roads: [],            // { points }
        activeRoad: null,     // road being drawn
        lastCityKind: 'capital',
        activeRange: null,    // mountain spine being drawn
        ranges: [],           // { points, halfWidth, strength, seed }: raised ranges, still movable
        rangeLayer: null,     // the ground the ranges make, over open ocean
        shown: null,          // the sculpted ground with ranges over it and rivers carved: what is drawn and exported
        regions: [],          // { cover, points }: cover regions, movable
        activeRegion: null,   // region being outlined
        regionCover: 'forest',
        regionMask: null,     // one class per cell from the regions, COVER_NONE elsewhere
        coverShown: null,     // painted cover with the regions over it
        rangeRefresh: null,   // timer while the brush sliders reshape a selected range
        islandSeed: 1,
        trace: null,          // reference image drawn over the canvas
        traceOpacity: 0.5,
        traceEdges: null,
        selected: null,       // { kind: 'river' | 'label', index }
        labelEditor: null,    // { index } for an existing label, { x, y } for a new one
        lastLabelKind: 'place',
        showGrid: true,
        spaceHeld: false,
        hd: null,             // { x0, y0, w, h, factor, parent } while inside an HD region
        notice: null,         // { text, until } shown in the status line
        frame: 0,
        draftTimer: null,
        draftLoaded: false,
      };
      const removeListeners = [];
      let initialized = false;
      let traceLoadId = 0;
      const coastline = context.coastlineDetection?.create({
        document: doc, Image: ImageClass, createCanvas, AbortController: context.AbortController,
        fetch: (...args) => context.fetch(...args),
        getSize: () => ({ width: state.width, height: state.height }),
        isHd: () => Boolean(state.hd), redraw: requestDraw,
        applyMask: applyDetectedCoastline,
        requestConfirmation: context.requestConfirmation,
      });

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler, options);
        removeListeners.push(
          () => target.removeEventListener?.(name, handler, options));
      }

      /* ---- surface ----------------------------------------------------- */

      function ensureField() {
        if (state.field) return;
        state.field = createField(state.width, state.height);
      }

      /* ---- the composite: ground, then ranges over it, then rivers ------
         `state.field` is the sculpted ground and stays the target of every
         brush. Ranges live as vectors and make their own layer; rivers are
         carved into the picture, not the ground. So a range or a river can
         be moved, and the ground beneath it is still there. */
      function rebuildRangeLayer() {
        state.rangeLayer = state.ranges.length
          ? buildRangeLayer(state.ranges, state.width, state.height) : null;
      }

      function clampRect(rect) {
        if (!rect) return { x0: 0, y0: 0, x1: state.width - 1, y1: state.height - 1 };
        const wraps = rect.x0 < 0 || rect.x1 >= state.width;
        return {
          x0: wraps ? 0 : Math.max(0, rect.x0), x1: wraps ? state.width - 1 : Math.min(state.width - 1, rect.x1),
          y0: Math.max(0, rect.y0), y1: Math.min(state.height - 1, rect.y1),
        };
      }

      /* Refresh the composite inside a rect, or all of it. A river that
         touches the rect is carved whole from fresh ground, so its bed is
         never deepened twice; the rect grows to hold every such river. */
      function recomposite(rect = null) {
        ensureField();
        const size = state.width * state.height;
        if (!state.shown || state.shown.length !== size) {
          state.shown = new Float32Array(size);
          rect = null;
        }
        if (state.rangeLayer && state.rangeLayer.length !== size) rebuildRangeLayer();
        let area = clampRect(rect);
        let rivers;
        if (rect) {
          rivers = [];
          let grew = true;
          while (grew) {
            grew = false;
            for (const river of state.rivers) {
              if (rivers.includes(river)) continue;
              const bounds = riverBounds(river, state.height);
              if (rectsTouch(area, bounds)) {
                rivers.push(river);
                area = clampRect(unionRect(area, bounds));
                grew = true;
              }
            }
          }
        } else {
          rivers = state.rivers;
        }
        const layer = state.rangeLayer;
        for (let y = area.y0; y <= area.y1; y += 1) {
          const row = y * state.width;
          for (let x = area.x0; x <= area.x1; x += 1) {
            const i = row + x;
            const ground = state.field[i];
            state.shown[i] = layer && layer[i] > 0 ? Math.min(1, ground + layer[i]) : ground;
          }
        }
        // An author who has asked CartoVox to decide where the water runs
        // gets no valleys cut for their lines: the ground that leaves here
        // is the ground they sculpted, and the lines travel as a record.
        // The drawn rivers stay on screen either way -- they are an overlay
        // on the canvas, not a shadow in the surface.
        if (riversMode() === 'author') {
          for (const river of rivers) {
            carveRiver(state.shown, state.width, state.height, river.points);
          }
        }
        return area;
      }

      /* Whose rivers the world built from this drawing gets. Matches the
         choice the map-import panel offers, minus its third answer: a stroke
         drawn with the river tool is a river, so there is no "that blue was
         never a river" to ask about here. */
      function riversMode() {
        return state.riversMode === 'generated' ? 'generated' : 'author';
      }

      function shownField() {
        if (!state.shown || state.shown.length !== state.width * state.height) recomposite();
        return state.shown;
      }

      function ensureSurface() {
        ensureField();
        if (state.surface) return true;
        const surface = createCanvas();
        if (!surface) return false;
        surface.width = state.width;
        surface.height = state.height;
        state.surface = surface;
        state.surfaceImage = surface.getContext('2d')
          .createImageData(state.width, state.height);
        recomposite();
        paintRegion(state.shown, state.width, state.height,
          state.surfaceImage.data, table, null);
        surface.getContext('2d').putImageData(state.surfaceImage, 0, 0);
        return true;
      }

      function ensureCover() {
        if (!state.cover || state.cover.length !== state.width * state.height) {
          state.cover = new Uint8Array(state.width * state.height).fill(COVER_NONE);
          state.coverSurface = null;
        }
        return state.cover;
      }

      /* The regions as a class raster, rebuilt only when a region changes. */
      function rebuildRegionMask() {
        if (!state.regions.length) { state.regionMask = null; return; }
        const size = state.width * state.height;
        const mask = new Uint8Array(size).fill(COVER_NONE);
        const scratch = new Uint8Array(size);
        for (const region of state.regions) {
          const value = COVER_TOOLS.indexOf(region.cover);
          if (value < 0) continue;
          scratch.fill(0);
          rasterOutline(region.points, state.width, state.height, scratch);
          for (let i = 0; i < size; i += 1) if (scratch[i]) mask[i] = value;
        }
        state.regionMask = mask;
      }

      /* Painted cover with the regions laid over it, on land only. */
      function rebuildCoverShown() {
        const size = state.width * state.height;
        if (!state.cover && !state.regionMask) { state.coverShown = null; return null; }
        const shown = new Uint8Array(size);
        const ground = shownField();
        for (let i = 0; i < size; i += 1) {
          const region = state.regionMask ? state.regionMask[i] : COVER_NONE;
          shown[i] = region !== COVER_NONE && ground[i] >= SEA_LEVEL
            ? region : (state.cover ? state.cover[i] : COVER_NONE);
        }
        state.coverShown = shown;
        return shown;
      }

      /* The tinted cover image: rebuilt whole (it is one pass over the
         raster) whenever a stroke, a region, an undo or a resize touches
         the cover. */
      function rebuildCover() {
        const cover = rebuildCoverShown();
        if (!cover) { state.coverSurface = null; return; }
        const surface = state.coverSurface || createCanvas();
        const ctx = surface?.getContext?.('2d');
        if (!surface || !ctx) return;
        if (surface.width !== state.width || surface.height !== state.height) {
          surface.width = state.width; surface.height = state.height;
        }
        const image = ctx.createImageData(state.width, state.height);
        const data = image.data;
        for (let i = 0; i < cover.length; i += 1) {
          const value = cover[i];
          if (value === COVER_NONE) continue;
          const colour = COVER_COLOURS[COVER_TOOLS[value]];
          if (!colour) continue;
          data[i * 4] = colour[0]; data[i * 4 + 1] = colour[1]; data[i * 4 + 2] = colour[2];
          data[i * 4 + 3] = 128;
        }
        ctx.putImageData(image, 0, 0);
        state.coverSurface = surface;
      }

      /* Cover is what grows on land. Painting it on water was already refused,
         but land that became water later -- the Water brush, Cut water, a
         deleted range -- kept its forest or ice, still tinted over the sea
         and still sent with the drawing (a tester: "removing land where used
         a cover like ice and forest won't remove the cover"). Whatever turns
         the ground to sea now clears the cover on it. Undo brings both back,
         because a history entry holds the field and the cover together. */
      function pruneCover(rect = null) {
        const cover = state.cover;
        const width = state.width;
        const height = state.height;
        if (!cover || cover.length !== width * height) return false;
        const ground = shownField();
        let x0 = 0; let x1 = width - 1; let y0 = 0; let y1 = height - 1;
        if (rect) {
          y0 = Math.max(0, rect.y0);
          y1 = Math.min(height - 1, rect.y1);
          if (rect.x0 >= 0 && rect.x1 < width) { x0 = rect.x0; x1 = rect.x1; }
        }
        const regions = state.regionMask;
        const shown = state.coverShown;
        let changed = false;
        let regionsMoved = false;
        for (let y = y0; y <= y1; y += 1) {
          for (let x = x0; x <= x1; x += 1) {
            const i = y * width + x;
            if (!(ground[i] < SEA_LEVEL)) continue;
            if (cover[i] !== COVER_NONE) { cover[i] = COVER_NONE; changed = true; }
            // A drawn region only covers land, so its tint leaves with it too.
            if (regions && shown && shown[i] !== COVER_NONE) regionsMoved = true;
          }
        }
        if (changed || regionsMoved) {
          state.coverShown = null;
          rebuildCover();
        }
        return changed;
      }

      function rebuildSurface(rect = null) {
        const existed = Boolean(state.surface);
        if (!ensureSurface()) return;
        if (!existed) { pruneCover(null); return; }
        rect = rect ? recomposite(rect) : (recomposite(null), null);
        pruneCover(rect);
        paintRegion(state.shown, state.width, state.height,
          state.surfaceImage.data, table, rect);
        const ctx = state.surface.getContext('2d');
        if (rect) {
          const wraps = rect.x0 < 0 || rect.x1 >= state.width;
          const x0 = wraps ? 0 : Math.max(0, rect.x0);
          const x1 = wraps ? state.width - 1 : Math.min(state.width - 1, rect.x1);
          const y0 = Math.max(0, rect.y0);
          const y1 = Math.min(state.height - 1, rect.y1);
          if (x1 >= x0 && y1 >= y0) {
            ctx.putImageData(state.surfaceImage, 0, 0,
              x0, y0, x1 - x0 + 1, y1 - y0 + 1);
          }
        } else {
          ctx.putImageData(state.surfaceImage, 0, 0);
        }
      }

      function replaceField(field, options = {}) {
        state.field = field;
        state.surface = null;
        state.surfaceImage = null;
        if (options.starterSeed !== undefined) state.starterSeed = options.starterSeed;
        rebuildSurface();
        requestDraw();
        scheduleDraft();
      }

      /* A history entry is the surface plus the starter seed it was built
         on, so undoing a scattered shape also withdraws the seed claim. */
      function cloneVectors(rows) {
        return JSON.parse(JSON.stringify(rows));
      }

      function snapshot() {
        ensureField();
        return {
          field: Float32Array.from(state.field),
          width: state.width,
          height: state.height,
          starterSeed: state.starterSeed,
          rivers: cloneVectors(state.rivers),
          labels: cloneVectors(state.labels),
          outlines: cloneVectors(state.outlines),
          realms: state.realms.map(realm => ({ ...realm, points: realm.points.map(p => [p[0], p[1]]) })),
          cities: state.cities.map(city => ({ ...city })),
          roads: cloneVectors(state.roads),
          ranges: cloneVectors(state.ranges),
          regions: cloneVectors(state.regions),
          cover: state.cover ? Uint8Array.from(state.cover) : null,
        };
      }

      function restore(entry) {
        state.field = entry.field;
        if (entry.width && entry.height && (entry.width !== state.width || entry.height !== state.height)) {
          state.width = entry.width;
          state.height = entry.height;
          state.surface = null;
          state.surfaceImage = null;
        }
        state.starterSeed = entry.starterSeed;
        state.activeRange = null;
        state.rivers = cloneVectors(entry.rivers || []);
        state.labels = cloneVectors(entry.labels || []);
        state.outlines = cloneVectors(entry.outlines || []);
        state.realms = (entry.realms || []).map(realm => ({ ...realm, points: realm.points.map(p => [p[0], p[1]]) }));
        state.cities = (entry.cities || []).map(city => ({ ...city }));
        state.roads = cloneVectors(entry.roads || []);
        state.ranges = cloneVectors(entry.ranges || []);
        state.regions = cloneVectors(entry.regions || []);
        state.cover = entry.cover ? Uint8Array.from(entry.cover) : null;
        state.coverSurface = null;
        state.selected = null;
        state.activeRiver = null;
        state.activeOutline = null;
        state.activeRealm = null;
        state.activeRoad = null;
        state.activeRegion = null;
        closeLabelEditor();
        rebuildRangeLayer();
        rebuildRegionMask();
        rebuildSurface();
        rebuildCover();
        requestDraw();
        scheduleDraft();
      }

      function pushHistory() {
        state.history.push(snapshot());
        if (state.history.length > HISTORY_LIMIT) state.history.shift();
        state.future = [];
      }

      function undo() {
        if (!state.history.length) return false;
        state.future.push(snapshot());
        restore(state.history.pop());
        return true;
      }

      function redo() {
        if (!state.future.length) return false;
        state.history.push(snapshot());
        restore(state.future.pop());
        return true;
      }

      function clear() {
        if (state.hd) leaveHd();
        pushHistory();
        state.field = createField(state.width, state.height);
        state.starterSeed = null;
        state.rivers = [];
        state.labels = [];
        state.realms = [];
        state.cities = [];
        state.roads = [];
        state.ranges = [];
        state.rangeLayer = null;
        state.regions = [];
        state.regionMask = null;
        state.cover = null;
        state.coverSurface = null;
        state.coverShown = null;
        state.selected = null;
        state.activeRiver = null;
        state.activeRealm = null;
        state.activeRoad = null;
        state.activeRegion = null;
        closeLabelEditor();
        rebuildSurface();
        requestDraw();
        scheduleDraft();
      }

      function scatterContinents(seed) {
        const resolved = Number.isInteger(seed)
          ? seed : Math.floor(Math.random() * 1e6);
        const kind = node('world-canvas-template')?.value || 'scatter';
        if (state.hd) leaveHd();
        pushHistory();
        replaceField(
          templateField(kind, state.width, state.height, resolved),
          { starterSeed: resolved });
        const seedInput = node('world-canvas-seed');
        if (seedInput) seedInput.value = String(resolved);
        return resolved;
      }

      /* ---- undo kept between sessions ---------------------------------- */

      /* The history is kept beside the draft and names the draft it leads
         to, so a draft another window wrote since, or one cleared, never
         gets it back. Surfaces are kept as the cells each step changed
         against the step after it, the newest against the present. Inside
         an HD region the steps are the region's own; what is kept is what
         folding it back would leave: the world's steps and the region as one. */
      const undoTools = globalThis.AtlasPersistentUndo || null;
      const keptHistory = context.keptHistory !== undefined ? context.keptHistory
        : (undoTools?.store?.() || null);
      const KEPT_HISTORY_KEY = 'world-canvas:draft';

      function encodeKeptSteps(tip, rows) {
        const fields = undoTools.encodeChain(tip.field, rows.map(row => row.field));
        const covers = undoTools.encodeChain(tip.cover, rows.map(row => row.cover || null));
        return rows.map((row, index) => ({ ...row, field: fields[index], cover: covers[index] }));
      }

      function decodeKeptSteps(tip, rows) {
        const fields = undoTools.decodeChain(tip.field, rows.map(row => row.field));
        const covers = undoTools.decodeChain(tip.cover || null, rows.map(row => row.cover || null));
        return rows.map((row, index) => ({ ...row, field: fields[index], cover: covers[index] }));
      }

      function keepHistory(text, whole) {
        if (!keptHistory || !undoTools) return;
        const parent = state.hd?.parent;
        const undo = parent ? [...parent.history, parent.snapshot] : state.history;
        const redo = parent ? [] : state.future;
        if (!undo.length && !redo.length) {
          keptHistory.later(KEPT_HISTORY_KEY, () => null, 0);
          return;
        }
        // Encoded now: the surface under the brush changes in place.
        const tip = { field: Float32Array.from(whole.field), cover: state.cover ? Uint8Array.from(state.cover) : null };
        const plan = {
          description: { editor: 'world-canvas', scope: 'app', base: undoTools.hashText(text) },
          stacks: { undo: encodeKeptSteps(tip, undo), redo: encodeKeptSteps(tip, redo), extra: tip },
          limits: { steps: HISTORY_LIMIT },
        };
        keptHistory.later(KEPT_HISTORY_KEY, () => plan, 0);
      }

      async function restoreKeptHistory(text) {
        if (!keptHistory || !undoTools) return;
        const kept = await keptHistory.take(KEPT_HISTORY_KEY, undoTools.hashText(text));
        // Only onto the draft as it was read, with nothing drawn since.
        if (state.history.length || state.future.length || state.hd || !state.field) return;
        if (kept.status === 'stale') {
          notice('Undo steps from an earlier session were set aside: this drawing was changed elsewhere since they were kept.');
          return;
        }
        if (kept.status !== 'ok' || !kept.extra?.field) return;
        try {
          state.history = decodeKeptSteps(kept.extra, kept.undo);
          state.future = decodeKeptSteps(kept.extra, kept.redo);
        } catch (_error) {
          state.history = [];
          state.future = [];
        }
        if (state.open) syncControls();
      }

      keptHistory?.onCleared?.(() => {
        state.history = [];
        state.future = [];
        if (state.hd) { state.hd.parent.history = []; }
        if (state.open) syncControls();
      });

      /* ---- drafts ------------------------------------------------------ */

      function saveDraft() {
        if (!storage?.setItem || !state.field) return false;
        try {
          const whole = state.hd ? foldCurrent() : state;
          const text = serializeDraft(
            whole.field, whole.width, whole.height, {
              strokes: state.strokes,
              tools: [...state.tools],
              starterSeed: state.starterSeed,
              rivers: whole.rivers,
              riversMode: riversMode(),
              labels: whole.labels,
              outlines: whole.outlines,
              realms: state.realms,
              cities: state.cities,
              roads: state.roads,
              ranges: whole.ranges,
              regions: state.regions,
              cover: state.cover,
            });
          storage.setItem(DRAFT_KEY, text);
          keepHistory(text, whole);
          return true;
        } catch (_error) {
          return false;
        }
      }

      function scheduleDraft() {
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = schedule(() => {
          state.draftTimer = null;
          saveDraft();
        }, DRAFT_DELAY_MS);
      }

      function restoreDraft() {
        if (state.draftLoaded) return Boolean(state.field);
        state.draftLoaded = true;
        if (!storage?.getItem) return false;
        let draft = null;
        let text = '';
        try {
          text = storage.getItem(DRAFT_KEY) || '';
          draft = deserializeDraft(text);
        } catch (_error) {
          draft = null;
        }
        if (!draft) return false;
        restoreKeptHistory(text);
        state.width = draft.width;
        state.height = draft.height;
        state.field = draft.field;
        state.strokes = draft.strokes;
        state.tools = new Set(draft.tools);
        state.starterSeed = draft.starterSeed;
        state.rivers = draft.rivers;
        state.riversMode = draft.riversMode || 'author';
        state.labels = draft.labels;
        state.outlines = draft.outlines || [];
        state.realms = draft.realms || [];
        state.cities = draft.cities || [];
        state.roads = draft.roads || [];
        state.ranges = draft.ranges || [];
        state.regions = draft.regions || [];
        state.cover = draft.cover || null;
        state.coverSurface = null;
        state.surface = null;
        state.surfaceImage = null;
        state.shown = null;
        rebuildRangeLayer();
        rebuildRegionMask();
        return true;
      }

      function clearDraft() {
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = null;
        state.field = null;
        state.surface = null;
        state.surfaceImage = null;
        state.history = [];
        state.future = [];
        state.strokes = 0;
        state.tools = new Set();
        state.starterSeed = null;
        state.rivers = [];
        state.labels = [];
        state.selected = null;
        state.activeRiver = null;
        state.draftLoaded = false;
        keptHistory?.remove?.(KEPT_HISTORY_KEY);
        try {
          storage?.removeItem?.(DRAFT_KEY);
        } catch (_error) {
          /* a draft that cannot be removed is only a stale cache */
        }
        if (state.open) {
          rebuildSurface();
          requestDraw();
        }
        return true;
      }

      function hasDraft() {
        if (state.field) return fieldSummary(shownField()).land_share > 0;
        try {
          return Boolean(storage?.getItem?.(DRAFT_KEY));
        } catch (_error) {
          return false;
        }
      }

      /* ---- view ---------------------------------------------------------- */

      function stageSize() {
        const stage = node('world-canvas-stage');
        const rect = stage?.getBoundingClientRect?.();
        return {
          width: Math.max(1, Math.floor(rect?.width || stage?.clientWidth || 900)),
          height: Math.max(1, Math.floor(rect?.height || stage?.clientHeight || 450)),
        };
      }

      function fit() {
        const { width, height } = stageSize();
        state.view = fitView(width, height, state.width, state.height);
        requestDraw();
      }

      function setZoom(factor, screenX, screenY) {
        const { width, height } = stageSize();
        state.view = zoomAt(state.view, factor,
          screenX ?? width / 2, screenY ?? height / 2);
        requestDraw();
      }

      function requestDraw() {
        if (state.frame) return;
        state.frame = raf(() => {
          state.frame = 0;
          draw();
        });
      }

      function drawGraticule(ctx, ox, oy, drawWidth, drawHeight) {
        ctx.save();
        ctx.lineWidth = 1;
        const lines = [
          [0, 'rgba(255,255,255,0.32)'],
          [23.44, 'rgba(255,255,255,0.14)'], [-23.44, 'rgba(255,255,255,0.14)'],
          [66.56, 'rgba(255,255,255,0.14)'], [-66.56, 'rgba(255,255,255,0.14)'],
        ];
        for (const [latitude, colour] of lines) {
          const y = oy + ((90 - latitude) / 180) * drawHeight;
          ctx.strokeStyle = colour;
          ctx.beginPath();
          ctx.moveTo(ox, Math.round(y) + 0.5);
          ctx.lineTo(ox + drawWidth, Math.round(y) + 0.5);
          ctx.stroke();
        }
        ctx.strokeStyle = 'rgba(255,255,255,0.10)';
        for (let longitude = -150; longitude <= 150; longitude += 30) {
          const x = ox + ((longitude + 180) / 360) * drawWidth;
          ctx.beginPath();
          ctx.moveTo(Math.round(x) + 0.5, oy);
          ctx.lineTo(Math.round(x) + 0.5, oy + drawHeight);
          ctx.stroke();
        }
        ctx.restore();
      }

      function drawRiver(ctx, river, options = {}) {
        const points = river.points || [];
        if (!points.length) return;
        const width = Math.max(1.2, RIVER_WIDTH_PX * state.view.zoom * 0.6);
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(6, 20, 44, 0.6)';
        ctx.lineWidth = width + 2.4;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a'
          : options.active ? '#d6ecff' : '#5fb4ff';
        ctx.lineWidth = width;
        if (options.active) ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.setLineDash([]);
        const [sx, sy] = canvasToScreen(state.view, points[0][0], points[0][1]);
        ctx.beginPath();
        ctx.arc(sx, sy, Math.max(2.5, width * 0.9), 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
        if (points.length > 1) {
          const last = points[points.length - 1];
          const [mx, my] = canvasToScreen(state.view, last[0], last[1]);
          ctx.beginPath();
          ctx.arc(mx, my, Math.max(3, width * 1.2), 0, Math.PI * 2);
          ctx.fillStyle = options.selected ? '#ffd27a' : '#5fb4ff';
          ctx.fill();
        }
        ctx.restore();
      }

      function drawOutline(ctx, outline, options = {}) {
        const points = outline.points || [];
        if (!points.length) return;
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (!options.active) ctx.closePath();
        if (!options.active && points.length >= 3) {
          ctx.fillStyle = options.selected ? 'rgba(255, 210, 122, 0.22)' : 'rgba(223, 180, 95, 0.14)';
          ctx.fill();
        }
        ctx.strokeStyle = 'rgba(6, 20, 44, 0.7)';
        ctx.lineWidth = 3.4;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a' : options.active ? '#ffe9b8' : '#dfb45f';
        ctx.lineWidth = 1.6;
        ctx.setLineDash(options.active ? [5, 4] : [7, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        if (options.active && points.length > 1) {
          // The closing edge, so the shape about to be made is visible.
          const [ax, ay] = canvasToScreen(state.view, points[points.length - 1][0], points[points.length - 1][1]);
          const [bx, by] = canvasToScreen(state.view, points[0][0], points[0][1]);
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by);
          ctx.strokeStyle = 'rgba(255, 233, 184, 0.45)';
          ctx.setLineDash([2, 5]);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.arc(bx, by, 6, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(255, 233, 184, 0.35)';
          ctx.fill();
          ctx.strokeStyle = '#ffe9b8';
          ctx.lineWidth = 1.2;
          ctx.stroke();
        }
        ctx.restore();
      }

      function drawRangeDraft(ctx, range) {
        const points = range.points || [];
        if (!points.length) return;
        const breadth = Math.max(4, state.radius * 2 * state.view.zoom);
        ctx.save();
        ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(214, 188, 150, 0.16)';
        ctx.lineWidth = breadth;
        ctx.stroke();
        ctx.strokeStyle = '#f2dcb4';
        ctx.lineWidth = 1.6;
        ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }

      function outlineAt(sx, sy) {
        const threshold = 7;
        for (let index = state.outlines.length - 1; index >= 0; index -= 1) {
          const points = state.outlines[index].points;
          for (let i = 0; i < points.length; i += 1) {
            const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
            const [bx, by] = canvasToScreen(state.view, points[(i + 1) % points.length][0], points[(i + 1) % points.length][1]);
            const dx = bx - ax; const dy = by - ay;
            const len2 = dx * dx + dy * dy || 1;
            const t = Math.max(0, Math.min(1, ((sx - ax) * dx + (sy - ay) * dy) / len2));
            if (Math.hypot(sx - (ax + dx * t), sy - (ay + dy * t)) <= threshold) return index;
          }
        }
        return -1;
      }

      function labelFont(kind, zoom) {
        const style = LABEL_KINDS[kind] || LABEL_KINDS.place;
        const size = Math.max(10, Math.min(30, style.size * Math.sqrt(Math.max(zoom, 0.05)) * 1.15));
        return { style, size,
          font: `${style.italic ? 'italic ' : ''}${style.weight} ${size}px ${style.family}` };
      }

      function drawLabel(ctx, label, selected) {
        const { style, size, font } = labelFont(label.kind, state.view.zoom);
        const [x, y] = canvasToScreen(state.view, label.x, label.y);
        const text = style.upper ? label.text.toUpperCase() : label.text;
        ctx.save();
        ctx.font = font;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineJoin = 'round';
        const textY = style.dot ? y - size * 0.85 : y;
        ctx.lineWidth = Math.max(3, size * 0.28);
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
        ctx.strokeText(text, x, textY);
        ctx.fillStyle = selected ? '#ffd27a' : style.colour;
        ctx.fillText(text, x, textY);
        if (style.dot) {
          ctx.beginPath();
          ctx.arc(x, y, Math.max(2.5, size * 0.22), 0, Math.PI * 2);
          ctx.fillStyle = selected ? '#ffd27a' : style.colour;
          ctx.fill();
          ctx.lineWidth = 1.2;
          ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
          ctx.stroke();
        }
        ctx.restore();
      }

      /* ---- realms, cities and roads --------------------------------------- */

      function drawRealm(ctx, realm, options = {}) {
        const points = realm.points || [];
        if (points.length < 2) return;
        const colour = options.selected ? '#ffd27a' : (realm.colour || REALM_PALETTE[0]);
        ctx.save();
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (!options.active) ctx.closePath();
        if (!options.active && points.length >= 3) {
          ctx.fillStyle = colour;
          ctx.globalAlpha = 0.12;
          ctx.fill();
          ctx.globalAlpha = 1;
        }
        ctx.lineJoin = 'round';
        ctx.lineWidth = Math.max(1.5, 2.2 * Math.sqrt(state.view.zoom));
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.7)';
        ctx.stroke();
        ctx.lineWidth = Math.max(1, 1.4 * Math.sqrt(state.view.zoom));
        ctx.strokeStyle = colour;
        ctx.setLineDash(options.active ? [5, 4] : [9, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        if (!options.active && realm.name && points.length >= 3) {
          const [cx, cy] = polygonCentroid(points);
          const [x, y0] = canvasToScreen(state.view, cx, cy);
          const size = Math.max(11, Math.min(26, 15 * Math.sqrt(Math.max(state.view.zoom, 0.05)) * 1.15));
          // A capital tends to sit where the realm's name would; step above it.
          const crowded = (state.cities || []).some(city => {
            const [sx, sy] = canvasToScreen(state.view, city.x, city.y);
            return Math.abs(sx - x) < size * 6 && Math.abs(sy - y0) < size * 1.4;
          });
          const y = crowded ? y0 - size * 1.7 : y0;
          ctx.font = `700 ${size}px Cinzel, Georgia, serif`;
          ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          ctx.lineWidth = Math.max(3, size * 0.28);
          ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
          ctx.strokeText(realm.name.toUpperCase(), x, y);
          ctx.fillStyle = colour;
          ctx.fillText(realm.name.toUpperCase(), x, y);
        }
        ctx.restore();
      }

      function drawCity(ctx, city, selected) {
        const [x, y] = canvasToScreen(state.view, city.x, city.y);
        const zoom = Math.sqrt(Math.max(state.view.zoom, 0.05));
        const capital = city.kind === 'capital';
        const r = Math.max(3, (capital ? 6 : 4) * zoom);
        const colour = selected ? '#ffd27a' : (capital ? '#ffe2a8' : '#f4ecd8');
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.beginPath();
        if (capital) {
          for (let i = 0; i < 10; i += 1) {
            const angle = -Math.PI / 2 + i * Math.PI / 5;
            const radius = i % 2 ? r * 0.45 : r;
            const px = x + Math.cos(angle) * radius; const py = y + Math.sin(angle) * radius;
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.closePath();
        } else {
          ctx.rect(x - r * 0.8, y - r * 0.8, r * 1.6, r * 1.6);
        }
        ctx.fillStyle = colour;
        ctx.fill();
        ctx.lineWidth = 1.4;
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.9)';
        ctx.stroke();
        if (capital) {
          ctx.beginPath();
          ctx.arc(x, y, r * 1.7, 0, Math.PI * 2);
          ctx.lineWidth = 1.2;
          ctx.strokeStyle = colour;
          ctx.stroke();
        }
        const size = Math.max(10, Math.min(24, (capital ? 14 : 12) * zoom * 1.1));
        ctx.font = `${capital ? 700 : 600} ${size}px Inter, system-ui, sans-serif`;
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.lineWidth = Math.max(3, size * 0.28);
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
        ctx.strokeText(city.name, x + r * 2 + 3, y);
        ctx.fillStyle = colour;
        ctx.fillText(city.name, x + r * 2 + 3, y);
        ctx.restore();
      }

      function drawRoad(ctx, road, options = {}) {
        const points = road.points || [];
        if (points.length < 2 && !options.active) return;
        const width = Math.max(1.2, 2.4 * state.view.zoom * 0.6);
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.6)';
        ctx.lineWidth = width + 2;
        ctx.stroke();
        const sea = road.road_class === 'sea_lane'
          || (options.active && state.lastRoadClass === 'sea_lane');
        ctx.strokeStyle = options.selected ? '#ffd27a' : options.active
          ? (sea ? '#a9dcec' : '#f3dcc0') : (sea ? '#7fc4dc' : '#c9a27a');
        ctx.lineWidth = width;
        ctx.setLineDash(options.active ? [4, 4] : [8, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }

      function polylineAt(rows, sx, sy, closed, threshold = 7) {
        for (let index = rows.length - 1; index >= 0; index -= 1) {
          const points = rows[index].points;
          const count = closed ? points.length : points.length - 1;
          for (let i = 0; i < count; i += 1) {
            const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
            const next = points[(i + 1) % points.length];
            const [bx, by] = canvasToScreen(state.view, next[0], next[1]);
            const dx = bx - ax; const dy = by - ay;
            const len2 = dx * dx + dy * dy || 1;
            const t = Math.max(0, Math.min(1, ((sx - ax) * dx + (sy - ay) * dy) / len2));
            if (Math.hypot(sx - (ax + dx * t), sy - (ay + dy * t)) <= threshold) return index;
          }
        }
        return -1;
      }

      function realmAt(sx, sy) { return polylineAt(state.realms, sx, sy, true); }
      function roadAt(sx, sy) { return polylineAt(state.roads, sx, sy, false); }

      function cityAt(sx, sy) {
        for (let index = state.cities.length - 1; index >= 0; index -= 1) {
          const city = state.cities[index];
          const [x, y] = canvasToScreen(state.view, city.x, city.y);
          if (Math.hypot(sx - x, sy - y) <= 10) return index;
        }
        return -1;
      }

      function realmContaining(x, y) {
        for (let index = state.realms.length - 1; index >= 0; index -= 1) {
          if (pointInPolygon(x, y, state.realms[index].points, state.hd ? 0 : state.width)) {
            return state.realms[index];
          }
        }
        return null;
      }

      function finishRealm() {
        const realm = state.activeRealm;
        state.activeRealm = null;
        if (!realm || realm.points.length < 3 || state.realms.length >= MAX_REALMS) {
          requestDraw();
          return false;
        }
        pushHistory();
        const index = state.realms.length;
        state.realms.push({
          name: `Realm ${index + 1}`,
          colour: REALM_PALETTE[index % REALM_PALETTE.length],
          points: decimatePoints(realm.points, MAX_REALM_POINTS),
        });
        state.tools.add('realm');
        state.selected = { kind: 'realm', index };
        requestDraw();
        scheduleDraft();
        openEditor({ kind: 'realm', index });
        return true;
      }

      function cancelRealm() {
        state.activeRealm = null;
        state.drag = null;
        requestDraw();
      }

      function finishRoad() {
        const road = state.activeRoad;
        state.activeRoad = null;
        if (!road || road.points.length < 2 || state.roads.length >= MAX_ROADS) {
          requestDraw();
          return false;
        }
        pushHistory();
        const points = decimatePoints(road.points, MAX_ROAD_POINTS).map(point => [point[0], point[1]]);
        // An end drawn on a city is the city: it is put on the dot, so the
        // build joins the road to the town the city seats (world/recipe_roads.py).
        [0, points.length - 1].forEach(at => {
          const [sx, sy] = canvasToScreen(state.view, points[at][0], points[at][1]);
          const hit = cityAt(sx, sy);
          if (hit >= 0) points[at] = [state.cities[hit].x, state.cities[hit].y];
        });
        state.roads.push({ points, road_class: ROAD_RANKS.includes(state.lastRoadClass)
          ? state.lastRoadClass : 'spur' });
        state.tools.add('road');
        state.selected = { kind: 'road', index: state.roads.length - 1 };
        requestDraw();
        scheduleDraft();
        // Name it and give it a rank, as the Sculptor's Road tool asks.
        openEditor({ kind: 'road', index: state.roads.length - 1 });
        return true;
      }

      function cancelRoad() {
        state.activeRoad = null;
        state.drag = null;
        requestDraw();
      }

      /* ---- the minimap ----------------------------------------------------
         Shown only past fit zoom, where the stage no longer shows the whole
         world. It draws the same surface small and frames the visible part;
         dragging on it moves the view, which is what makes a planet-sized
         drawing workable one continent at a time. */
      let minimapDrag = false;
      function minimapNodes() {
        const wrap = node('world-canvas-minimap');
        return { wrap, canvas: node('world-canvas-minimap-canvas'),
          frame: wrap?.querySelector?.('.world-canvas-minimap-frame') };
      }
      function drawMinimap() {
        const { wrap, canvas, frame } = minimapNodes();
        if (!wrap || !canvas || !state.surface || !state.width) return;
        const { width: sw, height: sh } = stageSize();
        const fitted = fitView(sw, sh, state.width, state.height);
        const zoomed = state.view.zoom > fitted.zoom * 1.04;
        wrap.hidden = !zoomed;
        if (!zoomed) return;
        const mw = 220;
        const mh = Math.max(1, Math.round(mw * state.height / state.width));
        if (canvas.width !== mw || canvas.height !== mh) { canvas.width = mw; canvas.height = mh; }
        const ctx = canvas.getContext?.('2d');
        if (!ctx) return;
        ctx.imageSmoothingEnabled = true;
        ctx.drawImage(state.surface, 0, 0, mw, mh);
        const [x0, y0] = screenToCanvas(state.view, 0, 0);
        const [x1, y1] = screenToCanvas(state.view, sw, sh);
        const clamp01 = value => Math.min(1, Math.max(0, value));
        const left = clamp01(x0 / state.width);
        const top = clamp01(y0 / state.height);
        const right = clamp01(x1 / state.width);
        const bottom = clamp01(y1 / state.height);
        if (frame) {
          frame.style.left = `${(left * 100).toFixed(2)}%`;
          frame.style.top = `${(top * 100).toFixed(2)}%`;
          frame.style.width = `${(Math.max(0.01, right - left) * 100).toFixed(2)}%`;
          frame.style.height = `${(Math.max(0.01, bottom - top) * 100).toFixed(2)}%`;
        }
      }
      function minimapJump(event) {
        const { canvas } = minimapNodes();
        const box = canvas?.getBoundingClientRect?.();
        if (!box || !box.width) return;
        const fx = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
        const fy = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
        const { width: sw, height: sh } = stageSize();
        state.view = { ...state.view,
          x: sw / 2 - fx * state.width * state.view.zoom,
          y: sh / 2 - fy * state.height * state.view.zoom };
        requestDraw();
      }
      function onMinimapPointerDown(event) {
        if (event.button !== 0) return;
        event.preventDefault?.();
        event.stopPropagation?.();
        minimapDrag = true;
        minimapNodes().wrap?.setPointerCapture?.(event.pointerId);
        minimapJump(event);
      }
      function onMinimapPointerMove(event) {
        if (!minimapDrag) return;
        event.stopPropagation?.();
        minimapJump(event);
      }
      function onMinimapPointerUp(event) {
        if (!minimapDrag) return;
        event.stopPropagation?.();
        minimapDrag = false;
      }

      function draw() {
        const canvas = node('world-canvas-canvas');
        const ctx = canvas?.getContext?.('2d');
        if (!canvas || !ctx) return;
        ensureSurface();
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
        ctx.fillStyle = '#0b1526';
        ctx.fillRect(0, 0, width, height);
        const [ox, oy] = canvasToScreen(state.view, 0, 0);
        const drawWidth = state.width * state.view.zoom;
        const drawHeight = state.height * state.view.zoom;
        ctx.imageSmoothingEnabled = state.view.zoom < 3;
        if (state.surface) {
          ctx.drawImage(state.surface, ox, oy, drawWidth, drawHeight);
        }
        if (state.surface && !state.hd) {
          // The seam: a sliver of the far side on each edge says the
          // canvas wraps, which is the one thing a rectangle cannot say.
          const sliver = Math.min(drawWidth, 24);
          ctx.globalAlpha = 0.35;
          ctx.drawImage(state.surface, 0, 0, sliver / state.view.zoom, state.height,
            ox + drawWidth, oy, sliver, drawHeight);
          ctx.drawImage(state.surface,
            state.width - sliver / state.view.zoom, 0, sliver / state.view.zoom,
            state.height, ox - sliver, oy, sliver, drawHeight);
          ctx.globalAlpha = 1;
        }
        if (state.trace && state.traceOpacity > 0) {
          ctx.save();
          ctx.globalAlpha = state.traceOpacity;
          try { ctx.drawImage(state.trace, ox, oy, drawWidth, drawHeight); } catch (_error) { /* not decodable */ }
          ctx.restore();
        }
        if ((state.cover || state.regions.length) && !state.hd) {
          if (!state.coverSurface) rebuildCover();
          if (state.coverSurface) ctx.drawImage(state.coverSurface, ox, oy, drawWidth, drawHeight);
        }
        coastline?.draw(ctx, ox, oy, drawWidth, drawHeight);
        if (state.showGrid && !state.hd) drawGraticule(ctx, ox, oy, drawWidth, drawHeight);
        if (state.hd) {
          ctx.save();
          ctx.setLineDash([6, 4]);
          ctx.strokeStyle = 'rgba(223,180,95,0.9)';
          ctx.lineWidth = 2;
          ctx.strokeRect(ox + 1, oy + 1, drawWidth - 2, drawHeight - 2);
          ctx.restore();
        }
        drawMinimap();
        syncOutlineControls();
        ctx.strokeStyle = 'rgba(255,255,255,0.4)';
        ctx.lineWidth = 1;
        ctx.strokeRect(ox + 0.5, oy + 0.5, drawWidth, drawHeight);
        state.rivers.forEach((river, index) => drawRiver(ctx, river, {
          selected: state.selected?.kind === 'river' && state.selected.index === index,
        }));
        if (state.activeRiver) drawRiver(ctx, state.activeRiver, { active: true });
        state.outlines.forEach((outline, index) => drawOutline(ctx, outline, {
          selected: state.selected?.kind === 'outline' && state.selected.index === index }));
        if (state.activeOutline) drawOutline(ctx, state.activeOutline, { active: true });
        if (state.tool === 'range' || state.selected?.kind === 'range') {
          state.ranges.forEach((range, index) => {
            if (state.tool === 'range' || state.selected?.index === index) {
              drawRange(ctx, range, { selected: state.selected?.kind === 'range' && state.selected.index === index });
            }
          });
        }
        if (state.activeRange) drawRangeDraft(ctx, state.activeRange);
        if (!state.hd && (state.tool === 'region' || COVER_TOOL_IDS.includes(state.tool) || state.selected?.kind === 'region')) {
          state.regions.forEach((region, index) => drawRegion(ctx, region, {
            selected: state.selected?.kind === 'region' && state.selected.index === index }));
        }
        if (state.activeRegion) drawRegion(ctx, state.activeRegion, { active: true });
        if (!state.hd) {
          state.roads.forEach((road, index) => drawRoad(ctx, road, {
            selected: state.selected?.kind === 'road' && state.selected.index === index }));
          if (state.activeRoad) drawRoad(ctx, state.activeRoad, { active: true });
          state.realms.forEach((realm, index) => drawRealm(ctx, realm, {
            selected: state.selected?.kind === 'realm' && state.selected.index === index }));
          if (state.activeRealm) drawRealm(ctx, state.activeRealm, { active: true });
          state.cities.forEach((city, index) => drawCity(ctx, city,
            state.selected?.kind === 'city' && state.selected.index === index));
        }
        state.labels.forEach((label, index) => drawLabel(ctx, label,
          state.selected?.kind === 'label' && state.selected.index === index));
        const editable = editableSelection();
        if (editable) drawHandles(ctx, editable);
        if (state.pointer && (PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool))) {
          const [px, py] = canvasToScreen(state.view, state.pointer[0], state.pointer[1]);
          ctx.beginPath();
          ctx.arc(px, py, Math.max(2, state.radius * state.view.zoom), 0, Math.PI * 2);
          ctx.strokeStyle = state.tool === 'water' || state.tool === 'lower'
            ? 'rgba(142,197,255,0.9)' : 'rgba(255,255,255,0.85)';
          ctx.lineWidth = 1.5;
          ctx.stroke();
        }
        drawGeographyMarker(ctx);
        syncControls();
      }

      /* ---- geography notes ---------------------------------------------
         Rivers that climb, split or join two seas, ranges in a ruler line,
         coasts like a coin: read from the drawing a moment after it stops
         changing (web/geography-checks.js), counted on the Geography
         button, listed in a panel over the stage. */
      let geoTimer = null;
      let geoSignature = '';
      let geoResult = { notes: [], mistakes: 0, tips: 0 };
      let geoMarker = null;

      function geographyInput() {
        if (!state.field) return null;
        const size = state.width * state.height;
        const layer = state.rangeLayer && state.rangeLayer.length === size
          ? state.rangeLayer : null;
        let ground = state.field;
        if (layer) {
          ground = new Float32Array(size);
          for (let i = 0; i < size; i += 1) ground[i] = Math.min(1, state.field[i] + layer[i]);
        }
        return { ground, base: state.field, width: state.width, height: state.height,
          rivers: state.rivers, ranges: state.ranges };
      }

      function runGeography() {
        geoTimer = null;
        const checks = win?.AtlasGeographyChecks;
        const input = geographyInput();
        geoResult = checks && input ? checks.check(input)
          : { notes: [], mistakes: 0, tips: 0 };
        renderGeography();
      }

      function scheduleGeography() {
        const signature = [state.width, state.height, state.strokes,
          state.history.length, state.rivers.length, state.ranges.length,
          Boolean(state.field)].join('|');
        if (signature === geoSignature) return;
        geoSignature = signature;
        if (geoTimer) cancel(geoTimer);
        geoTimer = schedule(runGeography, 700);
      }

      function renderGeography() {
        const button = node('world-canvas-check');
        const panel = node('world-canvas-checks');
        const count = geoResult.notes.length;
        if (button) {
          button.textContent = count ? `Geography · ${count}` : 'Geography';
          button.classList?.toggle('has-mistakes', geoResult.mistakes > 0);
          button.setAttribute?.('aria-label', count
            ? `Geography notes: ${geoResult.mistakes} mistake${geoResult.mistakes === 1 ? '' : 's'}, ${geoResult.tips} tip${geoResult.tips === 1 ? '' : 's'}`
            : 'Geography notes: nothing to flag');
        }
        if (!panel || panel.hidden) return;
        const escape = value => String(value).replace(/[&<>"]/g, char => (
          { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[char]);
        panel.innerHTML = `<div class="world-canvas-checks-head"><strong>Geography notes</strong>
            <button type="button" class="btn btn-ghost btn-sm" data-geo-close data-panel-close aria-label="Close geography notes">×</button></div>
          ${count ? `<ol>${geoResult.notes.map((note, index) => `
            <li class="is-${note.kind}"><span class="geo-kind">${note.kind === 'mistake' ? 'Mistake' : 'Tip'}</span>
              <strong>${escape(note.title)}</strong><p>${escape(note.detail)}</p>
              <button type="button" class="text-btn" data-geo-show="${index}">Show on the map</button></li>`).join('')}</ol>`
            : '<p class="side-note">Nothing to flag: rivers run downhill to one sea, and the ranges and coasts read as grown rather than drawn.</p>'}`;
      }

      function toggleGeography(open) {
        const panel = node('world-canvas-checks');
        const button = node('world-canvas-check');
        if (!panel) return;
        panel.hidden = open === undefined ? !panel.hidden : !open;
        button?.setAttribute?.('aria-expanded', String(!panel.hidden));
        if (!panel.hidden) runGeography();
      }

      function showGeographyNote(index) {
        const note = geoResult.notes[Number(index)];
        if (!note) return;
        const { width: sw, height: sh } = stageSize();
        const zoom = Math.max(state.view.zoom, fitView(sw, sh, state.width, state.height).zoom * 2.5);
        state.view = { zoom, x: sw / 2 - note.x * zoom, y: sh / 2 - note.y * zoom };
        geoMarker = { x: note.x, y: note.y, until: Date.now() + 2600 };
        requestDraw();
        schedule(requestDraw, 2700);
      }

      function drawGeographyMarker(ctx) {
        if (!geoMarker || Date.now() > geoMarker.until) {
          geoMarker = null;
          return;
        }
        const [px, py] = canvasToScreen(state.view, geoMarker.x, geoMarker.y);
        ctx.save();
        ctx.beginPath();
        ctx.arc(px, py, 18, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(255,196,92,0.95)';
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.restore();
      }

      function syncControls() {
        scheduleGeography();
        const zoomLabel = node('world-canvas-zoom-label');
        if (zoomLabel) zoomLabel.textContent = `${Math.round(state.view.zoom * 100)}%`;
        const riversSelect = node('world-canvas-rivers-mode');
        if (riversSelect) riversSelect.value = riversMode();
        for (const tool of [...TOOL_IDS, 'pan']) {
          const button = node(`world-canvas-tool-${tool}`);
          if (!button) continue;
          button.classList?.toggle('active', state.tool === tool);
          button.setAttribute?.('aria-pressed', String(state.tool === tool));
        }
        for (const group of RAIL_GROUPS) {
          const active = state.group === group;
          const rail = node(`world-canvas-rail-${group}`);
          rail?.classList?.toggle('is-active', active);
          rail?.setAttribute?.('aria-pressed', String(active));
          node(`world-canvas-strip-${group}`)?.classList?.toggle('is-active', active);
        }
        const brush = node('world-canvas-brush');
        if (brush) {
          const brushed = PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool)
            || state.tool === 'islands' || state.tool === 'range';
          brush.classList?.toggle('is-active', brushed);
          brush.classList?.toggle('is-relief', RELIEF_TOOLS.includes(state.tool));
          // Islands fray their coasts with the same Rough edge as the brushes.
          brush.classList?.toggle('is-paint', PAINT_TOOLS.includes(state.tool) || state.tool === 'islands');
        }
        const bake = node('world-canvas-bake-ranges');
        if (bake) bake.disabled = !state.ranges.length;
        const radiusLabel = node('world-canvas-radius-label');
        if (radiusLabel) radiusLabel.textContent = String(Math.round(state.radius));
        const radius = node('world-canvas-radius');
        if (radius) {
          // Leave the thumb exactly where the hand put it as long as it still
          // means this radius: several positions round to the same small
          // brush, and snapping to the canonical one mid-drag is a stutter.
          const wanted = String(sliderFromRadius(state.radius, state.height));
          if (radius.value !== wanted
              && radiusFromSlider(radius.value, state.height) !== state.radius) {
            radius.value = wanted;
          }
          // The slider's own value is a position on a ratio scale, so it is
          // not the number to read out. The radius is.
          radius.setAttribute?.('aria-valuetext', `${Math.round(state.radius)} px`);
        }
        const undoButton = node('world-canvas-undo');
        if (undoButton) undoButton.disabled = !state.history.length;
        const redoButton = node('world-canvas-redo');
        if (redoButton) redoButton.disabled = !state.future.length;
        const summary = state.field ? fieldSummary(shownField()) : { land_share: 0 };
        const usable = summary.land_share >= MIN_LAND_SHARE
          && summary.land_share <= MAX_LAND_SHARE;
        const apply = node('world-canvas-apply');
        if (apply) {
          apply.disabled = !usable;
          apply.textContent = usable
            ? `Use this drawing (${(summary.land_share * 100).toFixed(1)}% land)`
            : summary.land_share < MIN_LAND_SHARE
              ? 'Raise some land first' : 'Leave some ocean first';
        }
        const download = node('world-canvas-download');
        if (download) download.disabled = !state.field;
        if (state.notice && Date.now() > state.notice.until) state.notice = null;
        const hdButton = node('world-canvas-hd');
        if (hdButton) {
          hdButton.setAttribute?.('aria-pressed', String(Boolean(state.hd)));
          hdButton.textContent = state.hd ? 'Fold back' : 'HD region';
          hdButton.classList?.toggle('active', Boolean(state.hd));
        }
        const banner = node('world-canvas-hd-banner');
        if (banner) banner.hidden = !state.hd;
        const bannerText = node('world-canvas-hd-text');
        if (bannerText && state.hd) {
          bannerText.textContent = `${state.hd.factor}× · ${state.hd.w} × ${state.hd.h} cells of the world, now ${state.width} × ${state.height}. Sculpt as normal; fold back when done.`;
        }
        const status = node('world-canvas-status');
        if (status && state.notice) {
          status.textContent = state.notice.text;
        } else if (status) {
          status.textContent = `${(summary.land_share * 100).toFixed(1)}% land · ${
            state.strokes} stroke${state.strokes === 1 ? '' : 's'}${
            state.rivers.length ? ` · ${state.rivers.length} river${state.rivers.length === 1 ? '' : 's'}` : ''}${
            state.labels.length ? ` · ${state.labels.length} label${state.labels.length === 1 ? '' : 's'}` : ''}${
            state.realms.length ? ` · ${state.realms.length} realm${state.realms.length === 1 ? '' : 's'}` : ''}${
            state.cities.length ? ` · ${state.cities.length} cit${state.cities.length === 1 ? 'y' : 'ies'}` : ''} · ${
            state.width}×${state.height} · sea level 0.50`;
        }
        const hint = node('world-canvas-hint');
        if (hint) {
          const paused = state.activeOutline ? ['outline', 'Outline'] : state.activeRiver ? ['river', 'River']
            : state.activeRange ? ['range', 'Range'] : state.activeRealm ? ['realm border', 'Realm border']
              : state.activeRoad ? ['road', 'Road'] : state.activeRegion ? ['region', 'Region'] : null;
          const editing = editableSelection();
          hint.textContent = editing
            ? `${editing.row.points.length} points · drag one to move it, a hollow midpoint to add one, double-click one to remove it · drag the line to move the whole ${
              editing.kind === 'region' ? 'region' : editing.kind}${editing.closed ? '' : ' · Shift+click past an end to lengthen it'}${
              editing.kind === 'range' ? ' · brush size and strength reshape it' : ''} · Delete removes it.`
            : state.tool === 'pan'
            ? (paused
              ? `Drag to pan. Unfinished ${paused[0]} kept: choose ${paused[1]} again to continue, Enter finishes, Esc discards.`
              : 'Drag to pan, scroll to zoom. Double-click fits the whole world.')
            : PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool) || state.tool === 'islands' || state.tool === 'range'
              ? `${TOOLS[state.tool].hint} [ and ] change the brush size; right-drag or hold Space to pan.`
              : TOOLS[state.tool].hint;
        }
        const sizeSelect = node('world-canvas-size');
        if (sizeSelect) {
          const key = state.hd ? `${state.hd.parent.width}x${state.hd.parent.height}` : `${state.width}x${state.height}`;
          if (CANVAS_SIZES[key] && sizeSelect.value !== key) sizeSelect.value = key;
          sizeSelect.disabled = Boolean(state.hd);
        }
        const readout = node('world-canvas-readout');
        if (readout) {
          if (state.pointer && state.field) {
            const [lon, lat] = state.hd
              ? canvasToGeo(state.pointer[0] / state.hd.factor + state.hd.x0,
                state.pointer[1] / state.hd.factor + state.hd.y0,
                state.hd.parent.width, state.hd.parent.height)
              : canvasToGeo(state.pointer[0], state.pointer[1], state.width, state.height);
            const h = sampleHeight(state.pointer[0], state.pointer[1]);
            const kind = h < SEA_LEVEL - 0.12 ? 'deep sea' : h < SEA_LEVEL ? 'shelf'
              : h < LAND_LEVEL + 0.04 ? 'lowland' : h < LAND_LEVEL + 0.16 ? 'hills'
              : h < LAND_LEVEL + 0.3 ? 'mountains' : 'high peaks';
            readout.textContent = `${Math.abs(lat).toFixed(1)}°${lat < 0 ? 'S' : 'N'} ${Math.abs(lon).toFixed(1)}°${lon < 0 ? 'W' : 'E'} · ${kind} · h ${h.toFixed(2)}`;
          } else {
            readout.textContent = '';
          }
        }
        const grid = node('world-canvas-grid');
        if (grid) grid.checked = state.showGrid;
      }

      /* ---- painting ------------------------------------------------------ */

      /* Alt is read from every pointer event as well as from the keys. A
         key-up the page never sees -- Alt+Tab, or Windows handing a lone Alt
         to the window's menu -- used to leave Alt "held", and from then on
         Land painted water and Water painted land until Alt was pressed
         again. The pointer event says what is really held. */
      function syncModifiers(event) {
        if (typeof event?.altKey !== 'boolean' || event.altKey === state.altHeld) return;
        state.altHeld = event.altKey;
        requestDraw();
      }

      /** The tool a stroke really uses: Alt inverts the ones with an opposite. */
      function effectiveTool() {
        return state.altHeld && INVERSE_TOOLS[state.tool]
          ? INVERSE_TOOLS[state.tool] : state.tool;
      }

      /* One Islands stroke: the ground as it began and the mass the stroke
         has laid so far, in buffers reused from stroke to stroke. */
      function islandBrush() {
        const size = state.width * state.height;
        if (state.islandBase?.length !== size) {
          state.islandBase = new Float32Array(size);
          state.islandMass = new Float32Array(size);
        }
        state.islandBase.set(state.field);
        state.islandMass.fill(0);
        return {
          base: state.islandBase, mass: state.islandMass, rough: state.rough,
          wrap: wrapsEdges(),
          noiseSeed: (Number.isInteger(state.starterSeed) ? state.starterSeed : 0) + state.strokes * 131 + 29,
        };
      }

      /* Painting carries across the east-west seam only when the author
         asks for it: most people draw a flat map, and a brush near the
         left edge leaving land on the right one read as a bug. An HD region
         is a window onto the world, so it never wraps. */
      function wrapsEdges() {
        return Boolean(state.wrapEdges) && !state.hd;
      }

      function brushAt(x, y) {
        return {
          tool: state.drag?.tool || effectiveTool(),
          x, y,
          radius: state.radius,
          strength: state.strength,
          hardness: state.hardness,
          target: state.drag?.target ?? LAND_LEVEL,
          wrap: wrapsEdges(),
          affect: state.affect,
          keepCoast: state.keepCoast,
          rough: state.rough,
          // Anchored to the canvas and the stroke count, so one stroke's
          // dabs share one ragged edge and the next stroke differs.
          seed: (Number.isInteger(state.starterSeed) ? state.starterSeed : 0) + 17,
        };
      }

      function pointerPosition(event) {
        const stage = node('world-canvas-stage');
        const rect = stage?.getBoundingClientRect?.() || { left: 0, top: 0 };
        return [event.clientX - rect.left, event.clientY - rect.top];
      }

      function panning(event) {
        return (state.tool === 'pan' && !coastline?.state.marking) || event.button === 1 || event.button === 2
          || state.spaceHeld;
      }

      function sampleHeight(x, y) {
        const shown = shownField();
        const column = wrapX(Math.floor(x), state.width);
        const row = Math.min(state.height - 1, Math.max(0, Math.floor(y)));
        return shown[row * state.width + column];
      }

      function riverAt(sx, sy) {
        let best = -1;
        let bestDistance = RIVER_HIT_PX;
        state.rivers.forEach((river, index) => {
          const points = river.points;
          for (let i = 1; i < points.length; i += 1) {
            const [ax, ay] = canvasToScreen(state.view, points[i - 1][0], points[i - 1][1]);
            const [bx, by] = canvasToScreen(state.view, points[i][0], points[i][1]);
            const distance = pointToSegmentDistance(sx, sy, ax, ay, bx, by);
            if (distance < bestDistance) {
              bestDistance = distance;
              best = index;
            }
          }
        });
        return best;
      }

      function labelAt(sx, sy) {
        let best = -1;
        let bestDistance = Infinity;
        state.labels.forEach((label, index) => {
          const { style, size } = labelFont(label.kind, state.view.zoom);
          const [x, y] = canvasToScreen(state.view, label.x, label.y);
          const textY = style.dot ? y - size * 0.85 : y;
          const halfWidth = Math.max(LABEL_HIT_PX, label.text.length * size * 0.3);
          const inside = Math.abs(sx - x) <= halfWidth
            && (Math.abs(sy - textY) <= size * 0.7 || Math.hypot(sx - x, sy - y) <= LABEL_HIT_PX);
          const distance = Math.hypot(sx - x, sy - textY);
          if (inside && distance < bestDistance) {
            bestDistance = distance;
            best = index;
          }
        });
        return best;
      }

      function finishRiver() {
        const river = state.activeRiver;
        state.activeRiver = null;
        if (!river || river.points.length < 2 || state.rivers.length >= MAX_RIVERS) {
          requestDraw();
          return false;
        }
        pushHistory();
        const points = decimatePoints(river.points, MAX_RIVER_POINTS);
        const row = { points };
        state.rivers.push(row);
        state.tools.add('river');
        state.selected = { kind: 'river', index: state.rivers.length - 1 };
        // The valley is carved into the picture, so the river can be moved
        // later and the ground beneath its old bed is still there.
        rebuildSurface(riverBounds(row, state.height));
        requestDraw();
        scheduleDraft();
        return true;
      }

      function finishOutline() {
        const outline = state.activeOutline;
        state.activeOutline = null;
        if (!outline || outline.points.length < 3 || state.outlines.length >= MAX_OUTLINES) {
          requestDraw();
          return false;
        }
        if (node('world-canvas-magnetic')?.checked && state.traceEdges) {
          const path = context.tracing.magneticPath(state.traceEdges, outline.points.at(-1), outline.points[0], state.width, state.height);
          outline.points.push(...path.slice(1, -1));
        }
        pushHistory();
        state.outlines.push({ points: decimatePoints(outline.points, MAX_OUTLINE_POINTS) });
        state.selected = { kind: 'outline', index: state.outlines.length - 1 };
        requestDraw();
        scheduleDraft();
        return true;
      }

      function cancelOutline() {
        state.activeOutline = null;
        state.drag = null;
        requestDraw();
      }

      function applyOutlines(mode) {
        if (state.activeOutline && state.activeOutline.points.length >= 3) finishOutline();
        if (!state.outlines.length) return false;
        ensureField();
        pushHistory();
        const seed = Number.isInteger(state.starterSeed) ? state.starterSeed : state.strokes + 17;
        // The fill's shore is as soft as the brush's: the same share of the
        // brush that the Land brush spends on its rim, so a filled coast and
        // a painted one meet without a cliff (and its shaded line) between.
        const feather = Math.max(3, Math.min(40,
          state.radius * (1 - state.hardness) * 0.5));
        const rect = fillOutlines(state.field, state.width, state.height,
          state.outlines, mode, seed, feather);
        state.outlines = [];
        state.selected = null;
        state.strokes += 1;
        state.tools.add('outline');
        if (rect) rebuildSurface(rect);
        requestDraw();
        scheduleDraft();
        return true;
      }

      function finishRange() {
        const range = state.activeRange;
        state.activeRange = null;
        if (!range || range.points.length < 2) { requestDraw(); return false; }
        if (state.ranges.length >= MAX_RANGES) {
          notice(`The canvas holds ${MAX_RANGES} ranges at most. Delete one to draw another.`);
          requestDraw();
          return false;
        }
        ensureField();
        pushHistory();
        const points = decimatePoints(range.points, MAX_RANGE_POINTS);
        // An end that lands on another range joins it: snapped exactly onto
        // that spine, and not tapered, so the crests meet at full height.
        const tolerance = RANGE_SNAP_PX / (state.view.zoom || 1);
        let joinStart = Boolean(range.joinStart);
        if (!joinStart) {
          const snap = rangeSnapPoint(state.ranges, points[0], tolerance);
          if (snap) { points[0] = snap; joinStart = true; }
        }
        const endSnap = rangeSnapPoint(state.ranges, points[points.length - 1], tolerance);
        if (endSnap) points[points.length - 1] = endSnap;
        const row = {
          points,
          halfWidth: state.radius, strength: state.strength,
          seed: (Number.isInteger(state.starterSeed) ? state.starterSeed : 0) + state.strokes * 13 + 5,
          joinStart,
          joinEnd: Boolean(endSnap),
        };
        state.ranges.push(row);
        if (joinStart || row.joinEnd) {
          notice(joinStart && row.joinEnd ? 'Range joined at both ends.'
            : 'Range joined to the one it touches.');
        }
        // One more range stamps onto the layer; a change to any range rebuilds it.
        if (!state.rangeLayer || state.rangeLayer.length !== state.width * state.height) {
          state.rangeLayer = new Float32Array(state.width * state.height);
        }
        raiseRange(state.rangeLayer, state.width, state.height, row.points,
          { halfWidth: row.halfWidth, strength: row.strength, seed: row.seed,
            joinStart: row.joinStart, joinEnd: row.joinEnd });
        state.strokes += 1;
        state.tools.add('range');
        // Left unselected, so the next press on it draws a branch rather
        // than dragging one of its points; a click selects it to reshape.
        state.selected = null;
        rebuildSurface(rangeBounds(row, state.height));
        rebuildCover();
        requestDraw();
        scheduleDraft();
        return true;
      }

      /* Fold every range into the ground itself: from then on the mountains
         are plain terrain every brush edits, and the range vectors are gone.
         Undoable like any stroke. */
      function bakeRanges() {
        if (!state.ranges.length) {
          notice('There are no ranges to bake.');
          requestDraw();
          return false;
        }
        ensureField();
        pushHistory();
        const layer = state.rangeLayer && state.rangeLayer.length === state.field.length
          ? state.rangeLayer : buildRangeLayer(state.ranges, state.width, state.height);
        for (let i = 0; i < state.field.length; i += 1) {
          if (layer[i] > 0) state.field[i] = Math.fround(Math.min(1, state.field[i] + layer[i]));
        }
        const count = state.ranges.length;
        state.ranges = [];
        state.rangeLayer = null;
        state.selected = null;
        state.strokes += 1;
        rebuildSurface();
        rebuildCover();
        notice(`${count} range${count === 1 ? '' : 's'} baked into the ground: sculpt them like any other terrain.`);
        requestDraw();
        scheduleDraft();
        return true;
      }

      /* The brush sliders reshape a selected range: size is its breadth,
         strength its height. The layer is rebuilt once the slider rests. */
      function reshapeSelectedRange() {
        if (state.selected?.kind !== 'range' || state.tool !== 'range') return false;
        const range = state.ranges[state.selected.index];
        if (!range) return false;
        if (!state.rangeRefresh) pushHistory();
        else cancel(state.rangeRefresh);
        range.halfWidth = state.radius;
        range.strength = state.strength;
        state.rangeRefresh = schedule(() => {
          state.rangeRefresh = null;
          rebuildRangeLayer();
          rebuildSurface(rangeBounds(range, state.height));
          rebuildCover();
          requestDraw();
          scheduleDraft();
        }, 160);
        requestDraw();
        return true;
      }

      /* ---- cover regions ------------------------------------------------ */
      function finishRegion() {
        const region = state.activeRegion;
        state.activeRegion = null;
        if (!region || region.points.length < 3 || state.regions.length >= MAX_REGIONS) {
          if (state.regions.length >= MAX_REGIONS) notice(`The canvas holds ${MAX_REGIONS} regions at most.`);
          requestDraw();
          return false;
        }
        pushHistory();
        state.regions.push({ cover: state.regionCover, points: decimatePoints(region.points, MAX_REGION_POINTS) });
        state.tools.add('region');
        state.selected = { kind: 'region', index: state.regions.length - 1 };
        rebuildRegionMask();
        rebuildCover();
        requestDraw();
        scheduleDraft();
        return true;
      }

      function cancelRegion() {
        state.activeRegion = null;
        state.drag = null;
        requestDraw();
      }

      function regionAt(sx, sy) {
        const edge = polylineAt(state.regions, sx, sy, true);
        if (edge >= 0) return edge;
        const [x, y] = screenToCanvas(state.view, sx, sy);
        for (let index = state.regions.length - 1; index >= 0; index -= 1) {
          if (pointInPolygon(x, y, state.regions[index].points, state.hd ? 0 : state.width)) return index;
        }
        return -1;
      }

      function rangeAt(sx, sy) { return polylineAt(state.ranges, sx, sy, false, 9); }

      function setRegionCover(cover) {
        if (!COVER_TOOLS.includes(cover)) return false;
        state.regionCover = cover;
        if (state.selected?.kind === 'region' && state.regions[state.selected.index]
            && state.regions[state.selected.index].cover !== cover) {
          pushHistory();
          state.regions[state.selected.index].cover = cover;
          rebuildRegionMask();
          rebuildCover();
          scheduleDraft();
        }
        requestDraw();
        return true;
      }

      /* ---- reshaping what is drawn ---------------------------------------
         Every vector on the canvas can be picked up again with its own
         tool: drag a point, pull a new one from a midpoint, double-click
         a point to remove it, drag the line to move the whole thing, or
         Shift+click past an end to lengthen a river, range or road. */
      const EDITABLE = Object.freeze({
        outline: { rows: () => state.outlines, closed: true, min: 3, hit: (sx, sy) => outlineAt(sx, sy) },
        river: { rows: () => state.rivers, closed: false, min: 2, hit: (sx, sy) => riverAt(sx, sy) },
        range: { rows: () => state.ranges, closed: false, min: 2, hit: (sx, sy) => rangeAt(sx, sy) },
        realm: { rows: () => state.realms, closed: true, min: 3, hit: (sx, sy) => realmAt(sx, sy) },
        road: { rows: () => state.roads, closed: false, min: 2, hit: (sx, sy) => roadAt(sx, sy) },
        region: { rows: () => state.regions, closed: true, min: 3, hit: (sx, sy) => regionAt(sx, sy) },
      });

      function activeDraftFor(kind) {
        return kind === 'outline' ? state.activeOutline : kind === 'river' ? state.activeRiver
          : kind === 'range' ? state.activeRange : kind === 'realm' ? state.activeRealm
            : kind === 'road' ? state.activeRoad : kind === 'region' ? state.activeRegion : null;
      }

      /* The selected vector, when its tool is in hand and nothing of that
         kind is half drawn. */
      function editableSelection() {
        const selected = state.selected;
        if (!selected || !EDITABLE[selected.kind] || state.tool !== selected.kind) return null;
        if (activeDraftFor(selected.kind)) return null;
        if (state.hd && ['realm', 'road', 'region'].includes(selected.kind)) return null;
        const row = EDITABLE[selected.kind].rows()[selected.index];
        return row ? { kind: selected.kind, index: selected.index, row, ...EDITABLE[selected.kind] } : null;
      }

      function vertexHit(points, sx, sy) {
        let best = -1; let bestDistance = HANDLE_PX;
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          const distance = Math.hypot(sx - x, sy - y);
          if (distance <= bestDistance) { bestDistance = distance; best = index; }
        });
        return best;
      }

      function midpointHit(points, sx, sy, closed) {
        const count = closed ? points.length : points.length - 1;
        let best = -1; let bestDistance = MIDPOINT_PX;
        for (let i = 0; i < count; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = canvasToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) <= MIDPOINT_PX * 4) continue;
          const distance = Math.hypot(sx - (ax + bx) / 2, sy - (ay + by) / 2);
          if (distance <= bestDistance) { bestDistance = distance; best = i; }
        }
        return best;
      }

      function canvasPoint(x, y) {
        return [Math.round(wrapX(x, state.width) * 100) / 100,
          Math.round(Math.min(state.height, Math.max(0, y)) * 100) / 100];
      }

      function vectorBounds(kind, row) {
        return kind === 'range' ? rangeBounds(row, state.height)
          : kind === 'river' ? riverBounds(row, state.height) : null;
      }

      /* What a moved or reshaped vector needs redone: a range its layer
         and the ground it covers, a river its valley, a region the cover. */
      function afterVectorChange(kind, row, before) {
        if (kind === 'range') {
          rebuildRangeLayer();
          rebuildSurface(unionRect(before, rangeBounds(row, state.height)));
          rebuildCover();
        } else if (kind === 'river') {
          rebuildSurface(unionRect(before, riverBounds(row, state.height)));
        } else if (kind === 'region') {
          rebuildRegionMask();
          rebuildCover();
        }
        requestDraw();
        scheduleDraft();
      }

      function removeVertex(editable, vertex) {
        const { kind, row, min } = editable;
        if (row.points.length <= min || !row.points[vertex]) return false;
        pushHistory();
        const before = vectorBounds(kind, row);
        row.points.splice(vertex, 1);
        afterVectorChange(kind, row, before);
        return true;
      }

      /* Lengthen an open line from whichever end is nearer the click. */
      function extendVector(editable, point) {
        const { kind, row } = editable;
        if (editable.closed) return false;
        const [sx, sy] = canvasToScreen(state.view, point[0], point[1]);
        const first = row.points[0]; const last = row.points[row.points.length - 1];
        const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
        const [lx, ly] = canvasToScreen(state.view, last[0], last[1]);
        pushHistory();
        const before = vectorBounds(kind, row);
        if (Math.hypot(sx - fx, sy - fy) < Math.hypot(sx - lx, sy - ly)) row.points.unshift(canvasPoint(point[0], point[1]));
        else row.points.push(canvasPoint(point[0], point[1]));
        afterVectorChange(kind, row, before);
        return true;
      }

      function drawHandles(ctx, editable) {
        const { row, closed } = editable;
        const points = row.points;
        ctx.save();
        ctx.lineWidth = 1.5;
        const count = closed ? points.length : points.length - 1;
        for (let i = 0; i < count; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = canvasToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) <= MIDPOINT_PX * 4) continue;
          ctx.beginPath();
          ctx.arc((ax + bx) / 2, (ay + by) / 2, 3.5, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(6, 14, 28, 0.9)';
          ctx.fill();
          ctx.strokeStyle = '#ffd27a';
          ctx.stroke();
        }
        points.forEach((point) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          ctx.fillStyle = '#ffd27a';
          ctx.strokeStyle = '#06101c';
          ctx.beginPath();
          ctx.rect(x - 4, y - 4, 8, 8);
          ctx.fill();
          ctx.stroke();
        });
        ctx.restore();
      }

      function drawRange(ctx, range, options = {}) {
        const points = range.points || [];
        if (points.length < 2) return;
        ctx.save();
        ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.55)';
        ctx.lineWidth = 3.2;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a' : 'rgba(242, 220, 180, 0.8)';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([7, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }

      function drawRegion(ctx, region, options = {}) {
        const points = region.points || [];
        if (points.length < 2) return;
        const colour = COVER_COLOURS[region.cover] || [200, 200, 200];
        ctx.save();
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (!options.active) ctx.closePath();
        if (options.active && points.length >= 3) {
          ctx.fillStyle = `rgba(${colour[0]}, ${colour[1]}, ${colour[2]}, 0.25)`;
          ctx.fill();
        }
        ctx.lineJoin = 'round';
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.6)';
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a' : `rgb(${colour[0]}, ${colour[1]}, ${colour[2]})`;
        ctx.lineWidth = 1.5;
        ctx.setLineDash(options.active ? [5, 4] : [8, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }

      function cancelRange() {
        state.activeRange = null;
        state.drag = null;
        requestDraw();
      }

      function weather() {
        ensureField();
        pushHistory();
        if (!weatherField(state.field, state.width, state.height)) {
          state.history.pop();
          return false;
        }
        state.strokes += 1;
        rebuildSurface();
        requestDraw();
        scheduleDraft();
        return true;
      }

      /* ---- HD region ------------------------------------------------------ */

      function notice(text, ms = 7000) {
        state.notice = { text, until: Date.now() + ms };
        requestDraw();
      }

      function visibleCanvasRect() {
        const { width: sw, height: sh } = stageSize();
        const [ax, ay] = screenToCanvas(state.view, 0, 0);
        const [bx, by] = screenToCanvas(state.view, sw, sh);
        const x0 = Math.max(0, Math.floor(ax));
        const y0 = Math.max(0, Math.floor(ay));
        const x1 = Math.min(state.width, Math.ceil(bx));
        const y1 = Math.min(state.height, Math.ceil(by));
        return { x0, y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0) };
      }

      function mapVectors(rivers, labels, outlines, map) {
        return {
          rivers: cloneVectors(rivers).map(river => ({ ...river, points: river.points.map(map) })),
          outlines: cloneVectors(outlines).map(outline => ({ ...outline, points: outline.points.map(map) })),
          labels: cloneVectors(labels).map(label => {
            const [x, y] = map([label.x, label.y]);
            return { ...label, x, y };
          }),
        };
      }

      function enterHd() {
        if (state.hd) return false;
        ensureField();
        const rect = visibleCanvasRect();
        if (rect.w >= state.width * 0.9 && rect.h >= state.height * 0.9) {
          notice('Zoom into a region first, then press HD region.');
          return false;
        }
        if (rect.w < HD_MIN_SIDE || rect.h < HD_MIN_SIDE / 2) {
          notice('Zoom out a touch — the region is too small.');
          return false;
        }
        const factor = hdFactor(rect.w, rect.h);
        if (factor < 2) {
          notice('Zoom in further — a region this large is already as fine as the HD grid goes.');
          return false;
        }
        const { x0, y0, w, h } = rect;
        const parentSnapshot = snapshot();
        const coarse = cropField(state.field, state.width, x0, y0, w, h);
        const fine = enlargeField(coarse, w, h, factor);
        amplifyDetail(fine, w * factor, h * factor, coarse, w, h, factor,
          ((state.starterSeed || 1) * 31 + x0 * 7 + y0 * 13) % 2147483647);
        conserveBlocks(fine, coarse, w, h, factor);
        const map = point => [(point[0] - x0) * factor, (point[1] - y0) * factor];
        const vectors = mapVectors(state.rivers, state.labels, state.outlines, map);
        const ranges = cloneVectors(state.ranges).map(range => ({
          ...range, points: range.points.map(map), halfWidth: range.halfWidth * factor }));
        state.hd = {
          x0, y0, w, h, factor,
          parent: {
            width: state.width, height: state.height, snapshot: parentSnapshot,
            history: state.history, future: state.future, radius: state.radius,
          },
        };
        state.field = fine;
        state.width = w * factor;
        state.height = h * factor;
        state.rivers = vectors.rivers;
        state.outlines = vectors.outlines;
        state.labels = vectors.labels;
        state.ranges = ranges;
        state.shown = null;
        rebuildRangeLayer();
        state.regionMask = null;
        state.coverShown = null;
        state.history = [];
        state.future = [];
        // The grid under the brush just got `factor` times finer, so the same
        // brush has to get `factor` times wider to cover the same ground. The
        // ceiling is a share of the canvas, and the canvas has just grown.
        state.radius = clampRadius(state.radius * factor, state.height);
        state.activeRiver = null;
        state.activeOutline = null;
        state.activeRange = null;
        state.selected = null;
        closeLabelEditor();
        state.surface = null;
        state.surfaceImage = null;
        rebuildSurface();
        fit();
        notice(`HD region ${factor}×: ${w} × ${h} cells of the world are now ${w * factor} × ${h * factor}. Sculpt as normal; press HD region again to fold it back.`, 9000);
        scheduleDraft();
        return true;
      }

      /* The whole world as it stands, with the HD patch folded in, without
         leaving the region. */
      function foldCurrent() {
        const hd = state.hd;
        const parent = hd.parent;
        const field = Float32Array.from(parent.snapshot.field);
        foldRegion(field, parent.width, state.field, hd.x0, hd.y0, hd.w, hd.h, hd.factor);
        const unmap = point => [
          Math.round((point[0] / hd.factor + hd.x0) * 100) / 100,
          Math.round((point[1] / hd.factor + hd.y0) * 100) / 100];
        const vectors = mapVectors(state.rivers, state.labels, state.outlines, unmap);
        const ranges = cloneVectors(state.ranges).map(range => ({
          ...range, points: range.points.map(unmap),
          halfWidth: Math.max(4, Math.round(range.halfWidth / hd.factor * 100) / 100) }));
        return { field, width: parent.width, height: parent.height, ...vectors, ranges };
      }

      function leaveHd() {
        const hd = state.hd;
        if (!hd) return false;
        const whole = foldCurrent();
        const parent = hd.parent;
        state.hd = null;
        state.history = parent.history;
        state.history.push(parent.snapshot);
        if (state.history.length > HISTORY_LIMIT) state.history.shift();
        state.future = [];
        state.field = whole.field;
        state.width = whole.width;
        state.height = whole.height;
        state.rivers = whole.rivers;
        state.outlines = whole.outlines;
        state.labels = whole.labels;
        state.ranges = whole.ranges;
        state.shown = null;
        rebuildRangeLayer();
        rebuildRegionMask();
        state.coverShown = null;
        state.radius = parent.radius;
        state.activeRiver = null;
        state.activeOutline = null;
        state.activeRange = null;
        state.selected = null;
        closeLabelEditor();
        state.surface = null;
        state.surfaceImage = null;
        rebuildSurface();
        const { width: sw, height: sh } = stageSize();
        const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM,
          Math.min(sw / Math.max(1, hd.w), sh / Math.max(1, hd.h)) * 0.9));
        state.view = {
          zoom,
          x: sw / 2 - (hd.x0 + hd.w / 2) * zoom,
          y: sh / 2 - (hd.y0 + hd.h / 2) * zoom,
        };
        notice('Folded the HD region back into the world. Undo restores the world as it was before.');
        requestDraw();
        scheduleDraft();
        return true;
      }

      function toggleHd() {
        return state.hd ? leaveHd() : enterHd();
      }

      function resizeCanvas(key) {
        const size = CANVAS_SIZES[key];
        if (!size) return false;
        const [newWidth, newHeight] = size;
        if (state.hd) leaveHd();
        if (newWidth === state.width && newHeight === state.height) return false;
        ensureField();
        pushHistory();
        const sx = newWidth / state.width;
        const sy = newHeight / state.height;
        const scalePoints = rows => rows.forEach(row => {
          row.points = row.points.map(point => [
            Math.round(point[0] * sx * 100) / 100, Math.round(point[1] * sy * 100) / 100]);
        });
        state.field = resampleField(state.field, state.width, state.height, newWidth, newHeight);
        scalePoints(state.rivers);
        scalePoints(state.outlines);
        scalePoints(state.realms);
        scalePoints(state.roads);
        scalePoints(state.ranges);
        scalePoints(state.regions);
        state.ranges.forEach(range => { range.halfWidth = Math.max(4, Math.round(range.halfWidth * sx)); });
        state.labels.forEach(label => {
          label.x = Math.round(label.x * sx * 100) / 100;
          label.y = Math.round(label.y * sy * 100) / 100;
        });
        state.cities.forEach(city => {
          city.x = Math.round(city.x * sx * 100) / 100;
          city.y = Math.round(city.y * sy * 100) / 100;
        });
        if (state.cover) {
          // Nearest-neighbour: a class raster must not be blended.
          const resized = new Uint8Array(newWidth * newHeight).fill(COVER_NONE);
          for (let y = 0; y < newHeight; y += 1) {
            const srcY = Math.min(state.height - 1, Math.floor(y / sy));
            for (let x = 0; x < newWidth; x += 1) {
              resized[y * newWidth + x] = state.cover[srcY * state.width + Math.min(state.width - 1, Math.floor(x / sx))];
            }
          }
          state.cover = resized;
          state.coverSurface = null;
        }
        state.width = newWidth;
        state.height = newHeight;
        // After the new size, not before: the brush ceiling is a share of the
        // canvas, so clamping against the old height would cap the brush at
        // the old canvas's maximum on the way up.
        state.radius = clampRadius(state.radius * sx, state.height);
        state.surface = null;
        state.surfaceImage = null;
        state.shown = null;
        state.activeOutline = null;
        state.activeRiver = null;
        state.activeRange = null;
        state.activeRegion = null;
        rebuildRangeLayer();
        rebuildRegionMask();
        state.coverShown = null;
        rebuildSurface();
        fit();
        scheduleDraft();
        return true;
      }

      function clearOutlines() {
        if (!state.outlines.length && !state.activeOutline) return false;
        pushHistory();
        state.outlines = [];
        state.activeOutline = null;
        state.selected = null;
        requestDraw();
        scheduleDraft();
        return true;
      }

      function roughen() {
        ensureField();
        pushHistory();
        const seed = Math.floor(Math.random() * 1e6);
        if (!roughenCoasts(state.field, state.width, state.height, seed)) {
          state.history.pop();
          return false;
        }
        state.strokes += 1;
        rebuildSurface();
        requestDraw();
        scheduleDraft();
        return true;
      }

      function syncOutlineControls() {
        const count = state.outlines.length + (state.activeOutline ? 1 : 0);
        const fillLand = node('world-canvas-fill-land');
        const fillWater = node('world-canvas-fill-water');
        const clearButton = node('world-canvas-outline-clear');
        const badge = node('world-canvas-outline-count');
        if (fillLand) fillLand.disabled = count === 0;
        if (fillWater) fillWater.disabled = count === 0;
        if (clearButton) clearButton.disabled = count === 0;
        if (badge) {
          badge.textContent = count ? String(count) : '';
          badge.hidden = count === 0;
        }
        const traceClear = node('world-canvas-trace-clear');
        if (traceClear) traceClear.disabled = !state.trace;
        const regionBadge = node('world-canvas-region-count');
        if (regionBadge) {
          regionBadge.textContent = state.regions.length ? String(state.regions.length) : '';
          regionBadge.hidden = state.regions.length === 0;
        }
        const rangeBadge = node('world-canvas-range-count');
        if (rangeBadge) {
          rangeBadge.textContent = state.ranges.length ? String(state.ranges.length) : '';
          rangeBadge.hidden = state.ranges.length === 0;
        }
        const regionCover = node('world-canvas-region-cover');
        if (regionCover && regionCover.value !== state.regionCover) regionCover.value = state.regionCover;
      }

      function openTraceFile(file) {
        if (!file || typeof win?.FileReader !== 'function') return;
        if (file.size > 32 * 1024 * 1024) { notice('Choose a reference image smaller than 32 MB.'); return; }
        const loadId = ++traceLoadId;
        const reader = new win.FileReader();
        reader.onerror = () => notice('That reference image could not be read.');
        reader.onload = () => {
          const image = new win.Image();
          image.onerror = () => notice('That reference image could not be decoded.');
          image.onload = () => {
            if (loadId !== traceLoadId) return;
            if (state.hd) leaveHd();
            state.trace = image;
            state.traceEdges = context.tracing?.imageEdges(image, createCanvas);
            setGroup('reference');
            coastline?.setReference(String(reader.result || ''));
            requestDraw();
          };
          image.src = String(reader.result || '');
        };
        reader.readAsDataURL(file);
      }

      function applyDetectedCoastline(image, result) {
        if (state.hd || result.width !== state.width || result.height !== state.height) return false;
        ensureField();
        const scratch = createCanvas();
        scratch.width = state.width; scratch.height = state.height;
        const ctx = scratch.getContext('2d');
        ctx.drawImage(image, 0, 0, state.width, state.height);
        const pixels = ctx.getImageData(0, 0, state.width, state.height).data;
        pushHistory();
        for (let i = 0; i < state.field.length; i += 1) {
          state.field[i] = pixels[i * 4] >= 128
            ? Math.max(state.field[i], LAND_LEVEL) : Math.min(state.field[i], OCEAN_LEVEL);
        }
        state.strokes += 1; state.tools.add('detect-coast'); state.starterSeed = null;
        rebuildSurface(); requestDraw(); scheduleDraft();
        return true;
      }

      function cancelRiver() {
        state.activeRiver = null;
        state.drag = null;
        requestDraw();
      }

      function deleteSelected() {
        const selected = state.selected;
        if (!selected) return false;
        const rows = selected.kind === 'river' ? state.rivers
          : selected.kind === 'outline' ? state.outlines
            : selected.kind === 'realm' ? state.realms
              : selected.kind === 'city' ? state.cities
                : selected.kind === 'road' ? state.roads
                  : selected.kind === 'range' ? state.ranges
                    : selected.kind === 'region' ? state.regions : state.labels;
        if (!rows[selected.index]) return false;
        pushHistory();
        const [removed] = rows.splice(selected.index, 1);
        state.selected = null;
        closeLabelEditor();
        if (selected.kind === 'range' || selected.kind === 'river' || selected.kind === 'region') {
          afterVectorChange(selected.kind, removed, vectorBounds(selected.kind, removed));
        }
        requestDraw();
        scheduleDraft();
        return true;
      }

      /* The one naming form on the canvas serves labels, realms and cities;
         the fields that do not apply to a kind are hidden. */
      function showEditorFields(kind) {
        node('world-canvas-label-kind')?.classList?.toggle('hidden', kind !== 'label');
        node('world-canvas-label-colour')?.classList?.toggle('hidden', kind !== 'realm');
        node('world-canvas-city-kind')?.classList?.toggle('hidden', kind !== 'city');
        node('world-canvas-city-realm')?.classList?.toggle('hidden', kind !== 'city');
        node('world-canvas-road-class')?.classList?.toggle('hidden', kind !== 'road');
        const eyebrow = node('world-canvas-label-eyebrow');
        if (eyebrow) {
          eyebrow.textContent = { realm: 'Realm', city: 'City', road: 'Road' }[kind] || 'Label';
        }
      }

      function openEditor(target) {
        if (target.kind === 'realm') return openRealmEditor(target);
        if (target.kind === 'city') return openCityEditor(target);
        if (target.kind === 'road') return openRoadEditor(target);
        return openLabelEditor(target);
      }

      function placeEditor(x, y) {
        const editor = node('world-canvas-label-editor');
        if (!editor) return;
        const [sx, sy] = canvasToScreen(state.view, x, y);
        const { width, height } = stageSize();
        editor.classList.remove('hidden');
        // Keep the whole card on the stage by its measured size: the city
        // form (name, kind, realm, buttons) is taller than a label's.
        const boxWidth = editor.offsetWidth || 290;
        const boxHeight = editor.offsetHeight || 190;
        if (editor.style) {
          editor.style.left = `${Math.max(8, Math.min(width - boxWidth - 8, sx + 14))}px`;
          editor.style.top = `${Math.max(8, Math.min(height - boxHeight - 8, sy + 14))}px`;
        }
        const text = node('world-canvas-label-text');
        text?.focus?.();
        text?.select?.();
        requestDraw();
      }

      function openRealmEditor(target) {
        const realm = state.realms[target.index];
        if (!realm || !node('world-canvas-label-editor')) return false;
        state.labelEditor = { kind: 'realm', index: target.index };
        showEditorFields('realm');
        const text = node('world-canvas-label-text');
        if (text) { text.value = realm.name; text.placeholder = 'Kingdom, empire, league…'; }
        const colour = node('world-canvas-label-colour');
        if (colour) colour.value = realm.colour;
        node('world-canvas-label-delete')?.classList?.remove('hidden');
        const [cx, cy] = polygonCentroid(realm.points);
        placeEditor(cx, cy);
        return true;
      }

      function openCityEditor(target) {
        if (!node('world-canvas-label-editor')) return false;
        const city = target.index !== undefined ? state.cities[target.index] : null;
        if (target.index !== undefined && !city) return false;
        state.labelEditor = city ? { kind: 'city', index: target.index } : { kind: 'city', x: target.x, y: target.y };
        showEditorFields('city');
        const text = node('world-canvas-label-text');
        if (text) { text.value = city?.name || ''; text.placeholder = 'City name'; }
        const kind = node('world-canvas-city-kind');
        if (kind) kind.value = city?.kind || state.lastCityKind || 'capital';
        const realmSelect = node('world-canvas-city-realm');
        if (realmSelect) {
          const inside = realmContaining(city ? city.x : target.x, city ? city.y : target.y);
          const wanted = city?.realm || inside?.name || '';
          realmSelect.innerHTML = '<option value="">No realm</option>'
            + state.realms.map(realm => `<option value="${escapeAttribute(realm.name)}">${escapeAttribute(realm.name)}</option>`).join('');
          realmSelect.value = state.realms.some(realm => realm.name === wanted) ? wanted : '';
        }
        node('world-canvas-label-delete')?.classList?.toggle('hidden', !city);
        placeEditor(city ? city.x : target.x, city ? city.y : target.y);
        return true;
      }

      /* A road's name and rank: the same two fields as the Sculptor's Road
         tool, carried into the world's own road (world/recipe_roads.py). A
         road keeps going without a name; the build names it after the towns
         it joins. */
      function openRoadEditor(target) {
        const road = state.roads[target.index];
        if (!road || !node('world-canvas-label-editor')) return false;
        state.labelEditor = { kind: 'road', index: target.index };
        showEditorFields('road');
        const text = node('world-canvas-label-text');
        if (text) { text.value = road.name || ''; text.placeholder = 'Named after the towns it joins'; }
        const rank = node('world-canvas-road-class');
        if (rank) rank.value = ROAD_RANKS.includes(road.road_class) ? road.road_class : 'spur';
        node('world-canvas-label-delete')?.classList?.remove('hidden');
        const middle = road.points[Math.floor((road.points.length - 1) / 2)];
        placeEditor(middle[0], middle[1]);
        return true;
      }

      function saveRoad(pending) {
        const road = state.roads[pending.index];
        if (!road) return false;
        const name = String(node('world-canvas-label-text')?.value ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const rawRank = String(node('world-canvas-road-class')?.value ?? '');
        const rank = ROAD_RANKS.includes(rawRank) ? rawRank : 'spur';
        pushHistory();
        if (name) road.name = name; else delete road.name;
        road.road_class = rank;
        state.lastRoadClass = rank;
        state.selected = { kind: 'road', index: pending.index };
        closeLabelEditor();
        requestDraw();
        scheduleDraft();
        return true;
      }

      function escapeAttribute(value) {
        return String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
          .replaceAll('>', '&gt;').replaceAll('"', '&quot;');
      }

      function openLabelEditor(target) {
        const editor = node('world-canvas-label-editor');
        if (!editor) return false;
        const label = target.index !== undefined ? state.labels[target.index] : null;
        if (target.index !== undefined && !label) return false;
        state.labelEditor = label ? { kind: 'label', index: target.index } : { kind: 'label', x: target.x, y: target.y };
        showEditorFields('label');
        const text = node('world-canvas-label-text');
        if (text) { text.value = label?.text || ''; text.placeholder = 'Name'; }
        const kind = node('world-canvas-label-kind');
        if (kind) kind.value = label?.kind || state.lastLabelKind || 'place';
        node('world-canvas-label-delete')?.classList?.toggle('hidden', !label);
        const [sx, sy] = canvasToScreen(state.view,
          label ? label.x : target.x, label ? label.y : target.y);
        const { width, height } = stageSize();
        if (editor.style) {
          editor.style.left = `${Math.max(8, Math.min(width - 260, sx + 14))}px`;
          editor.style.top = `${Math.max(8, Math.min(height - 120, sy + 14))}px`;
        }
        editor.classList.remove('hidden');
        text?.focus?.();
        text?.select?.();
        requestDraw();
        return true;
      }

      function closeLabelEditor() {
        node('world-canvas-label-editor')?.classList?.add('hidden');
        state.labelEditor = null;
      }

      function saveRealm(pending) {
        const realm = state.realms[pending.index];
        if (!realm) return false;
        const name = String(node('world-canvas-label-text')?.value ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const colour = String(node('world-canvas-label-colour')?.value ?? '');
        pushHistory();
        const previous = realm.name;
        realm.name = name || realm.name;
        if (/^#[0-9a-fA-F]{6}$/.test(colour)) realm.colour = colour.toLowerCase();
        // Cities keep following their realm when it is renamed.
        state.cities.forEach(city => { if (city.realm === previous) city.realm = realm.name; });
        closeLabelEditor();
        requestDraw();
        scheduleDraft();
        return true;
      }

      function saveCity(pending) {
        const name = String(node('world-canvas-label-text')?.value ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const rawKind = String(node('world-canvas-city-kind')?.value ?? '');
        const kind = CITY_KINDS[rawKind] ? rawKind : 'town';
        const realm = String(node('world-canvas-city-realm')?.value ?? '').trim();
        if (!name) {
          if (pending.index !== undefined) {
            state.selected = { kind: 'city', index: pending.index };
            return deleteSelected();
          }
          closeLabelEditor();
          return false;
        }
        pushHistory();
        state.lastCityKind = kind;
        if (pending.index !== undefined) {
          Object.assign(state.cities[pending.index], { name, kind, realm });
        } else {
          if (state.cities.length >= MAX_CITIES) { closeLabelEditor(); return false; }
          state.cities.push({ name, kind, realm, x: pending.x, y: pending.y });
          state.tools.add('city');
          state.selected = { kind: 'city', index: state.cities.length - 1 };
        }
        closeLabelEditor();
        requestDraw();
        scheduleDraft();
        return true;
      }

      function saveLabel() {
        const pending = state.labelEditor;
        if (!pending) return false;
        if (pending.kind === 'realm') return saveRealm(pending);
        if (pending.kind === 'city') return saveCity(pending);
        if (pending.kind === 'road') return saveRoad(pending);
        const text = String(node('world-canvas-label-text')?.value ?? '')
          .trim().slice(0, MAX_LABEL_CHARS);
        const rawKind = String(node('world-canvas-label-kind')?.value ?? '');
        const kind = LABEL_KINDS[rawKind] ? rawKind : 'place';
        if (!text) {
          if (pending.index !== undefined) {
            state.selected = { kind: 'label', index: pending.index };
            return deleteSelected();
          }
          closeLabelEditor();
          requestDraw();
          return false;
        }
        if (pending.index === undefined && state.labels.length >= MAX_LABELS) {
          closeLabelEditor();
          return false;
        }
        pushHistory();
        if (pending.index !== undefined) {
          state.labels[pending.index].text = text;
          state.labels[pending.index].kind = kind;
          state.selected = { kind: 'label', index: pending.index };
        } else {
          state.labels.push({ text, kind,
            x: Math.round(wrapX(pending.x, state.width) * 100) / 100,
            y: Math.round(Math.min(state.height, Math.max(0, pending.y)) * 100) / 100 });
          state.selected = { kind: 'label', index: state.labels.length - 1 };
        }
        state.lastLabelKind = kind;
        state.tools.add('label');
        closeLabelEditor();
        requestDraw();
        scheduleDraft();
        return true;
      }

      function onPointerDown(event) {
        if (!state.open) return;
        syncModifiers(event);
        if (event.target?.closest?.('#coast-detect-panel')) return;
        if (event.target?.closest?.('#world-canvas-label-editor')) return;
        /* preventDefault below stops the browser focusing the stage, so a
           select or slider used a moment ago would still own Enter and the
           keys. Take focus deliberately. */
        if (!event.target?.closest?.('input, select, textarea, button')) {
          node('world-canvas-stage')?.focus?.({ preventScroll: true });
        }
        const [sx, sy] = pointerPosition(event);
        if (state.labelEditor && !panning(event)) {
          // A click outside the open editor puts it away first.
          closeLabelEditor();
          requestDraw();
          return;
        }
        // Ctrl (or Cmd) + Space + drag zooms about the press point, as in
        // Krita; Space alone, the middle or right button, or the Pan tool pan.
        if (state.spaceHeld && (event.ctrlKey || event.metaKey) && event.button === 0) {
          state.drag = { kind: 'zoom', startY: sy, anchorX: sx, anchorY: sy,
            zoom: state.view.zoom };
          event.preventDefault?.();
          return;
        }
        if (panning(event)) {
          state.drag = { kind: 'pan', startX: sx, startY: sy,
            originX: state.view.x, originY: state.view.y };
          event.preventDefault?.();
          return;
        }
        // Shift + drag resizes the brush, as in Krita: the ring stays where
        // the press began and grows or shrinks with the drag.
        if (event.shiftKey && event.button === 0
            && (PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool)
              || state.tool === 'islands')) {
          state.drag = { kind: 'resize', startX: sx, radius: state.radius,
            anchor: screenToCanvas(state.view, sx, sy) };
          state.pointer = state.drag.anchor;
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (event.button !== 0) return;
        const point = screenToCanvas(state.view, sx, sy);
        if (coastline?.sample(point[0], point[1])) {
          if (Number.isInteger(event.pointerId)) node('world-canvas-stage')?.setPointerCapture?.(event.pointerId);
          event.preventDefault?.(); return;
        }
        if (!TOOLS[state.tool]) return;
        if (COVER_TOOL_IDS.includes(state.tool)) {
          if (state.hd) return;
          pushHistory();
          ensureCover();
          const value = state.tool === 'uncover' ? COVER_NONE : COVER_TOOLS.indexOf(state.tool);
          const rect = stampCover(state.cover, shownField(), state.width, state.height,
            point[0], point[1], state.radius, value, wrapsEdges());
          state.drag = { kind: 'cover', last: point, value, changed: Boolean(rect) };
          if (rect) rebuildCover();
          state.pointer = point;
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.hd && ['realm', 'road', 'city', 'region'].includes(state.tool)) {
          notice('Fold the HD region back first: borders, cities, roads and cover regions are drawn on the whole world.');
          return;
        }
        const editable = editableSelection();
        if (editable) {
          const vertex = vertexHit(editable.row.points, sx, sy);
          if (vertex >= 0) {
            state.drag = { kind: 'vertex', editable, vertex, moved: false,
              before: vectorBounds(editable.kind, editable.row) };
            event.preventDefault?.();
            return;
          }
          const segment = midpointHit(editable.row.points, sx, sy, editable.closed);
          if (segment >= 0) {
            pushHistory();
            const before = vectorBounds(editable.kind, editable.row);
            editable.row.points.splice(segment + 1, 0, canvasPoint(point[0], point[1]));
            state.drag = { kind: 'vertex', editable, vertex: segment + 1, moved: true, before };
            event.preventDefault?.();
            requestDraw();
            return;
          }
          if (event.shiftKey && !editable.closed) {
            extendVector(editable, point);
            event.preventDefault?.();
            return;
          }
          if (editable.hit(sx, sy) === editable.index) {
            state.drag = { kind: 'moveVector', editable, startX: sx, startY: sy, moved: false,
              origin: editable.row.points.map(row => [row[0], row[1]]),
              before: vectorBounds(editable.kind, editable.row) };
            event.preventDefault?.();
            return;
          }
        }
        if (state.tool === 'region') {
          if (state.activeRegion) {
            const first = state.activeRegion.points[0];
            const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
            if (state.activeRegion.points.length >= 3 && Math.hypot(sx - fx, sy - fy) <= 8) {
              finishRegion();
              event.preventDefault?.();
              return;
            }
            state.activeRegion.points.push(point);
          } else {
            const hit = regionAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'region', index: hit };
              requestDraw();
              return;
            }
            state.selected = null;
            state.activeRegion = { cover: state.regionCover, points: [point] };
          }
          state.drag = { kind: 'region', lastX: sx, lastY: sy };
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'realm') {
          if (state.activeRealm) {
            const first = state.activeRealm.points[0];
            const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
            if (state.activeRealm.points.length >= 3 && Math.hypot(sx - fx, sy - fy) <= 8) {
              finishRealm();
              event.preventDefault?.();
              return;
            }
            state.activeRealm.points.push(point);
          } else {
            const hit = realmAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'realm', index: hit };
              openEditor({ kind: 'realm', index: hit });
              requestDraw();
              return;
            }
            state.selected = null;
            state.activeRealm = { points: [point] };
          }
          state.drag = { kind: 'realm', lastX: sx, lastY: sy };
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'road') {
          if (state.activeRoad) {
            state.activeRoad.points.push(point);
          } else {
            const hit = roadAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'road', index: hit };
              openEditor({ kind: 'road', index: hit });
              requestDraw();
              return;
            }
            state.selected = null;
            state.activeRoad = { points: [point] };
          }
          state.drag = { kind: 'road', lastX: sx, lastY: sy };
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'city') {
          const hit = cityAt(sx, sy);
          if (hit >= 0) {
            state.selected = { kind: 'city', index: hit };
            state.drag = { kind: 'city', index: hit, startX: sx, startY: sy,
              originX: state.cities[hit].x, originY: state.cities[hit].y, moved: false };
          } else {
            state.selected = null;
            openEditor({ kind: 'city', x: point[0], y: point[1] });
          }
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'river') {
          if (state.activeRiver) {
            state.activeRiver.points.push(point);
          } else {
            const hit = riverAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'river', index: hit };
              requestDraw();
              return;
            }
            state.selected = null;
            state.activeRiver = { points: [point] };
          }
          state.drag = { kind: 'river', lastX: sx, lastY: sy };
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'range') {
          let pressedOn = -1;
          if (state.activeRange) state.activeRange.points.push(point);
          else {
            // A click on a range selects it; a press that drags away from it
            // starts a new range joined to it at that point -- a branch that
            // meets its trunk at full height instead of in a notch.
            pressedOn = rangeAt(sx, sy);
            const snapped = pressedOn >= 0
              ? rangeSnapPoint(state.ranges, point, RANGE_SNAP_PX / state.view.zoom)
              : null;
            state.selected = null;
            state.activeRange = { points: [snapped || point], joinStart: Boolean(snapped) };
          }
          state.drag = { kind: 'range', lastX: sx, lastY: sy, startX: sx, startY: sy,
            pressedOn };
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'islands') {
          pushHistory();
          state.islandSeed = (state.islandSeed * 9301 + 49297) % 233280;
          const brush = islandBrush();
          const rect = sprinkleIslands(state.field, state.width, state.height,
            point[0], point[1], state.radius, state.strength, state.islandSeed + state.strokes, brush);
          state.drag = { kind: 'islands', last: point, changed: Boolean(rect?.changed), brush };
          if (rect) rebuildSurface(rect);
          state.pointer = point;
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'outline') {
          if (state.activeOutline) {
            const first = state.activeOutline.points[0];
            const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
            if (state.activeOutline.points.length >= 3 && Math.hypot(sx - fx, sy - fy) <= 8) {
              finishOutline();
              event.preventDefault?.();
              return;
            }
            if (node('world-canvas-magnetic')?.checked && state.traceEdges) {
              const path = context.tracing.magneticPath(state.traceEdges,
                state.activeOutline.points.at(-1), point, state.width, state.height);
              state.activeOutline.points.push(...path.slice(1));
            } else state.activeOutline.points.push(point);
          } else {
            const hit = outlineAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'outline', index: hit };
              requestDraw();
              return;
            }
            state.selected = null;
            state.activeOutline = { points: [point] };
          }
          state.drag = { kind: 'outline', lastX: sx, lastY: sy };
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (state.tool === 'label') {
          const hit = labelAt(sx, sy);
          if (hit >= 0) {
            state.selected = { kind: 'label', index: hit };
            state.drag = { kind: 'label', index: hit, startX: sx, startY: sy,
              originX: state.labels[hit].x, originY: state.labels[hit].y, moved: false };
          } else {
            state.selected = null;
            openLabelEditor({ x: point[0], y: point[1] });
          }
          event.preventDefault?.();
          requestDraw();
          return;
        }
        pushHistory();
        state.drag = {
          kind: 'paint', last: point, changed: false,
          target: sampleHeight(point[0], point[1]),
          // Fixed for the stroke: letting go of Alt half-way through must
          // not turn the rest of a Water stroke back into Land.
          tool: effectiveTool(),
        };
        const rect = stamp(state.field, state.width, state.height,
          brushAt(point[0], point[1]));
        state.drag.changed = rect.changed;
        rebuildSurface(rect);
        state.pointer = point;
        event.preventDefault?.();
        requestDraw();
      }

      function onPointerMove(event) {
        const coastPoint = screenToCanvas(state.view, ...pointerPosition(event));
        if (coastline?.move(coastPoint[0], coastPoint[1])) return;
        if (!state.open) return;
        syncModifiers(event);
        const [sx, sy] = pointerPosition(event);
        state.pointer = screenToCanvas(state.view, sx, sy);
        if (!state.drag) {
          requestDraw();
          return;
        }
        if (state.drag.kind === 'pan') {
          state.view = { ...state.view,
            x: state.drag.originX + (sx - state.drag.startX),
            y: state.drag.originY + (sy - state.drag.startY) };
          requestDraw();
          return;
        }
        if (state.drag.kind === 'zoom') {
          // Drag up to zoom in, down to zoom out.
          const target = state.drag.zoom * Math.exp(-(sy - state.drag.startY) / 160);
          state.view = zoomAt(state.view, target / (state.view.zoom || 1),
            state.drag.anchorX, state.drag.anchorY);
          requestDraw();
          return;
        }
        if (state.drag.kind === 'resize') {
          setRadius(state.drag.radius * Math.pow(2, (sx - state.drag.startX) / 120));
          state.pointer = state.drag.anchor;
          requestDraw();
          return;
        }
        if (state.drag.kind === 'river') {
          if (state.activeRiver
              && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 3) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            state.activeRiver.points.push(state.pointer);
          }
          requestDraw();
          return;
        }
        if (state.drag.kind === 'range') {
          if (state.activeRange
              && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 4) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            state.activeRange.points.push(state.pointer);
          }
          requestDraw();
          return;
        }
        if (state.drag.kind === 'islands') {
          const [lx, ly] = state.drag.last;
          if (Math.hypot(state.pointer[0] - lx, state.pointer[1] - ly) >= state.radius * 0.8) {
            state.islandSeed = (state.islandSeed * 9301 + 49297) % 233280;
            const rect = sprinkleIslands(state.field, state.width, state.height,
              state.pointer[0], state.pointer[1], state.radius, state.strength, state.islandSeed + state.strokes,
              state.drag.brush);
            state.drag.last = state.pointer;
            if (rect) { state.drag.changed = state.drag.changed || rect.changed; rebuildSurface(rect); }
          }
          requestDraw();
          return;
        }
        if (state.drag.kind === 'outline') {
          if (state.activeOutline
              && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 3) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            state.activeOutline.points.push(state.pointer);
          }
          requestDraw();
          return;
        }
        if (state.drag.kind === 'cover') {
          const value = state.drag.value;
          const [lx, ly] = state.drag.last;
          const steps = Math.max(1, Math.ceil(Math.hypot(state.pointer[0] - lx, state.pointer[1] - ly) / Math.max(1, state.radius * 0.35)));
          let changed = false;
          for (let i = 1; i <= steps; i += 1) {
            const t = i / steps;
            const rect = stampCover(state.cover, shownField(), state.width, state.height,
              lx + (state.pointer[0] - lx) * t, ly + (state.pointer[1] - ly) * t,
              state.radius, value, wrapsEdges());
            changed = changed || Boolean(rect);
          }
          state.drag.last = state.pointer;
          if (changed) { state.drag.changed = true; rebuildCover(); }
          requestDraw();
          return;
        }
        if (state.drag.kind === 'vertex') {
          const { editable, vertex } = state.drag;
          if (!state.drag.moved) { pushHistory(); state.drag.moved = true; }
          editable.row.points[vertex] = canvasPoint(state.pointer[0], state.pointer[1]);
          requestDraw();
          return;
        }
        if (state.drag.kind === 'moveVector') {
          if (!state.drag.moved && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) { pushHistory(); state.drag.moved = true; }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          const { editable } = state.drag;
          editable.row.points = state.drag.origin.map(point => canvasPoint(point[0] + dx, point[1] + dy));
          requestDraw();
          return;
        }
        if (state.drag.kind === 'realm' || state.drag.kind === 'road' || state.drag.kind === 'region') {
          const active = state.drag.kind === 'realm' ? state.activeRealm
            : state.drag.kind === 'road' ? state.activeRoad : state.activeRegion;
          if (active && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 3) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            active.points.push(state.pointer);
          }
          requestDraw();
          return;
        }
        if (state.drag.kind === 'city') {
          const city = state.cities[state.drag.index];
          if (!city) return;
          if (!state.drag.moved
              && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) {
            pushHistory();
            state.drag.moved = true;
          }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          city.x = Math.round(wrapX(state.drag.originX + dx, state.width) * 100) / 100;
          city.y = Math.round(Math.min(state.height, Math.max(0, state.drag.originY + dy)) * 100) / 100;
          requestDraw();
          return;
        }
        if (state.drag.kind === 'label') {
          const label = state.labels[state.drag.index];
          if (!label) return;
          if (!state.drag.moved
              && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) {
            pushHistory();
            state.drag.moved = true;
          }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          label.x = Math.round(wrapX(state.drag.originX + dx, state.width) * 100) / 100;
          label.y = Math.round(Math.min(state.height, Math.max(0, state.drag.originY + dy)) * 100) / 100;
          requestDraw();
          return;
        }
        const rect = strokeSegment(state.field, state.width, state.height,
          state.drag.last, state.pointer, brushAt(0, 0));
        state.drag.last = state.pointer;
        if (rect) {
          state.drag.changed = state.drag.changed || rect.changed;
          rebuildSurface(rect);
        }
        requestDraw();
      }

      /* A freehand outline that comes back to its own first point closes on
         release, once it has been somewhere: a wiggle around the start is
         not a coast. */
      function outlineEndsMeet() {
        const points = state.activeOutline?.points;
        if (!points || points.length < 3) return false;
        const [fx, fy] = canvasToScreen(state.view, points[0][0], points[0][1]);
        const [lx, ly] = canvasToScreen(state.view, points[points.length - 1][0], points[points.length - 1][1]);
        if (Math.hypot(lx - fx, ly - fy) > 8) return false;
        return points.some((point) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          return Math.hypot(x - fx, y - fy) >= 24;
        });
      }

      function onPointerUp() {
        coastline?.endStroke();
        if ((state.drag?.kind === 'vertex' || state.drag?.kind === 'moveVector') && state.drag.moved) {
          const { editable, before } = state.drag;
          state.drag = null;
          afterVectorChange(editable.kind, editable.row, before);
          return;
        }
        if (state.drag?.kind === 'region' && state.activeRegion && state.activeRegion.points.length >= 3) {
          const points = state.activeRegion.points;
          const [fx, fy] = canvasToScreen(state.view, points[0][0], points[0][1]);
          const [lx, ly] = canvasToScreen(state.view, points[points.length - 1][0], points[points.length - 1][1]);
          const spans = points.some((point) => {
            const [x, y] = canvasToScreen(state.view, point[0], point[1]);
            return Math.hypot(x - fx, y - fy) >= 24;
          });
          if (Math.hypot(lx - fx, ly - fy) <= 8 && spans) {
            state.drag = null;
            finishRegion();
            return;
          }
        }
        if (state.drag?.kind === 'outline' && outlineEndsMeet()) {
          state.drag = null;
          finishOutline();
          return;
        }
        if (state.drag?.kind === 'range' && state.drag.pressedOn >= 0
            && state.activeRange?.points.length === 1
            && Math.hypot(state.drag.lastX - state.drag.startX,
              state.drag.lastY - state.drag.startY) < 4) {
          // It was a click on a range, not the start of a branch.
          const index = state.drag.pressedOn;
          state.activeRange = null;
          state.drag = null;
          state.selected = { kind: 'range', index };
          requestDraw();
          return;
        }
        if (state.drag?.kind === 'label') {
          if (state.drag.moved) scheduleDraft();
          else openLabelEditor({ index: state.drag.index });
        }
        if (state.drag?.kind === 'city') {
          if (state.drag.moved) scheduleDraft();
          else openEditor({ kind: 'city', index: state.drag.index });
        }
        if (state.drag?.kind === 'cover') {
          if (state.drag.changed) {
            state.strokes += 1;
            state.tools.add(state.tool);
            scheduleDraft();
          } else {
            state.history.pop();
          }
        }
        if (state.drag?.kind === 'islands') {
          if (state.drag.changed) {
            state.strokes += 1;
            state.tools.add('islands');
            scheduleDraft();
          } else {
            state.history.pop();
          }
        }
        if (state.drag?.kind === 'paint') {
          if (state.drag.changed) {
            state.strokes += 1;
            state.tools.add(state.tool);
            scheduleDraft();
          } else {
            // Nothing moved: do not spend an undo step on it.
            state.history.pop();
          }
        }
        state.drag = null;
        requestDraw();
      }

      function onPointerLeave() {
        state.pointer = null;
        onPointerUp();
      }

      function onWheel(event) {
        if (!state.open) return;
        if (event.target?.closest?.('#coast-detect-panel')) return;
        event.preventDefault?.();
        const [sx, sy] = pointerPosition(event);
        setZoom(event.deltaY < 0 ? 1.18 : 1 / 1.18, sx, sy);
      }

      function onDoubleClick(event) {
        if (!state.open) return;
        if (event.target?.closest?.('#coast-detect-panel')) return;
        event.preventDefault?.();
        const editable = editableSelection();
        if (editable) {
          const [sx, sy] = pointerPosition(event);
          const vertex = vertexHit(editable.row.points, sx, sy);
          if (vertex >= 0) { removeVertex(editable, vertex); return; }
        }
        if (state.tool === 'region' && state.activeRegion) {
          if (state.activeRegion.points.length > 3) state.activeRegion.points.pop();
          finishRegion();
          return;
        }
        if (state.tool === 'river' && state.activeRiver) {
          // A double-click lands two identical points; drop the extra one.
          if (state.activeRiver.points.length > 2) state.activeRiver.points.pop();
          finishRiver();
          return;
        }
        if (state.tool === 'outline' && state.activeOutline) {
          if (state.activeOutline.points.length > 3) state.activeOutline.points.pop();
          finishOutline();
          return;
        }
        if (state.tool === 'range' && state.activeRange) {
          if (state.activeRange.points.length > 2) state.activeRange.points.pop();
          finishRange();
          return;
        }
        if (state.tool === 'realm' && state.activeRealm) {
          if (state.activeRealm.points.length > 3) state.activeRealm.points.pop();
          finishRealm();
          return;
        }
        if (state.tool === 'road' && state.activeRoad) {
          if (state.activeRoad.points.length > 2) state.activeRoad.points.pop();
          finishRoad();
          return;
        }
        if (state.tool === 'pan') fit();
      }

      function setTool(tool) {
        if (tool !== 'pan' && !TOOLS[tool]) return false;
        coastline?.stopMarking();
        // Pan pauses whatever is being drawn: the river, outline, range,
        // realm or road continues from the same point once its tool is
        // chosen again. Pan used to finish it, so moving the map to reach
        // a hidden stretch ended an outline with a straight edge back to
        // its start. Choosing another drawing tool still finishes it.
        const pausing = tool === 'pan';
        if (state.activeRiver && tool !== 'river' && !pausing) finishRiver();
        if (state.activeOutline && tool !== 'outline' && !pausing) finishOutline();
        if (state.activeRange && tool !== 'range' && !pausing) finishRange();
        if (state.activeRealm && tool !== 'realm' && !pausing) finishRealm();
        if (state.activeRoad && tool !== 'road' && !pausing) finishRoad();
        if (state.activeRegion && tool !== 'region' && !pausing) finishRegion();
        if (tool !== state.tool) state.selected = null;
        // A cover brush also chooses the cover the next region takes.
        if (COVER_TOOLS.includes(tool)) state.regionCover = tool;
        state.tool = tool;
        if (TOOL_GROUPS[tool]) {
          state.group = TOOL_GROUPS[tool];
          state.groupTools = { ...(state.groupTools || {}), [state.group]: tool };
        }
        const stage = node('world-canvas-stage');
        if (stage?.style) stage.style.cursor = tool === 'pan' ? 'grab' : 'crosshair';
        requestDraw();
        return true;
      }

      /* Front a rail group. Groups that hold tools pick up the tool last used
         there, so the strip and the hand agree; World and Reference only
         show their controls. */
      function setGroup(group) {
        if (!RAIL_GROUPS.includes(group)) return false;
        state.group = group;
        const tools = [...TOOL_IDS, 'pan'].filter(tool => TOOL_GROUPS[tool] === group);
        if (tools.length && !tools.includes(state.tool)) {
          const remembered = state.groupTools?.[group];
          setTool(tools.includes(remembered) ? remembered : tools[0]);
        }
        requestDraw();
        return true;
      }

      /** Set the brush radius in canvas pixels. The slider hands over a
          position rather than a radius; everything else here speaks radii. */
      function setRadius(value) {
        state.radius = clampRadius(value, state.height);
        reshapeSelectedRange();
        requestDraw();
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }

      /* The app's confirm dialog sits over the canvas; its keys are its own. */
      function dialogOpen() {
        return doc.getElementById?.('text-input-modal')?.getAttribute?.('aria-hidden') === 'false';
      }

      function onKeyDown(event) {
        if (!state.open || dialogOpen() || event.defaultPrevented) return;
        const editing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(
          event.target?.tagName || '');
        if (event.key === 'Escape') {
          if (state.labelEditor) closeLabelEditor();
          else if (state.activeRiver) cancelRiver();
          else if (state.activeOutline) cancelOutline();
          else if (state.activeRange) cancelRange();
          else if (state.activeRealm) cancelRealm();
          else if (state.activeRoad) cancelRoad();
          else if (state.activeRegion) cancelRegion();
          else close();
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (event.key === 'Alt') {
          // Alt inverts the brush for as long as it is held.
          state.altHeld = true;
          event.preventDefault?.();
          requestDraw();
          return;
        }
        if (editing) return;
        if (event.key === 'Enter' && state.activeRiver) {
          finishRiver();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeOutline) {
          finishOutline();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRealm) {
          finishRealm();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRoad) {
          finishRoad();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRange) {
          finishRange();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRegion) {
          finishRegion();
          event.preventDefault?.();
          return;
        }
        if ((event.key === 'Delete' || event.key === 'Backspace') && state.selected) {
          deleteSelected();
          event.preventDefault?.();
          return;
        }
        const meta = event.metaKey || event.ctrlKey;
        if ((event.key === 'z' || event.key === 'Z') && meta) {
          if (event.shiftKey) redo(); else undo();
          event.preventDefault?.();
        } else if ((event.key === 'y' || event.key === 'Y') && meta) {
          redo();
          event.preventDefault?.();
        } else if (event.key === '[') {
          setRadius(state.radius / 1.25);
        } else if (event.key === ']') {
          setRadius(state.radius * 1.25);
        } else if (event.key === ' ') {
          state.spaceHeld = true;
          event.preventDefault?.();
        } else if (event.key === '+' || event.key === '=') {
          setZoom(1.25);
        } else if (event.key === '-') {
          setZoom(1 / 1.25);
        } else if (event.key === '0') {
          fit();
        } else if (event.key === 'h' || event.key === 'H') {
          event.preventDefault?.();
          toggleHd();
        } else if (event.key === 'p' || event.key === 'P') {
          setTool('pan');
        } else {
          const tool = TOOL_IDS.find(id => TOOLS[id].key === event.key);
          if (tool) setTool(tool);
        }
      }

      function onKeyUp(event) {
        if (event.key === ' ') state.spaceHeld = false;
        if (event.key === 'Alt') {
          state.altHeld = false;
          requestDraw();
        }
      }

      /* ---- files ---------------------------------------------------------- */

      /* Painted cover with the regions over it, or nothing when neither
         holds a class. */
      function coverForExport() {
        const cover = state.coverShown || rebuildCoverShown();
        return cover && coverSummary(cover).painted_share > 0 ? cover : null;
      }

      function drawingResult() {
        ensureField();
        const summary = fieldSummary(shownField());
        return {
          name: 'drawn-world.png',
          data_url: heightfieldDataUrl(
            shownField(), state.width, state.height, createCanvas),
          width: state.width,
          height: state.height,
          land_share: summary.land_share,
          highest: summary.highest,
          strokes: state.strokes,
          tools: [...state.tools],
          starter_seed: state.starterSeed,
          rivers: state.rivers.map(river => ({
            points: river.points.map(point => [point[0], point[1]]),
            geo: river.points.map(point => canvasToGeo(point[0], point[1], state.width, state.height)),
          })),
          // Whose rivers this world gets. The surface above already agrees:
          // it carries the drawn valleys only when the answer is "mine".
          rivers_mode: riversMode(),
          labels: state.labels.map((label) => {
            const [lon, lat] = canvasToGeo(label.x, label.y, state.width, state.height);
            return { text: label.text, kind: label.kind, x: label.x, y: label.y, lon, lat };
          }),
          realms: state.realms.map(realm => ({
            name: realm.name, colour: realm.colour,
            points: realm.points.map(point => [point[0], point[1]]),
            geo: realm.points.map(point => canvasToGeo(point[0], point[1], state.width, state.height)),
          })),
          cities: state.cities.map((city) => {
            const [lon, lat] = canvasToGeo(city.x, city.y, state.width, state.height);
            return { name: city.name, kind: city.kind, realm: city.realm, x: city.x, y: city.y, lon, lat };
          }),
          // Roads and sea lanes drawn with the Road tool, each with the name
          // and rank the author gave it (a sea lane has no road rank).
          ...Object.fromEntries([['roads', false], ['sea_lanes', true]].map(([key, sea]) => [key,
            state.roads.filter(road => (road.road_class === 'sea_lane') === sea).map(road => ({
              points: road.points.map(point => [point[0], point[1]]),
              geo: road.points.map(point => canvasToGeo(point[0], point[1], state.width, state.height)),
              ...(road.name ? { name: road.name } : {}),
              ...(sea ? {} : { road_class: ROAD_RANKS.includes(road.road_class) ? road.road_class : 'spur' }),
            }))])),
          cover: coverForExport() ? {
            data_url: coverDataUrl(coverForExport(), state.width, state.height, createCanvas),
            classes: [...COVER_TOOLS],
            summary: coverSummary(coverForExport()),
          } : null,
        };
      }

      function apply() {
        if (state.hd) leaveHd();
        ensureField();
        const summary = fieldSummary(shownField());
        if (summary.land_share < MIN_LAND_SHARE
            || summary.land_share > MAX_LAND_SHARE) {
          return false;
        }
        const result = drawingResult();
        if (!result.data_url) return false;
        saveDraft();
        close();
        if (onApply) onApply(result);
        return true;
      }

      async function download() {
        if (state.hd) leaveHd();
        let result = drawingResult();
        if (!result.data_url) return false;
        const format = node('world-canvas-save-format')?.value || 'png';
        if (format !== 'png') {
          const button = node('world-canvas-download');
          try {
            const fetch = context.fetch || win.fetch.bind(win);
            // The server builds the mesh or tile set from the drawing; the
            // button shows it is working and waits for it.
            const { response, data } = await trackWork(async () => {
              const answer = await fetch('/api/world-canvas/export', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ format, data_url: result.data_url }),
              });
              return { response: answer, data: await answer.json() };
            }, { control: button, working: 'Saving…',
              notice: { title: 'Still saving the drawing',
                detail: `The ${format.toUpperCase()} is being built from the drawing on the server.` } });
            if (!response.ok) throw new Error(data.error || 'Could not save this drawing.');
            result = data;
          } catch (error) {
            const status = node('world-canvas-status');
            if (status) status.textContent = error.message;
            return false;
          }
        }
        if (typeof context.download === 'function') {
          context.download(result.name, result.data_url);
          return true;
        }
        const link = doc.createElement?.('a');
        if (!link) return false;
        link.href = result.data_url;
        link.download = result.name;
        link.click?.();
        return true;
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

      async function openDrawingFile(file) {
        if (state.hd) leaveHd();
        if (!file || !FileReaderClass) return false;
        const dataUrl = await new Promise((resolve) => {
          const reader = new FileReaderClass();
          reader.onload = () => resolve(reader.result);
          reader.onerror = () => resolve(null);
          reader.readAsDataURL(file);
        });
        const image = await loadImage(dataUrl);
        if (!image) return false;
        const scratch = createCanvas();
        if (!scratch) return false;
        scratch.width = state.width;
        scratch.height = state.height;
        const ctx = scratch.getContext('2d');
        ctx.drawImage(image, 0, 0, state.width, state.height);
        const pixels = ctx.getImageData(0, 0, state.width, state.height).data;
        pushHistory();
        replaceField(fieldFromPixels(pixels, state.width, state.height),
          { starterSeed: null });
        return true;
      }

      /* ---- lifecycle ----------------------------------------------------- */

      function open() {
        const modal = node('world-canvas');
        if (!modal) return false;
        init();
        restoreDraft();
        ensureField();
        modal.classList.remove('hidden');
        state.open = true;
        state.drag = null;
        state.activeRiver = null;
        state.selected = null;
        closeLabelEditor();
        rebuildSurface();
        const seedInput = node('world-canvas-seed');
        if (seedInput && state.starterSeed !== null) {
          seedInput.value = String(state.starterSeed);
        }
        setTool(state.tool);
        fit();
        node('world-canvas-stage')?.focus?.();
        return true;
      }

      function close() {
        const modal = node('world-canvas');
        modal?.classList.add('hidden');
        state.open = false;
        state.drag = null;
        state.pointer = null;
        state.activeRiver = null;
        closeLabelEditor();
        if (state.draftTimer) {
          cancel(state.draftTimer);
          state.draftTimer = null;
          saveDraft();
        }
        return true;
      }

      function init() {
        if (initialized) return true;
        const modal = node('world-canvas');
        const stage = node('world-canvas-stage');
        if (!modal || !stage) return false;
        initialized = true;
        listen(stage, 'pointerdown', onPointerDown);
        listen(stage, 'pointermove', onPointerMove);
        listen(stage, 'pointerup', onPointerUp);
        listen(stage, 'pointercancel', onPointerUp);
        listen(stage, 'pointerleave', onPointerLeave);
        listen(stage, 'wheel', onWheel, { passive: false });
        listen(stage, 'dblclick', onDoubleClick);
        listen(stage, 'contextmenu', event => event.preventDefault?.());
        const minimap = node('world-canvas-minimap');
        listen(minimap, 'pointerdown', onMinimapPointerDown);
        listen(minimap, 'pointermove', onMinimapPointerMove);
        listen(minimap, 'pointerup', onMinimapPointerUp);
        listen(minimap, 'pointercancel', onMinimapPointerUp);
        listen(minimap, 'wheel', event => event.stopPropagation?.());
        listen(minimap, 'dblclick', event => event.stopPropagation?.());
        listen(doc, 'keydown', onKeyDown);
        listen(doc, 'keyup', onKeyUp);
        // A window that loses focus never hears its held keys come up.
        listen(win, 'blur', () => {
          if (!state.altHeld && !state.spaceHeld) return;
          state.altHeld = false;
          state.spaceHeld = false;
          requestDraw();
        });
        listen(node('world-canvas-close'), 'click', close);
        listen(node('world-canvas-zoom-in'), 'click', () => setZoom(1.25));
        listen(node('world-canvas-zoom-out'), 'click', () => setZoom(1 / 1.25));
        listen(node('world-canvas-zoom-fit'), 'click', fit);
        listen(node('world-canvas-hd'), 'click', toggleHd);
        listen(node('world-canvas-hd-leave'), 'click', leaveHd);
        listen(node('world-canvas-undo'), 'click', undo);
        listen(node('world-canvas-redo'), 'click', redo);
        listen(node('world-canvas-clear'), 'click', () => {
          const kept = [
            state.strokes ? `${state.strokes} stroke${state.strokes === 1 ? '' : 's'}` : '',
            state.rivers.length ? `${state.rivers.length} river${state.rivers.length === 1 ? '' : 's'}` : '',
            state.ranges.length ? `${state.ranges.length} range${state.ranges.length === 1 ? '' : 's'}` : '',
            state.labels.length ? `${state.labels.length} label${state.labels.length === 1 ? '' : 's'}` : '',
            state.realms.length ? `${state.realms.length} realm${state.realms.length === 1 ? '' : 's'}` : '',
            state.cities.length ? `${state.cities.length} cit${state.cities.length === 1 ? 'y' : 'ies'}` : '',
            state.regions.length ? `${state.regions.length} cover region${state.regions.length === 1 ? '' : 's'}` : '',
          ].filter(Boolean);
          confirmThen({
            eyebrow: 'Draw your world',
            title: 'Return the whole canvas to open ocean?',
            description: `${kept.length ? `${kept.join(', ')} go` : 'Everything drawn goes'}. Undo brings the drawing back.`,
            confirmLabel: 'Clear the canvas',
          }, clear);
        });
        listen(node('world-canvas-apply'), 'click', apply);
        listen(node('world-canvas-download'), 'click', download);
        listen(node('world-canvas-starter'), 'click', () => {
          const raw = String(node('world-canvas-seed')?.value ?? '').trim();
          scatterContinents(/^-?\d+$/.test(raw) ? Number(raw) : null);
        });
        listen(node('world-canvas-open'), 'click', () => {
          node('world-canvas-file')?.click?.();
        });
        listen(node('world-canvas-check'), 'click', () => toggleGeography());
        listen(node('world-canvas-checks'), 'click', event => {
          const show = event.target?.closest?.('[data-geo-show]');
          if (show) showGeographyNote(show.dataset.geoShow);
          if (event.target?.closest?.('[data-geo-close]')) toggleGeography(false);
        });
        listen(node('world-canvas-file'), 'change', (event) => {
          const file = event.target?.files?.[0];
          openDrawingFile(file);
          if (event.target) event.target.value = '';
        });
        for (const tool of [...TOOL_IDS, 'pan']) {
          listen(node(`world-canvas-tool-${tool}`), 'click', () => setTool(tool));
        }
        for (const group of RAIL_GROUPS) {
          listen(node(`world-canvas-rail-${group}`), 'click', () => setGroup(group));
        }
        listen(node('world-canvas-close-head'), 'click', close);
        listen(node('world-canvas-fill-land'), 'click', () => applyOutlines('land'));
        listen(node('world-canvas-fill-water'), 'click', () => applyOutlines('water'));
        listen(node('world-canvas-outline-clear'), 'click', () => {
          const count = state.outlines.length + (state.activeOutline ? 1 : 0);
          if (!count) return;
          confirmThen({
            eyebrow: 'Draw your world',
            title: `Discard ${count} outline${count === 1 ? '' : 's'}?`,
            description: 'The outlines go without filling anything. Undo brings them back.',
            confirmLabel: 'Discard outlines',
          }, clearOutlines);
        });
        listen(node('world-canvas-roughen'), 'click', roughen);
        listen(node('world-canvas-weather'), 'click', weather);
        listen(node('world-canvas-size'), 'change', event => resizeCanvas(event.target?.value));
        listen(node('world-canvas-rivers-mode'), 'change', event => {
          state.riversMode = event.target?.value === 'generated'
            ? 'generated' : 'author';
          // The valleys are part of the surface, so the answer changes what
          // is on the canvas, not only what is sent: redraw it all and let
          // the author see the ground they are actually exporting.
          rebuildSurface(null);
          requestDraw();
          scheduleDraft();
          syncControls();
        });
        listen(node('world-canvas-trace-file'), 'change', event => {
          const file = event.target?.files?.[0];
          if (file) openTraceFile(file);
          if (event.target) event.target.value = '';
        });
        listen(node('world-canvas-trace-opacity'), 'input', event => {
          state.traceOpacity = clamp01(Number(event.target?.value) || 0);
          requestDraw();
        });
        listen(node('world-canvas-trace-clear'), 'click', () => confirmThen({
          eyebrow: 'Draw your world',
          title: 'Remove the reference picture?',
          description: 'The picture is only a guide under the canvas; nothing drawn changes. Choose it again to bring it back.',
          confirmLabel: 'Remove picture',
        }, () => {
          traceLoadId += 1;
          state.trace = null; state.traceEdges = null;
          coastline?.setReference(null);
          requestDraw();
        }));
        // A picture dropped on the canvas becomes the reference to trace over.
        listen(node('world-canvas-stage'), 'dragover', event => {
          if ([...(event.dataTransfer?.types || [])].includes('Files')) event.preventDefault?.();
        });
        listen(node('world-canvas-stage'), 'drop', event => {
          const file = event.dataTransfer?.files?.[0];
          if (!file || !String(file.type || '').startsWith('image/')) return;
          event.preventDefault?.();
          openTraceFile(file);
          notice('Reference image laid over the canvas. Lower its opacity in Reference.');
        });
        listen(node('world-canvas-label-editor'), 'submit', (event) => {
          event.preventDefault?.();
          saveLabel();
        });
        listen(node('world-canvas-label-save'), 'click', saveLabel);
        listen(node('world-canvas-label-cancel'), 'click', () => {
          closeLabelEditor();
          requestDraw();
        });
        listen(node('world-canvas-label-delete'), 'click', () => {
          if (state.labelEditor?.index === undefined) return;
          const kind = state.labelEditor.kind || 'label';
          const rows = kind === 'city' ? state.cities : kind === 'realm' ? state.realms
            : kind === 'road' ? state.roads : state.labels;
          const row = rows[state.labelEditor.index];
          const name = row?.text || row?.name || '';
          const what = { city: 'this city', realm: 'this realm', road: 'this road' }[kind] || 'this label';
          confirmThen({
            eyebrow: 'Draw your world',
            title: `Delete ${what}${name ? ` “${name}”` : ''}?`,
            description: 'Undo brings it back.',
            confirmLabel: 'Delete',
          }, () => {
            if (state.labelEditor?.index === undefined) return;
            state.selected = { kind, index: state.labelEditor.index };
            deleteSelected();
          });
        });
        const radiusSlider = node('world-canvas-radius');
        if (radiusSlider) {
          // The mapping lives here, so the element carries the position range
          // rather than a radius range that would have to be kept in step.
          radiusSlider.min = '0';
          radiusSlider.max = String(BRUSH_SLIDER_STEPS);
          radiusSlider.step = '1';
        }
        listen(radiusSlider, 'input', event => setRadius(
          radiusFromSlider(event.target.value, state.height)));
        listen(node('world-canvas-strength'), 'input', (event) => {
          state.strength = clamp01(Number(event.target.value) || 0.05);
          reshapeSelectedRange();
        });
        listen(node('world-canvas-region-cover'), 'change', (event) => {
          setRegionCover(event.target?.value);
        });
        listen(node('world-canvas-hardness'), 'input', (event) => {
          state.hardness = clamp01(Number(event.target.value) || 0);
        });
        listen(node('world-canvas-rough'), 'input', (event) => {
          state.rough = clamp01(Number(event.target.value) || 0);
          requestDraw();
        });
        listen(node('world-canvas-affect'), 'change', (event) => {
          const value = event.target?.value;
          state.affect = ['land', 'water'].includes(value) ? value : 'all';
          requestDraw();
        });
        listen(node('world-canvas-keep-coast'), 'change', (event) => {
          state.keepCoast = Boolean(event.target?.checked);
        });
        listen(node('world-canvas-wrap'), 'change', (event) => {
          state.wrapEdges = Boolean(event.target?.checked);
          requestDraw();
        });
        listen(node('world-canvas-bake-ranges'), 'click', bakeRanges);
        listen(node('world-canvas-grid'), 'change', (event) => {
          state.showGrid = Boolean(event.target.checked);
          requestDraw();
        });
        listen(win, 'resize', () => { if (state.open) requestDraw(); });
        return true;
      }

      function dispose() {
        traceLoadId += 1;
        coastline?.dispose();
        removeListeners.splice(0).forEach(remove => remove());
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = null;
        state.open = false;
        initialized = false;
      }

      return Object.freeze({
        open,
        close,
        init,
        dispose,
        apply,
        download,
        undo,
        redo,
        clear,
        clearDraft,
        hasDraft,
        restoreDraft,
        saveDraft,
        scatterContinents,
        setTool, setGroup, setRadius,
        drawingResult,
        openDrawingFile,
        openTraceFile,
        applyDetectedCoastline,
        finishRiver,
        cancelRiver,
        finishRange,
        bakeRanges,
        finishRegion,
        setRegionCover,
        shownField,
        deleteSelected,
        openLabelEditor,
        closeLabelEditor,
        saveLabel,
        enterHd,
        leaveHd,
        toggleHd,
        setZoom,
        fit,
        get state() { return state; },
      });
    }

    return {
      create,
      createField,
      falloff,
      stamp,
      strokeSegment,
      fieldSummary,
      starterField,
      colourTable,
      paintRegion,
      serializeDraft,
      deserializeDraft,
      heightfieldDataUrl,
      cropField, enlargeField, amplifyDetail, foldRegion, conserveBlocks, hdFactor,
      HD_MAX_WIDTH, HD_MAX_HEIGHT, HD_MAX_FACTOR,
      fieldFromPixels,
      canvasToGeo,
      resamplePolyline,
      decimatePoints,
      carveRiver,
      normaliseRivers,
      normaliseLabels,
      normaliseRealms,
      normaliseCities,
      normaliseRoads,
      normaliseRanges,
      normaliseRegions,
      buildRangeLayer,
      rangeSnapPoint,
      canvasToScreen,
      screenToCanvas,
      pointInPolygon,
      polygonCentroid,
      stampCover,
      coverSummary,
      coverDataUrl,
      COVER_TOOLS,
      COVER_TOOL_IDS,
      TOOL_GROUPS,
      RAIL_GROUPS,
      COVER_NONE,
      CITY_KINDS,
      REALM_PALETTE,
      MAX_REALMS,
      MAX_CITIES,
      MAX_ROADS,
      fitView,
      zoomAt,
      screenToCanvas,
      canvasToScreen,
      TOOLS,
      TOOL_IDS,
      PAINT_TOOLS,
      LABEL_KINDS,
      LABEL_KIND_IDS,
      MAX_RIVERS,
      MAX_LABELS,
      CANVAS_WIDTH,
      CANVAS_HEIGHT,
      SEA_LEVEL,
      OCEAN_LEVEL,
      LAND_LEVEL,
      DRAFT_KEY,
      fillOutlines,
      rasterOutline,
      raiseRange,
      sprinkleIslands,
      weatherField,
      resampleField,
      CANVAS_SIZES,
      roughenCoasts,
      templateField,
      TEMPLATES,
      normaliseOutlines,
    };
  }));
