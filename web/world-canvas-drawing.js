/* Per-editor drawing actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasDrawing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function drawingModule() {
    'use strict';
    const { canvasToScreen, fitView, zoomAt } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {
      COVER_COLOURS, COVER_TOOL_IDS, LABEL_KINDS, MIDPOINT_PX, PAINT_TOOLS, RAIL_KINDS,
      REALM_PALETTE, RIVER_WIDTH_PX,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { polygonCentroid } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    /* Ink drawn over the ground (a river's or road's line and its ends, a
       town's mark, a realm's border) grows with the zoom only this far.
       Deeper in it kept growing: at 24x a river was a band 40 pixels wide
       with end dots twice that, and hid the ground being drawn on. A brush
       or a range is drawn at its size on the ground at any zoom. */
    const INK_ZOOM = 2;

    function create(environment) {
      const { actions, context, node, raf, session, state, win } = environment;

      function inkZoom() {
        return Math.min(state.view.zoom, INK_ZOOM);
      }


      /* ---- view ---------------------------------------------------------- */

      function stageSize() {
        const stage = node('world-canvas-stage');
        const rect = stage?.getBoundingClientRect?.();
        return {
          width: Math.max(1, Math.floor(rect?.width || stage?.clientWidth || 900)),
          height: Math.max(1, Math.floor(rect?.height || stage?.clientHeight || 450)),
        };
      }


      /** Where the stage's top edge is on screen; null while it is not laid
          out (the canvas closed, or a page without one). */
      function stageTop() {
        const rect = node('world-canvas-stage')?.getBoundingClientRect?.();
        return rect?.height > 0 && Number.isFinite(rect.top) ? rect.top : null;
      }


      function fit() {
        const { width, height } = stageSize();
        state.view = fitView(width, height, state.width, state.height);
        session.stageTop = stageTop();
        requestDraw();
      }


      /* The bars above the stage can change height with the tool in hand
         where they wrap (a phone, a narrow window), and the stage's top edge
         moves with them. The drawing follows that edge half way: with the
         foot where it was, the point at the stage's centre stays at its
         centre, so a drawing that sat in the middle of the stage is still in
         the middle of the smaller one.
         Following it all the way, as the view used to, pushed the drawing
         off the stage's foot on a phone; holding it still on the screen slid
         its top under the bars. A move of the bottom edge alone (the foot
         wrapping) does not move the drawing at all. On a desk the bars keep
         one height, so the stage never moves and neither does the drawing. */
      function followStage() {
        if (!state.open || !state.view) return;
        const top = stageTop();
        if (top === null) return;
        const moved = Number.isFinite(session.stageTop) ? top - session.stageTop : 0;
        session.stageTop = top;
        if (moved) state.view = { ...state.view, y: state.view.y - moved / 2 };
        // A stage that changed size needs its canvas re-sized either way.
        requestDraw();
      }


      function setZoom(factor, screenX, screenY) {
        const { width, height } = stageSize();
        state.view = zoomAt(state.view, factor,
          screenX ?? width / 2, screenY ?? height / 2);
        requestDraw();
      }


      function requestDraw() {
        if (state.frame) return;
        state.frame = raf(() => {
          state.frame = 0;
          draw();
        });
      }


      function drawGraticule(ctx, ox, oy, drawWidth, drawHeight) {
        ctx.save();
        ctx.lineWidth = 1;
        for (let latitude = -60; latitude <= 60; latitude += 30) {
          const y = oy + ((90 - latitude) / 180) * drawHeight;
          ctx.strokeStyle = latitude === 0 ? 'rgba(255,255,255,0.42)' : 'rgba(255,255,255,0.24)';
          ctx.beginPath();
          ctx.moveTo(ox, Math.round(y) + 0.5);
          ctx.lineTo(ox + drawWidth, Math.round(y) + 0.5);
          ctx.stroke();
        }
        ctx.strokeStyle = 'rgba(255,255,255,0.24)';
        for (let longitude = -150; longitude <= 150; longitude += 30) {
          const x = ox + ((longitude + 180) / 360) * drawWidth;
          ctx.beginPath();
          ctx.moveTo(Math.round(x) + 0.5, oy);
          ctx.lineTo(Math.round(x) + 0.5, oy + drawHeight);
          ctx.stroke();
        }
        ctx.restore();
      }


      function drawRiver(ctx, river, options = {}) {
        const points = river.points || [];
        if (!points.length) return;
        const width = Math.max(1.2, RIVER_WIDTH_PX * inkZoom() * 0.6);
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(6, 20, 44, 0.6)';
        ctx.lineWidth = width + 2.4;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a'
          : options.active ? '#d6ecff' : '#5fb4ff';
        ctx.lineWidth = width;
        if (options.active) ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.setLineDash([]);
        const [sx, sy] = canvasToScreen(state.view, points[0][0], points[0][1]);
        ctx.beginPath();
        ctx.arc(sx, sy, Math.max(2.5, width * 0.9), 0, Math.PI * 2);
        ctx.fillStyle = '#ffffff';
        ctx.fill();
        if (points.length > 1) {
          const last = points[points.length - 1];
          const [mx, my] = canvasToScreen(state.view, last[0], last[1]);
          // Use the last distinct point as the bearing. Sampled strokes can
          // end with a repeated point after the pointer is released.
          let at = points.length - 2;
          while (at > 0 && Math.hypot(points[at][0] - last[0], points[at][1] - last[1]) * state.view.zoom < 12) at--;
          const [x, y] = canvasToScreen(state.view, ...points[at]);
          const angle = Math.atan2(my - y, mx - x);
          if (Math.hypot(mx - x, my - y) > 6) {
            ctx.beginPath();
            for (const offset of [-0.56, 0.56]) {
              ctx.moveTo(mx, my);
              ctx.lineTo(mx - Math.cos(angle + offset) * 10, my - Math.sin(angle + offset) * 10);
            }
            ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2; ctx.stroke();
          }
          ctx.beginPath();
          ctx.arc(mx, my, Math.max(3, width * 1.2), 0, Math.PI * 2);
          ctx.fillStyle = options.selected ? '#ffd27a' : '#5fb4ff';
          ctx.fill();
        }
        ctx.restore();
      }


      function drawOutline(ctx, outline, options = {}) {
        const points = outline.points || [];
        if (!points.length) return;
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (!options.active) ctx.closePath();
        if (!options.active && points.length >= 3) {
          ctx.fillStyle = options.selected ? 'rgba(255, 210, 122, 0.22)' : 'rgba(223, 180, 95, 0.14)';
          ctx.fill();
        }
        ctx.strokeStyle = 'rgba(6, 20, 44, 0.7)';
        ctx.lineWidth = 3.4;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a' : options.active ? '#ffe9b8' : '#dfb45f';
        ctx.lineWidth = 1.6;
        ctx.setLineDash(options.active ? [5, 4] : [7, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        if (options.active && points.length > 1) {
          // The closing edge, so the shape about to be made is visible.
          const [ax, ay] = canvasToScreen(state.view, points[points.length - 1][0], points[points.length - 1][1]);
          const [bx, by] = canvasToScreen(state.view, points[0][0], points[0][1]);
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by);
          ctx.strokeStyle = 'rgba(255, 233, 184, 0.45)';
          ctx.setLineDash([2, 5]);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.beginPath();
          ctx.arc(bx, by, 6, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(255, 233, 184, 0.35)';
          ctx.fill();
          ctx.strokeStyle = '#ffe9b8';
          ctx.lineWidth = 1.2;
          ctx.stroke();
        }
        ctx.restore();
      }


      function drawRangeDraft(ctx, range) {
        const points = range.points || [];
        if (!points.length) return;
        const breadth = Math.max(4, state.radius * 2 * state.view.zoom);
        ctx.save();
        ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(214, 188, 150, 0.16)';
        ctx.lineWidth = breadth;
        ctx.stroke();
        ctx.strokeStyle = '#f2dcb4';
        ctx.lineWidth = 1.6;
        ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }


      function labelFont(kind, zoom) {
        const style = LABEL_KINDS[kind] || LABEL_KINDS.place;
        const size = Math.max(10, Math.min(30, style.size * Math.sqrt(Math.max(zoom, 0.05)) * 1.15));
        return { style, size,
          font: `${style.italic ? 'italic ' : ''}${style.weight} ${size}px ${style.family}` };
      }


      function drawLabel(ctx, label, selected) {
        const { style, size, font } = labelFont(label.kind, state.view.zoom);
        const [x, y] = canvasToScreen(state.view, label.x, label.y);
        const text = style.upper ? label.text.toUpperCase() : label.text;
        ctx.save();
        ctx.font = font;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineJoin = 'round';
        const textY = style.dot ? y - size * 0.85 : y;
        ctx.lineWidth = Math.max(3, size * 0.28);
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
        ctx.strokeText(text, x, textY);
        ctx.fillStyle = selected ? '#ffd27a' : style.colour;
        ctx.fillText(text, x, textY);
        if (style.dot) {
          ctx.beginPath();
          ctx.arc(x, y, Math.max(2.5, size * 0.22), 0, Math.PI * 2);
          ctx.fillStyle = selected ? '#ffd27a' : style.colour;
          ctx.fill();
          ctx.lineWidth = 1.2;
          ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
          ctx.stroke();
        }
        ctx.restore();
      }


      /* ---- realms, cities and roads --------------------------------------- */

      function drawRealm(ctx, realm, options = {}) {
        const points = realm.points || [];
        if (points.length < 2) return;
        const colour = options.selected ? '#ffd27a' : (realm.colour || REALM_PALETTE[0]);
        ctx.save();
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (!options.active) ctx.closePath();
        if (!options.active && points.length >= 3) {
          ctx.fillStyle = colour;
          ctx.globalAlpha = 0.12;
          ctx.fill();
          ctx.globalAlpha = 1;
        }
        ctx.lineJoin = 'round';
        ctx.lineWidth = Math.max(1.5, 2.2 * Math.sqrt(inkZoom()));
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.7)';
        ctx.stroke();
        ctx.lineWidth = Math.max(1, 1.4 * Math.sqrt(inkZoom()));
        ctx.strokeStyle = colour;
        ctx.setLineDash(options.active ? [5, 4] : [9, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        if (!options.active && realm.name && points.length >= 3) {
          const [cx, cy] = polygonCentroid(points);
          const [x, y0] = canvasToScreen(state.view, cx, cy);
          const size = Math.max(11, Math.min(26, 15 * Math.sqrt(Math.max(state.view.zoom, 0.05)) * 1.15));
          // A capital tends to sit where the realm's name would; step above it.
          const crowded = (state.cities || []).some(city => {
            const [sx, sy] = canvasToScreen(state.view, city.x, city.y);
            return Math.abs(sx - x) < size * 6 && Math.abs(sy - y0) < size * 1.4;
          });
          const y = crowded ? y0 - size * 1.7 : y0;
          ctx.font = `700 ${size}px Cinzel, Georgia, serif`;
          ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          ctx.lineWidth = Math.max(3, size * 0.28);
          ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
          ctx.strokeText(realm.name.toUpperCase(), x, y);
          ctx.fillStyle = colour;
          ctx.fillText(realm.name.toUpperCase(), x, y);
        }
        ctx.restore();
      }


      function drawCity(ctx, city, selected) {
        const [x, y] = canvasToScreen(state.view, city.x, city.y);
        const zoom = Math.sqrt(Math.max(inkZoom(), 0.05));
        const capital = city.kind === 'capital';
        const r = Math.max(3, (capital ? 6 : 4) * zoom);
        const colour = selected ? '#ffd27a' : (capital ? '#ffe2a8' : '#f4ecd8');
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.beginPath();
        if (capital) {
          for (let i = 0; i < 10; i += 1) {
            const angle = -Math.PI / 2 + i * Math.PI / 5;
            const radius = i % 2 ? r * 0.45 : r;
            const px = x + Math.cos(angle) * radius; const py = y + Math.sin(angle) * radius;
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.closePath();
        } else {
          ctx.rect(x - r * 0.8, y - r * 0.8, r * 1.6, r * 1.6);
        }
        ctx.fillStyle = colour;
        ctx.fill();
        ctx.lineWidth = 1.4;
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.9)';
        ctx.stroke();
        if (capital) {
          ctx.beginPath();
          ctx.arc(x, y, r * 1.7, 0, Math.PI * 2);
          ctx.lineWidth = 1.2;
          ctx.strokeStyle = colour;
          ctx.stroke();
        }
        const size = Math.max(10, Math.min(24, (capital ? 14 : 12) * zoom * 1.1));
        ctx.font = `${capital ? 700 : 600} ${size}px Inter, system-ui, sans-serif`;
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.lineWidth = Math.max(3, size * 0.28);
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.85)';
        ctx.strokeText(city.name, x + r * 2 + 3, y);
        ctx.fillStyle = colour;
        ctx.fillText(city.name, x + r * 2 + 3, y);
        ctx.restore();
      }


      function drawRoad(ctx, road, options = {}) {
        const points = road.points || [];
        if (points.length < 2 && !options.active) return;
        const width = Math.max(1.2, 2.4 * inkZoom() * 0.6);
        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.6)';
        ctx.lineWidth = width + 2;
        ctx.stroke();
        const kind = options.active ? state.lastRoadClass : road.road_class;
        const sea = road.road_class === 'sea_lane'
          || (options.active && state.lastRoadClass === 'sea_lane');
        ctx.strokeStyle = options.selected ? '#ffd27a' : options.active
          ? (sea ? '#a9dcec' : '#f3dcc0') : (sea ? '#7fc4dc' : '#c9a27a');
        if (RAIL_KINDS.includes(kind)) {
          // A railway: its line, and ties across it.
          ctx.lineWidth = width * 0.6;
          ctx.stroke();
          ctx.lineCap = 'butt';
          ctx.lineWidth = width * 2.6;
          ctx.setLineDash([width * 0.6, width * 2.4]);
          ctx.stroke();
        } else {
          ctx.lineWidth = kind === 'royal' ? width * 1.4 : kind === 'footpath' ? width * 0.7 : width;
          ctx.setLineDash(options.active ? [4, 4]
            : kind === 'footpath' ? [1, 4] : kind === 'old' ? [10, 8] : [8, 5]);
          ctx.stroke();
        }
        ctx.setLineDash([]);
        ctx.restore();
      }


      function draw() {
        const canvas = node('world-canvas-canvas');
        const ctx = canvas?.getContext?.('2d');
        if (!canvas || !ctx) return;
        actions.ensureSurface();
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
        ctx.fillStyle = '#0b1526';
        ctx.fillRect(0, 0, width, height);
        const [ox, oy] = canvasToScreen(state.view, 0, 0);
        const drawWidth = state.width * state.view.zoom;
        const drawHeight = state.height * state.view.zoom;
        ctx.imageSmoothingEnabled = state.view.zoom < 3;
        if (state.surface) {
          ctx.drawImage(state.surface, ox, oy, drawWidth, drawHeight);
        }
        if (state.surface && !state.hd) {
          // The seam: a sliver of the far side on each edge says the
          // canvas wraps, which is the one thing a rectangle cannot say.
          const sliver = Math.min(drawWidth, 24);
          ctx.globalAlpha = 0.35;
          ctx.drawImage(state.surface, 0, 0, sliver / state.view.zoom, state.height,
            ox + drawWidth, oy, sliver, drawHeight);
          ctx.drawImage(state.surface,
            state.width - sliver / state.view.zoom, 0, sliver / state.view.zoom,
            state.height, ox - sliver, oy, sliver, drawHeight);
          ctx.globalAlpha = 1;
        }
        if (state.trace && !state.traceHidden && state.traceOpacity > 0) {
          ctx.save();
          ctx.globalAlpha = state.traceOpacity;
          try { ctx.drawImage(state.trace, ox, oy, drawWidth, drawHeight); } catch (_error) { /* not decodable */ }
          ctx.restore();
        }
        if ((state.cover || state.regions.length) && !state.hd) {
          if (!state.coverSurface) actions.rebuildCover();
          if (state.coverSurface) ctx.drawImage(state.coverSurface, ox, oy, drawWidth, drawHeight);
        }
        if (state.biomes && !state.hd) {
          if (!state.biomeSurface) actions.rebuildBiome();
          if (state.biomeSurface) ctx.drawImage(state.biomeSurface, ox, oy, drawWidth, drawHeight);
        }
        if (!state.traceHidden && !state.dismissedPreview) session.coastline?.draw(ctx, ox, oy, drawWidth, drawHeight);
        if (state.showGrid && !state.hd) drawGraticule(ctx, ox, oy, drawWidth, drawHeight);
        if (state.hd) {
          ctx.save();
          ctx.setLineDash([6, 4]);
          ctx.strokeStyle = 'rgba(223,180,95,0.9)';
          ctx.lineWidth = 2;
          ctx.strokeRect(ox + 1, oy + 1, drawWidth - 2, drawHeight - 2);
          ctx.restore();
        }
        actions.drawMinimap();
        actions.syncOutlineControls();
        ctx.strokeStyle = 'rgba(255,255,255,0.4)';
        ctx.lineWidth = 1;
        ctx.strokeRect(ox + 0.5, oy + 0.5, drawWidth, drawHeight);
        state.rivers.forEach((river, index) => drawRiver(ctx, river, {
          selected: state.selected?.kind === 'river' && state.selected.index === index,
        }));
        if (state.activeRiver) drawRiver(ctx, state.activeRiver, { active: true });
        const drawRiverSource = (source, { selected = false, active = false } = {}) => {
          const trace = source?.trace;
          const px = ox + (source.x / state.width) * drawWidth;
          const py = oy + (source.y / state.height) * drawHeight;
          ctx.save();
          if (source.radius_km > 0) {
            const rPx = Math.max(8, Math.min(72, (source.radius_km / 40000) * drawWidth));
            ctx.beginPath();
            ctx.arc(px, py, rPx, 0, Math.PI * 2);
            ctx.fillStyle = 'rgba(72, 178, 240, 0.16)';
            ctx.fill();
            ctx.setLineDash([4, 3]);
            ctx.strokeStyle = 'rgba(130, 214, 255, 0.85)';
            ctx.lineWidth = 1.3;
            ctx.stroke();
            ctx.setLineDash([]);
          }
          if (trace?.lakes?.length) {
            ctx.fillStyle = 'rgba(72, 178, 240, 0.45)';
            for (const lake of trace.lakes) {
              for (const pt of (lake.points || [])) {
                const lx = ox + ((pt[0] + 180) / 360) * drawWidth;
                const ly = oy + ((90 - pt[1]) / 180) * drawHeight;
                ctx.beginPath();
                ctx.arc(lx, ly, 3.0, 0, Math.PI * 2);
                ctx.fill();
              }
            }
          }
          const pts = trace?.norm_spline_points || [];
          if (pts.length >= 2) {
            const bands = Math.min(5, Math.max(1, Math.floor(pts.length / 2)));
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            for (let b = 0; b < bands; b += 1) {
              const i0 = Math.floor((b * (pts.length - 1)) / bands);
              const i1 = Math.min(pts.length - 1, Math.ceil(((b + 1) * (pts.length - 1)) / bands));
              const wIdx = Math.min((trace.widths?.length || 1) - 1, Math.floor(((b + 0.5) / bands) * (trace.widths?.length || 1)));
              const wPx = trace.widths?.length ? Number(trace.widths[wIdx]) : (1.6 + b * 0.7);
              ctx.beginPath();
              for (let i = i0; i <= i1; i += 1) {
                const sx = ox + pts[i][0] * drawWidth;
                const sy = oy + pts[i][1] * drawHeight;
                if (i === i0) ctx.moveTo(sx, sy);
                else ctx.lineTo(sx, sy);
              }
              ctx.strokeStyle = 'rgba(10, 22, 34, 0.65)';
              ctx.lineWidth = wPx + 2.0;
              ctx.stroke();
              ctx.strokeStyle = selected || active ? '#9ee6ff' : '#4cc3f7';
              ctx.lineWidth = wPx;
              ctx.stroke();
            }
          }
          ctx.beginPath();
          ctx.arc(px, py, selected || active ? 6 : 4.5, 0, Math.PI * 2);
          ctx.fillStyle = selected || active ? '#f5c451' : '#7dd8ff';
          ctx.fill();
          ctx.strokeStyle = '#0d1b2a';
          ctx.lineWidth = 1.8;
          ctx.stroke();
          ctx.restore();
        };
        (state.riverSources || []).forEach((src, index) => drawRiverSource(src, {
          selected: state.selected?.kind === 'source' && state.selected.index === index,
        }));
        if (state.activeSource) drawRiverSource(state.activeSource, { active: true });
        state.outlines.forEach((outline, index) => drawOutline(ctx, outline, {
          selected: state.selected?.kind === 'outline' && state.selected.index === index }));
        if (state.activeOutline) drawOutline(ctx, state.activeOutline, { active: true });
        if (state.tool === 'range' || state.selected?.kind === 'range') {
          state.ranges.forEach((range, index) => {
            if (state.tool === 'range' || state.selected?.index === index) {
              drawRange(ctx, range, { selected: state.selected?.kind === 'range' && state.selected.index === index });
            }
          });
        }
        if (state.activeRange) drawRangeDraft(ctx, state.activeRange);
        if (!state.hd && (state.tool === 'region' || COVER_TOOL_IDS.includes(state.tool) || state.selected?.kind === 'region')) {
          state.regions.forEach((region, index) => drawRegion(ctx, region, {
            selected: state.selected?.kind === 'region' && state.selected.index === index }));
        }
        if (state.activeRegion) drawRegion(ctx, state.activeRegion, { active: true });
        if (!state.hd) {
          state.roads.forEach((road, index) => drawRoad(ctx, road, {
            selected: state.selected?.kind === 'road' && state.selected.index === index }));
          if (state.activeRoad) drawRoad(ctx, state.activeRoad, { active: true });
          state.realms.forEach((realm, index) => drawRealm(ctx, realm, {
            selected: state.selected?.kind === 'realm' && state.selected.index === index }));
          if (state.activeRealm) drawRealm(ctx, state.activeRealm, { active: true });
          state.cities.forEach((city, index) => drawCity(ctx, city,
            state.selected?.kind === 'city' && state.selected.index === index));
        }
        state.labels.forEach((label, index) => drawLabel(ctx, label,
          state.selected?.kind === 'label' && state.selected.index === index));
        const editable = actions.editableSelection();
        if (editable) drawHandles(ctx, editable);
        if (state.pointer && (PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool))) {
          const [px, py] = canvasToScreen(state.view, state.pointer[0], state.pointer[1]);
          ctx.beginPath();
          ctx.arc(px, py, Math.max(2, state.radius * state.view.zoom), 0, Math.PI * 2);
          ctx.strokeStyle = state.tool === 'water' || state.tool === 'lower'
            ? 'rgba(142,197,255,0.9)' : 'rgba(255,255,255,0.85)';
          ctx.lineWidth = 1.5;
          ctx.stroke();
          // Where Mirror paints the same stroke again: fainter, dashed rings.
          const twins = actions.mirrorPoints?.(state.pointer) || [];
          if (twins.length) {
            ctx.save();
            ctx.setLineDash([5, 4]);
            ctx.globalAlpha = 0.7;
            for (const [mx, my] of twins) {
              const [qx, qy] = canvasToScreen(state.view, mx, my);
              ctx.beginPath();
              ctx.arc(qx, qy, Math.max(2, state.radius * state.view.zoom), 0, Math.PI * 2);
              ctx.stroke();
            }
            ctx.restore();
          }
        }
        actions.drawGeographyMarker(ctx);
        actions.syncControls();
      }


      function drawHandles(ctx, editable) {
        const { row, closed } = editable;
        const points = row.points;
        ctx.save();
        ctx.lineWidth = 1.5;
        const count = closed ? points.length : points.length - 1;
        for (let i = 0; i < count; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = canvasToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) <= MIDPOINT_PX * 4) continue;
          ctx.beginPath();
          ctx.arc((ax + bx) / 2, (ay + by) / 2, 3.5, 0, Math.PI * 2);
          ctx.fillStyle = 'rgba(6, 14, 28, 0.9)';
          ctx.fill();
          ctx.strokeStyle = '#ffd27a';
          ctx.stroke();
        }
        points.forEach((point) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          ctx.fillStyle = '#ffd27a';
          ctx.strokeStyle = '#06101c';
          ctx.beginPath();
          ctx.rect(x - 4, y - 4, 8, 8);
          ctx.fill();
          ctx.stroke();
        });
        ctx.restore();
      }


      function drawRange(ctx, range, options = {}) {
        const points = range.points || [];
        if (points.length < 2) return;
        ctx.save();
        ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.55)';
        ctx.lineWidth = 3.2;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a' : 'rgba(242, 220, 180, 0.8)';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([7, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }


      function drawRegion(ctx, region, options = {}) {
        const points = region.points || [];
        if (points.length < 2) return;
        const colour = COVER_COLOURS[region.cover] || [200, 200, 200];
        ctx.save();
        ctx.beginPath();
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        if (!options.active) ctx.closePath();
        if (options.active && points.length >= 3) {
          ctx.fillStyle = `rgba(${colour[0]}, ${colour[1]}, ${colour[2]}, 0.25)`;
          ctx.fill();
        }
        ctx.lineJoin = 'round';
        ctx.strokeStyle = 'rgba(6, 14, 28, 0.6)';
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.strokeStyle = options.selected ? '#ffd27a' : `rgb(${colour[0]}, ${colour[1]}, ${colour[2]})`;
        ctx.lineWidth = 1.5;
        ctx.setLineDash(options.active ? [5, 4] : [8, 5]);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.restore();
      }
      return {
        stageSize, fit, followStage, setZoom, requestDraw, drawGraticule, drawRiver, drawOutline,
        drawRangeDraft, labelFont, drawLabel, drawRealm, drawCity, drawRoad, draw, drawHandles,
        drawRange, drawRegion,
      };
    }
    return { create };
}));
