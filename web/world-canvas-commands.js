/* Per-editor commands actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasCommands = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function commandsModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const {
      COVER_TOOLS, RAIL_GROUPS, TOOLS, TOOL_GROUPS, TOOL_IDS,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { clampRadius } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    function create(environment) {
      const { actions, context, doc, node, session, state } = environment;


      function setTool(tool) {
        if (tool !== 'pan' && !TOOLS[tool]) return false;
        session.coastline?.stopMarking();
        // Pan pauses whatever is being drawn: the river, outline, range,
        // realm or road continues from the same point once its tool is
        // chosen again. Pan used to finish it, so moving the map to reach
        // a hidden stretch ended an outline with a straight edge back to
        // its start. Choosing another drawing tool still finishes it.
        const pausing = tool === 'pan';
        if (state.activeRiver && tool !== 'river' && !pausing) actions.finishRiver();
        if (state.activeOutline && tool !== 'outline' && !pausing) actions.finishOutline();
        if (state.activeRange && tool !== 'range' && !pausing) actions.finishRange();
        if (state.activeRealm && tool !== 'realm' && !pausing) actions.finishRealm();
        if (state.activeRoad && tool !== 'road' && !pausing) actions.finishRoad();
        if (state.activeRegion && tool !== 'region' && !pausing) actions.finishRegion();
        if (tool !== state.tool) state.selected = null;
        // A cover brush also chooses the cover the next region takes.
        if (COVER_TOOLS.includes(tool)) state.regionCover = tool;
        state.tool = tool;
        if (!pausing && TOOL_GROUPS[tool] !== 'annotate') state.lastDrawingTool = tool;
        if (TOOL_GROUPS[tool]) {
          state.group = TOOL_GROUPS[tool];
          state.groupTools = { ...(state.groupTools || {}), [state.group]: tool };
        }
        const stage = node('world-canvas-stage');
        if (stage?.style) stage.style.cursor = tool === 'pan' ? 'grab' : 'crosshair';
        actions.requestDraw();
        return true;
      }


      /* Front a rail group. Groups that hold tools pick up the tool last used
         there, so the strip and the hand agree; World and Reference only
         show their controls. */
      function setGroup(group) {
        if (!RAIL_GROUPS.includes(group)) return false;
        state.group = group;
        const tools = [...TOOL_IDS, 'pan'].filter(tool => TOOL_GROUPS[tool] === group);
        if (tools.length && !tools.includes(state.tool)) {
          const remembered = state.groupTools?.[group];
          setTool(tools.includes(remembered) ? remembered : tools[0]);
        }
        actions.requestDraw();
        return true;
      }


      /** Set the brush radius in canvas pixels. The slider hands over a
          position rather than a radius; everything else here speaks radii. */
      function setRadius(value) {
        state.radius = clampRadius(value, state.height);
        actions.reshapeSelectedRange();
        actions.requestDraw();
      }


      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }


      /* The app's confirm dialog sits over the canvas; its keys are its own. */
      function dialogOpen() {
        return doc.getElementById?.('text-input-modal')?.getAttribute?.('aria-hidden') === 'false';
      }


      function onKeyDown(event) {
        if (!state.open || dialogOpen() || event.defaultPrevented) return;
        // Drawings & drafts also opens over the canvas: Enter on its buttons
        // must press them, not finish an outline, and Escape closes it only.
        const owner = event.target?.closest?.('[role="dialog"]');
        if (owner && owner.id !== 'world-canvas') return;
        const editing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(
          event.target?.tagName || '');
        if (event.key === 'Escape') {
          if (state.labelEditor) actions.closeLabelEditor();
          else if (state.activeRiver) actions.cancelRiver();
          else if (state.activeOutline) actions.cancelOutline();
          else if (state.activeRange) actions.cancelRange();
          else if (state.activeRealm) actions.cancelRealm();
          else if (state.activeRoad) actions.cancelRoad();
          else if (state.activeRegion) actions.cancelRegion();
          else actions.close();
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (event.key === 'Alt') {
          // Alt inverts the brush for as long as it is held.
          state.altHeld = true;
          event.preventDefault?.();
          actions.requestDraw();
          return;
        }
        if (editing) return;
        if (event.key === 'Enter' && state.activeRiver) {
          actions.finishRiver();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeOutline) {
          actions.finishOutline();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRealm) {
          actions.finishRealm();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRoad) {
          actions.finishRoad();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRange) {
          actions.finishRange();
          event.preventDefault?.();
          return;
        }
        if (event.key === 'Enter' && state.activeRegion) {
          actions.finishRegion();
          event.preventDefault?.();
          return;
        }
        if ((event.key === 'Delete' || event.key === 'Backspace') && state.selected) {
          actions.deleteSelected();
          event.preventDefault?.();
          return;
        }
        const meta = event.metaKey || event.ctrlKey;
        if ((event.key === 'z' || event.key === 'Z') && meta) {
          if (event.shiftKey) actions.redo(); else actions.undo();
          event.preventDefault?.();
        } else if ((event.key === 'y' || event.key === 'Y') && meta) {
          actions.redo();
          event.preventDefault?.();
        } else if (event.key === '[') {
          setRadius(state.radius / 1.25);
        } else if (event.key === ']') {
          setRadius(state.radius * 1.25);
        } else if (event.key === ' ') {
          state.spaceHeld = true;
          event.preventDefault?.();
        } else if (event.key === '+' || event.key === '=') {
          actions.setZoom(1.25);
        } else if (event.key === '-') {
          actions.setZoom(1 / 1.25);
        } else if (event.key === '0') {
          actions.fit();
        } else if ((event.key === 'h' || event.key === 'H') && !meta) {
          event.preventDefault?.();
          actions.toggleHd();
        } else if (event.key === 'p' || event.key === 'P') {
          setTool('pan');
        } else {
          const tool = TOOL_IDS.find(id => TOOLS[id].key === event.key);
          if (tool) setTool(tool);
        }
      }


      function onKeyUp(event) {
        if (event.key === ' ') state.spaceHeld = false;
        if (event.key === 'Alt') {
          state.altHeld = false;
          actions.requestDraw();
        }
      }
      return { setTool, setGroup, setRadius, confirmThen, dialogOpen, onKeyDown, onKeyUp };
    }
    return { create };
}));
