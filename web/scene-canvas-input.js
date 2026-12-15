(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxSceneCanvas = api;
})(globalThis, function() {
  'use strict';
  // A sheet is 1,000 SVG units across. The scrolling viewport can be
  // taller than the sheet, so take the origin from the actual drawing.
  function attach(port, {select, zoomTo}) {
    const node = id => port.ownerDocument.getElementById(id);
    const canvas = node('render-object-canvas');
    function geometry() {
      const frame = port.getBoundingClientRect(), m = canvas.getScreenCTM?.();
      if (m?.a) return {x:m.e - frame.left, y:m.f - frame.top, scale:m.a};
      const sheet = canvas.getBoundingClientRect();
      return {x: sheet.left - frame.left, y: sheet.top - frame.top, scale: sheet.width / 1000};
    }
    // Chromium rounds scroll positions to physical pixels. Carry fractions
    // across events, but never store travel past an edge or a native scroll.
    const scroll = {};
    function move(axis, delta) {
      const previous = scroll[axis];
      const from = port[axis];
      const next = from - delta + (previous?.at === from ? previous.rest : 0);
      port[axis] = next;
      const at = port[axis], rest = next - at;
      scroll[axis] = {at, rest: Math.abs(rest) < 1 ? rest : 0};
    }
    const camera = {
      commands: Object.fromEntries(["copy", "paste", "duplicate", "cut", "remove", "rotate"].map(command =>
        [command, (...args) => canvas.dispatchEvent(new CustomEvent("canvas-command", {detail: {command, args}}))])),
      view() {
        const {x, y, scale} = geometry();
        const w = port.clientWidth, h = port.clientHeight;
        return {cx: (w / 2 - x) / scale, cy: (h / 2 - y) / scale, scale, unit: 'sheet',
          box: [-x / scale, -y / scale, (w - x) / scale, (h - y) / scale]};
      },
      toWorld(sx, sy) {
        const {x, y, scale} = geometry();
        return [(sx - x) / scale, (sy - y) / scale];
      },
      toScreen([wx, wy]) {
        const {x, y, scale} = geometry();
        return [x + wx * scale, y + wy * scale];
      },
      hit(x, y) {
        if (node('render-object-mode').value !== 'select') return null;
        const [sx, sy] = camera.toScreen([x, y]), rect = port.getBoundingClientRect();
        const element = port.ownerDocument.elementFromPoint(rect.left + sx, rect.top + sy);
        const object = element?.closest('[data-object-id]');
        const api = globalThis.CartoVoxCanvas;
        if (!object || !canvas.contains(object)) {
          if (!canvas.contains(element)) return null;
          const item = globalThis.AtlasRenderObjects?.pick(canvas,x,y);
          return item ? api.hitShape(item.id, 'object', item.name, item.outline) : null;
        }
        const outline = api.svgOutline(object.querySelector(':scope > g') || object, camera, rect);
        return api.hitShape(object.dataset.objectId, 'object', object.querySelector('title')?.textContent, outline);
      },
      selectionBox() {
        const outline = canvas.querySelector("[data-transform-overlay] polygon");
        if (!outline) return null;
        const {x, y, width, height} = outline.getBBox();
        return [x, y, x + width, y + height];
      },
      units() {
        const distance = Number(node('render-scene-cell_size').value);
        const metres = {ft: 0.3048, mi: 1609.344, m: 1, km: 1000}[node('render-scene-unit').value];
        const squareM = metres ? distance * metres : null;
        return {squareM, squareFt: squareM && squareM / 0.3048,
          mPerUnit: squareM && squareM * Number(node('render-scene-columns').value) / 1000};
      },
      panBy(dx, dy) { move('scrollLeft', dx); move('scrollTop', dy); },
      wheelFactor: event => globalThis.AtlasMapInteractions.wheelZoomFactor(event),
      zoomAt(factor, x, y) { zoomTo((Number(select.value) || 1) * factor, {x, y}); },
      fit() { node('btn-object-zoom-fit').click(); },
      fitBox([x0, y0, x1, y1], {padPx = 0} = {}) {
        const w = port.clientWidth, h = port.clientHeight;
        const scale = Math.min((w - 2 * padPx) / (x1 - x0), (h - 2 * padPx) / (y1 - y0));
        if (scale > 0) zoomTo(Number(select.value) * scale / geometry().scale);
        const [x, y] = camera.toScreen([(x0 + x1) / 2, (y0 + y1) / 2]);
        camera.panBy(w / 2 - x, h / 2 - y);
      }
    };
    return globalThis.CartoVoxCanvas.attach(port, camera);
  }
  return {attach};
});
