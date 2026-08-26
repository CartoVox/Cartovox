/**
 * Atlas Studio dashboard shell
 *
 * Feature controllers continue to own their own tabs and data. This file maps
 * those tabs into five user-goal workspaces and enhances opt-in panels/maps.
 * Adding a feature should require attributes, not another shell rewrite.
 */
(function () {
  'use strict';

  const WORKSPACES = Object.freeze({
    home: { label: 'Home', defaultTab: 'archive' },
    create: { label: 'Create', defaultTab: 'explorer' },
    world: { label: 'World', defaultTab: 'studio' },
    write: { label: 'Write', defaultTab: 'dossier' },
    play: { label: 'Play', defaultTab: 'travel' },
  });
  const PANEL_STORE = 'atlasStudio.collapsedPanels.v1';
  const MAP_TOOL_PANELS = Object.freeze({
    'btn-lore-overlay': 'lore-overlay-panel',
    'btn-region-lens': 'region-explorer',
    'btn-climate-lab': 'climate-lab-panel',
    'btn-director-audit': 'director-audit-panel',
    'btn-erosion-lab': 'erosion-lab-panel',
  });
  let fallbackSurface = null;

  function readPanelState() {
    try { return JSON.parse(localStorage.getItem(PANEL_STORE) || '{}'); }
    catch (_error) { return {}; }
  }

  function writePanelState(state) {
    try { localStorage.setItem(PANEL_STORE, JSON.stringify(state)); }
    catch (_error) { /* Storage is a convenience, not a requirement. */ }
  }

  function workspaceForTab(tabId) {
    const tab = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
    return tab?.dataset.workspace || (tabId === 'settings' ? 'create'
      : tabId === 'region-project' ? 'world' : null);
  }

  function setActiveWorkspace(workspaceId) {
    const workspace = WORKSPACES[workspaceId];
    if (!workspace) return;
    document.body.dataset.activeWorkspace = workspaceId;
    document.querySelectorAll('.workspace-btn').forEach(button => {
      const active = button.dataset.workspace === workspaceId;
      button.classList.toggle('active', active);
      if (active) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
    const label = document.getElementById('workspace-context-label');
    if (label) label.textContent = workspace.label;
  }

  function openTab(tabId) {
    const button = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
    if (!button) return false;
    setActiveWorkspace(button.dataset.workspace);
    button.click();
    return true;
  }

  function activeTabId() {
    const activeView = document.querySelector('.tab-view.active');
    return activeView?.id?.replace(/^tab-/, '') || 'archive';
  }

  function syncWorkspaceFromView() {
    const tabId = activeTabId();
    const workspace = workspaceForTab(tabId)
      || document.querySelector('.tab-btn.active')?.dataset.workspace
      || 'home';
    setActiveWorkspace(workspace);
  }

  function openImportWorkshop() {
    openTab('explorer');
    window.setTimeout(() => {
      document.getElementById('btn-advanced-settings')?.click();
      window.setTimeout(() => {
        const target = document.getElementById('heightfield-drop')
          || document.getElementById('terrain-heightfield-file');
        target?.scrollIntoView({ block: 'center', behavior: 'smooth' });
        target?.focus?.({ preventScroll: true });
        target?.classList.add('route-highlight');
        window.setTimeout(() => target?.classList.remove('route-highlight'), 2200);
      }, 40);
    }, 0);
  }

  function resetWorkspaceScroll(workspaceId) {
    if (workspaceId !== 'home') return;
    window.setTimeout(() => {
      const home = document.getElementById('tab-archive');
      const page = home?.querySelector('.page');
      if (page) page.scrollTop = 0;
      if (home) home.scrollTop = 0;
    }, 0);
  }

  function setupNavigation() {
    document.addEventListener('click', event => {
      const workspaceControl = event.target.closest('[data-open-workspace], .workspace-btn');
      if (workspaceControl) {
        event.preventDefault();
        const id = workspaceControl.dataset.openWorkspace || workspaceControl.dataset.workspace;
        const tab = workspaceControl.dataset.defaultTab || WORKSPACES[id]?.defaultTab;
        if (tab) openTab(tab);
        resetWorkspaceScroll(id);
        return;
      }
      const tabControl = event.target.closest('[data-open-tab]');
      if (tabControl) {
        event.preventDefault();
        openTab(tabControl.dataset.openTab);
        return;
      }
      if (event.target.closest('[data-open-import]')) {
        event.preventDefault();
        openImportWorkshop();
        return;
      }
      if (event.target.closest('.tab-btn')) {
        window.setTimeout(syncWorkspaceFromView, 0);
      }
    });

    const main = document.querySelector('.main-content');
    if (main && typeof MutationObserver !== 'undefined') {
      new MutationObserver(syncWorkspaceFromView).observe(main, {
        subtree: true,
        attributes: true,
        attributeFilter: ['class'],
      });
    }
    syncWorkspaceFromView();
  }

  function panelKey(panel, index) {
    if (panel.id) return panel.id;
    const raw = panel.dataset.collapseLabel || `panel-${index + 1}`;
    return raw.toLowerCase().replace(/[^a-z0-9]+/g, '-');
  }

  function setPanelCollapsed(panel, button, collapsed, options = {}) {
    const label = panel.dataset.collapseLabel || 'panel';
    panel.classList.toggle('is-panel-collapsed', collapsed);
    button.setAttribute('aria-expanded', String(!collapsed));
    button.setAttribute('aria-label', `${collapsed ? 'Show' : 'Hide'} ${label}`);
    button.title = `${collapsed ? 'Show' : 'Hide'} ${label}`;
    const text = button.querySelector('.panel-collapse-label');
    if (text) text.textContent = `${collapsed ? 'Show' : 'Hide'} ${label}`;
    const use = button.querySelector('use');
    if (use) use.setAttribute('href', collapsed ? '#i-panel' : '#i-chevron');
    if (panel.classList.contains('collapsible-side')) {
      panel.parentElement?.classList.toggle('has-collapsed-sidebar', collapsed);
    }
    if (options.persist !== false) {
      const state = readPanelState();
      state[panel.dataset.collapseKey] = collapsed;
      writePanelState(state);
    }
    window.dispatchEvent(new Event('resize'));
  }

  function enhanceCollapsiblePanel(panel, index) {
    if (panel.dataset.collapseEnhanced === 'true') return;
    panel.dataset.collapseEnhanced = 'true';
    panel.dataset.collapseKey = panelKey(panel, index);

    /* World already has an external same-button toggle maintained by app.js. */
    if (panel.id && document.querySelector(`[aria-controls="${panel.id}"]`)) return;

    const side = panel.matches('aside, .brief-panel, .history-controls, .globe-panel');
    panel.classList.toggle('collapsible-side', side);
    const bar = document.createElement('div');
    bar.className = 'panel-collapse-bar';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'panel-collapse-toggle';
    button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg>'
      + '<span class="panel-collapse-label"></span>';
    bar.appendChild(button);
    panel.prepend(bar);

    const stored = readPanelState();
    const hasStoredChoice = Object.prototype.hasOwnProperty.call(
      stored, panel.dataset.collapseKey);
    const collapsed = hasStoredChoice
      ? stored[panel.dataset.collapseKey] === true
      : panel.dataset.collapseDefault === 'true';
    setPanelCollapsed(panel, button, collapsed,
      { persist: false });
    button.addEventListener('click', () => {
      setPanelCollapsed(panel, button, !panel.classList.contains('is-panel-collapsed'));
    });
  }

  function setupCollapsiblePanels() {
    document.querySelectorAll('[data-collapsible]').forEach(enhanceCollapsiblePanel);
  }

  function isFullscreenSurface(surface) {
    return document.fullscreenElement === surface || surface === fallbackSurface;
  }

  function updateFullscreenButtons() {
    document.querySelectorAll('[data-map-surface]').forEach(surface => {
      const button = surface.querySelector(':scope > .map-fullscreen-toggle');
      if (!button) return;
      const expanded = isFullscreenSurface(surface);
      button.setAttribute('aria-pressed', String(expanded));
      button.setAttribute('aria-label', `${expanded ? 'Exit fullscreen' : 'View fullscreen'}: ${surface.dataset.mapLabel || 'map'}`);
      button.title = expanded ? 'Exit fullscreen' : 'View map fullscreen';
      const text = button.querySelector('span');
      if (text) text.textContent = expanded ? 'Exit fullscreen' : 'Fullscreen';
      button.querySelector('use')?.setAttribute('href', expanded ? '#i-collapse' : '#i-expand');
    });
  }

  async function toggleSurfaceFullscreen(surface) {
    if (isFullscreenSurface(surface)) {
      if (document.fullscreenElement) await document.exitFullscreen();
      else {
        surface.classList.remove('map-surface-fallback');
        document.body.classList.remove('has-map-surface-fallback');
        fallbackSurface = null;
        updateFullscreenButtons();
        window.dispatchEvent(new Event('resize'));
      }
      return;
    }
    if (document.fullscreenEnabled && surface.requestFullscreen) {
      try { await surface.requestFullscreen({ navigationUI: 'hide' }); return; }
      catch (_error) { /* Embedded shells may reject native fullscreen. */ }
    }
    fallbackSurface?.classList.remove('map-surface-fallback');
    fallbackSurface = surface;
    surface.classList.add('map-surface-fallback');
    document.body.classList.add('has-map-surface-fallback');
    updateFullscreenButtons();
    window.dispatchEvent(new Event('resize'));
  }

  function enhanceMapSurface(surface) {
    if (surface.dataset.fullscreenEnhanced === 'true') return;
    surface.dataset.fullscreenEnhanced = 'true';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'map-fullscreen-toggle';
    button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-expand"></use></svg>'
      + '<span>Fullscreen</span>';
    button.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      toggleSurfaceFullscreen(surface);
    });
    surface.appendChild(button);
  }

  function setupFullscreenMaps() {
    document.querySelectorAll('[data-map-surface]').forEach(enhanceMapSurface);
    document.addEventListener('fullscreenchange', () => {
      if (!document.fullscreenElement && fallbackSurface) {
        fallbackSurface.classList.remove('map-surface-fallback');
        fallbackSurface = null;
        document.body.classList.remove('has-map-surface-fallback');
      }
      updateFullscreenButtons();
      window.dispatchEvent(new Event('resize'));
    });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && fallbackSurface) toggleSurfaceFullscreen(fallbackSurface);
    });
    updateFullscreenButtons();
  }

  function setupSingleMapInspector() {
    document.addEventListener('click', event => {
      const control = event.target.closest('.map-hud-tools > button');
      const targetId = control && MAP_TOOL_PANELS[control.id];
      if (!targetId) return;
      window.setTimeout(() => {
        const target = document.getElementById(targetId);
        if (!target || target.classList.contains('hidden')) return;
        Object.entries(MAP_TOOL_PANELS).forEach(([buttonId, panelId]) => {
          if (panelId === targetId) return;
          document.getElementById(panelId)?.classList.add('hidden');
          document.getElementById(buttonId)?.setAttribute('aria-pressed', 'false');
        });
        document.getElementById('lore-feature-card')?.classList.add('hidden');
        document.getElementById('cell-inspector')?.classList.add('hidden');
      }, 0);
    });
  }

  function optionLabel(select) {
    return select.options[select.selectedIndex]?.textContent?.trim() || '';
  }

  function enhanceSearchableSelect(select) {
    if (!select || select.dataset.searchEnhanced === 'true') return;
    select.dataset.searchEnhanced = 'true';
    const wrapper = document.createElement('div');
    wrapper.className = 'searchable-select';
    const input = document.createElement('input');
    const list = document.createElement('datalist');
    const hint = document.createElement('span');
    const listId = `${select.id}-search-options`;
    input.type = 'search';
    input.className = 'searchable-select-input';
    input.setAttribute('list', listId);
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('aria-label', `${select.closest('label')?.querySelector('span')?.textContent || 'Location'} search`);
    input.placeholder = 'Type a place name…';
    list.id = listId;
    hint.className = 'searchable-select-hint';
    hint.textContent = 'Search by name, or use the suggestions.';
    select.before(wrapper);
    wrapper.append(input, select, list, hint);

    const rebuild = () => {
      const chosen = select.value;
      list.innerHTML = '';
      Array.from(select.options).forEach(option => {
        if (!option.value) return;
        const suggestion = document.createElement('option');
        suggestion.value = option.textContent.trim();
        list.appendChild(suggestion);
      });
      input.disabled = select.disabled;
      input.placeholder = select.disabled ? 'Open a world first' : 'Type a place name…';
      hint.textContent = select.disabled
        ? 'Choose or generate a world to search its places.'
        : 'Search by name, or use the suggestions.';
      if (chosen && document.activeElement !== input) input.value = optionLabel(select);
      if (!chosen && document.activeElement !== input) input.value = '';
    };
    const commit = () => {
      const query = input.value.trim().toLowerCase();
      const options = Array.from(select.options).filter(option => option.value);
      const exact = options.find(option => option.textContent.trim().toLowerCase() === query);
      const partial = options.filter(option => option.textContent.toLowerCase().includes(query));
      const match = exact || (query && partial.length === 1 ? partial[0] : null);
      if (!match) return;
      if (select.value !== match.value) {
        select.value = match.value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
      input.value = match.textContent.trim();
    };
    input.addEventListener('change', commit);
    input.addEventListener('input', commit);
    input.addEventListener('blur', commit);
    select.addEventListener('change', rebuild);
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(rebuild).observe(select, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ['disabled'],
      });
    }
    rebuild();
  }

  function setupSearchableTravel() {
    enhanceSearchableSelect(document.getElementById('travel-start'));
    enhanceSearchableSelect(document.getElementById('travel-end'));
  }

  document.addEventListener('DOMContentLoaded', () => {
    setupNavigation();
    setupCollapsiblePanels();
    setupFullscreenMaps();
    setupSingleMapInspector();
    setupSearchableTravel();
  });
})();
