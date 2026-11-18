/* Per-editor selection actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasSelection = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function selectionModule() {
    'use strict';
    const { canvasToScreen, pointToSegmentDistance, wrapX } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const { pointInPolygon } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    const {
      INVERSE_TOOLS, LABEL_HIT_PX, LAND_LEVEL, RIVER_HIT_PX,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    function create(environment) {
      const { actions, node, session, state } = environment;


      function outlineAt(sx, sy) {
        const threshold = 7;
        for (let index = state.outlines.length - 1; index >= 0; index -= 1) {
          const points = state.outlines[index].points;
          for (let i = 0; i < points.length; i += 1) {
            const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
            const [bx, by] = canvasToScreen(state.view, points[(i + 1) % points.length][0], points[(i + 1) % points.length][1]);
            const dx = bx - ax; const dy = by - ay;
            const len2 = dx * dx + dy * dy || 1;
            const t = Math.max(0, Math.min(1, ((sx - ax) * dx + (sy - ay) * dy) / len2));
            if (Math.hypot(sx - (ax + dx * t), sy - (ay + dy * t)) <= threshold) return index;
          }
        }
        return -1;
      }


      function polylineAt(rows, sx, sy, closed, threshold = 7) {
        for (let index = rows.length - 1; index >= 0; index -= 1) {
          const points = rows[index].points;
          const count = closed ? points.length : points.length - 1;
          for (let i = 0; i < count; i += 1) {
            const [ax, ay] = canvasToScreen(state.view, points[i][0], points[i][1]);
            const next = points[(i + 1) % points.length];
            const [bx, by] = canvasToScreen(state.view, next[0], next[1]);
            const dx = bx - ax; const dy = by - ay;
            const len2 = dx * dx + dy * dy || 1;
            const t = Math.max(0, Math.min(1, ((sx - ax) * dx + (sy - ay) * dy) / len2));
            if (Math.hypot(sx - (ax + dx * t), sy - (ay + dy * t)) <= threshold) return index;
          }
        }
        return -1;
      }


      function realmAt(sx, sy) { return polylineAt(state.realms, sx, sy, true); }

      function roadAt(sx, sy) { return polylineAt(state.roads, sx, sy, false); }


      function cityAt(sx, sy) {
        for (let index = state.cities.length - 1; index >= 0; index -= 1) {
          const city = state.cities[index];
          const [x, y] = canvasToScreen(state.view, city.x, city.y);
          if (Math.hypot(sx - x, sy - y) <= 10) return index;
        }
        return -1;
      }


      function realmContaining(x, y) {
        for (let index = state.realms.length - 1; index >= 0; index -= 1) {
          if (pointInPolygon(x, y, state.realms[index].points, state.hd ? 0 : state.width)) {
            return state.realms[index];
          }
        }
        return null;
      }


      /* ---- painting ------------------------------------------------------ */

      /* Alt is read from every pointer event as well as from the keys. A
         key-up the page never sees -- Alt+Tab, or Windows handing a lone Alt
         to the window's menu -- used to leave Alt "held", and from then on
         Land painted water and Water painted land until Alt was pressed
         again. The pointer event says what is really held. */
      function syncModifiers(event) {
        if (typeof event?.altKey !== 'boolean' || event.altKey === state.altHeld) return;
        state.altHeld = event.altKey;
        actions.requestDraw();
      }


      /** The tool a stroke really uses: Alt inverts the ones with an opposite. */
      function effectiveTool() {
        return state.altHeld && INVERSE_TOOLS[state.tool]
          ? INVERSE_TOOLS[state.tool] : state.tool;
      }


      /* One Islands stroke: the ground as it began and the mass the stroke
         has laid so far, in buffers reused from stroke to stroke. */
      function islandBrush() {
        const size = state.width * state.height;
        if (state.islandBase?.length !== size) {
          state.islandBase = new Float32Array(size);
          state.islandMass = new Float32Array(size);
        }
        state.islandBase.set(state.field);
        state.islandMass.fill(0);
        return {
          base: state.islandBase, mass: state.islandMass, rough: state.rough,
          wrap: wrapsEdges(), overwrite: overwrites('islands'),
          noiseSeed: (Number.isInteger(state.starterSeed) ? state.starterSeed : 0) + state.strokes * 131 + 29,
        };
      }


      /* Painting carries across the east-west seam only when the author
         asks for it: most people draw a flat map, and a brush near the
         left edge leaving land on the right one read as a bug. An HD region
         is a window onto the world, so it never wraps. */
      function wrapsEdges() {
        return Boolean(state.wrapEdges) && !state.hd;
      }


      /* Where a stroke is painted again with Mirror on: the point reflected
         across the middle meridian (x), the equator (y), or both. */
      function mirrorPoints(point) {
        if (!point || !state.mirror || state.mirror === 'off') return [];
        const [x, y] = point;
        const across = [x, state.width - x];
        const down = [y, state.height - y];
        const out = [];
        if (state.mirror.includes('x')) out.push([across[1], y]);
        if (state.mirror.includes('y')) out.push([x, down[1]]);
        if (state.mirror === 'xy') out.push([across[1], down[1]]);
        return out;
      }


      /* Whether a tool's Overwrite box is ticked. The box belongs to the
         tool in hand, so Alt turning Land into Water keeps Land's answer. */
      function overwrites(tool = state.tool) {
        return Boolean(state.overwrite?.[tool]);
      }


      function brushAt(x, y) {
        return {
          tool: state.drag?.tool || effectiveTool(),
          x, y,
          radius: state.radius,
          strength: state.strength,
          hardness: state.hardness,
          target: state.drag?.target ?? LAND_LEVEL,
          wrap: wrapsEdges(),
          affect: state.affect,
          keepCoast: state.keepCoast,
          overwrite: overwrites(),
          rough: (state.drag?.tool || effectiveTool()) === 'flatten' ? 0 : state.rough,
          // Anchored to the canvas and the stroke count, so one stroke's
          // dabs share one ragged edge and the next stroke differs.
          seed: (Number.isInteger(state.starterSeed) ? state.starterSeed : 0) + 17,
        };
      }


      function pointerPosition(event) {
        const stage = node('world-canvas-stage');
        const rect = stage?.getBoundingClientRect?.() || { left: 0, top: 0 };
        return [event.clientX - rect.left, event.clientY - rect.top];
      }


      function panning(event) {
        return (state.tool === 'pan' && !session.coastline?.state.marking) || event.button === 1 || event.button === 2
          || state.spaceHeld;
      }


      function sampleHeight(x, y) {
        const shown = actions.shownField();
        const column = wrapX(Math.floor(x), state.width);
        const row = Math.min(state.height - 1, Math.max(0, Math.floor(y)));
        return shown[row * state.width + column];
      }


      function riverAt(sx, sy) {
        let best = -1;
        let bestDistance = RIVER_HIT_PX;
        state.rivers.forEach((river, index) => {
          const points = river.points;
          for (let i = 1; i < points.length; i += 1) {
            const [ax, ay] = canvasToScreen(state.view, points[i - 1][0], points[i - 1][1]);
            const [bx, by] = canvasToScreen(state.view, points[i][0], points[i][1]);
            const distance = pointToSegmentDistance(sx, sy, ax, ay, bx, by);
            if (distance < bestDistance) {
              bestDistance = distance;
              best = index;
            }
          }
        });
        return best;
      }


      function labelAt(sx, sy) {
        let best = -1;
        let bestDistance = Infinity;
        state.labels.forEach((label, index) => {
          const { style, size } = actions.labelFont(label.kind, state.view.zoom);
          const [x, y] = canvasToScreen(state.view, label.x, label.y);
          const textY = style.dot ? y - size * 0.85 : y;
          const halfWidth = Math.max(LABEL_HIT_PX, label.text.length * size * 0.3);
          const inside = Math.abs(sx - x) <= halfWidth
            && (Math.abs(sy - textY) <= size * 0.7 || Math.hypot(sx - x, sy - y) <= LABEL_HIT_PX);
          const distance = Math.hypot(sx - x, sy - textY);
          if (inside && distance < bestDistance) {
            bestDistance = distance;
            best = index;
          }
        });
        return best;
      }
      return {
        outlineAt, polylineAt, realmAt, roadAt, cityAt, realmContaining, syncModifiers,
        effectiveTool, islandBrush, wrapsEdges, brushAt, mirrorPoints, pointerPosition, panning, sampleHeight,
        riverAt, labelAt,
      };
    }
    return { create };
}));
