(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxCityCanvas = api;
})(globalThis, function() {
  'use strict';
  function attach(city) {
    let remaining = 0, frame = 0, at;
    function stop() {
      if (frame) cancelAnimationFrame(frame);
      frame = remaining = 0;
    }
    // Ease mouse detents, never lag behind a pinch. Accumulate in log space
    // so a burst ends at exactly the requested scale.
    function step() {
      const part = Math.abs(remaining) < 0.004 ? remaining : remaining * 0.48;
      remaining -= part;
      city.zoomAt(Math.exp(part), ...at);
      frame = remaining ? requestAnimationFrame(step) : 0;
    }
    const camera = {
      view() {
        const {centre: [cx, cy], mpp, box} = city.viewport;
        return {cx, cy, scale: 1 / mpp, unit: 'm', box};
      },
      toWorld: (x, y) => city.toFrame(x, y), toScreen: point => city.toScreen(point),
      units: () => ({mPerUnit: 1, squareFt: null, squareM: null}),
      panBy(dx, dy) { stop(); city.panBy(dx, dy); },
      fit() { stop(); city.fit(); },
      fitBox([x0, y0, x1, y1], {padPx = 0} = {}) {
        stop();
        const [w, h] = city.size;
        const [x, y] = city.toScreen([(x0 + x1) / 2, (y0 + y1) / 2]);
        city.panBy(w / 2 - x, h / 2 - y);
        const span = Math.max((x1 - x0) / Math.max(1, w - 2 * padPx), (y1 - y0) / Math.max(1, h - 2 * padPx));
        if (span > 0) city.zoomBy(city.mpp / span);
      },
      wheelFactor(event) {
        const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? city.size[1] : 1;
        return Math.exp(-event.deltaY * unit * (event.ctrlKey ? 0.01 : 0.0015));
      },
      zoomAt(factor, x, y, {animate = false} = {}) {
        if (!animate) { stop(); city.zoomAt(factor, x, y); return; }
        at = [x, y];
        remaining += Math.log(factor);
        if (!frame) step();
      }
    };
    const shell = globalThis.CartoVoxCanvas.attach(city.host, camera);
    shell.addEventListener('gesture', ({detail}) => {
      if (detail.phase === 'start') stop();
      else city._settle();
    });
    function handleKey(event) {
      const moves = {ArrowLeft:[80,0], ArrowRight:[-80,0], ArrowUp:[0,80], ArrowDown:[0,-80]};
      if (Object.hasOwn(moves, event.key)) camera.panBy(...moves[event.key]);
      else if (['+', '=', '-', '−', '_'].includes(event.key)) {
        stop();
        city.zoomBy(['+', '='].includes(event.key) ? 1.5 : 1 / 1.5);
      } else if (event.key === '0') camera.fit();
      else return false;
      return true;
    }
    // The plain city surface also supports a tap to pick, one-finger drag
    // and two-finger pinch. Tool overlay presses never land on this canvas.
    function spread() {
      const [a, b] = city.pointers.values();
      return {distance: Math.max(1, Math.hypot(b[0] - a[0], b[1] - a[1])),
        mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
    }
    const c = city.canvas;
    c.addEventListener('pointerdown', event => {
      if (event.button !== 0) return;
      stop();
      c.setPointerCapture(event.pointerId);
      city.pointers.set(event.pointerId, [event.offsetX, event.offsetY]);
      if (city.pointers.size === 1) city.dragging = {x: event.offsetX, y: event.offsetY, moved: 0};
      else { city.dragging = null; city._pinch = spread(); }
    });
    c.addEventListener('pointermove', event => {
      const {offsetX: x, offsetY: y, pointerId} = event;
      const drag = city.dragging;
      if (city.pointers.has(pointerId)) city.pointers.set(pointerId, [x, y]);
      if (city.pointers.size > 1 && city._pinch) {
        const now = spread();
        city.zoomAt(now.distance / city._pinch.distance, ...now.mid);
        city._pinch = now;
      } else if (drag) {
        const dx = x - drag.x, dy = y - drag.y;
        drag.moved += Math.abs(dx) + Math.abs(dy);
        drag.x = x;
        drag.y = y;
        city.panBy(dx, dy);
      } else {
        city.dispatchEvent(new CustomEvent('hover', {detail: {point: city.toFrame(x, y)}}));
      }
    });
    const end = event => {
      if (!city.pointers.delete(event.pointerId)) return;
      if (city.pointers.size < 2) city._pinch = null;
      if (city.pointers.size === 0) {
        const drag = city.dragging;
        city.dragging = null;
        if (drag && drag.moved < 4 && event.type === 'pointerup') city._pick(event.offsetX, event.offsetY);
        city._settle();
      }
    };
    c.addEventListener('pointerup', end);
    c.addEventListener('pointercancel', end);
    c.addEventListener('lostpointercapture', end);
    const destroy = shell.destroy;
    return Object.assign(shell, {handleKey, destroy() { stop(); destroy(); }});
  }
  return {attach};
});
