/* The Slope Detail Curve (Tools › Closer maps › Slope detail), on a flat
   world, a doughnut world or a single ringworld.

   The author draws a curve of cell size against slope (a monotone PCHIP in
   log2 of the cell, the server's world/continent_slope_detail.py
   eval_pchip_log2) over the world's slope histogram, picks the finest cell,
   the coast and river cells, and sees the disk, memory and time it costs.

   * The world map: POST /api/worlds/<id>/world-slope-detail rebuilds the
     whole world with finer cells where the ground is steep, on the coasts
     and in carved canyons (world/world_slope_detail.py). It is a whole flat
     rebuild, followed in the build window like any other; the version it
     replaced is kept for Swap with previous until the world is rebuilt some
     other way.
   * A continent map: POST /api/worlds/<id>/continents/<n>/slope-detail adds
     the same grain to that continent's finer tiles only.

   Estimates and the swap are POST /api/worlds/<id>/world-slope-curve and
   /continent-slope-curve; the profile is their GET. The panel is the map's
   floating tool drawer like the Coast Lab, opened from its Tools button,
   which flat-world-map.js shows only on a world the rebuild supports. */
(function attachAtlasSlopeDetailCurve(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSlopeDetailCurve = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function slopeDetailCurveModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);

  const CURVE_MAX_DEG = 40;
  const PAD = Object.freeze({ left: 52, right: 12, top: 10, bottom: 24 });
  const SLOPE_KINDS = Object.freeze(['world_slope_detail', 'continent_slope_detail']);

  function bytesText(bytes) {
    const value = Number(bytes) || 0;
    if (value >= 1024 ** 3) return `${localeNumber(value / 1024 ** 3, { maximumFractionDigits: 1 })} GB`;
    if (value >= 1024 ** 2) return `${localeNumber(value / 1024 ** 2, { maximumFractionDigits: value >= 100 * 1024 ** 2 ? 0 : 1 })} MB`;
    return `${localeNumber(value / 1024, { maximumFractionDigits: 0 })} KB`;
  }

  function cellText(km) {
    const value = Number(km) || 0;
    const Units = globalThis.AtlasUnits;
    if (value >= 1) {
      const digits = value >= 10 ? 1 : 2;
      return Units ? Units.format('distance-km', value, { digits })
        : `${localeNumber(value, { maximumFractionDigits: digits })} km`;
    }
    return Units ? Units.format('length-m', value * 1000, { digits: 0 })
      : `${localeNumber(Math.round(value * 1000))} m`;
  }

  function secondsText(seconds) {
    const value = Math.max(1, Math.round(Number(seconds) || 0));
    if (value < 90) return t('about {count} s', { count: value });
    return t('about {count} min', { count: Math.round(value / 60) });
  }

  // Fritsch-Carlson monotone PCHIP evaluated in log2(standard / cell), as the
  // server's eval_pchip_log2 reads the same knots.
  function pchipSlopes(xs, ys) {
    const n = xs.length;
    const m = new Array(n).fill(0);
    if (n < 2) return m;
    const h = [];
    const d = [];
    for (let i = 0; i < n - 1; i++) {
      h.push(Math.max(1e-9, xs[i + 1] - xs[i]));
      d.push((ys[i + 1] - ys[i]) / h[i]);
    }
    if (n === 2) { m[0] = m[1] = d[0]; return m; }
    for (let k = 1; k < n - 1; k++) {
      if (d[k - 1] * d[k] <= 0) m[k] = 0;
      else {
        const w1 = 2 * h[k] + h[k - 1];
        const w2 = h[k] + 2 * h[k - 1];
        m[k] = (w1 + w2) / (w1 / d[k - 1] + w2 / d[k]);
      }
    }
    const edge = (h0, h1, d0, d1) => {
      const v = ((2 * h0 + h1) * d0 - h0 * d1) / Math.max(1e-9, h0 + h1);
      if (Math.sign(v) !== Math.sign(d0)) return 0;
      if (Math.sign(d0) !== Math.sign(d1) && Math.abs(v) > Math.abs(3 * d0)) return 3 * d0;
      return v;
    };
    m[0] = edge(h[0], h[1], d[0], d[1]);
    m[n - 1] = edge(h[n - 2], h[n - 3], d[n - 2], d[n - 3]);
    return m;
  }

  function evalPchipLog2(knots, slopeDeg, stdKm, minKm) {
    const sorted = [...knots].sort((a, b) => a[0] - b[0]);
    if (!sorted.length) return 0;
    const xs = sorted.map(k => k[0]);
    const ys = sorted.map(k => Math.log2(Math.max(1e-6, stdKm) / Math.max(1e-6, k[1])));
    const maxOct = Math.log2(Math.max(1e-6, stdKm) / Math.max(1e-6, minKm));
    const clamp = v => Math.min(maxOct, Math.max(0, v));
    if (slopeDeg <= xs[0]) return clamp(ys[0]);
    if (slopeDeg >= xs[xs.length - 1]) return clamp(ys[ys.length - 1]);
    const ms = pchipSlopes(xs, ys);
    let idx = 0;
    for (let i = 0; i < xs.length - 1; i++) {
      if (slopeDeg >= xs[i] && slopeDeg <= xs[i + 1]) { idx = i; break; }
    }
    const h = Math.max(1e-9, xs[idx + 1] - xs[idx]);
    const s = (slopeDeg - xs[idx]) / h;
    const s2 = s * s;
    const s3 = s2 * s;
    return clamp((2 * s3 - 3 * s2 + 1) * ys[idx] + (s3 - 2 * s2 + s) * h * ms[idx]
      + (-2 * s3 + 3 * s2) * ys[idx + 1] + (s3 - s2) * h * ms[idx + 1]);
  }

  /* The ready-made curves, as knots for a standard cell and the finest. */
  function presetKnots(name, stdKm, minKm) {
    const at = share => Math.max(minKm, stdKm / share);
    if (name === 'cliffs') {
      return [[0, stdKm], [4.5, stdKm], [7.5, at(4)], [13, at(8)], [24, minKm], [CURVE_MAX_DEG, minKm]];
    }
    if (name === 'ucurve') {
      return [[0, at(8)], [1.2, stdKm], [5, stdKm], [9, at(8)], [18, minKm], [CURVE_MAX_DEG, minKm]];
    }
    if (name === 'uniform') return [[0, at(4)], [CURVE_MAX_DEG, at(4)]];
    return null;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const state = {
      world: null,
      scope: 'world',
      number: 0,
      profile: null,
      knots: [],
      maxPer: 16,
      shorelineEnabled: true,
      shorelinePer: 8,
      riversEnabled: true,
      riversPer: 8,
      keepExistingBase: false,
      estimate: null,
      dragIndex: -1,
      estimateTimer: 0,
      version: 0,
      running: false,
      adopted: false,
      adoptTimer: 0,
    };
    let initialized = false;

    function postJson(url, body) {
      const token = doc.querySelector('meta[name="atlas-session-token"]')?.content || '';
      const headers = { 'Content-Type': 'application/json' };
      if (token) headers['X-Atlas-Session'] = token;
      return win.fetch(url, { method: 'POST', headers, body: JSON.stringify(body) });
    }

    async function readJson(response) {
      return response.json().catch(() => ({}));
    }

    function errorText(body, fallback) {
      const said = body?.i18n?.error;
      return (said && globalThis.AtlasInterfaceLanguage?.say?.(said, body.error)) || body?.error || fallback;
    }

    function setStatus(text) {
      const node = el('slope-detail-status');
      if (node) node.textContent = text || '';
    }

    function base() {
      return `/api/worlds/${encodeURIComponent(state.world)}`;
    }

    function isWorld() {
      return state.scope === 'world';
    }

    function openContinent() {
      const current = win.AtlasContinentMaps?.instance?.current?.();
      return current && !current.region && Number(current.number) > 0 ? Number(current.number) : 0;
    }

    /* ---- the graph ------------------------------------------------- */

    function canvasSize() {
      const canvas = el('slope-detail-canvas');
      const cssW = Math.max(200, Math.round(canvas.clientWidth || 360));
      const cssH = Math.round(cssW * 0.52);
      const dpr = Math.min(2, win.devicePixelRatio || 1);
      if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
        canvas.width = Math.round(cssW * dpr);
        canvas.height = Math.round(cssH * dpr);
        canvas.style.height = `${cssH}px`;
      }
      return { w: cssW, h: cssH, dpr };
    }

    function plotRect(w, h) {
      return { x: PAD.left, y: PAD.top, w: w - PAD.left - PAD.right, h: h - PAD.top - PAD.bottom };
    }

    function stdKm() {
      return Number(state.profile?.std_cell_km) || 8.8;
    }

    function toPlot(deg, cellKm, rect) {
      const minKm = stdKm() / state.maxPer;
      const maxOct = Math.max(1, Math.log2(stdKm() / minKm));
      const oct = Math.min(maxOct, Math.max(0, Math.log2(stdKm() / Math.max(1e-6, cellKm))));
      return {
        px: rect.x + (Math.min(CURVE_MAX_DEG, Math.max(0, deg)) / CURVE_MAX_DEG) * rect.w,
        // Finer cells lower down: pulling a point down asks for more detail.
        py: rect.y + (oct / maxOct) * rect.h,
      };
    }

    function fromPlot(px, py, rect) {
      const minKm = stdKm() / state.maxPer;
      const maxOct = Math.max(1, Math.log2(stdKm() / minKm));
      const deg = Math.min(CURVE_MAX_DEG, Math.max(0, ((px - rect.x) / rect.w) * CURVE_MAX_DEG));
      const oct = Math.min(maxOct, Math.max(0, ((py - rect.y) / rect.h) * maxOct));
      return { deg, cellKm: stdKm() / (2 ** oct) };
    }

    function widestGap() {
      let gap = 0, index = -1;
      state.knots.forEach(([deg], i) => {
        if (i && deg - state.knots[i - 1][0] > gap) {
          gap = deg - state.knots[i - 1][0];
          index = i;
        }
      });
      return gap >= 1 ? index : -1;
    }

    function showCoordinates() {
      const list = el('slope-knots');
      if (!list || !state.profile) return;
      const knots = state.knots;
      el('slope-add').disabled = widestGap() < 0;
      if (list.children.length !== knots.length) {
        list.replaceChildren();
        knots.forEach((_, index) => {
          const row = doc.createElement('div');
          row.className = 'slope-knot';
          for (const label of [t('Slope') + ' (°)', t('Cell size') + ' (km)']) {
            const input = doc.createElement('input');
            input.type = 'number';
            input.setAttribute('aria-label', label + ' · ' + (index + 1));
            row.append(input);
          }
          const remove = doc.createElement('button');
          remove.type = 'button';
          remove.className = 'btn btn-sm btn-ghost';
          remove.textContent = '×';
          remove.title = t('Remove point');
          remove.setAttribute('aria-label', remove.title + ' · ' + (index + 1));
          remove.disabled = !index || index === knots.length - 1;
          remove.onclick = () => {
            state.knots.splice(index, 1);
            curveEdited();
            el('slope-add').focus();
          };
          row.append(remove);
          list.append(row);
        });
      }
      knots.forEach(([deg, km], index) => {
        const [x, y] = list.children[index].children;
        const fixed = !index || index === knots.length - 1;
        Object.assign(x, { disabled: fixed, min: fixed ? deg : knots[index - 1][0] + 0.5,
          max: fixed ? deg : knots[index + 1][0] - 0.5, step: '0.5' });
        Object.assign(y, { min: stdKm() / state.maxPer, max: stdKm(), step: 'any' });
        for (const [axis, field, value] of [[0, x, deg], [1, y, km]]) {
          if (doc.activeElement !== field) field.value = String(value);
          field.onchange = () => {
            const next = Number.isFinite(field.valueAsNumber) ? field.valueAsNumber : value;
            field.value = String(Math.max(Number(field.min), Math.min(Number(field.max), next)));
            state.knots[index][axis] = Number(field.value);
            curveEdited();
          };
        }
      });
    }

    function draw() {
      showCoordinates();
      const canvas = el('slope-detail-canvas');
      const ctx = canvas?.getContext?.('2d');
      if (!ctx || !state.profile) return;
      const { w, h, dpr } = canvasSize();
      const css = win.getComputedStyle(canvas);
      const colour = (name, fallback) => css.getPropertyValue(name).trim() || fallback;
      const ink = colour('--dock-ink', 'currentColor');
      const quiet = colour('--dock-ink-2', ink);
      const line = colour('--dock-line', quiet);
      const accent = colour('--dock-accent-hi', ink);
      const water = colour('--info', quiet);
      const font = `${colour('--text-2xs', '10px')} ${colour('--sans', 'sans-serif')}`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const rect = plotRect(w, h);
      const minKm = stdKm() / state.maxPer;
      const maxOct = Math.max(1, Math.round(Math.log2(state.maxPer)));

      ctx.font = font;
      ctx.lineWidth = 1;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      for (let k = 0; k <= maxOct; k++) {
        const y = rect.y + (k / maxOct) * rect.h;
        ctx.strokeStyle = line;
        ctx.setLineDash(k === 0 || k === maxOct ? [] : [3, 3]);
        ctx.beginPath(); ctx.moveTo(rect.x, y); ctx.lineTo(rect.x + rect.w, y); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = quiet;
        ctx.fillText(cellText(stdKm() / (2 ** k)), rect.x - 6, y);
      }
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      for (const deg of [0, 5, 10, 15, 20, 30, 40]) {
        const x = rect.x + (deg / CURVE_MAX_DEG) * rect.w;
        ctx.strokeStyle = line;
        ctx.beginPath(); ctx.moveTo(x, rect.y); ctx.lineTo(x, rect.y + rect.h); ctx.stroke();
        ctx.fillStyle = quiet;
        ctx.fillText(`${deg}°`, x, rect.y + rect.h + 5);
      }

      // How much of the land has each slope, on a log scale behind the curve.
      const hist = state.profile.histogram?.projected || state.profile.histogram?.bins || [];
      const step = Number(state.profile.histogram?.step_deg) || 0.5;
      if (hist.length) {
        let top = 1;
        for (const v of hist) top = Math.max(top, Math.log10(1 + Math.max(0, v)));
        ctx.globalAlpha = 0.22;
        ctx.fillStyle = water;
        ctx.beginPath();
        ctx.moveTo(rect.x, rect.y + rect.h);
        for (let i = 0; i < hist.length && i * step <= CURVE_MAX_DEG; i++) {
          const x = rect.x + (i * step / CURVE_MAX_DEG) * rect.w;
          ctx.lineTo(x, rect.y + rect.h - (Math.log10(1 + Math.max(0, hist[i])) / top) * rect.h * 0.85);
        }
        ctx.lineTo(rect.x + rect.w, rect.y + rect.h);
        ctx.closePath();
        ctx.fill();
        ctx.globalAlpha = 1;
      }

      if (state.shorelineEnabled) {
        const y = toPlot(0, stdKm() / state.shorelinePer, rect).py;
        ctx.strokeStyle = water;
        ctx.setLineDash([5, 4]);
        ctx.beginPath(); ctx.moveTo(rect.x, y); ctx.lineTo(rect.x + rect.w, y); ctx.stroke();
        ctx.setLineDash([]);
      }

      ctx.beginPath();
      for (let i = 0; i <= 140; i++) {
        const deg = (i / 140) * CURVE_MAX_DEG;
        const oct = evalPchipLog2(state.knots, deg, stdKm(), minKm);
        const x = rect.x + (deg / CURVE_MAX_DEG) * rect.w;
        const y = rect.y + (oct / maxOct) * rect.h;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = accent;
      ctx.lineWidth = 2;
      ctx.stroke();
      state.knots.forEach((knot, index) => {
        const { px, py } = toPlot(knot[0], knot[1], rect);
        ctx.beginPath();
        ctx.arc(px, py, index === state.dragIndex ? 6 : 4.5, 0, Math.PI * 2);
        ctx.fillStyle = accent;
        ctx.fill();
        ctx.strokeStyle = ink;
        ctx.lineWidth = 1;
        ctx.stroke();
      });
    }

    function knotNear(px, py) {
      const { w, h } = canvasSize();
      const rect = plotRect(w, h);
      let best = -1;
      let bestDistance = 12;
      state.knots.forEach((knot, index) => {
        const p = toPlot(knot[0], knot[1], rect);
        const distance = Math.hypot(p.px - px, p.py - py);
        if (distance < bestDistance) { bestDistance = distance; best = index; }
      });
      return best;
    }

    function pointIn(event) {
      const box = el('slope-detail-canvas').getBoundingClientRect();
      return { px: event.clientX - box.left, py: event.clientY - box.top };
    }

    function curveEdited() {
      const preset = el('slope-detail-preset');
      if (preset) preset.value = 'custom';
      scheduleEstimate();
    }

    function onPointerDown(event) {
      if (!state.profile || event.button === 2) return;
      const { px, py } = pointIn(event);
      const hit = knotNear(px, py);
      if (hit >= 0) {
        state.dragIndex = hit;
      } else {
        const { w, h } = canvasSize();
        const point = fromPlot(px, py, plotRect(w, h));
        const deg = Math.round(point.deg * 2) / 2;
        state.knots.push([deg, point.cellKm]);
        state.knots.sort((a, b) => a[0] - b[0]);
        state.dragIndex = state.knots.findIndex(k => Math.abs(k[0] - deg) < 0.01);
        curveEdited();
      }
      event.currentTarget.setPointerCapture?.(event.pointerId);
      draw();
    }

    function onPointerMove(event) {
      if (!state.profile) return;
      const { px, py } = pointIn(event);
      const { w, h } = canvasSize();
      const point = fromPlot(px, py, plotRect(w, h));
      const readout = el('slope-detail-readout');
      if (readout) {
        readout.textContent = t('{slope}° slope: {cell} cells', {
          slope: localeNumber(point.deg, { maximumFractionDigits: 1 }), cell: cellText(point.cellKm) });
      }
      if (state.dragIndex < 0) return;
      const index = state.dragIndex;
      let deg = point.deg;
      if (index === 0) deg = 0;
      else if (index === state.knots.length - 1) deg = CURVE_MAX_DEG;
      else deg = Math.min(state.knots[index + 1][0] - 0.5, Math.max(state.knots[index - 1][0] + 0.5, deg));
      state.knots[index] = [Number(deg.toFixed(2)), Number(point.cellKm.toFixed(5))];
      curveEdited();
    }

    function onRemove(event) {
      event.preventDefault();
      const { px, py } = pointIn(event);
      const hit = knotNear(px, py);
      if (hit > 0 && hit < state.knots.length - 1) {
        state.knots.splice(hit, 1);
        curveEdited();
      }
    }

    /* ---- the server ------------------------------------------------ */

    function curvePayload(action) {
      const payload = {
        action,
        knots: state.knots,
        max_per: state.maxPer,
        shoreline_enabled: state.shorelineEnabled,
        shoreline_per: state.shorelinePer,
        rivers_enabled: state.riversEnabled,
        rivers_per: state.riversPer,
        keep_existing_base: isWorld() ? false : state.keepExistingBase,
      };
      if (!isWorld()) payload.number = state.number;
      return payload;
    }

    function scheduleEstimate() {
      draw();
      win.clearTimeout(state.estimateTimer);
      state.estimateTimer = win.setTimeout(() => estimate('estimate'), 150);
    }

    async function estimate(action = 'estimate') {
      if (!state.world || !state.profile) return;
      const version = state.version;
      const route = isWorld() ? 'world-slope-curve' : 'continent-slope-curve';
      try {
        const response = await postJson(`${base()}/${route}`, curvePayload(action));
        const body = await readJson(response);
        if (version !== state.version) return;
        if (!response.ok) {
          setStatus(errorText(body, t('The estimate could not be worked out.')));
          return;
        }
        if (body.curve) {
          state.knots = body.curve.knots;
          state.maxPer = Number(body.curve.max_per) || state.maxPer;
          draw();
        }
        if (body.estimate) {
          state.estimate = body.estimate;
          renderEstimate();
        }
      } catch (_error) {
        if (version === state.version) setStatus(t('The estimate could not be worked out.'));
      }
    }

    function fillSelect(select, rows, label) {
      if (!select) return;
      select.replaceChildren(...rows.map(row => {
        const option = doc.createElement('option');
        option.value = String(row.per);
        option.textContent = label(row);
        return option;
      }));
    }

    async function loadScopes() {
      const select = el('slope-detail-scope');
      if (!select) return;
      const options = [{ value: 'world', label: t('The whole world map') }];
      try {
        const response = await win.fetch(`${base()}/continents`);
        const body = response.ok ? await readJson(response) : {};
        for (const row of body.continents || []) {
          if (!['generated', 'partial', 'out_of_date'].includes(row.status)) continue;
          options.push({ value: String(row.number), label: row.name
            ? t('{name} (continent {number})', { name: row.name, number: row.number })
            : t('Continent {number}', { number: row.number }) });
        }
      } catch (_error) {
        // The whole world map stays on offer.
      }
      select.replaceChildren(...options.map(row => {
        const option = doc.createElement('option');
        option.value = row.value;
        option.textContent = row.label;
        return option;
      }));
      const wanted = isWorld() ? 'world' : String(state.number);
      if (options.some(row => row.value === wanted)) select.value = wanted;
      else { state.scope = 'world'; select.value = 'world'; }
    }

    function syncScope() {
      const world = isWorld();
      const keep = el('slope-detail-keep-row');
      if (keep) keep.hidden = world;
      const rivers = el('slope-detail-rivers-label');
      if (rivers) rivers.textContent = world ? t('Carve canyons along rivers') : t('Finer river corridors');
      const run = el('btn-slope-detail-run');
      if (run) run.textContent = world ? t('Rebuild the world map') : t('Add detail to this continent');
      const note = el('slope-detail-note');
      if (note) {
        note.textContent = world
          ? t('The world is simulated again with the finer ground: climate, rivers, peoples and names. Names and pins stay with their places. The version before is kept so you can swap back.')
          : t('Only this continent map gets the finer tiles; the world map is not simulated again. The tiles before are kept so you can swap back.');
      }
    }

    async function loadProfile() {
      if (!state.world) return;
      const version = ++state.version;
      const machine = el('slope-detail-machine');
      const run = el('btn-slope-detail-run');
      if (machine) machine.textContent = t('Measuring the map and this computer…');
      if (run) run.disabled = true;
      const url = isWorld() ? `${base()}/world-slope-curve`
        : `${base()}/continent-slope-curve?number=${encodeURIComponent(state.number)}`;
      let response;
      let body;
      try {
        response = await win.fetch(url);
        body = await readJson(response);
      } catch (_error) {
        response = { ok: false };
        body = {};
      }
      if (version !== state.version) return;
      const panelBody = el('slope-detail-body');
      if (!response.ok) {
        state.profile = null;
        if (machine) machine.textContent = errorText(body, t('The Slope Detail Curve is not available for this world.'));
        panelBody?.classList.add('is-unavailable');
        return;
      }
      panelBody?.classList.remove('is-unavailable');
      state.profile = body;
      const hw = body.hardware || {};
      if (machine) {
        machine.textContent = t('{cores} cores and {memory} free: finest cells {cell} on this computer.', {
          cores: hw.cores, memory: bytesText(hw.avail_ram_bytes),
          cell: cellText(hw.auto_min_cell_km || (body.std_cell_km / (hw.auto_max_per || 1))) });
      }
      fillSelect(el('slope-detail-floor'), hw.override_choices || [], row => (row.is_auto
        ? t('{cell} (fits this computer)', { cell: cellText(row.cell_km) })
        : row.is_override ? t('{cell} (more than this computer suits)', { cell: cellText(row.cell_km) })
          : cellText(row.cell_km)));
      fillSelect(el('slope-detail-shore-per'), body.shoreline_choices || [], row => cellText(row.cell_km));
      fillSelect(el('slope-detail-river-per'), body.river_choices || body.shoreline_choices || [],
        row => cellText(row.cell_km));
      const curve = body.curve || {};
      state.maxPer = Number(curve.max_per) || hw.auto_max_per || 16;
      state.knots = (curve.knots || []).map(([deg, km]) => [Number(deg), Number(km)]);
      const last = state.knots[state.knots.length - 1];
      if (last && last[0] < CURVE_MAX_DEG) state.knots.push([CURVE_MAX_DEG, last[1]]);
      state.initialKnots = state.knots.map(knot => [...knot]);
      state.shorelineEnabled = curve.shoreline_enabled !== false;
      state.shorelinePer = Number(curve.shoreline_per) || 8;
      state.riversEnabled = curve.rivers_enabled !== false;
      state.riversPer = Number(curve.rivers_per) || 8;
      state.keepExistingBase = Boolean(curve.keep_existing_base);
      const set = (id, key, value) => { const node = el(id); if (node) node[key] = value; };
      set('slope-detail-floor', 'value', String(state.maxPer));
      set('slope-detail-shore-per', 'value', String(state.shorelinePer));
      set('slope-detail-shore-per', 'disabled', !state.shorelineEnabled);
      set('slope-detail-shore', 'checked', state.shorelineEnabled);
      set('slope-detail-river-per', 'value', String(state.riversPer));
      set('slope-detail-river-per', 'disabled', !state.riversEnabled);
      set('slope-detail-rivers', 'checked', state.riversEnabled);
      set('slope-detail-keep', 'checked', state.keepExistingBase);
      const stale = body.detail?.status === 'stale';
      setStatus(stale ? t('The world has been rebuilt since its last slope detail, so the finer ground is gone. Your curve is kept: rebuild to bring it back.') : '');
      state.estimate = body.estimate;
      draw();
      renderEstimate();
    }

    function renderEstimate() {
      const est = state.estimate;
      const run = el('btn-slope-detail-run');
      if (!est) return;
      const change = est.current_bytes > 0
        ? Math.round((est.estimated_bytes - est.current_bytes) / est.current_bytes * 100) : null;
      const disk = el('slope-detail-disk');
      if (disk) {
        disk.textContent = change === null ? bytesText(est.estimated_bytes)
          : t('{size} ({change}%)', { size: bytesText(est.estimated_bytes), change: change > 0 ? `+${change}` : change });
        disk.classList.toggle('is-over', !est.fits_budget);
      }
      const ram = el('slope-detail-ram');
      if (ram) {
        ram.textContent = bytesText(est.peak_ram_bytes);
        ram.classList.toggle('is-over', !est.fits_memory);
      }
      const time = el('slope-detail-time');
      if (time) time.textContent = secondsText(est.estimated_seconds);
      const tiers = (est.tiers || []).filter(row => row.patches > 0);
      const tierNode = el('slope-detail-tiers');
      if (tierNode) {
        tierNode.textContent = tiers.length
          ? t('{count} patches of finer ground: {tiers}', { count: est.total_patches,
            tiers: tiers.map(row => t('{cell} ×{patches}', { cell: cellText(row.cell_km), patches: row.patches })).join(', ') })
          : t('No ground is steep enough for finer cells with this curve.');
      }
      const warning = el('slope-detail-warning');
      let text = '';
      if (!est.fits_memory) text = t('This curve needs more memory than is free. Raise the curve on gentle slopes or choose larger finest cells.');
      else if (!est.fits_budget) text = t('This curve needs more disk than its budget of {size}. Raise the curve on gentle slopes or choose larger finest cells.', { size: bytesText(est.budget_bytes) });
      else if (est.estimated_seconds > 45) text = t('This curve may take more than a minute to build.');
      if (warning) {
        warning.textContent = text;
        warning.classList.toggle('hidden', !text);
      }
      if (run) run.disabled = state.running || !est.fits_memory || !est.fits_budget;
      syncSwap(est.previous || state.profile?.previous);
    }

    function syncSwap(previous) {
      const button = el('btn-slope-detail-swap');
      if (!button) return;
      const kept = previous && previous.exists;
      const versions = el('slope-versions');
      if (versions) {
        versions.hidden = !kept;
        const scope = el('slope-detail-scope')?.selectedOptions?.[0]?.textContent;
        versions.textContent = kept ? t('Current') + ' · ' + [state.versionLabel, scope].filter(Boolean).join(' · ')
          + '\n' + t('Previous') + ' · ' + previous.timestamp : '';
      }
      button.disabled = !kept || state.running;
      button.title = kept
        ? t('Swap the map with the version from {time} ({size} kept), and back again', {
          time: previous.timestamp || '', size: bytesText(previous.kept_bytes || previous.disk_bytes) })
        : t('Swap the map with the version before the last rebuild, and back again');
    }

    function attach(jobId, kind) {
      const bridge = win.AtlasEditorBridge;
      const world = kind === 'world_slope_detail';
      const started = bridge?.attachJob?.(jobId, {
        kind,
        startText: world ? t('Rebuilding the world map with the slope detail curve…')
          : t('Adding slope detail to the continent…'),
        subtitle: t('Slope Detail Curve'),
        onComplete: () => {
          state.running = false;
          if (!world) win.AtlasContinentMaps?.instance?.refreshDetail?.();
          if (!el('slope-detail-panel')?.classList.contains('hidden')) loadProfile();
        },
        onFailure: () => {
          state.running = false;
          renderEstimate();
        },
        onCancel: () => {
          state.running = false;
          renderEstimate();
        },
      });
      if (!started) {
        state.running = false;
        setStatus(t('The rebuild started; follow it in the build window.'));
      }
    }

    async function run() {
      if (!state.world || !state.profile || state.running) return;
      const world = isWorld();
      if (world) {
        const confirm = win.AtlasEditorBridge?.requestConfirmation;
        const description = t('The world is simulated again on the finer ground: rivers and coasts move a little, and peoples and realms are placed again. Names and pins stay with their places, and the version before is kept so you can swap back.');
        const ok = typeof confirm === 'function'
          ? await confirm({ eyebrow: t('Slope Detail Curve'), title: t('Rebuild the world map with this curve?'),
            description, confirmLabel: t('Rebuild') })
          : win.confirm(description);
        if (!ok) return;
      }
      state.running = true;
      renderEstimate();
      setStatus(t('Starting…'));
      const url = world ? `${base()}/world-slope-detail`
        : `${base()}/continents/${encodeURIComponent(state.number)}/slope-detail`;
      const payload = curvePayload('build');
      delete payload.action;
      delete payload.number;
      try {
        const response = await postJson(url, payload);
        const body = await readJson(response);
        if (!response.ok) {
          state.running = false;
          setStatus(errorText(body, t('The rebuild could not start.')));
          renderEstimate();
          return;
        }
        setStatus('');
        attach(String(body.world_id || state.world), world ? 'world_slope_detail' : 'continent_slope_detail');
      } catch (_error) {
        state.running = false;
        setStatus(t('The rebuild could not start.'));
        renderEstimate();
      }
    }

    async function swap() {
      if (!state.world || state.running) return;
      const button = el('btn-slope-detail-swap');
      if (button) button.disabled = true;
      const world = isWorld();
      const route = world ? 'world-slope-curve' : 'continent-slope-curve';
      const payload = world ? { action: 'swap_previous' } : { action: 'swap_previous', number: state.number };
      try {
        const response = await postJson(`${base()}/${route}`, payload);
        const body = await readJson(response);
        if (!response.ok) {
          setStatus(errorText(body, t('The previous version could not be swapped back.')));
          await loadProfile();
          return;
        }
        setStatus(world ? t('Swapped with the previous version of the world map.')
          : t('Swapped with the previous detail of this continent.'));
        if (world) await win.AtlasEditorBridge?.reloadWorld?.(state.world, { rebuilt: true, restoreTab: false });
        else win.AtlasContinentMaps?.instance?.refreshDetail?.();
        await loadProfile();
      } catch (_error) {
        setStatus(t('The previous version could not be swapped back.'));
      }
    }

    /* A slope job already running for this world (the panel reopened, the
       page reloaded): the build window follows it; the panel waits, and
       asks again until it has ended. */
    async function adoptRunning() {
      const world = state.world;
      win.clearTimeout(state.adoptTimer);
      if (!world || (state.running && !state.adopted)) return;
      let live = state.adopted;
      try {
        const response = await win.fetch(`/api/generate/status?world_id=${encodeURIComponent(world)}`);
        if (response.ok) {
          const body = await readJson(response);
          live = SLOPE_KINDS.includes(body.kind) && ['running', 'queued'].includes(body.status);
        }
      } catch (_error) {
        // No answer: what was known stands.
      }
      if (world !== state.world || (state.running && !state.adopted)) return;
      if (live) {
        state.running = state.adopted = true;
        renderEstimate();
        setStatus(t('A slope detail rebuild is running; follow it in the build window.'));
        win.clearTimeout(state.adoptTimer);
        state.adoptTimer = win.setTimeout(adoptRunning, 3000);
      } else if (state.adopted) {
        state.running = state.adopted = false;
        await loadProfile();
      }
    }

    /* ---- the panel ------------------------------------------------- */

    async function open() {
      const panel = el('slope-detail-panel');
      if (!panel || !state.world) return;
      panel.classList.remove('hidden');
      el('btn-slope-detail')?.setAttribute('aria-pressed', 'true');
      const number = openContinent();
      if (number) { state.scope = 'continent'; state.number = number; } else state.scope = 'world';
      syncScope();
      await loadScopes();
      syncScope();
      await loadProfile();
      await adoptRunning();
    }

    function close() {
      el('slope-detail-panel')?.classList.add('hidden');
      el('btn-slope-detail')?.setAttribute('aria-pressed', 'false');
    }

    function toggle() {
      if (el('slope-detail-panel')?.classList.contains('hidden')) open();
      else close();
    }

    /* Called as any world opens (web/flat-world-map.js worldOpened): the
       button stands only on a single flat sheet the rebuild supports. */
    function worldOpened(record, card) {
      const supported = Boolean(record && card && !card.ring_system);
      const changed = state.world !== (supported ? record.id : null);
      state.world = supported ? record.id : null;
      state.versionLabel = supported ? [record.name, record.active_revision].filter(Boolean).join(' · ') : '';
      const button = el('btn-slope-detail');
      if (button) button.hidden = !supported;
      if (changed) {
        state.version += 1;
        state.profile = null;
        state.running = state.adopted = false;
        win.clearTimeout(state.adoptTimer);
        close();
      }
    }

    function init() {
      if (initialized) return;
      const panel = el('slope-detail-panel');
      if (!panel) return;
      initialized = true;
      el('btn-slope-detail')?.addEventListener('click', toggle);
      el('btn-close-slope-detail')?.addEventListener('click', close);
      el('slope-detail-scope')?.addEventListener('change', event => {
        const value = String(event.target.value || 'world');
        if (value === 'world') state.scope = 'world';
        else { state.scope = 'continent'; state.number = Number(value) || 0; }
        syncScope();
        loadProfile();
      });
      el('slope-reset')?.addEventListener('click', () => {
        if (!state.initialKnots) return;
        state.knots = state.initialKnots.map(([x, y]) => [x, Math.max(stdKm() / state.maxPer, y)]);
        curveEdited();
      });
      el('slope-add')?.addEventListener('click', () => {
        const i = widestGap();
        if (i < 0) return;
        const [x, y] = state.knots[i];
        const [a, b] = state.knots[i - 1];
        state.knots.splice(i, 0, [(x + a) / 2, (y + b) / 2]);
        curveEdited();
        el('slope-knots').children[i].firstChild.focus();
      });
      el('slope-detail-floor')?.addEventListener('change', event => {
        state.maxPer = Number(event.target.value) || state.profile?.hardware?.auto_max_per || 16;
        const minKm = stdKm() / state.maxPer;
        state.knots = state.knots.map(([deg, km]) => [deg, Math.max(minKm, Math.min(stdKm(), km))]);
        scheduleEstimate();
      });
      el('slope-detail-preset')?.addEventListener('change', event => {
        const name = event.target.value;
        if (name === 'optimal') { estimate('auto_fit'); return; }
        const knots = presetKnots(name, stdKm(), stdKm() / state.maxPer);
        if (knots) { state.knots = knots; scheduleEstimate(); }
      });
      el('slope-detail-keep')?.addEventListener('change', event => {
        state.keepExistingBase = Boolean(event.target.checked);
        scheduleEstimate();
      });
      el('slope-detail-shore')?.addEventListener('change', event => {
        state.shorelineEnabled = Boolean(event.target.checked);
        const per = el('slope-detail-shore-per');
        if (per) per.disabled = !state.shorelineEnabled;
        scheduleEstimate();
      });
      el('slope-detail-shore-per')?.addEventListener('change', event => {
        state.shorelinePer = Number(event.target.value) || 8;
        scheduleEstimate();
      });
      el('slope-detail-rivers')?.addEventListener('change', event => {
        state.riversEnabled = Boolean(event.target.checked);
        const per = el('slope-detail-river-per');
        if (per) per.disabled = !state.riversEnabled;
        scheduleEstimate();
      });
      el('slope-detail-river-per')?.addEventListener('change', event => {
        state.riversPer = Number(event.target.value) || 8;
        scheduleEstimate();
      });
      el('btn-slope-detail-run')?.addEventListener('click', run);
      el('btn-slope-detail-swap')?.addEventListener('click', swap);
      const canvas = el('slope-detail-canvas');
      if (canvas) {
        canvas.addEventListener('pointerdown', onPointerDown);
        canvas.addEventListener('pointermove', onPointerMove);
        const end = () => { state.dragIndex = -1; draw(); };
        canvas.addEventListener('pointerup', end);
        canvas.addEventListener('pointercancel', end);
        canvas.addEventListener('contextmenu', onRemove);
        canvas.addEventListener('dblclick', onRemove);
      }
      /* The map pans on pointer events; the panel keeps its own. */
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        panel.addEventListener(type, event => event.stopPropagation());
      });
      win.addEventListener('resize', () => {
        if (!panel.classList.contains('hidden')) draw();
      });
      /* Text the script wrote (the map choices, cell sizes, the estimate)
         is said again in the new language. */
      win.addEventListener('atlas:interface-language-changed', async () => {
        if (panel.classList.contains('hidden') || !state.world) return;
        syncScope();
        await loadScopes();
        await loadProfile();
      });
      // A world opened before this script loaded.
      const opened = win.AtlasFlatWorldMap?.instance?.opened?.();
      worldOpened(opened?.world || null, opened?.card || null);
    }

    return Object.freeze({
      init, open, close, worldOpened,
      state: () => ({ world: state.world, scope: state.scope, number: state.number,
        knots: state.knots.map(knot => [...knot]), maxPer: state.maxPer, running: state.running,
        estimate: state.estimate ? { ...state.estimate } : null }),
    });
  }

  const api = { create, evalPchipLog2, pchipSlopes, presetKnots, CURVE_MAX_DEG };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
