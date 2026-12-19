(() => {
  'use strict';

  const CURVE_MAX_DEG = 40;
  const PAD = { left: 48, right: 14, top: 14, bottom: 26 };

  function fmtBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(2)} GB`;
    if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(1)} MB`;
    if (n >= 1024) return `${(n / 1024).toFixed(0)} KB`;
    return `${Math.round(n)} B`;
  }

  function fmtCell(km) {
    const v = Number(km) || 0;
    if (v >= 1.0) return `${v.toFixed(v >= 10 ? 1 : 2).replace(/\.00$/, '')} km`;
    return `${Math.round(v * 1000)} m`;
  }

  function activeWorldId() {
    return globalThis.AtlasHelpers?.appState?.()?.activeWorldId
      || window.appState?.()?.activeWorldId
      || window.state?.activeWorldId
      || null;
  }

  function postHeaders() {
    const token = document.querySelector('meta[name="atlas-session-token"]')?.content || '';
    return token
      ? { 'Content-Type': 'application/json', 'X-Atlas-Session': token }
      : { 'Content-Type': 'application/json' };
  }

  function openContinentNumber() {
    const cur = window.AtlasContinentMaps?.instance?.current?.();
    if (cur && !cur.region && Number(cur.number) > 0) return Number(cur.number);
    return null;
  }

  function isStudioVisible() {
    if (document.documentElement.getAttribute('data-title-screen') === 'shown') return false;
    const studio = document.getElementById('tab-studio');
    return Boolean(studio && !studio.classList.contains('hidden') && !studio.hidden);
  }

  // Fritsch-Carlson monotone PCHIP spline evaluated in log2(std / cell).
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
    const xs = sorted.map(k => k[0]);
    const ys = sorted.map(k => Math.log2(Math.max(1e-6, stdKm) / Math.max(1e-6, k[1])));
    const maxOct = Math.log2(Math.max(1e-6, stdKm) / Math.max(1e-6, minKm));
    if (slopeDeg <= xs[0]) return Math.min(maxOct, Math.max(0, ys[0]));
    if (slopeDeg >= xs[xs.length - 1]) return Math.min(maxOct, Math.max(0, ys[ys.length - 1]));
    const ms = pchipSlopes(xs, ys);
    let idx = 0;
    for (let i = 0; i < xs.length - 1; i++) {
      if (slopeDeg >= xs[i] && slopeDeg <= xs[i + 1]) { idx = i; break; }
    }
    const h = Math.max(1e-9, xs[idx + 1] - xs[idx]);
    const t = (slopeDeg - xs[idx]) / h;
    const t2 = t * t;
    const t3 = t2 * t;
    const val = (2 * t3 - 3 * t2 + 1) * ys[idx]
      + (t3 - 2 * t2 + t) * h * ms[idx]
      + (-2 * t3 + 3 * t2) * ys[idx + 1]
      + (t3 - t2) * h * ms[idx + 1];
    return Math.min(maxOct, Math.max(0, val));
  }

  const state = {
    worldId: null,
    scope: 'world',
    number: 1,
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
    hoverDeg: null,
    hoverKm: null,
    estTimer: 0,
    jobId: null,
    jobPoll: 0,
  };

  let card = null;
  let canvas = null;
  let ctx = null;
  let toolButton = null;

  function buildCard() {
    if (card) return card;
    card = document.createElement('section');
    card.id = 'slope-detail-card';
    card.hidden = true;
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-label', 'Slope Detail Curve');
    card.innerHTML = `
      <header class="sdc-header" id="sdc-drag-handle">
        <div class="sdc-title-group">
          <span class="sdc-title">Slope Detail Curve</span>
          <span class="sdc-badge">Ringworld</span>
        </div>
        <button type="button" class="sdc-close" id="sdc-close" title="Close (Esc)">×</button>
      </header>
      <div class="sdc-body">
        <div class="sdc-row sdc-row-between">
          <label class="sdc-field">
            <span>Scope</span>
            <select class="sdc-select" id="sdc-continent"></select>
            <button type="button" class="sdc-btn sdc-btn-sm" id="sdc-open-map" title="Open this map">Open map</button>
          </label>
          <label class="sdc-field">
            <span>Floor</span>
            <select class="sdc-select" id="sdc-floor"></select>
          </label>
        </div>

        <div class="sdc-hw-bar">
          <span class="sdc-hw-text" id="sdc-hw-text">Detecting hardware…</span>
          <button type="button" class="sdc-btn sdc-btn-sm" id="sdc-autofit">Auto-Fit</button>
        </div>

        <div class="sdc-row sdc-row-between">
          <label class="sdc-field">
            <span>Preset</span>
            <select class="sdc-select" id="sdc-preset">
              <option value="custom">Custom curve</option>
              <option value="optimal">Hardware Optimal</option>
              <option value="cliffs">Alpine Cliffs Only</option>
              <option value="ucurve">Coasts + Peaks (U-Curve)</option>
              <option value="uniform2k">Uniform ~2.2 km</option>
            </select>
          </label>
          <label class="sdc-check" title="Keep already-built heavy 512x512 Fine/Finest tiles instead of pruning flat terrain">
            <input type="checkbox" id="sdc-keep-base">
            <span>Keep base tiles</span>
          </label>
        </div>

        <div class="sdc-canvas-wrap">
          <canvas id="sdc-canvas" width="398" height="214"></canvas>
          <div class="sdc-canvas-hint">
            <span>Click to add · Drag to shape · Right/dbl-click removes</span>
            <span id="sdc-hover-readout">—</span>
          </div>
        </div>

        <div class="sdc-row sdc-row-between">
          <label class="sdc-check">
            <input type="checkbox" id="sdc-shore-enabled" checked>
            <span>Refine shoreline ribbon</span>
          </label>
          <label class="sdc-field">
            <span>Target</span>
            <select class="sdc-select" id="sdc-shore-per"></select>
          </label>
        </div>

        <div class="sdc-row sdc-row-between">
          <label class="sdc-check" title="Route rivers after terrain grain, dynamically promote canyon walls, and carve compound terraced gorges">
            <input type="checkbox" id="sdc-river-enabled" checked>
            <span id="sdc-river-label">Post-grain canyon &amp; river erosion</span>
          </label>
          <label class="sdc-field">
            <span>Target</span>
            <select class="sdc-select" id="sdc-river-per"></select>
          </label>
        </div>

        <div class="sdc-preview">
          <div class="sdc-stats">
            <div class="sdc-stat">
              <div class="sdc-stat-label">Disk Est.</div>
              <div class="sdc-stat-val" id="sdc-stat-disk">—</div>
            </div>
            <div class="sdc-stat">
              <div class="sdc-stat-label">Peak RAM</div>
              <div class="sdc-stat-val" id="sdc-stat-ram">—</div>
            </div>
            <div class="sdc-stat">
              <div class="sdc-stat-label">Build Time</div>
              <div class="sdc-stat-val" id="sdc-stat-time">—</div>
            </div>
          </div>
          <div class="sdc-tiers" id="sdc-tiers"></div>
          <div class="sdc-warning" id="sdc-warning" hidden></div>
        </div>

        <div class="sdc-progress" id="sdc-progress" hidden>
          <div class="sdc-progress-track"><div class="sdc-progress-fill" id="sdc-progress-fill"></div></div>
          <div class="sdc-status" id="sdc-status">Preparing…</div>
        </div>

        <div class="sdc-actions">
          <button type="button" class="sdc-btn" id="sdc-swap" disabled title="Instantly swap between the current build and the previous snapshot">Swap Previous</button>
          <div class="sdc-row">
            <button type="button" class="sdc-btn" id="sdc-cancel" hidden>Cancel</button>
            <button type="button" class="sdc-btn sdc-btn-primary" id="sdc-run">Rebuild World Map</button>
          </div>
        </div>
        <div class="sdc-note" id="sdc-note">Regeneration builds on an out-of-tree copy and swaps atomically so you can always revert in one click.</div>
      </div>
    `;
    document.body.appendChild(card);

    canvas = card.querySelector('#sdc-canvas');
    ctx = canvas.getContext('2d');
    wireCardEvents();
    wireDrag();
    return card;
  }

  function wireDrag() {
    const handle = card.querySelector('#sdc-drag-handle');
    let startX = 0, startY = 0, origLeft = 0, origTop = 0, dragging = false;
    handle.addEventListener('pointerdown', e => {
      if (e.target.closest('button')) return;
      dragging = true;
      const r = card.getBoundingClientRect();
      startX = e.clientX;
      startY = e.clientY;
      origLeft = r.left;
      origTop = r.top;
      card.style.right = 'auto';
      card.style.left = `${origLeft}px`;
      card.style.top = `${origTop}px`;
      handle.setPointerCapture?.(e.pointerId);
    });
    handle.addEventListener('pointermove', e => {
      if (!dragging) return;
      const left = Math.max(8, Math.min(window.innerWidth - 120, origLeft + e.clientX - startX));
      const top = Math.max(8, Math.min(window.innerHeight - 60, origTop + e.clientY - startY));
      card.style.left = `${left}px`;
      card.style.top = `${top}px`;
    });
    const end = () => { dragging = false; };
    handle.addEventListener('pointerup', end);
    handle.addEventListener('pointercancel', end);
  }

  function canvasDims() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const cssW = 398;
    const cssH = 214;
    if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(cssH * dpr);
      canvas.style.width = `${cssW}px`;
      canvas.style.height = `${cssH}px`;
    }
    return { w: cssW, h: cssH, dpr };
  }

  function plotRect(w, h) {
    return { x: PAD.left, y: PAD.top, w: w - PAD.left - PAD.right, h: h - PAD.top - PAD.bottom };
  }

  function toPlot(deg, cellKm, rect, stdKm, minKm) {
    const maxOct = Math.max(1, Math.log2(stdKm / minKm));
    const oct = Math.min(maxOct, Math.max(0, Math.log2(stdKm / Math.max(1e-6, cellKm))));
    const px = rect.x + (Math.min(CURVE_MAX_DEG, Math.max(0, deg)) / CURVE_MAX_DEG) * rect.w;
    // Higher resolution (larger oct) at bottom of Y axis so pulling down = sharper cells.
    const py = rect.y + (oct / maxOct) * rect.h;
    return { px, py };
  }

  function fromPlot(px, py, rect, stdKm, minKm) {
    const maxOct = Math.max(1, Math.log2(stdKm / minKm));
    const deg = Math.min(CURVE_MAX_DEG, Math.max(0, ((px - rect.x) / rect.w) * CURVE_MAX_DEG));
    const oct = Math.min(maxOct, Math.max(0, ((py - rect.y) / rect.h) * maxOct));
    const cellKm = stdKm / (2 ** oct);
    return { deg, cellKm };
  }

  function drawGraph() {
    if (!ctx || !state.profile) return;
    const { w, h, dpr } = canvasDims();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const rect = plotRect(w, h);
    const stdKm = Number(state.profile.std_cell_km) || 8.8;
    const minKm = stdKm / state.maxPer;
    const maxOct = Math.max(1, Math.round(Math.log2(state.maxPer)));

    // Background grid.
    ctx.fillStyle = '#0d1118';
    ctx.fillRect(rect.x, rect.y, rect.w, rect.h);

    // Horizontal dyadic rungs.
    ctx.font = '10px system-ui, sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (let k = 0; k <= maxOct; k++) {
      const y = rect.y + (k / maxOct) * rect.h;
      ctx.strokeStyle = k === 0 || k === maxOct ? 'rgba(255,255,255,0.2)' : 'rgba(255,255,255,0.08)';
      ctx.setLineDash(k === 0 || k === maxOct ? [] : [3, 3]);
      ctx.beginPath();
      ctx.moveTo(rect.x, y);
      ctx.lineTo(rect.x + rect.w, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = '#9aa6ba';
      ctx.fillText(fmtCell(stdKm / (2 ** k)), rect.x - 6, y);
    }

    // Vertical slope gridlines.
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const deg of [0, 5, 10, 15, 20, 30, 40]) {
      const x = rect.x + (deg / CURVE_MAX_DEG) * rect.w;
      ctx.strokeStyle = 'rgba(255,255,255,0.07)';
      ctx.beginPath();
      ctx.moveTo(x, rect.y);
      ctx.lineTo(x, rect.y + rect.h);
      ctx.stroke();
      ctx.fillStyle = '#8b97ab';
      ctx.fillText(`${deg}°`, x, rect.y + rect.h + 5);
    }

    // Slope histogram backdrop (log-scaled projected envelope).
    const hist = state.profile.histogram?.projected || state.profile.histogram?.bins || [];
    const stepDeg = Number(state.profile.histogram?.step_deg) || 0.5;
    if (hist.length) {
      let maxLog = 1;
      for (const v of hist) maxLog = Math.max(maxLog, Math.log10(1 + Math.max(0, v)));
      ctx.fillStyle = 'rgba(104, 168, 255, 0.20)';
      ctx.beginPath();
      ctx.moveTo(rect.x, rect.y + rect.h);
      for (let i = 0; i < hist.length; i++) {
        const deg = i * stepDeg;
        if (deg > CURVE_MAX_DEG) break;
        const x = rect.x + (deg / CURVE_MAX_DEG) * rect.w;
        const frac = Math.log10(1 + Math.max(0, hist[i])) / maxLog;
        const y = rect.y + rect.h - frac * rect.h * 0.85;
        ctx.lineTo(x, y);
      }
      ctx.lineTo(rect.x + rect.w, rect.y + rect.h);
      ctx.closePath();
      ctx.fill();
    }

    // Shoreline ribbon guide line.
    if (state.shorelineEnabled) {
      const sy = toPlot(0, stdKm / state.shorelinePer, rect, stdKm, minKm).py;
      ctx.strokeStyle = 'rgba(86, 214, 214, 0.45)';
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(rect.x, sy);
      ctx.lineTo(rect.x + rect.w, sy);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Shaded area under curve (higher resolution zone).
    const samples = 140;
    ctx.beginPath();
    for (let i = 0; i <= samples; i++) {
      const deg = (i / samples) * CURVE_MAX_DEG;
      const oct = evalPchipLog2(state.knots, deg, stdKm, minKm);
      const x = rect.x + (deg / CURVE_MAX_DEG) * rect.w;
      const y = rect.y + (oct / maxOct) * rect.h;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = '#ffd666';
    ctx.lineWidth = 2.2;
    ctx.stroke();

    ctx.lineTo(rect.x + rect.w, rect.y);
    ctx.lineTo(rect.x, rect.y);
    ctx.closePath();
    ctx.fillStyle = 'rgba(255, 214, 102, 0.08)';
    ctx.fill();

    // Knots.
    state.knots.forEach((k, idx) => {
      const { px, py } = toPlot(k[0], k[1], rect, stdKm, minKm);
      ctx.beginPath();
      ctx.arc(px, py, idx === state.dragIndex ? 6.5 : 5, 0, Math.PI * 2);
      ctx.fillStyle = idx === state.dragIndex ? '#fff2be' : '#ffd666';
      ctx.fill();
      ctx.strokeStyle = '#141820';
      ctx.lineWidth = 1.6;
      ctx.stroke();
    });
  }

  function findKnotNear(px, py) {
    if (!state.profile) return -1;
    const { w, h } = canvasDims();
    const rect = plotRect(w, h);
    const stdKm = Number(state.profile.std_cell_km) || 8.8;
    const minKm = stdKm / state.maxPer;
    let best = -1, bestD = 12;
    state.knots.forEach((k, i) => {
      const p = toPlot(k[0], k[1], rect, stdKm, minKm);
      const d = Math.hypot(p.px - px, p.py - py);
      if (d < bestD) { bestD = d; best = i; }
    });
    return best;
  }

  function canvasPoint(e) {
    const r = canvas.getBoundingClientRect();
    return { px: e.clientX - r.left, py: e.clientY - r.top };
  }

  function scheduleEstimate() {
    drawGraph();
    clearTimeout(state.estTimer);
    state.estTimer = setTimeout(() => fetchEstimate('estimate'), 130);
  }

  async function fetchEstimate(action = 'estimate') {
    if (!state.worldId || !state.profile) return;
    const isWorld = state.scope === 'world';
    const endpoint = isWorld
      ? `/api/worlds/${encodeURIComponent(state.worldId)}/world-slope-curve`
      : `/api/worlds/${encodeURIComponent(state.worldId)}/continent-slope-curve`;
    const payload = {
      action,
      knots: state.knots,
      max_per: state.maxPer,
      shoreline_enabled: state.shorelineEnabled,
      shoreline_per: state.shorelinePer,
      rivers_enabled: state.riversEnabled,
      rivers_per: state.riversPer,
      keep_existing_base: isWorld ? false : state.keepExistingBase,
    };
    if (!isWorld) payload.number = state.number;
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: postHeaders(),
      body: JSON.stringify(payload),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setStatus(body.error || 'Could not compute estimate.');
      return;
    }
    if (body.curve) {
      state.knots = body.curve.knots;
      state.maxPer = body.curve.max_per;
      drawGraph();
    }
    if (body.estimate) {
      state.estimate = body.estimate;
      renderEstimate();
    }
  }

  function renderEstimate() {
    const est = state.estimate;
    if (!est) return;
    const diskEl = card.querySelector('#sdc-stat-disk');
    const ramEl = card.querySelector('#sdc-stat-ram');
    const timeEl = card.querySelector('#sdc-stat-time');
    const tiersEl = card.querySelector('#sdc-tiers');
    const warnEl = card.querySelector('#sdc-warning');
    const runBtn = card.querySelector('#sdc-run');

    const curStr = fmtBytes(est.current_bytes);
    const nextStr = fmtBytes(est.estimated_bytes);
    const pct = est.current_bytes > 0
      ? Math.round((est.estimated_bytes - est.current_bytes) / est.current_bytes * 100)
      : null;
    diskEl.textContent = pct !== null ? `${nextStr} (${pct > 0 ? '+' : ''}${pct}%)` : nextStr;
    diskEl.title = `Current: ${curStr} → Estimated: ${nextStr}`;
    diskEl.className = 'sdc-stat-val ' + (!est.fits_budget ? 'is-bad' : (pct !== null && pct < 0 ? 'is-save' : ''));

    ramEl.textContent = fmtBytes(est.peak_ram_bytes);
    ramEl.className = 'sdc-stat-val ' + (!est.fits_memory ? 'is-bad' : '');

    timeEl.textContent = `~${Number(est.estimated_seconds || 0).toFixed(1)} s`;
    timeEl.className = 'sdc-stat-val ' + (est.estimated_seconds > 30 ? 'is-warn' : '');

    const parts = (est.tiers || [])
      .filter(t => t.patches > 0)
      .map(t => `${fmtCell(t.cell_km)}: ${t.patches}p (${fmtBytes(t.bytes)})`);
    tiersEl.textContent = parts.length
      ? `${est.total_patches} sparse 64×64 patches — ${parts.join(' · ')}`
      : '0 finer patches — entire continent stays at Standard resolution.';

    if (!est.fits_memory) {
      warnEl.hidden = false;
      warnEl.className = 'sdc-warning is-bad';
      warnEl.textContent = 'Exceeds available RAM. Raise the curve on gentle slopes or pick a coarser floor.';
      runBtn.disabled = true;
    } else if (!est.fits_budget) {
      warnEl.hidden = false;
      warnEl.className = 'sdc-warning is-bad';
      warnEl.textContent = `Exceeds continent disk budget (${fmtBytes(est.budget_bytes)}). Raise budget or prune flat terrain.`;
      runBtn.disabled = true;
    } else if (est.estimated_seconds > 45) {
      warnEl.hidden = false;
      warnEl.className = 'sdc-warning';
      warnEl.textContent = 'Large manual override curve — build may take over 45 seconds.';
      runBtn.disabled = Boolean(state.jobId);
    } else {
      warnEl.hidden = true;
      runBtn.disabled = Boolean(state.jobId);
    }

    syncSwapButton(est.previous);
  }

  function syncSwapButton(prev) {
    const btn = card.querySelector('#sdc-swap');
    const p = prev || state.profile?.previous;
    if (p && p.exists) {
      btn.disabled = Boolean(state.jobId);
      const sz = fmtBytes(p.disk_bytes);
      const cell = p.finest_cell_km ? ` · ${fmtCell(p.finest_cell_km)}` : '';
      btn.textContent = `Swap Previous (${sz}${cell})`;
    } else {
      btn.disabled = true;
      btn.textContent = 'Swap Previous';
    }
  }

  function setStatus(text) {
    const el = card.querySelector('#sdc-status');
    if (el) el.textContent = text;
  }

  function applyPreset(name) {
    if (!state.profile) return;
    const stdKm = Number(state.profile.std_cell_km) || 8.8;
    const minKm = stdKm / state.maxPer;
    if (name === 'optimal') {
      fetchEstimate('auto_fit');
      return;
    }
    if (name === 'cliffs') {
      state.knots = [
        [0, stdKm],
        [4.5, stdKm],
        [7.5, Math.max(minKm, stdKm / 4)],
        [13, Math.max(minKm, stdKm / 8)],
        [24, minKm],
        [CURVE_MAX_DEG, minKm],
      ];
    } else if (name === 'ucurve') {
      state.knots = [
        [0, Math.max(minKm, stdKm / 8)],
        [1.2, stdKm],
        [5.0, stdKm],
        [9.0, Math.max(minKm, stdKm / 8)],
        [18, minKm],
        [CURVE_MAX_DEG, minKm],
      ];
    } else if (name === 'uniform2k') {
      const target = Math.max(minKm, stdKm / 4);
      state.knots = [[0, target], [CURVE_MAX_DEG, target]];
    }
    scheduleEstimate();
  }

  function wireCardEvents() {
    card.querySelector('#sdc-close').addEventListener('click', () => { card.hidden = true; });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && card && !card.hidden) card.hidden = true;
    });

    card.querySelector('#sdc-continent').addEventListener('change', e => {
      const val = String(e.target.value || 'world');
      if (val === 'world') {
        state.scope = 'world';
      } else {
        state.scope = 'continent';
        state.number = Number(val) || 1;
      }
      syncScopeControls();
      loadProfile();
    });

    card.querySelector('#sdc-open-map').addEventListener('click', async () => {
      if (state.scope === 'world') {
        try {
          window.AtlasContinentMaps?.instance?.close?.();
        } catch (_e) {}
      } else if (state.number) {
        try {
          await window.AtlasContinentMaps?.instance?.openContinent?.(state.number);
        } catch (_e) {}
      }
      syncOpenMapButton();
    });

    card.querySelector('#sdc-floor').addEventListener('change', e => {
      const newPer = Number(e.target.value) || state.profile?.hardware?.auto_max_per || 16;
      state.maxPer = newPer;
      const stdKm = Number(state.profile?.std_cell_km) || 8.8;
      const minKm = stdKm / newPer;
      state.knots = state.knots.map(([d, km]) => [d, Math.max(minKm, Math.min(stdKm, km))]);
      scheduleEstimate();
    });

    card.querySelector('#sdc-autofit').addEventListener('click', () => {
      card.querySelector('#sdc-preset').value = 'optimal';
      fetchEstimate('auto_fit');
    });

    card.querySelector('#sdc-preset').addEventListener('change', e => {
      if (e.target.value !== 'custom') applyPreset(e.target.value);
    });

    card.querySelector('#sdc-keep-base').addEventListener('change', e => {
      state.keepExistingBase = Boolean(e.target.checked);
      scheduleEstimate();
    });

    card.querySelector('#sdc-shore-enabled').addEventListener('change', e => {
      state.shorelineEnabled = Boolean(e.target.checked);
      card.querySelector('#sdc-shore-per').disabled = !state.shorelineEnabled;
      scheduleEstimate();
    });

    card.querySelector('#sdc-shore-per').addEventListener('change', e => {
      state.shorelinePer = Number(e.target.value) || 8;
      scheduleEstimate();
    });

    card.querySelector('#sdc-river-enabled').addEventListener('change', e => {
      state.riversEnabled = Boolean(e.target.checked);
      card.querySelector('#sdc-river-per').disabled = !state.riversEnabled;
      scheduleEstimate();
    });

    card.querySelector('#sdc-river-per').addEventListener('change', e => {
      state.riversPer = Number(e.target.value) || 8;
      scheduleEstimate();
    });

    card.querySelector('#sdc-run').addEventListener('click', startRegenerate);
    card.querySelector('#sdc-cancel').addEventListener('click', cancelJob);
    card.querySelector('#sdc-swap').addEventListener('click', swapPrevious);

    // Canvas knot interaction.
    canvas.addEventListener('pointerdown', e => {
      if (!state.profile || e.button === 2) return;
      const { px, py } = canvasPoint(e);
      const { w, h } = canvasDims();
      const rect = plotRect(w, h);
      const stdKm = Number(state.profile.std_cell_km) || 8.8;
      const minKm = stdKm / state.maxPer;
      const hit = findKnotNear(px, py);
      if (hit >= 0) {
        state.dragIndex = hit;
      } else {
        const pt = fromPlot(px, py, rect, stdKm, minKm);
        state.knots.push([Math.round(pt.deg * 2) / 2, pt.cellKm]);
        state.knots.sort((a, b) => a[0] - b[0]);
        state.dragIndex = state.knots.findIndex(k => Math.abs(k[0] - Math.round(pt.deg * 2) / 2) < 0.01);
        card.querySelector('#sdc-preset').value = 'custom';
        scheduleEstimate();
      }
      canvas.setPointerCapture?.(e.pointerId);
      drawGraph();
    });

    canvas.addEventListener('pointermove', e => {
      if (!state.profile) return;
      const { px, py } = canvasPoint(e);
      const { w, h } = canvasDims();
      const rect = plotRect(w, h);
      const stdKm = Number(state.profile.std_cell_km) || 8.8;
      const minKm = stdKm / state.maxPer;
      const pt = fromPlot(px, py, rect, stdKm, minKm);
      const readout = card.querySelector('#sdc-hover-readout');
      if (readout) readout.textContent = `${pt.deg.toFixed(1)}° · ${fmtCell(pt.cellKm)}`;
      if (state.dragIndex < 0) return;
      const idx = state.dragIndex;
      let deg = pt.deg;
      if (idx === 0) deg = 0;
      else if (idx === state.knots.length - 1) deg = CURVE_MAX_DEG;
      else {
        const lo = state.knots[idx - 1][0] + 0.5;
        const hi = state.knots[idx + 1][0] - 0.5;
        deg = Math.min(hi, Math.max(lo, deg));
      }
      state.knots[idx] = [Number(deg.toFixed(2)), Number(pt.cellKm.toFixed(5))];
      card.querySelector('#sdc-preset').value = 'custom';
      scheduleEstimate();
    });

    const endDrag = () => { state.dragIndex = -1; drawGraph(); };
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);

    const removeAt = e => {
      e.preventDefault();
      const { px, py } = canvasPoint(e);
      const hit = findKnotNear(px, py);
      if (hit > 0 && hit < state.knots.length - 1) {
        state.knots.splice(hit, 1);
        card.querySelector('#sdc-preset').value = 'custom';
        scheduleEstimate();
      }
    };
    canvas.addEventListener('contextmenu', removeAt);
    canvas.addEventListener('dblclick', removeAt);
  }

  async function loadContinentsList() {
    const sel = card.querySelector('#sdc-continent');
    sel.innerHTML = '';
    const worldOpt = document.createElement('option');
    worldOpt.value = 'world';
    worldOpt.textContent = 'Whole Ringworld (World Map)';
    sel.appendChild(worldOpt);
    const wid = state.worldId;
    if (!wid) return;
    try {
      const res = await fetch(`/api/worlds/${encodeURIComponent(wid)}/continents`);
      const body = res.ok ? await res.json() : {};
      const rows = (body.continents || []).filter(c => ['generated', 'partial', 'out_of_date'].includes(c.status));
      if (rows.length && !rows.some(r => Number(r.number) === state.number)) {
        state.number = Number(rows[0].number);
      }
      for (const c of rows) {
        const opt = document.createElement('option');
        opt.value = String(c.number);
        opt.textContent = c.name ? `${c.name} (#${c.number})` : `Continent #${c.number}`;
        sel.appendChild(opt);
      }
    } catch (_err) {
      // World Map option remains available.
    }
    sel.value = state.scope === 'world' ? 'world' : String(state.number);
  }

  function syncScopeControls() {
    if (!card) return;
    const isWorld = state.scope === 'world';
    const keepWrap = card.querySelector('#sdc-keep-base')?.closest('.sdc-check');
    if (keepWrap) keepWrap.hidden = isWorld;
    const rivLabel = card.querySelector('#sdc-river-label');
    if (rivLabel) rivLabel.textContent = isWorld ? 'Post-grain canyon & river erosion' : 'Refine river corridors';
    const runBtn = card.querySelector('#sdc-run');
    if (runBtn) runBtn.textContent = isWorld ? 'Rebuild World Map' : 'Regenerate Detail';
    const noteEl = card.querySelector('#sdc-note');
    if (noteEl) {
      noteEl.textContent = isWorld
        ? 'Rebuilds the World Map (terrain grain -> river splines -> canyon erosion -> climate & peoples) into out-of-tree staging and swaps atomically so you can revert in one click.'
        : 'Regeneration builds on an out-of-tree copy and swaps atomically so you can always revert in one click.';
    }
    syncOpenMapButton();
  }

  async function loadProfile() {
    if (!state.worldId) return;
    const isWorld = state.scope === 'world';
    card.querySelector('#sdc-hw-text').textContent = isWorld ? 'Measuring World Map & hardware…' : 'Measuring continent & hardware…';
    const url = isWorld
      ? `/api/worlds/${encodeURIComponent(state.worldId)}/world-slope-curve`
      : `/api/worlds/${encodeURIComponent(state.worldId)}/continent-slope-curve?number=${encodeURIComponent(state.number)}`;
    const res = await fetch(url);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      card.querySelector('#sdc-hw-text').textContent = body.error || 'Slope Detail Curve is unavailable for this world.';
      card.querySelector('#sdc-run').disabled = true;
      return;
    }
    state.profile = body;
    const hw = body.hardware;
    const autoKm = fmtCell(hw.auto_min_cell_km || (body.std_cell_km / hw.auto_max_per));
    card.querySelector('#sdc-hw-text').innerHTML =
      `<strong>${hw.cores}</strong> cores · <strong>${(hw.avail_ram_bytes / 1024 ** 3).toFixed(1)} GB</strong> free → Auto floor: <strong>${autoKm}</strong>`;

    const floorSel = card.querySelector('#sdc-floor');
    floorSel.innerHTML = '';
    for (const c of hw.override_choices || []) {
      const opt = document.createElement('option');
      opt.value = String(c.per);
      const tag = c.is_auto ? ' (Auto)' : (c.is_override ? ' (Override)' : '');
      opt.textContent = `${fmtCell(c.cell_km)}${tag}`;
      floorSel.appendChild(opt);
    }

    const shoreSel = card.querySelector('#sdc-shore-per');
    shoreSel.innerHTML = '';
    for (const c of body.shoreline_choices || []) {
      const opt = document.createElement('option');
      opt.value = String(c.per);
      opt.textContent = fmtCell(c.cell_km);
      shoreSel.appendChild(opt);
    }

    const riverSel = card.querySelector('#sdc-river-per');
    riverSel.innerHTML = '';
    for (const c of body.river_choices || body.shoreline_choices || []) {
      const opt = document.createElement('option');
      opt.value = String(c.per);
      opt.textContent = fmtCell(c.cell_km);
      riverSel.appendChild(opt);
    }

    const curve = body.curve || {};
    state.maxPer = Number(curve.max_per) || hw.auto_max_per;
    state.knots = (curve.knots || []).map(([d, km]) => [Number(d), Number(km)]);
    if (state.knots.length && state.knots[state.knots.length - 1][0] < CURVE_MAX_DEG) {
      state.knots.push([CURVE_MAX_DEG, state.knots[state.knots.length - 1][1]]);
    }
    state.shorelineEnabled = curve.shoreline_enabled !== false;
    state.shorelinePer = Number(curve.shoreline_per) || 8;
    state.riversEnabled = curve.rivers_enabled !== false;
    state.riversPer = Number(curve.rivers_per) || 8;
    state.keepExistingBase = Boolean(curve.keep_existing_base);

    floorSel.value = String(state.maxPer);
    shoreSel.value = String(state.shorelinePer);
    shoreSel.disabled = !state.shorelineEnabled;
    card.querySelector('#sdc-shore-enabled').checked = state.shorelineEnabled;
    riverSel.value = String(state.riversPer);
    riverSel.disabled = !state.riversEnabled;
    card.querySelector('#sdc-river-enabled').checked = state.riversEnabled;
    card.querySelector('#sdc-keep-base').checked = state.keepExistingBase;

    state.estimate = body.estimate;
    drawGraph();
    renderEstimate();
  }

  function syncOpenMapButton() {
    const btn = card?.querySelector('#sdc-open-map');
    if (!btn) return;
    if (state.scope === 'world') {
      const inSubmap = Boolean(openContinentNumber());
      btn.hidden = !inSubmap;
      btn.disabled = !inSubmap;
      btn.textContent = 'World map';
      btn.title = 'Return to the World Map overview';
      return;
    }
    const isOpen = openContinentNumber() === Number(state.number);
    btn.hidden = isOpen;
    btn.disabled = isOpen || !state.number;
    btn.textContent = 'Open map';
    btn.title = 'Open this continent map';
  }

  async function reattachActiveJob() {
    if (!state.worldId || state.jobId) return;
    try {
      const res = await fetch(`/api/generate/status?world_id=${encodeURIComponent(state.worldId)}`);
      if (!res.ok) return;
      const body = await res.json().catch(() => ({}));
      if ((body.kind === 'continent_slope_detail' || body.kind === 'world_slope_detail')
          && (body.status === 'running' || body.status === 'queued')) {
        state.jobId = String(body.world_id || state.worldId);
        const prog = card.querySelector('#sdc-progress');
        const fill = card.querySelector('#sdc-progress-fill');
        const runBtn = card.querySelector('#sdc-run');
        const cancelBtn = card.querySelector('#sdc-cancel');
        prog.hidden = false;
        fill.style.width = `${Math.max(2, Math.min(100, Math.round(Number(body.progress ?? 0))))}%`;
        setStatus(body.current_step || body.message || body.status || 'Building slope detail…');
        runBtn.disabled = true;
        cancelBtn.hidden = false;
        pollJob();
      }
    } catch (_err) {}
  }

  async function startRegenerate() {
    if (!state.worldId || !state.profile || state.jobId) return;
    const isWorld = state.scope === 'world';
    const prog = card.querySelector('#sdc-progress');
    const fill = card.querySelector('#sdc-progress-fill');
    const runBtn = card.querySelector('#sdc-run');
    const cancelBtn = card.querySelector('#sdc-cancel');
    prog.hidden = false;
    fill.style.width = '4%';
    setStatus(isWorld ? 'Starting staged World Map slope rebuild…' : 'Starting staged slope detail build…');
    runBtn.disabled = true;
    cancelBtn.hidden = false;

    const url = isWorld
      ? `/api/worlds/${encodeURIComponent(state.worldId)}/world-slope-detail`
      : `/api/worlds/${encodeURIComponent(state.worldId)}/continents/${encodeURIComponent(state.number)}/slope-detail`;
    const res = await fetch(url, {
      method: 'POST',
      headers: postHeaders(),
      body: JSON.stringify({
        knots: state.knots,
        max_per: state.maxPer,
        shoreline_enabled: state.shorelineEnabled,
        shoreline_per: state.shorelinePer,
        rivers_enabled: state.riversEnabled,
        rivers_per: state.riversPer,
        keep_existing_base: isWorld ? false : state.keepExistingBase,
      }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok || !(body.world_id || body.status === 'started' || body.status === 'queued')) {
      setStatus(body.error || 'Could not start slope detail job.');
      runBtn.disabled = false;
      cancelBtn.hidden = true;
      return;
    }
    state.jobId = String(body.world_id || state.worldId);
    setStatus(body.status === 'queued' ? 'Queued slope rebuild…' : (isWorld ? 'Rebuilding World Map…' : 'Building slope detail…'));
    pollJob();
  }

  async function pollJob() {
    if (!state.jobId) return;
    clearTimeout(state.jobPoll);
    try {
      const res = await fetch(`/api/generate/status?world_id=${encodeURIComponent(state.jobId)}`);
      const body = await res.json().catch(() => ({}));
      const status = body.status || body.state || '';
      const isSlopeKind = body.kind === 'continent_slope_detail' || body.kind === 'world_slope_detail';
      const pct = Math.max(2, Math.min(100, Math.round(Number(body.progress ?? 0))));
      card.querySelector('#sdc-progress-fill').style.width = `${pct}%`;
      setStatus(body.current_step || body.message || status || 'Building slope detail…');
      if (status === 'completed' || status === 'done' || status === 'succeeded' || (body.kind && !isSlopeKind)) {
        const wasWorld = body.kind === 'world_slope_detail' || state.scope === 'world';
        state.jobId = null;
        card.querySelector('#sdc-cancel').hidden = true;
        card.querySelector('#sdc-progress-fill').style.width = '100%';
        setStatus(isSlopeKind
          ? (body.current_step || body.message || 'Slope rebuild applied.')
          : 'Slope detail status updated.');
        await loadProfile();
        if (wasWorld && body.kind === 'world_slope_detail') {
          try {
            await globalThis.AtlasHelpers?.reloadWorld?.(state.worldId, { rebuilt: true, restoreTab: false });
          } catch (_e) {}
        } else {
          window.AtlasContinentMaps?.instance?.refreshDetail?.();
        }
        return;
      }
      if (status === 'failed' || status === 'cancelled' || status === 'error') {
        state.jobId = null;
        card.querySelector('#sdc-cancel').hidden = true;
        card.querySelector('#sdc-run').disabled = false;
        setStatus(body.error || body.current_step || body.message || 'Job stopped.');
        return;
      }
    } catch (_err) {
      // Retry transiently.
    }
    state.jobPoll = setTimeout(pollJob, 450);
  }

  async function cancelJob() {
    if (!state.jobId) return;
    await fetch('/api/generate/cancel', {
      method: 'POST',
      headers: postHeaders(),
      body: JSON.stringify({ world_id: state.jobId }),
    }).catch(() => {});
    setStatus('Cancelling… active map stays untouched.');
  }

  async function swapPrevious() {
    if (!state.worldId || state.jobId) return;
    const isWorld = state.scope === 'world';
    const btn = card.querySelector('#sdc-swap');
    btn.disabled = true;
    const endpoint = isWorld
      ? `/api/worlds/${encodeURIComponent(state.worldId)}/world-slope-curve`
      : `/api/worlds/${encodeURIComponent(state.worldId)}/continent-slope-curve`;
    const payload = isWorld
      ? { action: 'swap_previous' }
      : { action: 'swap_previous', number: state.number };
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: postHeaders(),
      body: JSON.stringify(payload),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setStatus(body.error || 'Could not swap previous detail.');
      btn.disabled = false;
      return;
    }
    card.querySelector('#sdc-progress').hidden = false;
    card.querySelector('#sdc-progress-fill').style.width = '100%';
    setStatus(isWorld ? 'Swapped World Map snapshot (< 50 ms).' : 'Swapped detail snapshot (< 50 ms).');
    await loadProfile();
    if (isWorld) {
      try {
        await globalThis.AtlasHelpers?.reloadWorld?.(state.worldId, { rebuilt: true, restoreTab: false });
      } catch (_e) {}
    } else {
      window.AtlasContinentMaps?.instance?.refreshDetail?.();
    }
  }

  async function openCard() {
    if (!isStudioVisible()) return;
    buildCard();
    const wid = activeWorldId();
    if (!wid) return;
    state.worldId = wid;
    const curNum = openContinentNumber();
    if (curNum) {
      state.scope = 'continent';
      state.number = curNum;
    } else {
      state.scope = 'world';
    }
    card.hidden = false;
    syncScopeControls();
    await loadContinentsList();
    syncScopeControls();
    await loadProfile();
    await reattachActiveJob();
  }

  let ribbonButton = null;

  function findCloserMapsSection() {
    const menu = document.getElementById('map-tools-menu');
    if (!menu) return null;
    const sections = [...menu.querySelectorAll('.world-tool-section')];
    if (!sections.length) return null;
    return sections.find(s => s.querySelector('#btn-region-lens, #btn-atlas-rectangle'))
      || sections[0];
  }

  function injectToolButton() {
    const section = findCloserMapsSection();
    let seatedInMenu = false;
    if (section) {
      if (!toolButton) {
        toolButton = document.createElement('button');
        toolButton.type = 'button';
        toolButton.id = 'btn-slope-detail-curve';
        toolButton.className = 'world-task-action';
        toolButton.textContent = 'Slope Detail Curve…';
        toolButton.title = 'Shape cell resolution vs. terrain steepness and shoreline ribbon (Ringworlds)';
        toolButton.addEventListener('click', () => {
          const menu = document.getElementById('map-tools-menu');
          if (menu) menu.open = false;
          openCard();
        });
      }
      toolButton.classList.remove('world-view-aid');
      if (toolButton.parentElement !== section) {
        section.appendChild(toolButton);
      }
      seatedInMenu = true;
    }

    const toolsPane = document.querySelector('#map-ribbon [data-ribbon-pane="tools"]');
    const toolsMenu = document.getElementById('map-tools-menu');
    if (toolsPane) {
      if (!ribbonButton) {
        ribbonButton = document.createElement('button');
        ribbonButton.type = 'button';
        ribbonButton.id = 'btn-ribbon-slope-curve';
        ribbonButton.className = 'world-task-action';
        ribbonButton.textContent = 'Slope curve';
        ribbonButton.title = 'Open the Slope Detail Curve card (Ringworlds)';
        ribbonButton.addEventListener('click', () => openCard());
      }
      if (ribbonButton.parentElement !== toolsPane) {
        toolsPane.insertBefore(ribbonButton, (toolsMenu && toolsMenu.parentElement === toolsPane) ? toolsMenu : null);
      }
    }

    return seatedInMenu && Boolean(ribbonButton && ribbonButton.isConnected);
  }

  function maybeAutoOpenFromHash() {
    if (window.location.hash !== '#slope-detail-curve') return;
    let attempts = 0;
    const timer = window.setInterval(async () => {
      attempts += 1;
      const wid = activeWorldId();
      if (!isStudioVisible() || !wid) {
        if (attempts > 400) window.clearInterval(timer);
        return;
      }
      window.clearInterval(timer);
      try {
        window.history.replaceState(null, '', window.location.pathname + window.location.search);
      } catch (_e) {}
      if (!openContinentNumber()) {
        try {
          await window.AtlasContinentMaps?.instance?.openContinent?.(1);
        } catch (_e) {}
      }
      await openCard();
    }, 150);
  }

  function init() {
    injectToolButton();
    let pending = false;
    const obs = new MutationObserver(() => {
      if (pending) return;
      pending = true;
      window.requestAnimationFrame(() => {
        pending = false;
        injectToolButton();
        if (card && !card.hidden && !isStudioVisible()) card.hidden = true;
        if (card && !card.hidden) syncOpenMapButton();
      });
    });
    obs.observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-title-screen'] });
    const studio = document.getElementById('tab-studio');
    if (studio) {
      obs.observe(studio, { attributes: true, attributeFilter: ['class', 'hidden'] });
    }
    document.addEventListener('cartovox:own-map', () => syncOpenMapButton());
    maybeAutoOpenFromHash();
  }

  window.AtlasSlopeDetailCurve = Object.freeze({ open: openCard });
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
