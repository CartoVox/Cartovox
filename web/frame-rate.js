/* Settings › Performance › Frame rate: a small meter in the top corner that
   counts the frames the app draws each second and the slowest of them, to
   check how smoothly a map pans and zooms on this computer. F8 turns it on
   or off anywhere. It only runs while it is shown, and changes no world.
   (An idea from a tester's fork, written for this app, 11 Dec 2026.) */
(function attachFrameRate(root) {
  'use strict';
  const FIELD = 'frameRate';
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  let meter = null;
  let frame = 0;

  function settings() { return root.atlasAppSettings || null; }
  function wanted() { return Boolean(settings()?.get?.()?.workspace?.[FIELD]); }

  // The meter sits at the top right of the content area, just below the
  // header rows, so it never covers the world chip or the search box. The
  // rows change height with the window and the layout preferences, and can
  // be hidden, so their bottom edge is read from the page itself.
  const HEADERS = '.app-header, .context-nav-row';
  function place() {
    const doc = root.document;
    if (!meter || !doc) return;
    let bottom = 0;
    for (const row of doc.querySelectorAll(HEADERS)) {
      const rect = row.getBoundingClientRect();
      // The app header is a rail down the left side in the sheet layout; only
      // a bar across the top pushes the meter down.
      if (rect.width > rect.height && rect.height > 0 && rect.top < 160) bottom = Math.max(bottom, rect.bottom);
    }
    meter.style.top = `${Math.round(bottom) + 8}px`;
  }

  function show() {
    const doc = root.document;
    if (!doc?.body || meter) return;
    meter = doc.createElement('output');
    meter.id = 'frame-rate-meter';
    meter.className = 'frame-rate-meter';
    meter.setAttribute('aria-hidden', 'true');
    meter.textContent = t('{fps} fps', { fps: '…' });
    doc.body.append(meter);
    place();
    let since = root.performance.now();
    let last = since;
    let frames = 0;
    let slowest = 0;
    const tick = now => {
      if (!meter) return;
      frames += 1;
      slowest = Math.max(slowest, now - last);
      last = now;
      if (now - since >= 1000) {
        const fps = Math.round(frames * 1000 / (now - since));
        meter.textContent = t('{fps} fps · slowest {ms} ms', { fps, ms: Math.round(slowest) });
        meter.classList.toggle('is-slow', slowest > 50);
        since = now; frames = 0; slowest = 0;
        place();
      }
      frame = root.requestAnimationFrame(tick);
    };
    frame = root.requestAnimationFrame(tick);
  }

  function hide() {
    if (frame) root.cancelAnimationFrame(frame);
    frame = 0;
    meter?.remove();
    meter = null;
  }

  function sync() { if (wanted()) show(); else hide(); }

  function toggle() {
    const store = settings();
    if (!store?.set) return;
    store.set({ workspace: { [FIELD]: !wanted() } });
  }

  function start() {
    root.addEventListener('atlas:preferences-changed', sync);
    root.addEventListener('resize', place);
    root.addEventListener('keydown', event => {
      if (event.key !== 'F8' || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      toggle();
    });
    // The settings store is installed by a later deferred script, so the
    // saved choice is read again once the page has finished loading.
    sync();
    root.document?.addEventListener('DOMContentLoaded', sync, { once: true });
    root.addEventListener('load', sync, { once: true });
  }

  root.AtlasFrameRate = Object.freeze({ sync, toggle, isShown: () => Boolean(meter) });
  start();
}(typeof globalThis !== 'undefined' ? globalThis : this));
