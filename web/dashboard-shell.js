/**
 * CartoVox dashboard shell
 *
 * Feature controllers continue to own their own tabs and data. This file maps
 * those tabs into five user-goal destinations and enhances opt-in panels/maps.
 * Adding a feature should require attributes, not another shell rewrite.
 */
(function () {
  'use strict';

  const WORKSPACES = Object.freeze({
    // `home` remains the internal key so existing layout preferences and
    // data-open-workspace routes continue to reopen the same saved surface.
    home: { label: 'Library', defaultTab: 'archive' },
    // Create resumes the section it was on within a session, but a fresh
    // start opens on the Brief: Deep Time, Compare and Advanced settings are
    // stops on the way, not where an author returns to begin.
    create: { label: 'Create', defaultTab: 'explorer', sessionOnly: true },
    world: { label: 'World', defaultTab: 'studio' },
    write: { label: 'Write', defaultTab: 'dossier' },
    make: { label: 'Make', defaultTab: 'make' },
    discover: { label: 'Discover', defaultTab: 'discover' },
  });
  const PANEL_STORE = 'cartovox.collapsedPanels.v1';
  const LAYOUT_STORE = 'cartovox.layoutPreferences.v1';
  const WORKSPACE_TAB_STORE = 'cartovox.workspaceTabs.v1';
  const LayoutPresets = window.AtlasLayoutPresets;
  const LAYOUT_GROUP_LABELS = Object.freeze({
    app: 'App chrome',
    home: 'Library',
    create: 'Create',
    world: 'World',
    write: 'Write',
    make: 'Make',
    discover: 'Discover',
  });
  const LAYOUT_REGION_CATALOG = Object.freeze([
    { key: 'home.continue', selector: '#library-continue', label: 'Continue where you left off', note: 'The world you last worked in, with one Resume' },
    { key: 'home.welcome', selector: '#tab-archive .home-hero', label: 'Welcome and start shortcuts', note: 'Starting points for a new or imported world' },
    { key: 'home.library-heading', selector: '#tab-archive .page-head', label: 'World Library heading', note: 'Library title and project import action' },
    { key: 'home.library', selector: '#archive-grid', label: 'Saved world library', note: 'Committed worlds and project actions' },
    { key: 'home.trash', selector: '#tab-archive .trash-section', label: 'Recoverable trash', note: 'Recently removed worlds and recovery actions' },
    { key: 'create.start', selector: '#create-start', label: 'Starting route chooser', note: 'Generate, import, draw on a blank canvas, or begin with Deep Time' },
    { key: 'create.route', selector: '#create-route', label: 'Build output and creation path', note: 'What the build is for, how it starts, and its next steps' },
    { key: 'create.checklist', selector: '#creation-checklist', label: 'Optional setup guide', note: 'Guided creation steps and expert-mode entry' },
    { key: 'create.generation', selector: '#create-build-details', label: 'Build sheet', note: 'Seed, brief, what to make and its measured cost' },
    { key: 'create.candidates', selector: '#seed-grid', label: 'Candidate world results', note: 'Scored previews to choose from, and curation' },
    { key: 'create.history-results', selector: '#history-result', label: 'Deep Time results', note: 'Generated eras and promotion controls' },
    { key: 'create.comparison', selector: '#compare-grid', label: 'Candidate comparison', note: 'Side-by-side shortlisted world evidence' },
    { key: 'world.empty-state', selector: '#world-empty-state', label: 'Empty-world guidance', note: 'Recovery path when no committed world is open' },
    { key: 'world.preview-note', selector: '#candidate-preview-context', label: 'Candidate preview notice', note: 'Makes disposable preview state explicit' },
    { key: 'world.map-legend', selector: '#map-layer-legend', label: 'Map legend', note: 'Units, palette, and current-layer explanation' },
    /* Tool bars carry no id and match none of the structural selectors below,
       so they could only ever be hidden one button at a time. They are named
       here because a bar is the unit an author actually wants gone. */
    { key: 'world.map-tools', selector: '#tab-studio .map-hud-tools', label: 'Map inspection tools', note: 'Measure, inspect, and analysis-tool launchers' },
    { key: 'world.map-toolbar', selector: '#tab-studio .map-hud-view', label: 'Map style and export tools', note: 'Presentation style, export, and display controls' },
    { key: 'world.atlas-zoom', selector: '#tab-atlas .map-view-controls', label: 'Atlas viewing tools', note: 'Plate zoom, fit, and viewing controls' },
    { key: 'create.settings-groups', selector: '#settings-body', label: 'All advanced setting groups', note: 'Expert simulation and rendering controls', kind: 'expert' },
    { key: 'write.codex-content', selector: '#dossier-content', label: 'Compendium writing content', note: 'Generated and authored world reference material' },
    { key: 'write.chronicle-timeline', selector: '#tab-chronicle .chronicle-timeline-panel', label: 'Chronicle timeline', note: 'Era sequence and timeline navigation' },
    { key: 'write.chronicle-details', selector: '#tab-chronicle .chronicle-lower', label: 'Chronicle legend and comparison', note: 'Event colours and what changed between two years' },
    { key: 'play.travel-results', selector: '#travel-results, #travel-report', label: 'Journey analysis results', note: 'Solved routes, time, risk, and alternatives' },
    { key: 'play.campaign-footer', selector: '#tab-campaign .campaign-player-footer', label: 'Campaign knowledge lists', note: 'Player-safe known and hidden information' },
  ]);
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const MAP_TOOL_PANELS = Object.freeze({
    'btn-lore-overlay': 'lore-overlay-panel',
    'btn-region-lens': 'region-explorer',
    'btn-climate-lab': 'climate-lab-panel',
    'btn-weather-year': 'weather-year-panel',
    'btn-director-audit': 'director-audit-panel',
    'btn-erosion-lab': 'erosion-lab-panel',
    'btn-coast-lab': 'coast-lab-panel',
    'btn-slope-detail': 'slope-detail-panel',
    'btn-cataclysm-lab': 'cataclysm-lab-panel',
    'btn-ruin-home': 'home-fate-panel',
    'btn-planet-advisor': 'planet-advisor-panel',
    'btn-nations': 'nations-panel',
    'btn-regions': 'regions-panel',
    'btn-world-facts': 'world-facts-panel',
  });
  let fallbackSurface = null;
  let fullscreenRequestToken = 0;
  let layoutPreferences = readLayoutState();
  let layoutHidden = new Set(layoutPreferences.hidden);
  let layoutPreviewPreset = null;
  const workspaceTabs = readWorkspaceTabState();
  const layoutZones = new Map();
  let layoutDiscoveryTimer = null;
  let layoutGroupsSignature = '';

  function readPanelState() {
    try { return JSON.parse(localStorage.getItem(PANEL_STORE) || '{}'); }
    catch (_error) { return {}; }
  }

  function writePanelState(state) {
    try { localStorage.setItem(PANEL_STORE, JSON.stringify(state)); }
    catch (_error) { /* Storage is a convenience, not a requirement. */ }
  }

  function readPanelArrangement(workspace) {
    const arrangements = readPanelState().__arrangements;
    const value = arrangements && arrangements[workspace];
    return value && typeof value === 'object' && !Array.isArray(value)
      ? { ...value } : null;
  }

  function writePanelArrangement(workspace, arrangement) {
    const state = readPanelState();
    state.__arrangements = state.__arrangements
      && typeof state.__arrangements === 'object'
      ? state.__arrangements : {};
    if (arrangement && typeof arrangement === 'object') {
      state.__arrangements[workspace] = { ...arrangement };
    } else {
      delete state.__arrangements[workspace];
    }
    writePanelState(state);
  }

  function readLayoutState() {
    let saved = null;
    try {
      saved = localStorage.getItem(LAYOUT_STORE);
    } catch (_error) { /* Layout still works for this session. */ }
    const state = LayoutPresets.normalizeState(saved);
    // Phase 7 folds Travel and Campaign into World. A hidden shortcut for the
    // retired Play destination has no element to restore and must not remain
    // as an unexplained item in the hidden-count badge. Preferences for the
    // Travel and Campaign regions themselves keep their old stable keys.
    state.hidden = state.hidden.filter(
      key => key !== 'navigation:workspace:play');
    return state;
  }

  function writeLayoutState() {
    try {
      layoutPreferences.hidden = Array.from(layoutHidden).sort();
      localStorage.setItem(LAYOUT_STORE, JSON.stringify(
        LayoutPresets.serializeState(layoutPreferences)));
    } catch (_error) { /* A custom layout is optional in private browsing. */ }
  }

  function readWorkspaceTabState() {
    try {
      const saved = JSON.parse(localStorage.getItem(WORKSPACE_TAB_STORE) || '{}');
      return Object.fromEntries(Object.entries(saved).filter(
        ([key, value]) => typeof value === 'string'
          // `__last` is the reserved destination key, not a workspace-to-tab
          // pair, so it has to survive a filter that only knows about pairs.
          && (WORKSPACES[key] || (key === '__last' && WORKSPACES[value]))
          // A session-only workspace starts fresh, whatever an older build saved.
          && !WORKSPACES[key]?.sessionOnly));
    } catch (_error) { return {}; }
  }

  function writeWorkspaceTabState() {
    // A session-only workspace keeps its section in memory for this run
    // and is never written, so the next start opens on its default.
    const persisted = Object.fromEntries(Object.entries(workspaceTabs)
      .filter(([key]) => !WORKSPACES[key]?.sessionOnly));
    try { localStorage.setItem(WORKSPACE_TAB_STORE, JSON.stringify(persisted)); }
    catch (_error) { /* Remembering a section is optional in private browsing. */ }
  }

  /* "Resume where I was" needs a destination as well as a section, and the
     existing store only ever held the section. It goes in the same record
     under a reserved key rather than in a new one, so a settings reset that
     clears remembered tabs clears this with them. */
  const LAST_WORKSPACE_KEY = '__last';

  /* Captured at load, before anything navigates. `setActiveWorkspace` records
     the destination as it changes, and the shell's own first sync sets `home`
     — so reading this at startup time would always answer "home" and Resume
     would silently become Library. */
  const BOOT_WORKSPACE = (() => {
    const saved = workspaceTabs[LAST_WORKSPACE_KEY];
    return WORKSPACES[saved] ? saved : 'home';
  })();

  function readLastWorkspace() {
    return BOOT_WORKSPACE;
  }

  function rememberLastWorkspace(workspaceId) {
    if (!WORKSPACES[workspaceId]
        || workspaceTabs[LAST_WORKSPACE_KEY] === workspaceId) return;
    workspaceTabs[LAST_WORKSPACE_KEY] = workspaceId;
    writeWorkspaceTabState();
  }

  function rememberWorkspaceTab(workspaceId, tabId) {
    const button = document.querySelector(
      `.tab-btn[data-workspace="${workspaceId}"][data-tab="${tabId}"]`);
    if (!button || workspaceTabs[workspaceId] === tabId) return;
    workspaceTabs[workspaceId] = tabId;
    writeWorkspaceTabState();
  }

  function preferredWorkspaceTab(workspaceId) {
    const depth = window.AtlasSurfaceDepth?.instance;
    const offered = tab => tab && !depth?.hidesEntry(`view:${tab}`) &&
      workspaceForTab(tab) === workspaceId && document.getElementById(`tab-${tab}`);
    const first = depth?.landing(workspaceId);
    if (offered(first)) return first;
    const remembered = workspaceTabs[workspaceId];
    if (offered(remembered)) return remembered;
    const focused = window.AtlasWorkspaceFocus?.instance?.landing?.(workspaceId, offered);
    return focused || WORKSPACES[workspaceId]?.defaultTab;
  }

  function workspaceForTab(tabId) {
    const tab = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
    return tab?.dataset.workspace || (tabId === 'region-project' || tabId === 'settlement' || tabId === 'tabletop' || tabId === 'empire' ? 'world'
      : tabId === 'gallery' ? 'home' : null);
  }

  /* The shell re-syncs on every class change inside the main view, which
     during a map drag is every frame. Writing values that are already there
     still mutates the page -- a restyle from <body> down and a wake-up for
     every observer -- so only differences are written. */
  function setAttributeIfChanged(element, name, value) {
    if (value === null) {
      if (element.hasAttribute(name)) element.removeAttribute(name);
    } else if (element.getAttribute(name) !== value) {
      element.setAttribute(name, value);
    }
  }

  function setActiveWorkspace(workspaceId) {
    const workspace = WORKSPACES[workspaceId];
    if (!workspace) return;
    if (document.body.dataset.activeWorkspace !== workspaceId) {
      document.body.dataset.activeWorkspace = workspaceId;
      window.AtlasSurfaceDepth?.instance?.paintPins();
    }
    rememberLastWorkspace(workspaceId);
    document.querySelectorAll('.workspace-btn').forEach(button => {
      const active = button.dataset.workspace === workspaceId;
      button.classList.toggle('active', active);
      setAttributeIfChanged(button, 'aria-current', active ? 'page' : null);
    });
    const label = document.getElementById('workspace-context-label');
    if (label && label.textContent !== workspace.label) label.textContent = workspace.label;
    if (document.body.classList.contains('layout-drawer-open')) {
      discoverLayoutZones();
      renderLayoutGroups();
    }
  }

  function syncContextNavigation(tabId = activeTabId()) {
    document.querySelectorAll('.tab-btn[data-tab]').forEach(button => {
      const active = button.dataset.tab === tabId;
      setAttributeIfChanged(button, 'aria-controls', `tab-${button.dataset.tab}`);
      setAttributeIfChanged(button, 'aria-current', active ? 'page' : null);
    });
  }

  // Create's tab id, a route rather than words on the page.
  const CREATE_TAB = 'explorer';

  function openTab(tabId) {
    const button = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
    const workspace = workspaceForTab(tabId);
    if (!workspace || !document.getElementById(`tab-${tabId}`)) return false;
    setActiveWorkspace(workspace);
    if (button) button.click();
    else window.switchTab?.(tabId);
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
    syncContextNavigation(tabId);
    rememberWorkspaceTab(workspace, tabId);
  }

  const NAVIGATION_KEYS = new Set(['ArrowLeft', 'ArrowRight', 'Home', 'End']);

  function handleNavigationKey(event, selector) {
    if (!NAVIGATION_KEYS.has(event.key)) return;
    const current = event.target.closest?.(selector);
    if (!current) return;
    const controls = Array.from(event.currentTarget.querySelectorAll(selector))
      .filter(control => !control.disabled && control.getClientRects().length);
    const index = controls.indexOf(current);
    if (index < 0 || !controls.length) return;
    let next = index;
    if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = controls.length - 1;
    else if (event.key === 'ArrowRight') next = (index + 1) % controls.length;
    else if (event.key === 'ArrowLeft') {
      next = (index - 1 + controls.length) % controls.length;
    }
    event.preventDefault();
    controls[next].focus();
    controls[next].click();
  }

  /* A rail label is one word on one line (survey-sheet.css). The words of
     another language can be longer than the rail is wide: such a label is
     set tighter, then a step smaller, and only one that still cannot fit
     (a large text size) may wrap. Measured, not guessed by length, so a
     narrow word in a long language keeps its look. */
  const RAIL_LABELS = '#app .header-actions :is(button, a) > span, '
    + '#app .workspace-nav > :is(button, a) > span, #app .rail-search .search-entry-label > span';
  function fitRailLabels() {
    const labels = [...document.querySelectorAll(RAIL_LABELS)];
    labels.forEach(label => label.removeAttribute('data-rail-fit'));
    const over = label => label.scrollWidth > label.clientWidth + 0.5;
    let long = labels.filter(label => label.offsetParent && over(label));
    for (const fit of ['tight', 'small', 'wrap']) {
      long.forEach(label => label.setAttribute('data-rail-fit', fit));
      long = long.filter(over);
    }
  }
  function setupRailLabels() {
    let queued = false;
    const refit = () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; fitRailLabels(); });
    };
    window.addEventListener('atlas:interface-language-changed', refit);
    window.addEventListener('resize', refit);
    document.fonts?.ready?.then(refit);
    refit();
  }

  function setupNavigationKeyboard() {
    document.querySelector('.workspace-nav')?.addEventListener(
      'keydown', event => handleNavigationKey(event, '.workspace-btn'));
    document.querySelector('.context-nav-row .nav-tabs')?.addEventListener(
      'keydown', event => handleNavigationKey(event, '.tab-btn'));
  }

  /* The existing-map door lives on the Create sheet. Choosing it here is
     the route's answer, so Create opens on the Import route with the door in
     view rather than on Advanced settings with the chooser still asking. */
  function openImportWorkshop() {
    openTab(CREATE_TAB);
    document.dispatchEvent(new CustomEvent('atlas:create-choice', {
      detail: { choice: 'import' },
    }));
  }

  /* The blank canvas is the Import/Draw path's second door; the desk
     offers it as a first step of its own, the way it offers Import. */
  function openBlankCanvas() {
    const button = document.querySelector('.tab-btn[data-tab="explorer"]');
    if (button) setActiveWorkspace(button.dataset.workspace);
    // The canvas door is bound when Create's workspace loads, so the click
    // waits for the Create tab to open rather than for one turn of the loop.
    Promise.resolve(window.switchTab ? window.switchTab(CREATE_TAB) : openTab(CREATE_TAB))
      .then(() => window.setTimeout(() => document.getElementById('btn-draw-world')?.click(), 0));
  }

  /* The flat world's sheet is Create's too (flat-world-create.js binds its
     door when Create's workspace loads), so the card opens Create first. */
  function openHabitatSheet(ringworld = false, recipe = null) {
    const button = document.querySelector('.tab-btn[data-tab="explorer"]');
    if (button) setActiveWorkspace(button.dataset.workspace);
    Promise.resolve(window.switchTab ? window.switchTab(CREATE_TAB) : openTab(CREATE_TAB))
      .then(() => {
        if (ringworld === 'torus') window.AtlasTorusCreate?.open(recipe);
        else if (ringworld === 'planet_ring') window.AtlasRingworldCreate?.open(recipe, 'planet_ring');
        else if (ringworld) window.AtlasRingworldCreate?.open(recipe);
        else if (recipe) window.AtlasFlatWorldCreate?.instance?.open(recipe);
        else document.getElementById('btn-flat-world')?.click();
      });
  }

  document.addEventListener('cartovox:home-ring', event => openHabitatSheet(true, event.detail));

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
        // Primary destinations resume the author's last contextual section.
        // Task-specific shortcuts remain exact routes to their declared/default
        // surface (for example, "Create a world" still opens the Brief).
        const tab = workspaceControl.classList.contains('workspace-btn')
          ? preferredWorkspaceTab(id)
          : workspaceControl.dataset.defaultTab || WORKSPACES[id]?.defaultTab;
        if (tab) openTab(tab);
        resetWorkspaceScroll(id);
        return;
      }
      const tabControl = event.target.closest('[data-open-tab]');
      if (tabControl) {
        event.preventDefault();
        openTab(tabControl.dataset.openTab);
        // A start card that already answers the route's first question
        // ("Generate a world") should not be asked it again.
        if (tabControl.dataset.createChoice) {
          document.dispatchEvent(new CustomEvent('atlas:create-choice', {
            detail: { choice: tabControl.dataset.createChoice },
          }));
        }
        return;
      }
      if (event.target.closest('[data-open-import]')) {
        event.preventDefault();
        openImportWorkshop();
        return;
      }
      if (event.target.closest('[data-open-draw]')) {
        event.preventDefault();
        openBlankCanvas();
        return;
      }
      if (event.target.closest('#flat-world-new-from-settings, #ringworld-new-from-settings, #torus-new-from-settings')) {
        event.preventDefault();
        openHabitatSheet(event.target.closest('#torus-new-from-settings') ? 'torus'
          : Boolean(event.target.closest('#ringworld-new-from-settings')),
        window.AtlasFlatWorldMap?.instance?.workshopRecipe());
        return;
      }
      if (event.target.closest('[data-open-torus]')) {
        event.preventDefault();
        openHabitatSheet('torus');
        return;
      }
      if (event.target.closest('[data-open-planet-ring]')) {
        event.preventDefault();
        openHabitatSheet('planet_ring');
        return;
      }
      if (event.target.closest('[data-open-ringworld]')) {
        event.preventDefault();
        openHabitatSheet(true);
        return;
      }
      if (event.target.closest('[data-open-flat-world]')) {
        event.preventDefault();
        openHabitatSheet();
        return;
      }
      if (event.target.closest('.tab-btn')) {
        window.setTimeout(syncWorkspaceFromView, 0);
      }
    });

    const main = document.querySelector('.main-content');
    if (main && typeof MutationObserver !== 'undefined') {
      // Which workspace is current follows the active tab view (or tab
      // button) alone; the map's own class changes, every frame of a drag,
      // leave both as they were.
      new MutationObserver(records => {
        if (records.some(record => record.target.matches?.('.tab-view, .tab-btn'))) {
          syncWorkspaceFromView();
        }
      }).observe(main, {
        subtree: true,
        attributes: true,
        attributeFilter: ['class'],
      });
    }
    syncWorkspaceFromView();
    setupNavigationKeyboard();
  }

  function panelKey(panel, index) {
    if (panel.id) return panel.id;
    const raw = panel.dataset.collapseLabel || `panel-${index + 1}`;
    return raw.toLowerCase().replace(/[^a-z0-9]+/g, '-');
  }

  function setPanelCollapsed(panel, button, collapsed, options = {}) {
    const label = panel.dataset.collapseLabel ? t(panel.dataset.collapseLabel) : t('panel');
    panel.classList.toggle('is-panel-collapsed', collapsed);
    button.setAttribute('aria-expanded', String(!collapsed));
    const said = collapsed ? t('Show {panel}', { panel: label }) : t('Hide {panel}', { panel: label });
    button.setAttribute('aria-label', said);
    button.title = collapsed ? t('Expand {panel} to see its contents again.', {panel: label})
      : t('Fold {panel} to make more room in this workspace.', {panel: label});
    const text = button.querySelector('.panel-collapse-label');
    if (text) text.textContent = said;
    const use = button.querySelector('use');
    if (use) use.setAttribute('href', '#i-chevron');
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

  function collapseButtonForPanel(panel) {
    const generated = panel.querySelector(':scope > .panel-collapse-bar button');
    if (generated || !panel.id) return generated;
    return document.querySelector(
      `[data-collapse-toggle][aria-controls="${panel.id}"]`);
  }

  function enhanceCollapsiblePanel(panel, index) {
    if (panel.dataset.collapseEnhanced === 'true') return;
    panel.dataset.collapseEnhanced = 'true';
    panel.dataset.collapseKey = panelKey(panel, index);

    /* World has an external toggle maintained by app.js. An authored toggle
       opts into this system with data-collapse-toggle so it can live in a
       useful toolbar instead of forcing a single-purpose row into the panel. */
    const existingControl = panel.id
      ? document.querySelector(`[aria-controls="${panel.id}"]`)
      : null;
    const authoredButton = existingControl?.matches('[data-collapse-toggle]')
      ? existingControl
      : null;
    if (existingControl && !authoredButton) {
      existingControl.classList.add('panel-collapse-toggle');
      existingControl.querySelector('use')?.setAttribute('href', '#i-chevron');
      return;
    }

    const side = panel.matches('aside, .brief-panel, .history-controls, .globe-panel');
    panel.classList.toggle('collapsible-side', side);
    panel.dataset.collapseIconOnly = 'true';
    let button = authoredButton;
    if (!button) {
      const bar = document.createElement('div');
      bar.className = 'panel-collapse-bar';
      button = document.createElement('button');
      button.type = 'button';
      button.className = 'panel-collapse-toggle';
      button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg>';
      bar.appendChild(button);
      panel.prepend(bar);
    }
    button.classList.add('panel-collapse-toggle');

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

  function cleanLayoutLabel(value, fallback = 'Untitled item') {
    const text = String(value || '').replace(/\s+/g, ' ').trim();
    return (text || fallback).slice(0, 96);
  }

  // `textContent` concatenates nested elements with no separator, so a settings
  // field built from <span>radius_km<span>800 - 40000</span></span> read as
  // "radius_km800 - 40000" in the drawer. Join the parts instead.
  function readableText(node) {
    if (!node) return '';
    return Array.from(node.childNodes).map(child =>
      child.nodeType === 3 ? child.nodeValue : readableText(child)).join(' ');
  }

  function layoutSlug(value) {
    return cleanLayoutLabel(value, 'item').toLowerCase()
      .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'item';
  }

  function layoutGroupForElement(element) {
    const tabId = element.closest('.tab-view')?.id?.replace(/^tab-/, '');
    return workspaceForTab(tabId) || 'app';
  }

  /* A zone is named by its key, from the fixed table in layout-presets.js,
     or from the attributes that say what it is for. Never from its heading
     or summary: those say what the panel holds right now ("No historical
     eras yet", "Sculpt terrain Hide controls"), and the first reading was
     kept for the whole session. */
  function regionLabel(element, key = '') {
    return cleanLayoutLabel(LayoutPresets.zoneLabel(key, {
      layoutLabel: element.dataset.layoutLabel,
      collapseLabel: element.dataset.collapseLabel,
      mapLabel: element.dataset.mapLabel,
      ariaLabel: element.getAttribute('aria-label'),
      id: element.id,
    }), 'Workspace area');
  }

  function controlLabel(control, labels) {
    const labelled = control.getAttribute('aria-labelledby');
    const labelledText = labelled && readableText(document.getElementById(labelled));
    const explicit = readableText(labels?.[0]);
    return cleanLayoutLabel(
      control.getAttribute('aria-label')
      || labelledText
      || explicit
      || control.title
      || control.dataset?.tip
      || readableText(control)
      || control.placeholder
      || control.name
      || control.id,
      'Control');
  }

  /* What "hide this option" has to remove.
     A field's visible name lives in its row or in a sibling <label for=...>,
     never inside the control itself, so hiding the bare <input> left the
     option's name, range and note sitting there above an empty slot. Hide the
     whole field group when the markup provides one. */
  const LAYOUT_FIELD_GROUPS = '[data-setting-row], .setting-row, .travel-field, label';

  function layoutControlTarget(control) {
    if (!control.matches('input, select, textarea')) return control;
    return control.closest(LAYOUT_FIELD_GROUPS) || control;
  }

  function registerLayoutZone({ key, label, readLabel, group, kind = 'region', note = '',
    element = null, bodyClass = '' }) {
    if (!key) return;
    let actualKey = key;
    if (element?.dataset.layoutKey) actualKey = element.dataset.layoutKey;
    else if (element) element.dataset.layoutKey = actualKey;
    let zone = layoutZones.get(actualKey);
    if (!zone) {
      zone = {
        key: actualKey,
        label: readLabel || (() => t(cleanLayoutLabel(label))),
        group: group || (element ? layoutGroupForElement(element) : 'app'),
        kind,
        note,
        bodyClass,
        elements: new Set(),
      };
      layoutZones.set(actualKey, zone);
    }
    if (readLabel) zone.label = readLabel;
    if (element) {
      Array.from(zone.elements).forEach(saved => {
        if (!saved.isConnected) zone.elements.delete(saved);
      });
      zone.elements.add(element);
    }
    applyLayoutZone(zone);
  }

  function applyLayoutZone(zone) {
    const hidden = layoutHidden.has(zone.key);
    if (zone.bodyClass) document.body.classList.toggle(zone.bodyClass, hidden);
    zone.elements.forEach(element => {
      if (!element.isConnected) return;
      element.classList.toggle('layout-zone-hidden', hidden);
      if (element.classList.contains('collapsible-side')) {
        const parent = element.parentElement;
        parent?.classList.toggle('has-layout-hidden-sidebar',
          !!parent.querySelector(':scope > .collapsible-side.layout-zone-hidden'));
      }
    });
  }

  function applyLayoutState() {
    layoutZones.forEach(applyLayoutZone);
    updateLayoutLauncher();
    window.dispatchEvent(new Event('resize'));
  }

  /* A zone with no id has to derive its key. That key used to carry the
     element's position in a document-wide NodeList, so adding one panel
     anywhere renumbered every zone after it — and a saved choice then pointed
     at nothing, or worse, at a different panel. Derive from the element's own
     tab and label instead, and number only against same-named siblings seen in
     the same pass, which is the one case where nothing else can tell them
     apart. */
  function derivedLayoutKey(prefix, parts, seen) {
    const base = `${prefix}:${parts.filter(Boolean).join('-')}`;
    const seenBefore = (seen.get(base) || 0) + 1;
    seen.set(base, seenBefore);
    const key = seenBefore === 1 ? base : `${base}-${seenBefore}`;
    adoptLegacyLayoutKey(key);
    return key;
  }

  /* Choices saved under the old document-wide numbering would otherwise be
     stranded on keys no element claims any more. Move the first such entry
     onto the stable key once, rather than making authors hide it again. */
  function adoptLegacyLayoutKey(key) {
    if (layoutHidden.has(key)) return;
    const legacy = Array.from(layoutHidden).find(saved =>
      saved !== key && saved.replace(/-\d+$/, '') === key);
    if (!legacy) return;
    layoutHidden.delete(legacy);
    layoutHidden.add(key);
    writeLayoutState();
  }

  function registerLayoutRegions() {
    const seen = new Map();
    LAYOUT_REGION_CATALOG.forEach(definition => {
      document.querySelectorAll(definition.selector).forEach(element => {
        registerLayoutZone({ ...definition, element,
          group: layoutGroupForElement(element) });
      });
    });

    document.querySelectorAll('.tab-view [data-collapsible]').forEach(element => {
      // `collapseKey` is the panel's own id or label slug, except when the
      // panel has neither and it falls back to a position. Take the first two
      // and derive the third, so no layout key is ever positional.
      const named = element.id
        || (element.dataset.collapseLabel && layoutSlug(element.dataset.collapseLabel));
      const key = named ? `panel:${named}` : derivedLayoutKey('panel', [
        element.closest('.tab-view')?.id || 'tab',
        layoutSlug(regionLabel(element)),
      ], seen);
      registerLayoutZone({
        key,
        label: regionLabel(element, key),
        group: layoutGroupForElement(element),
        element,
      });
    });

    document.querySelectorAll('.tab-view [data-map-surface]').forEach(element => {
      // An id or an author-given map label already names this surface without
      // reference to anything around it; only the unnamed case has to derive.
      const named = element.id || (element.dataset.mapLabel
        && layoutSlug(element.dataset.mapLabel));
      const key = named ? `map:${named}` : derivedLayoutKey('map', [
        element.closest('.tab-view')?.id || 'tab',
        layoutSlug(regionLabel(element)),
      ], seen);
      registerLayoutZone({
        key,
        label: regionLabel(element, key),
        group: layoutGroupForElement(element),
        kind: 'region',
        note: 'Map surface',
        element,
      });
    });

    document.querySelectorAll(
      '.tab-view .page-head, .tab-view details[id], #settings-body > .settings-group'
    ).forEach(element => {
      const tab = element.closest('.tab-view')?.id?.replace(/^tab-/, '') || 'workspace';
      const expert = element.matches('#settings-body > .settings-group');
      /* A page heading is the one per tab, so the tab names it. Its text is
         what the page currently says and was the key until Delta V5, so a
         Chronicle heading changed identity the moment eras arrived. */
      const key = element.id ? `region:${element.id}`
        : element.matches('.page-head') ? derivedLayoutKey('region', [tab, 'heading'], seen)
          : derivedLayoutKey('region', [tab, layoutSlug(regionLabel(element))], seen);
      const label = regionLabel(element, key);
      registerLayoutZone({
        key,
        label,
        group: layoutGroupForElement(element),
        kind: expert ? 'expert' : 'region',
        note: expert ? 'Advanced setting group' : '',
        element,
      });
    });
  }

  function registerLayoutNavigation() {
    document.querySelectorAll('.workspace-btn[data-workspace]').forEach(button => {
      registerLayoutZone({
        key: `navigation:workspace:${button.dataset.workspace}`,
        readLabel: () => t('{name} workspace shortcut', { name: cleanLayoutLabel(button.textContent) }),
        group: 'app',
        kind: 'control',
        note: 'Individual navigation item',
        element: button,
      });
    });
    document.querySelectorAll('.tab-btn[data-tab]').forEach(button => {
      registerLayoutZone({
        key: `navigation:submenu:${button.dataset.tab}`,
        readLabel: () => t('{name} submenu item', { name: cleanLayoutLabel(button.textContent) }),
        group: button.dataset.workspace || workspaceForTab(button.dataset.tab) || 'app',
        kind: 'control',
        note: 'Individual navigation item',
        element: button,
      });
    });
  }

  /* Every control's own <label>s, read once for a whole pass. A control's
     `labels` walks the entire document each time it is read, and a pass asks
     it of every control it has not seen: hundreds of them, twice each, when
     the settings sheet is redrawn. A label names the control its `control`
     names, and the lists keep document order, as `labels` does. */
  function labelIndex() {
    const index = new Map();
    document.querySelectorAll('label').forEach(label => {
      const control = label.control;
      if (!control) return;
      if (!index.has(control)) index.set(control, []);
      index.get(control).push(label);
    });
    return index;
  }

  function registerLayoutControls() {
    const targets = new Set();
    let labels = null;
    document.querySelectorAll(
      '.tab-view button[id], .tab-view input[id], .tab-view select[id], '
      + '.tab-view textarea[id], .tab-view a[id]'
    ).forEach(control => {
      if (control.closest('#layout-drawer')) return;
      const target = layoutControlTarget(control);
      if (targets.has(target) || target.dataset.layoutKey) return;
      targets.add(target);
      labels = labels || labelIndex();
      const own = labels.get(control);
      const definition = {
        key: `control:${control.id}`,
        readLabel: () => t(controlLabel(control, own || null)),
        group: layoutGroupForElement(control),
        kind: 'control',
        note: 'Individual control',
      };
      registerLayoutZone({ ...definition, element: target });
      // No field group to hide, but the name still sits outside the control.
      // Carrying the label in the same zone keeps them hidden together.
      const named = own?.[0];
      if (named && !target.contains(named)) {
        registerLayoutZone({ ...definition, element: named });
      }
    });
  }

  /* Everything discoverLayoutZones() registers, as one selector: a mutation
     that adds none of it gives a pass nothing new to find. */
  const LAYOUT_DISCOVERABLE = [
    ...LAYOUT_REGION_CATALOG.map(definition => definition.selector),
    '.tab-view [data-collapsible]', '.tab-view [data-map-surface]',
    '.tab-view .page-head', '.tab-view details[id]', '#settings-body > .settings-group',
    '.workspace-btn[data-workspace]', '.tab-btn[data-tab]',
    '.tab-view button[id]', '.tab-view input[id]', '.tab-view select[id]',
    '.tab-view textarea[id]', '.tab-view a[id]',
  ].join(', ');

  function addsLayoutZone(record) {
    return Array.from(record.addedNodes).some(node => node.nodeType === 1
      && (node.matches(LAYOUT_DISCOVERABLE) || node.querySelector(LAYOUT_DISCOVERABLE)));
  }

  function discoverLayoutZones() {
    registerLayoutZone({
      key: 'chrome:topbar',
      label: 'Workspace rail',
      group: 'app',
      kind: 'chrome',
      note: 'Create, World, Write and Library',
      bodyClass: 'layout-hide-topbar',
    });
    registerLayoutZone({
      key: 'chrome:submenu',
      label: 'Section bar',
      group: 'app',
      kind: 'chrome',
      note: 'The section tabs above the work',
      bodyClass: 'layout-hide-submenu',
    });
    registerLayoutRegions();
    registerLayoutNavigation();
    registerLayoutControls();
    syncCuratedLayoutDefaults();
  }

  function layoutZoneSnapshot() {
    return visibleLayoutZones().map(zone => ({
      key: zone.key,
      label: zone.label(),
      group: zone.group,
      kind: zone.kind,
    }));
  }

  function sameHiddenKeys(left, right) {
    const a = Array.from(left).sort();
    const b = Array.from(right).sort();
    return a.length === b.length && a.every((key, index) => key === b[index]);
  }

  /* A curated preset is a default policy, not a one-off batch of toggles.
     When a dynamic panel is discovered later it receives that preset's
     visibility too. Unknown saved keys are retained by the pure preset
     module, so opening an older CartoVox never discards preferences it cannot
     currently render. */
  function syncCuratedLayoutDefaults() {
    if (layoutPreferences.preset === LayoutPresets.CUSTOM_ID) return;
    const next = LayoutPresets.applyPreset(
      layoutPreferences, layoutPreferences.preset, layoutZoneSnapshot());
    const hidden = new Set(next.hidden);
    if (sameHiddenKeys(layoutHidden, hidden)) return;
    layoutPreferences = next;
    layoutHidden = hidden;
    writeLayoutState();
  }

  function markLayoutCustom() {
    layoutPreferences.hidden = Array.from(layoutHidden);
    layoutPreferences = LayoutPresets.markCustom(layoutPreferences);
  }

  function setLayoutHidden(key, hidden) {
    markLayoutCustom();
    if (hidden) layoutHidden.add(key);
    else layoutHidden.delete(key);
    writeLayoutState();
    applyLayoutState();
    const row = document.querySelector(`[data-layout-row-key="${key}"]`);
    row?.classList.toggle('is-hidden-choice', hidden);
    row?.setAttribute('aria-checked', String(!hidden));
    updateLayoutGroupCounts();
  }

  function visibleLayoutZones() {
    return Array.from(layoutZones.values()).filter(zone =>
      zone.bodyClass || Array.from(zone.elements).some(element => element.isConnected));
  }

  function updateLayoutLauncher() {
    // Keep unknown saved keys for future/plugin zones without presenting them
    // as mysterious hidden items the author cannot currently recover.
    const available = new Set(visibleLayoutZones().map(zone => zone.key));
    const count = Array.from(layoutHidden).filter(key => available.has(key)).length;
    const activePreset = LayoutPresets.preset(layoutPreferences.preset);
    const baseline = layoutPreferences.baseline
      ? LayoutPresets.preset(layoutPreferences.baseline) : null;
    const layoutName = activePreset.id === LayoutPresets.CUSTOM_ID && baseline
      ? t('Custom, based on {preset}', { preset: t(baseline.label) }) : t(activePreset.label);
    const summary = document.getElementById('layout-summary');
    document.querySelectorAll('[data-layout-launcher]').forEach(launcher => {
      launcher.setAttribute('aria-label', count
        ? (count === 1 ? t('Layout: {name}, 1 item hidden', { name: layoutName })
          : t('Layout: {name}, {count} items hidden', { name: layoutName, count }))
        : t('Layout: {name}, every panel visible', { name: layoutName }));
      launcher.title = count
        ? t('{name} layout · {count} hidden', { name: layoutName, count })
        : t('{name} layout · every panel visible', { name: layoutName });
    });
    document.querySelectorAll('[data-layout-hidden-count]').forEach(badge => {
      badge.textContent = String(count);
      badge.hidden = count === 0;
    });
    if (summary) {
      summary.textContent = count
        ? `${layoutName} · ${t('{count} hidden', { count })}`
        : `${layoutName} · ${t('every panel is visible')}`;
    }
    renderLayoutPresetPicker();
  }

  function updateLayoutGroupCounts() {
    document.querySelectorAll('[data-layout-group-count]').forEach(count => {
      const group = count.dataset.layoutGroupCount;
      const zones = visibleLayoutZones().filter(zone => zone.group === group);
      const hidden = zones.filter(zone => layoutHidden.has(zone.key)).length;
      count.textContent = hidden ? t('{count} hidden', { count: hidden }) : t('all visible');
    });
    updateLayoutLauncher();
  }

  function makeLayoutRow(zone) {
    const row = document.createElement('button');
    row.type = 'button';
    row.setAttribute('role', 'switch');
    row.setAttribute('aria-checked', String(!layoutHidden.has(zone.key)));
    row.className = 'layout-option';
    row.dataset.layoutRowKey = zone.key;
    row.dataset.layoutToggle = zone.key;
    row.classList.toggle('is-hidden-choice', layoutHidden.has(zone.key));
    const track = document.createElement('span');
    track.className = 'layout-option-track';
    track.setAttribute('aria-hidden', 'true');
    const copy = document.createElement('span');
    copy.className = 'layout-option-copy';
    const strong = document.createElement('strong');
    strong.textContent = zone.label;
    /* What a zone holds is a tip, not a line under every switch; it still
       feeds the search below. */
    row.setAttribute('data-tip', zone.note || t('Choose whether {name} appears in this workspace.', { name: zone.label }));
    copy.append(strong);
    row.append(track, copy);
    return row;
  }

  function renderLayoutGroups() {
    const host = document.getElementById('layout-groups');
    if (!host) return;
    const query = document.getElementById('layout-search')?.value.trim().toLowerCase() || '';
    const detailed = document.getElementById('layout-show-controls')?.checked || !!query;
    const active = document.body.dataset.activeWorkspace || 'home';
    const order = ['app', active, ...Object.keys(WORKSPACES).filter(key => key !== active)];
    const available = visibleLayoutZones().map(zone => ({
      ...zone, label: zone.label(), note: zone.note && t(zone.note),
    }));
    const groupLabels = Object.fromEntries(order.map(group => [group,
      t(LAYOUT_GROUP_LABELS[group] || group)]));
    const zonesByGroup = new Map(order.map(group => [group,
      available.filter(zone => {
        if (zone.group !== group) return false;
        if (['control', 'expert'].includes(zone.kind) && !detailed) return false;
        if (!query) return true;
        return `${zone.label} ${zone.note} ${groupLabels[group]}`
          .toLowerCase().includes(query);
      }).sort((a, b) => {
        const kindOrder = { chrome: 0, region: 1, expert: 2, control: 3 };
        return (kindOrder[a.kind] - kindOrder[b.kind]) || a.label.localeCompare(b.label);
      })]));
    const signature = JSON.stringify({ query, detailed, active, groupLabels,
      groups: order.map(group => [group, ...(zonesByGroup.get(group) || []).map(
        zone => [zone.key, zone.label, zone.note, zone.kind])]) });

    /* The main workspace streams in maps and diagnostics after a world opens.
       Mutation-driven rediscovery must not detach a switch between pointer
       down and click, or reset the author's scroll/focus when the catalog did
       not actually change. Hidden state is updated in place; only a real
       catalog/filter change rebuilds the list. */
    if (signature === layoutGroupsSignature && host.children.length) {
      host.querySelectorAll('[data-layout-row-key]').forEach(row => {
        const hidden = layoutHidden.has(row.dataset.layoutRowKey);
        row.classList.toggle('is-hidden-choice', hidden);
        row.setAttribute('aria-checked', String(!hidden));
      });
      updateLayoutGroupCounts();
      return;
    }
    const openGroups = new Set(Array.from(
      host.querySelectorAll('details[open][data-layout-group]'),
      section => section.dataset.layoutGroup));
    layoutGroupsSignature = signature;
    host.replaceChildren();

    order.forEach(group => {
      const zones = zonesByGroup.get(group) || [];
      if (!zones.length) return;
      const section = document.createElement('details');
      section.className = 'layout-group';
      section.dataset.layoutGroup = group;
      section.open = !!query || openGroups.has(group)
        || group === 'app' || group === active;
      const summary = document.createElement('summary');
      const title = document.createElement('strong');
      title.textContent = groupLabels[group];
      const count = document.createElement('span');
      count.dataset.layoutGroupCount = group;
      summary.append(title, count);
      const list = document.createElement('div');
      list.className = 'layout-option-list';
      let previousKind = '';
      zones.forEach(zone => {
        if (['expert', 'control'].includes(zone.kind)
            && !['expert', 'control'].includes(previousKind)) {
          const divider = document.createElement('span');
          divider.className = 'layout-option-divider';
          divider.textContent = t('Expert customisation');
          list.appendChild(divider);
        }
        list.appendChild(makeLayoutRow(zone));
        previousKind = zone.kind;
      });
      section.append(summary, list);
      host.appendChild(section);
    });
    if (!host.children.length) {
      const empty = document.createElement('p');
      empty.className = 'layout-no-results';
      empty.textContent = t('No layout items match that search.');
      host.appendChild(empty);
    }
    updateLayoutGroupCounts();
  }

  function sayLayout(message) {
    const status = document.getElementById('layout-status');
    if (status) status.textContent = message;
  }

  function renderLayoutPresetPicker() {
    const host = document.getElementById('layout-preset-picker');
    if (!host) return;
    const current = LayoutPresets.preset(layoutPreferences.preset);
    const baseline = layoutPreferences.baseline
      ? LayoutPresets.preset(layoutPreferences.baseline) : null;
    const selected = layoutPreviewPreset
      ? LayoutPresets.preset(layoutPreviewPreset) : current;

    host.querySelectorAll('[data-layout-preset]').forEach(button => {
      const id = button.dataset.layoutPreset;
      button.setAttribute('aria-pressed', String(id === current.id));
      button.classList.toggle('is-current', id === current.id);
      button.classList.toggle('is-preview', id === layoutPreviewPreset);
    });
    const currentLabel = document.getElementById('layout-preset-current');
    if (currentLabel) {
      currentLabel.textContent = current.id === LayoutPresets.CUSTOM_ID && baseline
        ? t('Current: Custom · based on {preset}', { preset: t(baseline.label) })
        : t('Current: {preset}', { preset: t(current.label) });
    }
    const description = document.getElementById('layout-preset-description');
    if (description) description.textContent = t(selected.description);

    const baselineButton = host.querySelector('[data-layout-baseline-preview]');
    if (baselineButton) {
      const available = current.id === LayoutPresets.CUSTOM_ID && baseline;
      baselineButton.hidden = !available;
      if (available) {
        baselineButton.dataset.layoutBaselinePreview = baseline.id;
        baselineButton.textContent = t('Preview {preset} baseline', { preset: t(baseline.label) });
      }
    }

    const preview = document.getElementById('layout-preset-preview');
    if (!preview) return;
    preview.hidden = !layoutPreviewPreset;
    if (!layoutPreviewPreset) return;
    const result = LayoutPresets.preview(
      layoutPreviewPreset, layoutZoneSnapshot(), Array.from(layoutHidden));
    const summary = preview.querySelector('[data-layout-preview-summary]');
    if (summary) {
      const changed = result.showCount + result.hideCount;
      summary.textContent = changed
        ? (changed === 1
          ? t('{preset} will show {show} and hide {hide} currently available item.', { preset: t(selected.label), show: result.showCount, hide: result.hideCount })
          : t('{preset} will show {show} and hide {hide} currently available items.', { preset: t(selected.label), show: result.showCount, hide: result.hideCount }))
        : t('{preset} already matches every currently available layout item.', { preset: t(selected.label) });
    }
    const list = preview.querySelector('[data-layout-preview-list]');
    if (list) {
      list.replaceChildren();
      result.changes.slice(0, 5).forEach(change => {
        const item = document.createElement('li');
        item.textContent = change.action === 'hide'
          ? t('Hide {panel}', { panel: change.label }) : t('Show {panel}', { panel: change.label });
        list.appendChild(item);
      });
      if (result.changes.length > 5) {
        const more = document.createElement('li');
        more.textContent = t('Plus {count} more changes', { count: result.changes.length - 5 });
        list.appendChild(more);
      }
    }
    const apply = preview.querySelector('[data-layout-preset-apply]');
    if (apply) {
      apply.dataset.layoutPresetApply = selected.id;
      apply.textContent = t('Apply {preset}', { preset: t(selected.label) });
    }
  }

  function previewLayoutPreset(id) {
    const selected = LayoutPresets.preset(id);
    layoutPreviewPreset = selected.id === LayoutPresets.CUSTOM_ID
      || selected.id === layoutPreferences.preset ? null : selected.id;
    renderLayoutPresetPicker();
  }

  function applyLayoutPreset(id) {
    const selected = LayoutPresets.preset(id);
    if (selected.id === LayoutPresets.CUSTOM_ID) return;
    discoverLayoutZones();
    layoutPreferences.hidden = Array.from(layoutHidden);
    layoutPreferences = LayoutPresets.applyPreset(
      layoutPreferences, selected.id, layoutZoneSnapshot());
    layoutHidden = new Set(layoutPreferences.hidden);
    layoutPreviewPreset = null;
    writeLayoutState();
    applyLayoutState();
    renderLayoutGroups();
  }

  /* Layout lives in App settings since 1.0 (Workspace & layout): the rail's
     own Layout button and its drawer duplicated a section of Settings, and
     Tools shown was said twice. The panel is built here, once, and moved
     into the settings dialog when that mounts (app-settings.html is fetched
     on first open); this file stays its only writer. `layout-drawer-open`
     means the panel is on screen, so live discovery re-renders it. */
  function layoutPanelShown() {
    const dialog = document.getElementById('app-settings');
    const section = document.getElementById('settings-panel-workspace');
    const drawer = document.getElementById('layout-drawer');
    return Boolean(dialog && !dialog.hidden && section && !section.hidden
      && drawer && section.contains(drawer));
  }

  function showLayoutPanel() {
    discoverLayoutZones();
    renderLayoutGroups();
    sayLayout('');
    document.body.classList.add('layout-drawer-open');
    document.getElementById('layout-drawer')?.setAttribute('aria-hidden', 'false');
  }

  function hideLayoutPanel() {
    document.body.classList.remove('layout-drawer-open');
    document.getElementById('layout-drawer')?.setAttribute('aria-hidden', 'true');
  }

  function mountLayoutInSettings() {
    const host = document.getElementById('settings-layout-host');
    const drawer = document.getElementById('layout-drawer');
    if (!host || !drawer || host.contains(drawer)) return Boolean(host && drawer);
    host.append(drawer);
    drawer.hidden = false;
    const dialog = document.getElementById('app-settings');
    if (dialog && typeof MutationObserver !== 'undefined') {
      // Settings shows one section at a time and hides itself on close; the
      // panel follows, so a hidden list is not re-rendered on every change.
      new MutationObserver(() => {
        if (layoutPanelShown()) {
          if (!document.body.classList.contains('layout-drawer-open')) showLayoutPanel();
        } else if (document.body.classList.contains('layout-drawer-open')) {
          hideLayoutPanel();
        }
      }).observe(dialog, { attributes: true, attributeFilter: ['hidden'], subtree: true });
    }
    return true;
  }

  function openLayoutDrawer() {
    return Promise.resolve(window.atlasAppSettingsSurface?.open?.('workspace')).then(() => {
      if (!mountLayoutInSettings()) return;
      showLayoutPanel();
      document.getElementById('layout-drawer')?.scrollIntoView?.({ block: 'start' });
      window.setTimeout(() => document.getElementById('layout-search')?.focus(), 0);
    });
  }

  function closeLayoutDrawer() {
    hideLayoutPanel();
    window.atlasAppSettingsSurface?.close?.();
  }

  function buildLayoutCustomizer() {
    // Hiding the top bar hides the settings button with it. This handle is
    // fixed to the viewport, so it stays the way back to Layout.
    const recoveryLauncher = document.createElement('button');
    recoveryLauncher.id = 'layout-recovery-launcher';
    recoveryLauncher.className = 'layout-recovery-launcher';
    recoveryLauncher.type = 'button';
    recoveryLauncher.dataset.layoutLauncher = 'true';
    recoveryLauncher.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-panel"></use></svg>'
      + '<span class="layout-hidden-count" data-layout-hidden-count hidden></span>';

    const drawer = document.createElement('section');
    drawer.id = 'layout-drawer';
    drawer.className = 'layout-drawer';
    drawer.hidden = true;
    drawer.setAttribute('aria-hidden', 'true');
    drawer.setAttribute('aria-labelledby', 'layout-preset-title');
    const presetButtons = LayoutPresets.PRESETS.map(preset => `
      <button type="button" class="layout-preset-choice"
              data-tip="Preview which panels this arrangement will show or hide." data-layout-preset="${preset.id}" aria-pressed="false">
        ${preset.label}
      </button>`).join('');
    /* Two ways to make CartoVox simpler live here, named apart (see
       surface-depth.js): Panel arrangement is the presets; the list under it
       hides one panel at a time. Tools shown is the Settings field above
       this panel; Build output is Create's to ask. */
    drawer.innerHTML = `
      <section id="layout-preset-picker" class="layout-preset-picker"
               aria-labelledby="layout-preset-title">
        <div class="layout-preset-head">
          <div><span class="eyebrow" data-i18n="Panel arrangement">Panel arrangement</span>
            <strong id="layout-preset-title" data-i18n="Which panels stay prominent">Which panels stay prominent</strong></div>
          <small id="layout-preset-current" data-i18n="Current: Custom">Current: Custom</small>
        </div>
        <div class="layout-preset-options" role="group" aria-label="Layout presets" data-i18n-attrs="aria-label">
          ${presetButtons}
        </div>
        <p id="layout-preset-description" class="layout-preset-description"></p>
        <button type="button" class="text-btn layout-baseline-preview"
                data-layout-baseline-preview hidden></button>
        <div id="layout-preset-preview" class="layout-preset-preview" hidden>
          <p data-layout-preview-summary></p>
          <ul data-layout-preview-list></ul>
          <div class="layout-preset-actions">
            <button type="button" class="btn btn-ghost btn-sm"
                    data-layout-preset-cancel data-i18n="Keep current">Keep current</button>
            <button type="button" class="btn btn-primary btn-sm"
                    data-layout-preset-apply data-i18n="Apply preset">Apply preset</button>
          </div>
        </div>
      </section>
      <div class="layout-drawer-intro">
        <p id="layout-summary" data-i18n="Every panel is visible">Every panel is visible</p>
        <button type="button" class="btn btn-ghost btn-sm" data-tip="Bring hidden panels back into the workspace." data-layout-reset data-i18n="Show all panels">Show all panels</button>
        <button type="button" class="btn btn-ghost btn-sm"
                data-tip="Reopen the panels that are expanded in the default layout." data-settings-layout="expand-panels" data-i18n="Expand default panels">Expand default panels</button>
        <button type="button" class="btn btn-ghost btn-sm" data-layout-reset-panels
                data-tip="Put every world map panel back in its home dock and clear its saved size, padding and options."
                data-i18n-attrs="data-tip" data-i18n="Reset all panels">Reset all panels</button>
      </div>
      <label class="layout-search-field">
        <svg class="icon" aria-hidden="true"><use href="#i-search"></use></svg>
        <input data-tip="Type part of a name to find matching panels and individual controls." id="layout-search" type="search" aria-label="Find a panel or control" placeholder="Find a panel or control" autocomplete="off" data-i18n-attrs="aria-label placeholder">
      </label>
      <label class="layout-detail-toggle" data-tip="Include individual buttons, fields, and Advanced Settings groups." data-i18n-attrs="data-tip">
        <input id="layout-show-controls" type="checkbox">
        <span><strong data-i18n="Expert customisation">Expert customisation</strong></span>
      </label>
      <div id="layout-groups" class="layout-groups"></div>
      <p class="layout-drawer-foot">
        <span id="layout-status" class="layout-status" role="status"
              aria-live="polite" data-panel-status></span>
        <span><kbd>${/Mac/.test(navigator.platform) ? '⌘' : 'Ctrl'} ⇧ L</kbd></span>
      </p>`;
    document.body.append(drawer, recoveryLauncher);
    window.addEventListener('atlas:settings-mounted', () => {
      // The fragment's markup is in place a moment before its controller.
      window.setTimeout(mountLayoutInSettings, 0);
    });
  }

  function setupLayoutCustomizer() {
    buildLayoutCustomizer();
    discoverLayoutZones();
    if (layoutPreferences.migrated) {
      layoutPreferences.migrated = false;
      writeLayoutState();
    }
    applyLayoutState();
    // Its name and count were written before the reader's language loaded.
    window.addEventListener('atlas:interface-language-changed', () => {
      if (document.body.classList.contains('layout-drawer-open')) renderLayoutGroups();
      else updateLayoutLauncher();
    });

    document.querySelectorAll('[data-layout-launcher]').forEach(launcher => {
      launcher.addEventListener('click', () => { openLayoutDrawer(); });
    });
    document.getElementById('layout-drawer')?.addEventListener('click', event => {
      const preset = event.target.closest('[data-layout-preset]');
      if (preset) {
        previewLayoutPreset(preset.dataset.layoutPreset);
        return;
      }
      const baseline = event.target.closest('[data-layout-baseline-preview]');
      if (baseline) {
        previewLayoutPreset(baseline.dataset.layoutBaselinePreview);
        return;
      }
      const applyPreset = event.target.closest('[data-layout-preset-apply]');
      if (applyPreset) {
        const applied = LayoutPresets.preset(applyPreset.dataset.layoutPresetApply);
        applyLayoutPreset(applied.id);
        sayLayout(t('Panel arrangement: {preset} applied.', { preset: t(applied.label) }));
        return;
      }
      if (event.target.closest('[data-layout-preset-cancel]')) {
        layoutPreviewPreset = null;
        renderLayoutPresetPicker();
        return;
      }
      const toggle = event.target.closest('[data-layout-toggle]');
      if (toggle) {
        setLayoutHidden(toggle.dataset.layoutToggle,
          toggle.getAttribute('aria-checked') === 'true');
        return;
      }
      if (event.target.closest('[data-layout-reset]')) {
        markLayoutCustom();
        layoutHidden.clear();
        writeLayoutState();
        applyLayoutState();
        renderLayoutGroups();
        sayLayout(t('Every panel is visible again.'));
      }
      if (event.target.closest('[data-layout-reset-panels]')) {
        window.AtlasMapPanelMove?.controller?.()?.resetAll?.();
        sayLayout(t('All map panels are back in their home places.'));
      }
    });
    document.getElementById('layout-drawer')?.addEventListener('change', event => {
      if (event.target.id === 'layout-show-controls') renderLayoutGroups();
    });
    document.getElementById('layout-search')?.addEventListener('input', event => {
      renderLayoutGroups();
      if (event.target.value.trim()) {
        document.getElementById('layout-groups')?.scrollIntoView({block: 'start'});
      }
    });
    document.addEventListener('keydown', event => {
      if ((event.metaKey || event.ctrlKey) && event.shiftKey && event.key.toLowerCase() === 'l') {
        event.preventDefault();
        if (layoutPanelShown()) closeLayoutDrawer();
        else openLayoutDrawer();
      }
    });
    const main = document.querySelector('.main-content');
    if (main && typeof MutationObserver !== 'undefined') {
      new MutationObserver(records => {
        // Map tiles, overlays and readouts change many times a second and
        // hold nothing discovery registers; each pass reads every control in
        // the app. The open drawer lists what is connected, so it hears all.
        if (!document.body.classList.contains('layout-drawer-open')
            && !records.some(addsLayoutZone)) return;
        window.clearTimeout(layoutDiscoveryTimer);
        layoutDiscoveryTimer = window.setTimeout(() => {
          discoverLayoutZones();
          if (document.body.classList.contains('layout-drawer-open')) renderLayoutGroups();
        }, 80);
      }).observe(main, { childList: true, subtree: true });
    }
  }

  function isFullscreenSurface(surface) {
    return document.fullscreenElement === surface || surface === fallbackSurface;
  }

  /* The drawing-versus-simulation measurement reads in the Render Studio bar,
     which is not on screen while a map surface is fullscreen. That claim is not
     the author's to switch off, so it follows the world map in — docked
     bottom-left, the one edge no inspector or lab claims — and returns to the
     bar on exit. Other fullscreen surfaces have their own drawing contracts;
     showing the world-map measurement on an atlas plate would be misleading. */
  let resolutionBadgeHome = null;
  function syncResolutionBadgeHome() {
    const badge = document.getElementById('map-resolution-badge');
    if (!badge || badge.closest('.map-dock, .map-dock-resolution')) return;
    const active = document.fullscreenElement || fallbackSurface;
    const surface = active?.id === 'map-viewport' ? active : null;
    if (surface) {
      if (badge.parentElement === surface) return;
      if (!resolutionBadgeHome) resolutionBadgeHome = badge.parentElement;
      badge.classList.add('map-resolution-badge-floating');
      surface.appendChild(badge);
    } else if (resolutionBadgeHome && badge.parentElement !== resolutionBadgeHome) {
      badge.classList.remove('map-resolution-badge-floating');
      resolutionBadgeHome.appendChild(badge);
    }
  }

  function updateFullscreenButtons() {
    syncResolutionBadgeHome();
    document.querySelectorAll('[data-map-surface]').forEach(surface => {
      // Most maps keep the control in a corner as a direct child. The World
      // map docks it in the HUD so it cannot hide behind the floating header.
      // Both placements are part of the same control contract; limiting this
      // lookup to direct children left the docked button announcing the exact
      // opposite state after it had successfully entered fullscreen.
      const button = surface.querySelector(
        ':scope > .map-fullscreen-toggle, '
        + ':scope > .map-view-controls .map-fullscreen-toggle, '
        + ':scope > .map-hud .map-fullscreen-toggle');
      if (!button) return;
      const expanded = isFullscreenSurface(surface);
      button.setAttribute('aria-pressed', String(expanded));
      const mapLabel = surface.dataset.mapLabel ? t(surface.dataset.mapLabel) : t('map');
      button.setAttribute('aria-label', expanded ? t('Exit fullscreen: {map}', { map: mapLabel })
        : t('View fullscreen: {map}', { map: mapLabel }));
      button.title = expanded ? t('Leave fullscreen and return to the page.')
        : t('Show this map fullscreen; press Escape to return.');
      const text = button.querySelector('span');
      if (text) text.textContent = expanded ? t('Exit fullscreen') : t('Fullscreen');
      button.querySelector('use')?.setAttribute('href', expanded ? '#i-collapse' : '#i-expand');
    });
  }

  async function toggleSurfaceFullscreen(surface) {
    if (isFullscreenSurface(surface)) {
      fullscreenRequestToken += 1;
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
    const requestToken = ++fullscreenRequestToken;
    // Give every shell an immediate, deterministic result. A working native
    // request upgrades this fallback after its promise and document state
    // agree; a rejection, no-op, or hanging promise simply leaves it in place.
    fallbackSurface?.classList.remove('map-surface-fallback');
    fallbackSurface = surface;
    surface.classList.add('map-surface-fallback');
    document.body.classList.add('has-map-surface-fallback');
    updateFullscreenButtons();
    window.dispatchEvent(new Event('resize'));
    let nativeRequest = null;
    if (document.fullscreenEnabled && surface.requestFullscreen) {
      try {
        // Invoke while the click still owns user activation. The fallback is
        // already visible because some desktop bridges block inside this call
        // instead of returning a normally pending Promise.
        nativeRequest = surface.requestFullscreen({ navigationUI: 'hide' });
      } catch (_error) { /* The immediate fallback remains active. */ }
    }
    if (nativeRequest) {
      Promise.resolve(nativeRequest).then(async () => {
        if (requestToken !== fullscreenRequestToken) {
          if (document.fullscreenElement === surface) {
            try { await document.exitFullscreen(); }
            catch (_error) { /* The user already asked to leave. */ }
          }
          return;
        }
        if (document.fullscreenElement !== surface) return;
        if (fallbackSurface === surface) {
          surface.classList.remove('map-surface-fallback');
          fallbackSurface = null;
          document.body.classList.remove('has-map-surface-fallback');
        }
        updateFullscreenButtons();
        window.dispatchEvent(new Event('resize'));
      }).catch(() => { /* The immediate fallback remains active. */ });
    }
  }

  function enhanceMapSurface(surface) {
    if (surface.dataset.fullscreenEnhanced === 'true') return;
    surface.dataset.fullscreenEnhanced = 'true';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'map-fullscreen-toggle';
    button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-expand"></use></svg>'
      + '<span data-i18n="Fullscreen">Fullscreen</span>';
    button.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      toggleSurfaceFullscreen(surface);
    });
    /* Into the row of map actions when the surface has one.

       The button was a direct child pinned to the surface's top-left, which
       was empty while the map sat in a letterboxed panel. The World
       workspace floats a head across that corner, so the button rendered
       underneath it and was, to an author, simply missing. Fullscreen
       belongs with Measure, Lore and the labs; a surface with no such row
       keeps the corner it always had. */
    const actions = surface.querySelector(':scope > .map-hud .map-hud-tools');
    const corner = surface.querySelector(':scope > .map-hud #map-dock-corner');
    const viewControls = surface.querySelector(':scope > .map-view-controls');
    // The World desk has already placed Focus beside zoom. It invokes this
    // original fullscreen controller, so keep the mechanism in the corner
    // without presenting a second button for the same operation.
    if (corner && corner.querySelector('#btn-focus-map')) {
      button.hidden = true;
      corner.appendChild(button);
    } else if (viewControls) {
      viewControls.appendChild(button);
    } else if (actions) {
      button.classList.add('map-fullscreen-toggle-docked', 'hud-action');
      actions.appendChild(button);
    } else {
      surface.appendChild(button);
    }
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
    // Labels written before the reader's language loaded are said again in it.
    window.addEventListener('atlas:interface-language-changed', updateFullscreenButtons);
    updateFullscreenButtons();
  }

  function setupSingleMapInspector() {
    document.addEventListener('click', event => {
      const control = event.target.closest('.map-hud-tools button');
      const targetId = control && MAP_TOOL_PANELS[control.id];
      if (!targetId) return;
      window.setTimeout(() => {
        const target = document.getElementById(targetId);
        if (!target || target.classList.contains('hidden')) return;
        const claim = new CustomEvent('atlas:claim-world-panel', {
          cancelable: true,
          detail: { panelId: targetId },
        });
        if (!document.dispatchEvent(claim)) {
          return;
        }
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

  document.addEventListener('DOMContentLoaded', () => {
    // The bootstrap already painted the correct appearance. This takes
    // ownership of it: same attributes, plus the system listeners and the
    // change event that later phases build the settings UI on.
    window.atlasAppSettings = window.AtlasAppSettings?.install(window) || null;
    window.atlasAppSettingsSurface = window.AtlasAppSettings
      ?.mountSurface(window, window.atlasAppSettings) || null;
    setupNavigation();
    setupRailLabels();
    setupCollapsiblePanels();
    setupLayoutCustomizer();
    setupFullscreenMaps();
    setupSingleMapInspector();
    // The journey's From and To lists hold every settlement in the world;
    // select-picker.js gives them, like every long select, a searchable
    // picker that stays inside the window.

    /* The narrowest surface App settings needs, and nothing more. `layoutHidden`
       and `layoutZones` stay private: a second module holding a reference to
       those sets is how two features end up disagreeing about what is hidden.
       These are verbs, and each one leaves this file the single writer. */
    window.atlasLayout = Object.freeze({
      enhanceMarkup(host) {
        host.querySelectorAll('[data-collapsible]').forEach(enhanceCollapsiblePanel);
        const surfaces = host.querySelectorAll('[data-map-surface]');
        surfaces.forEach(enhanceMapSurface);
        if (surfaces.length) updateFullscreenButtons();
      },
      open() { openLayoutDrawer(); },
      hiddenCount() { return layoutHidden.size; },
      showEverything() {
        markLayoutCustom();
        layoutHidden.clear();
        writeLayoutState();
        applyLayoutState();
        if (document.body.classList.contains('layout-drawer-open')) {
          renderLayoutGroups();
        }
      },
      resetCollapsedPanels() {
        writePanelState({});
        document.querySelectorAll('[data-collapsible]').forEach(panel => {
          const button = collapseButtonForPanel(panel);
          const wanted = panel.dataset.collapseDefault === 'true';
          if (button) setPanelCollapsed(panel, button, wanted, { persist: false });
        });
      },
      setCollapsedPanel(panelId, collapsed, options = {}) {
        const panel = document.getElementById(panelId);
        const button = panel && collapseButtonForPanel(panel);
        if (!panel || !button) return false;
        setPanelCollapsed(panel, button, Boolean(collapsed), options);
        return true;
      },
      panelArrangement(workspace) {
        return readPanelArrangement(workspace);
      },
      rememberPanelArrangement(workspace, arrangement) {
        writePanelArrangement(workspace, arrangement);
      },
      applyStartupDestination(choice) {
        // `library` is the current behaviour and the default, so an author who
        // never opens settings sees no change. `resume` falls back to it when
        // the remembered destination no longer exists.
        const wanted = choice === 'resume' ? readLastWorkspace() : choice;
        const target = WORKSPACES[wanted] ? wanted : 'home';
        if (target === 'home') return false;
        const tab = preferredWorkspaceTab(target);
        return tab ? openTab(tab) : false;
      },
      forgetRememberedTabs() {
        Object.keys(workspaceTabs).forEach(key => delete workspaceTabs[key]);
        writeWorkspaceTabState();
      },
    });

    const startup = window.atlasAppSettings?.get().workspace.startup;
    if (startup && startup !== 'library') {
      window.setTimeout(() => window.atlasLayout.applyStartupDestination(startup), 0);
    }
  });
})();
