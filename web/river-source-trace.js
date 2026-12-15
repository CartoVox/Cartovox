/* RV3: Live downhill river-source tracer shared by Sculpt terrain and the Draw canvas.

   Exact mirror of world/river_sources.py:trace_river_source so browser live
   tracing while dragging and Python server/solver tracing agree cell-for-cell
   (verified by tests/test_river_source_parity.py).

   Pure UMD module: runs in the browser and under Node. */
(function attachAtlasRiverSourceTrace(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRiverSourceTrace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function riverSourceTraceModule() {
  'use strict';

  const KINDS = Object.freeze(['spring', 'rain_area', 'glacier_melt']);
  const REGIMES = Object.freeze(['perennial', 'seasonal']);
  const MAX_STEPS = 2000;
  const MAX_LAKE_CELLS = 400;

  // Exact 8-neighbour order matching world/river_sources.py.
  const DR = [-1, -1, -1, 0, 0, 1, 1, 1];
  const DC = [-1, 0, 1, -1, 1, -1, 0, 1];
  const SQRT2 = Math.SQRT2;
  const STEP_DIST = [SQRT2, 1.0, SQRT2, 1.0, 1.0, SQRT2, 1.0, SQRT2];

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function clamp(val, lo, hi) {
    return val < lo ? lo : val > hi ? hi : val;
  }

  function roundN(val, digits) {
    const f = 10 ** digits;
    return Math.round(val * f) / f;
  }

  function wrapLon(lon) {
    let x = ((Number(lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0;
    if (x === -180.0 && Number(lon) > 0.0) x = 180.0;
    return roundN(x, 4);
  }

  function cellLonLat(cell, width, height) {
    const row = Math.floor(cell / width);
    const col = cell - row * width;
    const lon = -180.0 + (col + 0.5) * 360.0 / width;
    const lat = 90.0 - (row + 0.5) * 180.0 / height;
    return [roundN(lon, 4), roundN(lat, 4)];
  }

  function lonLatToCell(lon, lat, width, height, wrapsX) {
    const x = (Number(lon) + 180.0) / 360.0 * width;
    const y = (90.0 - Number(lat)) / 180.0 * height;
    const col = wrapsX
      ? ((Math.floor(x) % width) + width) % width
      : Math.trunc(clamp(Math.floor(x), 0, width - 1));
    const row = Math.trunc(clamp(Math.floor(y), 0, height - 1));
    return row * width + col;
  }

  function neighbors(cell, width, height, wrapsX) {
    const row = Math.floor(cell / width);
    const col = cell - row * width;
    const out = [];
    for (let k = 0; k < 8; k += 1) {
      const nr = row + DR[k];
      if (nr < 0 || nr >= height) continue;
      let nc = col + DC[k];
      if (wrapsX) nc = ((nc % width) + width) % width;
      else if (nc < 0 || nc >= width) continue;
      out.push([nr * width + nc, STEP_DIST[k]]);
    }
    return out;
  }

  function sourceCellsFromSpec(width, height, cellKm, wrapsX, land, spec) {
    const n = width * height;
    if (Array.isArray(spec.source_cells) && spec.source_cells.length) {
      const cells = spec.source_cells.map(c => Math.trunc(Number(c))).filter(c => c >= 0 && c < n);
      if (!cells.length) return [-1, []];
      const start = cells[0];
      const uniq = [...new Set(cells.filter(c => land[c]))].sort((a, b) => a - b);
      return [start, uniq];
    }
    let start = -1;
    if (spec.col != null && spec.row != null) {
      const c0 = wrapsX
        ? ((Math.trunc(Number(spec.col)) % width) + width) % width
        : Math.trunc(clamp(Math.trunc(Number(spec.col)), 0, width - 1));
      const r0 = Math.trunc(clamp(Math.trunc(Number(spec.row)), 0, height - 1));
      start = r0 * width + c0;
    } else if (Array.isArray(spec.points) && spec.points.length) {
      const p0 = spec.points[0];
      start = lonLatToCell(p0[0], p0[1], width, height, wrapsX);
    } else if (spec.lon != null && spec.lat != null) {
      start = lonLatToCell(spec.lon, spec.lat, width, height, wrapsX);
    } else {
      return [-1, []];
    }

    const chosen = new Set();
    if (Array.isArray(spec.points) && spec.points.length > 1) {
      for (const pt of spec.points) {
        const c = lonLatToCell(pt[0], pt[1], width, height, wrapsX);
        if (land[c]) chosen.add(c);
      }
    }
    if (land[start]) chosen.add(start);

    const rCells = Math.max(0.0, Number(spec.radius_km || 0) / Math.max(Number(cellKm), 1e-6));
    if (rCells >= 0.75) {
      const rLim = Math.min(Math.ceil(rCells), 16);
      const sr = Math.floor(start / width);
      const sc = start - sr * width;
      const r2 = rCells * rCells;
      for (let dr = -rLim; dr <= rLim; dr += 1) {
        const nr = sr + dr;
        if (nr < 0 || nr >= height) continue;
        for (let dc = -rLim; dc <= rLim; dc += 1) {
          if (dr * dr + dc * dc > r2) continue;
          const nc = wrapsX ? (((sc + dc) % width) + width) % width : sc + dc;
          if (nc < 0 || nc >= width) continue;
          const cell = nr * width + nc;
          if (land[cell]) chosen.add(cell);
        }
      }
    }
    return [start, [...chosen].sort((a, b) => a - b)];
  }

  /* Binary min-heap ordered by (elev, cell) — exact match to Python heapq. */
  function heapPush(heap, item) {
    heap.push(item);
    let i = heap.length - 1;
    while (i > 0) {
      const p = (i - 1) >> 1;
      const cur = heap[i], par = heap[p];
      if (cur[0] < par[0] || (cur[0] === par[0] && cur[1] < par[1])) {
        heap[i] = par;
        heap[p] = cur;
        i = p;
      } else {
        break;
      }
    }
  }

  function heapPop(heap) {
    const top = heap[0];
    const last = heap.pop();
    if (heap.length) {
      heap[0] = last;
      let i = 0;
      const len = heap.length;
      while (true) {
        let best = i;
        const l = i * 2 + 1;
        const r = l + 1;
        if (l < len && (heap[l][0] < heap[best][0]
            || (heap[l][0] === heap[best][0] && heap[l][1] < heap[best][1]))) {
          best = l;
        }
        if (r < len && (heap[r][0] < heap[best][0]
            || (heap[r][0] === heap[best][0] && heap[r][1] < heap[best][1]))) {
          best = r;
        }
        if (best === i) break;
        const tmp = heap[i];
        heap[i] = heap[best];
        heap[best] = tmp;
        i = best;
      }
    }
    return top;
  }

  function priorityFloodHollow(startCell, elev, land, isRiver, visited, width, height, wrapsX) {
    const lake = new Set([startCell]);
    const lakeOrder = [startCell];
    const inHeap = new Set([startCell]);
    const heap = [[Number(elev[startCell]), startCell]];
    let waterLevel = Number(elev[startCell]);

    while (heap.length) {
      const [z, u] = heapPop(heap);
      if (z > waterLevel) waterLevel = z;
      if (!land[u]) {
        return {
          spilled: true, ends: 'sea', spill_cell: u, outlet_cell: u,
          level_m: waterLevel, cells: [...lake].sort((a, b) => a - b),
        };
      }
      if (u !== startCell && isRiver[u] && !visited.has(u)) {
        return {
          spilled: true, ends: 'river', spill_cell: u, outlet_cell: u,
          level_m: waterLevel, cells: [...lake].sort((a, b) => a - b),
        };
      }

      let bestOutlet = -1;
      let bestOutletZ = waterLevel;
      const nbs = neighbors(u, width, height, wrapsX);
      for (const [v] of nbs) {
        if (lake.has(v) || visited.has(v)) continue;
        const vz = Number(elev[v]);
        if (!land[v] || vz < waterLevel - 1e-12) {
          if (bestOutlet < 0 || vz < bestOutletZ - 1e-12
              || (Math.abs(vz - bestOutletZ) <= 1e-12 && v < bestOutlet)) {
            bestOutlet = v;
            bestOutletZ = vz;
          }
        }
      }
      if (bestOutlet >= 0) {
        return {
          spilled: true, ends: 'continue', spill_cell: u, outlet_cell: bestOutlet,
          level_m: waterLevel, cells: [...lake].sort((a, b) => a - b),
        };
      }

      for (const [v] of nbs) {
        if (inHeap.has(v) || visited.has(v)) continue;
        if (lake.size >= MAX_LAKE_CELLS) {
          return {
            spilled: false, ends: 'lake', spill_cell: u, outlet_cell: -1,
            level_m: waterLevel, cells: [...lake].sort((a, b) => a - b),
          };
        }
        inHeap.add(v);
        lake.add(v);
        lakeOrder.push(v);
        heapPush(heap, [Number(elev[v]), v]);
      }
    }

    return {
      spilled: false, ends: 'lake', spill_cell: lakeOrder[lakeOrder.length - 1], outlet_cell: -1,
      level_m: waterLevel, cells: [...lake].sort((a, b) => a - b),
    };
  }

  function evalCatmullRom(pts, samplesPerSeg) {
    const n = pts.length;
    if (n < 2 || n === 2 || samplesPerSeg <= 1) return pts.slice();
    const firstLeg = [pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]];
    const lastLeg = [pts[n - 1][0] - pts[n - 2][0], pts[n - 1][1] - pts[n - 2][1]];
    const ext = [
      [pts[0][0] - firstLeg[0], pts[0][1] - firstLeg[1]],
      ...pts,
      [pts[n - 1][0] + lastLeg[0], pts[n - 1][1] + lastLeg[1]],
    ];
    const dist = (a, b) => Math.max(Math.hypot(b[0] - a[0], b[1] - a[1]), 1e-6);
    const lerp = (a, b, ta, tb, tVal) => {
      const w = (tVal - ta) / Math.max(tb - ta, 1e-9);
      return [a[0] * (1.0 - w) + b[0] * w, a[1] * (1.0 - w) + b[1] * w];
    };
    const out = [pts[0]];
    for (let i = 0; i < n - 1; i += 1) {
      const p0 = ext[i], p1 = ext[i + 1], p2 = ext[i + 2], p3 = ext[i + 3];
      const t0 = 0.0;
      const t1 = t0 + Math.sqrt(dist(p0, p1));
      const t2 = t1 + Math.sqrt(dist(p1, p2));
      const t3 = t2 + Math.sqrt(dist(p2, p3));
      for (let s = 1; s <= samplesPerSeg; s += 1) {
        const tv = t1 + (t2 - t1) * (s / samplesPerSeg);
        const a1 = lerp(p0, p1, t0, t1, tv);
        const a2 = lerp(p1, p2, t1, t2, tv);
        const a3 = lerp(p2, p3, t2, t3, tv);
        const b1 = lerp(a1, a2, t0, t2, tv);
        const b2 = lerp(a2, a3, t1, t3, tv);
        out.push(lerp(b1, b2, t1, t2, tv));
      }
    }
    return out;
  }

  /** Trace a single river from a source down the current elevation. */
  function traceRiverSource(field, spec = {}) {
    const w = Math.trunc(Number(field.width || 0));
    const h = Math.trunc(Number(field.height || 0));
    const n = w * h;
    const elev = field.elevation || [];
    const landArr = field.land || elev.map(z => (Number(z) > 0 ? 1 : 0));
    const rivArr = field.is_river || new Uint8Array(n);
    const ridArr = field.river_id || new Int32Array(n);
    const farmArr = field.farmland || new Uint8Array(n);
    const rnames = field.river_names || {};
    const towns = field.towns || [];
    const wrapsX = field.wraps_x !== undefined ? Boolean(field.wraps_x) : true;
    const ckm = Math.max(0.5, Number(field.cell_km || 55.6));
    const seed = Math.trunc(Number(spec.seed !== undefined ? spec.seed : (field.seed || 0)));

    const kind = KINDS.includes(spec.kind) ? spec.kind : 'spring';
    const regime = REGIMES.includes(spec.regime) ? spec.regime : 'perennial';
    const strength = clamp(Number(spec.strength_m3s ?? 250.0), 5.0, 50000.0);

    const [start, srcCells] = sourceCellsFromSpec(w, h, ckm, wrapsX, landArr, spec);
    if (start < 0 || !landArr[start]) {
      return {
        on_land: false, ends: 'sea', joined_river: null,
        source_cells: [], path_cells: [], course_points: [],
        spline_points: [], norm_spline_points: [], widths: [], discharges_m3s: [],
        lakes: [], lakes_filled: 0, lakes_area_km2: 0.0, length_km: 0.0,
        mouth_discharge_m3s: 0.0, low_discharge_m3s: 0.0, peak_discharge_m3s: 0.0,
        towns_passed: [], fields_cells: 0, fields_km2: 0.0, kind, regime,
      };
    }

    const visited = new Set([start]);
    const path = [start];
    const stepKms = [0.0];
    const lakes = [];
    const allLakeCells = new Set();
    let ends = 'lake';
    let joinedRiver = null;

    let cur = start;
    let steps = 0;
    while (steps < MAX_STEPS) {
      steps += 1;
      if (!landArr[cur]) {
        ends = 'sea';
        break;
      }
      if (cur !== start && rivArr[cur]) {
        ends = 'river';
        const rid = ridArr[cur];
        joinedRiver = rnames[String(rid)] || rnames[rid] || null;
        break;
      }

      const z = Number(elev[cur]);
      let bestNb = -1;
      let bestSlope = 0.0;
      let bestDist = 1.0;
      for (const [nb, distStep] of neighbors(cur, w, h, wrapsX)) {
        if (visited.has(nb)) continue;
        const slope = (z - Number(elev[nb])) / distStep;
        if (slope > bestSlope + 1e-12
            || (bestNb >= 0 && Math.abs(slope - bestSlope) <= 1e-12 && nb < bestNb)) {
          bestSlope = slope;
          bestNb = nb;
          bestDist = distStep;
        }
      }

      if (bestNb >= 0) {
        visited.add(bestNb);
        path.push(bestNb);
        stepKms.push(bestDist * ckm);
        cur = bestNb;
        continue;
      }

      const fill = priorityFloodHollow(cur, elev, landArr, rivArr, visited, w, h, wrapsX);
      const lakeCells = fill.cells;
      const areaKm2 = roundN(lakeCells.length * ckm * ckm, 1);
      lakes.push({
        cells: lakeCells,
        area_km2: areaKm2,
        level_m: roundN(Number(fill.level_m), 1),
        spill_cell: fill.spill_cell,
        points: lakeCells.slice(0, 120).map(c => cellLonLat(c, w, h)),
      });
      for (const c of lakeCells) {
        allLakeCells.add(c);
        visited.add(c);
      }

      if (!fill.spilled) {
        ends = 'lake';
        break;
      }
      const spill = fill.spill_cell;
      const outlet = fill.outlet_cell;
      if (spill !== cur) {
        const sr = Math.floor(cur / w), sc = cur - sr * w;
        const tr = Math.floor(spill / w), tc = spill - tr * w;
        let dc = Math.abs(tc - sc);
        if (wrapsX) dc = Math.min(dc, w - dc);
        path.push(spill);
        stepKms.push(Math.max(1.0, Math.hypot(tr - sr, dc)) * ckm);
        cur = spill;
      }
      if (fill.ends === 'sea') {
        ends = 'sea';
        break;
      }
      if (fill.ends === 'river') {
        ends = 'river';
        const rid = ridArr[spill];
        joinedRiver = rnames[String(rid)] || rnames[rid] || null;
        break;
      }
      if (outlet >= 0 && !visited.has(outlet)) {
        const sr = Math.floor(cur / w), sc = cur - sr * w;
        const tr = Math.floor(outlet / w), tc = outlet - tr * w;
        let dc = Math.abs(tc - sc);
        if (wrapsX) dc = Math.min(dc, w - dc);
        visited.add(outlet);
        path.push(outlet);
        stepKms.push(Math.max(1.0, Math.hypot(tr - sr, dc)) * ckm);
        cur = outlet;
      } else {
        ends = 'lake';
        break;
      }
    }

    const areaBoost = 1.0 + 0.12 * Math.min(Math.max(srcCells.length - 1, 0), 25);
    const kindFactor = kind === 'glacier_melt' ? 1.15 : 1.0;
    const q0 = strength * areaBoost * kindFactor;
    const gainRate = (kind === 'rain_area' ? 0.18 : 0.12) * Math.max(1.0, q0 ** 0.35);

    const discharges = [];
    const grads = [];
    const cumCells = [];
    let totalKm = 0.0;
    let qCur = q0;
    for (let i = 0; i < path.length; i += 1) {
      if (i === 0) {
        discharges.push(roundN(qCur, 1));
        grads.push(0.0);
        cumCells.push(0.0);
      } else {
        const skm = stepKms[i];
        totalKm += skm;
        const dz = Math.max(0.0, Number(elev[path[i - 1]]) - Number(elev[path[i]]));
        grads.push(dz / Math.max(skm * 1000.0, 1.0));
        qCur += gainRate * skm;
        discharges.push(roundN(qCur, 1));
        cumCells.push(cumCells[cumCells.length - 1] + skm / ckm);
      }
    }
    if (grads.length > 1) grads[0] = grads[1];

    const coords = [];
    for (let i = 0; i < path.length; i += 1) {
      const r = Math.floor(path[i] / w);
      const c = path[i] - r * w;
      let cx = c + 0.5;
      const cy = r + 0.5;
      if (i > 0 && wrapsX) {
        const dx = cx - coords[i - 1][0];
        if (dx > w * 0.5) cx -= w;
        else if (dx < -w * 0.5) cx += w;
      }
      coords.push([cx, cy]);
    }

    // Use BigInt-safe 32-bit unsigned multiply so phase matches Python exactly.
    const hash32 = ((Math.imul(seed, 2654435761) + Math.imul(start, 40503)) & 0xFFFF);
    const phase = (hash32 / 65536.0) * 2.0 * Math.PI;
    const meandered = [];
    const m = coords.length;
    for (let i = 0; i < m; i += 1) {
      let [cx, cy] = coords[i];
      if (i > 0 && i < m - 1) {
        const tx = coords[i + 1][0] - coords[i - 1][0];
        const ty = coords[i + 1][1] - coords[i - 1][1];
        const tlen = Math.hypot(tx, ty);
        if (tlen > 1e-6) {
          const nx = -ty / tlen;
          const ny = tx / tlen;
          const lowFactor = clamp(1.0 - grads[i] / 0.006, 0.0, 1.0);
          const amp = 0.42 * lowFactor * Math.min(1.5, 0.5 + 0.12 * Math.log1p(discharges[i]));
          const sPos = cumCells[i];
          const off = amp * Math.sin(2.0 * Math.PI * sPos / 7.5 + phase)
            + 0.35 * amp * Math.sin(2.0 * Math.PI * sPos / 13.0 + phase * 1.7);
          cx += nx * off;
          cy = clamp(cy + ny * off, 0.25, h - 0.25);
        }
      }
      meandered.push([cx, cy]);
    }

    const samplesPerSeg = m <= 80 ? 3 : m <= 200 ? 2 : 1;
    const dense = evalCatmullRom(meandered, samplesPerSeg);

    const splinePoints = [];
    const normSplinePoints = [];
    const widths = [];
    const dlen = dense.length;
    for (let idx = 0; idx < dlen; idx += 1) {
      const [gx, gy] = dense[idx];
      const wx = wrapsX ? (((gx % w) + w) % w) : clamp(gx, 0.0, w);
      const wy = clamp(gy, 0.0, h);
      const lonV = wrapLon(-180.0 + wx * 360.0 / w);
      const latV = roundN(clamp(90.0 - wy * 180.0 / h, -89.5, 89.5), 4);
      splinePoints.push([lonV, latV]);
      normSplinePoints.push([roundN(wx / w, 5), roundN(wy / h, 5)]);
      const frac = idx / Math.max(dlen - 1, 1);
      const qi = discharges[Math.min(m - 1, Math.round(frac * (m - 1)))];
      widths.push(roundN(clamp(0.75 + 0.52 * Math.log1p(qi), 1.4, 7.0), 2));
    }

    const coursePoints = path.map(c => cellLonLat(c, w, h));

    const touched = new Set([...path, ...allLakeCells]);
    const townsPassed = [];
    if (towns.length) {
      const nearCells = new Set(touched);
      for (const c of touched) {
        for (const [nb] of neighbors(c, w, h, wrapsX)) nearCells.add(nb);
      }
      const pathOrder = new Map();
      path.forEach((c, idx) => { if (!pathOrder.has(c)) pathOrder.set(c, idx); });
      const seenTowns = new Set();
      const matched = [];
      for (const town of towns) {
        if (town?.cell == null) continue;
        const tci = Math.trunc(Number(town.cell));
        if (!nearCells.has(tci)) continue;
        const tname = String(town.name || '').trim();
        if (!tname || seenTowns.has(tname)) continue;
        seenTowns.add(tname);
        let rankPos = pathOrder.has(tci) ? pathOrder.get(tci) : path.length;
        if (rankPos === path.length) {
          for (const [nb] of neighbors(tci, w, h, wrapsX)) {
            if (pathOrder.has(nb)) rankPos = Math.min(rankPos, pathOrder.get(nb));
          }
        }
        matched.push([rankPos, tname]);
      }
      matched.sort((a, b) => (a[0] - b[0]) || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
      for (const [, name] of matched) townsPassed.push(name);
    }

    let fieldsCells = 0;
    for (const c of touched) {
      if (c >= 0 && c < n && farmArr[c]) fieldsCells += 1;
    }
    const fieldsKm2 = roundN(fieldsCells * ckm * ckm, 1);
    const mouthQ = discharges.length ? roundN(discharges[discharges.length - 1], 1) : 0.0;
    let lowQ, peakQ;
    if (kind === 'glacier_melt') {
      lowQ = roundN(mouthQ * 0.25, 1);
      peakQ = roundN(mouthQ * 2.35, 1);
    } else if (regime === 'seasonal') {
      lowQ = roundN(mouthQ * 0.20, 1);
      peakQ = roundN(mouthQ * 2.10, 1);
    } else {
      lowQ = roundN(mouthQ * 0.75, 1);
      peakQ = roundN(mouthQ * 1.30, 1);
    }

    return {
      on_land: true,
      ends,
      joined_river: joinedRiver,
      source_cells: srcCells,
      path_cells: path,
      course_points: coursePoints,
      spline_points: splinePoints,
      norm_spline_points: normSplinePoints,
      widths,
      discharges_m3s: discharges,
      lakes,
      lakes_filled: lakes.length,
      lakes_area_km2: roundN(lakes.reduce((sum, item) => sum + item.area_km2, 0), 1),
      length_km: roundN(totalKm, 1),
      mouth_discharge_m3s: mouthQ,
      low_discharge_m3s: lowQ,
      peak_discharge_m3s: peakQ,
      towns_passed: townsPassed,
      fields_cells: fieldsCells,
      fields_km2: fieldsKm2,
      kind,
      regime,
    };
  }

  /** Human-readable live consequences read-out while placing or dragging a source. */
  function consequencesText(trace, {
    distance = v => `${Math.round(v)} km`,
    area = v => `${Math.round(v)} km²`,
    flow = v => `${Math.round(v)} m³/s`,
  } = {}) {
    if (!trace) return '';
    if (!trace.on_land) return t('Place the source on land to trace its river.');
    const endPart = trace.ends === 'sea'
      ? t('reaches the sea')
      : trace.ends === 'river'
        ? (trace.joined_river
          ? t('joins {river}', { river: trace.joined_river })
          : t('joins an existing river'))
        : t('ends in a closed lake');
    const parts = [
      `${distance(trace.length_km)} · ${endPart}`,
      t('~{flow} at mouth', { flow: flow(trace.mouth_discharge_m3s) }),
    ];
    if (trace.lakes_filled > 0) {
      parts.push(trace.lakes_filled === 1
        ? t('fills 1 lake ({area})', { area: area(trace.lakes_area_km2) })
        : t('fills {count} lakes ({area})', { count: trace.lakes_filled, area: area(trace.lakes_area_km2) }));
    }
    if (trace.towns_passed?.length) {
      const shown = trace.towns_passed.slice(0, 3).join(', ');
      parts.push(trace.towns_passed.length > 3
        ? t('passes {towns} +{more}', { towns: shown, more: trace.towns_passed.length - 3 })
        : t('passes {towns}', { towns: shown }));
    }
    if (trace.fields_cells > 0) {
      parts.push(t('crosses {area} of farmland', { area: area(trace.fields_km2) }));
    }
    return parts.join(' · ');
  }

  /** Plain-word report after a rebuild for a committed river source. */
  function sourceOutcomeText(row, flow = v => `${Math.round(v)} m³/s`) {
    if (!row) return t('Waiting for the next rebuild.');
    const pct = Math.round((Number(row.kept_share) || 0) * 100);
    if (row.status === 'unmatched' || !row.traced_cells) {
      return t('No land under this source, so no river formed.');
    }
    if (row.status === 'dry') {
      return t('Dry: the added water evaporated or soaked in before forming a river.');
    }
    return t('Simulation kept {percent}% of the traced course (~{flow}).', {
      percent: pct,
      flow: flow(Number(row.mouth_discharge_m3s) || 0),
    });
  }

  function isSource(operation) {
    return Boolean(operation && operation.domain === 'hydrology'
      && operation.feature_type === 'river_source' && operation.action === 'source');
  }

  return {
    KINDS,
    REGIMES,
    MAX_STEPS,
    MAX_LAKE_CELLS,
    isSource,
    traceRiverSource,
    consequencesText,
    sourceOutcomeText,
  };
}));
