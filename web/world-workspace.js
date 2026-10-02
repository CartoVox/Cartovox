/* Map-first World workspace.

   This shell moves the original controls into task groups. It never clones an
   action, so the existing controllers remain the only owners of tool state,
   keyboard behavior and persistence.

   Two surfaces share the work. A small horizontal rail at the top left holds
   the two ambient modes, World and Maps, beside the drawer they open. The
   command dock at the bottom holds everything that acts on the map: its own
   Tools menu now opens the full grid of inspectors, labs and workbenches, its
   View menu gains the map aids, and Focus map sits beside Fullscreen. */
(function attachAtlasWorldWorkspace(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldWorkspace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldWorkspaceModule() {
    'use strict';

    const TASKS = Object.freeze([
      Object.freeze({ id: 'world', label: 'World', icon: 'i-globe' }),
      Object.freeze({ id: 'maps', label: 'Maps', icon: 'i-atlas' }),
    ]);
    // Listed in the Tools menu's order: TOOL_GROUPS below names them by
    // position, so each control is written once.
    const ACTIONS = Object.freeze({
      tools: Object.freeze([
        'btn-open-sculptor', 'btn-add-hotspot',
        'btn-map-measure', 'btn-lore-overlay', 'btn-climate-explain',
        'btn-region-lens', 'btn-turn-world', 'btn-open-voxels',
        'btn-climate-lab', 'btn-weather-year', 'btn-director-audit',
        'btn-erosion-lab', 'btn-planet-advisor', 'btn-report-map',
        'btn-open-render',
      ]),
    });
    /* The Tools menu in three named groups, taken in turn from the list
       above. A tester read the old single grid as "many ways to view the
       map" and never found the one that changes it, so what changes the
       world is named and listed first. */
    const TOOL_GROUPS = Object.freeze([
      Object.freeze({ title: 'Change the world', count: 2 }),
      Object.freeze({ title: 'Look closer', count: 6 }),
      Object.freeze({ title: 'Simulate, check and draw', count: 7 }),
    ]);
    const PANEL_TASK = Object.freeze({
      'world-context-panel': 'world',
      'generated-map-library': 'maps',
      'editor-toolbar': 'tools',
      'render-studio': 'tools',
      'cell-inspector': 'tools',
      'lore-overlay-panel': 'tools',
      'lore-feature-card': 'tools',
      'deposits-panel': 'tools',
      'region-explorer': 'tools',
      'map-measure-panel': 'tools',
      'climate-lab-panel': 'tools',
      'weather-year-panel': 'tools',
      'director-audit-panel': 'tools',
      'erosion-lab-panel': 'tools',
      'planet-advisor-panel': 'tools',
    });
    const PRIMARY_PANELS = Object.freeze(Object.keys(PANEL_TASK).filter(
      id => !['world-context-panel', 'map-measure-panel'].includes(id)));

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let active = false;
      let observer = null;
      let rail = null;
      let toolMenu = null;
      let toolList = null;
      // Focus watchers for dialogs the dock's tools open.
      const observers = [];
      let readoutObserver = null;
      let activeTask = null;
      let userActionRevision = 0;
      let worldStateRevision = 0;

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function element(tag, className, text) {
        const item = doc.createElement(tag);
        if (className) item.className = className;
        if (text != null) item.textContent = text;
        return item;
      }

      function icon(id) {
        const svg = doc.createElementNS(
          'http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'icon');
        svg.setAttribute('aria-hidden', 'true');
        const use = doc.createElementNS(
          'http://www.w3.org/2000/svg', 'use');
        use.setAttribute('href', `#${id}`);
        svg.appendChild(use);
        return svg;
      }

      function taskButton(task) {
        const button = element('button', 'world-task-button');
        button.type = 'button';
        button.dataset.worldTask = task.id;
        button.setAttribute('aria-label', task.label);
        button.setAttribute('aria-pressed', 'false');
        button.append(icon(task.icon), element('span', '', task.label));
        listen(button, 'click', () => selectTask(task.id));
        return button;
      }

      function panelIsOpen(id) {
        const panel = node(id);
        if (!panel) return false;
        if (id === 'generated-map-library') {
          return !panel.classList.contains('is-panel-collapsed');
        }
        if (panel.matches?.('details')) return Boolean(panel.open);
        return !panel.classList.contains('hidden');
      }

      function openPrimaryPanel() {
        return PRIMARY_PANELS.find(panelIsOpen) || null;
      }

      function setWorldPanel(open) {
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        const collapsed = layout?.classList.contains('world-panel-collapsed');
        if (Boolean(open) === !collapsed) return;
        if (typeof win.setWorldPanelCollapsed === 'function') {
          win.setWorldPanelCollapsed(!open, { persist: false });
        } else {
          node('btn-toggle-world-panel')?.click();
        }
      }

      function clearPanels() {
        if (typeof win.clearRightEdge === 'function') {
          win.clearRightEdge({ persist: false });
          if (panelIsOpen('lore-overlay-panel')) {
            const close = node('btn-close-lore-overlay');
            if (close) close.click();
            else node('lore-overlay-panel')?.classList.add('hidden');
          }
          return;
        }
        for (const id of PRIMARY_PANELS) {
          const panel = node(id);
          if (!panel) continue;
          if (id === 'generated-map-library') {
            panel.classList.add('is-panel-collapsed');
          } else if (panel.matches?.('details')) {
            panel.open = false;
          } else {
            panel.classList.add('hidden');
          }
        }
      }

      function setActiveTask(taskId) {
        activeTask = taskId || null;
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        if (layout) {
          if (activeTask) layout.dataset.worldTask = activeTask;
          else delete layout.dataset.worldTask;
        }
        for (const button of rail?.querySelectorAll('[data-world-task]') || []) {
          const selected = button.dataset.worldTask === activeTask;
          button.classList.toggle('is-active', selected);
          button.setAttribute('aria-pressed', String(selected));
        }
        // The dock's Tools trigger is the third mode. It is marked the same
        // way while any inspector, lab or workbench it opened is on screen.
        toolMenu?.classList.toggle('is-active', activeTask === 'tools');
      }

      function toolsMenuOpen() {
        return Boolean(toolMenu?.open);
      }

      function hideToolsMenu(options = {}) {
        if (!toolMenu || !toolMenu.open) return;
        toolMenu.open = false;
        if (options.restoreFocus) toolMenu.querySelector('summary')?.focus();
      }

      function showToolsMenu() {
        if (!toolMenu) return;
        toolMenu.open = true;
      }

      function selectTask(taskId) {
        if (taskId === 'tools') {
          if (toolsMenuOpen()) hideToolsMenu({ restoreFocus: true });
          else showToolsMenu();
          return;
        }
        if (!TASKS.some(task => task.id === taskId)) return;
        const worldIsOpen = !node('tab-studio')?.querySelector(
          '.studio-layout')?.classList.contains('world-panel-collapsed');
        if (taskId === 'world' && activeTask === 'world' && worldIsOpen) {
          setWorldPanel(false);
          hideToolsMenu();
          setActiveTask(null);
          return;
        }
        if (taskId === 'maps' && activeTask === 'maps'
            && panelIsOpen('generated-map-library')) {
          clearPanels();
          hideToolsMenu();
          setActiveTask(null);
          return;
        }
        if (panelIsOpen('map-measure-panel')) {
          node('btn-measure-done')?.click();
        }
        clearPanels();
        hideToolsMenu();
        setWorldPanel(taskId === 'world');
        setActiveTask(taskId);

        if (taskId === 'maps') {
          if (typeof win.openMapLibrary === 'function') {
            win.openMapLibrary({ persist: false });
          } else {
            node('btn-toggle-map-library')?.click();
          }
          return;
        }
        win.requestAnimationFrame?.(() => win.dispatchEvent?.(new win.Event('resize')));
      }

      /* Choosing a tool is the moment the previous surface leaves, as it
         did when the Tools task was selected from the old rail. This runs
         before the tool's own controller so a workbench never opens beside
         a drawer it is about to replace. */
      function handleActionChoice(event) {
        const control = event.target.closest?.('button, a');
        if (!control || !toolList?.contains(control)) return;
        // "More tools" opens nothing: it shows more of this menu.
        if (control.hasAttribute?.('data-depth-more')) return;
        userActionRevision += 1;
        clearPanels();
        setWorldPanel(false);
      }

      /* A dialog hands focus back to whatever opened it. Once the shell
         moved these controls into the Tools menu, "whatever opened it" is a
         button inside a menu that closed behind it -- so focus went nowhere
         and a keyboard author was left at the top of the document with no
         way back to the tool they had just used.

         Focus belongs on the Tools trigger in that case: it is the visible
         thing that now stands where the control used to. */
      function restoreFocusToTools(control) {
        const target = doc.getElementById(
          (control.getAttribute('aria-controls') || '').split(/\s+/)[0] || '');
        if (!target || target.tagName !== 'DIALOG') return;
        // The `open` attribute rather than the `close` event: the event does
        // not arrive at all in some embedded browsers -- a dialog created,
        // shown and closed in one breath fires nothing -- and focus that
        // depends on an event which may never come is focus that is
        // sometimes simply lost.
        const watcher = new win.MutationObserver(() => {
          if (target.open) return;
          // Not `offsetParent`: a control inside a closed <details> still
          // reports one, and still has a box, so that test would say the
          // hidden button is fine while focus goes to the document. Whether
          // the menu that owns it is open is the actual question.
          const menu = control.closest?.('details');
          if (menu && menu.open) return;
          // Where focus actually lands when a dialog closes varies: the
          // document, or a control still inside the dialog that is now
          // hidden. Both are dead ends, and "is it on something the author
          // can see" is the question that covers them.
          const held = doc.activeElement;
          const reachable = held && held !== doc.body
            && (held.checkVisibility ? held.checkVisibility() : true)
            && !target.contains(held);
          if (!reachable) toolMenu?.querySelector('summary')?.focus?.();
        });
        watcher.observe(target, { attributes: true, attributeFilter: ['open'] });
        observers.push(watcher);
      }

      function handleActionClick(event) {
        if (!event.target.closest('button, a')) return;
        // Controllers run on the original control first, and the dock closes
        // its own menu. Reconcile on the next frame, after the requested
        // panel or map mode has opened.
        win.requestAnimationFrame?.(() => syncFromPanels());
      }

      function syncFromPanels() {
        const panelId = openPrimaryPanel();
        if (panelId) {
          setActiveTask(PANEL_TASK[panelId]);
          return;
        }
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        if (layout && !layout.classList.contains('world-panel-collapsed')) {
          setActiveTask('world');
          return;
        }
        if (panelIsOpen('map-measure-panel')) {
          setActiveTask('tools');
          return;
        }
        setActiveTask(null);
      }

      function panelFromMutationTarget(target) {
        if (!target?.closest) return null;
        const panel = target.closest(`#${PRIMARY_PANELS.join(', #')}`);
        return panel && panelIsOpen(panel.id) ? panel.id : null;
      }

      function hideCompetingPanel(panelId) {
        if (panelId === 'lore-overlay-panel') {
          const close = node('btn-close-lore-overlay');
          if (close) close.click();
          else node(panelId)?.classList.add('hidden');
          return;
        }
        if (typeof win.hideWorldPanel === 'function') {
          win.hideWorldPanel(panelId, { persist: false });
          return;
        }
        const panel = node(panelId);
        if (!panel) return;
        if (panelId === 'generated-map-library') {
          panel.classList.add('is-panel-collapsed');
        } else if (panel.matches?.('details')) {
          panel.open = false;
        } else {
          panel.classList.add('hidden');
        }
      }

      function handlePanelMutations(records) {
        const worldStateChanged = records.some(record =>
          record.target === doc.body
          && record.attributeName === 'data-world-state');
        if (worldStateChanged) scheduleFreshCanvas();
        const preferred = [...records].reverse()
          .map(record => panelFromMutationTarget(record.target))
          .find(Boolean);
        if (preferred) {
          for (const panelId of PRIMARY_PANELS) {
            if (panelId !== preferred && panelIsOpen(panelId)) {
              hideCompetingPanel(panelId);
            }
          }
        }
        syncFromPanels();
      }

      function scheduleFreshCanvas() {
        const revision = ++worldStateRevision;
        const actionAtChange = userActionRevision;
        win.requestAnimationFrame?.(() => win.requestAnimationFrame?.(() => {
          if (revision !== worldStateRevision
              || actionAtChange !== userActionRevision) return;
          setWorldPanel(false);
          hideToolsMenu();
          if (openPrimaryPanel()) syncFromPanels();
          else setActiveTask(null);
        }));
      }

      /* The dock's Tools popover becomes the one grid of everything that
         acts on the world. The map aids the dock had gathered there are
         presentation choices, so they join the View popover instead. */
      function composeDockMenus() {
        toolMenu = node('map-tools-menu');
        toolList = toolMenu?.querySelector('.map-dock-popover') || null;
        if (!toolMenu || !toolList) return false;
        const viewPanel = node('map-view-menu')?.querySelector('.map-dock-popover');
        const tools = new Set(ACTIONS.tools);
        const aids = [...toolList.querySelectorAll(':scope > button')]
          .filter(button => !tools.has(button.id));
        // Render Studio's way in was a sentence inside the Export menu. The
        // same control becomes a map aid beside Split view; the sentence goes.
        const renderJump = node('export-dropdown-menu')
          ?.querySelector('[data-capability-task="render_studio"]') || null;
        if (viewPanel && (aids.length || renderJump)) {
          const group = element('div', 'world-view-aids');
          group.id = 'world-view-aids';
          group.append(element('strong', 'world-view-aids-title', 'Map aids'));
          const row = element('div', 'world-view-aids-row');
          for (const button of aids) row.appendChild(button);
          if (renderJump) {
            const sentence = renderJump.closest('.capability-crosslink');
            renderJump.className = 'hud-action world-view-aid';
            renderJump.id = 'btn-view-render-studio';
            renderJump.textContent = 'Render';
            renderJump.title = 'Render Studio: editable paths or a large finished sheet';
            renderJump.setAttribute('aria-label', 'Render Studio');
            row.insertBefore(renderJump, row.children[2] || null);
            sentence?.remove();
          }
          group.appendChild(row);
          viewPanel.appendChild(group);
        }
        // The trigger already says Tools; the popover only explains it.
        const head = element('p', 'world-task-copy',
          'Sculpt changes the world; everything else reads it.');
        head.id = 'world-tools-copy';
        toolList.prepend(head);
        let taken = 0;
        const order = TOOL_GROUPS.map(group => {
          const ids = ACTIONS.tools.slice(taken, taken + group.count);
          taken += group.count;
          return { title: group.title, ids };
        });
        order.push({ title: '', ids: ACTIONS.tools.slice(taken) });
        for (const group of order) {
          const controls = group.ids.map(node).filter(Boolean);
          if (!controls.length) continue;
          // The controls stay direct children of the popover: tests and the
          // dock reach them as `.map-dock-popover > #id`.
          if (group.title) {
            toolList.appendChild(element('p', 'world-tool-group', group.title));
          }
          for (const control of controls) {
            control.classList.add('world-task-action');
            toolList.appendChild(control);
            restoreFocusToTools(control);
          }
        }
        listen(toolList, 'click', handleActionChoice, true);
        listen(toolList, 'click', handleActionClick);
        listen(toolMenu, 'toggle', () => {
          if (toolMenu.open) userActionRevision += 1;
        });
        return true;
      }

      /* The readout stack keeps the map's own key above the coordinate
         line, bottom left, where an author reads a map's scale. The planet
         stays a floating card at the top right; the View menu's Planet
         control shows and hides it. Neither is folded into a drawer. */
      function rehomeReadout() {
        const readout = node('map-dock-readout');
        if (!readout) return;
        const line = element('div', 'world-readout-line');
        line.id = 'world-readout-line';
        for (const id of ['map-mouse-coords', 'map-hover-reading']) {
          const control = node(id);
          if (control) line.appendChild(control);
        }
        readout.appendChild(line);
        // The hover reading is created on first use and prepended to the
        // readout; it belongs on the line beside the coordinates.
        if (win.MutationObserver) {
          const keepLine = new win.MutationObserver(() => {
            const reading = node('map-hover-reading');
            if (reading && reading.parentElement === readout) line.appendChild(reading);
          });
          keepLine.observe(readout, { childList: true });
          readoutObserver = keepLine;
        }
      }

      /* The two workbenches are <details>; their summaries fold them, but a
         fold arrow reads as "collapse", not "close". Each gets the same ×
         every other panel has, closing through the panel manager. */
      function closeWorkbench(panelId) {
        if (typeof win.hideWorldPanel === 'function') {
          win.hideWorldPanel(panelId);
          return;
        }
        const panel = node(panelId);
        if (panel) panel.open = false;
      }

      function wireWorkbenchCloses() {
        for (const [buttonId, panelId] of [
          ['btn-close-render-studio', 'render-studio'],
          ['btn-close-sculptor', 'editor-toolbar'],
        ]) {
          listen(node(buttonId), 'click', event => {
            event.preventDefault();
            event.stopPropagation();
            closeWorkbench(panelId);
          });
        }
      }

      /* Focus map is a viewport action, so it sits with Fullscreen at the
         end of the dock's action row. Fullscreen is added by the dashboard
         shell; whichever arrives second still lands beside the other. */
      function rehomeFocusAction() {
        const focus = node('btn-focus-map');
        const tools = node('map-viewport')?.querySelector('.map-hud-tools');
        if (!focus || !tools) return;
        focus.classList.add('world-dock-focus');
        const fullscreen = tools.querySelector('.map-fullscreen-toggle');
        if (fullscreen) tools.insertBefore(focus, fullscreen);
        else tools.appendChild(focus);
        addEditMapAction(tools, focus);
      }

      /* "Edit map" on the dock itself. Sculpt is the only way to change a
         saved world from here and it sat twelfth in a grid of instruments.
         This is a second door to the same button, not a copy of its tool:
         it clicks Sculpt and mirrors whether Sculpt can be used. */
      function addEditMapAction(tools, focus) {
        const sculptor = node(ACTIONS.tools[0]);  // Sculpt leads the list.
        if (!sculptor || tools.querySelector('.world-dock-edit')) return;
        const edit = element('button',
          'btn btn-ghost btn-sm hud-action world-dock-edit', 'Edit map');
        edit.type = 'button';
        edit.dataset.worldEditMap = '';
        edit.title = 'Sculpt the ground, place settlements and pins, describe regions';
        edit.setAttribute('aria-controls', 'editor-toolbar');
        const sync = () => {
          edit.disabled = Boolean(sculptor.disabled);
          edit.setAttribute('aria-expanded',
            sculptor.getAttribute('aria-expanded') || 'false');
        };
        const watcher = new win.MutationObserver(sync);
        watcher.observe(sculptor, {
          attributes: true, attributeFilter: ['disabled', 'aria-expanded'],
        });
        observers.push(watcher);
        sync();
        listen(edit, 'click', event => {
          event.preventDefault();
          sculptor.click();
        });
        tools.insertBefore(edit, focus);
      }

      function buildShell() {
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        const panel = layout?.querySelector('.map-panel');
        if (!layout || !panel) return false;

        rail = element('nav', 'world-task-rail');
        rail.id = 'world-task-rail';
        rail.setAttribute('aria-label', 'World workspace modes');
        for (const task of TASKS) rail.appendChild(taskButton(task));

        layout.prepend(rail);
        composeDockMenus();
        wireWorkbenchCloses();
        rehomeFocusAction();
        rehomeReadout();
        listen(doc, 'pointerdown', () => { userActionRevision += 1; }, true);
        listen(doc, 'keydown', () => { userActionRevision += 1; }, true);
        return true;
      }

      function init() {
        if (active || !buildShell()) return controller;
        active = true;
        doc.body?.classList.add('world-workspace-ready');
        clearPanels();
        setWorldPanel(false);
        setActiveTask(null);
        if (win.MutationObserver) {
          observer = new win.MutationObserver(handlePanelMutations);
          observer.observe(node('tab-studio'), {
            subtree: true,
            attributes: true,
            attributeFilter: ['class', 'open'],
          });
          observer.observe(doc.body, {
            attributes: true,
            attributeFilter: ['data-world-state'],
          });
        }
        win.requestAnimationFrame?.(() => {
          win.AtlasMapDock?.instance?.resize?.();
          win.dispatchEvent?.(new win.Event('resize'));
        });
        return controller;
      }

      function dispose() {
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        for (const watcher of observers.splice(0)) watcher.disconnect?.();
        observer?.disconnect?.();
        observer = null;
        readoutObserver?.disconnect?.();
        readoutObserver = null;
        rail?.remove?.();
        toolMenu?.classList.remove('is-active');
        doc.body?.classList.remove('world-workspace-ready');
        active = false;
      }

      const controller = Object.freeze({
        init,
        dispose,
        selectTask,
        setActiveTask,
        syncFromPanels,
        panelIsOpen,
        activeTask: () => activeTask,
        isInitialized: () => active,
      });
      return controller;
    }

    return { create, TASKS, ACTIONS, PANEL_TASK, PRIMARY_PANELS };
  }));

if (typeof document !== 'undefined') {
  const start = () => {
    const controller = globalThis.AtlasWorldWorkspace.create({
      document, window,
    });
    globalThis.AtlasWorldWorkspaceController = controller;
    controller.init();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
}
