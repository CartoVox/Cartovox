/* Create › Describe › Mark your mountains.

   The Mountain guide (world/mountain_guide.py) let an author mark where
   mountains go on an import's guide page and in the Sculptor, once a world
   existed. This is the same guide before the world exists: a blank
   equirectangular sheet, the chosen land shape's sample coast drawn faintly
   as a guide, and the Sculptor's three strengths -- hills, mountains, high
   peaks -- painted as belts.

   The marks are one record on the World Brief, `mountain_guide: {strokes:
   [{points, width_km, strength}], own_ranges}`, saved with the brief like
   every other choice on the sheet (world-brief.js collect). Every candidate
   card's plates build them and the search ranks a card lower for each share
   of the marks its land leaves at sea (world/search.py); a card shows the
   marks over its map with that share (cardOverlay). The build installs them
   as the new world's Mountain guide record, where the Sculptor lists them.

   Optional and folded: the group sits closed in Shape of the land, and the
   sheet is a card-sized dialog with three ways out -- its ×, Done and
   Escape -- all of which keep the marks; Clear marks takes them off. Loads
   with the Create workspace, not at Library start. Pure helpers are
   exported for the node tests. */
(function attachAtlasCreateMountainSketch(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateMountainSketch = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function createMountainSketchModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* world/mountain_guide.py STRENGTHS, MAX_STROKES, MAX_POINTS. Create's
     belts are wider than the Sculptor's: a sheet of the whole planet asks
     for ranges, and a card's grid cell is ~170 km across. */
  const STRENGTHS = Object.freeze(['hills', 'mountains', 'high']);
  const STRENGTH_LABELS = Object.freeze({ hills: 'Hills', mountains: 'Mountains', high: 'High peaks' });
  const COLOURS = Object.freeze({ hills: '#c4aa70', mountains: '#965f36', high: '#f4f0e8' });
  const WIDTH_KM = Object.freeze({ min: 80, max: 1200, step: 20, default: 320 });
  const MAX_STROKES = 240;
  const MAX_POINTS = 600;
  const EARTH_RADIUS_KM = 6371;

  const clampWidth = value => {
    const width = Number(value);
    if (!Number.isFinite(width)) return WIDTH_KM.default;
    return Math.round(Math.max(WIDTH_KM.min, Math.min(WIDTH_KM.max, width)));
  };
  const strengthOf = value => (STRENGTHS.includes(value) ? value : 'mountains');
  const round3 = value => Math.round(Number(value) * 1000) / 1000;

  /* The brief's record, read back: strokes the server would accept, or none. */
  function strokesOf(guide) {
    return (Array.isArray(guide?.strokes) ? guide.strokes : [])
      .filter(stroke => Array.isArray(stroke?.points) && stroke.points.length);
  }

  /* The record the brief holds for these strokes: {} for none, so a brief
     with nothing marked is the brief it always was. */
  function record(strokes, ownRanges) {
    const kept = (strokes || []).slice(-MAX_STROKES).map(stroke => ({
      points: stroke.points.slice(0, MAX_POINTS).map(p => ({ lat: round3(p.lat), lon: round3(p.lon) })),
      width_km: clampWidth(stroke.width_km),
      strength: strengthOf(stroke.strength),
    }));
    return kept.length ? { strokes: kept, own_ranges: Boolean(ownRanges) } : {};
  }

  /* Great-circle distance in km. */
  function distanceKm(a, b) {
    const rad = Math.PI / 180;
    const dLat = (b.lat - a.lat) * rad;
    const dLon = (b.lon - a.lon) * rad;
    const h = Math.sin(dLat / 2) ** 2
      + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  /* A point joins a stroke once it is a quarter of the belt's width from
     the last one on the ground, so a long sweep stays small (the Sculptor's
     spacing, sculpt-mountain-guide.js). */
  function extend(points, next, widthKm) {
    const last = points[points.length - 1];
    if (last && distanceKm(last, next) < Math.max(clampWidth(widthKm) * 0.25, 5)) return false;
    if (points.length >= MAX_POINTS) return false;
    points.push({ lat: round3(next.lat), lon: round3(next.lon) });
    return true;
  }

  /* Sheet pixels for a point on an equirectangular sheet w × h, and back. */
  const toSheet = (p, w, h) => ({ x: (p.lon + 180) / 360 * w, y: (90 - p.lat) / 180 * h });
  const fromSheet = (x, y, w, h) => ({
    lat: Math.max(-89.9, Math.min(89.9, 90 - y / h * 180)),
    lon: Math.max(-180, Math.min(180, x / w * 360 - 180)),
  });

  /* Runs of a stroke that do not cross the seam, in sheet pixels. */
  function runs(stroke, w, h) {
    const points = stroke.points.map(p => toSheet(p, w, h));
    const out = [[points[0]]];
    for (let i = 1; i < points.length; i += 1) {
      if (Math.abs(points[i].x - points[i - 1].x) > w / 2) out.push([]);
      out[out.length - 1].push(points[i]);
    }
    return out;
  }

  /* A stroke's drawn width in sheet pixels: true to scale at the equator. */
  const sheetWidth = (stroke, w) => Math.max(2, clampWidth(stroke.width_km) / (2 * Math.PI * EARTH_RADIUS_KM / w));

  /* The marks as SVG over a card's map (viewBox 360 × 180, the card's own
     equirectangular frame: marks hold the frame, world/mountain_guide.py
     holds_frame), with how much of them its land covers. */
  function cardOverlay(guide, coverage) {
    const strokes = strokesOf(guide);
    if (!strokes.length || !coverage) return '';
    const paths = [];
    for (const stroke of strokes) {
      const width = sheetWidth(stroke, 360).toFixed(1);
      const colour = COLOURS[strengthOf(stroke.strength)];
      for (const run of runs(stroke, 360, 180)) {
        const d = run.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
          + (run.length === 1 ? ' l0.01 0' : '');
        paths.push(`<path d="${d}" stroke="${colour}" stroke-width="${width}"></path>`);
      }
    }
    const share = Math.round(Number(coverage.land_share || 0) * 100);
    const tip = t('{share}% of the mountains you marked lie on this world’s land; the rest is sea, where the plates raise none.', { share });
    return `<svg class="candidate-guide-marks" viewBox="0 0 360 180" preserveAspectRatio="none" aria-hidden="true">${paths.join('')}</svg>`
      + `<span class="candidate-guide-share" data-tip="${tip.replace(/"/g, '&quot;')}" data-guide-share="${share}">${
        t('{share}% on land', { share })}</span>`;
  }

  function summaryText(guide) {
    const count = strokesOf(guide).length;
    if (!count) return t('Optional · nothing marked');
    return count === 1 ? t('1 belt marked') : t('{count} belts marked', { count });
  }

  /* Coast of a land-shape picture (web/shapes/*.jpg, 240 × 120): the sea is
     the blue the previews paint it, the coast the land cells beside it. */
  function coastCells(pixels, w, h) {
    const sea = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i += 1) {
      const r = pixels[i * 4];
      const b = pixels[i * 4 + 2];
      sea[i] = b - r > 40 ? 1 : 0;
    }
    const land = [];
    const coast = [];
    for (let y = 0; y < h; y += 1) {
      for (let x = 0; x < w; x += 1) {
        const i = y * w + x;
        if (sea[i]) continue;
        land.push(i);
        const west = y * w + ((x + w - 1) % w);
        const east = y * w + ((x + 1) % w);
        if (sea[west] || sea[east] || (y > 0 && sea[i - w]) || (y < h - 1 && sea[i + w])) coast.push(i);
      }
    }
    return { land, coast };
  }

  function create(doc, win) {
    const node = id => doc.getElementById(id);
    const bridge = () => win.AtlasEditorBridge || {};
    const brief = () => bridge().state?.activeBrief || null;
    let strength = 'mountains';
    let width = WIDTH_KM.default;
    let draft = null;
    let pointer = null;
    let shapeKey = '';
    let shape = null;
    let initialized = false;

    const guide = () => brief()?.mountain_guide || {};

    /* Write the marks onto the brief and let the sheet save and re-read it. */
    function commit(strokes, ownRanges) {
      const target = brief();
      if (!target) return;
      target.mountain_guide = record(strokes, ownRanges);
      bridge().collectBrief?.();
      render();
    }

    function archetype() {
      return String(brief()?.topology?.archetype || '');
    }

    /* The chosen land shape's sample coast, read once per shape. Only the
       land shapes on the sheet's pills have a sample (web/shapes); a
       recipe's own archetype ("recipe-1") has none to ask for. */
    function loadShape() {
      const key = archetype();
      if (key === shapeKey) return;
      shape = null;
      const pills = node('preset-pills')?.querySelectorAll?.('.pill-btn[data-preset]') || [];
      if (!key || !Array.from(pills).some(pill => pill.dataset.preset === key)) {
        // Asked again on the next render, when the pills may be drawn.
        shapeKey = '';
        return;
      }
      shapeKey = key;
      const image = new win.Image();
      image.onload = () => {
        if (shapeKey !== key) return;
        const canvas = doc.createElement('canvas');
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext('2d');
        context.drawImage(image, 0, 0);
        const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
        shape = { w: canvas.width, h: canvas.height, ...coastCells(data, canvas.width, canvas.height) };
        draw(node('mountain-sketch-canvas'));
        draw(node('mountain-sketch-mini'));
      };
      image.src = `shapes/${key}.jpg`;
    }

    function cssColour(name, fallback) {
      const value = win.getComputedStyle?.(doc.documentElement)?.getPropertyValue?.(name)?.trim();
      return value || fallback;
    }

    function draw(canvas) {
      if (!canvas?.getContext) return;
      const context = canvas.getContext('2d');
      const w = canvas.width;
      const h = canvas.height;
      context.clearRect(0, 0, w, h);
      context.fillStyle = cssColour('--well', '#1d2a33');
      context.fillRect(0, 0, w, h);
      // Graticule every 30 degrees, the equator a little stronger.
      context.strokeStyle = cssColour('--rule', 'rgba(255,255,255,.12)');
      context.lineWidth = Math.max(1, w / 1440);
      const line = (x0, y0, x1, y1) => {
        context.beginPath();
        context.moveTo(x0, y0);
        context.lineTo(x1, y1);
        context.stroke();
      };
      for (let lon = -150; lon < 180; lon += 30) {
        const x = (lon + 180) / 360 * w;
        line(x, 0, x, h);
      }
      for (let lat = -60; lat <= 60; lat += 30) {
        const y = (90 - lat) / 180 * h;
        context.globalAlpha = lat === 0 ? 1 : 0.6;
        line(0, y, w, y);
      }
      context.globalAlpha = 1;
      if (shape) {
        // The land shape's sample: a faint fill and its coast, a guide only.
        const sx = w / shape.w;
        const sy = h / shape.h;
        context.fillStyle = cssColour('--ink-3', '#8a96a0');
        context.globalAlpha = 0.1;
        for (const i of shape.land) context.fillRect((i % shape.w) * sx, Math.floor(i / shape.w) * sy, sx + 0.5, sy + 0.5);
        context.globalAlpha = 0.45;
        for (const i of shape.coast) context.fillRect((i % shape.w) * sx, Math.floor(i / shape.w) * sy, sx + 0.5, sy + 0.5);
        context.globalAlpha = 1;
      }
      const strokes = draft ? [...strokesOf(guide()), draft] : strokesOf(guide());
      context.lineCap = 'round';
      context.lineJoin = 'round';
      for (const stroke of strokes) {
        context.strokeStyle = COLOURS[strengthOf(stroke.strength)];
        context.lineWidth = sheetWidth(stroke, w);
        context.globalAlpha = stroke === draft ? 0.6 : 0.85;
        for (const run of runs(stroke, w, h)) {
          context.beginPath();
          run.forEach((p, i) => (i ? context.lineTo(p.x, p.y) : context.moveTo(p.x, p.y)));
          if (run.length === 1) context.lineTo(run[0].x + 0.01, run[0].y);
          context.stroke();
        }
      }
      context.globalAlpha = 1;
    }

    function render() {
      const strokes = strokesOf(guide());
      const summary = node('brief-mountain-guide-summary');
      if (summary) summary.textContent = summaryText(guide());
      const status = node('mountain-sketch-status');
      if (status) status.textContent = strokes.length ? summaryText(guide()) : t('Nothing marked yet');
      const count = node('mountain-sketch-count');
      if (count) count.textContent = strokes.length ? summaryText(guide()) : t('Nothing marked yet');
      const edit = node('btn-mountain-sketch-edit');
      if (edit) edit.textContent = strokes.length ? t('Edit the marks') : t('Paint mountains');
      node('btn-mountain-sketch-clear')?.toggleAttribute('hidden', !strokes.length);
      for (const id of ['btn-mountain-sketch-undo', 'btn-mountain-sketch-wipe']) {
        const button = node(id);
        if (button) button.disabled = !strokes.length;
      }
      const own = node('mountain-sketch-own');
      if (own) own.checked = Boolean(guide().own_ranges);
      doc.querySelectorAll('[data-mountain-sketch-strength]').forEach(button =>
        button.setAttribute('aria-pressed', String(button.dataset.mountainSketchStrength === strength)));
      const widthInput = node('mountain-sketch-width');
      if (widthInput && Number(widthInput.value) !== width) widthInput.value = String(width);
      const widthValue = node('mountain-sketch-width-value');
      if (widthValue) widthValue.textContent = t('{width} km', { width });
      loadShape();
      draw(node('mountain-sketch-canvas'));
      draw(node('mountain-sketch-mini'));
    }

    function isOpen() {
      return !node('mountain-sketch-modal')?.classList.contains('hidden');
    }

    function open() {
      const modal = node('mountain-sketch-modal');
      if (!modal) return;
      modal.classList.remove('hidden');
      modal.setAttribute('aria-hidden', 'false');
      render();
      modal.querySelector(`[data-mountain-sketch-strength="${strength}"]`)?.focus();
    }

    function close() {
      draft = null;
      pointer = null;
      const modal = node('mountain-sketch-modal');
      modal?.classList.add('hidden');
      modal?.setAttribute('aria-hidden', 'true');
      render();
    }

    function sheetPoint(canvas, event) {
      const box = canvas.getBoundingClientRect();
      return fromSheet((event.clientX - box.left) / box.width * canvas.width,
        (event.clientY - box.top) / box.height * canvas.height, canvas.width, canvas.height);
    }

    function onDown(event) {
      if (event.button !== undefined && event.button !== 0) return;
      const canvas = event.currentTarget;
      canvas.setPointerCapture?.(event.pointerId);
      pointer = event.pointerId;
      draft = { points: [], width_km: width, strength };
      extend(draft.points, sheetPoint(canvas, event), width);
      draw(canvas);
      event.preventDefault();
    }

    function onMove(event) {
      if (!draft || event.pointerId !== pointer) return;
      if (extend(draft.points, sheetPoint(event.currentTarget, event), width)) draw(event.currentTarget);
    }

    function onUp(event) {
      if (!draft || event.pointerId !== pointer) return;
      const canvas = event.currentTarget;
      const point = sheetPoint(canvas, event);
      const last = draft.points[draft.points.length - 1];
      if (last && (last.lat !== round3(point.lat) || last.lon !== round3(point.lon))
          && draft.points.length < MAX_POINTS) {
        draft.points.push({ lat: round3(point.lat), lon: round3(point.lon) });
      }
      const stroke = draft;
      draft = null;
      pointer = null;
      commit([...strokesOf(guide()), stroke], guide().own_ranges);
    }

    function onCancel() {
      draft = null;
      pointer = null;
      render();
    }

    function onClick(event) {
      const target = event.target.closest?.('button');
      if (!target) return;
      if (target.dataset.mountainSketchStrength) {
        strength = strengthOf(target.dataset.mountainSketchStrength);
        render();
        return;
      }
      switch (target.id) {
        case 'btn-mountain-sketch-edit':
        case 'btn-mountain-sketch-mini':
          open();
          break;
        case 'btn-mountain-sketch-close':
        case 'btn-mountain-sketch-done':
          close();
          break;
        case 'btn-mountain-sketch-undo':
          commit(strokesOf(guide()).slice(0, -1), guide().own_ranges);
          break;
        case 'btn-mountain-sketch-wipe':
        case 'btn-mountain-sketch-clear':
          commit([], false);
          break;
        default:
      }
    }

    function init() {
      if (initialized || !node('brief-group-mountain-guide')) return;
      initialized = true;
      for (const id of ['brief-group-mountain-guide', 'mountain-sketch-modal']) {
        node(id)?.addEventListener('click', onClick);
      }
      const canvas = node('mountain-sketch-canvas');
      canvas?.addEventListener('pointerdown', onDown);
      canvas?.addEventListener('pointermove', onMove);
      canvas?.addEventListener('pointerup', onUp);
      canvas?.addEventListener('pointercancel', onCancel);
      node('mountain-sketch-width')?.addEventListener('input', event => {
        width = clampWidth(event.target.value);
        render();
      });
      node('mountain-sketch-own')?.addEventListener('change', event => {
        if (strokesOf(guide()).length) commit(strokesOf(guide()), event.target.checked);
      });
      // A brief loaded, switched or reset elsewhere (a recipe, a new sheet)
      // is shown as it now stands.
      win.addEventListener?.('atlas:interface-language-changed', render);
      doc.querySelectorAll('#preset-pills, #brief-section-land').forEach(host =>
        host.addEventListener('click', () => win.setTimeout(render, 0)));
      node('brief-group-mountain-guide')?.addEventListener('toggle', render);
      render();
    }

    return Object.freeze({ init, open, close, render, isOpen,
      state: () => ({ strength, width, strokes: strokesOf(guide()).length }) });
  }

  const api = {
    STRENGTHS, STRENGTH_LABELS, COLOURS, WIDTH_KM, MAX_STROKES, MAX_POINTS,
    record, strokesOf, extend, distanceKm, toSheet, fromSheet, cardOverlay, summaryText, coastCells, create,
  };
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
