/* Atlas Studio import viewer: zoom into an uploaded map, and trace a coastline
   over it by hand when the automatic reading is not acceptable. */
(function attachAtlasImportViewer(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportViewer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importViewerModule() {
    'use strict';

    const MIN_ZOOM = 0.05;
    const MAX_ZOOM = 40;
    const MAX_MASK_EDGE = 4096;
    const CLOSE_RADIUS_PX = 9;
    const FREEHAND_STEP_PX = 3;
    /* A freehand outline closes itself when its end meets its start, once
       it has gone somewhere: a wiggle around the first point is not a coast. */
    const MIN_OUTLINE_SPAN_PX = 3 * CLOSE_RADIUS_PX;
    const HANDLE_RADIUS_PX = 7;
    const MIDPOINT_RADIUS_PX = 6;
    /* Auto trace reads the coastline mask at this width at most: enough for
       every bay, few enough points to edit by hand. */
    const MAX_TRACE_EDGE = 1024;
    const MAX_TRACE_POLYGONS = 240;
    const MAX_TRACE_POINTS = 600;

    /* ---- pure geometry, shared with the node tests ---------------------- */

    function fitView(stageWidth, stageHeight, imageWidth, imageHeight) {
      const zoom = Math.max(MIN_ZOOM, Math.min(
        stageWidth / Math.max(imageWidth, 1),
        stageHeight / Math.max(imageHeight, 1)));
      return {
        zoom,
        x: (stageWidth - imageWidth * zoom) / 2,
        y: (stageHeight - imageHeight * zoom) / 2,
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

    function screenToImage(view, screenX, screenY) {
      return [(screenX - view.x) / view.zoom, (screenY - view.y) / view.zoom];
    }

    function imageToScreen(view, imageX, imageY) {
      return [imageX * view.zoom + view.x, imageY * view.zoom + view.y];
    }

    function maskSize(imageWidth, imageHeight) {
      const longest = Math.max(imageWidth, imageHeight, 1);
      const scale = longest > MAX_MASK_EDGE ? MAX_MASK_EDGE / longest : 1;
      return {
        width: Math.max(16, Math.round(imageWidth * scale)),
        height: Math.max(8, Math.round(imageHeight * scale)),
        scale,
      };
    }

    function signedArea(points) {
      let area = 0;
      for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
        area += (points[j][0] * points[i][1]) - (points[i][0] * points[j][1]);
      }
      return area / 2;
    }

    /* Douglas-Peucker on an open run of points. */
    function simplifyRun(points, tolerance) {
      if (points.length < 3 || tolerance <= 0) return points.slice();
      const keep = new Uint8Array(points.length);
      keep[0] = 1; keep[points.length - 1] = 1;
      const stack = [[0, points.length - 1]];
      while (stack.length) {
        const [start, end] = stack.pop();
        const [ax, ay] = points[start];
        const [bx, by] = points[end];
        const dx = bx - ax; const dy = by - ay;
        const len2 = dx * dx + dy * dy;
        let worst = -1; let worstDistance = tolerance;
        for (let i = start + 1; i < end; i += 1) {
          const [px, py] = points[i];
          const t = len2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
          const distance = Math.hypot(px - (ax + dx * t), py - (ay + dy * t));
          if (distance > worstDistance) { worstDistance = distance; worst = i; }
        }
        if (worst >= 0) { keep[worst] = 1; stack.push([start, worst], [worst, end]); }
      }
      return points.filter((_point, index) => keep[index]);
    }

    /* A closed ring: simplified as an open run that returns to its start,
       then the duplicated start dropped. The start itself always stays, so
       the ring is opened at its point of greatest reach from the first
       vertex, which a straight coast rarely wants to lose. */
    function simplifyRing(points, tolerance) {
      if (points.length < 4) return points.slice();
      let far = 0; let farDistance = -1;
      for (let i = 1; i < points.length; i += 1) {
        const distance = Math.hypot(points[i][0] - points[0][0], points[i][1] - points[0][1]);
        if (distance > farDistance) { farDistance = distance; far = i; }
      }
      const first = simplifyRun(points.slice(0, far + 1), tolerance);
      const second = simplifyRun(points.slice(far).concat([points[0]]), tolerance);
      return first.concat(second.slice(1, -1));
    }

    function decimateRing(points, limit) {
      if (points.length <= limit) return points;
      const step = points.length / limit;
      const out = [];
      for (let i = 0; i < limit; i += 1) out.push(points[Math.floor(i * step)]);
      return out;
    }

    /* Marching squares over a land mask: every coastline as a closed ring
       of edge midpoints, walked with land on one fixed side, so a ring's
       turning direction says whether it encloses land or water. Rings are
       simplified and the tiniest dropped. Coordinates are mask pixels. */
    function traceMask(mask, width, height, options = {}) {
      const tolerance = Number(options.tolerance ?? 1);
      const minArea = Number(options.minArea ?? 6);
      const maxPolygons = Number(options.maxPolygons ?? MAX_TRACE_POLYGONS);
      const maxPoints = Number(options.maxPoints ?? MAX_TRACE_POINTS);
      const gw = width + 2; const gh = height + 2;   // corner grid, padded with water
      const corner = (i, j) => (i >= 1 && i <= width && j >= 1 && j <= height)
        ? (mask[(j - 1) * width + (i - 1)] ? 1 : 0) : 0;
      // Edge ids: horizontal edge (i, j) runs corner (i,j)-(i+1,j); vertical
      // edge (i, j) runs corner (i,j)-(i,j+1). Each holds one outgoing segment.
      const hId = (i, j) => (j * gw + i) * 2;
      const vId = (i, j) => (j * gw + i) * 2 + 1;
      const edgeOf = { T: (i, j) => hId(i, j), B: (i, j) => hId(i, j + 1), L: (i, j) => vId(i, j), R: (i, j) => vId(i + 1, j) };
      const midpoint = { T: [0.5, 0], B: [0.5, 1], L: [0, 0.5], R: [1, 0.5] };
      const CASES = {
        1: [['L', 'B']], 2: [['B', 'R']], 3: [['L', 'R']], 4: [['T', 'R']],
        5: [['T', 'R'], ['L', 'B']], 6: [['T', 'B']], 7: [['T', 'L']], 8: [['T', 'L']],
        9: [['T', 'B']], 10: [['T', 'L'], ['B', 'R']], 11: [['T', 'R']], 12: [['L', 'R']],
        13: [['B', 'R']], 14: [['L', 'B']],
      };
      const cornerAt = { tl: [0, 0], tr: [1, 0], br: [1, 1], bl: [0, 1] };
      const WRAPPED = { TL: 'tl', LT: 'tl', TR: 'tr', RT: 'tr', RB: 'br', BR: 'br', BL: 'bl', LB: 'bl' };
      const outgoing = new Map();
      for (let j = 0; j < gh - 1; j += 1) {
        for (let i = 0; i < gw - 1; i += 1) {
          const tl = corner(i, j); const tr = corner(i + 1, j);
          const br = corner(i + 1, j + 1); const bl = corner(i, j + 1);
          const index = tl * 8 + tr * 4 + br * 2 + bl;
          const segments = CASES[index];
          if (!segments) continue;
          const landCorners = { tl, tr, br, bl };
          for (let [a, b] of segments) {
            // Land stays on the left of travel (screen axes, y down). A
            // segment between two adjacent edges wraps the corner they
            // share: that corner sits on the left when it is land, on the
            // right when it is the one water corner of the cell. A segment
            // straight across the cell has one whole side of land.
            const [ax, ay] = midpoint[a]; const [bx, by] = midpoint[b];
            const mx = (ax + bx) / 2; const my = (ay + by) / 2;
            const dx = bx - ax; const dy = by - ay;
            const onLeft = ([cx, cy]) => dy * (cx - mx) - dx * (cy - my) > 0;
            const wrapped = WRAPPED[`${a}${b}`];
            let landOnLeft;
            if (wrapped) {
              landOnLeft = onLeft(cornerAt[wrapped]) === Boolean(landCorners[wrapped]);
            } else {
              const side = Object.entries(cornerAt).find(([, corner]) => onLeft(corner));
              landOnLeft = Boolean(landCorners[side[0]]);
            }
            if (!landOnLeft) [a, b] = [b, a];
            outgoing.set(edgeOf[a](i, j), { i, j, from: a, to: b });
          }
        }
      }
      const rings = [];
      const seen = new Set();
      for (const [startEdge, first] of outgoing) {
        if (seen.has(startEdge)) continue;
        const ring = [];
        let edge = startEdge; let segment = first;
        let guard = outgoing.size + 1;
        while (segment && !seen.has(edge) && guard-- > 0) {
          seen.add(edge);
          const [mx, my] = midpoint[segment.from];
          ring.push([segment.i + mx - 0.5, segment.j + my - 0.5]);
          edge = edgeOf[segment.to](segment.i, segment.j);
          segment = outgoing.get(edge);
        }
        if (ring.length >= 3) rings.push(ring);
      }
      const shaped = rings
        .map(ring => decimateRing(simplifyRing(ring, tolerance), maxPoints))
        .map(points => ({ points, area: signedArea(points) }))
        .filter(ring => ring.points.length >= 3 && Math.abs(ring.area) >= minArea)
        .sort((a, b) => Math.abs(b.area) - Math.abs(a.area))
        .slice(0, maxPolygons);
      if (!shaped.length) return [];
      // The largest ring is an outer coast: it cannot sit inside anything.
      const landSign = Math.sign(shaped[0].area) || 1;
      return shaped.map(ring => ({
        kind: Math.sign(ring.area) === landSign ? 'land' : 'water',
        points: ring.points.map(point => [Math.round(point[0] * 100) / 100, Math.round(point[1] * 100) / 100]),
      }));
    }

    /* Scanline fill, largest outline first: land paints 255, water paints
       0, and a smaller shape always lands on top of the bigger one around
       it, so a lake cuts a hole in its continent and an island still rises
       from its lake, whatever order they were drawn in. Rows are sampled
       at their centres. */
    function rasterizeLandMask(polygons, width, height, scale = 1) {
      const mask = new Uint8Array(width * height);
      const ordered = polygons.slice()
        .sort((a, b) => Math.abs(signedArea(b.points || [])) - Math.abs(signedArea(a.points || [])));
      for (const polygon of ordered) {
        const points = polygon.points || [];
        if (points.length < 3) continue;
        const value = polygon.kind === 'water' ? 0 : 255;
        const xs = points.map(point => point[0] * scale);
        const ys = points.map(point => point[1] * scale);
        const top = Math.max(0, Math.floor(Math.min(...ys)));
        const bottom = Math.min(height - 1, Math.ceil(Math.max(...ys)));
        for (let row = top; row <= bottom; row += 1) {
          const y = row + 0.5;
          const crossings = [];
          for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
            const yi = ys[i]; const yj = ys[j];
            if ((yi <= y) === (yj <= y)) continue;
            crossings.push(xs[i] + (y - yi) * (xs[j] - xs[i]) / (yj - yi));
          }
          crossings.sort((a, b) => a - b);
          for (let k = 0; k + 1 < crossings.length; k += 2) {
            const start = Math.max(0, Math.round(crossings[k]));
            const end = Math.min(width, Math.round(crossings[k + 1]));
            if (end > start) mask.fill(value, row * width + start, row * width + end);
          }
        }
      }
      return mask;
    }

    function maskSummary(mask) {
      let land = 0;
      for (let i = 0; i < mask.length; i += 1) if (mask[i]) land += 1;
      return { land_share: mask.length ? land / mask.length : 0 };
    }

    function polygonCounts(polygons) {
      return {
        land: polygons.filter(polygon => polygon.kind !== 'water').length,
        water: polygons.filter(polygon => polygon.kind === 'water').length,
      };
    }

    /* ---- the browser controller ----------------------------------------- */

    function create(context = {}) {
      const doc = context.document || {};
      const escapeHtml = context.escapeHtml || (value => String(value));
      const ImageClass = context.Image;
      const createCanvas = context.createCanvas
        || (() => doc.createElement?.('canvas'));
      const raf = context.requestAnimationFrame
        || (callback => setTimeout(callback, 16));
      const win = context.window
        || (typeof globalThis !== 'undefined' ? globalThis : null);

      const state = {
        open: false,
        mode: 'inspect',          // 'inspect' | 'trace'
        tool: 'pan',              // 'pan' | 'edit' | 'land' | 'water'
        landMask: '',             // the coastline Atlas read, as a mask data URL
        view: { zoom: 1, x: 0, y: 0 },
        source: null,
        preview: null,
        sourceWidth: 0,
        sourceHeight: 0,
        opacity: 1,
        showPreview: true,
        polygons: [],
        active: null,             // polygon being drawn
        selected: -1,             // polygon chosen with a Pan click
        history: [],
        future: [],
        hover: null,              // pointer in image space while drawing
        drag: null,
        onTrace: null,
        name: '',
        frame: 0,
      };
      const removeListeners = [];
      let initialized = false;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler, options);
        removeListeners.push(() => target.removeEventListener?.(name, handler, options));
      }

      function loadImage(dataUrl) {
        return new Promise((resolve) => {
          if (!dataUrl || !ImageClass) { resolve(null); return; }
          const image = new ImageClass();
          image.onload = () => resolve(image);
          image.onerror = () => resolve(null);
          image.src = dataUrl;
        });
      }

      function stageSize() {
        const stage = node('import-viewer-stage');
        const rect = stage?.getBoundingClientRect?.();
        return {
          width: Math.max(1, Math.floor(rect?.width || stage?.clientWidth || 800)),
          height: Math.max(1, Math.floor(rect?.height || stage?.clientHeight || 500)),
        };
      }

      function fit() {
        const { width, height } = stageSize();
        state.view = fitView(width, height, state.sourceWidth, state.sourceHeight);
        requestDraw();
      }

      function setZoom(factor, screenX, screenY) {
        const { width, height } = stageSize();
        state.view = zoomAt(state.view,
          factor, screenX ?? width / 2, screenY ?? height / 2);
        requestDraw();
      }

      function syncControls() {
        const zoomLabel = node('import-viewer-zoom-label');
        if (zoomLabel) zoomLabel.textContent = `${Math.round(state.view.zoom * 100)}%`;
        const tracing = state.mode === 'trace';
        node('import-viewer-trace-tools')?.classList.toggle('hidden', !tracing);
        node('import-viewer-apply')?.classList.toggle('hidden', !tracing);
        TOOL_IDS.forEach((tool) => {
          node(`import-viewer-tool-${tool}`)?.classList.toggle('active', state.tool === tool);
          const button = node(`import-viewer-tool-${tool}`);
          if (button) button.setAttribute?.('aria-pressed', String(state.tool === tool));
        });
        const auto = node('import-viewer-auto-trace');
        if (auto) auto.disabled = !state.landMask || state.tracing;
        const undo = node('import-viewer-undo');
        if (undo) undo.disabled = !state.active && !state.history.length;
        const redo = node('import-viewer-redo');
        if (redo) redo.disabled = Boolean(state.active) || !state.future.length;
        const closeButton = node('import-viewer-close-outline');
        if (closeButton) closeButton.disabled = !state.active || state.active.points.length < 3;
        const deleteButton = node('import-viewer-delete');
        if (deleteButton) deleteButton.disabled = !state.polygons[state.selected];
        const clear = node('import-viewer-clear');
        if (clear) clear.disabled = !state.polygons.length && !state.active;
        const badge = node('import-viewer-outline-count');
        if (badge) {
          const total = state.polygons.length;
          badge.textContent = total ? String(total) : '';
          badge.hidden = total === 0;
        }
        const apply = node('import-viewer-apply');
        const counts = polygonCounts(state.polygons);
        if (apply) {
          apply.disabled = counts.land === 0;
          apply.textContent = counts.land
            ? `Use traced coastline (${counts.land} land, ${counts.water} water)`
            : 'Draw at least one land outline';
        }
        const status = node('import-viewer-status');
        if (status && state.statusOverride) {
          // A message about what just happened stays until the next action.
          status.textContent = state.statusOverride;
        } else if (status) {
          if (!tracing) {
            status.textContent = 'Scroll to zoom, drag to pan. Double-click resets the view.';
          } else if (state.active && state.tool === 'pan') {
            const kind = state.active.kind === 'water' ? 'Water' : 'Land';
            status.textContent = `${state.active.points.length} points so far · drag to move the map, then choose ${kind} to continue this outline · Close outline or Enter closes it, Esc cancels it`;
          } else if (state.active) {
            status.textContent = `${state.active.points.length} points · finish where you started, click the first point, press Enter or Close outline · Esc cancels · right-drag or hold Space to pan`;
          } else if (state.tool === 'edit' && state.polygons[state.selected]) {
            const kind = state.polygons[state.selected].kind === 'water' ? 'Water' : 'Land';
            status.textContent = `${kind} outline ${state.selected + 1}, ${state.polygons[state.selected].points.length} points · drag a point to move it, a hollow midpoint to add one, double-click a point to remove it · drag inside to move the whole outline · Delete removes it`;
          } else if (state.tool === 'edit') {
            status.textContent = state.polygons.length
              ? 'Edit: click an outline to show its points. Drag open map to pan.'
              : 'Nothing to edit yet: draw an outline, or press Auto trace to start from the coastline Atlas read.';
          } else if (state.polygons[state.selected]) {
            const kind = state.polygons[state.selected].kind === 'water' ? 'Water' : 'Land';
            status.textContent = `${kind} outline ${state.selected + 1} selected · Delete removes it · Edit reshapes it · click open map to deselect`;
          } else if (state.tool === 'pan') {
            status.textContent = `Pan mode. Choose Land or Water to start an outline${
              state.polygons.length ? '; click an outline to select it' : ''}.`;
          } else {
            status.textContent = `Drawing ${state.tool}: click to place corners or drag to sketch freehand. Right-drag or hold Space to pan.`;
          }
        }
        const opacity = node('import-viewer-opacity');
        if (opacity && Number(opacity.value) !== state.opacity) {
          opacity.value = String(state.opacity);
        }
        const showPreview = node('import-viewer-show-preview');
        if (showPreview) {
          showPreview.checked = state.showPreview;
          showPreview.disabled = !state.preview;
        }
      }

      function requestDraw() {
        if (state.frame) return;
        state.frame = raf(() => { state.frame = 0; draw(); });
      }

      function drawPolygon(ctx, polygon, closed, options = {}) {
        const points = polygon.points;
        if (!points.length) return;
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (closed) ctx.closePath();
        const water = polygon.kind === 'water';
        ctx.fillStyle = water
          ? `rgba(56, 132, 214, ${options.selected ? 0.5 : 0.32})`
          : `rgba(112, 196, 96, ${options.selected ? 0.48 : 0.30})`;
        ctx.strokeStyle = options.selected ? '#ffd27a' : water ? '#8ec5ff' : '#c8ff9a';
        ctx.lineWidth = options.selected ? 3 : 2;
        if (closed) ctx.fill();
        ctx.stroke();
        if (options.selected) {
          ctx.setLineDash?.([6, 4]);
          ctx.strokeStyle = 'rgba(255, 210, 122, 0.55)';
          ctx.lineWidth = 6;
          ctx.stroke();
          ctx.setLineDash?.([]);
        }
        if (!closed) {
          const [x, y] = imageToScreen(state.view, points[0][0], points[0][1]);
          if (points.length > 1) {
            // The closing edge, so the shape about to be made is visible.
            const [ax, ay] = imageToScreen(state.view,
              points[points.length - 1][0], points[points.length - 1][1]);
            ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(x, y);
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.4)';
            ctx.lineWidth = 1;
            ctx.setLineDash?.([2, 5]);
            ctx.stroke();
            ctx.setLineDash?.([]);
          }
          // The first point: a target that grows when the pointer can close
          // the outline on it.
          const near = state.hover && nearFirstPoint(state.hover);
          ctx.beginPath();
          ctx.arc(x, y, near ? CLOSE_RADIUS_PX : 5, 0, Math.PI * 2);
          ctx.fillStyle = near ? 'rgba(255, 233, 184, 0.9)' : '#ffffff';
          ctx.fill();
          if (near) {
            ctx.strokeStyle = '#ffe9b8';
            ctx.lineWidth = 2;
            ctx.stroke();
          }
        }
      }

      /* The selected outline's points as squares to drag, and hollow
         circles between them where a new point can be pulled out. */
      function drawHandles(ctx, polygon) {
        const points = polygon.points;
        ctx.save();
        ctx.lineWidth = 1.5;
        for (let i = 0; i < points.length; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = imageToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = imageToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) > MIDPOINT_RADIUS_PX * 4) {
            ctx.beginPath();
            ctx.arc((ax + bx) / 2, (ay + by) / 2, 3.5, 0, Math.PI * 2);
            ctx.fillStyle = 'rgba(13, 26, 46, 0.9)';
            ctx.fill();
            ctx.strokeStyle = '#ffd27a';
            ctx.stroke();
          }
        }
        points.forEach((point) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          ctx.fillStyle = '#ffd27a';
          ctx.strokeStyle = '#0d1a2e';
          ctx.beginPath();
          ctx.rect(x - 4, y - 4, 8, 8);
          ctx.fill();
          ctx.stroke();
        });
        ctx.restore();
      }

      function draw() {
        const canvas = node('import-viewer-canvas');
        const ctx = canvas?.getContext?.('2d');
        if (!canvas || !ctx) return;
        const { width, height } = stageSize();
        const ratio = (context.devicePixelRatio ?? win?.devicePixelRatio) || 1;
        if (canvas.width !== Math.round(width * ratio)
            || canvas.height !== Math.round(height * ratio)) {
          canvas.width = Math.round(width * ratio);
          canvas.height = Math.round(height * ratio);
          canvas.style.width = `${width}px`;
          canvas.style.height = `${height}px`;
        }
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = '#0d1a2e';
        ctx.fillRect(0, 0, width, height);
        ctx.imageSmoothingEnabled = state.view.zoom < 2;
        const [ox, oy] = imageToScreen(state.view, 0, 0);
        const drawWidth = state.sourceWidth * state.view.zoom;
        const drawHeight = state.sourceHeight * state.view.zoom;
        if (state.source) {
          ctx.globalAlpha = state.opacity;
          ctx.drawImage(state.source, ox, oy, drawWidth, drawHeight);
        }
        if (state.preview && state.showPreview) {
          ctx.globalAlpha = state.mode === 'trace' ? 0.35 : 0.6;
          ctx.drawImage(state.preview, ox, oy, drawWidth, drawHeight);
        }
        ctx.globalAlpha = 1;
        ctx.strokeStyle = 'rgba(255,255,255,0.35)';
        ctx.lineWidth = 1;
        ctx.strokeRect(ox + 0.5, oy + 0.5, drawWidth, drawHeight);
        state.polygons.forEach((polygon, index) => drawPolygon(ctx, polygon, true,
          { selected: index === state.selected }));
        if (state.active) drawPolygon(ctx, state.active, false);
        if (state.tool === 'edit' && state.polygons[state.selected]) {
          drawHandles(ctx, state.polygons[state.selected]);
        }
        syncControls();
      }

      /* ---- tracing --------------------------------------------------------- */

      function beginPolygon(kind, point) {
        state.active = { kind, points: [point] };
        state.selected = -1;
      }

      function rememberPolygons() {
        state.history.push({ polygons: state.polygons.slice() });
        state.future = [];
      }

      /* Ray casting in image space. */
      function polygonContains(points, [px, py]) {
        let inside = false;
        for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
          const [xi, yi] = points[i];
          const [xj, yj] = points[j];
          if ((yi > py) !== (yj > py)
              && px < ((xj - xi) * (py - yi)) / ((yj - yi) || 1e-9) + xi) inside = !inside;
        }
        return inside;
      }

      /* The topmost outline under an image point: a lake drawn inside a
         coast comes later in the list, so it wins. */
      function polygonAt(point) {
        for (let index = state.polygons.length - 1; index >= 0; index -= 1) {
          if (polygonContains(state.polygons[index].points, point)) return index;
        }
        return -1;
      }

      function selectPolygon(index) {
        state.selected = state.polygons[index] ? index : -1;
        requestDraw();
        return state.selected;
      }

      function vertexAt(polygon, sx, sy) {
        let best = -1; let bestDistance = HANDLE_RADIUS_PX;
        polygon.points.forEach((point, index) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          const distance = Math.hypot(sx - x, sy - y);
          if (distance <= bestDistance) { bestDistance = distance; best = index; }
        });
        return best;
      }

      /* The segment whose midpoint handle is under the pointer. */
      function midpointAt(polygon, sx, sy) {
        const points = polygon.points;
        let best = -1; let bestDistance = MIDPOINT_RADIUS_PX;
        for (let i = 0; i < points.length; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = imageToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = imageToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) <= MIDPOINT_RADIUS_PX * 4) continue;
          const distance = Math.hypot(sx - (ax + bx) / 2, sy - (ay + by) / 2);
          if (distance <= bestDistance) { bestDistance = distance; best = i; }
        }
        return best;
      }

      function editablePoint(point) {
        return [Math.round(point[0] * 100) / 100, Math.round(point[1] * 100) / 100];
      }

      function removeVertex(polygonIndex, vertex) {
        const polygon = state.polygons[polygonIndex];
        if (!polygon || polygon.points.length <= 3 || !polygon.points[vertex]) return false;
        rememberPolygons();
        state.polygons = state.polygons.map((row, index) => index === polygonIndex
          ? { ...row, points: row.points.filter((_point, i) => i !== vertex) } : row);
        requestDraw();
        return true;
      }

      /* Auto trace: the coastline Atlas read, as outlines to edit. It
         replaces what is drawn; Undo brings that back. */
      async function autoTrace() {
        if (!state.landMask || state.tracing) return false;
        state.tracing = true;
        syncControls();
        try {
          const image = await loadImage(state.landMask);
          const scratch = createCanvas();
          const ctx = scratch?.getContext?.('2d');
          if (!image || !scratch || !ctx) {
            setStatusOnce('The coastline mask could not be read.');
            return false;
          }
          const sourceWidth = image.naturalWidth || image.width;
          const sourceHeight = image.naturalHeight || image.height;
          const scale = Math.min(1, MAX_TRACE_EDGE / Math.max(1, sourceWidth));
          const mw = Math.max(1, Math.round(sourceWidth * scale));
          const mh = Math.max(1, Math.round(sourceHeight * scale));
          scratch.width = mw; scratch.height = mh;
          ctx.imageSmoothingEnabled = false;
          ctx.drawImage(image, 0, 0, mw, mh);
          const pixels = ctx.getImageData(0, 0, mw, mh).data;
          const mask = new Uint8Array(mw * mh);
          for (let i = 0; i < mask.length; i += 1) mask[i] = pixels[i * 4] >= 128 ? 1 : 0;
          const sx = state.sourceWidth / mw; const sy = state.sourceHeight / mh;
          const polygons = traceMask(mask, mw, mh, { tolerance: 1.0, minArea: 6 })
            .map(polygon => ({ kind: polygon.kind,
              points: polygon.points.map(point => editablePoint([point[0] * sx, point[1] * sy])) }));
          if (!polygons.length) {
            setStatusOnce('Atlas found no coastline to trace in this map.');
            return false;
          }
          rememberPolygons();
          state.polygons = polygons;
          state.active = null;
          state.selected = -1;
          const counts = polygonCounts(polygons);
          state.tool = 'edit';
          requestDraw();
          setStatusOnce(`Auto-traced ${counts.land} land and ${counts.water} water outline${
            counts.land + counts.water === 1 ? '' : 's'} from the coastline Atlas read. Drag their points to correct them; Undo brings back what was drawn before.`);
          return true;
        } finally {
          state.tracing = false;
          syncControls();
        }
      }

      /* A message that stays until the next action replaces it. */
      function setStatusOnce(message) {
        const status = node('import-viewer-status');
        if (status) status.textContent = message;
        state.statusOverride = message;
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        const ask = context.requestConfirmation
          || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
        if (typeof ask !== 'function') { action(); return; }
        Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });
      }

      function deleteSelected() {
        if (!state.polygons[state.selected]) return false;
        rememberPolygons();
        state.polygons = state.polygons.filter((_polygon, index) => index !== state.selected);
        state.selected = -1;
        requestDraw();
        return true;
      }

      /* A freehand stroke that comes back to its own first point closes the
         outline, once it has been somewhere first. */
      function endsMeet() {
        const points = state.active?.points;
        if (!points || points.length < 3) return false;
        if (!nearFirstPoint(points[points.length - 1])) return false;
        const [fx, fy] = imageToScreen(state.view, points[0][0], points[0][1]);
        return points.some((point) => {
          const [x, y] = imageToScreen(state.view, point[0], point[1]);
          return Math.hypot(x - fx, y - fy) >= MIN_OUTLINE_SPAN_PX;
        });
      }

      function addPoint(point) {
        if (!state.active) return;
        state.active.points.push(point);
      }

      function closeActive() {
        if (!state.active) return false;
        if (state.active.points.length >= 3) {
          rememberPolygons();
          state.polygons = [...state.polygons, state.active];
        }
        state.active = null;
        state.hover = null;
        requestDraw();
        return true;
      }

      function cancelActive() {
        state.active = null;
        state.hover = null;
        requestDraw();
      }

      const TOOL_IDS = Object.freeze(['pan', 'edit', 'land', 'water']);
      const TOOL_KEYS = Object.freeze({ p: 'pan', e: 'edit', l: 'land', w: 'water' });

      function setTool(tool) {
        if (!TOOL_IDS.includes(tool)) return false;
        // Pan pauses the outline being traced; the coast continues from the
        // same point once Land (or Water) is chosen again. Only a change of
        // kind, land to water or back, closes it: an outline is one kind
        // from its first point. Pan used to close it too, so moving the map
        // to reach a hidden stretch of coast ended the outline with a
        // straight edge back to its start.
        if (state.active && tool !== 'pan' && tool !== state.active.kind) closeActive();
        state.tool = tool;
        state.statusOverride = '';
        const stage = node('import-viewer-stage');
        if (stage?.style) stage.style.cursor = tool === 'pan' ? 'grab' : tool === 'edit' ? 'default' : 'crosshair';
        requestDraw();
        return true;
      }

      function undo() {
        state.statusOverride = '';
        if (state.active) {
          state.active.points.pop();
          if (!state.active.points.length) state.active = null;
        } else if (state.history.length) {
          state.future.push({ polygons: state.polygons.slice() });
          state.polygons = state.history.pop().polygons;
          state.selected = -1;
        }
        requestDraw();
      }

      function redo() {
        if (state.active || !state.future.length) return false;
        state.history.push({ polygons: state.polygons.slice() });
        state.polygons = state.future.pop().polygons;
        state.selected = -1;
        requestDraw();
        return true;
      }

      function clearTrace() {
        if (state.polygons.length) rememberPolygons();
        state.polygons = [];
        state.active = null;
        state.selected = -1;
        requestDraw();
      }

      function nearFirstPoint(point) {
        const first = state.active?.points?.[0];
        if (!first || state.active.points.length < 3) return false;
        const [ax, ay] = imageToScreen(state.view, first[0], first[1]);
        const [bx, by] = imageToScreen(state.view, point[0], point[1]);
        return Math.hypot(ax - bx, ay - by) <= CLOSE_RADIUS_PX;
      }

      function maskDataUrl(mask, width, height) {
        const canvas = createCanvas();
        if (!canvas) return '';
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        const image = ctx.createImageData(width, height);
        for (let i = 0; i < mask.length; i += 1) {
          const value = mask[i];
          image.data[i * 4] = value;
          image.data[i * 4 + 1] = value;
          image.data[i * 4 + 2] = value;
          image.data[i * 4 + 3] = 255;
        }
        ctx.putImageData(image, 0, 0);
        return canvas.toDataURL('image/png');
      }

      function traceResult() {
        const size = maskSize(state.sourceWidth, state.sourceHeight);
        const mask = rasterizeLandMask(
          state.polygons, size.width, size.height, size.scale);
        return {
          polygons: state.polygons.map(polygon => ({
            kind: polygon.kind,
            points: polygon.points.map(point => [
              Math.round(point[0] * 100) / 100, Math.round(point[1] * 100) / 100]),
          })),
          width: size.width,
          height: size.height,
          source_width: state.sourceWidth,
          source_height: state.sourceHeight,
          counts: polygonCounts(state.polygons),
          ...maskSummary(mask),
          data_url: maskDataUrl(mask, size.width, size.height),
        };
      }

      function applyTrace() {
        if (state.mode !== 'trace' || !polygonCounts(state.polygons).land) return false;
        const result = traceResult();
        const callback = state.onTrace;
        close();
        if (typeof callback === 'function') callback(result);
        return true;
      }

      /* ---- pointer handling ------------------------------------------------ */

      function pointerPosition(event) {
        const stage = node('import-viewer-stage');
        const rect = stage?.getBoundingClientRect?.() || { left: 0, top: 0 };
        return [event.clientX - rect.left, event.clientY - rect.top];
      }

      function panning(event) {
        return state.tool === 'pan' || event.button === 1 || event.button === 2
          || state.spaceHeld;
      }

      function onPointerDown(event) {
        if (!state.open) return;
        state.statusOverride = '';
        const [sx, sy] = pointerPosition(event);
        if (panning(event)) {
          state.drag = { kind: 'pan', startX: sx, startY: sy, moved: false,
            originX: state.view.x, originY: state.view.y,
            // A plain left click in Pan picks the outline under it.
            select: state.mode === 'trace' && state.tool === 'pan' && event.button === 0
              && !state.spaceHeld && !state.active };
          event.preventDefault?.();
          return;
        }
        if (state.mode !== 'trace' || event.button !== 0) return;
        const point = screenToImage(state.view, sx, sy);
        if (state.tool === 'edit') {
          const selected = state.polygons[state.selected];
          if (selected) {
            const vertex = vertexAt(selected, sx, sy);
            if (vertex >= 0) {
              state.drag = { kind: 'vertex', index: state.selected, vertex, moved: false };
              event.preventDefault?.();
              return;
            }
            const segment = midpointAt(selected, sx, sy);
            if (segment >= 0) {
              rememberPolygons();
              const points = selected.points.slice();
              points.splice(segment + 1, 0, editablePoint(point));
              state.polygons = state.polygons.map((row, index) => index === state.selected
                ? { ...row, points } : row);
              state.drag = { kind: 'vertex', index: state.selected, vertex: segment + 1, moved: true };
              event.preventDefault?.();
              requestDraw();
              return;
            }
          }
          const hit = polygonAt(point);
          if (hit >= 0) {
            selectPolygon(hit);
            state.drag = { kind: 'move', index: hit, startX: sx, startY: sy, moved: false,
              origin: state.polygons[hit].points.map(row => [row[0], row[1]]) };
          } else {
            selectPolygon(-1);
            state.drag = { kind: 'pan', startX: sx, startY: sy, moved: false,
              originX: state.view.x, originY: state.view.y, select: false };
          }
          event.preventDefault?.();
          return;
        }
        if (state.active && nearFirstPoint(point)) {
          closeActive();
          return;
        }
        if (!state.active) beginPolygon(state.tool, point);
        else addPoint(point);
        state.drag = { kind: 'draw', startX: sx, startY: sy, lastX: sx, lastY: sy, moved: false };
        event.preventDefault?.();
        requestDraw();
      }

      function onPointerMove(event) {
        const [sx, sy] = pointerPosition(event);
        if (!state.drag) {
          if (state.active && state.tool !== 'pan') {
            // Track the pointer so the first point lights up when it can
            // close the outline; only redraw when that changes.
            const was = state.hover ? nearFirstPoint(state.hover) : false;
            state.hover = screenToImage(state.view, sx, sy);
            if (nearFirstPoint(state.hover) !== was) requestDraw();
          }
          return;
        }
        if (state.drag.kind === 'vertex') {
          const polygon = state.polygons[state.drag.index];
          if (!polygon) return;
          if (!state.drag.moved) { rememberPolygons(); state.drag.moved = true; }
          const points = polygon.points.slice();
          points[state.drag.vertex] = editablePoint(screenToImage(state.view, sx, sy));
          state.polygons = state.polygons.map((row, index) => index === state.drag.index
            ? { ...row, points } : row);
          requestDraw();
          return;
        }
        if (state.drag.kind === 'move') {
          if (!state.drag.moved && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < FREEHAND_STEP_PX) return;
          if (!state.drag.moved) { rememberPolygons(); state.drag.moved = true; }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          const points = state.drag.origin.map(point => editablePoint([point[0] + dx, point[1] + dy]));
          state.polygons = state.polygons.map((row, index) => index === state.drag.index
            ? { ...row, points } : row);
          requestDraw();
          return;
        }
        if (state.drag.kind === 'pan') {
          if (Math.hypot(sx - state.drag.startX, sy - state.drag.startY) >= FREEHAND_STEP_PX) {
            state.drag.moved = true;
          }
          state.view = { ...state.view,
            x: state.drag.originX + (sx - state.drag.startX),
            y: state.drag.originY + (sy - state.drag.startY) };
          requestDraw();
          return;
        }
        if (Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) < FREEHAND_STEP_PX) return;
        state.drag.moved = true;
        state.drag.lastX = sx;
        state.drag.lastY = sy;
        addPoint(screenToImage(state.view, sx, sy));
        requestDraw();
      }

      function onPointerUp() {
        const drag = state.drag;
        state.drag = null;
        if (drag?.kind === 'pan' && drag.select && !drag.moved) {
          selectPolygon(polygonAt(screenToImage(state.view, drag.startX, drag.startY)));
          return;
        }
        if (drag?.kind === 'draw' && drag.moved && endsMeet()) {
          closeActive();
          return;
        }
        requestDraw();
      }

      function onWheel(event) {
        if (!state.open) return;
        event.preventDefault?.();
        const [sx, sy] = pointerPosition(event);
        setZoom(event.deltaY < 0 ? 1.18 : 1 / 1.18, sx, sy);
      }

      function onDoubleClick(event) {
        if (!state.open) return;
        event.preventDefault?.();
        if (state.mode === 'trace' && state.tool === 'edit') {
          const selected = state.polygons[state.selected];
          const [sx, sy] = pointerPosition(event);
          const vertex = selected ? vertexAt(selected, sx, sy) : -1;
          if (vertex >= 0) removeVertex(state.selected, vertex);
          return;
        }
        if (state.mode === 'trace' && state.active) {
          // A double-click lands two identical points; drop the extra one.
          if (state.active.points.length > 3) state.active.points.pop();
          closeActive();
          return;
        }
        fit();
      }

      function onKeyDown(event) {
        if (!state.open) return;
        // The app's confirm dialog sits over the viewer; its keys are its own.
        const modal = doc.getElementById?.('text-input-modal');
        if (modal?.getAttribute?.('aria-hidden') === 'false' || event.defaultPrevented) return;
        const editing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target?.tagName || '');
        if (event.key === 'Escape') {
          if (state.active) cancelActive();
          else if (state.polygons[state.selected]) selectPolygon(-1);
          else close();
          event.preventDefault?.();
        } else if (editing) {
          return;
        } else if (event.key === 'Enter' && state.active) {
          closeActive();
          event.preventDefault?.();
        } else if ((event.key === 'z' || event.key === 'Z') && (event.metaKey || event.ctrlKey)) {
          if (event.shiftKey) redo(); else undo();
          event.preventDefault?.();
        } else if ((event.key === 'y' || event.key === 'Y') && (event.metaKey || event.ctrlKey)) {
          redo();
          event.preventDefault?.();
        } else if ((event.key === 'Delete' || event.key === 'Backspace') && !state.active
            && state.polygons[state.selected]) {
          deleteSelected();
          event.preventDefault?.();
        } else if (state.mode === 'trace' && !event.metaKey && !event.ctrlKey && !event.altKey
            && TOOL_KEYS[event.key.toLowerCase?.()]) {
          setTool(TOOL_KEYS[event.key.toLowerCase()]);
        } else if (event.key === ' ') {
          state.spaceHeld = true;
        } else if (event.key === '+' || event.key === '=') {
          setZoom(1.25);
        } else if (event.key === '-') {
          setZoom(1 / 1.25);
        } else if (event.key === '0') {
          fit();
        }
      }

      function onKeyUp(event) {
        if (event.key === ' ') state.spaceHeld = false;
      }

      /* ---- lifecycle -------------------------------------------------------- */

      async function open(options = {}) {
        const modal = node('import-viewer');
        if (!modal) return false;
        init();
        state.mode = options.mode === 'trace' ? 'trace' : 'inspect';
        state.tool = state.mode === 'trace' ? 'land' : 'pan';
        state.onTrace = options.onTrace || null;
        state.landMask = typeof options.landMaskDataUrl === 'string' ? options.landMaskDataUrl : '';
        state.statusOverride = '';
        state.name = options.name || '';
        state.opacity = state.mode === 'trace' ? 0.55 : 1;
        state.showPreview = state.mode !== 'trace';
        state.polygons = Array.isArray(options.polygons)
          ? options.polygons.map(polygon => ({
            kind: polygon.kind === 'water' ? 'water' : 'land',
            points: (polygon.points || []).map(point => [Number(point[0]), Number(point[1])]),
          })).filter(polygon => polygon.points.length >= 3)
          : [];
        state.history = [];
        state.future = [];
        state.active = null;
        state.selected = -1;
        state.hover = null;
        state.drag = null;
        const stage = node('import-viewer-stage');
        if (stage?.style) stage.style.cursor = state.tool === 'pan' ? 'grab' : 'crosshair';
        const [source, preview] = await Promise.all([
          loadImage(options.sourceDataUrl), loadImage(options.previewDataUrl)]);
        state.source = source;
        state.preview = preview;
        state.sourceWidth = source?.naturalWidth || source?.width || 0;
        state.sourceHeight = source?.naturalHeight || source?.height || 0;
        if (!state.sourceWidth || !state.sourceHeight) return false;
        const title = node('import-viewer-title');
        if (title) {
          title.textContent = state.mode === 'trace'
            ? `Trace the coastline · ${state.name}`
            : `Inspect the reading · ${state.name}`;
        }
        const help = node('import-viewer-help');
        if (help) {
          help.innerHTML = state.mode === 'trace'
            ? '<strong>Land</strong> outlines become land; <strong>Water</strong> outlines cut lakes and inland seas out of them. '
              + 'The faded map underneath is only a guide. Everything outside your outlines is ocean.'
            : 'The interpreted coastline is overlaid on your upload. If it is wrong, close this and choose '
              + '<strong>Trace the coastline yourself</strong>.';
        }
        modal.classList.remove('hidden');
        state.open = true;
        fit();
        return true;
      }

      function close() {
        const modal = node('import-viewer');
        modal?.classList.add('hidden');
        state.open = false;
        state.drag = null;
        state.active = null;
        state.selected = -1;
        state.hover = null;
        state.onTrace = null;
        return true;
      }

      function init() {
        if (initialized) return true;
        const modal = node('import-viewer');
        const stage = node('import-viewer-stage');
        if (!modal || !stage) return false;
        initialized = true;
        listen(stage, 'pointerdown', onPointerDown);
        listen(stage, 'pointermove', onPointerMove);
        listen(stage, 'pointerup', onPointerUp);
        listen(stage, 'pointercancel', onPointerUp);
        listen(stage, 'pointerleave', onPointerUp);
        listen(stage, 'wheel', onWheel, { passive: false });
        listen(stage, 'dblclick', onDoubleClick);
        listen(stage, 'contextmenu', event => event.preventDefault?.());
        listen(doc, 'keydown', onKeyDown);
        listen(doc, 'keyup', onKeyUp);
        listen(node('import-viewer-close'), 'click', close);
        listen(node('import-viewer-zoom-in'), 'click', () => setZoom(1.25));
        listen(node('import-viewer-zoom-out'), 'click', () => setZoom(1 / 1.25));
        listen(node('import-viewer-zoom-fit'), 'click', fit);
        listen(node('import-viewer-undo'), 'click', undo);
        listen(node('import-viewer-clear'), 'click', () => {
          if (!state.polygons.length && !state.active) return;
          const counts = polygonCounts(state.polygons);
          confirmThen({
            eyebrow: 'Trace the coastline',
            title: 'Discard every outline?',
            description: `${counts.land} land and ${counts.water} water outline${
              counts.land + counts.water === 1 ? '' : 's'} go${state.active ? ', and the one being drawn' : ''}. Undo brings them back.`,
            confirmLabel: 'Clear outlines',
          }, clearTrace);
        });
        listen(node('import-viewer-apply'), 'click', applyTrace);
        TOOL_IDS.forEach((tool) => {
          listen(node(`import-viewer-tool-${tool}`), 'click', () => setTool(tool));
        });
        listen(node('import-viewer-auto-trace'), 'click', () => { autoTrace(); });
        listen(node('import-viewer-close-outline'), 'click', () => closeActive());
        listen(node('import-viewer-redo'), 'click', redo);
        listen(node('import-viewer-delete'), 'click', () => {
          const polygon = state.polygons[state.selected];
          if (!polygon) return;
          confirmThen({
            eyebrow: 'Trace the coastline',
            title: `Delete this ${polygon.kind} outline?`,
            description: `${polygon.points.length} points go. Undo brings it back.`,
            confirmLabel: 'Delete outline',
          }, deleteSelected);
        });
        listen(node('import-viewer-opacity'), 'input', (event) => {
          state.opacity = Math.min(1, Math.max(0.05, Number(event.target.value) || 1));
          requestDraw();
        });
        listen(node('import-viewer-show-preview'), 'change', (event) => {
          state.showPreview = !!event.target.checked;
          requestDraw();
        });
        listen(win, 'resize', () => { if (state.open) requestDraw(); });
        return true;
      }

      function dispose() {
        removeListeners.splice(0).forEach(remove => remove());
        initialized = false;
        state.open = false;
      }

      return Object.freeze({
        open,
        close,
        init,
        dispose,
        applyTrace,
        traceResult,
        undo,
        redo,
        clearTrace,
        closeActive,
        deleteSelected,
        selectPolygon,
        removeVertex,
        autoTrace,
        setTool,
        get state() { return state; },
      });
    }

    return {
      create,
      fitView,
      zoomAt,
      screenToImage,
      imageToScreen,
      maskSize,
      rasterizeLandMask,
      traceMask,
      simplifyRing,
      signedArea,
      maskSummary,
      polygonCounts,
      MAX_MASK_EDGE,
    };
  }));
