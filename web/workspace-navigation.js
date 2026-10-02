/* CartoVox workspace, panel, and Help navigation controller. */
(function attachAtlasWorkspaceNavigation(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceNavigation = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function workspaceNavigationModule() {
    'use strict';

    const WORLD_PANEL_COLLAPSE_KEY = 'cartovox.worldPanelCollapsed';
    const DESKTOP_WELCOME_KEY = 'cartovox.desktopWelcomeVersion';

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      const HTMLElementClass = context.HTMLElement;
      const requestFrame = context.requestAnimationFrame || (callback => callback());
      const schedule = context.setTimeout || (callback => callback());
      const onPlanetResize = context.onPlanetResize || (() => {});
      const syncLoreOverlay = context.syncLoreOverlay || (() => {});
      const closeCompactWorldPanels =
        context.closeCompactWorldPanelsAfterNavigation || (() => {});
      const renderCapabilityTour = context.renderCapabilityTour || (() => {});
      const syncMapOverlays = context.syncMapOverlays || (() => {});
      const loadAtlasPlates = context.loadAtlasPlates || (() => {});
      const loadGallery = context.loadGallery || (() => {});
      const fitAtlasPlate = context.fitAtlasPlate || (() => {});
      const loadTravelLab = context.loadTravelLab || (() => {});
      const loadCampaigns = context.loadCampaigns || (() => {});
      const loadHistoricalMap = context.loadHistoricalMap || (() => {});
      const loadManuscript = context.loadManuscript || (() => {});
      const flushManuscript = context.flushManuscript || (() => {});
      const restoreSettingsDraft = context.restoreSettingsDraft || (() => {});
      const renderActiveCodexView = context.renderActiveCodexView || (() => {});
      const renderCompareGrid = context.renderCompareGrid || (() => {});
      const loadSettingsSchema = context.loadSettingsSchema || (() => {});
      const loadArchive = context.loadArchive || (() => {});
      const loadWorldIntoStudio = context.loadWorldIntoStudio || (() => {});
      const loadRegionalProjects = context.loadRegionalProjects || (() => {});
      // Scenes and Settlement Studio load (and unload) their frames as their
      // tabs come and go (embedded-pages.js).
      const onTabShown = context.onTabShown || (() => {});
      const ownedListeners = [];
      let initialized = false;
      let manualReturnFocus = null;
      let settingsView = 'settings';

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function setWorldPanelCollapsed(collapsed, options = {}) {
        const isCollapsed = Boolean(collapsed);
        state.worldPanelCollapsed = isCollapsed;
        elements.studioLayout?.classList.toggle(
          'world-panel-collapsed', isCollapsed);
        if (elements.btnToggleWorldPanel) {
          const label = isCollapsed ? 'Show panel' : 'Hide panel';
          elements.btnToggleWorldPanel.setAttribute(
            'aria-expanded', String(!isCollapsed));
          elements.btnToggleWorldPanel.setAttribute(
            'aria-label', `${label}: world details and globe`);
          elements.btnToggleWorldPanel.title =
            `${label}: world details and globe`;
          const visibleLabel = elements.btnToggleWorldPanel.querySelector(
            '.world-panel-toggle-label');
          if (visibleLabel) visibleLabel.textContent = label;
        }
        if (options.persist !== false) {
          try {
            storage.setItem(WORLD_PANEL_COLLAPSE_KEY, String(isCollapsed));
          } catch (_error) { /* private browser modes may disable storage */ }
        }
        requestFrame(() => {
          onPlanetResize();
          // The map widens without a window resize, so marker geometry must be
          // registered against the plate's new screen position.
          syncLoreOverlay();
        });
      }

      function setupWorldPanel() {
        let collapsed = false;
        try {
          collapsed = storage.getItem(WORLD_PANEL_COLLAPSE_KEY) === 'true';
        } catch (_error) { /* use the visible default */ }
        setWorldPanelCollapsed(collapsed, { persist: false });
        listen(elements.btnToggleWorldPanel, 'click', () => {
          setWorldPanelCollapsed(!state.worldPanelCollapsed);
        });
      }

      function activatePrimaryTab(btn) {
        const tabId = btn.dataset.tab;
        closeCompactWorldPanels(tabId);
        elements.tabs.forEach(tab => tab.classList.remove('active'));
        elements.tabViews.forEach(view => view.classList.remove('active'));

        btn.classList.add('active');
        const targetView = doc.getElementById(`tab-${tabId}`);
        if (targetView) targetView.classList.add('active');
        onTabShown(tabId);

        if (tabId === 'studio') {
          schedule(onPlanetResize, 60);
          // A world can load while hidden; reconnect every map overlay once
          // the workspace has layout dimensions again.
          schedule(syncMapOverlays, 0);
        }
        if (tabId === 'atlas') {
          loadAtlasPlates();
          schedule(fitAtlasPlate, 80);
        }
        if (tabId === 'travel') loadTravelLab();
        if (tabId === 'campaign') loadCampaigns();
        if (tabId === 'chronicle') loadHistoricalMap();
        if (tabId === 'manuscript') loadManuscript();
        else flushManuscript();
        if (tabId === 'explorer') restoreSettingsDraft();
        if (tabId === 'dossier') renderActiveCodexView();
        if (tabId === 'compare') renderCompareGrid();
        if (tabId === 'settings') loadSettingsSchema();
        if (tabId === 'archive') loadArchive();
        if (tabId !== 'studio' && state.previewReturnWorldId) {
          const returnWorldId = state.previewReturnWorldId;
          state.previewReturnWorldId = null;
          loadWorldIntoStudio(returnWorldId, { restoreTab: false });
        }
        schedule(renderCapabilityTour, 0);
      }

      function setupTabs() {
        elements.tabs.forEach(btn => {
          listen(btn, 'click', () => activatePrimaryTab(btn));
        });
        doc.querySelectorAll?.('[data-return-create]').forEach(control => {
          listen(control, 'click', event => {
            event.preventDefault();
            switchTab('explorer');
          });
        });
      }

      /* Advanced settings holds two panels that each want the whole column:
         the map review an import or a drawing lands in, and the settings
         sheet. Show one at a time. Arriving at the workspace shows the
         sheet, because that is what its button promises; a map arriving
         shows the review, because a coastline wants checking first. */
      function setSettingsView(view) {
        const wanted = view === 'import' ? 'import' : 'settings';
        settingsView = wanted;
        const tab = doc.getElementById?.('tab-settings');
        tab?.setAttribute?.('data-settings-view', wanted);
        doc.querySelectorAll?.(
          '#settings-view-switch [data-settings-view]')?.forEach?.(button => {
          const selected = button.dataset?.settingsView === wanted;
          button.classList?.toggle('active', selected);
          button.setAttribute?.('aria-selected', selected ? 'true' : 'false');
        });
        return wanted;
      }

      /* The switch is only meaningful while there is a map to review; with
         no import pending the sheet is the whole workspace. */
      function setSettingsViewsAvailable(available) {
        doc.getElementById?.('settings-view-switch')
          ?.classList?.toggle('hidden', !available);
        if (!available) setSettingsView('settings');
        return Boolean(available);
      }

      function setupSettingsViews() {
        listen(doc.getElementById?.('settings-view-switch'), 'click', event => {
          const button = event.target?.closest?.('[data-settings-view]');
          if (!button) return;
          setSettingsView(button.dataset.settingsView);
        });
      }

      function switchTab(tabId, options = {}) {
        const btn = doc.querySelector(
          `.tab-btn[data-tab="${tabId}"]`);
        if (btn) {
          btn.click();
          schedule(renderCapabilityTour, 0);
          return;
        }
        closeCompactWorldPanels(tabId);
        // Advanced Settings and Regional Projects are child workspaces, not
        // primary lifecycle tabs, but preserve their parent navigation cue.
        elements.tabs.forEach(button => button.classList.remove('active'));
        elements.tabViews.forEach(view => view.classList.remove('active'));
        const target = doc.getElementById(`tab-${tabId}`);
        if (target) target.classList.add('active');
        onTabShown(tabId);
        if (tabId === 'settings') {
          doc.querySelector(
            '.tab-btn[data-tab="explorer"]')?.classList.add('active');
          setSettingsView(options.view === 'import' ? 'import' : 'settings');
          schedule(renderCapabilityTour, 0);
          return loadSettingsSchema(options.settings || {});
        }
        // Settlement Studio saves its plans as scenes: it is Scenes' child.
        if (tabId === 'settlement') {
          doc.querySelector(
            '.tab-btn[data-tab="scenes"]')?.classList.add('active');
          schedule(renderCapabilityTour, 0);
          return;
        }
        if (tabId === 'region-project') {
          doc.querySelector(
            '.tab-btn[data-tab="studio"]')?.classList.add('active');
          return loadRegionalProjects();
        }
        // The gallery is the Library's child view; the Library workspace
        // has no tab strip, so nothing is highlighted and Back returns.
        if (tabId === 'gallery') {
          schedule(renderCapabilityTour, 0);
          return loadGallery();
        }
      }

      function setManualOpen(open) {
        const modal = elements.manualModal;
        if (!modal) return;
        if (open) {
          manualReturnFocus = doc.activeElement;
          modal.classList.remove('hidden');
          modal.setAttribute('aria-hidden', 'false');
          modal.querySelector('[data-close-manual]')?.focus();
          return;
        }
        modal.classList.add('hidden');
        modal.setAttribute('aria-hidden', 'true');
        if (state.desktopWelcomePending && state.desktopInfo?.version) {
          storage.setItem(DESKTOP_WELCOME_KEY, state.desktopInfo.version);
          state.desktopWelcomePending = false;
        }
        if (typeof HTMLElementClass === 'function'
            && manualReturnFocus instanceof HTMLElementClass) {
          manualReturnFocus.focus();
        }
        manualReturnFocus = null;
      }

      function setupManual() {
        const modal = elements.manualModal;
        if (!modal) return;
        listen(doc, 'click', event => {
          const openControl = event.target.closest('[data-open-manual]');
          if (openControl) {
            event.preventDefault();
            setManualOpen(true);
            return;
          }
          if (event.target.closest('[data-close-manual]')) {
            event.preventDefault();
            setManualOpen(false);
          }
        });
        listen(modal, 'click', event => {
          if (event.target === modal) setManualOpen(false);
        });
        listen(doc, 'keydown', event => {
          if (event.key === 'Escape'
              && !modal.classList.contains('hidden')) {
            setManualOpen(false);
          }
        });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        setupWorldPanel();
        setupTabs();
        setupSettingsViews();
        setupManual();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
        initialized = false;
      }

      const controller = Object.freeze({
        init,
        render: switchTab,
        dispose,
        setWorldPanelCollapsed,
        setupWorldPanel,
        setupTabs,
        switchTab,
        setSettingsView,
        setSettingsViewsAvailable,
        setupSettingsViews,
        settingsView: () => settingsView,
        openManual: setManualOpen,
        setupManual,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
