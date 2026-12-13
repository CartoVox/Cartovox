/* CartoVox — a continent or region stroke, painted under the pointer.

   On the World map the Sculptor repaints the ground as the brush moves
   (sculpt-live.js). On a continent or region map a stroke used to be a
   dotted line until the pointer lifted, then a quarter-second round trip
   (POST …/continent-sculpt, world/continent_sculpt.fold) before a flat
   warm or cool blob said where it went. The relief itself changed only
   after Apply had rebuilt the world and the map's tiles.

   This paints the stroke's own height change at once, on the map's own
   fine cells:

   * The saved ground under the part of the map on screen is fetched once
     (the same routes, with `ground`: world/continent_sculpt.ground_window,
     world/region_sculpt.ground_window) and kept while the view stays over
     it.
   * A stroke is applied to it segment by segment as the pointer moves, by
     the arithmetic of world/continent_sculpt.stroke_ground (cell_weights
     and the per-cell tools, with sculpt-engine.js's rules for each tool).
     `tests/test_sculpt_ground_live_parity.py` holds the two to the same
     numbers.
   * Strokes already measured add the change the server measured, so what
     stays on the map is exactly what Apply sends.
   * It is drawn the way the World map's fine patch draws edited ground
     over a map in any view (sculpt-fine-patch.js): the light and shadow
     the edit adds, a "changed here" hatch (rising stripes where the ground
     rose, falling where it sank), and the new land or sea where the edit
     carried ground across the sea's level. The hatch and the map's chip
     say it is a preview: the climate, rivers and the map's own colours
     come with the rebuild.

   Pure arithmetic first (node tests require it), then the layer the
   continent viewer draws (continent-sculpt.js). */
(function attachAtlasSculptGround(root, factory) {
  'use strict';
  let engine = root && root.AtlasSculptEngine;
  let finePatch = root && root.AtlasSculptFinePatch;
  if (typeof module !== 'undefined' && module.exports) {
    engine = require('./sculpt-engine.js');
    finePatch = require('./sculpt-fine-patch.js');
  }
  const api = Object.freeze(factory(root, engine, finePatch));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptGround = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptGround(root, bundledEngine, bundledPatch) {
  'use strict';
  const engineOf = () => bundledEngine || root.AtlasSculptEngine;
  const patchOf = () => bundledPatch || root.AtlasSculptFinePatch;

  /* The tools painted here: every continent tool but the crater, which is
     placed with one click and measured (world/craters.py), and the moved
     island, which has its own picture. A stamp (world/sculpt_stamp.py) is
     placed with one click too, and painted at once where it lands. A crater
     is shown at once too, until the server's measurement replaces it
     (craterGround, the layer's `place`). */
  const LIVE_TOOLS = Object.freeze(['raise', 'lower', 'smooth', 'weather', 'shore', 'flatten',
    'noise', 'mountains', 'coast', 'land', 'sea', 'terrace', 'reterrace', 'cliff', 'canyon', 'mesa',
    'stamp', 'landform', 'island_outline']);
  /* world/continent_sculpt.REGION_MIN_RADIUS_KM and the World map's own. */
  const REGION_MIN_RADIUS_KM = 0.1;
  const MIN_RADIUS_KM = 5.0;
  const MAX_RADIUS_KM = 1500.0;
  const CHANGE_EPSILON_M = 0.05;
  /* The fine patch's samples a cell while the pointer is down: enough to
     read, cheap enough for a frame. Refined once the stroke is down. */
  const DRAG_SAMPLES = 3;
  /* The window fetched: what is on screen, grown by this share each side. */
  const WINDOW_MARGIN = 0.5;
  const COAST_ALPHA = 0.88;

  function clip(value, low, high) {
    return value < low ? low : value > high ? high : value;
  }

  /** A continent or region stroke's parameters, as
      world/continent_sculpt.stroke_params reads them; null for a tool this
      does not paint. */
  function strokeParams(op, planetRadiusKm, minRadiusKm = MIN_RADIUS_KM, sheet = null) {
    if (!op || !LIVE_TOOLS.includes(op.tool) || op.fill === 'polygon') return null;
    const params = engineOf().strokeParams(op);
    if (!params.nodes.length) return null;
    const radius = Number(op.radius_km === undefined || op.radius_km === null ? 100 : op.radius_km);
    params.radiusKm = Number.isFinite(radius) ? clip(radius, minRadiusKm, MAX_RADIUS_KM) : 100;
    if (op.tool === 'landform' || op.tool === 'island_outline') {
      params.radiusKm = params.reachKm;
    }
    params.planetKm = Number(planetRadiusKm);
    params.discFace = op.disc_face;
    params.sheet = chartOf(sheet, params.discFace);
    return params;
  }

  /* A flat sheet's chart as the ground window names it ([width_km,
     height_km, wraps, wraps_y], world/sculpt_sheet.py stroke_sheet); null
     on a globe or a disc. */
  function chartOf(sheet, discFace) {
    return !discFace && Array.isArray(sheet) && sheet.length === 4 && sheet[0] > 0 && sheet[1] > 0
      ? sheet : null;
  }

  /* (east, north) chart km from (lat0, lon0) to (lat, lon), the nearest way
     round a join: world/sculpt_sheet.py chart_offsets, step for step. */
  function chartOffsets(sheet, lat0, lon0, lat, lon) {
    const [width, height, wraps, wrapsY] = sheet;
    let east = (lon - lon0) * width / 360.0;
    let north = (lat - lat0) * height / 180.0;
    if (wraps) east -= width * Math.floor(east / width + 0.5);
    if (wrapsY) north -= height * Math.floor(north / height + 0.5);
    return [east, north];
  }

  function unit(lat, lon) {
    const a = lat * Math.PI / 180;
    const b = lon * Math.PI / 180;
    return [Math.cos(a) * Math.cos(b), Math.cos(a) * Math.sin(b), Math.sin(a)];
  }

  // Equal-area disc face, as in world/continent_sculpt._brush_point.
  function brushPoint(params, lat, lon) {
    if (!params.discFace) return unit(lat, lon);
    const sign = params.discFace === 'back' ? -1 : 1;
    const rho = 2 * params.planetKm * Math.sin((90 - sign * lat) * Math.PI / 360);
    const angle = sign * lon * Math.PI / 180;
    return [rho * Math.sin(angle), -rho * Math.cos(angle), 1];
  }

  function stampFrame(params, lat, lon) {
    if (params.sheet) {
      const [east, north] = chartOffsets(params.sheet, params.nodes[0][0], params.nodes[0][1], lat, lon);
      const turn = params.stampBearingDeg * Math.PI / 180;
      const c = Math.cos(turn), s = Math.sin(turn);
      return [(east * c - north * s) / (params.radiusKm * params.stampExtent[0]),
        (north * c + east * s) / (params.radiusKm * params.stampExtent[1])];
    }
    const [x, y, z] = brushPoint(params, lat, lon);
    if (!params.discFace) return engineOf().stampFrame(params, x, y, z, params.planetKm);
    const [cx, cy] = brushPoint(params, ...params.nodes[0]);
    const turn = params.stampBearingDeg * Math.PI / 180;
    const c = Math.cos(turn), s = Math.sin(turn);
    return [((x - cx) * c - (y - cy) * s) / (params.radiusKm * params.stampExtent[0]),
      ((y - cy) * c + (x - cx) * s) / (params.radiusKm * params.stampExtent[1])];
  }

  /** Segment `s` of a stroke as its two unit vectors and pressures. */
  function segmentsOf(params) {
    const vectors = params.nodes.map(node => brushPoint(params, node[0], node[1]));
    const list = [];
    if (vectors.length === 1) list.push([0, 0]);
    else for (let k = 0; k + 1 < vectors.length; k += 1) list.push([k, k + 1]);
    return { vectors, list };
  }

  /** Lay segments [from, to) of a stroke's capsule weight onto `weights`
      (by maximum, as world/continent_sculpt.cell_weights combines them) at
      the cells `cells` (indices into lat/lon), keeping a cliff's plain
      weight and signed distance in `side`. */
  function laySegments(params, lat, lon, cellKm, weights, cells, from, to, side = null) {
    if (params.sheet) {
      laySheetSegments(params, lat, lon, cellKm, weights, cells, from, to, side);
      return;
    }
    const engine = engineOf();
    const planet = params.planetKm;
    const { vectors, list } = segmentsOf(params);
    const sizeByPressure = params.pressure === 'size' || params.pressure === 'both';
    const strengthByPressure = params.pressure === 'strength' || params.pressure === 'both';
    const cliff = params.tool === 'cliff';
    const flip = params.side === 'right' ? -1 : 1;
    const faceKm = Math.max(Number(cellKm), params.radiusKm * engine.CLIFF_FACE_SHARE);
    for (let s = Math.max(0, from); s < Math.min(list.length, to); s += 1) {
      const [ia, ib] = list[s];
      const start = vectors[ia];
      const end = vectors[ib];
      const pa = params.nodes[ia][2];
      const pb = params.nodes[ib][2];
      const chord = [end[0] - start[0], end[1] - start[1], end[2] - start[2]];
      const chordSq = chord[0] * chord[0] + chord[1] * chord[1] + chord[2] * chord[2];
      const startDotChord = start[0] * chord[0] + start[1] * chord[1] + start[2] * chord[2];
      const normal = [start[1] * end[2] - start[2] * end[1],
        start[2] * end[0] - start[0] * end[2],
        start[0] * end[1] - start[1] * end[0]];
      for (const i of cells) {
        const [x, y, z] = brushPoint(params, lat[i], lon[i]);
        let along = 0;
        let sign = 1;
        let nx = start[0];
        let ny = start[1];
        let nz = start[2];
        if (chordSq > 1e-18) {
          const toChord = x * chord[0] + y * chord[1] + z * chord[2];
          along = clip((toChord - startDotChord) / chordSq, 0, 1);
          nx = start[0] + along * chord[0];
          ny = start[1] + along * chord[1];
          nz = start[2] + along * chord[2];
          sign = (x * normal[0] + y * normal[1] + z * normal[2]) >= 0 ? flip : -flip;
        }
        // The angle through atan2 of the cross and dot products, not acos
        // of the cosine: a cosine near 1 (a cell on the brush's line) loses
        // half its digits to acos, and the last bit the dot product rounds
        // the other way moves a cliff's face by centimetres between the
        // browser and the server. The cross is exactly zero when the cell
        // is the segment's own point, so both read the same distance.
        const dot = x * nx + y * ny + z * nz;
        const crossX = y * nz - z * ny;
        const crossY = z * nx - x * nz;
        const crossZ = x * ny - y * nx;
        const distance = params.discFace ? Math.hypot(x - nx, y - ny) : Math.atan2(
          Math.sqrt(crossX * crossX + crossY * crossY + crossZ * crossZ), dot) * planet;
        const pressure = pa + (pb - pa) * along;
        const size = sizeByPressure
          ? engine.MIN_PRESSURE_SIZE + (1 - engine.MIN_PRESSURE_SIZE) * pressure : 1.0;
        let weight = engine.falloff(distance / (params.radiusKm * size), params.hardness);
        if (strengthByPressure) weight *= pressure;
        if (cliff && side) {
          if (weight > side.plain[i]) side.plain[i] = weight;
          if (distance < Math.abs(side.signed[i])) side.signed[i] = sign * distance;
          weights[i] = side.plain[i] * engine.cliffFace(side.signed[i], faceKm);
        } else if (weight > weights[i]) {
          weights[i] = weight;
        }
      }
    }
  }

  /** laySegments on a flat sheet: each segment's capsule in straight chart
      km, unwrapped round its middle, as world/continent_sculpt._sheet_weights
      weighs it. */
  function laySheetSegments(params, lat, lon, cellKm, weights, cells, from, to, side) {
    const engine = engineOf();
    const sheet = params.sheet;
    const nodes = params.nodes;
    const pairs = [];
    if (nodes.length === 1) pairs.push([0, 0]);
    else for (let k = 0; k + 1 < nodes.length; k += 1) pairs.push([k, k + 1]);
    const sizeByPressure = params.pressure === 'size' || params.pressure === 'both';
    const strengthByPressure = params.pressure === 'strength' || params.pressure === 'both';
    const cliff = params.tool === 'cliff';
    const flip = params.side === 'right' ? -1 : 1;
    const faceKm = Math.max(Number(cellKm), params.radiusKm * engine.CLIFF_FACE_SHARE);
    for (let s = Math.max(0, from); s < Math.min(pairs.length, to); s += 1) {
      const a = nodes[pairs[s][0]];
      const b = nodes[pairs[s][1]];
      const [dx, dy] = chartOffsets(sheet, a[0], a[1], b[0], b[1]);
      const midLat = a[0] + dy / 2.0 * 180.0 / sheet[1];
      const midLon = a[1] + dx / 2.0 * 360.0 / sheet[0];
      const lengthSq = dx * dx + dy * dy;
      for (const i of cells) {
        const [east, north] = chartOffsets(sheet, midLat, midLon, lat[i], lon[i]);
        const u = east + dx / 2.0;
        const v = north + dy / 2.0;
        const along = lengthSq > 1e-18 ? clip((u * dx + v * dy) / lengthSq, 0, 1) : 0;
        const distance = Math.hypot(u - dx * along, v - dy * along);
        const sign = lengthSq > 1e-18 ? (dx * v - dy * u >= 0 ? flip : -flip) : 1;
        const pressure = a[2] + (b[2] - a[2]) * along;
        const size = sizeByPressure
          ? engine.MIN_PRESSURE_SIZE + (1 - engine.MIN_PRESSURE_SIZE) * pressure : 1.0;
        let weight = engine.falloff(distance / (params.radiusKm * size), params.hardness);
        if (strengthByPressure) weight *= pressure;
        if (cliff && side) {
          if (weight > side.plain[i]) side.plain[i] = weight;
          if (distance < Math.abs(side.signed[i])) side.signed[i] = sign * distance;
          weights[i] = side.plain[i] * engine.cliffFace(side.signed[i], faceKm);
        } else if (weight > weights[i]) {
          weights[i] = weight;
        }
      }
    }
  }

  /** A stamp's edge weights at the cells `cells` (indices into lat/lon), as
      world/continent_sculpt.cell_weights weighs them. */
  function layStamp(params, lat, lon, weights, cells) {
    const engine = engineOf();
    for (const i of cells) {
      weights[i] = engine.stampEdge(params, stampFrame(params, lat[i], lon[i]));
    }
  }

  /** A stamp laid on ground `z` at the cells `cells` it weighs, written to
      `out` (world/continent_sculpt.stroke_ground's stamp): its level is
      read over every cell it reaches, so it is laid whole, never in parts. */
  function stampGround(params, z, lat, lon, weights, cells, reached, out) {
    const engine = engineOf();
    const picked = [];
    const hs = [];
    const ws = [];
    const ss = [];
    for (const i of cells) {
      if (reached && !reached[i]) continue;
      const w = weights[i];
      const h = z[i];
      if (!(w > 0)) continue;
      if (params.affect === 'land' && !(h > 0)) continue;
      if (params.affect === 'sea' && !(h <= 0)) continue;
      picked.push(i);
      hs.push(h);
      ws.push(w);
      ss.push(engine.stampValue(params, stampFrame(params, lat[i], lon[i])));
    }
    const next = engine.stampHeights(params, hs, ws, ss);
    picked.forEach((i, k) => { out[i] = next[k]; });
  }

  /** world/regional_refinement_places._box_mean: the mean over a (2r+1)
      square, edges repeated, on a w x h field. */
  function boxMean(field, w, h, radius) {
    const r = Math.max(1, Math.trunc(radius));
    const pw = w + 2 * r;
    const ph = h + 2 * r;
    const table = new Float64Array((pw + 1) * (ph + 1));
    for (let y = 0; y < ph; y += 1) {
      const sy = clip(y - r, 0, h - 1);
      let run = 0;
      for (let x = 0; x < pw; x += 1) {
        run += field[sy * w + clip(x - r, 0, w - 1)];
        table[(y + 1) * (pw + 1) + x + 1] = table[y * (pw + 1) + x + 1] + run;
      }
    }
    const size = 2 * r + 1;
    const out = new Float64Array(w * h);
    for (let y = 0; y < h; y += 1) {
      for (let x = 0; x < w; x += 1) {
        const a = y * (pw + 1) + x;
        const b = (y + size) * (pw + 1) + x;
        out[y * w + x] = (table[b + size] - table[a + size] - table[b] + table[a]) / (size * size);
      }
    }
    return out;
  }

  /** What a smooth, wear or smooth-coast stroke smooths towards: the
      ground blurred over a share of the brush (stroke_ground's _blurred). */
  function softGround(params, z, w, h, cellKm) {
    if (!['smooth', 'weather', 'shore'].includes(params.tool)) return null;
    const cells = Math.max(1, Math.round(params.radiusKm * engineOf().SMOOTH_LENGTH_SHARE
      / Math.max(Number(cellKm), 1e-6)));
    return boxMean(boxMean(z, w, h, cells), w, h, cells);
  }

  /** The noise a mountains or noise stroke textures with. */
  function strokeNoise(params) {
    if (params.tool !== 'noise' && params.tool !== 'mountains') return null;
    const engine = engineOf();
    return { noise: engine.makeNoise(params.seed),
      freq: engine.noiseFrequency(params.radiusKm, params.scaleKm || 0, params.planetKm),
      offset: (params.seed % 997) * 0.013 };
  }

  /** One cell's height under a stroke of weight `w` on ground `h`, as
      world/continent_sculpt.stroke_ground; NaN where the stroke leaves it. */
  function strokeCell(params, h, w, soft, texture, lat, lon) {
    if (!(w > 0)) return NaN;
    if (params.affect === 'land' && !(h > 0)) return NaN;
    if (params.affect === 'sea' && !(h <= 0)) return NaN;
    const engine = engineOf();
    const tool = params.tool;
    const strength = params.strength;
    const amount = Math.abs(params.deltaM);
    let next;
    if (params.heightMode) next = h + engine.heightGap(h, params.heightMode, params.targetM) * w * strength;
    else if (tool === 'raise' || tool === 'cliff') next = h + w * amount;
    else if (tool === 'lower') next = h - w * amount;
    else if (tool === 'smooth' || tool === 'weather' || tool === 'shore') {
      const share = tool === 'smooth' ? 1 : tool === 'shore' ? engine.shoreShare(h)
        : soft < h ? 1 : engine.WEATHER_FILL;
      next = h + (soft - h) * w * strength * share;
    } else if (tool === 'flatten') next = h + (params.targetM - h) * w * strength;
    else if (tool === 'coast') next = h + (0.0 - h) * w * strength;
    else if ((tool === 'land' || tool === 'sea') && params.overwrite) {
      next = h + (params.targetM - h) * w * strength;
    } else if (tool === 'land') {
      next = h < params.targetM ? h + (params.targetM - h) * w * strength : h;
    } else if (tool === 'sea') {
      next = h > params.targetM ? h + (params.targetM - h) * w * strength : h;
    } else if (tool === 'terrace') {
      next = h + (engine.terraceHeight(h, params.stepM) - h) * w * strength;
    } else if (tool === 'reterrace') {
      next = h + (engine.reterraceHeight(h, params.stepM, params.softness) - h) * w * strength;
    } else if (tool === 'canyon' || tool === 'mesa') {
      const face = w ** 4;
      const target = tool === 'canyon' ? h - amount : params.targetM;
      next = h > 0 ? Math.max(engine.KEEP_COAST_MARGIN_M, h + (target - h) * face * strength) : h;
    } else {
      const [x, y, z] = unit(lat, lon);
      const { noise, freq, offset } = texture;
      next = tool === 'noise'
        ? h + noise.fbm(x, y, z, 4, freq, 2.0, 0.5, offset) * amount * w * strength
        : h + (0.25 + 0.75 * noise.ridged(x, y, z, 5, freq, 2.0, 0.5, offset)) * amount * w * strength;
    }
    if (params.keepCoast) {
      next = h > 0 ? Math.max(next, engine.KEEP_COAST_MARGIN_M)
        : Math.min(next, -engine.KEEP_COAST_MARGIN_M);
    }
    return next;
  }

  /** world/continent_sculpt.stroke_ground: `z` (w x h cells at lat/lon,
      `reached` where the map holds ground, or null for all) with one stroke
      applied; null for a tool this does not paint. */
  function strokeGround(params, z, lat, lon, w, h, cellKm, reached = null) {
    if (!params) return null;
    const n = w * h;
    const weights = new Float64Array(n);
    const cells = new Uint32Array(n);
    for (let i = 0; i < n; i += 1) cells[i] = i;
    if (params.tool === 'stamp') {
      const out = Float64Array.from(z);
      layStamp(params, lat, lon, weights, cells);
      stampGround(params, z, lat, lon, weights, cells, reached, out);
      return out;
    }
    if (params.tool === 'landform' || params.tool === 'island_outline') {
      return engineOf().paintMeasured(params, lat, lon, z, reached);
    }
    const side = params.tool === 'cliff'
      ? { plain: new Float64Array(n), signed: new Float64Array(n).fill(Infinity) } : null;
    laySegments(params, lat, lon, cellKm, weights, cells, 0, Infinity, side);
    const soft = softGround(params, z, w, h, cellKm);
    const texture = strokeNoise(params);
    const out = Float64Array.from(z);
    for (let i = 0; i < n; i += 1) {
      if (reached && !reached[i]) continue;
      const next = strokeCell(params, z[i], weights[i], soft ? soft[i] : 0, texture, lat[i], lon[i]);
      if (!Number.isNaN(next)) out[i] = next;
    }
    return out;
  }

  /** A crater placed on ground `z` (w x h cells at lat/lon, `reached`
      where the map holds ground): world/continent_sculpt's crater on the
      map's own cells (craters.crater_heights, sculpt-engine craterHeights),
      a caldera moved onto the highest ground within its rim as
      continent_sculpt.snap_caldera moves it. Null when it reaches nothing. */
  function craterGround(op, z, lat, lon, w, h, cellKm, planetKm, reached = null,
    minRadiusKm = MIN_RADIUS_KM, sheet = null) {
    const engine = engineOf();
    const params = engine.strokeParams(op);
    params.discFace = op.disc_face;
    const chart = chartOf(sheet, params.discFace);
    params.planetKm = planetKm;
    if (!params.nodes.length) return null;
    const radius = Number(op.radius_km);
    params.radiusKm = Number.isFinite(radius) ? clip(radius, minRadiusKm, MAX_RADIUS_KM) : 100;
    const rimKm = params.radiusKm / engine.CRATER.reach;
    const n = w * h;
    const distance = new Float64Array(n);
    const measure = (centreLat, centreLon) => {
      if (chart) {
        for (let i = 0; i < n; i += 1) distance[i] = Math.hypot(...chartOffsets(chart, centreLat, centreLon, lat[i], lon[i]));
        return;
      }
      const [cx, cy, cz] = brushPoint(params, centreLat, centreLon);
      for (let i = 0; i < n; i += 1) {
        const [x, y, zz] = brushPoint(params, lat[i], lon[i]);
        distance[i] = params.discFace ? Math.hypot(x - cx, y - cy)
          : Math.acos(clip(x * cx + y * cy + zz * cz, -1, 1)) * planetKm;
      }
    };
    measure(params.nodes[0][0], params.nodes[0][1]);
    if (params.craterKind === 'caldera') {
      let peak = -1;
      for (let i = 0; i < n; i += 1) {
        if ((reached && !reached[i]) || distance[i] > rimKm) continue;
        if (peak < 0 || z[i] > z[peak]) peak = i;
      }
      // Rounded to the record's six places, as the server keeps the centre.
      const round = value => Math.round(value * 1e6) / 1e6;
      if (peak >= 0) measure(round(lat[peak]), round(lon[peak]));
    }
    const cells = [];
    const heights = [];
    const ratio = [];
    for (let i = 0; i < n; i += 1) {
      if ((reached && !reached[i]) || !(distance[i] < params.radiusKm)) continue;
      cells.push(i);
      heights.push(z[i]);
      ratio.push(distance[i] / rimKm);
    }
    if (!cells.length) return null;
    const next = engine.craterHeights(params, heights, ratio, cellKm, null);
    const out = Float64Array.from(z);
    cells.forEach((i, k) => { out[i] = next[k]; });
    return out;
  }

  function decodeF32(text, count) {
    const binary = globalThis.atob(String(text || ''));
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    const values = new Float32Array(bytes.buffer);
    return values.length === count ? values : null;
  }

  /** A ground window as the routes answer it, decoded: heights with NaN
      replaced by 0 (as a region's unstored cells are read) and a mask. */
  function decodeWindow(body) {
    const rows = Number(body?.rows);
    const cols = Number(body?.cols);
    const count = rows * cols;
    if (!(count > 0)) return null;
    const elevation = decodeF32(body.elevation_f32, count);
    const lat = decodeF32(body.lat_f32, count);
    const lon = decodeF32(body.lon_f32, count);
    if (!elevation || !lat || !lon) return null;
    const base = new Float64Array(count);
    const reached = new Uint8Array(count);
    for (let i = 0; i < count; i += 1) {
      const value = elevation[i];
      reached[i] = Number.isFinite(value) ? 1 : 0;
      base[i] = reached[i] ? value : 0;
    }
    return {
      row0: Number(body.row0), col0: Number(body.col0), rows, cols,
      cells: Math.max(1, Number(body.cells) || 1), step: body.step ?? null,
      cellKm: Number(body.cell_km), planetKm: Number(body.planet_radius_km),
      sheet: Array.isArray(body.sheet) ? body.sheet : null,
      base, reached, lat: Float64Array.from(lat), lon: Float64Array.from(lon),
    };
  }

  // -- the layer the continent viewer draws ----------------------------------

  /* Over a map in any view: the light and shadow the edit adds, the hatch,
     and new land or sea in the World map's terrain colours. */
  function picturePixels(patch, picture, period, palette) {
    const { s, fw, ground, delta } = patch;
    const marker = patchOf();
    const pixels = picture.pixels;
    for (let y = 0; y < picture.height; y += 1) {
      for (let x = 0; x < picture.width; x += 1) {
        const p = (y + s) * fw + x + s;
        const change = delta[p];
        if (!(Math.abs(change) > CHANGE_EPSILON_M)) continue;
        const o = (y * picture.width + x) * 4;
        const before = ground[p];
        const after = before + change;
        if (palette && (before > 0) !== (after > 0)) {
          const land = after > 0;
          const ramp = land ? palette.LAND_RAMP : palette.SEA_RAMP;
          const k = palette.rampIndex(ramp, after);
          pixels[o] = ramp.table[k];
          pixels[o + 1] = ramp.table[k + 1];
          pixels[o + 2] = ramp.table[k + 2];
          pixels[o + 3] = 255 * COAST_ALPHA;
        }
        marker.markPixel(pixels, o, change, x, y, 'hatch', period, false);
      }
    }
    return picture;
  }

  /** The provisional ground of one continent or region map:
      `createLayer({ doc, request })`; `request(ground)` answers a ground
      window body, or throws. */
  function createLayer({ doc, request }) {
    const TILE = () => patchOf().TILE;
    let ground = null;
    let groundKey = '';
    let fetching = null;
    let applied = null;
    let current = null;
    let stroke = null;
    // Tile pictures: key -> {canvas, r0, c0, rows, cols, s}; dirty keys.
    const tiles = new Map();
    const dirty = new Set();
    let refine = false;
    let lastMove = 0;
    let latency = [];

    function covers(box) {
      if (!ground) return false;
      return box.top >= ground.row0 && box.left >= ground.col0
        && box.bottom <= ground.row0 + ground.rows * ground.cells
        && box.right <= ground.col0 + ground.cols * ground.cells;
    }

    /** Ask for the ground under `view` (viewer cells: top, left, bottom,
        right) when what is held does not cover it. `key` names the map,
        its revision and the step painted at; a new key drops the old.
        Answers the fetch it starts (the ground, or null), else null. */
    function want(key, view, extra = {}) {
      if (key !== groundKey) {
        drop();
        groundKey = key;
      }
      // A new window only when needed; the caller hears of it once.
      if (covers(view) || fetching) return null;
      const growY = (view.bottom - view.top) * WINDOW_MARGIN;
      const growX = (view.right - view.left) * WINDOW_MARGIN;
      const asked = key;
      fetching = Promise.resolve(request({
        row0: Math.floor(view.top - growY), row1: Math.ceil(view.bottom + growY),
        col0: Math.floor(view.left - growX), col1: Math.ceil(view.right + growX), ...extra,
      })).then(body => {
        if (asked !== groundKey) return null;
        const decoded = decodeWindow(body);
        if (decoded) {
          ground = decoded;
          tiles.clear();
          dirty.clear();
          applied = Float64Array.from(ground.base);
          current = applied;
        }
        return ground;
      }).catch(() => null).finally(() => { fetching = null; });
      return fetching;
    }

    function drop() {
      ground = null;
      groundKey = '';
      applied = null;
      current = null;
      stroke = null;
      tiles.clear();
      dirty.clear();
    }

    /* Window cells (rows r0..r1, columns c0..c1, end exclusive) marked to
       draw again. */
    function markBox(r0, r1, c0, c1) {
      if (!ground) return;
      const size = TILE();
      for (let tr = Math.floor(Math.max(0, r0) / size); tr * size < Math.min(ground.rows, r1); tr += 1) {
        for (let tc = Math.floor(Math.max(0, c0) / size); tc * size < Math.min(ground.cols, c1); tc += 1) {
          dirty.add(`${tr}:${tc}`);
        }
      }
    }

    function markAll() {
      for (const key of tiles.keys()) dirty.add(key);
    }

    /** The pending edits: each measured change (row.preview with its delta)
        added to the saved ground where the window holds it. A row painted
        at another step keeps its own picture. Returns the rows drawn here. */
    function setPending(rows) {
      const drawn = new Set();
      if (!ground) return drawn;
      markAll();
      const next = Float64Array.from(ground.base);
      for (const row of rows || []) {
        const preview = row.preview;
        if (!preview?.delta || row.island) continue;
        const span = Math.max(1, Number(preview.cells) || 1);
        if (span !== ground.cells) continue;
        const dr = (preview.row0 - ground.row0) / span;
        const dc = (preview.col0 - ground.col0) / span;
        if (!Number.isInteger(dr) || !Number.isInteger(dc)) continue;
        for (let r = 0; r < preview.rows; r += 1) {
          const wr = dr + r;
          if (wr < 0 || wr >= ground.rows) continue;
          for (let c = 0; c < preview.cols; c += 1) {
            const wc = dc + c;
            if (wc < 0 || wc >= ground.cols) continue;
            const change = preview.delta[r * preview.cols + c];
            if (change) next[wr * ground.cols + wc] += change;
          }
        }
        markBox(dr, dr + preview.rows, dc, dc + preview.cols);
        drawn.add(row);
      }
      applied = next;
      current = stroke ? Float64Array.from(applied) : applied;
      if (stroke) restroke();
      return drawn;
    }

    /* Window cells a set of points (viewer cells) and a reach can touch. */
    function boxOf(points, reachCells) {
      let top = Infinity;
      let left = Infinity;
      let bottom = -Infinity;
      let right = -Infinity;
      for (const point of points) {
        const r = (point.y - ground.row0) / ground.cells;
        const c = (point.x - ground.col0) / ground.cells;
        top = Math.min(top, r);
        bottom = Math.max(bottom, r);
        left = Math.min(left, c);
        right = Math.max(right, c);
      }
      return {
        r0: Math.max(0, Math.floor(top - reachCells)),
        r1: Math.min(ground.rows, Math.ceil(bottom + reachCells) + 1),
        c0: Math.max(0, Math.floor(left - reachCells)),
        c1: Math.min(ground.cols, Math.ceil(right + reachCells) + 1),
      };
    }

    /** A stroke begins at `point` ({lat, lon, x, y}: viewer cells): true
        when it is painted here. */
    function begin(edit, point, minRadiusKm) {
      stroke = null;
      if (!ground || !applied) return false;
      const params = strokeParams({ ...edit, path: [{ lat: point.lat, lon: point.lon }] },
        ground.planetKm, minRadiusKm, ground.sheet);
      if (!params) return false;
      // As world/continent_sculpt.box_on reaches: twice the radius, and two.
      const reach = 2 * params.radiusKm / ground.cellKm + 2;
      if (!covers({ top: point.y, bottom: point.y, left: point.x, right: point.x })) return false;
      current = Float64Array.from(applied);
      stroke = { edit, points: [point], minRadiusKm, params, reach, laid: 0, dab: false,
        weights: new Float64Array(ground.rows * ground.cols), side: null,
        soft: null, texture: null, box: null };
      restroke();
      return true;
    }

    /** Edits placed at one point -- a crater, a described area's dabs --
        shown at once on the ground under them, as a stroke is while it is
        painted, until the server's measurement comes in (end, setPending):
        a crater or a described area used to show only once measured,
        about a quarter of a second later. True when anything is shown. */
    function place(edits, point, minRadiusKm) {
      stroke = null;
      if (!ground || !applied || !edits?.length) return false;
      stroke = { placed: true, edits, point, minRadiusKm, box: null };
      current = Float64Array.from(applied);
      layPlaced();
      if (!stroke.box) {
        stroke = null;
        current = applied;
        return false;
      }
      return true;
    }

    /* The placed edits laid one after another on the pending ground. */
    function layPlaced() {
      let next = applied;
      for (const edit of stroke.edits) {
        const op = { ...edit, path: [{ lat: stroke.point.lat, lon: stroke.point.lon }] };
        const out = op.tool === 'crater'
          ? craterGround(op, next, ground.lat, ground.lon, ground.cols, ground.rows, ground.cellKm,
            ground.planetKm, ground.reached, stroke.minRadiusKm, ground.sheet)
          : strokeGround(strokeParams(op, ground.planetKm, stroke.minRadiusKm, ground.sheet), next,
            ground.lat, ground.lon, ground.cols, ground.rows, ground.cellKm, ground.reached);
        if (out) next = out;
      }
      if (next === applied) return;
      current = next;
      stroke.box = { r0: 0, r1: ground.rows, c0: 0, c1: ground.cols };
      markBox(0, ground.rows, 0, ground.cols);
    }

    /* The stroke laid again from its first segment (a new window, or the
       pending edits under it changed). */
    function restroke() {
      if (!stroke) return;
      if (stroke.placed) {
        current = Float64Array.from(applied);
        layPlaced();
        return;
      }
      stroke.weights.fill(0);
      stroke.laid = 0;
      stroke.dab = false;
      if (stroke.box) {
        for (let r = stroke.box.r0; r < stroke.box.r1; r += 1) {
          for (let c = stroke.box.c0; c < stroke.box.c1; c += 1) {
            current[r * ground.cols + c] = applied[r * ground.cols + c];
          }
        }
        markBox(stroke.box.r0, stroke.box.r1, stroke.box.c0, stroke.box.c1);
      }
      stroke.box = null;
      stroke.side = stroke.params.tool === 'cliff' ? { plain: new Float64Array(stroke.weights.length),
        signed: new Float64Array(stroke.weights.length).fill(Infinity) } : null;
      stroke.soft = softGround(stroke.params, applied, ground.cols, ground.rows, ground.cellKm);
      stroke.texture = strokeNoise(stroke.params);
      extendTo(stroke.points.length);
    }

    /* Segments up to the stroke's n-th point laid, and the cells they reach
       given their new height. */
    function extendTo(n) {
      const params = stroke.params;
      // A lone point is a dab: one segment from the point to itself. Its
      // second point turns it into the stroke's first segment, which holds
      // the dab, so the dab is laid again as that segment.
      const segments = Math.max(1, n - 1);
      let from = stroke.laid;
      if (stroke.dab && n > 1) {
        from = 0;
        stroke.dab = false;
        if (stroke.box) {
          for (let r = stroke.box.r0; r < stroke.box.r1; r += 1) {
            for (let c = stroke.box.c0; c < stroke.box.c1; c += 1) {
              const i = r * ground.cols + c;
              stroke.weights[i] = 0;
              if (stroke.side) { stroke.side.plain[i] = 0; stroke.side.signed[i] = Infinity; }
            }
          }
        }
      }
      if (from >= segments) return;
      const points = stroke.points.slice(from, n);
      const box = boxOf(points, stroke.reach);
      if (box.r0 >= box.r1 || box.c0 >= box.c1) { stroke.laid = segments; return; }
      const cells = [];
      for (let r = box.r0; r < box.r1; r += 1) {
        for (let c = box.c0; c < box.c1; c += 1) cells.push(r * ground.cols + c);
      }
      if (params.tool === 'stamp') {
        // One centre: the whole stamp at once, on the ground under it.
        layStamp(params, ground.lat, ground.lon, stroke.weights, cells);
        for (const i of cells) current[i] = applied[i];
        stampGround(params, applied, ground.lat, ground.lon, stroke.weights, cells,
          ground.reached, current);
        stroke.laid = segments;
        stroke.box = box;
        markBox(box.r0, box.r1, box.c0, box.c1);
        return;
      }
      laySegments(params, ground.lat, ground.lon, ground.cellKm, stroke.weights, cells,
        from, segments, stroke.side);
      if (n === 1) stroke.dab = true;
      for (const i of cells) {
        if (!ground.reached[i]) continue;
        const next = strokeCell(params, applied[i], stroke.weights[i],
          stroke.soft ? stroke.soft[i] : 0, stroke.texture, ground.lat[i], ground.lon[i]);
        current[i] = Number.isNaN(next) ? applied[i] : next;
      }
      stroke.laid = segments;
      stroke.box = stroke.box ? {
        r0: Math.min(stroke.box.r0, box.r0), r1: Math.max(stroke.box.r1, box.r1),
        c0: Math.min(stroke.box.c0, box.c0), c1: Math.max(stroke.box.c1, box.c1),
      } : box;
      markBox(box.r0, box.r1, box.c0, box.c1);
    }

    /** The pointer moved on to `point`: the stroke's new segment painted. */
    function extend(point, now = 0) {
      if (!stroke || stroke.placed) return false;
      stroke.points.push(point);
      stroke.params = strokeParams({ ...stroke.edit,
        path: stroke.points.map(p => ({ lat: p.lat, lon: p.lon })) },
      ground.planetKm, stroke.minRadiusKm, ground.sheet) || stroke.params;
      lastMove = now;
      extendTo(stroke.points.length);
      return true;
    }

    /** The stroke is over, measured or not: its provisional change goes;
        what was measured comes in with setPending. */
    function end() {
      if (!stroke) return;
      if (stroke.box) {
        for (let r = stroke.box.r0; r < stroke.box.r1; r += 1) {
          for (let c = stroke.box.c0; c < stroke.box.c1; c += 1) {
            current[r * ground.cols + c] = applied[r * ground.cols + c];
          }
        }
        markBox(stroke.box.r0, stroke.box.r1, stroke.box.c0, stroke.box.c1);
      }
      stroke = null;
      current = applied;
      refine = true;
      markAll();
    }

    function drawing() { return Boolean(stroke); }

    /* One tile's picture, s samples a cell. */
    function renderTile(key, s, hatchPx) {
      const [tr, tc] = key.split(':').map(Number);
      const marker = patchOf();
      const size = marker.TILE;
      const r0 = tr * size;
      const c0 = tc * size;
      const rows = Math.min(size, ground.rows - r0);
      const cols = Math.min(size, ground.cols - c0);
      let changed = false;
      for (let r = r0; r < r0 + rows && !changed; r += 1) {
        for (let c = c0; c < c0 + cols; c += 1) {
          const i = r * ground.cols + c;
          if (Math.abs(current[i] - ground.base[i]) > CHANGE_EPSILON_M) { changed = true; break; }
        }
      }
      if (!changed) { tiles.delete(key); return; }
      const slice = marker.sliceTile({
        w: ground.cols, h: ground.rows, saved: ground.base, current, lowWet: null,
        dlonKm: new Float64Array(ground.rows).fill(ground.cellKm), dlatKm: ground.cellKm,
      }, tr, tc);
      const patch = marker.buildPatch(slice, s);
      const palette = root.AtlasSculptLive?.palette || null;
      const picture = picturePixels(patch, marker.shadePatch(patch, { view: 'overlay', palette }),
        hatchPx, palette);
      let entry = tiles.get(key);
      const canvas = entry?.canvas || doc.createElement('canvas');
      canvas.width = picture.width;
      canvas.height = picture.height;
      const context = canvas.getContext('2d');
      if (!context) return;
      const image = context.createImageData(picture.width, picture.height);
      image.data.set(picture.pixels);
      context.putImageData(image, 0, 0);
      entry = { canvas, r0, c0, rows, cols, s };
      tiles.set(key, entry);
    }

    /** Draw the provisional ground: `toScreen(x, y)` viewer cells to
        screen pixels, `scale` screen pixels a viewer cell, `ratio` device
        pixels a screen pixel. Returns whether anything is drawn. */
    function paint(ctx, toScreen, scale, ratio = 1, now = 0) {
      if (!ground || !current) return false;
      const cellPx = scale * ground.cells * ratio;
      const full = patchOf().subsampleFor(cellPx, Math.max(1, dirty.size));
      const s = stroke ? Math.min(DRAG_SAMPLES, full) : full;
      // Eight device pixels between stripes, in the picture's own pixels.
      const hatch = Math.max(3, Math.round(8 * s / Math.max(cellPx, 1e-6)));
      if (refine && !stroke) {
        for (const [key, entry] of tiles) if (entry.s !== s) dirty.add(key);
        refine = false;
      }
      const painted = dirty.size > 0;
      for (const key of dirty) renderTile(key, s, hatch);
      dirty.clear();
      if (!tiles.size) return false;
      ctx.save();
      ctx.imageSmoothingEnabled = true;
      for (const entry of tiles.values()) {
        const [x, y] = toScreen(ground.col0 + entry.c0 * ground.cells, ground.row0 + entry.r0 * ground.cells);
        ctx.drawImage(entry.canvas, x, y, entry.cols * ground.cells * scale,
          entry.rows * ground.cells * scale);
      }
      ctx.restore();
      if (painted && lastMove && now) {
        latency.push(now - lastMove);
        if (latency.length > 200) latency = latency.slice(-200);
        lastMove = 0;
      }
      return true;
    }

    /** Whether any provisional change is drawn, and the last repaint
        delays (ms from a pointer move to its pixels), for the journeys. */
    function state() {
      return { ready: Boolean(ground), drawing: Boolean(stroke), tiles: tiles.size,
        step: ground?.step ?? null, cells: ground?.cells || 0, latency: latency.slice() };
    }

    /** The land joined to the cell under viewer cell (x, y) on the ground
        held, as Move island picks it up (land above the sea, edge to
        edge), for the picture shown while the server finds the island:
        `{ row0, col0, cells, rows, cols, mask }` in viewer cells, or null
        on the sea, off the ground held, or past `limit` cells. */
    function landmass(x, y, limit = 40000) {
      if (!ground || !current) return null;
      const r = Math.floor((y - ground.row0) / ground.cells);
      const c = Math.floor((x - ground.col0) / ground.cells);
      const w = ground.cols;
      if (r < 0 || c < 0 || r >= ground.rows || c >= w) return null;
      const land = i => ground.reached[i] && current[i] > 0;
      const start = r * w + c;
      if (!land(start)) return null;
      const mask = new Uint8Array(ground.rows * w);
      const stack = [start];
      mask[start] = 1;
      let count = 0;
      while (stack.length) {
        const i = stack.pop();
        count += 1;
        if (count > limit) return null;
        const row = Math.floor(i / w);
        const col = i - row * w;
        for (const [dr, dc] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const rr = row + dr;
          const cc = col + dc;
          if (rr < 0 || cc < 0 || rr >= ground.rows || cc >= w) continue;
          const j = rr * w + cc;
          if (!mask[j] && land(j)) { mask[j] = 1; stack.push(j); }
        }
      }
      return { row0: ground.row0, col0: ground.col0, cells: ground.cells,
        rows: ground.rows, cols: w, mask };
    }

    return Object.freeze({ want, drop, setPending, begin, place, extend, end, drawing, paint, state,
      covers, landmass, heightAt(x, y) {
        if (!ground || !current) return null;
        const r = Math.floor((y - ground.row0) / ground.cells);
        const c = Math.floor((x - ground.col0) / ground.cells);
        if (r < 0 || c < 0 || r >= ground.rows || c >= ground.cols) return null;
        const i = r * ground.cols + c;
        return ground.reached[i] ? { saved: ground.base[i], now: current[i] } : null;
      } });
  }

  return {
    LIVE_TOOLS, REGION_MIN_RADIUS_KM, MIN_RADIUS_KM,
    strokeParams, strokeGround, craterGround, boxMean, decodeWindow, createLayer,
  };
}));
