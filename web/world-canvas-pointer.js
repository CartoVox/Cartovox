/* Per-editor pointer actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasPointer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function pointerModule() {
    'use strict';
    const {
      COVER_NONE, COVER_TOOLS, COVER_TOOL_IDS, PAINT_TOOLS, RANGE_SNAP_PX, TOOLS,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { canvasToScreen, screenToCanvas, wrapX, zoomAt } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const { stamp, strokeSegment } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-brushes.js') : globalThis.AtlasWorldCanvasBrushes;
    const { stampCover } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    const { rangeSnapPoint, sprinkleIslands } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    function create(environment) {
      const { actions, context, node, session, state } = environment;


      function onPointerDown(event) {
        if (!state.open) return;
        actions.syncModifiers(event);
        if (event.target?.closest?.('#coast-detect-panel')) return;
        if (event.target?.closest?.('#world-canvas-label-editor')) return;
        /* preventDefault below stops the browser focusing the stage, so a
           select or slider used a moment ago would still own Enter and the
           keys. Take focus deliberately. */
        if (!event.target?.closest?.('input, select, textarea, button')) {
          node('world-canvas-stage')?.focus?.({ preventScroll: true });
        }
        const [sx, sy] = actions.pointerPosition(event);
        if (state.labelEditor && !actions.panning(event)) {
          // A click outside the open editor puts it away first.
          actions.closeLabelEditor();
          actions.requestDraw();
          return;
        }
        // Ctrl (or Cmd) + Space + drag zooms about the press point, as in
        // Krita; Space alone, the middle or right button, or the Pan tool pan.
        if (state.spaceHeld && (event.ctrlKey || event.metaKey) && event.button === 0) {
          state.drag = { kind: 'zoom', startY: sy, anchorX: sx, anchorY: sy,
            zoom: state.view.zoom };
          event.preventDefault?.();
          return;
        }
        if (actions.panning(event)) {
          state.drag = { kind: 'pan', startX: sx, startY: sy,
            originX: state.view.x, originY: state.view.y };
          event.preventDefault?.();
          return;
        }
        // Shift + drag resizes the brush, as in Krita: the ring stays where
        // the press began and grows or shrinks with the drag.
        if (event.shiftKey && event.button === 0
            && (PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool)
              || state.tool === 'biome' || state.tool === 'islands')) {
          state.drag = { kind: 'resize', startX: sx, radius: state.radius,
            anchor: screenToCanvas(state.view, sx, sy) };
          state.pointer = state.drag.anchor;
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (event.button !== 0) return;
        const point = screenToCanvas(state.view, sx, sy);
        if (session.coastline?.sample(point[0], point[1])) {
          if (Number.isInteger(event.pointerId)) node('world-canvas-stage')?.setPointerCapture?.(event.pointerId);
          event.preventDefault?.(); return;
        }
        if (!TOOLS[state.tool]) return;
        if (COVER_TOOL_IDS.includes(state.tool)) {
          if (state.hd) return;
          actions.pushHistory();
          actions.ensureCover();
          const value = state.tool === 'uncover' ? COVER_NONE : COVER_TOOLS.indexOf(state.tool);
          const rect = stampCover(state.cover, actions.shownField(), state.width, state.height,
            point[0], point[1], state.radius, value, actions.wrapsEdges());
          state.drag = { kind: 'cover', last: point, value, changed: Boolean(rect) };
          if (rect) actions.rebuildCover();
          state.pointer = point;
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'biome') {
          if (state.hd) return;
          actions.pushHistory();
          actions.ensureBiomes();
          const value = state.biomeId;
          const rect = stampCover(state.biomes, actions.shownField(), state.width, state.height,
            point[0], point[1], state.radius, value, actions.wrapsEdges());
          state.drag = { kind: 'biome', last: point, value, changed: Boolean(rect) };
          if (rect) actions.rebuildBiome();
          state.pointer = point;
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.hd && ['realm', 'road', 'city', 'region'].includes(state.tool)) {
          actions.notice('Fold the finer patch back first: borders, cities, roads and cover regions are drawn on the whole world.');
          return;
        }
        const editable = actions.editableSelection();
        if (editable) {
          const vertex = actions.vertexHit(editable.row.points, sx, sy);
          if (vertex >= 0) {
            state.drag = { kind: 'vertex', editable, vertex, moved: false,
              before: actions.vectorBounds(editable.kind, editable.row) };
            event.preventDefault?.();
            return;
          }
          const segment = actions.midpointHit(editable.row.points, sx, sy, editable.closed);
          if (segment >= 0) {
            actions.pushHistory();
            const before = actions.vectorBounds(editable.kind, editable.row);
            editable.row.points.splice(segment + 1, 0, actions.canvasPoint(point[0], point[1]));
            state.drag = { kind: 'vertex', editable, vertex: segment + 1, moved: true, before };
            event.preventDefault?.();
            actions.requestDraw();
            return;
          }
          if (event.shiftKey && !editable.closed) {
            actions.extendVector(editable, point);
            event.preventDefault?.();
            return;
          }
          if (editable.hit(sx, sy) === editable.index) {
            state.drag = { kind: 'moveVector', editable, startX: sx, startY: sy, moved: false,
              origin: editable.row.points.map(row => [row[0], row[1]]),
              before: actions.vectorBounds(editable.kind, editable.row) };
            event.preventDefault?.();
            return;
          }
        }
        if (state.tool === 'region') {
          if (state.activeRegion) {
            const first = state.activeRegion.points[0];
            const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
            if (state.activeRegion.points.length >= 3 && Math.hypot(sx - fx, sy - fy) <= 8) {
              actions.finishRegion();
              event.preventDefault?.();
              return;
            }
            state.activeRegion.points.push(point);
          } else {
            const hit = actions.regionAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'region', index: hit };
              actions.requestDraw();
              return;
            }
            state.selected = null;
            state.activeRegion = { cover: state.regionCover, points: [point] };
          }
          state.drag = { kind: 'region', lastX: sx, lastY: sy };
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'realm') {
          if (state.activeRealm) {
            const first = state.activeRealm.points[0];
            const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
            if (state.activeRealm.points.length >= 3 && Math.hypot(sx - fx, sy - fy) <= 8) {
              actions.finishRealm();
              event.preventDefault?.();
              return;
            }
            state.activeRealm.points.push(point);
          } else {
            const hit = actions.realmAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'realm', index: hit };
              actions.openEditor({ kind: 'realm', index: hit });
              actions.requestDraw();
              return;
            }
            state.selected = null;
            state.activeRealm = { points: [point] };
          }
          state.drag = { kind: 'realm', lastX: sx, lastY: sy };
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'road') {
          if (state.activeRoad) {
            state.activeRoad.points.push(point);
          } else {
            const hit = actions.roadAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'road', index: hit };
              actions.openEditor({ kind: 'road', index: hit });
              actions.requestDraw();
              return;
            }
            state.selected = null;
            state.activeRoad = { points: [point] };
          }
          state.drag = { kind: 'road', lastX: sx, lastY: sy };
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'city') {
          const hit = actions.cityAt(sx, sy);
          if (hit >= 0) {
            state.selected = { kind: 'city', index: hit };
            state.drag = { kind: 'city', index: hit, startX: sx, startY: sy,
              originX: state.cities[hit].x, originY: state.cities[hit].y, moved: false };
          } else {
            state.selected = null;
            actions.openEditor({ kind: 'city', x: point[0], y: point[1] });
          }
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'source') {
          const hit = actions.sourceAt?.(sx, sy) ?? -1;
          const field = actions.buildSourceField?.();
          if (hit >= 0) {
            state.selected = { kind: 'source', index: hit };
            const src = state.riverSources[hit];
            state.drag = {
              kind: 'source-move', index: hit, startX: sx, startY: sy,
              originX: src.x, originY: src.y, moved: false, field,
            };
          } else {
            state.selected = null;
            const kind = state.sourceKind || 'spring';
            const fresh = {
              id: `canvas_src_${Date.now()}_${(state.riverSources?.length || 0) + 1}`,
              x: point[0], y: point[1], kind,
              regime: state.sourceRegime || 'perennial',
              strength_m3s: Number(state.sourceStrength || 300),
              radius_km: kind === 'spring' ? 0 : 160,
            };
            actions.traceCanvasSource?.(fresh, field);
            state.activeSource = fresh;
            state.drag = { kind: 'source-new', field };
          }
          event.preventDefault?.();
          actions.syncControls?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'river') {
          if (state.activeRiver) {
            state.activeRiver.points.push(point);
          } else {
            const hit = actions.riverAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'river', index: hit };
              actions.requestDraw();
              return;
            }
            state.selected = null;
            state.activeRiver = { points: [point] };
          }
          state.drag = { kind: 'river', lastX: sx, lastY: sy };
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'range') {
          let pressedOn = -1;
          if (state.activeRange) state.activeRange.points.push(point);
          else {
            // A click on a range selects it; a press that drags away from it
            // starts a new range joined to it at that point -- a branch that
            // meets its trunk at full height instead of in a notch.
            pressedOn = actions.rangeAt(sx, sy);
            const snapped = pressedOn >= 0
              ? rangeSnapPoint(state.ranges, point, RANGE_SNAP_PX / state.view.zoom)
              : null;
            state.selected = null;
            state.activeRange = { points: [snapped || point], joinStart: Boolean(snapped) };
          }
          state.drag = { kind: 'range', lastX: sx, lastY: sy, startX: sx, startY: sy,
            pressedOn };
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'islands') {
          actions.pushHistory();
          state.islandSeed = (state.islandSeed * 9301 + 49297) % 233280;
          const brush = actions.islandBrush();
          const rect = sprinkleIslands(state.field, state.width, state.height,
            point[0], point[1], state.radius, state.strength, state.islandSeed + state.strokes, brush);
          state.drag = { kind: 'islands', last: point, changed: Boolean(rect?.changed), brush };
          if (rect) actions.rebuildSurface(rect);
          state.pointer = point;
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'outline') {
          if (state.activeOutline) {
            const first = state.activeOutline.points[0];
            const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
            if (state.activeOutline.points.length >= 3 && Math.hypot(sx - fx, sy - fy) <= 8) {
              actions.finishOutline();
              event.preventDefault?.();
              return;
            }
            if (node('world-canvas-magnetic')?.checked && state.traceEdges) {
              const path = context.tracing.magneticPath(state.traceEdges,
                state.activeOutline.points.at(-1), point, state.width, state.height);
              state.activeOutline.points.push(...path.slice(1));
            } else state.activeOutline.points.push(point);
          } else {
            const hit = actions.outlineAt(sx, sy);
            if (hit >= 0) {
              state.selected = { kind: 'outline', index: hit };
              actions.requestDraw();
              return;
            }
            state.selected = null;
            state.activeOutline = { points: [point] };
          }
          state.drag = { kind: 'outline', lastX: sx, lastY: sy };
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (state.tool === 'label') {
          const hit = actions.labelAt(sx, sy);
          if (hit >= 0) {
            state.selected = { kind: 'label', index: hit };
            state.drag = { kind: 'label', index: hit, startX: sx, startY: sy,
              originX: state.labels[hit].x, originY: state.labels[hit].y, moved: false };
          } else {
            state.selected = null;
            actions.openLabelEditor({ x: point[0], y: point[1] });
          }
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        // Flatten, like the Sculptor's, levels to its Level; Ctrl-click
        // picks that Level off the map instead of painting.
        if (state.tool === 'flatten' && (event.ctrlKey || event.metaKey)) {
          actions.setFlattenLevel(actions.sampleHeight(point[0], point[1]));
          event.preventDefault?.();
          return;
        }
        actions.pushHistory();
        state.drag = {
          kind: 'paint', last: point, changed: false,
          target: state.flattenFromStart
            ? actions.sampleHeight(point[0], point[1]) : state.flattenLevel,
          // Fixed for the stroke: letting go of Alt half-way through must
          // not turn the rest of a Water stroke back into Land.
          tool: actions.effectiveTool(),
        };
        const rect = stamp(state.field, state.width, state.height,
          actions.brushAt(point[0], point[1]));
        state.drag.changed = rect.changed;
        actions.rebuildSurface(rect);
        // Mirror: the same dab reflected, in the same undo step.
        for (const [mx, my] of actions.mirrorPoints(point)) {
          const twin = stamp(state.field, state.width, state.height, actions.brushAt(mx, my));
          state.drag.changed = state.drag.changed || twin.changed;
          actions.rebuildSurface(twin);
        }
        state.pointer = point;
        event.preventDefault?.();
        actions.requestDraw();
      }


      function onPointerMove(event) {
        const coastPoint = screenToCanvas(state.view, ...actions.pointerPosition(event));
        if (session.coastline?.move(coastPoint[0], coastPoint[1])) return;
        if (!state.open) return;
        actions.syncModifiers(event);
        const [sx, sy] = actions.pointerPosition(event);
        state.pointer = screenToCanvas(state.view, sx, sy);
        if (!state.drag) {
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'pan') {
          state.view = { ...state.view,
            x: state.drag.originX + (sx - state.drag.startX),
            y: state.drag.originY + (sy - state.drag.startY) };
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'zoom') {
          // Drag up to zoom in, down to zoom out.
          const target = state.drag.zoom * Math.exp(-(sy - state.drag.startY) / 160);
          state.view = zoomAt(state.view, target / (state.view.zoom || 1),
            state.drag.anchorX, state.drag.anchorY);
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'resize') {
          actions.setRadius(state.drag.radius * Math.pow(2, (sx - state.drag.startX) / 120));
          state.pointer = state.drag.anchor;
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'river') {
          if (state.activeRiver
              && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 3) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            state.activeRiver.points.push(state.pointer);
          }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'range') {
          if (state.activeRange
              && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 4) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            state.activeRange.points.push(state.pointer);
          }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'islands') {
          const [lx, ly] = state.drag.last;
          if (Math.hypot(state.pointer[0] - lx, state.pointer[1] - ly) >= state.radius * 0.8) {
            state.islandSeed = (state.islandSeed * 9301 + 49297) % 233280;
            const rect = sprinkleIslands(state.field, state.width, state.height,
              state.pointer[0], state.pointer[1], state.radius, state.strength, state.islandSeed + state.strokes,
              state.drag.brush);
            state.drag.last = state.pointer;
            if (rect) { state.drag.changed = state.drag.changed || rect.changed; actions.rebuildSurface(rect); }
          }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'outline') {
          if (state.activeOutline
              && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 3) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            state.activeOutline.points.push(state.pointer);
          }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'cover') {
          const value = state.drag.value;
          const [lx, ly] = state.drag.last;
          const steps = Math.max(1, Math.ceil(Math.hypot(state.pointer[0] - lx, state.pointer[1] - ly) / Math.max(1, state.radius * 0.35)));
          let changed = false;
          for (let i = 1; i <= steps; i += 1) {
            const t = i / steps;
            const rect = stampCover(state.cover, actions.shownField(), state.width, state.height,
              lx + (state.pointer[0] - lx) * t, ly + (state.pointer[1] - ly) * t,
              state.radius, value, actions.wrapsEdges());
            changed = changed || Boolean(rect);
          }
          state.drag.last = state.pointer;
          if (changed) { state.drag.changed = true; actions.rebuildCover(); }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'biome') {
          const value = state.drag.value;
          const [lx, ly] = state.drag.last;
          const steps = Math.max(1, Math.ceil(Math.hypot(state.pointer[0] - lx, state.pointer[1] - ly) / Math.max(1, state.radius * 0.35)));
          let changed = false;
          for (let i = 1; i <= steps; i += 1) {
            const t = i / steps;
            const rect = stampCover(state.biomes, actions.shownField(), state.width, state.height,
              lx + (state.pointer[0] - lx) * t, ly + (state.pointer[1] - ly) * t,
              state.radius, value, actions.wrapsEdges());
            changed = changed || Boolean(rect);
          }
          state.drag.last = state.pointer;
          if (changed) { state.drag.changed = true; actions.rebuildBiome(); }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'vertex') {
          const { editable, vertex } = state.drag;
          if (!state.drag.moved) { actions.pushHistory(); state.drag.moved = true; }
          editable.row.points[vertex] = actions.canvasPoint(state.pointer[0], state.pointer[1]);
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'moveVector') {
          if (!state.drag.moved && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) { actions.pushHistory(); state.drag.moved = true; }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          const { editable } = state.drag;
          editable.row.points = state.drag.origin.map(point => actions.canvasPoint(point[0] + dx, point[1] + dy));
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'realm' || state.drag.kind === 'road' || state.drag.kind === 'region') {
          const active = state.drag.kind === 'realm' ? state.activeRealm
            : state.drag.kind === 'road' ? state.activeRoad : state.activeRegion;
          if (active && Math.hypot(sx - state.drag.lastX, sy - state.drag.lastY) >= 3) {
            state.drag.lastX = sx;
            state.drag.lastY = sy;
            active.points.push(state.pointer);
          }
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'source-new' && state.activeSource) {
          state.activeSource.x = state.pointer[0];
          state.activeSource.y = state.pointer[1];
          actions.traceCanvasSource?.(state.activeSource, state.drag.field);
          actions.syncControls?.();
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'source-move') {
          const src = state.riverSources?.[state.drag.index];
          if (!src) return;
          if (!state.drag.moved && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) {
            actions.pushHistory();
            state.drag.moved = true;
          }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          src.x = Math.round(wrapX(state.drag.originX + dx, state.width) * 100) / 100;
          src.y = Math.round(Math.min(state.height, Math.max(0, state.drag.originY + dy)) * 100) / 100;
          actions.traceCanvasSource?.(src, state.drag.field);
          actions.syncControls?.();
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'city') {
          const city = state.cities[state.drag.index];
          if (!city) return;
          if (!state.drag.moved
              && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) {
            actions.pushHistory();
            state.drag.moved = true;
          }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          city.x = Math.round(wrapX(state.drag.originX + dx, state.width) * 100) / 100;
          city.y = Math.round(Math.min(state.height, Math.max(0, state.drag.originY + dy)) * 100) / 100;
          actions.requestDraw();
          return;
        }
        if (state.drag.kind === 'label') {
          const label = state.labels[state.drag.index];
          if (!label) return;
          if (!state.drag.moved
              && Math.hypot(sx - state.drag.startX, sy - state.drag.startY) < 3) return;
          if (!state.drag.moved) {
            actions.pushHistory();
            state.drag.moved = true;
          }
          const dx = (sx - state.drag.startX) / state.view.zoom;
          const dy = (sy - state.drag.startY) / state.view.zoom;
          label.x = Math.round(wrapX(state.drag.originX + dx, state.width) * 100) / 100;
          label.y = Math.round(Math.min(state.height, Math.max(0, state.drag.originY + dy)) * 100) / 100;
          actions.requestDraw();
          return;
        }
        const rect = strokeSegment(state.field, state.width, state.height,
          state.drag.last, state.pointer, actions.brushAt(0, 0));
        if (rect) {
          state.drag.changed = state.drag.changed || rect.changed;
          actions.rebuildSurface(rect);
        }
        const from = actions.mirrorPoints(state.drag.last);
        actions.mirrorPoints(state.pointer).forEach((to, index) => {
          const twin = strokeSegment(state.field, state.width, state.height,
            from[index], to, actions.brushAt(0, 0));
          if (twin) {
            state.drag.changed = state.drag.changed || twin.changed;
            actions.rebuildSurface(twin);
          }
        });
        state.drag.last = state.pointer;
        actions.requestDraw();
      }


      /* A freehand outline that comes back to its own first point closes on
         release, once it has been somewhere: a wiggle around the start is
         not a coast. */
      function outlineEndsMeet() {
        const points = state.activeOutline?.points;
        if (!points || points.length < 3) return false;
        const [fx, fy] = canvasToScreen(state.view, points[0][0], points[0][1]);
        const [lx, ly] = canvasToScreen(state.view, points[points.length - 1][0], points[points.length - 1][1]);
        if (Math.hypot(lx - fx, ly - fy) > 8) return false;
        return points.some((point) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          return Math.hypot(x - fx, y - fy) >= 24;
        });
      }


      function onPointerUp() {
        session.coastline?.endStroke();
        if ((state.drag?.kind === 'vertex' || state.drag?.kind === 'moveVector') && state.drag.moved) {
          const { editable, before } = state.drag;
          state.drag = null;
          actions.afterVectorChange(editable.kind, editable.row, before);
          return;
        }
        if (state.drag?.kind === 'region' && state.activeRegion && state.activeRegion.points.length >= 3) {
          const points = state.activeRegion.points;
          const [fx, fy] = canvasToScreen(state.view, points[0][0], points[0][1]);
          const [lx, ly] = canvasToScreen(state.view, points[points.length - 1][0], points[points.length - 1][1]);
          const spans = points.some((point) => {
            const [x, y] = canvasToScreen(state.view, point[0], point[1]);
            return Math.hypot(x - fx, y - fy) >= 24;
          });
          if (Math.hypot(lx - fx, ly - fy) <= 8 && spans) {
            state.drag = null;
            actions.finishRegion();
            return;
          }
        }
        if (state.drag?.kind === 'outline' && outlineEndsMeet()) {
          state.drag = null;
          actions.finishOutline();
          return;
        }
        if (state.drag?.kind === 'range' && state.drag.pressedOn >= 0
            && state.activeRange?.points.length === 1
            && Math.hypot(state.drag.lastX - state.drag.startX,
              state.drag.lastY - state.drag.startY) < 4) {
          // It was a click on a range, not the start of a branch.
          const index = state.drag.pressedOn;
          state.activeRange = null;
          state.drag = null;
          state.selected = { kind: 'range', index };
          actions.requestDraw();
          return;
        }
        if (state.drag?.kind === 'source-new') {
          const fresh = state.activeSource;
          state.activeSource = null;
          if (fresh?.trace?.on_land) {
            actions.pushHistory();
            state.riverSources.push(fresh);
            state.tools.add('source');
            state.selected = { kind: 'source', index: state.riverSources.length - 1 };
            actions.scheduleDraft();
          }
          actions.syncControls?.();
          actions.requestDraw();
        }
        if (state.drag?.kind === 'source-move') {
          if (state.drag.moved) actions.scheduleDraft();
          actions.syncControls?.();
        }
        if (state.drag?.kind === 'label') {
          if (state.drag.moved) actions.scheduleDraft();
          else actions.openLabelEditor({ index: state.drag.index });
        }
        if (state.drag?.kind === 'city') {
          if (state.drag.moved) actions.scheduleDraft();
          else actions.openEditor({ kind: 'city', index: state.drag.index });
        }
        if (state.drag?.kind === 'cover') {
          if (state.drag.changed) {
            state.strokes += 1;
            state.tools.add(state.tool);
            actions.scheduleDraft();
          } else {
            state.history.pop();
          }
        }
        if (state.drag?.kind === 'islands') {
          if (state.drag.changed) {
            state.strokes += 1;
            state.tools.add('islands');
            actions.scheduleDraft();
          } else {
            state.history.pop();
          }
        }
        if (state.drag?.kind === 'paint') {
          if (state.drag.changed) {
            state.strokes += 1;
            state.tools.add(state.tool);
            actions.scheduleDraft();
          } else {
            // Nothing moved: do not spend an undo step on it.
            state.history.pop();
          }
        }
        state.drag = null;
        actions.requestDraw();
        if (['activeRiver', 'activeOutline', 'activeRealm', 'activeRoad', 'activeRange', 'activeRegion'].some(key => state[key])) {
          actions.scheduleDraft();
        }
      }


      function onPointerLeave() {
        state.pointer = null;
        onPointerUp();
      }


      function onWheel(event) {
        if (!state.open) return;
        if (event.target?.closest?.('#coast-detect-panel')) return;
        event.preventDefault?.();
        const [sx, sy] = actions.pointerPosition(event);
        actions.setZoom(event.deltaY < 0 ? 1.18 : 1 / 1.18, sx, sy);
      }


      function onDoubleClick(event) {
        if (!state.open) return;
        if (event.target?.closest?.('#coast-detect-panel')) return;
        event.preventDefault?.();
        const editable = actions.editableSelection();
        if (editable) {
          const [sx, sy] = actions.pointerPosition(event);
          const vertex = actions.vertexHit(editable.row.points, sx, sy);
          if (vertex >= 0) { actions.removeVertex(editable, vertex); return; }
        }
        if (state.tool === 'region' && state.activeRegion) {
          if (state.activeRegion.points.length > 3) state.activeRegion.points.pop();
          actions.finishRegion();
          return;
        }
        if (state.tool === 'river' && state.activeRiver) {
          // A double-click lands two identical points; drop the extra one.
          if (state.activeRiver.points.length > 2) state.activeRiver.points.pop();
          actions.finishRiver();
          return;
        }
        if (state.tool === 'outline' && state.activeOutline) {
          if (state.activeOutline.points.length > 3) state.activeOutline.points.pop();
          actions.finishOutline();
          return;
        }
        if (state.tool === 'range' && state.activeRange) {
          if (state.activeRange.points.length > 2) state.activeRange.points.pop();
          actions.finishRange();
          return;
        }
        if (state.tool === 'realm' && state.activeRealm) {
          if (state.activeRealm.points.length > 3) state.activeRealm.points.pop();
          actions.finishRealm();
          return;
        }
        if (state.tool === 'road' && state.activeRoad) {
          if (state.activeRoad.points.length > 2) state.activeRoad.points.pop();
          actions.finishRoad();
          return;
        }
        if (state.tool === 'pan') actions.fit();
      }
      return {
        onPointerDown, onPointerMove, outlineEndsMeet, onPointerUp, onPointerLeave, onWheel,
        onDoubleClick,
      };
    }
    return { create };
}));
