/* CartoVox World workspace panels, focus mode, and planet visibility. */
(function attachAtlasWorldPanelManager(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldPanelManager = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldPanelManagerModule() {
    'use strict';

    const PLANET_VISIBLE_KEY = 'cartovox.worldPlanetVisible';
    const MAP_FOCUS_KEY = 'cartovox.worldMapFocused';
    const MAP_LIBRARY_ID = 'generated-map-library';
    const WORKBENCHES = Object.freeze([
      Object.freeze(['btn-open-sculptor', 'editor-toolbar']),
      Object.freeze(['btn-open-render', 'render-studio']),
    ]);
    const WORLD_PANEL_ZONES = Object.freeze({
      left: Object.freeze(['lore-overlay-panel']),
      right: Object.freeze([
        MAP_LIBRARY_ID,
        'editor-toolbar',
        'render-studio',
        'cell-inspector',
        'lore-feature-card',
        'deposits-panel',
        'region-explorer',
        'climate-lab-panel',
        'weather-year-panel',
        'director-audit-panel',
        'erosion-lab-panel',
        'planet-advisor-panel',
      ]),
      bottom: Object.freeze(['map-measure-panel']),
    });
    const WORLD_PANEL_CONTROLS = Object.freeze({
      'editor-toolbar': 'btn-open-sculptor',
      'render-studio': 'btn-open-render',
      'climate-lab-panel': 'btn-climate-lab',
      'weather-year-panel': 'btn-weather-year',
      'director-audit-panel': 'btn-director-audit',
      'erosion-lab-panel': 'btn-erosion-lab',
      'planet-advisor-panel': 'btn-planet-advisor',
    });
    const RESTORABLE_RIGHT_PANELS = new Set([
      MAP_LIBRARY_ID, 'editor-toolbar', 'render-studio',
    ]);

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const storage = context.storage;
      const listeners = [];
      const initialized = new Set();
      let focusedWorldWorkspace = null;
      let closingRightEdge = false;
      let libraryTimer = null;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function dispose() {
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        if (libraryTimer != null) context.clearTimeout?.(libraryTimer);
        libraryTimer = null;
        initialized.clear();
        focusedWorldWorkspace = null;
        doc.body?.classList?.remove('world-map-focused');
      }

      function planetIsVisible() {
        try {
          return !storage || storage.getItem(PLANET_VISIBLE_KEY) !== 'false';
        } catch (_error) {
          return true;
        }
      }

      function mapFocusIsPreferred() {
        try {
          return Boolean(storage && storage.getItem(MAP_FOCUS_KEY) === 'true');
        } catch (_error) {
          return false;
        }
      }

      function persistMapFocus(focused) {
        try {
          if (storage) storage.setItem(MAP_FOCUS_KEY, String(Boolean(focused)));
        } catch (_error) { /* private browsing: focus still works for the session */ }
      }

      function applyPlanetVisibility(visible) {
        const planet = node('world-planet');
        const button = node('btn-toggle-planet');
        planet?.classList?.toggle('is-put-away', !visible);
        if (button) {
          button.setAttribute?.('aria-pressed', String(visible));
          button.title = visible
            ? 'Hide the rotating planet' : 'Show the planet';
        }
        // The renderer sized itself while display:none, so reveal requires a
        // resize signal before its next frame.
        if (visible) win.dispatchEvent?.(new context.Event('resize'));
      }

      function setupPlanetToggle() {
        if (initialized.has('planet')) return controller;
        initialized.add('planet');
        const button = node('btn-toggle-planet');
        if (!button) return controller;
        applyPlanetVisibility(planetIsVisible());
        listen(button, 'click', handlePlanetToggle);
        return controller;
      }

      function handlePlanetToggle() {
        const next = !planetIsVisible();
        try { if (storage) storage.setItem(PLANET_VISIBLE_KEY, String(next)); }
        catch (_error) { /* private browsing: it works, it just will not last */ }
        applyPlanetVisibility(next);
      }

      function worldPanelZone(panelId) {
        return Object.entries(WORLD_PANEL_ZONES)
          .find(([_zone, ids]) => ids.includes(panelId))?.[0] || null;
      }

      function worldPanelIsOpen(panelId) {
        const panel = node(panelId);
        if (!panel) return false;
        if (panelId === MAP_LIBRARY_ID) {
          return !panel.classList?.contains('is-panel-collapsed');
        }
        if (panel.matches?.('details')) return Boolean(panel.open);
        return !panel.classList?.contains('hidden');
      }

      function rememberWorldRightPanel(panelId) {
        win.atlasLayout?.rememberPanelArrangement?.('world', {
          right: RESTORABLE_RIGHT_PANELS.has(panelId) ? panelId : null,
        });
      }

      function setMapLibraryOpen(open, options = {}) {
        const library = node(MAP_LIBRARY_ID);
        const toggle = node('btn-toggle-map-library');
        if (!library || !toggle) return;
        const currentlyOpen =
          !library.classList?.contains('is-panel-collapsed');
        if (currentlyOpen === Boolean(open)) return;
        if (win.atlasLayout?.setCollapsedPanel) {
          win.atlasLayout.setCollapsedPanel(
            MAP_LIBRARY_ID, !open, { persist: options.persist !== false });
          return;
        }
        closingRightEdge = true;
        toggle.click?.();
        closingRightEdge = false;
      }

      function closeMapLibrary(options = {}) {
        setMapLibraryOpen(false, options);
      }

      function openMapLibrary(options = {}) {
        claimWorldPanel(MAP_LIBRARY_ID, options);
        setMapLibraryOpen(true, options);
      }

      function hideWorldPanel(panelId, options = {}) {
        if (panelId === MAP_LIBRARY_ID) {
          closeMapLibrary(options);
          return;
        }
        const panel = node(panelId);
        if (!panel) return;
        if (panel.matches?.('details')) panel.open = false;
        else panel.classList?.add('hidden');
        const control = node(WORLD_PANEL_CONTROLS[panelId]);
        if (control?.matches?.('.workbench-toggle')) {
          control.setAttribute('aria-expanded', 'false');
        } else {
          control?.setAttribute?.(
            panelId === 'director-audit-panel'
              ? 'aria-expanded' : 'aria-pressed',
            'false');
        }
      }

      function showWorldPanel(panelId, options = {}) {
        if (panelId === MAP_LIBRARY_ID) {
          openMapLibrary(options);
          return;
        }
        const panel = node(panelId);
        if (!panel) return;
        claimWorldPanel(panelId, options);
        if (panel.matches?.('details')) panel.open = true;
        else panel.classList?.remove('hidden');
        const control = node(WORLD_PANEL_CONTROLS[panelId]);
        if (control?.matches?.('.workbench-toggle')) {
          control.setAttribute('aria-expanded', 'true');
        } else {
          control?.setAttribute?.(
            panelId === 'director-audit-panel'
              ? 'aria-expanded' : 'aria-pressed',
            'true');
        }
      }

      function claimWorldPanel(panelId, options = {}) {
        const zone = worldPanelZone(panelId);
        if (!zone) return false;
        WORLD_PANEL_ZONES[zone].forEach(otherId => {
          if (otherId !== panelId) hideWorldPanel(otherId, options);
        });
        if (zone === 'right' && options.persist !== false) {
          rememberWorldRightPanel(panelId);
        }
        return true;
      }

      function clearRightEdge(options = {}) {
        WORLD_PANEL_ZONES.right.forEach(
          panelId => hideWorldPanel(panelId, options));
        if (options.persist !== false) rememberWorldRightPanel(null);
      }

      function setWorkbenchOpen(panelId, open, options = {}) {
        if (open) claimWorldPanel(panelId, options);
        for (const [buttonId, id] of WORKBENCHES) {
          const panel = node(id);
          const button = node(buttonId);
          const wanted = open && id === panelId;
          if (panel) panel.open = wanted;
          button?.setAttribute?.('aria-expanded', String(wanted));
        }
        if (!open && options.persist !== false) rememberWorldRightPanel(null);
      }

      function setupRightEdgeExclusion() {
        if (initialized.has('right-edge')) return controller;
        initialized.add('right-edge');
        listen(node('btn-toggle-map-library'), 'click', handleLibraryToggle);
        return controller;
      }

      function handleLibraryToggle() {
        if (closingRightEdge) return;
        if (libraryTimer != null) context.clearTimeout?.(libraryTimer);
        libraryTimer = context.setTimeout?.(() => {
          libraryTimer = null;
          const library = node(MAP_LIBRARY_ID);
          if (library
              && !library.classList?.contains('is-panel-collapsed')) {
            claimWorldPanel(MAP_LIBRARY_ID);
          } else {
            rememberWorldRightPanel(null);
          }
        }, 0);
      }

      function captureWorldWorkspacePanels() {
        const openIn = zone => WORLD_PANEL_ZONES[zone]
          .find(panelId => worldPanelIsOpen(panelId)) || null;
        return {
          worldPanelCollapsed: Boolean(state.worldPanelCollapsed),
          left: openIn('left'),
          right: openIn('right'),
        };
      }

      function updateMapFocusAction() {
        const button = node('btn-focus-map');
        if (!button) return;
        const focused = Boolean(focusedWorldWorkspace);
        button.textContent = focused ? 'Restore workspace' : 'Focus map';
        button.setAttribute?.('aria-pressed', String(focused));
        button.title = focused
          ? 'Restore the panels, map key, and planet that were visible before focusing'
          : 'Hide panels, the visible-classes key, and the planet without losing their state';
        doc.body?.classList?.toggle('world-map-focused', focused);
      }

      function restoreFocusedWorldWorkspace(options = {}) {
        if (!focusedWorldWorkspace) return false;
        const snapshot = focusedWorldWorkspace;
        focusedWorldWorkspace = null;
        context.setWorldPanelCollapsed?.(
          snapshot.worldPanelCollapsed, { persist: false });
        WORLD_PANEL_ZONES.left.forEach(
          id => hideWorldPanel(id, { persist: false }));
        clearRightEdge({ persist: false });
        if (snapshot.left) showWorldPanel(snapshot.left, { persist: false });
        if (snapshot.right) showWorldPanel(snapshot.right, { persist: false });
        updateMapFocusAction();
        if (options.persist !== false) persistMapFocus(false);
        return true;
      }

      function discardWorldMapFocus() {
        restoreFocusedWorldWorkspace({ persist: false });
      }

      function focusWorldMap(options = {}) {
        if (!state.activeWorldId) return false;
        if (focusedWorldWorkspace) {
          return restoreFocusedWorldWorkspace(options);
        }
        focusedWorldWorkspace = captureWorldWorkspacePanels();
        context.setWorldPanelCollapsed?.(true, { persist: false });
        WORLD_PANEL_ZONES.left.forEach(
          id => hideWorldPanel(id, { persist: false }));
        clearRightEdge({ persist: false });
        updateMapFocusAction();
        if (options.persist !== false) persistMapFocus(true);
        return true;
      }

      /* Opening a world starts clean: no tool panel open and none
         remembered to reopen. The arrangement memory only ever served the
         same sitting (a panel kept while visiting another World tab); kept
         across opens it reopened the Sculptor -- and its settlement markers
         -- on every world the author opened afterwards, even after a
         restart. Layout choices (focus, collapsed sides) are not tools and
         are left alone. */
      function closeAllWorldTools() {
        setWorkbenchOpen(null, false, { persist: false });
        WORLD_PANEL_ZONES.left.forEach(
          panelId => hideWorldPanel(panelId, { persist: false }));
        WORLD_PANEL_ZONES.bottom.forEach(
          panelId => hideWorldPanel(panelId, { persist: false }));
        clearRightEdge({ persist: true });
        // Focus is a layout preference the author chose, not a tool: it
        // still greets them.
        if (!focusedWorldWorkspace && mapFocusIsPreferred()) {
          focusWorldMap({ persist: false });
        }
      }

      function restoreWorldPanelArrangement() {
        if (focusedWorldWorkspace) return;
        const saved = win.atlasLayout?.panelArrangement?.('world');
        if (RESTORABLE_RIGHT_PANELS.has(saved?.right)) {
          showWorldPanel(saved.right, { persist: false });
        }
        if (mapFocusIsPreferred()) focusWorldMap({ persist: false });
      }

      function setupWorldPanelManager() {
        if (initialized.has('manager')) return controller;
        initialized.add('manager');
        listen(doc, 'atlas:claim-world-panel', handlePanelClaim);
        listen(node('btn-focus-map'), 'click', focusWorldMap);
        updateMapFocusAction();
        return controller;
      }

      function handlePanelClaim(event) {
        if (claimWorldPanel(event.detail?.panelId)) event.preventDefault?.();
      }

      function closeCompactWorldPanelsAfterNavigation(nextTabId) {
        if (nextTabId === 'studio'
            || !win.matchMedia?.('(max-width: 899px)').matches) return;
        // Focus is a layout preference, not a tool panel. Leave its snapshot
        // intact while visiting another World tab so returning to Map restores
        // the same focused presentation and its Restore action still works.
        if (focusedWorldWorkspace) return;
        WORLD_PANEL_ZONES.left.forEach(
          panelId => hideWorldPanel(panelId, { persist: false }));
        clearRightEdge({ persist: false });
      }

      function setupWorkbenchToggles() {
        if (initialized.has('workbenches')) return controller;
        initialized.add('workbenches');
        for (const [buttonId, panelId] of WORKBENCHES) {
          const button = node(buttonId);
          const panel = node(panelId);
          if (!button || !panel) continue;
          panel.open = false;
          listen(button, 'click', () => {
            setWorkbenchOpen(panelId, !panel.open);
          });
        }
        return controller;
      }

      const controller = Object.freeze({
        dispose,
        planetIsVisible,
        applyPlanetVisibility,
        setupPlanetToggle,
        worldPanelZone,
        worldPanelIsOpen,
        rememberWorldRightPanel,
        setMapLibraryOpen,
        closeMapLibrary,
        openMapLibrary,
        hideWorldPanel,
        showWorldPanel,
        claimWorldPanel,
        clearRightEdge,
        setWorkbenchOpen,
        setupRightEdgeExclusion,
        captureWorldWorkspacePanels,
        updateMapFocusAction,
        restoreFocusedWorldWorkspace,
        discardWorldMapFocus,
        focusWorldMap,
        restoreWorldPanelArrangement,
        closeAllWorldTools,
        setupWorldPanelManager,
        closeCompactWorldPanelsAfterNavigation,
        setupWorkbenchToggles,
        isInitialized: name => initialized.has(name),
      });
      return controller;
    }

    return {
      create,
      PLANET_VISIBLE_KEY,
      MAP_FOCUS_KEY,
      MAP_LIBRARY_ID,
      WORKBENCHES,
      WORLD_PANEL_ZONES,
      WORLD_PANEL_CONTROLS,
      RESTORABLE_RIGHT_PANELS,
    };
  }));
