/* A reference-image read is a preview until the author applies it. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCoastlineDetection = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function create(context) {
    const doc = context.document;
    const node = name => doc.getElementById(`coast-detect-${name}`);
    let source = null, result = null, overlay = null, mask = null;
    let samples = [], marking = null, revision = 0, pending = false;
    let abort = null;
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
      node('panel')?.setAttribute('aria-busy', String(pending));
      node('panel')?.classList.toggle('is-marking', Boolean(marking));
    }

    function invalidate() {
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
        say(`${data.land_regions} land regions · ${data.lakes} enclosed waters · `
          + `${Math.round(data.land_share * 100)}% land. `
          + (data.warnings || []).join(' '));
        return true;
      } catch (error) {
        if (request === revision) say(error.message || 'Could not read the reference image.');
        return false;
      } finally {
        if (request === revision) { pending = false; abort = null; sync(); redraw(); }
      }
    }

    function sample(x, y) {
      if (!marking || !source || pending || context.isHd?.()) return false;
      const { width, height } = context.getSize();
      if (x < 0 || y < 0 || x >= width || y >= height) return true;
      if (samples.length >= 64) { say('Clear samples before adding more than 64.'); return true; }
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
        description: 'The land and water samples you clicked go; the preview keeps the last detection until you detect again.',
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
    for (const control of ['mode', 'sensitivity', 'gaps', 'minimum', 'invert', 'cleanup']) {
      listen(control, 'change', () => { invalidate(); say('Settings changed. Detect again to update the preview.'); });
    }
    sync();
    return { setReference, detect, sample, draw, apply, invalidate,
      stopMarking() { marking = null; sync(); },
      dispose() { invalidate(); listeners.splice(0).forEach(remove => remove()); },
      get state() { return { result, pending, samples: samples.slice(), marking }; },
    };
  }
  return { create };
}));
