/* Blank canvas coordinates, brush-size mapping and deterministic noise. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasMath = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mathModule() {
    'use strict';
    const {
      BRUSH_MAX_HEIGHT_SHARE, BRUSH_MIN_RADIUS, BRUSH_SLIDER_STEPS, CANVAS_HEIGHT, CANVAS_WIDTH,
      MAX_ZOOM, MIN_ZOOM, OCEAN_LEVEL,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;


    function brushMaxRadius(height) {
      return Math.max(BRUSH_MIN_RADIUS * 2,
        Math.round((Number(height) || CANVAS_HEIGHT) * BRUSH_MAX_HEIGHT_SHARE));
    }


    function clampRadius(radius, height) {
      return Math.max(BRUSH_MIN_RADIUS, Math.min(brushMaxRadius(height),
        Math.round(Number(radius) || BRUSH_MIN_RADIUS)));
    }


    /** Slider position (0..BRUSH_SLIDER_STEPS) -> brush radius in canvas px. */
    function radiusFromSlider(position, height) {
      const top = brushMaxRadius(height);
      const t = Math.min(1, Math.max(0,
        (Number(position) || 0) / BRUSH_SLIDER_STEPS));
      return Math.round(BRUSH_MIN_RADIUS * ((top / BRUSH_MIN_RADIUS) ** t));
    }


    /** The inverse, for putting the thumb where a radius says it belongs. */
    function sliderFromRadius(radius, height) {
      const top = brushMaxRadius(height);
      const value = Math.min(top, Math.max(BRUSH_MIN_RADIUS,
        Number(radius) || BRUSH_MIN_RADIUS));
      const span = Math.log(top / BRUSH_MIN_RADIUS);
      if (!(span > 0)) return 0;
      return Math.round(BRUSH_SLIDER_STEPS
        * Math.log(value / BRUSH_MIN_RADIUS) / span);
    }


    /* ---- pure surface maths, shared with the node tests ------------------ */

    function clamp01(value) {
      return value < 0 ? 0 : value > 1 ? 1 : value;
    }


    function wrapX(x, width) {
      return ((x % width) + width) % width;
    }


    function createField(width = CANVAS_WIDTH, height = CANVAS_HEIGHT,
                         level = OCEAN_LEVEL) {
      const field = new Float32Array(width * height);
      field.fill(level);
      return field;
    }


    /** Brush weight at a normalised distance from the centre. `hardness` 1
        is a flat disc; 0 fades smoothly from the centre to the rim. */
    function falloff(distance, hardness) {
      if (distance >= 1) return 0;
      const edge = Math.max(0.02, 1 - clamp01(hardness));
      if (distance <= 1 - edge) return 1;
      const u = (1 - distance) / edge;
      return u * u * (3 - 2 * u);
    }


    /* ---- rivers and labels ----------------------------------------------- */

    function canvasToGeo(x, y, width = CANVAS_WIDTH, height = CANVAS_HEIGHT) {
      const lon = (wrapX(x, width) / width) * 360 - 180;
      const lat = 90 - (Math.min(height, Math.max(0, y)) / height) * 180;
      return [Math.round(lon * 10000) / 10000, Math.round(lat * 10000) / 10000];
    }


    function sampleField(field, width, height, x, y) {
      const column = wrapX(Math.floor(x), width);
      const row = Math.min(height - 1, Math.max(0, Math.floor(y)));
      return field[row * width + column];
    }


    function pointToSegmentDistance(px, py, ax, ay, bx, by) {
      const dx = bx - ax;
      const dy = by - ay;
      const lengthSquared = dx * dx + dy * dy;
      const t = lengthSquared
        ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lengthSquared))
        : 0;
      return Math.hypot(px - (ax + dx * t), py - (ay + dy * t));
    }

    function smoothstep(edge0, edge1, x) {
      const t = clamp01((x - edge0) / (edge1 - edge0));
      return t * t * (3 - 2 * t);
    }


    /* ---- a starting shape ------------------------------------------------ */

    function mulberry32(seed) {
      let a = seed >>> 0;
      return function next() {
        a = (a + 0x6D2B79F5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
    }


    function latticeHash(ix, iy, seed) {
      let h = Math.imul(ix, 374761393) + Math.imul(iy, 668265263)
        + Math.imul(seed, 2147483647 & 0x5bd1e995);
      h = Math.imul(h ^ (h >>> 13), 1274126177);
      return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    }


    /** Value noise with a whole-number period in x, so the seam matches. */
    function valueNoise(x, y, periodX, seed) {
      const ix = Math.floor(x);
      const iy = Math.floor(y);
      const fx = x - ix;
      const fy = y - iy;
      const sx = fx * fx * (3 - 2 * fx);
      const sy = fy * fy * (3 - 2 * fy);
      const x0 = ((ix % periodX) + periodX) % periodX;
      const x1 = (x0 + 1) % periodX;
      const a = latticeHash(x0, iy, seed);
      const b = latticeHash(x1, iy, seed);
      const c = latticeHash(x0, iy + 1, seed);
      const d = latticeHash(x1, iy + 1, seed);
      return (a + (b - a) * sx) * (1 - sy) + (c + (d - c) * sx) * sy;
    }


    /* ---- view geometry --------------------------------------------------- */

    function fitView(stageWidth, stageHeight, width, height) {
      const zoom = Math.max(MIN_ZOOM, Math.min(
        stageWidth / Math.max(width, 1), stageHeight / Math.max(height, 1)));
      return {
        zoom,
        x: (stageWidth - width * zoom) / 2,
        y: (stageHeight - height * zoom) / 2,
      };
    }


    function zoomAt(view, factor, screenX, screenY) {
      const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.zoom * factor));
      const ratio = zoom / view.zoom;
      return {
        zoom,
        x: screenX - (screenX - view.x) * ratio,
        y: screenY - (screenY - view.y) * ratio,
      };
    }


    function screenToCanvas(view, screenX, screenY) {
      return [(screenX - view.x) / view.zoom, (screenY - view.y) / view.zoom];
    }


    function canvasToScreen(view, x, y) {
      return [x * view.zoom + view.x, y * view.zoom + view.y];
    }
    return {
      brushMaxRadius, clampRadius, radiusFromSlider, sliderFromRadius, clamp01, wrapX, createField,
      falloff, canvasToGeo, sampleField, pointToSegmentDistance, smoothstep, mulberry32,
      latticeHash, valueNoise, fitView, zoomAt, screenToCanvas, canvasToScreen,
    };
}));
