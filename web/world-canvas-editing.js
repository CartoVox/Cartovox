/* Per-editor editing actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasEditing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function editingModule() {
    'use strict';
    const {
      COVER_TOOLS, HANDLE_PX, MAX_OUTLINES, MAX_OUTLINE_POINTS, MAX_RANGES, MAX_RANGE_POINTS,
      MAX_REALMS, MAX_REALM_POINTS, MAX_REGIONS, MAX_REGION_POINTS, MAX_RIVERS, MAX_RIVER_POINTS,
      MAX_ROADS, MAX_ROAD_POINTS, MIDPOINT_PX, RANGE_SNAP_PX, REALM_PALETTE, ROAD_RANKS,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const {
      buildRangeLayer, decimatePoints, pointInPolygon, rangeBounds, riverBounds, unionRect,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    const { canvasToGeo, canvasToScreen, screenToCanvas, wrapX } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {
      fillOutlines, raiseRange, rangeSnapPoint, roughenCoasts, weatherField,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { actions, cancel, context, node, schedule, state } = environment;


      function finishRealm() {
        const realm = state.activeRealm;
        state.activeRealm = null;
        if (!realm || realm.points.length < 3 || state.realms.length >= MAX_REALMS) {
          actions.requestDraw();
          return false;
        }
        actions.pushHistory();
        const index = state.realms.length;
        state.realms.push({
          name: `Realm ${index + 1}`,
          colour: REALM_PALETTE[index % REALM_PALETTE.length],
          points: decimatePoints(realm.points, MAX_REALM_POINTS),
        });
        state.tools.add('realm');
        state.selected = { kind: 'realm', index };
        actions.requestDraw();
        actions.scheduleDraft();
        actions.openEditor({ kind: 'realm', index });
        return true;
      }


      function cancelRealm() {
        state.activeRealm = null;
        state.drag = null;
        actions.requestDraw();
      }


      function finishRoad() {
        const road = state.activeRoad;
        state.activeRoad = null;
        if (!road || road.points.length < 2 || state.roads.length >= MAX_ROADS) {
          actions.requestDraw();
          return false;
        }
        actions.pushHistory();
        const points = decimatePoints(road.points, MAX_ROAD_POINTS).map(point => [point[0], point[1]]);
        // An end drawn on a city is the city: it is put on the dot, so the
        // build joins the road to the town the city seats (world/recipe_roads.py).
        [0, points.length - 1].forEach(at => {
          const [sx, sy] = canvasToScreen(state.view, points[at][0], points[at][1]);
          const hit = actions.cityAt(sx, sy);
          if (hit >= 0) points[at] = [state.cities[hit].x, state.cities[hit].y];
        });
        state.roads.push({ points, road_class: ROAD_RANKS.includes(state.lastRoadClass)
          ? state.lastRoadClass : 'spur' });
        state.tools.add('road');
        state.selected = { kind: 'road', index: state.roads.length - 1 };
        actions.requestDraw();
        actions.scheduleDraft();
        // Name it and give it a rank, as the Sculptor's Road tool asks.
        actions.openEditor({ kind: 'road', index: state.roads.length - 1 });
        return true;
      }


      function cancelRoad() {
        state.activeRoad = null;
        state.drag = null;
        actions.requestDraw();
      }


      function finishRiver() {
        const river = state.activeRiver;
        state.activeRiver = null;
        if (!river || river.points.length < 2 || state.rivers.length >= MAX_RIVERS) {
          actions.requestDraw();
          return false;
        }
        actions.pushHistory();
        const points = decimatePoints(river.points, MAX_RIVER_POINTS);
        const row = { points };
        state.rivers.push(row);
        state.tools.add('river');
        state.selected = { kind: 'river', index: state.rivers.length - 1 };
        // The valley is carved into the picture, so the river can be moved
        // later and the ground beneath its old bed is still there.
        actions.rebuildSurface(riverBounds(row, state.height));
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function finishOutline() {
        const outline = state.activeOutline;
        state.activeOutline = null;
        if (!outline || outline.points.length < 3 || state.outlines.length >= MAX_OUTLINES) {
          actions.requestDraw();
          return false;
        }
        if (node('world-canvas-magnetic')?.checked && state.traceEdges) {
          const path = context.tracing.magneticPath(state.traceEdges, outline.points.at(-1), outline.points[0], state.width, state.height);
          outline.points.push(...path.slice(1, -1));
        }
        actions.pushHistory();
        state.outlines.push({ points: decimatePoints(outline.points, MAX_OUTLINE_POINTS) });
        state.selected = { kind: 'outline', index: state.outlines.length - 1 };
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function cancelOutline() {
        state.activeOutline = null;
        state.drag = null;
        actions.requestDraw();
      }


      function applyOutlines(mode) {
        if (state.activeOutline && state.activeOutline.points.length >= 3) finishOutline();
        if (!state.outlines.length) return false;
        actions.ensureField();
        actions.pushHistory();
        const seed = Number.isInteger(state.starterSeed) ? state.starterSeed : state.strokes + 17;
        // The fill's shore is as soft as the brush's: the same share of the
        // brush that the Land brush spends on its rim, so a filled coast and
        // a painted one meet without a cliff (and its shaded line) between.
        const feather = Math.max(3, Math.min(40,
          state.radius * (1 - state.hardness) * 0.5));
        const rect = fillOutlines(state.field, state.width, state.height,
          state.outlines, mode, seed, feather,
          { exact: state.exactOutline, overwrite: Boolean(state.overwrite?.outline) });
        updateCoasts(state.outlines, mode);
        state.outlines = [];
        state.selected = null;
        state.strokes += 1;
        state.tools.add('outline');
        if (rect) actions.rebuildSurface(rect);
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      /* The outlines just filled with Exact shape, as longitude and
         latitude on the whole canvas (a finer patch's points folded back
         first), with their Overwrite box. */
      function updateCoasts(outlines, mode) {
        const hd = state.hd;
        const width = hd ? hd.parent.width : state.width;
        const height = hd ? hd.parent.height : state.height;
        const whole = point => (hd ? [point[0] / hd.factor + hd.x0, point[1] / hd.factor + hd.y0] : point);
        const overwrite = Boolean(state.overwrite?.outline);
        for (const outline of outlines) {
          const geo = outline.points.map(point => canvasToGeo(...whole(point), width, height));
          const coasts = state.exactCoasts || [];
          // Filling the same outline again changes its shore, including when
          // an earlier land fill is cut back to water.
          const same = coast => {
            const ring = coast.geo;
            if (ring.length !== geo.length) return false;
            const at = ring.findIndex(([x, y]) => x === geo[0][0] && y === geo[0][1]);
            return at >= 0 && [1, -1].some(step => geo.every(([x, y], i) => {
              const point = ring[(at + step * i + ring.length) % ring.length];
              return point[0] === x && point[1] === y;
            }));
          };
          const previous = coasts.find(same);
          const others = coasts.filter(coast => coast !== previous);
          if (!state.exactOutline) {
            state.exactCoasts = others;
          } else if (others.length < MAX_OUTLINES) {
            const coastId = previous?.coastId ?? 1 + Math.max(
              state.strokes, 0, ...coasts.map((coast, index) => coast.coastId ?? index + 1));
            state.exactCoasts = [...others, { coastId, geo, overwrite, ...(mode === 'water' ? { water: true } : {}) }];
          }
        }
      }


      function finishRange() {
        const range = state.activeRange;
        state.activeRange = null;
        if (!range || range.points.length < 2) { actions.requestDraw(); return false; }
        if (state.ranges.length >= MAX_RANGES) {
          actions.notice(t('The canvas holds {count} ranges at most. Delete one to draw another.', { count: MAX_RANGES }));
          actions.requestDraw();
          return false;
        }
        actions.ensureField();
        actions.pushHistory();
        const points = decimatePoints(range.points, MAX_RANGE_POINTS);
        // An end that lands on another range joins it: snapped exactly onto
        // that spine, and not tapered, so the crests meet at full height.
        const tolerance = RANGE_SNAP_PX / (state.view.zoom || 1);
        let joinStart = Boolean(range.joinStart);
        if (!joinStart) {
          const snap = rangeSnapPoint(state.ranges, points[0], tolerance);
          if (snap) { points[0] = snap; joinStart = true; }
        }
        const endSnap = rangeSnapPoint(state.ranges, points[points.length - 1], tolerance);
        if (endSnap) points[points.length - 1] = endSnap;
        const row = {
          points,
          halfWidth: state.radius, strength: state.strength,
          seed: (Number.isInteger(state.starterSeed) ? state.starterSeed : 0) + state.strokes * 13 + 5,
          joinStart,
          joinEnd: Boolean(endSnap),
        };
        state.ranges.push(row);
        if (joinStart || row.joinEnd) {
          actions.notice(joinStart && row.joinEnd ? t('Range joined at both ends.')
            : t('Range joined to the one it touches.'));
        }
        // One more range stamps onto the layer; a change to any range rebuilds it.
        if (!state.rangeLayer || state.rangeLayer.length !== state.width * state.height) {
          state.rangeLayer = new Float32Array(state.width * state.height);
        }
        raiseRange(state.rangeLayer, state.width, state.height, row.points,
          { halfWidth: row.halfWidth, strength: row.strength, seed: row.seed,
            joinStart: row.joinStart, joinEnd: row.joinEnd });
        state.strokes += 1;
        state.tools.add('range');
        // Left unselected, so the next press on it draws a branch rather
        // than dragging one of its points; a click selects it to reshape.
        state.selected = null;
        actions.rebuildSurface(rangeBounds(row, state.height));
        actions.rebuildCover();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      /* Fold every range into the ground itself: from then on the mountains
         are plain terrain every brush edits, and the range vectors are gone.
         Undoable like any stroke. */
      function bakeRanges() {
        if (!state.ranges.length) {
          actions.notice(t('There are no ranges to bake.'));
          actions.requestDraw();
          return false;
        }
        actions.ensureField();
        actions.pushHistory();
        const layer = state.rangeLayer && state.rangeLayer.length === state.field.length
          ? state.rangeLayer : buildRangeLayer(state.ranges, state.width, state.height);
        for (let i = 0; i < state.field.length; i += 1) {
          if (layer[i] > 0) state.field[i] = Math.fround(Math.min(1, state.field[i] + layer[i]));
        }
        const count = state.ranges.length;
        state.ranges = [];
        state.rangeLayer = null;
        state.selected = null;
        state.strokes += 1;
        actions.rebuildSurface();
        actions.rebuildCover();
        actions.notice(count === 1 ? t('1 range baked into the ground: sculpt them like any other terrain.')
          : t('{count} ranges baked into the ground: sculpt them like any other terrain.', { count }));
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      /* The brush sliders reshape a selected range: size is its breadth,
         strength its height. The layer is rebuilt once the slider rests. */
      function reshapeSelectedRange() {
        if (state.selected?.kind !== 'range' || state.tool !== 'range') return false;
        const range = state.ranges[state.selected.index];
        if (!range) return false;
        if (!state.rangeRefresh) actions.pushHistory();
        else cancel(state.rangeRefresh);
        range.halfWidth = state.radius;
        range.strength = state.strength;
        state.rangeRefresh = schedule(() => {
          state.rangeRefresh = null;
          actions.rebuildRangeLayer();
          actions.rebuildSurface(rangeBounds(range, state.height));
          actions.rebuildCover();
          actions.requestDraw();
          actions.scheduleDraft();
        }, 160);
        actions.requestDraw();
        return true;
      }


      /* ---- cover regions ------------------------------------------------ */
      function finishRegion() {
        const region = state.activeRegion;
        state.activeRegion = null;
        if (!region || region.points.length < 3 || state.regions.length >= MAX_REGIONS) {
          if (state.regions.length >= MAX_REGIONS) actions.notice(t('The canvas holds {count} regions at most.', { count: MAX_REGIONS }));
          actions.requestDraw();
          return false;
        }
        actions.pushHistory();
        state.regions.push({ cover: state.regionCover, points: decimatePoints(region.points, MAX_REGION_POINTS) });
        state.tools.add('region');
        state.selected = { kind: 'region', index: state.regions.length - 1 };
        actions.rebuildRegionMask();
        actions.rebuildCover();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function cancelRegion() {
        state.activeRegion = null;
        state.drag = null;
        actions.requestDraw();
      }


      function regionAt(sx, sy) {
        const edge = actions.polylineAt(state.regions, sx, sy, true);
        if (edge >= 0) return edge;
        const [x, y] = screenToCanvas(state.view, sx, sy);
        for (let index = state.regions.length - 1; index >= 0; index -= 1) {
          if (pointInPolygon(x, y, state.regions[index].points, state.hd ? 0 : state.width)) return index;
        }
        return -1;
      }


      function rangeAt(sx, sy) { return actions.polylineAt(state.ranges, sx, sy, false, 9); }


      function setRegionCover(cover) {
        if (!COVER_TOOLS.includes(cover)) return false;
        state.regionCover = cover;
        if (state.selected?.kind === 'region' && state.regions[state.selected.index]
            && state.regions[state.selected.index].cover !== cover) {
          actions.pushHistory();
          state.regions[state.selected.index].cover = cover;
          actions.rebuildRegionMask();
          actions.rebuildCover();
          actions.scheduleDraft();
        }
        actions.requestDraw();
        return true;
      }


      /* ---- reshaping what is drawn ---------------------------------------
         Every vector on the canvas can be picked up again with its own
         tool: drag a point, pull a new one from a midpoint, double-click
         a point to remove it, drag the line to move the whole thing, or
         Shift+click past an end to lengthen a river, range or road. */
      const EDITABLE = Object.freeze({
        outline: { rows: () => state.outlines, closed: true, min: 3, hit: (sx, sy) => actions.outlineAt(sx, sy) },
        river: { rows: () => state.rivers, closed: false, min: 2, hit: (sx, sy) => actions.riverAt(sx, sy) },
        range: { rows: () => state.ranges, closed: false, min: 2, hit: (sx, sy) => rangeAt(sx, sy) },
        realm: { rows: () => state.realms, closed: true, min: 3, hit: (sx, sy) => actions.realmAt(sx, sy) },
        road: { rows: () => state.roads, closed: false, min: 2, hit: (sx, sy) => actions.roadAt(sx, sy) },
        region: { rows: () => state.regions, closed: true, min: 3, hit: (sx, sy) => regionAt(sx, sy) },
      });


      function activeDraftFor(kind) {
        return kind === 'outline' ? state.activeOutline : kind === 'river' ? state.activeRiver
          : kind === 'range' ? state.activeRange : kind === 'realm' ? state.activeRealm
            : kind === 'road' ? state.activeRoad : kind === 'region' ? state.activeRegion : null;
      }


      /* The selected vector, when its tool is in hand and nothing of that
         kind is half drawn. */
      function editableSelection() {
        const selected = state.selected;
        if (!selected || !EDITABLE[selected.kind] || state.tool !== selected.kind) return null;
        if (activeDraftFor(selected.kind)) return null;
        if (state.hd && ['realm', 'road', 'region'].includes(selected.kind)) return null;
        const row = EDITABLE[selected.kind].rows()[selected.index];
        return row ? { kind: selected.kind, index: selected.index, row, ...EDITABLE[selected.kind] } : null;
      }


      function vertexHit(points, sx, sy) {
        let best = -1; let bestDistance = HANDLE_PX;
        points.forEach((point, index) => {
          const [x, y] = canvasToScreen(state.view, point[0], point[1]);
          const distance = Math.hypot(sx - x, sy - y);
          if (distance <= bestDistance) { bestDistance = distance; best = index; }
        });
        return best;
      }


      function midpointHit(points, sx, sy, closed) {
        const count = closed ? points.length : points.length - 1;
        let best = -1; let bestDistance = MIDPOINT_PX;
        for (let i = 0; i < count; i += 1) {
          const next = points[(i + 1) % points.length];
          const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
          const [bx, by] = canvasToScreen(state.view, next[0], next[1]);
          if (Math.hypot(bx - ax, by - ay) <= MIDPOINT_PX * 4) continue;
          const distance = Math.hypot(sx - (ax + bx) / 2, sy - (ay + by) / 2);
          if (distance <= bestDistance) { bestDistance = distance; best = i; }
        }
        return best;
      }


      function canvasPoint(x, y) {
        return [Math.round(wrapX(x, state.width) * 100) / 100,
          Math.round(Math.min(state.height, Math.max(0, y)) * 100) / 100];
      }


      function vectorBounds(kind, row) {
        return kind === 'range' ? rangeBounds(row, state.height)
          : kind === 'river' ? riverBounds(row, state.height) : null;
      }


      /* What a moved or reshaped vector needs redone: a range its layer
         and the ground it covers, a river its valley, a region the cover. */
      function afterVectorChange(kind, row, before) {
        if (kind === 'range') {
          actions.rebuildRangeLayer();
          actions.rebuildSurface(unionRect(before, rangeBounds(row, state.height)));
          actions.rebuildCover();
        } else if (kind === 'river') {
          actions.rebuildSurface(unionRect(before, riverBounds(row, state.height)));
        } else if (kind === 'region') {
          actions.rebuildRegionMask();
          actions.rebuildCover();
        }
        actions.requestDraw();
        actions.scheduleDraft();
      }


      function removeVertex(editable, vertex) {
        const { kind, row, min } = editable;
        if (row.points.length <= min || !row.points[vertex]) return false;
        actions.pushHistory();
        const before = vectorBounds(kind, row);
        row.points.splice(vertex, 1);
        afterVectorChange(kind, row, before);
        return true;
      }


      /* Lengthen an open line from whichever end is nearer the click. */
      function extendVector(editable, point) {
        const { kind, row } = editable;
        if (editable.closed) return false;
        const [sx, sy] = canvasToScreen(state.view, point[0], point[1]);
        const first = row.points[0]; const last = row.points[row.points.length - 1];
        const [fx, fy] = canvasToScreen(state.view, first[0], first[1]);
        const [lx, ly] = canvasToScreen(state.view, last[0], last[1]);
        actions.pushHistory();
        const before = vectorBounds(kind, row);
        if (Math.hypot(sx - fx, sy - fy) < Math.hypot(sx - lx, sy - ly)) row.points.unshift(canvasPoint(point[0], point[1]));
        else row.points.push(canvasPoint(point[0], point[1]));
        afterVectorChange(kind, row, before);
        return true;
      }


      function cancelRange() {
        state.activeRange = null;
        state.drag = null;
        actions.requestDraw();
      }


      function weather() {
        actions.ensureField();
        actions.pushHistory();
        if (!weatherField(state.field, state.width, state.height)) {
          state.history.pop();
          return false;
        }
        state.strokes += 1;
        actions.rebuildSurface();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function clearOutlines() {
        if (!state.outlines.length && !state.activeOutline) return false;
        actions.pushHistory();
        state.outlines = [];
        state.activeOutline = null;
        state.selected = null;
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function roughen() {
        actions.ensureField();
        actions.pushHistory();
        const seed = Math.floor(Math.random() * 1e6);
        if (!roughenCoasts(state.field, state.width, state.height, seed)) {
          state.history.pop();
          return false;
        }
        state.strokes += 1;
        actions.rebuildSurface();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function cancelRiver() {
        state.activeRiver = null;
        state.drag = null;
        actions.requestDraw();
      }


      function deleteSelected() {
        const selected = state.selected;
        if (!selected) return false;
        const rows = selected.kind === 'river' ? state.rivers
          : selected.kind === 'source' ? state.riverSources
          : selected.kind === 'outline' ? state.outlines
            : selected.kind === 'realm' ? state.realms
              : selected.kind === 'city' ? state.cities
                : selected.kind === 'road' ? state.roads
                  : selected.kind === 'range' ? state.ranges
                    : selected.kind === 'region' ? state.regions : state.labels;
        if (!rows[selected.index]) return false;
        actions.pushHistory();
        const [removed] = rows.splice(selected.index, 1);
        state.selected = null;
        actions.closeLabelEditor();
        if (selected.kind === 'range' || selected.kind === 'river' || selected.kind === 'region') {
          afterVectorChange(selected.kind, removed, vectorBounds(selected.kind, removed));
        }
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }
      return {
        finishRealm, cancelRealm, finishRoad, cancelRoad, finishRiver, finishOutline,
        cancelOutline, applyOutlines, finishRange, bakeRanges, reshapeSelectedRange, finishRegion,
        cancelRegion, regionAt, rangeAt, setRegionCover, activeDraftFor, editableSelection,
        vertexHit, midpointHit, canvasPoint, vectorBounds, afterVectorChange, removeVertex,
        extendVector, cancelRange, weather, clearOutlines, roughen, cancelRiver, deleteSelected,
      };
    }
    return { create };
}));
