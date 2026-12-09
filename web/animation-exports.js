/* Saved animation jobs share bounded options, cancellation and download recovery. */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasAnimationExports = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const STORAGE = 'cartovox.animationJobs';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const CONTROL_TIPS = {
    kind: 'Choose which saved sequence to turn into an animation.',
    format: 'Choose the file type for the animation download.',
    width: 'Set the width of the exported frames in pixels.',
    frames: 'Choose how many frames to sample from the saved sequence.',
    fps: 'Set how many frames play each second in the exported animation.',
    view: 'Choose the map view used to draw the exported frames.',
    captions: 'Include captions in the rendered animation.',
    start: 'Render the saved frames with these settings for download.',
    stop: 'Cancel the animation export in progress.',
    download: 'Save the finished animation to this device.',
    info: 'Download the settings and frame information for this animation.',
  };
  function create(context) {
    const {document: doc, fetch: request, id, source} = context;
    const win = context.window || doc.defaultView || globalThis;
    const storage = context.storage || win.sessionStorage;
    const setTimer = context.setTimeout || win.setTimeout?.bind(win);
    const clearTimer = context.clearTimeout || win.clearTimeout?.bind(win);
    let root, initialized = false, active = null, timer = null, revision = 0;
    const listeners = [];
    const node = name => root?.querySelector?.(`[data-animation-${name}]`);
    const owner = () => JSON.stringify(source());
    function listen(target, type, handler) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler); listeners.push([target, type, handler]);
    }
    function records() { try { return JSON.parse(storage?.getItem(STORAGE) || '{}'); } catch (_) { return {}; } }
    function remember(job) {
      try { const rows = records(); rows[id] = job; storage?.setItem(STORAGE, JSON.stringify(rows)); } catch (_) { /* The current download still works. */ }
    }
    function status(text) { const host = node('status'); if (host) host.textContent = text ? t(text) : text; }
    function busy(value) {
      if (node('start')) node('start').disabled = value;
      if (node('stop')) node('stop').hidden = !value;
      for (const name of ['kind', 'format', 'width', 'frames', 'fps', 'view', 'captions']) if (node(name)) node(name).disabled = value;
    }
    function cancelTimer() { if (timer !== null) clearTimer?.(timer); timer = null; }
    function download(url, info) {
      if (!/^\/api\/animations\/download\?id=animation_[a-f0-9]{32}&file=animation\.(gif|webp|mp4|webm)$/.test(url || '')) {
        throw new Error(t('The export returned no verified animation download.'));
      }
      node('download').href = url; node('download').hidden = false;
      if (node('info')) { node('info').href = info; node('info').hidden = false; }
    }
    async function poll(token, job) {
      cancelTimer();
      try {
        const response = await request(`/api/generate/status?world_id=${encodeURIComponent(job.worldId)}`);
        const result = await response.json();
        if (!initialized || token !== revision) return;
        if (owner() !== job.owner) {
          active = null; busy(false); status('Source changed. Open Export animation to review this source.'); return;
        }
        if (!response.ok) throw new Error(result.error || t('Export progress is unavailable. Retry from this view.'));
        if (result.status === 'completed') {
          download(result.outputs?.animation, result.outputs?.animation_info);
          remember({...job, outputs: result.outputs});
          status(result.outputs.codec === 'mp4v'
            ? t('Ready · {frames} frames · MPEG-4 video; use GIF for wider player support', { frames: result.outputs.frames })
            : t('Ready · {frames} frames', { frames: result.outputs.frames }));
          busy(false); active = null; return;
        }
        if (result.status === 'idle' && job.outputs) {
          const info = await request(`/api/animations/download?id=${encodeURIComponent(job.worldId)}&file=animation.json`);
          if (!info.ok) throw new Error(t('The saved export is unavailable. Start a fresh export.'));
          if (!initialized || token !== revision || owner() !== job.owner) return;
          download(job.outputs.animation, job.outputs.animation_info);
          status('Saved animation recovered.'); busy(false); active = null; return;
        }
        if (result.status === 'idle') throw new Error(t('This export is no longer in the running server. Start a fresh export.'));
        const step = result.current_step ? (globalThis.AtlasInterfaceLanguage?.say?.(result.i18n?.current_step, result.current_step) ?? result.current_step) : '';
        if (['failed', 'cancelled'].includes(result.status)) throw new Error(result.error || step || t('Export stopped. Previous exports are kept.'));
        status(result.status === 'queued' ? 'Queued; starts when other work finishes.' : step || 'Exporting…');
        if (node('stop')) node('stop').disabled = result.cancellable === false;
        timer = setTimer?.(() => poll(token, job), 700);
      } catch (error) {
        if (!initialized || token !== revision || owner() !== job.owner) return;
        status(error.message); busy(false); active = null;
      }
    }
    async function start() {
      if (active) return;
      const captured = source(), capturedOwner = JSON.stringify(captured), token = ++revision;
      busy(true); status('Preparing saved frames…');
      node('download').hidden = true; if (node('info')) node('info').hidden = true;
      try {
        const response = await request('/api/animations', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...captured, format: node('format').value, width: Number(node('width').value),
            frames: Number(node('frames').value), fps: Number(node('fps').value)})});
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('Animation export could not start.'));
        const job = {worldId: result.world_id, owner: capturedOwner}; remember(job);
        if (!initialized || token !== revision || owner() !== capturedOwner) { busy(false); return; }
        active = job; await poll(token, job);
      } catch (error) { if (initialized && token === revision) { status(error.message); busy(false); } }
    }
    async function stop() {
      if (!active) return;
      try {
        const response = await request('/api/generate/cancel', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({world_id: active.worldId})});
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('The export could not be stopped.'));
        status('Stop requested; checking the next safe boundary.');
      } catch (error) { status(error.message); }
    }
    function restore() {
      if (!root?.open) return;
      const job = records()[id];
      if (!job || job.owner !== owner()) {
        revision += 1; cancelTimer(); active = null; busy(false);
        node('download').hidden = true; if (node('info')) node('info').hidden = true;
        status('Choose settings, then export the saved frames.'); return;
      }
      active = job; busy(true); poll(++revision, job);
    }
    function init() {
      if (initialized) return controller;
      root = doc.getElementById?.(id); if (!root) return controller;
      initialized = true;
      for (const [name, tip] of Object.entries(CONTROL_TIPS)) {
        const control = node(name);
        if (control && !control.title && !control.dataset?.tip) control.setAttribute?.('data-tip', tip);
      }
      listen(node('start'), 'click', start); listen(node('stop'), 'click', stop); listen(root, 'toggle', restore);
      restore(); return controller;
    }
    function dispose() {
      initialized = false; revision += 1; cancelTimer(); active = null;
      for (const [target, type, handler] of listeners.splice(0)) target.removeEventListener(type, handler);
    }
    const controller = Object.freeze({init, dispose, start, stop, restore});
    return controller;
  }
  return {create};
}));
