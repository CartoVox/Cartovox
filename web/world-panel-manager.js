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
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    /* The planet card starts folded to its header at every width: open, its
       globe and measurements covered the map's top right corner, and the
       map is the product (1.0 calm workspace). The author's own choice is
       remembered. It shares the right edge with the tool panels, one at a
       time: a tool panel opening folds it, and unfolding it puts the right
       edge's tool panel away (claimWorldPanel, handlePlanetFold). */
    const PLANET_FOLDED_KEY = 'cartovox.worldPlanetFolded';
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
        'coast-lab-panel',
        'cataclysm-lab-panel',
        'home-fate-panel',
        'planet-advisor-panel',
        'nations-panel',
        'regions-panel',
        'world-facts-panel',
        'continents-panel',
        'slope-detail-panel',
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
      'coast-lab-panel': 'btn-coast-lab',
      'cataclysm-lab-panel': 'btn-cataclysm-lab',
      'home-fate-panel': 'btn-ruin-home',
      'planet-advisor-panel': 'btn-planet-advisor',
      'nations-panel': 'btn-nations',
      'regions-panel': 'btn-regions',
      'world-facts-panel': 'btn-world-facts',
      'continents-panel': 'btn-continents',
      'slope-detail-panel': 'btn-slope-detail',
    });
    const RESTORABLE_RIGHT_PANELS = new Set([
      MAP_LIBRARY_ID, 'editor-toolbar', 'render-studio',
    ]);
    /* One contextual tool panel at a time; a pinned one stays open beside
       the next for comparison. The Map layers drawer is a mode, not a tool,
       so it is not pinned. Landmarks & routes is a tool like the others,
       though it lives in its own zone: it alone had no Keep open (fresh-eyes
       walk, Delta V16). */
    const PINNABLE_PANELS = new Set([
      ...WORLD_PANEL_ZONES.left,
      ...WORLD_PANEL_ZONES.right.filter(id => id !== MAP_LIBRARY_ID),
    ]);

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const storage = context.storage;
      const listeners = [];
      const initialized = new Set();
      let focusedWorldWorkspace = null;
      let pinnedPanelId = null;
      let closingRightEdge = false;
      let libraryTimer = null;
      let planetObserver = null;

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
        planetObserver?.disconnect?.();
        planetObserver = null;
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

      function applyPlanetVisibility(visible) {
        const planet = node('world-planet');
        const button = node('btn-toggle-planet');
        planet?.classList?.toggle('is-put-away', !visible);
        if (button) {
          button.setAttribute?.('aria-pressed', String(visible));
          button.title = visible
            ? t('Hide the rotating planet') : t('Show the planet');
        }
        // The renderer sized itself while display:none, so reveal requires a
        // resize signal before its next frame.
        if (visible) win.dispatchEvent?.(new context.Event('resize'));
      }

      function setupPlanetToggle() {
        if (initialized.has('planet')) return controller;
        initialized.add('planet');
        const fold = node('btn-fold-planet');
        if (fold) {
          applyPlanetFold(planetFoldIsPreferred());
          listen(fold, 'click', handlePlanetFold);
          listen(node('btn-unfold-planet'), 'click', handlePlanetFold);
          // Folded, the card is a pill on the stage's top row and the
          // resolution line stands beside it; the pill's width follows its
          // label, which changes with the language.
          const Observer = win.ResizeObserver || context.ResizeObserver;
          if (Observer && node('world-planet')) {
            planetObserver = new Observer(measurePlanetPill);
            planetObserver.observe(node('world-planet'));
          }
        }
        const button = node('btn-toggle-planet');
        if (!button) return controller;
        applyPlanetVisibility(planetIsVisible());
        listen(button, 'click', handlePlanetToggle);
        const close = node('btn-close-planet');
        listen(close, 'click', () => {
          try { if (storage) storage.setItem(PLANET_VISIBLE_KEY, 'false'); }
          catch (_error) { /* Visibility still works without storage. */ }
          applyPlanetVisibility(false);
          const target = button.closest?.('details:not([open])')?.querySelector('summary') || button;
          target.focus?.({ preventScroll: true });
        });
        listen(node('world-planet'), 'keydown', event => {
          if (event.key !== 'Escape' || event.defaultPrevented) return;
          event.preventDefault();
          close?.click();
        });
        return controller;
      }

      function planetFoldIsPreferred() {
        try {
          return !storage || storage.getItem(PLANET_FOLDED_KEY) !== 'false';
        } catch (_error) {
          return true;
        }
      }

      function planetIsFolded() {
        return Boolean(node('world-planet')?.classList?.contains('is-folded'));
      }

      function applyPlanetFold(folded) {
        const planet = node('world-planet');
        const button = node('btn-fold-planet');
        planet?.classList?.toggle('is-folded', Boolean(folded));
        if (button) {
          button.setAttribute?.('aria-expanded', String(!folded));
          button.setAttribute?.('aria-label',
            folded ? t('Show the planet') : t('Fold the planet to its header'));
          button.title = folded
            ? t('Show the globe and its measurements')
            : t('Fold the planet card');
        }
        node('btn-unfold-planet')?.setAttribute?.('aria-expanded', String(!folded));
        measurePlanetPill();
        if (!folded) win.dispatchEvent?.(new context.Event('resize'));
      }

      /* The resolution line keeps clear of the folded pill (map-dock.css). */
      function measurePlanetPill() {
        const planet = node('world-planet');
        const layout = planet?.parentElement;
        if (!layout?.style?.setProperty) return;
        const width = planetIsFolded()
          ? Math.ceil(planet.getBoundingClientRect?.()?.width || 0) : 0;
        layout.style.setProperty('--world-planet-pill-width', `${width}px`);
        node('world-task-rail')?.style?.setProperty?.('--world-planet-pill-width', `${width}px`);
      }

      function handlePlanetFold(event) {
        const next = !planetIsFolded();
        try { if (storage) storage.setItem(PLANET_FOLDED_KEY, String(next)); }
        catch (_error) { /* private browsing: it works, it just will not last */ }
        // One panel on the right: the open planet takes the edge from the
        // tool panel there (a pinned one stays, as the author asked).
        if (!next) clearRightEdge({ persist: false, keepPinned: true });
        applyPlanetFold(next);
        // The control that was pressed is hidden now; its counterpart takes
        // the focus so the keyboard stays on the planet.
        if (event?.currentTarget && doc.activeElement === event.currentTarget) {
          node(next ? 'btn-unfold-planet' : 'btn-fold-planet')
            ?.focus?.({ preventScroll: true });
        }
      }

      function handlePlanetToggle() {
        const planet = node('world-planet');
        const next = planet ? planet.classList.contains('is-put-away') : !planetIsVisible();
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

      function pinnedPanel() {
        return pinnedPanelId;
      }

      /* Pin the open tool panel so the next one opens beside it, or pass
         null to let go. Closing a pinned panel lets go of it too. */
      function setPinnedPanel(panelId) {
        const next = panelId && PINNABLE_PANELS.has(panelId)
          && worldPanelIsOpen(panelId) ? panelId : null;
        const previous = pinnedPanelId;
        pinnedPanelId = next;
        if (previous && previous !== next) {
          node(previous)?.classList?.remove('is-world-pinned');
        }
        if (next) node(next)?.classList?.add('is-world-pinned');
        doc.body?.classList?.toggle('world-has-pinned-panel', Boolean(next));
        const Custom = win.CustomEvent || context.CustomEvent;
        if (previous !== next && Custom) {
          doc.dispatchEvent?.(new Custom(
            'atlas:world-panel-pinned', { detail: { panelId: next } }));
        }
        return next;
      }

      function hideWorldPanel(panelId, options = {}) {
        if (panelId && panelId === pinnedPanelId) setPinnedPanel(null);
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
          if (otherId !== panelId && otherId !== pinnedPanelId) {
            hideWorldPanel(otherId, options);
          }
        });
        if (zone === 'right') {
          // The planet card is the right edge's other panel: it folds to
          // its header rather than sit beside a tool. Not remembered, so
          // the author's own fold choice still holds at the next start.
          if (node('world-planet') && !planetIsFolded()) applyPlanetFold(true);
          if (options.persist !== false) rememberWorldRightPanel(panelId);
        }
        return true;
      }


      function clearRightEdge(options = {}) {
        WORLD_PANEL_ZONES.right.forEach(panelId => {
          if (options.keepPinned && panelId === pinnedPanelId) return;
          hideWorldPanel(panelId, options);
        });
        if (options.persist !== false) rememberWorldRightPanel(null);
      }

      function setWorkbenchOpen(panelId, open, options = {}) {
        if (open) claimWorldPanel(panelId, options);
        for (const [buttonId, id] of WORKBENCHES) {
          const panel = node(id);
          const button = node(buttonId);
          // Opening a peer preserves a pin. Closing a named panel affects
          // that panel alone. A null id closes both for the finished map.
          if (id !== panelId && (open ? id === pinnedPanelId : panelId != null)) continue;
          if (id === pinnedPanelId && !open) setPinnedPanel(null);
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
        button.textContent = focused ? t('Exit fullscreen') : t('Fullscreen');
        button.setAttribute?.('aria-pressed', String(focused));
        button.setAttribute?.('aria-label', focused ? t('Exit fullscreen: {map}', { map: t('World map') })
          : t('View fullscreen: {map}', { map: t('World map') }));
        button.title = focused
          ? t('Return to the workspace: the panels, map key and planet come back as they were (Esc)')
          : t('Fill the screen with the map: panels, the map key and the planet step aside without losing their state');
        doc.body?.classList?.toggle('world-map-focused', focused);
      }

      /* Focus and Fullscreen were two buttons side by side on the dock
         that did nearly the same thing (a tester: "can be merged and made
         one"). Focus is now the one: it puts the panels away and takes the
         map surface fullscreen through the shell's own toggle (clicked
         while the click still owns user activation), and leaving either --
         the button, Esc, the browser's own exit -- leaves both. The
         toggle stays in the DOM, hidden, as the shell's mechanism. */
      function mapSurface() {
        return node('map-viewport');
      }

      function mapSurfaceIsFullscreen() {
        const surface = mapSurface();
        if (!surface) return false;
        return doc.fullscreenElement === surface
          || Boolean(surface.classList?.contains('map-surface-fallback'));
      }

      function setMapSurfaceFullscreen(on) {
        if (mapSurfaceIsFullscreen() === on) return;
        mapSurface()?.querySelector?.('.map-fullscreen-toggle')?.click?.();
      }

      /* Esc leaves focus wherever the browser leaves Esc to the page (the
         desktop shell's fallback, or a native fullscreen the browser did
         not end itself). A key another control already handled -- a
         popover, a dialog, a field -- is not also an exit. */
      function exitFocusOnEscape(event) {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        if (!focusedWorldWorkspace || node('btn-export-dropdown')?.getAttribute('aria-expanded') === 'true') return;
        if (event.target?.closest?.('input, textarea, select, dialog, [contenteditable="true"], details[open]')) return;
        restoreFocusedWorldWorkspace();
      }

      function followMapSurfaceExit() {
        if (focusedWorldWorkspace && !mapSurfaceIsFullscreen()) {
          restoreFocusedWorldWorkspace();
        }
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
        if (options.surface !== false) setMapSurfaceFullscreen(false);
        return true;
      }

      function discardWorldMapFocus() {
        restoreFocusedWorldWorkspace();
      }

      function focusWorldMap(options = {}) {
        if (!state.activeWorldId) return false;
        if (focusedWorldWorkspace) {
          return restoreFocusedWorldWorkspace(options);
        }
        // Collapsing a drawer synchronously dispatches resize. Publish
        // the snapshot after that resize, or it looks like a fullscreen exit.
        const snapshot = captureWorldWorkspacePanels();
        context.setWorldPanelCollapsed?.(true, { persist: false });
        WORLD_PANEL_ZONES.left.forEach(
          id => hideWorldPanel(id, { persist: false }));
        clearRightEdge({ persist: false });
        focusedWorldWorkspace = snapshot;
        updateMapFocusAction();
        if (options.surface !== false) setMapSurfaceFullscreen(true);
        return true;
      }

      /* Opening a world starts clean: no tool panel open and none
         remembered to reopen. The arrangement memory only ever served the
         same sitting (a panel kept while visiting another World tab); kept
         across opens it reopened the Sculptor -- and its settlement markers
         -- on every world the author opened afterwards, even after a
         restart. A world opens out of focus: focus is fullscreen now, and
         the browser only grants fullscreen to a click. */
      function closeAllWorldTools() {
        setWorkbenchOpen(null, false, { persist: false });
        WORLD_PANEL_ZONES.left.forEach(
          panelId => hideWorldPanel(panelId, { persist: false }));
        WORLD_PANEL_ZONES.bottom.forEach(
          panelId => hideWorldPanel(panelId, { persist: false }));
        clearRightEdge({ persist: true });
      }

      function restoreWorldPanelArrangement() {
        if (focusedWorldWorkspace) return;
        const saved = win.atlasLayout?.panelArrangement?.('world');
        if (RESTORABLE_RIGHT_PANELS.has(saved?.right)) {
          showWorldPanel(saved.right, { persist: false });
        }
      }

      function setupWorldPanelManager() {
        if (initialized.has('manager')) return controller;
        initialized.add('manager');
        listen(doc, 'atlas:claim-world-panel', handlePanelClaim);
        listen(node('btn-focus-map'), 'click', () => focusWorldMap());
        // Esc (the shell's fallback) and the browser's own exit end focus
        // too. The shell announces both with a resize.
        listen(doc, 'fullscreenchange', followMapSurfaceExit);
        listen(win, 'resize', followMapSurfaceExit);
        listen(doc, 'keydown', exitFocusOnEscape);
        listen(win, 'atlas:interface-language-changed', updateMapFocusAction);
        updateMapFocusAction();
        return controller;
      }

      function handlePanelClaim(event) {
        const options = event.detail?.persist === false ? { persist: false } : {};
        if (claimWorldPanel(event.detail?.panelId, options)) event.preventDefault?.();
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
            // Render Studio is chosen from the Tools menu, which closes
            // behind the choice: focus was left on the menu's trigger while
            // the studio opened at the other side of the map. Its own title
            // row takes it, as a tool panel's does.
            if (!panel.open) return;
            context.setTimeout?.(() => {
              const held = doc.activeElement;
              const menu = held?.closest?.('details');
              const stranded = !held || held === doc.body
                || (held.matches?.('summary') && menu && !menu.open && !menu.contains(panel));
              if (panel.open && stranded) panel.querySelector(':scope > summary')?.focus({ preventScroll: true });
            }, 0);
          });
        }
        return controller;
      }

      const controller = Object.freeze({
        dispose,
        planetIsVisible,
        applyPlanetVisibility,
        planetIsFolded,
        applyPlanetFold,
        setupPlanetToggle,
        pinnedPanel,
        setPinnedPanel,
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
      PLANET_FOLDED_KEY,
      PINNABLE_PANELS,
      MAP_LIBRARY_ID,
      WORKBENCHES,
      WORLD_PANEL_ZONES,
      WORLD_PANEL_CONTROLS,
      RESTORABLE_RIGHT_PANELS,
    };
  }));
