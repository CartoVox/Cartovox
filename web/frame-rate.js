/* Settings › Performance › Frame rate: a small meter in the top corner that
   counts the frames the app draws each second and how long the main thread
   worked on each, to check how smoothly a map pans and zooms on this
   computer and how much room is left. F8 turns it on or off anywhere. It
   only runs while it is shown, and changes no world.
   (An idea from a tester's fork, written for this app, 11 Dec 2026.)

   Why work and not only intervals (1.3.1): requestAnimationFrame never
   comes faster than the display refreshes, so "60 fps, slowest 17 ms" read
   the same whether a frame took 2 ms of work or 16. The work of a frame is
   measured from its start (the timestamp requestAnimationFrame is given,
   before the pointer and wheel events the frame handles and every
   animation callback) to the moment the browser is done drawing it: a
   message posted from requestAnimationFrame runs after that frame's style,
   layout and paint, in Chromium (WebView2, Qt WebEngine) and WebKit
   (WKWebView) alike. Long tasks between frames, which
   that misses, raise the worst figure where the browser reports them
   (PerformanceObserver 'longtask', Chromium); elsewhere they show as a slow
   frame interval. */
(function attachFrameRate(root) {
  'use strict';
  const FIELD = 'frameRate';
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A frame interval this long is a visible stall, whatever the display.
  const STALL_MS = 50;
  // The intervals the refresh rate is read from (their median).
  const KEPT_INTERVALS = 120;

  let meter = null;
  let frame = 0;
  let stopMeasuring = null;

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

  // Milliseconds with one decimal, two below a millisecond (a light frame's
  // work on a fast computer, 0.43 ms, read 0.4 like 0.36), in the interface
  // language's way. (Sub-millisecond figures: an idea from the same fork.)
  function ms(value) {
    const lang = root.document?.documentElement?.lang || undefined;
    const digits = value < 0.995 ? 2 : 1;
    try {
      return new Intl.NumberFormat(lang, { minimumFractionDigits: digits, maximumFractionDigits: digits })
        .format(value);
    } catch (_error) {
      return value.toFixed(digits);
    }
  }

  function median(values) {
    if (!values.length) return 0;
    const sorted = [...values].sort((a, b) => a - b);
    return sorted[Math.floor(sorted.length / 2)];
  }

  /* One second's figures, and whether they warn: a stalled frame, or more
     work a frame on average than the display gives it (the budget, one
     refresh, read from the median interval). Pure, for the tests. */
  function summarise({ frames, seconds, works, slowestInterval, longestTask = 0, intervals }) {
    const fps = Math.round(frames / Math.max(seconds, 0.001));
    const budget = median(intervals) || 1000 / 60;
    const measured = works.length > 0;
    const avg = measured ? works.reduce((sum, value) => sum + value, 0) / works.length : 0;
    const worst = Math.max(measured ? Math.max(...works) : 0, longestTask || 0);
    const slow = slowestInterval > STALL_MS || (measured && avg > budget);
    return { fps, avg, worst, budget, measured, slow };
  }

  function label(figures) {
    if (!figures.measured) return t('{fps} fps', { fps: figures.fps });
    return t('{fps} fps · work {avg} ms avg · {worst} ms worst', {
      fps: figures.fps, avg: ms(figures.avg), worst: ms(figures.worst) });
  }

  /* The probe that times each frame's work: a message channel for "the
     frame is drawn", and the long-task observer where there is one.
     Returns { begin(frameStart), takeLongest(), stop() }. */
  function workProbe(onWork) {
    const perf = root.performance;
    let longest = 0;
    let pending = null;
    let channel = null;
    try { channel = typeof root.MessageChannel === 'function' ? new root.MessageChannel() : null; } catch (_error) { channel = null; }
    const done = () => {
      if (pending === null) return;
      onWork(Math.max(0, perf.now() - pending));
      pending = null;
    };
    if (channel) channel.port1.onmessage = done;
    let observer = null;
    try {
      const types = root.PerformanceObserver?.supportedEntryTypes || [];
      if (types.includes('longtask')) {
        observer = new root.PerformanceObserver(list => {
          for (const entry of list.getEntries()) longest = Math.max(longest, entry.duration);
        });
        observer.observe({ type: 'longtask' });
      }
    } catch (_error) { observer = null; }
    return {
      begin(frameStart) {
        if (pending !== null) done();
        pending = Math.min(frameStart, perf.now());
        if (channel) channel.port2.postMessage(0);
        else root.setTimeout(done, 0);
      },
      takeLongest() { const value = longest; longest = 0; return value; },
      stop() {
        if (channel) { channel.port1.onmessage = null; channel.port1.close?.(); channel.port2.close?.(); }
        observer?.disconnect?.();
        pending = null;
      },
    };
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
    let works = [];
    const intervals = [];
    const probe = workProbe(work => works.push(work));
    stopMeasuring = () => probe.stop();
    const tick = now => {
      if (!meter) return;
      probe.begin(now);
      frames += 1;
      const interval = now - last;
      if (interval > 0) {
        slowest = Math.max(slowest, interval);
        intervals.push(interval);
        if (intervals.length > KEPT_INTERVALS) intervals.shift();
      }
      last = now;
      if (now - since >= 1000) {
        const figures = summarise({ frames, seconds: (now - since) / 1000, works,
          slowestInterval: slowest, longestTask: probe.takeLongest(), intervals });
        meter.textContent = label(figures);
        meter.classList.toggle('is-slow', figures.slow);
        since = now; frames = 0; slowest = 0; works = [];
        place();
      }
      frame = root.requestAnimationFrame(tick);
    };
    frame = root.requestAnimationFrame(tick);
  }

  function hide() {
    if (frame) root.cancelAnimationFrame(frame);
    frame = 0;
    stopMeasuring?.();
    stopMeasuring = null;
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

  root.AtlasFrameRate = Object.freeze({ sync, toggle, isShown: () => Boolean(meter), summarise, label });
  start();
}(typeof globalThis !== 'undefined' ? globalThis : this));
