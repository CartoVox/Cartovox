/* Shared canvas contract. Screen points are CSS pixels relative to the host. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxCanvas = api;
})(globalThis, function() {
  'use strict';
  const defaults = Object.freeze({
    wheel: 'auto', spacePan: true, middlePan: true, contextMenu: true, hover: true,
    minimap: true, rulers: true, readout: true, altDisablesSnap: true,
    snap: Object.freeze({grid: false, angleDeg: 15, targets: true})
  });
  const required = ['view', 'toWorld', 'toScreen', 'panBy', 'zoomAt', 'fit', 'fitBox', 'units'];
  const optional = ['hit', 'selection', 'select', 'selectionBox', 'handles', 'moveHandle',
    'commitHandle', 'snapTargets', 'overview', 'layers'];
  const commands = ['copy', 'cut', 'paste', 'duplicate', 'remove', 'rotate', 'nudge',
    'undo', 'redo', 'zoomToSelection', 'contextItems', 'shortcuts'];

  function validate(adapter, options = {}) {
    for (const key of [...required, ...optional.filter(k => adapter?.[k] !== undefined)]) {
      if (typeof adapter?.[key] !== 'function') throw TypeError(key);
    }
    for (const [key, fn] of Object.entries(adapter.commands || {})) {
      if (!commands.includes(key) || typeof fn !== 'function') throw TypeError(key);
    }
    const config = {...defaults, ...options, snap: {...defaults.snap, ...options.snap}};
    if (!['auto', 'pan', 'zoom'].includes(config.wheel)) throw TypeError(config.wheel);
    if (!Number.isFinite(config.snap.angleDeg) || config.snap.angleDeg <= 0) throw TypeError('angleDeg');
    return config;
  }

  // Cadence is the interval in milliseconds since the preceding wheel event.
  function classifyWheel({deltaMode = 0, deltaX = 0, deltaY = 0, ctrlKey = false, cadence = Infinity}, mode = 'auto') {
    if (ctrlKey || mode === 'zoom') return 'zoom';
    if (mode === 'pan') return 'pan';
    if (deltaMode !== 0) return 'zoom';
    if (deltaX) return 'pan';
    const step = Math.abs(deltaY);
    if (step >= 100 && (step % 100 === 0 || step % 120 === 0)) return 'zoom';
    return step < 40 || cadence < 32 || !Number.isInteger(step) ? 'pan' : 'zoom';
  }

  const WHEEL_KEY = 'cartovox.canvasWheel.v1';
  function savedWheel() {
    try {
      const mode = globalThis.localStorage?.getItem(WHEEL_KEY);
      if (mode === 'pan' || mode === 'zoom') return mode;
    } catch { /* private window */ }
    return defaults.wheel;
  }

  function wheelControl(shell) {
    const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;
    const label = document.createElement('label');
    const text = document.createElement('span');
    const select = document.createElement('select');
    label.className = 'canvas-wheel-control';
    text.dataset.i18n = 'Scroll wheel';
    text.textContent = t('Scroll wheel');
    select.dataset.i18nAttrs = 'title';
    select.dataset.i18nTitle = 'Automatic pans with a trackpad and zooms with a wheel. Pinch always zooms. Hold Space and drag to pan.';
    select.title = t(select.dataset.i18nTitle);
    for (const [value, key] of [['auto', 'Automatic'], ['zoom', 'Zoom'], ['pan', 'Pan']]) {
      const option = document.createElement('option');
      option.dataset.i18n = key;
      option.textContent = t(key);
      option.value = value;
      select.append(option);
    }
    select.value = shell.config.wheel;
    select.addEventListener('change', () => {
      shell.config.wheel = select.value;
      try { globalThis.localStorage?.setItem(WHEEL_KEY, select.value); } catch { /* session only */ }
    });
    shell.addEventListener('wheelchange', () => { select.value = shell.config.wheel; });
    label.append(text, select);
    return label;
  }

  // Capture on the host, above both the drawing surface and any tool overlay.
  // Leave ordinary primary-button editing and touch gestures to the editor.
  function attach(host, adapter, options) {
    const config = validate(adapter, {wheel: savedWheel(), ...options});
    const shell = new EventTarget();
    const controller = new AbortController();
    const win = host.ownerDocument?.defaultView ?? globalThis;
    const capture = {capture: true, signal: controller.signal};
    const on = (target, type, fn, opts = capture) => target.addEventListener?.(type, fn, opts);
    const control = target => target.closest?.('input,textarea,select,button,a[href],[contenteditable="true"],dialog,[data-canvas-tools]');
    const consume = event => { event.preventDefault(); event.stopImmediatePropagation(); };
    let space = false, drag = null, last = -Infinity, frame = 0, wheel = null;
    function gesture(phase) {
      shell.dispatchEvent(new CustomEvent('gesture', {detail: {phase}}));
    }
    function finish() {
      if (!drag) return;
      const {id, cursor} = drag;
      drag = null;
      host.style.cursor = cursor;
      if (host.hasPointerCapture(id)) host.releasePointerCapture(id);
      gesture('end');
    }
    function reset() {
      space = false;
      finish();
      if (frame) win.cancelAnimationFrame(frame);
      frame = 0;
      wheel = null;
    }
    function flush() {
      frame = 0;
      const {factor, x, y, animate} = wheel;
      wheel = null;
      adapter.zoomAt(factor, x, y, {animate});
    }
    function handleWheel(event) {
      if (host.hidden || control(event.target)) return;
      consume(event);
      const {deltaMode, deltaX, deltaY, ctrlKey, timeStamp} = event;
      const cadence = timeStamp - last;
      last = timeStamp;
      const action = classifyWheel({deltaMode, deltaX, deltaY, ctrlKey, cadence}, config.wheel);
      if (action === 'pan') {
        const unit = deltaMode === 1 ? 16 : deltaMode === 2 ? host.clientHeight : 1;
        adapter.panBy(-deltaX * unit, -deltaY * unit);
        return;
      }
      const box = host.getBoundingClientRect();
      const factor = adapter.wheelFactor?.(event) ?? Math.exp(-deltaY * (ctrlKey ? 0.01 : 0.0015));
      wheel = {factor: (wheel?.factor ?? 1) * factor, x: event.clientX - box.left,
        y: event.clientY - box.top, animate: !ctrlKey && host.ownerDocument?.documentElement.dataset.motion !== 'reduced' &&
          !win.matchMedia?.('(prefers-reduced-motion: reduce)').matches};
      if (!frame) frame = win.requestAnimationFrame(flush);
    }
    on(host, 'wheel', handleWheel, {...capture, passive: false});
    on(win, 'storage', event => {
      if (event.key === WHEEL_KEY || event.key === null) {
        config.wheel = savedWheel();
        shell.dispatchEvent(new Event('wheelchange'));
      }
    });
    on(win, 'keydown', event => {
      if (event.key === 'Escape' && drag) { consume(event); reset(); return; }
      if (event.key !== ' ' || !config.spacePan || event.altKey || event.ctrlKey || event.metaKey ||
          !host.getClientRects().length || event.defaultPrevented) return;
      // A mouse click on a tool can leave that button focused over a drawing.
      // Keep keyboard focus and typing in fields native.
      if (control(event.target) && !(host.matches(':hover') &&
          event.target.matches('button:not(:focus-visible)'))) return;
      space = true;
      if (host.contains(event.target) || host.matches(':hover')) event.preventDefault();
    });
    on(win, 'keyup', event => { if (event.key === ' ') space = false; });
    on(win, 'blur', reset);
    on(host, 'pointerdown', event => {
      if (control(event.target)) return;
      if (config.contextMenu && (event.button === 2 || (event.ctrlKey && /Mac/.test(win.navigator.platform)))) {
        // Reserve the secondary press. Keep native contextmenu until a menu claims it.
        event.stopImmediatePropagation();
        return;
      }
      if (!(space && event.button === 0 || config.middlePan && event.button === 1)) return;
      consume(event);
      if (drag) return;
      host.setPointerCapture(event.pointerId);
      drag = {id: event.pointerId, x: event.clientX, y: event.clientY, cursor: host.style.cursor};
      host.style.cursor = 'grabbing';
      gesture('start');
    });
    on(host, 'pointermove', event => {
      if (drag?.id !== event.pointerId) return;
      consume(event);
      adapter.panBy(event.clientX - drag.x, event.clientY - drag.y);
      drag.x = event.clientX;
      drag.y = event.clientY;
    });
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
      on(host, type, event => {
        if (drag?.id !== event.pointerId) return;
        consume(event);
        finish();
      });
    }
    return Object.assign(shell, {host, adapter, config, destroy() { reset(); controller.abort(); }});
  }
  return {defaults, validate, classifyWheel, attach, wheelControl};
});
