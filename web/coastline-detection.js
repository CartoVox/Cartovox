/* A reference-image read is a preview until the author applies it. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCoastlineDetection = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function paintOverride(edits, locks, width, height, x, y, radius, value) {
    const r = Math.max(1, radius);
    for (let py = Math.max(0, Math.floor(y - r)); py <= Math.min(height - 1, Math.ceil(y + r)); py++) {
      for (let px = Math.max(0, Math.floor(x - r)); px <= Math.min(width - 1, Math.ceil(x + r)); px++) {
        const i = py * width + px;
        if (!locks[i] && (px - x) ** 2 + (py - y) ** 2 <= r * r) edits[i] = value;
      }
    }
  }

  function composeMask(base, edits) {
    return base.map((value, i) => edits[i] < 0 ? value : edits[i]);
  }

  function protectRegion(base, edits, locks, width, height, x, y) {
    const start = Math.floor(y) * width + Math.floor(x);
    if (x < 0 || y < 0 || x >= width || y >= height) return;
    const target = base[start], visited = new Uint8Array(base.length);
    const queue = new Uint32Array(base.length);
    let head = 0, tail = 1;
    queue[0] = start; visited[start] = 1;
    while (head < tail) {
      const i = queue[head++], px = i % width, py = Math.floor(i / width);
      edits[i] = base[i]; locks[i] = 1;
      for (const next of [px > 0 ? i - 1 : -1, px + 1 < width ? i + 1 : -1,
        py > 0 ? i - width : -1, py + 1 < height ? i + width : -1]) {
        if (next >= 0 && !visited[next]) {
          visited[next] = 1;
          // Keep a one-cell water/land rim too: the protected coast stays put.
          edits[next] = base[next]; locks[next] = 1;
          if (base[next] === target) queue[tail++] = next;
        }
      }
    }
  }

  function create(context) {
    const doc = context.document;
    const node = name => doc.getElementById(`${context.prefix || 'coast-detect'}-${name}`);
    let source = null, result = null, overlay = null, mask = null;
    let samples = [], marking = null, revision = 0, pending = false;
    let abort = null;
    let base = null, edits = null, locks = null, composed = null, drag = null;
    let editSize = '', history = [], hasEdits = false;
    let maskCanvas = null, previewCanvas = null, landCount = 0;
    const canvas = () => context.createCanvas?.() || doc.createElement?.('canvas');
    const listeners = [];
    const say = text => { if (node('status')) node('status').textContent = text; };
    const redraw = () => context.redraw?.();

    /* Ask before throwing work away; without a dialog, just do it. */
    function confirmThen(options, action) {
      const ask = context.requestConfirmation
        || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
      if (typeof ask !== 'function') { action(); return; }
      Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });
    }

    function sync() {
      if (node('run')) node('run').disabled = !source || pending || context.isHd?.();
      if (node('apply')) node('apply').disabled = !result || pending || context.isHd?.();
      if (node('clear-samples')) node('clear-samples').disabled = !samples.length;
      for (const kind of ['land', 'water']) {
        node(`mark-${kind}`)?.setAttribute('aria-pressed', String(marking === kind));
        if (node(`mark-${kind}`)) node(`mark-${kind}`).disabled = !source || pending;
      }
      for (const kind of ['paint-land', 'paint-water', 'protect']) {
        const button = node(kind);
        if (button) { button.disabled = !result || pending; button.setAttribute('aria-pressed', String(marking === kind)); }
      }
      if (node('undo-edit')) node('undo-edit').disabled = !history.length || pending;
      if (node('reset-edit')) node('reset-edit').disabled = !hasEdits || pending;
      node('panel')?.setAttribute('aria-busy', String(pending));
      node('panel')?.classList.toggle('is-marking', Boolean(marking));
      node('panel')?.classList.toggle('is-painting', Boolean(marking?.startsWith('paint-') || marking === 'protect'));
    }

    function invalidate() {
      drag = null;
      revision += 1;
      abort?.abort();
      abort = null;
      result = overlay = mask = null;
      pending = false;
      sync();
      redraw();
    }

    function setReference(dataUrl) {
      invalidate();
      source = dataUrl || null;
      base = edits = locks = composed = null; history = []; editSize = ''; drag = null;
      maskCanvas = previewCanvas = null; hasEdits = false;
      samples = [];
      marking = null;
      if (node('panel')) node('panel').hidden = !source;
      say(source ? 'Ready to find the coastline.' : 'Choose a reference image.');
      sync();
      if (source) detect();
    }

    function loadImage(dataUrl) {
      return new Promise((resolve, reject) => {
        const image = new context.Image();
        image.onload = () => resolve(image);
        image.onerror = () => reject(new Error('The coastline preview could not be decoded.'));
        image.src = dataUrl;
      });
    }

    async function detect() {
      if (!source || pending || context.isHd?.()) return false;
      invalidate();
      const request = revision;
      pending = true;
      marking = null;
      if (node('panel')) node('panel').hidden = false;
      say('Finding land boundaries and islands…');
      sync();
      const dimensions = context.getSize();
      try {
        abort = context.AbortController ? new context.AbortController() : null;
        const response = await context.fetch('/api/world-canvas/detect-outline', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          ...(abort ? { signal: abort.signal } : {}),
          body: JSON.stringify({ data_url: source, options: {
            ...dimensions, samples,
            mode: node('mode')?.value || 'auto',
            sensitivity: Number(node('sensitivity')?.value ?? 35),
            close_gaps: Number(node('gaps')?.value ?? 1),
            min_area: Number(node('minimum')?.value || 4),
            invert: Boolean(node('invert')?.checked),
            cleanup: node('cleanup')?.checked !== false,
          } }),
        });
        const data = await response.json();
        if (!response.ok || data.error) throw new Error(data.error || 'Could not detect this coastline.');
        const [preview, landMask] = await Promise.all([
          loadImage(data.overlay_data_url), loadImage(data.mask_data_url),
        ]);
        if (request !== revision) return false;
        const current = context.getSize();
        if (current.width !== data.width || current.height !== data.height) {
          throw new Error('Canvas size changed. Detect again at the new size.');
        }
        result = data;
        overlay = preview;
        mask = landMask;
        const scratch = canvas();
        if (scratch?.getContext) {
          scratch.width = data.width; scratch.height = data.height;
          const ctx = scratch.getContext('2d');
          ctx.drawImage(landMask, 0, 0);
          const pixels = ctx.getImageData(0, 0, data.width, data.height).data;
          base = new Uint8Array(data.width * data.height);
          for (let i = 0; i < base.length; i++) base[i] = pixels[i * 4] >= 128 ? 255 : 0;
          const key = `${data.width}x${data.height}`;
          if (key !== editSize) {
            edits = new Int16Array(base.length).fill(-1); locks = new Uint8Array(base.length);
            history = []; editSize = key; hasEdits = false;
          }
          refreshMask();
        }
        say(`${data.land_regions} land regions · ${data.lakes} enclosed waters · `
          + `${Math.round(data.land_share * 100)}% land. `
          + (data.warnings || []).join(' '));
        if (hasEdits) sayEdit();
        return true;
      } catch (error) {
        if (request === revision) say(error.message || 'Could not read the reference image.');
        return false;
      } finally {
        if (request === revision) { pending = false; abort = null; sync(); redraw(); }
      }
    }

    function rememberEdit() {
      history.push({ edits: edits.slice(), locks: locks.slice(), hasEdits });
      if (history.length > 8) history.shift();
    }

    function refreshMask(area = null) {
      if (!base || !edits || !result) return;
      const width = result.width, height = result.height;
      if (!maskCanvas || maskCanvas.width !== width || maskCanvas.height !== height) {
        maskCanvas = canvas(); previewCanvas = canvas();
        if (!maskCanvas || !previewCanvas) return;
        for (const c of [maskCanvas, previewCanvas]) { c.width = width; c.height = height; }
      }
      if (!area || !composed || composed.length !== base.length) {
        composed = composeMask(base, edits); landCount = composed.reduce((sum, v) => sum + (v ? 1 : 0), 0);
        area = { x0: 0, y0: 0, x1: width - 1, y1: height - 1 };
      } else {
        for (let y = area.y0; y <= area.y1; y++) for (let x = area.x0; x <= area.x1; x++) {
          const i = y * width + x, value = edits[i] < 0 ? base[i] : edits[i];
          landCount += (value ? 1 : 0) - (composed[i] ? 1 : 0); composed[i] = value;
        }
      }
      const aw = area.x1 - area.x0 + 1, ah = area.y1 - area.y0 + 1;
      if (aw <= 0 || ah <= 0) return;
      const lc = maskCanvas.getContext('2d'), pc = previewCanvas.getContext('2d');
      const lp = lc.createImageData(aw, ah), pp = pc.createImageData(aw, ah);
      for (let y = area.y0; y <= area.y1; y++) for (let x = area.x0; x <= area.x1; x++) {
        const i = y * width + x, value = composed[i], offset = ((y - area.y0) * aw + x - area.x0) * 4;
        lp.data[offset] = lp.data[offset + 1] = lp.data[offset + 2] = value;
        lp.data[offset + 3] = 255;
        const edge = x > 0 && value !== composed[i - 1] || y > 0 && value !== composed[i - width];
        pp.data[offset] = locks[i] ? 255 : 74;
        pp.data[offset + 1] = locks[i] ? 200 : 222;
        pp.data[offset + 2] = locks[i] ? 70 : 128;
        pp.data[offset + 3] = edge ? 240 : locks[i] ? 90 : value ? 55 : 0;
      }
      lc.putImageData(lp, area.x0, area.y0); pc.putImageData(pp, area.x0, area.y0);
      result.land_share = landCount / composed.length;
      mask = maskCanvas; overlay = previewCanvas;
      sync(); redraw();
    }

    function sayEdit() {
      say(`${Math.round(result.land_share * 100)}% land. Corrections stay through detection changes; gold areas are protected. Undo correction restores the previous edit.`);
    }

    function move(x, y) {
      if (!drag || !result) return false;
      const radius = Number(node('brush-size')?.value || 12);
      x = Math.min(result.width + radius, Math.max(-radius, x));
      y = Math.min(result.height + radius, Math.max(-radius, y));
      const area = { x0: Math.max(0, Math.floor(Math.min(drag.x, x) - radius - 1)),
        y0: Math.max(0, Math.floor(Math.min(drag.y, y) - radius - 1)),
        x1: Math.min(result.width - 1, Math.ceil(Math.max(drag.x, x) + radius + 1)),
        y1: Math.min(result.height - 1, Math.ceil(Math.max(drag.y, y) + radius + 1)) };
      const steps = Math.max(1, Math.ceil(Math.hypot(x - drag.x, y - drag.y) / Math.max(1, radius / 2)));
      for (let n = 1; n <= steps; n++) paintOverride(edits, locks, result.width, result.height,
        drag.x + (x - drag.x) * n / steps, drag.y + (y - drag.y) * n / steps, radius,
        marking === 'paint-land' ? 255 : 0);
      drag = { x, y }; refreshMask(area); sayEdit(); return true;
    }

    function sample(x, y) {
      if (!marking || !source || pending || context.isHd?.()) return false;
      const { width, height } = context.getSize();
      if (x < 0 || y < 0 || x >= width || y >= height) return true;
      if (samples.length >= 64) { say('Clear samples before adding more than 64.'); return true; }
      if (marking.startsWith('paint-') || marking === 'protect') {
        if (!result || !composed) return true;
        rememberEdit(); hasEdits = true;
        if (marking === 'protect') {
          protectRegion(composed, edits, locks, width, height, x, y);
          refreshMask(); sayEdit();
        } else { drag = { x, y }; move(x, y); }
        return true;
      }
      const kind = marking;
      samples.push({ x: x / width, y: y / height, kind });
      invalidate();
      say(`Marked ${kind}. Select Detect coastline to update the preview.`);
      sync(); redraw();
      return true;
    }

    function draw(ctx, x, y, width, height) {
      if (context.isHd?.()) return;
      const dimensions = context.getSize();
      if (overlay && result?.width === dimensions.width && result?.height === dimensions.height) {
        ctx.drawImage(overlay, x, y, width, height);
      }
      samples.forEach(point => {
        ctx.save();
        ctx.beginPath();
        ctx.arc(x + point.x * width, y + point.y * height, 5, 0, Math.PI * 2);
        ctx.fillStyle = point.kind === 'land' ? '#4ade80' : '#38bdf8';
        ctx.fill(); ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2; ctx.stroke();
        ctx.restore();
      });
    }

    function apply() {
      if (!result || !mask || pending || context.isHd?.()) return false;
      const dimensions = context.getSize();
      if (result.width !== dimensions.width || result.height !== dimensions.height) {
        invalidate(); say('Canvas size changed. Detect again at the new size.'); return false;
      }
      const applied = context.applyMask(mask, result);
      if (applied) {
        invalidate(); samples = []; marking = null; sync();
        say('Coastline applied. Existing land elevations are kept; Undo restores the previous canvas.');
      }
      return applied;
    }

    function listen(name, event, handler) {
      const element = node(name);
      if (!element) return;
      element.addEventListener(event, handler);
      listeners.push(() => element.removeEventListener(event, handler));
    }
    listen('run', 'click', detect);
    listen('apply', 'click', apply);
    listen('close', 'click', () => {
      invalidate(); marking = null; samples = [];
      if (node('panel')) node('panel').hidden = true;
      sync();
    });
    listen('clear-samples', 'click', () => {
      if (!samples.length) return;
      confirmThen({
        eyebrow: 'Detect coastline',
        title: `Clear ${samples.length} mark${samples.length === 1 ? '' : 's'}?`,
        description: 'The land and water samples are cleared. Detect again to update the preview; painted corrections and protection remain.',
        confirmLabel: 'Clear marks',
      }, () => { samples = []; invalidate(); say('Samples cleared. Detect again to update the preview.'); });
    });
    for (const kind of ['land', 'water']) {
      listen(`mark-${kind}`, 'click', () => {
        marking = marking === kind ? null : kind;
        say(marking ? `Click ${kind} on the reference image, then detect again. Hold Space to pan.` : 'Sample tool off.');
        sync();
      });
    }
    for (const kind of ['paint-land', 'paint-water', 'protect']) listen(kind, 'click', () => {
      marking = marking === kind ? null : kind; drag = null; sync();
      say(kind === 'protect' ? 'Click a finished land or water region to protect it and its coast. Gold areas survive detection changes.'
        : 'Drag to correct the preview. Protected areas stay unchanged. Hold Space to pan.');
    });
    listen('undo-edit', 'click', () => {
      const previous = history.pop(); if (!previous) return;
      edits = previous.edits; locks = previous.locks; hasEdits = previous.hasEdits; refreshMask(); if (result) sayEdit(); sync();
    });
    listen('reset-edit', 'click', () => {
      rememberEdit(); edits.fill(-1); locks.fill(0); hasEdits = false; refreshMask(); say('Corrections and protection cleared. Undo correction restores them.');
    });
    for (const control of ['mode', 'sensitivity', 'gaps', 'minimum', 'invert', 'cleanup']) {
      listen(control, 'change', () => { invalidate(); say('Settings changed. Detect again to update the preview.'); });
    }
    sync();
    return { setReference, detect, sample, move, endStroke() { drag = null; }, draw, apply, invalidate,
      stopMarking() { marking = null; drag = null; sync(); },
      dispose() { invalidate(); listeners.splice(0).forEach(remove => remove()); },
      get state() { return { result, pending, samples: samples.slice(), marking }; },
    };
  }
  return { create, paintOverride, composeMask, protectRegion };
}));
