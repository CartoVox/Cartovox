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

    /* The two ambient modes are named for what they show, so neither reads
       as a second "Map" beside the section tab or a third way to edit:
       World overview is the world's identity and findings, Map layers is
       which generated sheet the map shows. */
    // The shell's own words in the reader's language (web/interface-language.js);
    // the names below are catalog messages, said as the shell draws them.
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const TASKS = Object.freeze([
      Object.freeze({ id: 'world', label: 'World overview', icon: 'i-globe',
        title: "The world's identity, checks and what it means" }),
      Object.freeze({ id: 'maps', label: 'Map layers', icon: 'i-atlas',
        title: 'Choose which generated map is shown' }),
    ]);
    /* The Tools menu grouped by task (design audit, 2026-10-02; Viewing
       and Closer maps split from Inspect, Delta V16). The sections share
       the menu's columns evenly, in this order (syncToolSections). Sculpt
       terrain, the one tool that changes the saved world, is its own dock
       button (a tester asked). Deposits and Hotspot read places off the map
       beside Landmarks; Edit vectors reshapes borders, coasts and rivers, so
       it is Geography, not Artwork (UI audit 2.3, 2.4). Closer maps follow
       Inspect, which they were split from, and Artwork follows Viewing, the
       two ways of looking at the map: three columns of ten tiles each, so
       the menu has no tall gap under a short column (owner, 27 Nov). */
    const TOOL_GROUPS = Object.freeze([
      { title: 'Inspect', ids: [
        'btn-map-measure', 'btn-lore-overlay', 'btn-add-hotspot', 'btn-deposits',
        'btn-climate-explain', 'btn-world-facts', 'btn-tool-detail-preview',
      ] },
      // Compare maps, Detail preview and Time strip are back in Tools as
      // well as among Map appearance's aids (owner, 20 Dec), one to a
      // column so the three stay even: TOOL_AIDS.
      { title: 'Closer maps', ids: ['btn-continents', 'btn-region-lens', 'btn-atlas-rectangle',
        'btn-saved-child-maps', 'btn-slope-detail'] },
      { title: 'Viewing', ids: ['btn-tool-compare', 'btn-day-night', 'btn-turn-world', 'btn-open-voxels',
        'btn-flat-explore3d', 'btn-ringworld-arch'] },
      { title: 'Artwork', ids: ['btn-open-render', 'world-sketch-toggle'] },
      { title: 'Geography', ids: ['btn-regions', 'btn-vector-editor', 'btn-director-audit',
        'btn-erosion-lab', 'btn-coast-lab'] },
      { title: 'Peoples', ids: ['btn-nations', 'btn-political-hierarchy', 'btn-name-forge', 'btn-trade-flows'] },
      { title: 'Simulation', ids: ['btn-climate-lab', 'btn-weather-year',
        'btn-planet-advisor', 'btn-cataclysm-lab', 'btn-ruin-home', 'btn-contagion-map',
        'btn-tool-time-strip'] },
    ].map(group => Object.freeze({ ...group, ids: Object.freeze(group.ids) })));
    /* Reporting a fault with the map is help, not a way of inspecting it:
       it stands in the menu's foot, under every group. */
    const TOOL_FOOTER = Object.freeze(['btn-report-map']);
    /* Tools tiles that stand for a map aid: a press presses the aid, and
       the tile says the aid's state. The aid stays the one control (and
       the one owner of its state) in Map appearance. */
    const TOOL_AIDS = Object.freeze({
      'btn-tool-compare': 'btn-map-split',
      'btn-tool-time-strip': 'btn-map-timeline',
      'btn-tool-detail-preview': 'btn-map-hd',
    });
    /* No tool carries a line of explanation under its tile: every tool
       explains itself on hover, the same way across the menu (owner,
       27 Nov). The table stays so a later exception has one home. */
    const TOOL_NOTES = Object.freeze({});
    // Membership is explicit: inserting a command cannot shift later tools
    // under another task's heading. The flat adoption list has the same owner.
    const ACTIONS = Object.freeze({
      tools: Object.freeze([...TOOL_GROUPS.flatMap(group => group.ids), ...TOOL_FOOTER]),
    });
    /* Visible names the shell gives the two workbench buttons it adopts,
       keyed by the panel each opens. The markup keeps its ids and its own
       words for the legacy header; on the dock the two workbenches say what
       they edit. Recorded in RELABELLED in tests/contracts/decisions.py. */
    const TOOL_LABELS = Object.freeze({
      'editor-toolbar': 'Sculpt terrain',
      'render-studio': 'Render Studio',
    });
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
      'coast-lab-panel': 'tools',
      'cataclysm-lab-panel': 'tools',
      'home-fate-panel': 'tools',
      'planet-advisor-panel': 'tools',
      'nations-panel': 'tools',
      'regions-panel': 'tools',
      'world-facts-panel': 'tools',
      'continents-panel': 'tools',
      'slope-detail-panel': 'tools',
    });
    const PRIMARY_PANELS = Object.freeze(Object.keys(PANEL_TASK).filter(
      id => !['world-context-panel', 'map-measure-panel'].includes(id)));

    /* What a changing tool operates on, said in a line under its header
       (design audit, 2026-10-02), with whether its changes are pending or
       saved, read from the state it already shows (the Sculptor's pending
       badge, Render Studio's save line). A view says nothing: that it
       changes nothing is plain from it being a view, so its line carries
       only the pin (cut pass, 2026-10-02). */
    const SCOPE_NAMES = Object.freeze({
      world: 'Edits the world',
      drawing: 'Edits the drawing',
      view: '',
    });
    const TOOL_SCOPES = Object.freeze({
      'editor-toolbar': Object.freeze({ kind: 'world' }),
      'render-studio': Object.freeze({ kind: 'drawing' }),
      'cell-inspector': Object.freeze({ kind: 'view' }),
      'lore-overlay-panel': Object.freeze({ kind: 'view' }),
      'lore-feature-card': Object.freeze({ kind: 'view' }),
      'deposits-panel': Object.freeze({ kind: 'view' }),
      'region-explorer': Object.freeze({ kind: 'view' }),
      // The Climate place reads the model and can apply a change, which
      // rebuilds the world at once (UF21 merged the old Rain and warmth panel).
      'climate-lab-panel': Object.freeze({ kind: 'world' }),
      'weather-year-panel': Object.freeze({ kind: 'view' }),
      'director-audit-panel': Object.freeze({ kind: 'view' }),
      'erosion-lab-panel': Object.freeze({ kind: 'view' }),
      'coast-lab-panel': Object.freeze({ kind: 'view' }),
      // Plays an event; keeping it is the Chronicle's and Sculpt's edit.
      'cataclysm-lab-panel': Object.freeze({ kind: 'view' }),
      'home-fate-panel': Object.freeze({ kind: 'view' }),
      'planet-advisor-panel': Object.freeze({ kind: 'view' }),
      // Its waiting edits are the Sculptor's pending list.
      'nations-panel': Object.freeze({ kind: 'world' }),
      // Saved at once, and changes what the world's regions are.
      'regions-panel': Object.freeze({ kind: 'world' }),
      'world-facts-panel': Object.freeze({ kind: 'view' }),
      'continents-panel': Object.freeze({ kind: 'view' }),
      // Rebuilds the world (a job, followed in the build window).
      'slope-detail-panel': Object.freeze({ kind: 'world' }),
      'map-measure-panel': Object.freeze({ kind: 'view' }),
    });
    // Where each changing tool already shows its own state.
    const SCOPE_SOURCES = Object.freeze({
      'editor-toolbar': 'pending-edits-count',
      'nations-panel': 'pending-edits-count',
      'render-studio': 'map-document-status',
      // The Climate place counts its own pending changes in its footer.
      'climate-lab-panel': 'climate-pending-count',
    });

    /* The Sculptor's badge holds its count in data-count (its words
       follow the reader's language), or reads "3 Pending Changes". */
    function sculptScopeState(badgeText, badgeCount = null) {
      const count = badgeCount != null && badgeCount !== ''
        ? Number(badgeCount) : Number.parseInt(String(badgeText || '').trim(), 10);
      return count > 0
        ? { state: 'pending',
          text: count === 1 ? t('1 change pending') : t('{count} changes pending', { count }) }
        : { state: 'clean', text: t('nothing pending') };
    }

    /* Render Studio's save line says its state as data (map-documents.js
       status()): data-save-state and data-save-version, never its words,
       which follow the reader's language. */
    function drawingScopeState(saved = {}) {
      const state = String(saved?.saveState || '');
      if (state === 'saved') {
        return { state, text: saved.saveVersion
          ? t('saved · version {version}', { version: saved.saveVersion }) : t('saved with this world') };
      }
      if (state === 'error') return { state, text: t('not saved') };
      if (state === 'pending') return { state, text: t('saving changes') };
      return { state: '', text: '' };
    }

    /* ``source`` is the element holding the tool's own state. */
    function scopeState(panelId, source = null) {
      const scope = TOOL_SCOPES[panelId];
      if (!scope) return null;
      const reading = scope.kind === 'world' ? sculptScopeState(source?.textContent || '', source?.dataset?.count)
        : scope.kind === 'drawing' ? drawingScopeState(source?.dataset)
          : { state: 'view', text: '' };
      return { kind: scope.kind, name: SCOPE_NAMES[scope.kind] ? t(SCOPE_NAMES[scope.kind]) : '', ...reading };
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let active = false;
      let observer = null;
      let rail = null;
      let toolMenu = null;
      let toolsCueTimer = 0;
      let toolList = null;
      // The Tools menu's two columns, and each closer map's line by its tile.
      let toolColumns = null;
      const toolNotes = new Map();
      // The workspace focus's section (workspace-focus.js) and each task
      // group's section with its tools, to put them back.
      let focusSection = null, focusHeading = null, focusMore = null, othersOpen = false;
      const groupSections = [];
      // Focus watchers for dialogs the dock's tools open.
      const observers = [];
      let readoutObserver = null;
      let activeTask = null;
      let userActionRevision = 0;
      let worldStateRevision = 0;

      // The adopted control that opens a workbench, found by what it opens
      // so each control id is written once, in ACTIONS.
      const WORKBENCH_BUTTONS = Object.freeze({
        'editor-toolbar': 'btn-open-sculptor',
        'render-studio': 'btn-open-render',
      });

      function workbenchButton(panelId) {
        return node(WORKBENCH_BUTTONS[panelId]) || ACTIONS.tools.map(node).find(
          control => control?.getAttribute?.('aria-controls') === panelId) || null;
      }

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
        button.dataset.i18nAttrs = 'aria-label title';
        button.setAttribute('aria-pressed', 'false');
        if (task.title) button.title = task.title;
        const label = element('span', '', t(task.label));
        label.dataset.i18n = task.label;
        button.append(icon(task.icon), label);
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

      // A pinned tool stays open through everything but its own close.
      function clearPanels(nextControl) {
        if (nextControl?.id !== 'world-sketch-toggle') win.AtlasMapSketches?.closeWorldTools();
        if (typeof win.clearRightEdge === 'function') {
          win.clearRightEdge({ persist: false, keepPinned: true });
          if (panelIsOpen('lore-overlay-panel')
              && pinnedPanel() !== 'lore-overlay-panel') {
            const close = node('btn-close-lore-overlay');
            if (close) close.click();
            else node('lore-overlay-panel')?.classList.add('hidden');
          }
          return;
        }
        for (const id of PRIMARY_PANELS) {
          const panel = node(id);
          if (!panel || id === pinnedPanel()) continue;
          if (id === 'generated-map-library') {
            panel.classList.add('is-panel-collapsed');
          } else if (panel.matches?.('details')) {
            panel.open = false;
          } else {
            panel.classList.add('hidden');
          }
        }
      }

      function clearToolsCue() {
        if (!toolsCueTimer) return;
        win.clearTimeout(toolsCueTimer);
        toolsCueTimer = 0;
        toolMenu?.classList.remove('is-reopen-cued');
      }

      function cueTools() {
        if (!active || !toolMenu || toolMenu.open || toolMenu.classList.contains('is-active')
            || !toolMenu.getClientRects().length) return;
        clearToolsCue();
        toolMenu.classList.add('is-reopen-cued');
        toolsCueTimer = win.setTimeout(clearToolsCue, 4000);
      }

      function setActiveTask(taskId) {
        activeTask = taskId || null;
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        // Called on every panel change the map makes (a zoom refits its
        // overlays each frame), nearly always with the task already shown:
        // only differences are written, or each call restyles the rail.
        if (layout) {
          if (activeTask && layout.dataset.worldTask !== activeTask) layout.dataset.worldTask = activeTask;
          else if (!activeTask && 'worldTask' in layout.dataset) delete layout.dataset.worldTask;
        }
        for (const button of rail?.querySelectorAll('[data-world-task]') || []) {
          const selected = button.dataset.worldTask === activeTask;
          button.classList.toggle('is-active', selected);
          if (button.getAttribute('aria-pressed') !== String(selected)) {
            button.setAttribute('aria-pressed', String(selected));
          }
        }
        // Sculpt has its own dock button. Only mark Tools for its own
        // inspectors, labs and workbenches, including beside pinned Sculpt.
        const toolsActive = activeTask === 'tools'
          && Object.entries(PANEL_TASK).some(([id, task]) =>
            task === 'tools' && id !== 'editor-toolbar' && panelIsOpen(id));
        const wasToolsActive = toolMenu?.classList.contains('is-active');
        toolMenu?.classList.toggle('is-active', toolsActive);
        if (toolsActive) clearToolsCue();
        else if (wasToolsActive) cueTools();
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
        endPick();
        if (panelIsOpen('map-measure-panel')) {
          if (win.AtlasEditorBridge?.setMapMeasureEnabled) win.AtlasEditorBridge.setMapMeasureEnabled(false, {pause: true});
          else node('btn-measure-done')?.click();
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
        }
        // These two drawers become visible through an ancestor, before a
        // ResizeObserver can position them. A click must reveal a placed
        // drawer, even on WebKit where the next frame can come much later.
        win.AtlasMapPanelMove?.controller?.()?.sync();
        if (taskId === 'maps') return;
        win.requestAnimationFrame?.(() => win.dispatchEvent?.(new win.Event('resize')));
      }

      /* Choosing a tool is the moment the previous surface leaves, as it
         did when the Tools task was selected from the old rail. This runs
         before the tool's own controller so a workbench never opens beside
         a drawer it is about to replace. */
      // Ask the original toggle to release the map. Its owner restores the
      // cursor, any prior preview and the previous view-specific readout.
      const pickControls = [];
      let releasing = false;
      function activePick() {
        const outline = node('hotspot-area-draw');
        if (outline?.getAttribute('aria-pressed') === 'true' && outline.closest('#tab-studio')) return outline;
        return pickControls.find(button => button.getAttribute('aria-pressed') === 'true');
      }
      function endPick() {
        const button = activePick();
        if (!button || releasing || button.disabled) return false;
        releasing = true;
        try { button.click(); } finally { releasing = false; }
        return activePick() !== button;
      }

      /* A tile for a map aid says what the aid says (pressed, hidden,
         unavailable) and passes a press on to it. */
      function mirrorAid(control) {
        const aid = node(TOOL_AIDS[control.id]);
        if (!aid) { control.hidden = true; return; }
        const sync = () => {
          control.setAttribute('aria-pressed', aid.getAttribute('aria-pressed') === 'true' ? 'true' : 'false');
          if (control.hidden !== aid.hidden) control.hidden = aid.hidden;
          if (control.disabled !== Boolean(aid.disabled)) control.disabled = Boolean(aid.disabled);
        };
        sync();
        if (win.MutationObserver) {
          const watcher = new win.MutationObserver(sync);
          watcher.observe(aid, { attributes: true, attributeFilter: ['aria-pressed', 'hidden', 'disabled'] });
          observers.push(watcher);
        }
        listen(control, 'click', () => aid.click());
      }

      function bindTool(control) {
        if (TOOL_AIDS[control.id]) mirrorAid(control);
        const command = win.AtlasCommand?.mapCommand?.(control.id, control);
        if (command) {
          control.dataset.mapCommand = command.commandId;
          if (command.mode) pickControls.push(control);
        }
        control.classList.add('world-task-action');
        if (['btn-saved-child-maps','btn-political-hierarchy'].includes(control.id)) {
          control.classList.add('jumps-workspace');
        } else if (['btn-day-night','btn-open-voxels','btn-report-map','btn-vector-editor',
          'btn-contagion-map','btn-name-forge','btn-trade-flows'].includes(control.id)) {
          control.setAttribute('aria-haspopup','dialog');
        }
        restoreFocusToTools(control);
      }

      function handleActionChoice(event) {
        if (releasing) return;
        const control = event.target.closest?.('button, a');
        if (!control || !toolList?.contains(control)) return;
        // "More tools" opens nothing: it shows more of this menu.
        if (control.hasAttribute?.('data-depth-more') || control.hasAttribute?.('data-focus-more')) return;
        const picking = activePick();
        if (picking && picking !== control) endPick();
        if (pickControls.includes(control) && win.AtlasEditorBridge?.state?.mapMeasureEnabled) {
          win.AtlasEditorBridge.setMapMeasureEnabled(false, {pause: true});
        }
        userActionRevision += 1;
        clearPanels(control);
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
          cueTools();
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
        win.requestAnimationFrame?.(() => {
          syncFromPanels();
          // A tool that arms a map mode (an atlas frame's corners, a
          // hotspot) or toggles a layer opens nothing to take the focus,
          // and its button is now hidden in the closed menu: focus was
          // left on the document. The Tools trigger stands where it was.
          const held = doc.activeElement;
          const lost = !held || held === doc.body || (toolMenu?.contains(held) && !toolMenu.open);
          if (lost && toolMenu && !toolMenu.open) toolMenu.querySelector('summary')?.focus({ preventScroll: true });
        });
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
        return PRIMARY_PANELS.includes(target.id) && panelIsOpen(target.id) ? target.id : null;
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

      // Panels can be opened by the rail, a shortcut, or their own
      // controllers. Reflect only their state attributes. Never observe the
      // tile/overlay trees or match their descendants to style the workspace.
      function bindLayoutState() {
        const tab = node('tab-studio');
        const layout = tab.querySelector('.studio-layout');
        const editor = node('editor-toolbar');
        const planet = node('world-planet');
        const watch = (sources, sync, options = { attributes: true, attributeFilter: ['class', 'open'] }) => {
          const watcher = new win.MutationObserver(sync);
          observers.push(watcher);
          for (const source of sources) if (source) watcher.observe(source, options);
          sync();
        };
        const flag = (name, on) => layout.classList.toggle(name, Boolean(on));
        watch([editor], () => {
          const ready = editor?.classList.contains('sculpt-workspace-ready');
          const small = editor?.classList.contains('is-minimized');
          flag('editor-open', editor?.open);
          flag('editor-expanded', editor?.open && !small);
          flag('sculpt-ready', ready);
          flag('sculpt-open', ready && editor.open);
          flag('sculpt-expanded', ready && editor.open && !small);
          flag('sculpt-minimized', ready && small);
          flag('sculpt-pinned-minimized', ready && small && editor.open && editor.classList.contains('is-world-pinned'));
        });
        const browser = node('generated-map-library');
        const render = node('render-studio');
        watch([browser], () => flag('layer-browser-open', browser && !browser.classList.contains('is-panel-collapsed')));
        watch([render], () => flag('render-open', render?.open));
        watch([planet], () => flag('planet-shown', planet && !planet.classList.contains('is-put-away')));
      }

      function handlePanelMutations(records) {
        const worldStateChanged = records.some(record =>
          record.target === doc.body
          && record.attributeName === 'data-world-state');
        if (worldStateChanged) scheduleFreshCanvas();
        // A pinned panel that closed by its own controller lets go.
        const pinned = pinnedPanel();
        if (pinned && !panelIsOpen(pinned)) {
          win.pinWorldPanel?.(null);
          syncPins();
        }
        const preferred = [...records].reverse()
          .map(record => panelFromMutationTarget(record.target))
          .find(panelId => panelId && panelId !== pinnedPanel());
        if (preferred) {
          for (const panelId of PRIMARY_PANELS) {
            if (panelId !== preferred && panelId !== pinnedPanel()
                && panelIsOpen(panelId)) {
              hideCompetingPanel(panelId);
            }
          }
          // A right-edge tool takes the edge from the planet card, however
          // its own controller opened it (world-panel-manager.js folds it).
          if (preferred !== 'lore-overlay-panel' && win.CustomEvent) {
            doc.dispatchEvent?.(new win.CustomEvent('atlas:claim-world-panel',
              { detail: { panelId: preferred, persist: false } }));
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

      /* A dock label in two lengths: the whole name where the dock has room,
         its last word where it is short (world-workspace.css swaps them at
         1200px and narrower). The accessible name is always the whole one. */
      function dockLabel(full, short) {
        return [[full, 'world-dock-label-full'], [short, 'world-dock-label-short']]
          .map(([key, className]) => {
            const label = element('span', className, t(key));
            label.dataset.i18n = key;
            return label;
          });
      }

      /* The dock's Tools popover becomes the one grid of everything that
         acts on the world. The map aids the dock had gathered there are
         presentation choices, so they join the View popover instead. */
      function describeView(panel, row) {
        function note(parent, key, tag = 'p') {
          const label = element(tag, '', t(key));
          label.dataset.i18n = key;
          parent.append(label);
          return label;
        }
        const projection = node('map-projection-select');
        const api = win.AtlasMapProjection;
        if (projection && api) {
          const preview = element('details','view-explain');
          note(preview, 'Preview distortion', 'summary');
          const choice = projection.cloneNode(true);
          choice.id = 'preview-projection';
          choice.setAttribute('aria-label', t('Preview distortion'));
          choice.setAttribute('data-i18n-aria-label', 'Preview distortion');
          choice.dataset.tip = t('Choose a supported map projection.');
          choice.disabled = false;
          const canvas = element('canvas');
          canvas.width = 400;
          canvas.height = 200;
          preview.append(choice, canvas);
          note(preview, '30° intervals. The grid and pins follow the projection.');
          // Sample an angular grid through the same projection as map pins.
          // Break the line at cuts instead of drawing across the whole map.
          function draw() {
            const ctx = canvas.getContext('2d');
            if (!ctx) return;
            ctx.clearRect(0,0,400,200);
            ctx.strokeStyle = win.getComputedStyle(choice).color;
            ctx.beginPath();
            for (const horizontal of [true,false]) {
              const end = horizontal ? 180 : 90;
              for (let a = -(horizontal ? 90 : 180); a <= (horizontal ? 90 : 180); a += 30) {
                let last;
                for (let b = -end; b <= end; b += 2) {
                  const pt = api.toFraction(choice.value, horizontal ? b : a, horizontal ? a : b);
                  if (pt) {
                    const x = pt.x * 398 + 1, y = pt.y * 198 + 1;
                    if (last && Math.hypot(last.x-pt.x,last.y-pt.y) < 0.08) ctx.lineTo(x,y);
                    else ctx.moveTo(x,y);
                  }
                  last = pt;
                }
              }
            }
            ctx.stroke();
          }
          listen(preview, 'toggle', () => {
            if (preview.open) { choice.value = projection.value; draw(); }
          });
          listen(choice, 'change', draw);
          node('map-projection-control').after(preview);
        }
        for (const slider of panel.querySelectorAll('input[type=range]')) {
          const reset = element('button', 'text-btn view-reset', t('Reset'));
          reset.type = 'button';
          reset.dataset.i18n = 'Reset';
          reset.dataset.tip = t('Restore the initial value of this slider.');
          reset.setAttribute('aria-controls', slider.id);
          listen(reset, 'click', () => {
            slider.value = slider.defaultValue;
            for (const type of ['input','change']) slider.dispatchEvent(new win.Event(type,{bubbles:true}));
          });
          slider.after(reset);
        }
        const strip = element('div', 'active-aids');
        row.after(strip);
        function active() {
          strip.replaceChildren();
          for (const aid of row.querySelectorAll('[aria-pressed=true],[aria-expanded=true]')) {
            const off = element('button', 'btn btn-ghost btn-sm', aid.getAttribute('aria-label') + ' ×');
            off.type = 'button';
            off.dataset.tip = t('Hide {name} on this map.', {name:aid.getAttribute('aria-label')});
            off.onclick = () => { aid.click(); aid.focus(); };
            strip.append(off);
          }
        }
        if (win.MutationObserver) {
          const observer = new win.MutationObserver(active);
          observer.observe(row,{subtree:true,attributes:true,attributeFilter:['aria-pressed','aria-expanded','aria-label']});
          active();
        }
        const detail = panel.querySelector('.world-view-detail');
        if (detail) {
          const question = element('details','view-explain');
          note(question,'What changes at this zoom?', 'summary');
          const status = element('output');
          question.append(status);
          note(question,'Sharpening adds visual detail. It does not change the saved simulation.');
          const image = node('active-map-img');
          const update = () => {
            if (!question.open) return;
            const detailStatus = node('map-detail-status');
            const cached = doc.querySelector('.map-sharp-layer[data-cached="true"]');
            const current = !detailStatus?.classList.contains('hidden') && detailStatus?.innerText;
            status.textContent = [node('map-zoom-level')?.textContent,
              current || t(image?.naturalWidth && image.complete ? 'Loaded' : 'Loading…'),
              cached && t('Visible tiles cached')].filter(Boolean).join(' · ');
          };
          listen(question,'toggle',update);
          listen(image,'load',update);
          if (win.MutationObserver) {
            const observer = new win.MutationObserver(update);
            for (const item of [node('map-detail-status'),node('map-zoom-level'),image]) {
              if (item) observer.observe(item,{childList:true,subtree:true,attributes:true,attributeFilter:['src']});
            }
          }
          detail.append(question);
        }
      }

      function composeDockMenus() {
        toolMenu = node('map-tools-menu');
        toolList = toolMenu?.querySelector('.map-dock-popover') || null;
        if (!toolMenu || !toolList) return false;
        const viewPanel = node('map-view-menu')?.querySelector('.map-dock-popover');
        const tools = new Set(ACTIONS.tools);
        const aids = [...toolList.querySelectorAll(':scope > button')]
          .filter(button => !tools.has(button.id) && !['btn-map-lettering','map-turn-reset'].includes(button.id));
        // Render Studio's way in was a sentence inside the Export menu, and
        // then a map aid as well. It is a workbench, not an aid: Tools ›
        // Artwork is its one door (UI audit 1.2), and the sentence goes.
        node('export-dropdown-menu')?.querySelector('[data-capability-task="render_studio"]')
          ?.closest('.capability-crosslink')?.remove();
        if (viewPanel && aids.length) {
          const group = element('div', 'world-view-aids');
          group.id = 'world-view-aids';
          const heading = element('strong', 'world-view-aids-title', t('Map aids'));
          heading.dataset.i18n = 'Map aids';
          group.append(heading);
          const row = element('div', 'world-view-aids-row');
          // The planet card is shown or hidden like any other aid, so its
          // switch is the first cell of the same grid, not a row of its own.
          const planet = node('btn-toggle-planet');
          if (planet) row.appendChild(planet);
          for (const button of aids) row.appendChild(button);
          // Detail preview waits for a rectangle drawn on the map, so the
          // menu over the map gets out of the way, as the second link to it
          // under Sharpen as I zoom did before it went (UI audit 1.1).
          // Found among the aids: they now sit in the row, which is not in
          // the page yet, so the document cannot find them by id.
          listen(aids.find(button => button.id === 'btn-map-hd'), 'click', () => {
            const menu = node('map-view-menu');
            if (menu) menu.open = false;
          });
          const lettering = node('map-lettering-controls');
          const toggle = node('btn-map-lettering');
          if (lettering && toggle) {
            const showLettering = open => {
              lettering.hidden = !open;
              toggle.setAttribute('aria-expanded', String(open));
              win.AtlasMapDock?.instance?.resize();
            };
            showLettering(false);
            listen(toggle, 'click', () => {
              showLettering(lettering.hidden);
              if (!lettering.hidden) lettering.scrollIntoView({ block: 'nearest' });
            });
            // A fresh visit to Appearance starts compact; the choices themselves
            // keep using the original world-specific persistence controller.
            listen(node('map-view-menu'), 'toggle', event => {
              if (!event.currentTarget.open) showLettering(false);
            });
            row.appendChild(toggle);
          }
          // Icon-only cells keep their name for assistive technology and
          // say it in the app's own tip on hover and keyboard focus.
          for (const aid of row.children) {
            const name = aid.dataset.tipName || aid.dataset.i18n
              || aid.getAttribute('aria-label') || aid.textContent.trim();
            aid.classList.add('world-view-aid');
            aid.setAttribute('aria-label', name);
            aid.dataset.i18nAttrs = [...new Set([
              ...(aid.dataset.i18nAttrs || '').split(' ').filter(Boolean), 'aria-label',
            ])].join(' ');
            aid.dataset.tipName ||= name;
          }
          group.appendChild(row);
          if (lettering) group.appendChild(lettering);
          /* Two columns where the window is wide (world-workspace.css): how
             the map is drawn on the left; on the right the aids, then how
             finely it is drawn (Detail and Sharpen as I zoom, beside the
             aids' Detail preview), then Borders and places folded at the
             foot, so at 1280 x 800 the two columns are of a height and all
             of it shows without scrolling (UI audit 3.3; owner, 27 Nov).
             One column, in that order, elsewhere. The menu has no title
             bar: its trigger, just below, already says Map appearance, as
             Tools' does. */
          // Found while they are still in the page, before the moves below.
          const political = node('map-political-layers');
          const detail = [
            node('map-detail-control'), node('map-detail-status-line'),
            viewPanel.querySelector(':scope > .map-sharpen-control'),
          ].filter(Boolean);
          const main = element('div', 'world-view-main');
          main.append(...viewPanel.children);
          const side = element('div', 'world-view-side');
          side.appendChild(group);
          if (detail.length) {
            const fineness = element('div', 'world-view-detail');
            fineness.append(...detail);
            side.appendChild(fineness);
          }
          if (political) side.appendChild(political);
          viewPanel.append(main, side);
          describeView(viewPanel, row);
        }
        // The View trigger was one word for three things -- appearance,
        // map aids and the planet. Its popover was already titled Map
        // appearance; the trigger now says so.
        const viewSummary = node('map-view-menu')?.querySelector('summary');
        if (viewSummary) {
          viewSummary.replaceChildren(...dockLabel('Map appearance', 'Appearance'));
          viewSummary.setAttribute('aria-label', t('Map appearance'));
          viewSummary.dataset.i18nAttrs = 'aria-label';
          viewSummary.nextElementSibling?.setAttribute?.('aria-label', t('Map appearance options'));
        }
        for (const [panelId, label] of Object.entries(TOOL_LABELS)) {
          const control = workbenchButton(panelId);
          const text = control?.querySelector('span') || null;
          if (text) text.textContent = label;
          else if (control) control.textContent = label;
        }
        // A short desk can fit four runs of compact actions (map-dock.js).
        toolColumns = [0, 1, 2, 3].map(() => element('div', 'world-tool-column'));
        const purpose = (parent, key) => {
          if (!parent) return;
          const help = element('p', 'dock-purpose', t(key));
          help.dataset.i18n = key;
          parent.prepend(help);
        };
        purpose(viewPanel, 'Appearance changes presentation.');
        purpose(toolList, 'Pick an instrument.');
        toolList.append(...toolColumns);
        listen(toolList, 'focusin', event => {
          if (toolList.scrollHeight > toolList.clientHeight) {
            event.target.scrollIntoView({block:'nearest', inline:'nearest'});
          }
        });
        TOOL_GROUPS.forEach((group, index) => {
          const controls = group.ids.map(node).filter(Boolean);
          if (!controls.length) return;
          // Explicit columns scroll together vertically. CSS multi-column
          // fragmentation could create an off-screen third column at large text.
          const section = element('div', 'world-tool-section');
          const heading = element('p', 'world-tool-group', t(group.title));
          heading.id = `world-tool-group-${index}`;
          heading.dataset.i18n = group.title;
          section.setAttribute('role', 'group');
          section.setAttribute('aria-labelledby', heading.id);
          section.appendChild(heading);
          toolColumns[0].appendChild(section);
          groupSections.push({ section, ids: group.ids });
          for (const control of controls) {
            section.appendChild(control);
            bindTool(control);
            const note = TOOL_NOTES[control.id];
            if (note) {
              // The tile's own tip already says it to a screen reader.
              const line = element('p', 'world-task-note', t(note));
              line.dataset.i18n = note;
              line.setAttribute('aria-hidden', 'true');
              section.appendChild(line);
              toolNotes.set(control, line);
            }
          }
        });
        const footed = TOOL_FOOTER.map(node).filter(Boolean);
        if (footed.length) {
          const foot = element('div', 'world-tool-footer');
          for (const control of footed) {
            foot.appendChild(control);
            bindTool(control);
          }
          toolList.appendChild(foot);
        }
        listen(toolList, 'click', handleActionChoice, true);
        listen(node('btn-open-sculptor'), 'click', () => win.AtlasMapSketches?.closeWorldTools(), true);
        listen(toolList, 'click', handleActionClick);
        listen(toolMenu, 'toggle', () => {
          // Closing tucks a focus's Other tools again.
          if (!toolMenu.open) {
            othersOpen = false;
            cueTools();
            return;
          }
          clearToolsCue();
          userActionRevision += 1;
          syncToolSections();
        });
        // A window resized across the three-column width deals the sections
        // out again the next time the menu is looked at, or now if it is open.
        listen(win, 'resize', () => {
          if (toolMenu.open) syncToolSections();
        });
        watchToolVisibility();
        listen(win, 'atlas:workspace-focus-changed', () => {
          othersOpen = false;
          arrangeFocus();
        });
        arrangeFocus();
        return true;
      }

      /* A focus's section leads the first column; its last entry shows or
         tucks the task groups. Under Everything it is taken out. */
      function buildFocusSection() {
        if (focusSection) return toolColumns[0].prepend(focusSection);
        focusSection = element('div', 'world-tool-section world-tool-focus');
        focusHeading = element('p', 'world-tool-group');
        focusHeading.id = 'world-tool-group-focus';
        focusSection.setAttribute('role', 'group');
        focusSection.setAttribute('aria-labelledby', focusHeading.id);
        focusMore = element('button', 'surface-more world-tool-others');
        focusMore.type = 'button';
        focusMore.setAttribute('data-focus-more', '');
        focusSection.append(focusHeading, focusMore);
        toolColumns[0].prepend(focusSection);
        listen(focusMore, 'click', () => {
          othersOpen = !othersOpen;
          syncToolSections();
        });
      }

      function placeTool(control, section, before = null) {
        section.insertBefore(control, before);
        const line = toolNotes.get(control);
        if (line) section.insertBefore(line, before);
      }

      // Every tool back in its group, then the focus's lead moved (never
      // copied) into the focus section, in the focus's order.
      function arrangeFocus() {
        if (!toolList || !toolColumns) return;
        const focus = win.AtlasWorkspaceFocus?.instance;
        const pinned = (focus?.lead?.('tools') || []).filter(id => ACTIONS.tools.includes(id))
          .map(node).filter(Boolean);
        for (const { section, ids } of groupSections) {
          for (const control of ids.map(node).filter(Boolean)) {
            if (!pinned.includes(control)) placeTool(control, section);
          }
          // Essentials' "More tools" stays last.
          const depthMore = section.querySelector(':scope > [data-depth-more]');
          if (depthMore) section.appendChild(depthMore);
        }
        if (!pinned.length) {
          focusSection?.remove();
          syncToolSections();
          return;
        }
        buildFocusSection();
        for (const control of pinned) placeTool(control, focusSection, focusMore);
        const heading = focus.heading();
        focusHeading.textContent = t(heading);
        focusHeading.dataset.i18n = heading;
        syncToolSections();
      }

      /* A tool can be put away by the world's mode (a disc world has no
         globe to turn or cut: continent-maps.css), by the Essentials depth
         or by its own controller, each its own way. The Tools menu reads
         what is shown rather than why: a closer map's line goes with its
         tile, a heading over no tiles goes with them, and the sections
         left share the two columns evenly, in their order. */
      function showWorkingMapLibrary() {
        return Promise.resolve(win.switchTab?.('region-project', { refresh: true })).then(() => {
          const library = node('region-project-library');
          if (library) { library.open = true; library.scrollIntoView?.({ block: 'nearest' }); }
        });
      }

      function toolShown(control) {
        if (control.hidden || control.classList.contains('hidden')) return false;
        return win.getComputedStyle?.(control)?.display !== 'none';
      }

      /* How many columns the menu shows (world-workspace.css). */
      function toolColumnCount() {
        if (toolList.hasAttribute('data-four-columns')) return 4;
        const declared = Number.parseInt(
          win.getComputedStyle?.(toolList)?.getPropertyValue?.('--world-tool-columns') || '', 10);
        return declared >= 1 && declared <= toolColumns.length ? declared : 2;
      }

      /* The split of `weights` into at most `count` runs in reading order
         that leaves the tallest run shortest, each run holding something
         shown: the index each run after the first starts at. Between splits
         as tall, the one whose runs are most alike wins, so no column is
         left short beside two full ones (owner, 27 Nov). */
      function balancedSplits(weights, count) {
        let best = { tallest: Infinity, spread: Infinity, starts: [] };
        const place = (from, left, starts, runs) => {
          const rest = weights.slice(from).reduce((sum, weight) => sum + weight, 0);
          if (left === 1 || !rest) {
            const all = rest ? [...runs, rest] : runs;
            const tallest = Math.max(0, ...all);
            const spread = all.reduce((sum, run) => sum + run * run, 0);
            if (tallest < best.tallest - 1e-9
              || (tallest < best.tallest + 1e-9 && spread < best.spread - 1e-9)) {
              best = { tallest, spread, starts };
            }
            return;
          }
          let run = 0;
          for (let end = from + 1; end < weights.length; end += 1) {
            run += weights[end - 1];
            if (run) place(end, left - 1, [...starts, end], [...runs, run]);
          }
          // Fewer runs than columns when there is too little to share.
          place(weights.length, 1, starts, rest ? [...runs, rest] : runs);
        };
        place(0, count, [], []);
        return best.starts;
      }

      function syncToolSections() {
        if (!toolList || !toolColumns) return;
        const sections = [...toolList.querySelectorAll('.world-tool-section')];
        // Read the whole menu before hiding lines. A write between two
        // getComputedStyle calls forces a fresh style pass per tool.
        const columns = toolColumnCount();
        const visibleTools = new Set([...toolList.querySelectorAll('.world-task-action')].filter(toolShown));
        // A tile is a row, its line half one, a heading a little more.
        const raw = sections.map(section => {
          let weight = 0;
          for (const control of section.querySelectorAll(':scope > .world-task-action')) {
            const shown = visibleTools.has(control);
            const line = toolNotes.get(control);
            if (line && line.hidden === shown) line.hidden = !shown;
            if (shown) weight += line ? 1.5 : 1;
          }
          if (section.hidden !== (weight === 0)) section.hidden = weight === 0;
          return weight;
        });
        // Under a focus whose tools show, the groups are tucked behind
        // Other tools until it is pressed, taking no room.
        const focusAt = sections.indexOf(focusSection);
        const tucking = focusAt >= 0 && raw[focusAt] > 0;
        let tuckedCount = 0;
        const weights = sections.map((section, index) => {
          const tucked = tucking && index !== focusAt && !othersOpen;
          section.classList.toggle('is-focus-tucked', tucked);
          if (tucking && index !== focusAt) {
            tuckedCount += [...section.querySelectorAll(':scope > .world-task-action')]
              .filter(control => visibleTools.has(control)).length;
          }
          return raw[index] && !tucked ? raw[index] + 0.6 + (index === focusAt ? 0.8 : 0) : 0;
        });
        if (focusMore) {
          focusMore.hidden = !tucking || !tuckedCount;
          const words = othersOpen ? t('Hide other tools') : t('Other tools · {count}', { count: tuckedCount });
          focusMore.textContent = words;
          focusMore.setAttribute('aria-label', words);
          focusMore.setAttribute('aria-expanded', String(othersOpen));
        }
        const starts = balancedSplits(weights, columns);
        const column = index => starts.filter(start => start <= index).length;
        const moved = sections.some((section, index) =>
          section.parentElement !== toolColumns[column(index)]);
        if (moved) sections.forEach((section, index) => toolColumns[column(index)].appendChild(section));
        // A column with nothing shown in it takes no room, and the menu
        // narrows to the columns left (world-workspace.css).
        for (const holder of toolColumns) {
          const empty = ![...holder.children].some(section => !section.hidden
            && !section.classList.contains('is-focus-tucked'));
          if (holder.hidden !== empty) holder.hidden = empty;
        }
        const shownColumns = toolColumns.filter(holder => !holder.hidden).length;
        toolList.style.setProperty('--world-tool-shown', String(Math.max(1, shownColumns)));
      }

      // What puts a tool away: a class or attribute on the body or the app
      // (a world's mode, the depth and its "More"), or on the tile itself.
      function watchToolVisibility() {
        if (!win.MutationObserver) return;
        let queued = false;
        const watcher = new win.MutationObserver(() => {
          // Opening always measures afresh. Body classes (including map
          // activity) must not lay out a closed menu on every frame.
          if (queued || !toolMenu.open) return;
          queued = true;
          const run = () => {
            queued = false;
            if (toolMenu.open) syncToolSections();
          };
          if (win.requestAnimationFrame) win.requestAnimationFrame(run);
          else run();
        });
        watcher.observe(toolList, { attributes: true, attributeFilter: ['data-four-columns'] });
        watcher.observe(doc.body, { attributes: true, attributeFilter: ['class'] });
        const app = node('app');
        if (app) {
          watcher.observe(app, {
            attributes: true, attributeFilter: ['class', 'data-surface', 'data-depth-open'],
          });
        }
        for (const control of ACTIONS.tools.map(node).filter(Boolean)) {
          watcher.observe(control, { attributes: true, attributeFilter: ['class', 'hidden', 'style'] });
        }
        observers.push(watcher);
      }

      /* The readout stack keeps the map's own key above the coordinate
         line, bottom left, where an author reads a map's scale. The planet
         stays a floating card at the top right; the View menu's Planet
         control shows and hides it. Neither is folded into a drawer. */
      function rehomeReadout() {
        const readout = node('map-dock-readout');
        if (!readout) return;
        const focusStatus = node('map-focus-status');
        if (focusStatus) readout.prepend(focusStatus);
        const line = element('div', 'world-readout-line');
        line.id = 'world-readout-line';
        for (const id of ['map-mouse-coords', 'map-hover-reading']) {
          const control = node(id);
          if (control) line.appendChild(control);
        }
        readout.appendChild(line);
        if (pickControls.length && win.MutationObserver) {
          const exit = element('button', 'btn btn-ghost btn-sm map-mode-exit');
          exit.type = 'button';
          exit.setAttribute('aria-keyshortcuts', 'Escape');
          exit.setAttribute('aria-describedby', 'map-mouse-coords');
          const position = element('span','map-mode-position');
          position.id = 'map-mode-position';
          const reset = node('map-turn-reset');
          line.append(position, exit);
          if (reset) line.insertBefore(reset,exit);
          // A tool that waits for a click on the map, chosen from the
          // keyboard, is answered from it too: the map's own cursor opens
          // with it (map-keyboard.js), and Escape puts both away.
          let byKey = '';
          let cursorFor = null;
          listen(doc, 'keydown', event => { byKey = event.key; }, true);
          listen(doc, 'pointerdown', () => { byKey = ''; }, true);
          const offerCursor = button => win.requestAnimationFrame?.(() => {
            if (button.getAttribute('aria-pressed') !== 'true') return;
            if (win.AtlasContinentMaps?.instance?.isOpen?.()) {
              node('continent-canvas')?.focus({preventScroll: true});
              return;
            }
            const cursor = node('keyboard-map-control');
            if (!cursor) return;
            cursorFor = button;
            cursor.dataset.keyboardRevealed = '';
            cursor.open = true;
            node('keyboard-map-surface')?.focus({preventScroll: true});
          });
          const leaveCursor = () => {
            const cursor = node('keyboard-map-control');
            const held = byKey === 'Escape' && cursor?.contains(doc.activeElement);
            cursorFor = null;
            if (!held) return;
            cursor.open = false;
            delete cursor.dataset.keyboardRevealed;
            toolMenu?.querySelector('summary')?.focus({preventScroll: true});
          };
          for (const button of pickControls) {
            // Turning the world waits for a drag, not for a place.
            if (button.id === 'btn-turn-world') continue;
            listen(button, 'click', event => { if (event.detail === 0 && byKey && !releasing) offerCursor(button); });
          }
          const syncPick = () => {
            const current = pickControls.find(button => button.getAttribute('aria-pressed') === 'true');
            exit.hidden = !current;
            position.textContent = '';
            if (reset) reset.hidden = current?.id !== 'btn-turn-world';
            line.classList.toggle('has-map-mode', Boolean(current));
            if (cursorFor && cursorFor !== current) leaveCursor();
            if (!current) return;
            const done = current.id === 'btn-turn-world';
            // Hotspot and Atlas already include Escape in the instruction.
            const hasKey = ['btn-add-hotspot', 'btn-atlas-rectangle'].includes(current.id);
            exit.textContent = t(done ? 'Done' : 'Cancel') + (hasKey ? '' : ' · ' + t('Esc'));
            exit.dataset.tip = t(win.AtlasCommand.mapCommand(current.id, current).mode);
          };
          listen(exit, 'click', () => {
            if (endPick()) toolMenu?.querySelector('summary')?.focus({preventScroll: true});
          });
          const watchPick = new win.MutationObserver(syncPick);
          for (const button of pickControls) watchPick.observe(button, {attributes:true, attributeFilter:['aria-pressed']});
          observers.push(watchPick);
          listen(win, 'atlas:interface-language-changed', syncPick);
          syncPick();
        }
        /* "Hover for coordinates" asks for a pointer a touch screen does
           not have: marked here, it stands down on coarse pointers
           (world-workspace.css), while coordinates, readings and a tool's
           instruction in the same chip still show (owner, 27 Nov). */
        const coords = node('map-mouse-coords');
        if (coords && win.MutationObserver) {
          const markHint = () => {
            const text = coords.textContent.trim();
            const hint = text.endsWith(t('Hover for coordinates')) || text.endsWith('Hover for coordinates');
            if (coords.classList.contains('is-hover-hint') !== hint) coords.classList.toggle('is-hover-hint', hint);
          };
          const hintWatch = new win.MutationObserver(markHint);
          hintWatch.observe(coords, { childList: true, characterData: true, subtree: true });
          observers.push(hintWatch);
          markHint();
        }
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
        for (const [buttonId, panelId, task] of [
          ['btn-close-world-overview', 'world-context-panel', 'world'],
          ['btn-close-map-library', 'generated-map-library', 'maps'],
        ]) {
          const close = node(buttonId);
          listen(close, 'click', () => {
            if (task === 'world') setWorldPanel(false);
            else hideCompetingPanel(panelId);
            syncFromPanels();
            doc.querySelector(`[data-world-task="${task}"]`)?.focus({ preventScroll: true });
          });
          listen(node(panelId), 'keydown', event => {
            if (event.key !== 'Escape' || event.defaultPrevented) return;
            if (event.target?.matches?.('input[type="search"]') && event.target.value) return;
            event.preventDefault();
            close?.click();
          });
        }
        for (const [buttonId, panelId] of [
          ['btn-close-render-studio', 'render-studio'],
          ['btn-close-sculptor', 'editor-toolbar'],
        ]) {
          listen(node(buttonId), 'click', event => {
            event.preventDefault();
            event.stopPropagation();
            // Read before the panel goes: focus returns to what opened it,
            // as Escape does, rather than falling off the page.
            const opener = panelOpener(panelId);
            closeWorkbench(panelId);
            opener?.focus?.({ preventScroll: true });
          });
        }
        // Opened from the keyboard, the Sculptor takes the focus, as Render
        // Studio and the labs do: Tab went on through the whole page first.
        listen(node('btn-open-sculptor'), 'click', event => {
          if (event.detail !== 0 || doc.activeElement !== event.currentTarget
              || !event.currentTarget.matches?.(':focus-visible')) return;
          win.requestAnimationFrame?.(() => {
            const panel = node('editor-toolbar');
            if (panel?.open) panel.querySelector('summary')?.focus({ preventScroll: true });
          });
        });
      }

      /* Escape puts the front tool panel away (fresh-eyes walk, Delta V16),
         but only when nothing else wants the key: a stroke, drag or gesture
         in progress, an open dialog or popover, a field being typed in, or
         a map tool waiting for a click all keep Escape for themselves. The
         panel's own close runs, and focus goes back to what opened it. */
      const TEXT_ENTRY = 'textarea, select, [contenteditable="true"], '
        + 'input:not([type="range"]):not([type="checkbox"]):not([type="radio"]):not([type="button"])';
      const ESCAPE_OWNERS = 'dialog[open], [aria-modal="true"]:not([hidden]):not(.hidden), '
        + '.map-dock-menu[open], .map-download-menu[open], #export-dropdown-menu:not(.hidden), '
        + '#map-viewport:is(.is-hd-arming, .is-measuring, .is-picking-closeup, .is-panning)';
      let pointerHeld = false;

      function escapeIsFree(event) {
        if (event.key !== 'Escape' || event.defaultPrevented || pointerHeld) return false;
        if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return false;
        if (!node('tab-studio')?.classList?.contains('active')) return false;
        if (doc.body?.classList?.contains('world-map-focused')) return false;
        if (event.target?.closest?.(TEXT_ENTRY)) return false;
        // Shown, not merely marked: a closed title screen keeps its markup.
        const owners = doc.querySelectorAll?.(ESCAPE_OWNERS) || [];
        if ([...owners].some(owner => owner.getClientRects?.().length)) return false;
        try {
          if (doc.querySelector?.(':popover-open')) return false;
        } catch (_error) { /* No popover API: nothing can be open. */ }
        return true;
      }

      // The panel holding focus, else the newest unpinned one, else the pin.
      function frontToolPanel() {
        const open = PRIMARY_PANELS.filter(panelIsOpen);
        const holding = open.find(id => node(id)?.contains?.(doc.activeElement));
        return holding || open.filter(id => id !== pinnedPanel()).at(-1) || open.at(-1) || null;
      }

      function panelOpener(panelId) {
        if (panelId === 'generated-map-library') return doc.querySelector('[data-world-task="maps"]');
        const button = workbenchButton(panelId);
        const menu = button?.closest?.('details');
        if (button) return menu && !menu.open ? menu.querySelector('summary') : button;
        // The labs are opened from the Tools menu, which closed behind them:
        // its trigger stands where their buttons were (restoreFocusToTools).
        return PANEL_TASK[panelId] === 'tools' ? toolMenu?.querySelector('summary') : null;
      }

      function closeWorldOverview() {
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        if (!layout || layout.classList.contains('world-panel-collapsed')
            || !node('world-context-panel')?.getClientRects?.().length) return false;
        setWorldPanel(false);
        syncFromPanels();
        doc.querySelector('[data-world-task="world"]')?.focus?.({ preventScroll: true });
        return true;
      }

      /* After the tool panels, Escape goes on down the stack: the World
         overview closes, then the planet card folds to its header. Each
         press puts one thing away, so the map is never more than a few
         presses from bare. Reports whether something was put away. */
      function closeAmbientPanel() {
        if (closeWorldOverview()) return true;
        const planet = node('world-planet');
        if (planet && !planet.classList.contains('is-folded')
            && !planet.classList.contains('is-put-away')
            && planet.getClientRects?.().length) {
          node('btn-fold-planet')?.click();
          node('btn-unfold-planet')?.focus?.({ preventScroll: true });
          return true;
        }
        return false;
      }

      // Reports whether a panel was open to put away.
      function closeFrontToolPanel() {
        const panelId = frontToolPanel();
        if (!panelId) return false;
        const opener = panelOpener(panelId);
        if (WORKBENCH_BUTTONS[panelId]) {
          closeWorkbench(panelId);
        } else {
          const close = node(panelId)?.querySelector?.('[data-panel-close]');
          if (close) close.click();
          else hideCompetingPanel(panelId);
        }
        syncFromPanels();
        opener?.focus?.({ preventScroll: true });
        return true;
      }

      function closeFrontPanel(event) {
        if (!escapeIsFree(event)) return;
        // Controllers that answer Escape (the Sculptor's gestures, a picker,
        // the Close-up) mark it handled as it passes; they all run first.
        win.setTimeout?.(() => {
          if (event.defaultPrevented) return;
          if (!closeFrontToolPanel()) closeAmbientPanel();
        }, 0);
      }

      function wireEscapeClose() {
        listen(doc, 'pointerdown', () => { pointerHeld = true; }, true);
        listen(win, 'pointerup', () => { pointerHeld = false; }, true);
        listen(win, 'pointercancel', () => { pointerHeld = false; }, true);
        listen(win, 'blur', () => { pointerHeld = false; });
        listen(doc, 'keydown', closeFrontPanel);
      }

      /* Focus holds the view, so it sits with zoom in the map's bottom-left
         corner (map-dock.js), before the toolbar switch. It is Fullscreen
         too (world-panel-manager.js), so the shell's own Fullscreen button
         follows it there, hidden, as the mechanism Focus clicks. */
      function rehomeFocusAction() {
        const focus = node('btn-focus-map');
        const host = node('map-viewport');
        const tools = host?.closest('.studio-layout')?.querySelector('.map-hud-tools');
        if (!focus || !tools) return;
        focus.classList.add('world-dock-focus');
        const corner = node('map-dock-corner');
        const fullscreen = tools.querySelector('.map-fullscreen-toggle');
        if (corner) {
          corner.insertBefore(focus, node('btn-map-toolbar'));
          if (fullscreen) {
            fullscreen.hidden = true;
            focus.after(fullscreen);
          }
        } else if (fullscreen) {
          fullscreen.hidden = true;
          fullscreen.before(focus);
        } else {
          tools.appendChild(focus);
        }
        addEditMapAction(tools);
      }

      /* "Sculpt terrain" on the bar, and only there. Sculpt is the only way
         to change a saved world from here; it was a dock button that pressed
         a second Sculpt tile in the Tools menu, so the author met it twice
         (a tester: "keep at one place"). The real button -- its id, its
         keyboard shortcut and its controller -- now lives on the bar between
         Map appearance and Export, where it is drawn, so Tab meets the bar
         in the order the eye does (fresh-eyes walk, Delta V16). */
      function addEditMapAction(tools) {
        const sculptor = workbenchButton('editor-toolbar');
        const view = tools.parentElement?.querySelector(':scope > .map-hud-view');
        const group = view || tools;
        if (!sculptor || sculptor.parentElement === group) return;
        sculptor.classList.remove('world-task-action');
        sculptor.classList.add('btn', 'btn-ghost', 'btn-sm', 'hud-action',
          'world-dock-edit');
        sculptor.replaceChildren(...dockLabel(TOOL_LABELS['editor-toolbar'], 'Sculpt'));
        sculptor.setAttribute('aria-label', TOOL_LABELS['editor-toolbar']);
        sculptor.dataset.i18nAttrs = 'aria-label title';
        sculptor.dataset.worldEditMap = '';
        sculptor.title = t('Reshape the ground and place towns; changes the saved world.');
        if (view) {
          view.insertBefore(sculptor, node('map-view-menu')?.parentElement === view
            ? node('map-view-menu').nextSibling : view.firstChild);
        } else {
          tools.insertBefore(sculptor, node('map-tools-menu')?.parentElement === tools
            ? node('map-tools-menu') : null);
        }
      }

      /* The scope ledge: one line under a tool's header saying what it
         operates on and, for the two that change something, whether those
         changes are pending or saved. Tool panels also carry the pin. */
      function pinnedPanel() {
        return typeof win.pinnedWorldPanel === 'function'
          ? win.pinnedWorldPanel() : null;
      }

      function syncPins() {
        const pinned = pinnedPanel();
        for (const pin of doc.querySelectorAll?.('.world-tool-pin') || []) {
          const on = pin.dataset.pinPanel === pinned;
          pin.setAttribute('aria-pressed', String(on));
          pin.textContent = t('Keep open');
          pin.title = on
            ? t('Unpin: the next tool you open replaces this one')
            : t('Keep this panel open beside the next tool, to compare them');
        }
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        if (layout) {
          if (pinned) layout.dataset.worldPinned = pinned;
          else delete layout.dataset.worldPinned;
        }
      }

      function renderScope(ledge, panelId) {
        const source = SCOPE_SOURCES[panelId] ? node(SCOPE_SOURCES[panelId]) : null;
        const reading = scopeState(panelId, source);
        if (!reading) return;
        ledge.dataset.toolScope = reading.kind;
        ledge.dataset.toolState = reading.state || '';
        ledge.querySelector('.world-tool-scope').textContent = reading.name;
        ledge.querySelector('.world-tool-state').textContent = reading.text;
      }

      function addScopeLedges() {
        for (const panelId of Object.keys(TOOL_SCOPES)) {
          const panel = node(panelId);
          if (!panel || panel.querySelector(':scope .world-tool-ledge')) continue;
          // A view that cannot be pinned would carry an empty line.
          if (TOOL_SCOPES[panelId].kind === 'view' && !pinnable(panelId)) continue;
          const ledge = element('div', 'world-tool-ledge');
          ledge.id = `${panelId}-scope`;
          ledge.setAttribute('role', 'note');
          const reading = element('span', 'world-tool-reading');
          reading.append(element('span', 'world-tool-scope'),
            element('span', 'world-tool-state'));
          ledge.appendChild(reading);
          ledge.querySelector('.world-tool-state').setAttribute('role', 'status');
          if (pinnable(panelId)) {
            const pin = element('button', 'world-tool-pin', t('Keep open'));
            pin.type = 'button';
            pin.dataset.pinPanel = panelId;
            pin.setAttribute('aria-pressed', 'false');
            ledge.appendChild(pin);
          }
          // Inside a workbench's <summary>, a click on the line would fold
          // the workbench; the line is a statement, not a handle.
          listen(ledge, 'click', event => {
            if (!ledge.closest('summary')) {
              if (!event.target.closest('.world-tool-pin')) return;
            } else {
              event.preventDefault();
            }
            const pin = event.target.closest('.world-tool-pin');
            if (!pin) return;
            event.stopPropagation();
            const on = pinnedPanel() === panelId;
            win.pinWorldPanel?.(on ? null : panelId);
            syncPins();
          });
          const head = panel.querySelector(
            ':scope > summary, :scope > .explorer-panel-head, :scope > .cell-inspector-head');
          if (panelId === 'render-studio' && head?.matches('summary')) head.after(ledge);
          else if (head) head.appendChild(ledge);
          else panel.prepend(ledge);
          panel.setAttribute('aria-describedby', [
            panel.getAttribute('aria-describedby'), ledge.id,
          ].filter(Boolean).join(' '));
          renderScope(ledge, panelId);
          const source = SCOPE_SOURCES[panelId] ? node(SCOPE_SOURCES[panelId]) : null;
          if (source && win.MutationObserver) {
            const watcher = new win.MutationObserver(() => renderScope(ledge, panelId));
            watcher.observe(source, { childList: true, characterData: true, subtree: true,
              attributes: true, attributeFilter: ['data-save-state', 'data-save-version', 'data-count'] });
            observers.push(watcher);
          }
        }
        listen(doc, 'atlas:world-panel-pinned', syncPins);
        syncPins();
      }

      /* Map layers' Download menu folds when a download is chosen or the
         author clicks elsewhere, as the dock's own menus do. */
      function wireDownloadMenu() {
        const menu = node('map-download-menu');
        if (!menu) return;
        listen(menu, 'click', event => {
          if (event.target.closest?.('a, button')) menu.open = false;
        });
        listen(doc, 'pointerdown', event => {
          if (menu.open && !menu.contains(event.target)) menu.open = false;
        }, true);
      }

      function pinnable(panelId) {
        const allowed = win.AtlasWorldPanelManager?.PINNABLE_PANELS;
        return allowed ? allowed.has(panelId) : PANEL_TASK[panelId] === 'tools';
      }

      function buildShell() {
        const layout = node('tab-studio')?.querySelector('.studio-layout');
        const panel = layout?.querySelector('.map-panel');
        if (!layout || !panel) return false;

        rail = element('nav', 'world-task-rail is-folded');
        rail.id = 'world-task-rail';
        rail.setAttribute('aria-label', t('World workspace modes'));
        /* On a phone the rail and its row of saved tools took two rows over
           the map; they fold behind this one button, one tap away, and stay
           available until folded again (owner, 27 Nov). Wider, the button is
           not drawn and the rail shows as it always has (world-workspace.css). */
        const fold = element('button', 'world-task-button world-task-fold');
        fold.type = 'button';
        fold.setAttribute('aria-expanded', 'false');
        fold.setAttribute('aria-controls', rail.id);
        const foldLabel = element('span', '', t('Map tasks'));
        foldLabel.dataset.i18n = 'Map tasks';
        fold.append(icon('i-more'), foldLabel);
        const setFolded = folded => {
          rail.classList.toggle('is-folded', folded);
          rail.closest('.studio-layout')?.classList.toggle('task-rail-folded', folded);
          fold.setAttribute('aria-expanded', String(!folded));
        };
        listen(fold, 'click', () => setFolded(!rail.classList.contains('is-folded')));
        rail.appendChild(fold);
        for (const task of TASKS) rail.appendChild(taskButton(task));
        const savedViews = node('btn-map-views');
        const finder = node('btn-place-finder');
        const savedTools = element('div', 'world-task-saved-tools');
        if (savedViews) savedTools.appendChild(savedViews);
        if (finder) savedTools.appendChild(finder);
        if (node('finder-return')) savedTools.appendChild(node('finder-return'));
        if (node('btn-submaps')) savedTools.appendChild(node('btn-submaps'));
        const chronicle = node('btn-map-chronicle');
        if (chronicle) savedTools.appendChild(chronicle);
        rail.appendChild(savedTools);
        // The rail wraps to two rows at 960 px, and on a phone its saved
        // tools are a row of their own. The body has its height because the
        // body computes --world-drawer-top from it: that is the one place
        // every drawer, card and bar under the rail starts.
        if (typeof win.ResizeObserver === 'function') {
          const measure = new win.ResizeObserver(() => {
            const railHeight = Math.ceil(rail.getBoundingClientRect().height);
            if (railHeight) doc.body.style.setProperty('--world-rail-measured', `${railHeight}px`);
            const hint = node('untried-tools')?.getBoundingClientRect?.().width || 0;
            layout.style.setProperty('--world-hint-width', `${Math.ceil(hint)}px`);
            const height = savedTools.getBoundingClientRect().height;
            if (height > 0) layout.style.setProperty('--world-saved-tools-height', `${Math.ceil(height)}px`);
            else layout.style.removeProperty('--world-saved-tools-height');
          });
          measure.observe(savedTools);
          measure.observe(rail);
          if (node('untried-tools')) measure.observe(node('untried-tools'));
        }
        const children = element('button', 'hud-action');
        children.id = 'btn-saved-child-maps';
        children.type = 'button';
        children.setAttribute('aria-label', t('Working maps'));
        children.title = t('Your own map of one area for notes, pins and routes, to refine and sculpt; the world is unchanged');
        children.dataset.i18nAttrs = 'aria-label title';
        const childrenLabel = element('span', '', t('Working maps'));
        childrenLabel.dataset.i18n = 'Working maps';
        children.append(childrenLabel);
        listen(children, 'click', () => {
          hideToolsMenu();
          const maps = win.AtlasContinentMaps?.instance;
          if (maps?.isOpen()) win.AtlasEditorBridge?.showLocalWorkingMaps?.(maps);
          else showWorkingMapLibrary();
        });
        panel.appendChild(children);

        layout.prepend(rail);
        composeDockMenus();
        wireDownloadMenu();
        addScopeLedges();
        wireWorkbenchCloses();
        wireEscapeClose();
        rehomeFocusAction();
        rehomeReadout();
        listen(doc, 'pointerdown', () => { userActionRevision += 1; }, true);
        listen(doc, 'keydown', () => { userActionRevision += 1; }, true);
        // Built before the reader's language loaded, the rail's name and the
        // tools' Keep open pins are said again once it arrives.
        listen(win, 'atlas:interface-language-changed', () => {
          rail.setAttribute('aria-label', t('World workspace modes'));
          syncPins();
          // Named with t() when built, so in whatever language was loaded
          // then: say them again in the one chosen now.
          const viewSummary = node('map-view-menu')?.querySelector('summary');
          viewSummary?.setAttribute('aria-label', t('Map appearance'));
          viewSummary?.nextElementSibling?.setAttribute?.('aria-label', t('Map appearance options'));
          // Each tool's scope line ("Edits the drawing · saved · version 1").
          doc.querySelectorAll('.world-tool-ledge').forEach(ledge =>
            renderScope(ledge, ledge.id.replace(/-scope$/, '')));
        });
        return true;
      }

      function init() {
        if (active || !buildShell()) return controller;
        active = true;
        listen(doc, 'click', event => {
          if (event.target.closest?.('[data-measure-draft="resume"], #btn-open-sculptor')) endPick();
        }, true);
        listen(doc, 'click', event => {
          const shortcut = event.target.closest?.('[data-terrain-workshop]');
          if (!shortcut) return;
          const id = {erosion: 'erosion-lab-panel', coasts: 'coast-lab-panel',
                      climate: 'climate-lab-panel',
                      sculpt: 'editor-toolbar'}[shortcut.dataset.terrainWorkshop];
          if (!id || !active) return;
          event.preventDefault();
          if (!panelIsOpen(id)) workbenchButton(id)?.click();
          const panel = node(id);
          const focus = panel?.querySelector?.('button, input, select, summary');
          focus?.focus?.();
        });
        // The Labs' "Return to pending Sculpt edits" shows only while there
        // are edits waiting: on a world with none it offered a way back to
        // nothing (editor.js updateEditsBadge says how many).
        listen(node('edit-terrain'), 'click', () => node('btn-open-sculptor')?.click());
        // `waiting` also counts the story pins already saved, which the same
        // button takes into the maps: it said (0) beside "1 change pending".
        const syncSculptReturn = (count, waiting = count) => {
          const review = node('btn-apply-resimulate');
          if (review) review.dataset.pending = waiting;
          for (const link of doc.querySelectorAll('[data-terrain-workshop="sculpt"]')) link.hidden = !(count > 0);
        };
        syncSculptReturn(0);
        listen(doc, 'cartovox:pending-edits', event =>
          syncSculptReturn(Number(event.detail?.pending) || 0, Number(event.detail?.waiting ?? event.detail?.pending) || 0));
        doc.body?.classList.add('world-workspace-ready');
        clearPanels();
        setWorldPanel(false);
        setActiveTask(null);
        if (win.MutationObserver) {
          bindLayoutState();
          observer = new win.MutationObserver(handlePanelMutations);
          // Only the panel roots decide which task is open. Watching every
          // overlay class also reselected a panel as its contents changed.
          const layout = node('tab-studio').querySelector('.studio-layout');
          for (const source of [layout, ...Object.keys(PANEL_TASK).map(node)]) {
            if (source) observer.observe(source, { attributes: true, attributeFilter: ['class', 'open'] });
          }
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
        pickControls.length = 0;
        rail?.remove?.();
        clearToolsCue();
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
        activePick, endPick,
        panelIsOpen,
        // A continent or region map over the World map: its Escape puts these
        // away before the map (continent-maps.js onKey).
        closeOpenPanel: () => closeFrontToolPanel() || closeWorldOverview(),
        activeTask: () => activeTask,
        isInitialized: () => active,
      });
      return controller;
    }

    return {
      create, TASKS, ACTIONS, PANEL_TASK, PRIMARY_PANELS, TOOL_GROUPS, TOOL_FOOTER, TOOL_NOTES, TOOL_AIDS,
      TOOL_SCOPES, SCOPE_NAMES, scopeState, sculptScopeState, drawingScopeState,
    };
  }));

if (typeof document !== 'undefined') {
  let controller = null;
  /* The shell composes the Tools and Map appearance menus and puts Focus
     in the zoom corner. Those nodes are made by map-dock.js, which now
     loads with the World workspace, after this file. Start only once that
     dock exists: at Library boot it does not, and a first init without
     the menus would never run again. */
  const start = () => {
    if (!globalThis.AtlasMapDock?.instance) return controller;
    if (!controller) {
      controller = globalThis.AtlasWorldWorkspace.create({
        document, window,
      });
      globalThis.AtlasWorldWorkspaceController = controller;
    }
    controller.init();
    return controller;
  };
  globalThis.AtlasWorldWorkspace = Object.freeze({
    ...globalThis.AtlasWorldWorkspace,
    start,
  });
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
}
