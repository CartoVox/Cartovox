/* Per-editor minimap actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasMinimap = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function minimapModule() {
    'use strict';
    const { fitView, screenToCanvas } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    function create(environment) {
      const { actions, node, state } = environment;


      /* ---- the minimap ----------------------------------------------------
         Shown only past fit zoom, where the stage no longer shows the whole
         world. It draws the same surface small and frames the visible part;
         dragging on it moves the view, which is what makes a planet-sized
         drawing workable one continent at a time. */
      let minimapDrag = false;

      function minimapNodes() {
        const wrap = node('world-canvas-minimap');
        return { wrap, canvas: node('world-canvas-minimap-canvas'),
          frame: wrap?.querySelector?.('.world-canvas-minimap-frame') };
      }

      function drawMinimap() {
        const { wrap, canvas, frame } = minimapNodes();
        if (!wrap || !canvas || !state.surface || !state.width) return;
        const { width: sw, height: sh } = actions.stageSize();
        const fitted = fitView(sw, sh, state.width, state.height);
        const zoomed = state.view.zoom > fitted.zoom * 1.04;
        wrap.hidden = !zoomed;
        if (!zoomed) return;
        const mw = 220;
        const mh = Math.max(1, Math.round(mw * state.height / state.width));
        if (canvas.width !== mw || canvas.height !== mh) { canvas.width = mw; canvas.height = mh; }
        const ctx = canvas.getContext?.('2d');
        if (!ctx) return;
        ctx.imageSmoothingEnabled = true;
        ctx.drawImage(state.surface, 0, 0, mw, mh);
        const [x0, y0] = screenToCanvas(state.view, 0, 0);
        const [x1, y1] = screenToCanvas(state.view, sw, sh);
        const clamp01 = value => Math.min(1, Math.max(0, value));
        const left = clamp01(x0 / state.width);
        const top = clamp01(y0 / state.height);
        const right = clamp01(x1 / state.width);
        const bottom = clamp01(y1 / state.height);
        if (frame) {
          frame.style.left = `${(left * 100).toFixed(2)}%`;
          frame.style.top = `${(top * 100).toFixed(2)}%`;
          frame.style.width = `${(Math.max(0.01, right - left) * 100).toFixed(2)}%`;
          frame.style.height = `${(Math.max(0.01, bottom - top) * 100).toFixed(2)}%`;
        }
      }

      function minimapJump(event) {
        const { canvas } = minimapNodes();
        const box = canvas?.getBoundingClientRect?.();
        if (!box || !box.width) return;
        const fx = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
        const fy = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
        const { width: sw, height: sh } = actions.stageSize();
        state.view = { ...state.view,
          x: sw / 2 - fx * state.width * state.view.zoom,
          y: sh / 2 - fy * state.height * state.view.zoom };
        actions.requestDraw();
      }

      function onMinimapPointerDown(event) {
        if (event.button !== 0) return;
        event.preventDefault?.();
        event.stopPropagation?.();
        minimapDrag = true;
        minimapNodes().wrap?.setPointerCapture?.(event.pointerId);
        minimapJump(event);
      }

      function onMinimapPointerMove(event) {
        if (!minimapDrag) return;
        event.stopPropagation?.();
        minimapJump(event);
      }

      function onMinimapPointerUp(event) {
        if (!minimapDrag) return;
        event.stopPropagation?.();
        minimapDrag = false;
      }
      return {
        minimapNodes, drawMinimap, minimapJump, onMinimapPointerDown, onMinimapPointerMove,
        onMinimapPointerUp,
      };
    }
    return { create };
}));
