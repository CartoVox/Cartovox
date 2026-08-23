/**
 * Chronicles of the Realm — Main Web Studio Controller
 */

const SIMULATION_HEALTH_SCHEMA_VERSION = 2;

// Global State
const state = {
  presets: [],
  activePreset: 'balanced',
  activeSeed: 60613,
  activeWorldId: null,
  activeLayer: 'relief',
  activeWorldData: null,
  loreOverrides: null,
  candidateWorlds: [],
  compareSeeds: new Set(),
  activeBrief: null,
  briefStarters: [],
  searchResult: null,
  candidateCuration: {},
  candidateFilter: 'all',
  candidateSort: 'score',
  candidateTasteInfluence: 'balanced',
  savedWorlds: [],
  isScanning: false,
  isGenerating: false,
  activeJobId: null,
  activeGeologicHistory: null,
  activeGeologicSnapshot: 0,
  historyMaskDirty: false,
  terrainImportUpload: null,
  desktopInfo: null,
  desktopWelcomePending: false,
  desktopUpdate: null,
  desktopUpdateDownloaded: false,
  desktopUpdateBusy: false,
  
  // Codex State
  activeCodexView: 'overview',
  codexSearchQuery: '',
  
  // Pan & Zoom Map State
  mapZoom: 1.0,
  mapPan: { x: 0, y: 0 },
  isPanning: false,
  panStart: { x: 0, y: 0 },
  panPointerStart: { x: 0, y: 0 },
  mapWasDragged: false,
};

// The sculptor is intentionally a separate controller.  Share the live state
// object (not a copy) so it always uses the committed world's stable identity.
window.state = state;

// DOM Elements
const elements = {
  tabs: document.querySelectorAll('.tab-btn'),
  tabViews: document.querySelectorAll('.tab-view'),
  headerPresetSelect: document.getElementById('header-preset-select'),
  headerSeedInput: document.getElementById('header-seed-input'),
  btnQuickPreview: document.getElementById('btn-quick-preview'),
  btnGenerateFull: document.getElementById('btn-generate-full'),
  presetPills: document.getElementById('preset-pills'),
  btnRollBatch: document.getElementById('btn-roll-batch'),
  btnRollSimilar: document.getElementById('btn-roll-similar'),
  seedGrid: document.getElementById('seed-grid'),
  seedScanStatus: document.getElementById('seed-scan-status'),
  scanStatusText: document.getElementById('scan-status-text'),
  activeMapImg: document.getElementById('active-map-img'),
  mapContainer: document.getElementById('map-container'),
  mapMouseCoords: document.getElementById('map-mouse-coords'),
  cellInspector: document.getElementById('cell-inspector'),
  cellInspectorTitle: document.getElementById('cell-inspector-title'),
  cellInspectorBody: document.getElementById('cell-inspector-body'),
  btnCloseCellInspector: document.getElementById('btn-close-cell-inspector'),
  activeWorldTitle: document.getElementById('active-world-title'),
  activeWorldBadge: document.getElementById('active-world-badge'),
  worldStatsStrip: document.getElementById('world-stats-strip'),
  layerBtns: document.querySelectorAll('.layer-btn'),
  dossierContent: document.getElementById('dossier-content'),
  codexNavLinks: document.querySelectorAll('.codex-nav-link'),
  codexSearchInput: document.getElementById('codex-search'),
  archiveGrid: document.getElementById('archive-grid'),
  archiveCount: document.getElementById('archive-count'),
  compareCount: document.getElementById('compare-count'),
  btnExportMarkdown: document.getElementById('btn-export-markdown'),
  btnExportObsidianZip: document.getElementById('btn-export-obsidian-zip'),
  generationModal: document.getElementById('generation-modal'),
  manualModal: document.getElementById('manual-modal'),
  desktopSupport: document.getElementById('desktop-support'),
  desktopBuildSummary: document.getElementById('desktop-build-summary'),
  desktopWorldCount: document.getElementById('desktop-world-count'),
  desktopWorldsPath: document.getElementById('desktop-worlds-path'),
  desktopSupportStatus: document.getElementById('desktop-support-status'),
  btnDesktopDiagnostics: document.getElementById('btn-desktop-diagnostics'),
  desktopUpdateNotice: document.getElementById('desktop-update-notice'),
  desktopUpdateNoticeTitle: document.getElementById('desktop-update-notice-title'),
  desktopUpdateNoticeText: document.getElementById('desktop-update-notice-text'),
  desktopUpdateSummary: document.getElementById('desktop-update-summary'),
  btnDesktopCheckUpdate: document.getElementById('btn-desktop-check-update'),
  btnCloseModal: document.getElementById('btn-close-modal'),
  generationProgressBar: document.getElementById('generation-progress-bar'),
  generationStepText: document.getElementById('generation-step-text'),
  generationLogTerminal: document.getElementById('generation-log-terminal'),
  generationSubtitle: document.getElementById('generation-subtitle'),
  generationClock: document.getElementById('generation-clock'),
  btnViewGeneratedWorld: document.getElementById('btn-view-generated-world'),
  btnCancelGeneration: document.getElementById('btn-cancel-generation'),
  btnZoomIn: document.getElementById('btn-zoom-in'),
  btnZoomOut: document.getElementById('btn-zoom-out'),
  btnZoomReset: document.getElementById('btn-zoom-reset'),
  historyMaskCanvas: document.getElementById('history-mask-canvas'),
  historyMaskState: document.getElementById('history-mask-state'),
  btnRunHistory: document.getElementById('btn-run-history'),
  historyRunStatus: document.getElementById('history-run-status'),
  historyResult: document.getElementById('history-result'),
  historyEmpty: document.getElementById('history-empty'),
  historyFrame: document.getElementById('history-frame'),
  historyTimeline: document.getElementById('history-timeline'),
  btnSelectEra: document.getElementById('btn-select-era'),
  btnPromoteEra: document.getElementById('btn-promote-era'),
};

// ==========================================================================
// Initialization
// ==========================================================================
document.addEventListener('DOMContentLoaded', async () => {
  restoreCandidateWorkspace();
  setupTabs();
  setupManual();
  setupDesktopIntegration();
  setupPanZoom();
  setupLayerSwitcher();
  setupCodexBrowser();
  setupActions();
  setupLoreEditor();
  setupAtlasViewer();
  setupBriefComposer();
  setupGeologicHistory();
  
  await loadPresets();
  await loadBriefStarters();
  await loadArchive();
  await loadSettingsSchema();
  await restoreLatestGeologicHistory();

  // Don't burn a dozen tectonics scans on every page load.
  if (elements.seedGrid && state.candidateWorlds.length) {
    renderSeedGrid(state.candidateWorlds);
    renderCompareGrid();
  } else if (elements.seedGrid) {
    elements.seedGrid.innerHTML = `
      <div class="empty-state">
        <p>Roll a batch of candidate worlds, or type a seed in the composer and
           hit Preview.</p>
      </div>`;
  }

  const priorWorldId = localStorage.getItem('fantasymap.activeWorldId');
  if (priorWorldId && state.savedWorlds.some(world => world.id === priorWorldId)) {
    await loadWorldIntoStudio(priorWorldId, { restoreTab: false });
  }
});

// ==========================================================================
// Navigation & Tabs
// ==========================================================================
function setupTabs() {
  elements.tabs.forEach(btn => {
    btn.addEventListener('click', () => {
      const tabId = btn.dataset.tab;
      elements.tabs.forEach(b => b.classList.remove('active'));
      elements.tabViews.forEach(v => v.classList.remove('active'));
      
      btn.classList.add('active');
      const targetView = document.getElementById(`tab-${tabId}`);
      if (targetView) targetView.classList.add('active');
      
      if (tabId === 'studio' && window.planetGlobe) {
        setTimeout(() => window.planetGlobe.onResize(), 60);
      }
      if (tabId === 'atlas') {
        loadAtlasPlates();
        setTimeout(fitAtlasPlate, 80);
      }
      if (tabId === 'dossier') {
        renderActiveCodexView();
      }
      if (tabId === 'compare') renderCompareGrid();
      if (tabId === 'settings') {
        loadSettingsSchema();
      }
    });
  });

  document.querySelectorAll('[data-return-create]').forEach(control => {
    control.addEventListener('click', event => {
      event.preventDefault();
      switchTab('explorer');
    });
  });
}

function switchTab(tabId) {
  const btn = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
  if (btn) {
    btn.click();
    return;
  }
  // Advanced Settings is intentionally not a primary lifecycle tab, but it is
  // still a full workspace for expert authors.
  elements.tabs.forEach(b => b.classList.remove('active'));
  elements.tabViews.forEach(v => v.classList.remove('active'));
  const target = document.getElementById(`tab-${tabId}`);
  if (target) target.classList.add('active');
  if (tabId === 'settings') {
    // Settings is a child workspace of Create, so retain that lifecycle cue in
    // the primary navigation (especially important in the mobile bottom bar).
    document.querySelector('.tab-btn[data-tab="explorer"]')?.classList.add('active');
    loadSettingsSchema();
  }
}

let manualReturnFocus = null;
const DESKTOP_WELCOME_KEY = 'atlasStudio.desktopWelcomeVersion';
const DESKTOP_UPDATE_DISMISS_KEY = 'atlasStudio.dismissedUpdateVersion';

function setManualOpen(open) {
  const modal = elements.manualModal;
  if (!modal) return;
  if (open) {
    manualReturnFocus = document.activeElement;
    modal.classList.remove('hidden');
    modal.setAttribute('aria-hidden', 'false');
    modal.querySelector('[data-close-manual]')?.focus();
  } else {
    modal.classList.add('hidden');
    modal.setAttribute('aria-hidden', 'true');
    if (state.desktopWelcomePending && state.desktopInfo?.version) {
      localStorage.setItem(DESKTOP_WELCOME_KEY, state.desktopInfo.version);
      state.desktopWelcomePending = false;
    }
    if (manualReturnFocus instanceof HTMLElement) manualReturnFocus.focus();
    manualReturnFocus = null;
  }
}

function setupManual() {
  const modal = elements.manualModal;
  if (!modal) return;
  document.addEventListener('click', event => {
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
  modal.addEventListener('click', event => {
    if (event.target === modal) setManualOpen(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !modal.classList.contains('hidden')) {
      setManualOpen(false);
    }
  });
}

let desktopInitPromise = null;

function desktopBridge() {
  return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

function setDesktopSupportStatus(message, isError = false) {
  if (!elements.desktopSupportStatus) return;
  elements.desktopSupportStatus.textContent = message || '';
  elements.desktopSupportStatus.classList.toggle('is-error', !!isError);
}

async function callDesktop(method, ...args) {
  const api = desktopBridge();
  if (!api || typeof api[method] !== 'function') {
    return { ok: false, error: 'This action is available in the installed desktop app.' };
  }
  try {
    return await api[method](...args);
  } catch (error) {
    console.error(`Desktop action ${method} failed:`, error);
    return { ok: false, error: `Desktop action failed: ${error}` };
  }
}

function renderDesktopInfo(info) {
  state.desktopInfo = info;
  elements.desktopSupport?.classList.remove('hidden');
  const mode = info.packaged ? 'installed build' : 'source launcher';
  if (elements.desktopBuildSummary) {
    elements.desktopBuildSummary.textContent =
      `${info.name || 'Atlas Studio'} ${info.version || ''} · ${info.platform || 'desktop'} ${info.architecture || ''} · ${mode}`;
  }
  if (elements.desktopWorldCount) {
    const count = Number(info.world_count || 0);
    elements.desktopWorldCount.textContent = `${count} ${count === 1 ? 'world' : 'worlds'}`;
  }
  if (elements.desktopWorldsPath) {
    elements.desktopWorldsPath.textContent = info.worlds_path || 'Local Atlas data';
    elements.desktopWorldsPath.title = info.worlds_path || '';
  }
}

function setDesktopUpdateSummary(message, isError = false) {
  if (!elements.desktopUpdateSummary) return;
  elements.desktopUpdateSummary.textContent = message || '';
  elements.desktopUpdateSummary.classList.toggle('is-error', !!isError);
}

function setDesktopUpdateBusy(busy) {
  state.desktopUpdateBusy = !!busy;
  if (elements.btnDesktopCheckUpdate) elements.btnDesktopCheckUpdate.disabled = !!busy;
  document.querySelectorAll('[data-update-action], [data-update-release]').forEach(control => {
    control.disabled = !!busy;
  });
}

function syncDesktopUpdateActions() {
  const update = state.desktopUpdate;
  const canDownload = !!update?.download_ready;
  document.querySelectorAll('[data-update-action]').forEach(control => {
    control.classList.toggle('hidden', !canDownload);
    control.textContent = state.desktopUpdateDownloaded ? 'Open installer' : 'Download & verify';
    control.disabled = state.desktopUpdateBusy;
  });
  document.querySelectorAll('[data-update-release]').forEach(control => {
    control.classList.toggle('hidden', !update?.update_available);
    control.disabled = state.desktopUpdateBusy;
  });
}

function renderDesktopUpdate(result, { automatic = false } = {}) {
  if (!result?.ok) {
    setDesktopUpdateSummary(
      automatic ? 'Update check unavailable. Use Check now to try again.'
        : (result?.error || 'Could not check for updates.'),
      !automatic,
    );
    return;
  }
  state.desktopUpdate = result;
  state.desktopUpdateDownloaded = false;
  if (!result.supported) {
    setDesktopUpdateSummary(result.message || 'Installer updates are unavailable on this platform.');
    elements.desktopUpdateNotice?.classList.add('hidden');
    syncDesktopUpdateActions();
    return;
  }
  if (!result.update_available) {
    setDesktopUpdateSummary(`You are up to date — Atlas Studio ${result.current_version}.`);
    elements.desktopUpdateNotice?.classList.add('hidden');
    syncDesktopUpdateActions();
    return;
  }

  const version = result.latest_version || 'new version';
  const staleNote = result.stale ? ' The result is cached because GitHub could not be refreshed.' : '';
  const readyText = result.download_ready
    ? `Atlas Studio ${version} is available. Its installer will be SHA-256 verified before Atlas allows it to open.`
    : `Atlas Studio ${version} is available, but this release has no verified installer for your platform.`;
  setDesktopUpdateSummary(readyText + staleNote);
  if (elements.desktopUpdateNoticeTitle) {
    elements.desktopUpdateNoticeTitle.textContent = `Atlas Studio ${version} is available`;
  }
  if (elements.desktopUpdateNoticeText) {
    elements.desktopUpdateNoticeText.textContent = result.download_ready
      ? 'Download it here without exposing your worlds or leaving the app.'
      : 'The release page has more information.';
  }
  const dismissed = localStorage.getItem(DESKTOP_UPDATE_DISMISS_KEY) === version;
  elements.desktopUpdateNotice?.classList.toggle('hidden', dismissed);
  syncDesktopUpdateActions();
}

async function checkDesktopUpdate(force = false, automatic = false) {
  setDesktopUpdateBusy(true);
  if (force) setDesktopUpdateSummary('Checking published GitHub Releases…');
  const result = await callDesktop('check_for_updates', !!force);
  renderDesktopUpdate(result, { automatic });
  setDesktopUpdateBusy(false);
  syncDesktopUpdateActions();
  return result;
}

async function runDesktopUpdateAction() {
  setDesktopUpdateBusy(true);
  if (state.desktopUpdateDownloaded) {
    setDesktopUpdateSummary('Re-verifying the installer before opening it…');
    const result = await callDesktop('open_downloaded_update');
    setDesktopUpdateSummary(
      result?.ok ? result.message : (result?.error || 'Could not open the installer.'),
      !result?.ok,
    );
    if (result?.ok && elements.desktopUpdateNoticeText) {
      elements.desktopUpdateNoticeText.textContent = result.message;
    }
  } else {
    setDesktopUpdateSummary('Downloading the installer from GitHub…');
    if (elements.desktopUpdateNoticeText) {
      elements.desktopUpdateNoticeText.textContent = 'Downloading and calculating SHA-256…';
    }
    const result = await callDesktop('download_update');
    state.desktopUpdateDownloaded = !!(result?.ok && result?.verified);
    setDesktopUpdateSummary(
      result?.ok
        ? `${result.message} Choose Open installer when you are ready to update.`
        : (result?.error || 'The installer could not be downloaded or verified.'),
      !result?.ok,
    );
    if (elements.desktopUpdateNoticeTitle && result?.ok) {
      elements.desktopUpdateNoticeTitle.textContent =
        `Atlas Studio ${result.version} is verified and ready`;
    }
    if (elements.desktopUpdateNoticeText) {
      elements.desktopUpdateNoticeText.textContent = result?.ok
        ? 'Save any active work before opening the installer.'
        : 'Nothing was installed. Try again, or view the release on GitHub.';
    }
  }
  setDesktopUpdateBusy(false);
  syncDesktopUpdateActions();
}

async function initializeDesktopIntegration() {
  if (desktopInitPromise) return desktopInitPromise;
  desktopInitPromise = (async () => {
    const info = await callDesktop('get_app_info');
    if (!info?.ok) {
      desktopInitPromise = null;
      return;
    }
    renderDesktopInfo(info);
    if (localStorage.getItem(DESKTOP_WELCOME_KEY) !== info.version) {
      state.desktopWelcomePending = true;
      setManualOpen(true);
    }
    // This uses a 24-hour native cache, so normal launches do not repeatedly
    // contact GitHub. Failure stays quiet until the tester opens support.
    checkDesktopUpdate(false, true);
  })();
  return desktopInitPromise;
}

function setupDesktopIntegration() {
  window.addEventListener('pywebviewready', initializeDesktopIntegration, { once: true });
  if (desktopBridge()) initializeDesktopIntegration();

  document.querySelectorAll('[data-desktop-open]').forEach(control => {
    control.addEventListener('click', async () => {
      setDesktopSupportStatus('Opening folder…');
      const result = await callDesktop('open_folder', control.dataset.desktopOpen);
      setDesktopSupportStatus(
        result?.ok ? 'Folder opened.' : (result?.error || 'Could not open folder.'),
        !result?.ok,
      );
    });
  });

  elements.btnDesktopDiagnostics?.addEventListener('click', async () => {
    const button = elements.btnDesktopDiagnostics;
    button.disabled = true;
    setDesktopSupportStatus('Creating a privacy-conscious diagnostics archive…');
    const result = await callDesktop('create_diagnostics_bundle');
    setDesktopSupportStatus(
      result?.ok ? result.message : (result?.error || 'Could not create diagnostics.'),
      !result?.ok,
    );
    button.disabled = false;
  });

  elements.btnDesktopCheckUpdate?.addEventListener('click', () => {
    checkDesktopUpdate(true, false);
  });
  document.querySelectorAll('[data-update-action]').forEach(control => {
    control.addEventListener('click', runDesktopUpdateAction);
  });
  document.querySelectorAll('[data-update-release]').forEach(control => {
    control.addEventListener('click', async () => {
      const result = await callDesktop('open_update_release_page');
      if (!result?.ok) {
        setDesktopUpdateSummary(result?.error || 'Could not open the release page.', true);
      }
    });
  });
  document.querySelectorAll('[data-update-dismiss]').forEach(control => {
    control.addEventListener('click', () => {
      const version = state.desktopUpdate?.latest_version;
      if (version) localStorage.setItem(DESKTOP_UPDATE_DISMISS_KEY, version);
      elements.desktopUpdateNotice?.classList.add('hidden');
    });
  });
}

function escapeHtml(value) {
  return String(value == null ? '' : value)
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&#039;');
}

function syncPresetUI(preset) {
  state.activePreset = preset || 'balanced';
  if (elements.headerPresetSelect) elements.headerPresetSelect.value = state.activePreset;
  document.querySelectorAll('.pill-btn').forEach(pill => {
    pill.classList.toggle('active', pill.dataset.preset === state.activePreset);
  });
}

// ==========================================================================
// Presets
// ==========================================================================
async function loadPresets() {
  try {
    const res = await fetch('/api/presets');
    const data = await res.json();
    state.presets = data.presets || [];
    
    // Populate header dropdown
    elements.headerPresetSelect.innerHTML = state.presets.map(p => 
      `<option value="${p.id}">${p.name}</option>`
    ).join('');
    
    // Populate Explorer pills
    elements.presetPills.innerHTML = state.presets.map(p => 
      `<button class="pill-btn ${p.id === state.activePreset ? 'active' : ''}" data-preset="${p.id}">${p.name}</button>`
    ).join('');
    
    // Bind pill events
    document.querySelectorAll('.pill-btn').forEach(pill => {
      pill.addEventListener('click', () => {
        syncPresetUI(pill.dataset.preset);
        applyStarterBrief(state.activePreset, false);
        loadSettingsSchema({ reset: true });
      });
    });
    
    elements.headerPresetSelect.addEventListener('change', (e) => {
      syncPresetUI(e.target.value);
      applyStarterBrief(state.activePreset, false);
      loadSettingsSchema({ reset: true });
    });
  } catch (err) {
    console.error('Failed to load presets:', err);
  }
}

// ==========================================================================
// World Brief
// ==========================================================================
async function loadBriefStarters() {
  try {
    const res = await fetch('/api/briefs');
    const data = await res.json();
    state.briefStarters = data.briefs || [];
    const saved = localStorage.getItem('fantasymap.worldBrief');
    if (saved) {
      try { state.activeBrief = JSON.parse(saved); } catch (_) { /* use starter */ }
    }
    if (!state.activeBrief) applyStarterBrief(state.activePreset, true);
    else fillBriefForm(state.activeBrief);
  } catch (err) {
    console.error('Could not load world brief starters:', err);
  }
}

function applyStarterBrief(archetype, overwriteCreativeFields = true) {
  const starter = state.briefStarters.find(item => item.id === archetype);
  if (!starter) {
    state.activeBrief = state.activeBrief || { topology: { archetype } };
    state.activeBrief.topology = Object.assign({}, state.activeBrief.topology, { archetype });
    return;
  }
  if (overwriteCreativeFields || !state.activeBrief) {
    state.activeBrief = JSON.parse(JSON.stringify(starter.brief));
  } else {
    const next = JSON.parse(JSON.stringify(starter.brief));
    // Switching silhouette should not erase the author's thesis and creative
    // choices. Only the topology starter is replaced.
    next.thesis = state.activeBrief.thesis || '';
    next.story_frame = state.activeBrief.story_frame || next.story_frame;
    ['geology', 'climate', 'hydrology', 'civilisation', 'magic', 'naming'].forEach(key => {
      next[key] = Object.assign(next[key] || {}, state.activeBrief[key] || {});
    });
    next.must_have = state.activeBrief.must_have || [];
    next.avoid = state.activeBrief.avoid || [];
    next.author_notes = state.activeBrief.author_notes || '';
    state.activeBrief = next;
  }
  fillBriefForm(state.activeBrief);
  saveBrief();
}

function fillBriefForm(brief) {
  const set = (id, value) => { const node = document.getElementById(id); if (node && value != null) node.value = value; };
  set('brief-thesis', brief.thesis || '');
  set('brief-story-frame', brief.story_frame || 'epic');
  set('brief-geology-age', brief.geology?.age || 'mature');
  set('brief-coasts', brief.geology?.coasts || 'varied');
  const land = brief.topology?.land_fraction || [.26, .36];
  const landMid = (Number(land[0]) + Number(land[1])) / 2;
  set('brief-land', landMid < .28 ? 'low' : (landMid > .33 ? 'high' : 'balanced'));
  set('brief-mountains', brief.geology?.mountains || 'prominent');
  set('brief-temperature', brief.climate?.temperature || 'temperate');
  set('brief-wetness', brief.climate?.wetness || 'varied');
  set('brief-seasons', brief.climate?.seasonality || 'varied');
  set('brief-rivers', brief.hydrology?.great_rivers || 'several');
  set('brief-density', brief.civilisation?.density || 'balanced');
  set('brief-maritime', brief.civilisation?.maritime || 'mixed');
  set('brief-magic', brief.magic?.prevalence || 'rare');
  set('brief-magic-source', brief.magic?.source || 'geological');
  set('brief-magic-cost', brief.magic?.cost || 'high');
  set('brief-name-length', String(brief.naming?.max_syllables || 4));
  set('brief-apostrophes', brief.naming?.apostrophes || 'rare');
  set('brief-must-have', (brief.must_have || []).map(v => typeof v === 'string' ? v : v.rule).join(', '));
  set('brief-avoid', (brief.avoid || []).map(v => typeof v === 'string' ? v : v.rule).join(', '));
}

function collectBrief() {
  const val = id => document.getElementById(id)?.value || '';
  const list = id => val(id).split(',').map(item => item.trim()).filter(Boolean);
  const base = state.activeBrief || {};
  const landRanges = { low: [.18, .27], balanced: [.26, .36], high: [.34, .45] };
  state.activeBrief = Object.assign({}, base, {
    schema_version: 1,
    thesis: val('brief-thesis'),
    story_frame: val('brief-story-frame') || 'epic',
    topology: Object.assign({}, base.topology || {}, {
      archetype: state.activePreset,
      land_fraction: landRanges[val('brief-land')] || [.26, .36]
    }),
    geology: Object.assign({}, base.geology || {}, {
      age: val('brief-geology-age'), coasts: val('brief-coasts'),
      mountains: val('brief-mountains')
    }),
    climate: Object.assign({}, base.climate || {}, {
      temperature: val('brief-temperature'), wetness: val('brief-wetness'),
      seasonality: val('brief-seasons')
    }),
    hydrology: Object.assign({}, base.hydrology || {}, { great_rivers: val('brief-rivers') }),
    civilisation: Object.assign({}, base.civilisation || {}, {
      density: val('brief-density'), maritime: val('brief-maritime')
    }),
    magic: Object.assign({}, base.magic || {}, {
      prevalence: val('brief-magic'), source: val('brief-magic-source'),
      cost: val('brief-magic-cost')
    }),
    naming: Object.assign({}, base.naming || {}, {
      max_syllables: parseInt(val('brief-name-length') || '4', 10),
      apostrophes: val('brief-apostrophes')
    }),
    must_have: list('brief-must-have').map(rule => ({ rule, priority: 'must' })),
    avoid: list('brief-avoid').map(rule => ({ rule, priority: 'avoid' })),
  });
  saveBrief();
  return state.activeBrief;
}

function saveBrief() {
  if (state.activeBrief) localStorage.setItem('fantasymap.worldBrief', JSON.stringify(state.activeBrief));
}

function setupBriefComposer() {
  const ids = ['brief-thesis', 'brief-story-frame', 'brief-geology-age', 'brief-coasts',
    'brief-land', 'brief-mountains', 'brief-temperature', 'brief-wetness',
    'brief-seasons', 'brief-rivers', 'brief-density', 'brief-maritime', 'brief-magic',
    'brief-magic-source', 'brief-magic-cost', 'brief-name-length', 'brief-apostrophes',
    'brief-must-have', 'brief-avoid'];
  ids.forEach(id => document.getElementById(id)?.addEventListener('change', collectBrief));
  document.getElementById('brief-thesis')?.addEventListener('input', collectBrief);
  document.getElementById('btn-advanced-settings')?.addEventListener('click', () => switchTab('settings'));
  document.getElementById('candidate-filter')?.addEventListener('change', event => {
    state.candidateFilter = event.target.value;
    saveCandidateWorkspace();
    renderSeedGrid(state.candidateWorlds);
  });
  document.getElementById('candidate-sort')?.addEventListener('change', event => {
    state.candidateSort = event.target.value;
    saveCandidateWorkspace();
    renderSeedGrid(state.candidateWorlds);
  });
  document.getElementById('candidate-taste-influence')?.addEventListener('change', event => {
    state.candidateTasteInfluence = event.target.value;
    saveCandidateWorkspace();
    updateTasteSummary();
  });
  document.getElementById('btn-clear-curation')?.addEventListener('click', () => {
    if (!confirm('Clear favourites, rejection reasons, notes, and Compare selections for these candidates?')) return;
    state.candidateCuration = {};
    state.compareSeeds.clear();
    saveCandidateWorkspace();
    renderSeedGrid(state.candidateWorlds);
    renderCompareGrid();
    updateTasteSummary();
  });
}

function saveCandidateWorkspace() {
  const payload = {
    results: state.candidateWorlds,
    searchResult: state.searchResult ? {
      brief: state.searchResult.brief,
      archetype: state.searchResult.archetype,
      search_seed: state.searchResult.search_seed,
      budget: state.searchResult.budget,
      pass_count: state.searchResult.pass_count,
      parent_seed: state.searchResult.parent_seed,
      messages: state.searchResult.messages,
    } : null,
    curation: state.candidateCuration,
    compareSeeds: Array.from(state.compareSeeds),
    filter: state.candidateFilter,
    sort: state.candidateSort,
    tasteInfluence: state.candidateTasteInfluence,
  };
  try {
    localStorage.setItem('fantasymap.candidateWorkspace', JSON.stringify(payload));
  } catch (error) {
    // Embedded thumbnails can exceed a browser's private-storage allowance.
    // Keep decisions and lineage even when the pictures must be regenerated.
    payload.results = (payload.results || []).map(item => Object.assign({}, item, { thumbnail: null }));
    try { localStorage.setItem('fantasymap.candidateWorkspace', JSON.stringify(payload)); } catch (_) {}
  }
}

function restoreCandidateWorkspace() {
  try {
    const saved = JSON.parse(localStorage.getItem('fantasymap.candidateWorkspace') || '{}');
    state.candidateWorlds = Array.isArray(saved.results) ? saved.results : [];
    state.searchResult = saved.searchResult || null;
    state.candidateCuration = saved.curation && typeof saved.curation === 'object' ? saved.curation : {};
    state.compareSeeds = new Set((saved.compareSeeds || []).map(Number));
    state.candidateFilter = saved.filter || 'all';
    state.candidateSort = saved.sort || 'score';
    state.candidateTasteInfluence = saved.tasteInfluence || 'balanced';
    // Older saved workspaces predate structural snapshots. Recover them from
    // the still-saved candidate batch without touching notes or reasons.
    state.candidateWorlds.forEach(candidate => {
      const decision = state.candidateCuration[String(Number(candidate.seed))];
      if (decision && !decision.example && candidate.metrics) {
        decision.example = candidateTasteExample(candidate);
      }
    });
    const filter = document.getElementById('candidate-filter');
    const sort = document.getElementById('candidate-sort');
    if (filter) filter.value = state.candidateFilter;
    if (sort) sort.value = state.candidateSort;
    const taste = document.getElementById('candidate-taste-influence');
    if (taste) taste.value = state.candidateTasteInfluence;
    if (elements.compareCount) elements.compareCount.textContent = state.compareSeeds.size;
    const summary = document.getElementById('candidate-search-summary');
    if (summary && state.searchResult) {
      summary.textContent = `${state.searchResult.pass_count ?? 0} of ${state.searchResult.budget ?? 0} passed hard constraints`;
    }
    updateTasteSummary();
  } catch (_) {
    localStorage.removeItem('fantasymap.candidateWorkspace');
  }
}

function candidateTasteExample(candidate) {
  if (!candidate?.metrics) return null;
  return {
    seed: Number(candidate.seed),
    metrics: candidate.metrics,
  };
}

function buildTasteProfile() {
  const liked = [];
  const rejected = [];
  Object.values(state.candidateCuration || {}).forEach(decision => {
    if (!decision?.example?.metrics) return;
    if (decision.favorite) liked.push(decision.example);
    else if (decision.rejected) rejected.push(decision.example);
  });
  return {
    influence: state.candidateTasteInfluence,
    liked,
    rejected,
  };
}

function updateTasteSummary() {
  const target = document.getElementById('candidate-taste-summary');
  if (!target) return;
  const profile = buildTasteProfile();
  if (profile.influence === 'off') {
    target.innerHTML = '<strong>Taste guidance off.</strong> The World Brief and diversity rules alone will rank the next search.';
    return;
  }
  if (!profile.liked.length && !profile.rejected.length) {
    target.innerHTML = '<strong>Taste guidance is ready.</strong> Favourite or reject candidates to guide the next search. Written notes and rejection reasons stay private in this browser.';
    return;
  }
  target.innerHTML = `<strong>${escapeHtml(profile.influence)} guidance:</strong> ${profile.liked.length} favourite${profile.liked.length === 1 ? '' : 's'} and ${profile.rejected.length} rejection${profile.rejected.length === 1 ? '' : 's'} will influence the next search. Hard brief constraints still decide eligibility; written text stays local.`;
}

// ==========================================================================
// Candidate Search
// ==========================================================================
async function rollBatch(count = 6, baseSeed = null) {
  if (state.isScanning) return;
  state.isScanning = true;
  elements.seedScanStatus.classList.remove('hidden');
  const brief = collectBrief();
  const budget = parseInt(document.getElementById('brief-budget')?.value || '36', 10);
  const searchSeed = parseInt(elements.headerSeedInput.value, 10) || 60613;
  elements.scanStatusText.textContent = baseSeed === null
    ? `Searching ${budget} structures for ${count} strong, distinct matches…`
    : `Searching controlled variations around seed ${baseSeed}…`;

  try {
    const endpoint = baseSeed === null ? '/api/search' : '/api/variations';
    const payload = baseSeed === null
      ? { brief, count, budget, search_seed: searchSeed, width: 240, height: 120,
          overrides: collectSettingsOverrides(), taste_profile: buildTasteProfile() }
      : { brief, count, parent_seed: baseSeed, width: 240, height: 120,
          overrides: collectSettingsOverrides(), taste_profile: buildTasteProfile() };
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) throw new Error(`search returned ${res.status}`);
    const data = await res.json();
    state.searchResult = data;
    state.candidateWorlds = data.results || [];
    // Decisions are keyed by seed and intentionally survive a rerun so an
    // author does not have to reject the same shape twice.
    saveCandidateWorkspace();
    renderSeedGrid(state.candidateWorlds);
    const summary = document.getElementById('candidate-search-summary');
    if (summary) summary.textContent = `${data.pass_count ?? 0} of ${data.budget ?? budget} passed hard constraints`;
    updateTasteSummary();
    const messages = document.getElementById('brief-messages');
    if (messages) messages.innerHTML = (data.messages || []).map(item =>
      `<p class="brief-message ${escapeHtml(item.level)}">${escapeHtml(item.message)}</p>`).join('');
  } catch (err) {
    console.error('Batch scan failed:', err);
    elements.seedGrid.innerHTML = `<div class="empty-state"><p>Candidate search failed: ${escapeHtml(err.message)}</p></div>`;
  } finally {
    state.isScanning = false;
    elements.seedScanStatus.classList.add('hidden');
  }
}

// An em dash, not a zero. A world archived before these were measured has no
// value for them, and printing "0%" makes a missing number look like a
// measured one -- which is the one thing nothing in this project should do.
function num(v, suffix = '') {
  return (v === null || v === undefined || v === '') ? '—' : `${v}${suffix}`;
}

function rounded(v, digits = 1, suffix = '') {
  if (v === null || v === undefined || v === '') return '—';
  return `${Number(v).toFixed(digits).replace(/\.0+$/, '')}${suffix}`;
}

function figure(label, value) {
  return `<div class="figure">
            <span class="figure-label">${label}</span>
            <span class="figure-value">${value}</span>
          </div>`;
}

function renderSeedGrid(worlds) {
  if (!worlds || !worlds.length) {
    elements.seedGrid.innerHTML = `<div class="empty-state"><p>No candidate met this search. Relax one must-have or increase search depth.</p></div>`;
    return;
  }
  let visible = worlds.slice();
  visible = visible.filter(world => {
    const decision = state.candidateCuration[String(world.seed)] || {};
    if (state.candidateFilter === 'favorites') return !!decision.favorite;
    if (state.candidateFilter === 'kept') return !decision.rejected;
    if (state.candidateFilter === 'rejected') return !!decision.rejected;
    return true;
  });
  visible.sort((left, right) => {
    if (state.candidateSort === 'diversity') return Number(right.nearest_selected_distance || 0) - Number(left.nearest_selected_distance || 0);
    if (state.candidateSort === 'land') return Number(right.stats?.land_fraction_pct || 0) - Number(left.stats?.land_fraction_pct || 0);
    if (state.candidateSort === 'seed') return Number(left.seed) - Number(right.seed);
    return Number(right.quality_score || right.contract?.score || 0) - Number(left.quality_score || left.contract?.score || 0);
  });
  if (!visible.length) {
    elements.seedGrid.innerHTML = `<div class="empty-state"><p>No candidates match this shortlist filter.</p></div>`;
    return;
  }
  elements.seedGrid.innerHTML = visible.map(w => {
    const s = w.stats || {};
    const m = w.metrics || {};
    const contract = w.contract || {};
    const checked = state.compareSeeds.has(Number(w.seed));
    const decision = state.candidateCuration[String(w.seed)] || {};
    const taste = w.taste || {};
    const checks = (contract.checks || []).map(c =>
      `<li class="${c.scored === false ? 'unscored' : (c.passed ? 'pass' : 'miss')}"><span>${c.scored === false ? '?' : (c.passed ? '✓' : '!')}</span>${escapeHtml(c.label)} <em>${escapeHtml(c.target)}</em></li>`
    ).join('');
    const stories = (w.story_affordances || []).map(item => `<li>${escapeHtml(item)}</li>`).join('');
    return `
      <article class="world-card candidate-card ${checked ? 'selected-compare' : ''} ${decision.rejected ? 'candidate-rejected' : ''}" data-seed="${w.seed}">
        <div class="card-media" onclick="selectAndInspectWorld(${w.seed})">
          ${w.thumbnail ? `<img src="${w.thumbnail}" alt="Candidate world ${w.seed}">` : `<div class="candidate-image-missing">Preview image expired<br><small>Inspect to rebuild it</small></div>`}
          <span class="contract-badge ${escapeHtml(contract.status || 'near')}">${contract.passed ? 'Brief match' : 'Near match'} · ${num(contract.score, '%')}</span>
          <button class="card-fav ${decision.favorite ? 'starred' : ''}" type="button" aria-label="${decision.favorite ? 'Remove favourite' : 'Favourite candidate'}" title="${decision.favorite ? 'Remove favourite' : 'Favourite candidate'}" onclick="event.stopPropagation(); curateCandidate(${w.seed}, 'favorite')"><svg class="icon"><use href="#i-star"/></svg></button>
        </div>
        <div class="card-body">
          <div class="card-title-row">
            <h3 class="card-title">${s.continent_count || 0} continents · ${num(Math.round((m.largest_land_share || 0) * 100), '%')} dominant</h3>
            <span class="card-sub">#${w.seed}</span>
          </div>
          <ul class="contract-checks">${checks}</ul>
          <ul class="story-affordances">${stories}</ul>
          ${decision.note ? `<p class="candidate-note"><strong>Author note:</strong> ${escapeHtml(decision.note)}</p>` : ''}
          ${decision.rejected ? `<p class="candidate-reason"><strong>Rejected:</strong> ${escapeHtml(decision.reason || 'No reason recorded')}</p>` : ''}
          ${taste.applied ? `<p class="candidate-taste ${Number(taste.affinity) > .12 ? 'is-positive' : Number(taste.affinity) < -.12 ? 'is-negative' : ''}"><strong>Taste signal:</strong> ${escapeHtml(taste.explanation || '')}<span>${Number(taste.bonus) > 0 ? '+' : ''}${num(taste.bonus)} ranking</span></p>` : ''}
          <div class="figures compact-figures">
            ${figure('Land', num(s.land_fraction_pct, '%'))}
            ${figure('Islands', num(m.island_count ?? s.island_count))}
            ${figure('Inner seas', rounded(m.inland_sea_area_mkm2, 2, 'M km²'))}
          </div>
          <div class="card-actions">
            <button class="btn btn-primary candidate-generate" onclick="triggerFullGeneration(${w.seed}, '${escapeHtml(w.preset)}')">Generate this world</button>
            <button class="btn btn-ghost" onclick="selectAndInspectWorld(${w.seed})">Inspect</button>
            <button class="btn btn-ghost compare-toggle" onclick="toggleCompare(${w.seed})">${checked ? 'Remove' : 'Compare'}</button>
            <button class="btn btn-ghost" onclick="curateCandidate(${w.seed}, 'note')">Note</button>
            <button class="btn btn-ghost ${decision.rejected ? 'danger-soft' : ''}" onclick="curateCandidate(${w.seed}, 'reject')">${decision.rejected ? 'Restore' : 'Reject'}</button>
          </div>
        </div>
      </article>
    `;
  }).join('');
}

window.toggleCompare = seed => {
  seed = Number(seed);
  if (state.compareSeeds.has(seed)) state.compareSeeds.delete(seed);
  else if (state.compareSeeds.size < 6) state.compareSeeds.add(seed);
  if (elements.compareCount) elements.compareCount.textContent = state.compareSeeds.size;
  saveCandidateWorkspace();
  renderSeedGrid(state.candidateWorlds);
  renderCompareGrid();
};

window.curateCandidate = (seed, action) => {
  const key = String(Number(seed));
  const decision = Object.assign({}, state.candidateCuration[key] || {});
  const candidate = state.candidateWorlds.find(item => Number(item.seed) === Number(seed));
  if (candidate?.metrics) decision.example = candidateTasteExample(candidate);
  if (action === 'favorite') {
    decision.favorite = !decision.favorite;
    if (decision.favorite) {
      decision.rejected = false;
      decision.reason = '';
    }
  }
  if (action === 'note') {
    const value = prompt('What do you want to remember about this world?', decision.note || '');
    if (value === null) return;
    decision.note = value.trim();
  }
  if (action === 'reject') {
    if (decision.rejected) {
      decision.rejected = false;
      decision.reason = '';
    } else {
      const reason = prompt('Why is this world not right? This helps you avoid circling back to it.', decision.reason || '');
      if (reason === null) return;
      decision.rejected = true;
      decision.favorite = false;
      decision.reason = reason.trim();
      state.compareSeeds.delete(Number(seed));
    }
  }
  state.candidateCuration[key] = decision;
  saveCandidateWorkspace();
  if (elements.compareCount) elements.compareCount.textContent = state.compareSeeds.size;
  renderSeedGrid(state.candidateWorlds);
  renderCompareGrid();
  updateTasteSummary();
};

function renderCompareGrid() {
  const container = document.getElementById('compare-grid');
  if (!container) return;
  const selected = state.candidateWorlds.filter(item => state.compareSeeds.has(Number(item.seed)));
  if (!selected.length) {
    container.innerHTML = `<div class="empty-state"><p>Select two to six candidates from Create. Their maps, contract checks, and story affordances will align here.</p></div>`;
    return;
  }
  container.innerHTML = selected.map(item => {
    const m = item.metrics || {};
    const c = item.contract || {};
    const decision = state.candidateCuration[String(item.seed)] || {};
    return `<article class="compare-column">
      ${item.thumbnail ? `<img src="${item.thumbnail}" alt="Candidate ${item.seed}">` : `<div class="candidate-image-missing">Preview image expired</div>`}
      <div class="compare-column-body">
        <div class="card-title-row"><h2>#${item.seed}</h2><span class="contract-badge ${c.status}">${num(c.score, '%')}</span></div>
        <dl class="compare-facts">
          <dt>Major continents</dt><dd>${num(m.major_continent_count)}</dd>
          <dt>Largest landmass</dt><dd>${num(Math.round((m.largest_land_share || 0) * 100), '%')}</dd>
          <dt>Substantial islands</dt><dd>${num(m.island_count)}</dd>
          <dt>Enclosed seas</dt><dd>${rounded(m.inland_sea_area_mkm2, 2, 'M km²')}</dd>
          <dt>Coast character</dt><dd>${rounded(m.coast_complexity, 1)}</dd>
        </dl>
        <h3>Why it may be worth writing</h3>
        <ul class="story-affordances">${(item.story_affordances || []).map(v => `<li>${escapeHtml(v)}</li>`).join('')}</ul>
        ${decision.note ? `<p class="candidate-note"><strong>Author note:</strong> ${escapeHtml(decision.note)}</p>` : ''}
        <div class="card-actions"><button class="btn btn-ghost" onclick="selectAndInspectWorld(${item.seed})">Inspect</button><button class="btn btn-primary" onclick="triggerFullGeneration(${item.seed}, '${escapeHtml(item.preset)}')">Generate this world</button></div>
      </div>
    </article>`;
  }).join('');
}

window.selectAndInspectWorld = (seed) => {
  state.activeSeed = seed;
  elements.headerSeedInput.value = seed;
  previewSeed(seed, state.activePreset);
  switchTab('studio');
};

// ==========================================================================
// Preview Generation & Studio Inspection
// ==========================================================================
async function previewSeed(seed, preset) {
  try {
    state.activeWorldId = null;
    window.mapEditor?.activateWorld(null);
    elements.activeWorldTitle.textContent = `World #${seed}`;
    elements.activeWorldBadge.textContent = 'Fast Preview Mode';
    elements.activeWorldBadge.style.color = 'var(--text-gold)';
    
    const res = await fetch('/api/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        seed: seed,
        preset: preset,
        width: 720,
        height: 360,
        brief: collectBrief(),
        overrides: collectSettingsOverrides()
      })
    });
    const data = await res.json();
    state.activeWorldData = data;
    
    if (data.thumbnail) {
      elements.activeMapImg.src = data.thumbnail;
      if (window.planetGlobe && window.planetGlobe.updateTexture) {
        window.planetGlobe.updateTexture(data.thumbnail);
      }
    }
    
    renderStatsStrip(data.stats || {});
    renderWorldDashboard({ name: `Candidate #${seed}`, seed, preset,
      summary: null, manifest: null, preview: data });
    renderActiveCodexView();
  } catch (err) {
    console.error('Failed to preview seed:', err);
  }
}

function renderStatsStrip(stats) {
  const chips = [
    { label: 'Continents', val: num(stats.continent_count) },
    { label: 'Largest landmass', val: num(stats.largest_continent_mkm2, 'M km²') },
    { label: 'Total land', val: num(stats.land_fraction_pct, '%') },
    { label: 'Usable belt', val: num(stats.usable_land_pct, '%') },
    { label: 'Polar land', val: num(stats.polar_land_pct, '%') },
    { label: 'North / south', val: num(stats.northern_hemisphere_pct, '% N') },
    { label: 'Tallest peak', val: num(stats.highest_peak_m, ' m') },
    { label: 'Deepest trench', val: num(stats.deepest_trench_m, ' m') },
  ];

  elements.worldStatsStrip.innerHTML = chips.map(c =>
    `<div class="stat-cell">
       <span class="figure-label">${c.label}</span>
       <span class="figure-value">${c.val}</span>
     </div>`
  ).join('');
}

function renderWorldDashboard(world) {
  const panel = document.getElementById('world-dashboard');
  if (!panel) return;
  const manifest = world.manifest || {};
  const summary = world.summary || {};
  const preview = world.preview || {};
  const lore = world.lore || summary.lore || {};
  const registry = summary.name_registry || {};
  const audit = registry.audit || {};
  const projectHealth = manifest.health || {};
  const simulationHealth = world.simulation_health || summary.simulation_health || null;
  const thesis = (world.brief || manifest.brief || state.activeBrief || {}).thesis;
  const facts = preview.story_affordances || [
    `${num((world.stats || {}).continent_count)} major continents shape the known world.`,
    lore.realms?.length ? `${lore.realms.length} named polities occupy the simulated frontiers.` : null,
    audit.total ? `${audit.total} important names are tracked by stable identity.` : null,
  ].filter(Boolean);
  const warnings = [];
  const revisions = (manifest.revisions || []).slice().reverse().slice(0, 5);
  if (world.legacy) warnings.push('Legacy project: no revision manifest yet.');
  if (projectHealth.maps_stale) warnings.push(projectHealth.reason || 'Some derived maps are stale.');
  if (audit.high_conflicts) warnings.push(`${audit.high_conflicts} names need a reader-confusion review.`);
  panel.innerHTML = `
    <span class="eyebrow">${world.active_revision ? `Active ${escapeHtml(world.active_revision)}` : 'Active world'}</span>
    <h2>${escapeHtml(world.name || `World #${world.seed}`)}</h2>
    <p>${escapeHtml(thesis || 'No author thesis yet. Add one in Create to guide future variations.')}</p>
    <ul class="dashboard-facts">${facts.slice(0, 3).map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul>
    ${warnings.length ? `<div class="world-health">${warnings.map(item => `<span>${escapeHtml(item)}</span>`).join('')}</div>` : '<div class="world-health good"><span>Project files current</span></div>'}
    ${renderSimulationHealth(simulationHealth, Boolean(state.activeWorldId))}
    <div class="dashboard-meta">
      <span>Seed ${num(world.seed)}</span>
      <span>${world.revision_count ? `${world.revision_count} revisions` : 'preview only'}</span>
    </div>
    ${state.activeWorldId && !world.legacy ? `<button type="button" class="btn btn-ghost btn-sm dashboard-checkpoint" onclick="createCheckpoint()">Create named checkpoint</button>` : ''}
    ${revisions.length ? `<details class="revision-picker">
      <summary>Revision history</summary>
      <div>${revisions.map(revision => {
        const health = revision.metadata?.simulation_health;
        const delta = Number(health?.score_delta);
        const deltaLabel = Number.isFinite(delta) && delta !== 0
          ? `${delta > 0 ? '+' : ''}${delta}` : '';
        return `<button type="button" onclick="restoreRevision('${escapeHtml(revision.id)}')" ${revision.id === world.active_revision ? 'disabled' : ''}>
          <strong>${escapeHtml(revision.id)}</strong><span>${escapeHtml(revision.label || revision.kind)}</span>
          ${health ? `<span class="revision-health health-${escapeHtml(health.status || 'unknown')}">${num(health.score)}/100${deltaLabel ? ` · ${deltaLabel}` : ''}</span>` : ''}
        </button>`;
      }).join('')}</div>
    </details>` : ''}`;
}

function renderSimulationHealth(report, canLoad) {
  if (!report) {
    return canLoad
      ? `<div class="simulation-health is-loading">
          <span class="health-kicker">Simulation health</span>
          <p>Reading saved numerical fields…</p>
        </div>`
      : '';
  }
  const counts = report.counts || {};
  const checks = Array.isArray(report.checks) ? report.checks : [];
  const findings = checks.filter(check => ['error', 'warning'].includes(check.status));
  const informational = checks.filter(check => ['info', 'not_applicable'].includes(check.status));
  const passed = checks.filter(check => check.status === 'pass');
  const comparison = report.comparison || null;
  const statusLabel = report.status === 'attention' ? 'Needs attention'
    : report.status === 'review' ? 'Review suggested' : 'Healthy';

  const checkButton = (check) => {
    const location = check.location || null;
    const actions = [];
    if (location) {
      actions.push(`<button type="button" class="health-action" onclick="focusHealthFinding(${Number(location.latitude)}, ${Number(location.longitude)}, '${escapeHtml(location.layer || 'relief')}')">View</button>`);
    }
    if (location && check.repair) {
      actions.push(`<button type="button" class="health-action health-action-repair" onclick="prepareHealthRepair('${encodeURIComponent(check.id)}')">Prepare repair</button>`);
    }
    return `<div class="health-check health-${escapeHtml(check.status)}">
      <span class="health-check-icon">${check.status === 'error' ? '!' : check.status === 'warning' ? '△' : check.status === 'pass' ? '✓' : 'i'}</span>
      <span><strong>${escapeHtml(check.title || check.id)}</strong><small>${escapeHtml(check.message || '')}</small></span>
      ${actions.length ? `<span class="health-check-actions">${actions.join('')}</span>` : ''}
    </div>`;
  };

  return `<details class="simulation-health health-${escapeHtml(report.status || 'healthy')}" ${findings.length ? 'open' : ''}>
    <summary>
      <span><span class="health-kicker">Simulation health</span><strong>${escapeHtml(statusLabel)}</strong></span>
      <span class="health-score">${num(report.score)}<small>/100</small></span>
    </summary>
    <p>${escapeHtml(report.summary || '')}</p>
    <div class="health-counts">
      <span>${num(counts.errors || 0)} errors</span>
      <span>${num(counts.warnings || 0)} warnings</span>
      <span>${num(counts.passed || 0)} passed</span>
    </div>
    ${comparison ? `<div class="health-comparison">
      <div class="health-comparison-heading">
        <span>Since previous revision</span>
        <strong class="${Number(comparison.score_delta) > 0 ? 'is-positive' : Number(comparison.score_delta) < 0 ? 'is-negative' : ''}">${Number(comparison.score_delta) > 0 ? '+' : ''}${num(comparison.score_delta || 0)} points</strong>
      </div>
      <div class="health-comparison-counts">
        <span><strong>${num(comparison.resolved?.length || 0)}</strong> resolved</span>
        <span><strong>${num(comparison.persistent?.length || 0)}</strong> persistent</span>
        <span><strong>${num(comparison.introduced?.length || 0)}</strong> new</span>
      </div>
      ${comparison.resolved?.length ? `<small class="health-comparison-detail is-positive">Resolved: ${comparison.resolved.map(item => escapeHtml(item.title || item.id)).join(', ')}</small>` : ''}
      ${comparison.introduced?.length ? `<small class="health-comparison-detail is-negative">New: ${comparison.introduced.map(item => escapeHtml(item.title || item.id)).join(', ')}</small>` : ''}
      ${comparison.attempted_repairs?.length ? `<div class="health-repair-outcomes">${comparison.attempted_repairs.map(item => `<span class="is-${escapeHtml(item.outcome || 'unchanged')}"><strong>${escapeHtml(item.title || item.check_id)}</strong> ${escapeHtml(item.outcome || 'unchanged')}</span>`).join('')}</div>` : ''}
    </div>` : ''}
    ${findings.length ? `<div class="health-checks">${findings.map(checkButton).join('')}</div>`
      : '<p class="health-clear">No blocking or review-level anomalies detected.</p>'}
    ${informational.length ? `<details class="health-more"><summary>Model limits &amp; unavailable checks (${informational.length})</summary><div>${informational.map(checkButton).join('')}</div></details>` : ''}
    ${passed.length ? `<details class="health-more"><summary>Passed checks (${passed.length})</summary><div>${passed.map(checkButton).join('')}</div></details>` : ''}
  </details>`;
}

async function loadSimulationHealth(world) {
  if (!world?.id) return;
  const embedded = world.simulation_health || world.summary?.simulation_health;
  if (Number(embedded?.schema_version || 0) >= SIMULATION_HEALTH_SCHEMA_VERSION) return;
  try {
    const response = await fetch(`/api/worlds/${encodeURIComponent(world.id)}/health`);
    const report = await response.json();
    if (!response.ok) throw new Error(report.error || 'health assessment failed');
    if (state.activeWorldId !== world.id) return;
    world.simulation_health = report;
    state.activeWorldData = world;
    renderWorldDashboard(world);
  } catch (error) {
    console.warn('Simulation health unavailable:', error);
    if (state.activeWorldId === world.id) {
      world.simulation_health = {
        status: 'attention', score: 0,
        summary: `Health assessment unavailable: ${error.message}`,
        counts: { errors: 1, warnings: 0, passed: 0 }, checks: [],
      };
      renderWorldDashboard(world);
    }
  }
}

window.createCheckpoint = async () => {
  if (!state.activeWorldId || state.isGenerating) return;
  const label = prompt('Name this checkpoint:', 'Before the next major lore pass');
  if (!label) return;
  try {
    const response = await fetch(`/api/worlds/${state.activeWorldId}/checkpoint`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'checkpoint failed');
    state.activeWorldData = result.world;
    renderWorldDashboard(result.world);
    await loadArchive();
  } catch (error) {
    alert(`Could not create checkpoint: ${error.message}`);
  }
};

window.restoreRevision = async (revisionId) => {
  if (!state.activeWorldId || state.isGenerating) return;
  if (!confirm(`Restore ${revisionId}?\n\nThe current canon will be checkpointed first, then all dependent maps and lore will be rebuilt.`)) return;
  state.isGenerating = true;
  elements.generationModal.classList.remove('hidden');
  elements.generationProgressBar.style.width = '0%';
  elements.generationProgressBar.classList.add('working');
  elements.generationProgressBar.classList.remove('failed');
  elements.generationStepText.textContent = `Preparing to restore ${revisionId}…`;
  elements.generationSubtitle.textContent = `${state.activeWorldId} · non-destructive revision restore`;
  elements.generationClock.textContent = '0%  ·  elapsed 0s';
  elements.generationLogTerminal.innerHTML = '';
  elements.btnViewGeneratedWorld.classList.add('hidden');
  elements.btnCancelGeneration?.classList.add('hidden');
  try {
    const response = await fetch(`/api/worlds/${state.activeWorldId}/revisions/${revisionId}/restore`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'restore failed');
    pollGenerationLogs(state.activeWorldId, { doneText: `${revisionId} restored and rebuilt.` });
  } catch (error) {
    state.isGenerating = false;
    state.activeJobId = null;
    elements.btnCancelGeneration?.classList.add('hidden');
    elements.generationProgressBar.classList.remove('working');
    elements.generationProgressBar.classList.add('failed');
    elements.generationStepText.textContent = `Could not restore ${revisionId}: ${error.message}`;
  }
};

// ==========================================================================
// Pan & Zoom Map Controls
// ==========================================================================
function setupPanZoom() {
  const container = elements.mapContainer;
  const viewport = document.getElementById('map-viewport') || container;
  const img = elements.activeMapImg;

  // An <img> is draggable by default, so pressing on the map started a native
  // HTML5 drag: the browser lifted a translucent copy of the whole map and
  // swallowed the mousemove events the pan needs. That is the "it picks up a
  // smaller version of the map" behaviour.
  img.draggable = false;
  img.addEventListener('dragstart', (e) => e.preventDefault());

  viewport.addEventListener('mousedown', (e) => {
    if (e.button !== 0) return;
    if (e.target.closest?.('.cell-inspector')) return;
    e.preventDefault();                 // and no text/image selection either
    state.isPanning = true;
    state.mapWasDragged = false;
    state.panPointerStart = { x: e.clientX, y: e.clientY };
    state.panStart = { x: e.clientX - state.mapPan.x, y: e.clientY - state.mapPan.y };
    viewport.classList.add('is-panning');
  });

  window.addEventListener('mouseup', () => {
    state.isPanning = false;
    viewport.classList.remove('is-panning');
  });

  window.addEventListener('mousemove', (e) => {
    if (!state.isPanning) return;
    if (Math.hypot(e.clientX - state.panPointerStart.x,
                   e.clientY - state.panPointerStart.y) > 5) {
      state.mapWasDragged = true;
    }
    state.mapPan.x = e.clientX - state.panStart.x;
    state.mapPan.y = e.clientY - state.panStart.y;
    clampPan();
    updateMapTransform();
  });

  // Zoom about the pointer, not the centre: zooming at the centre slides
  // whatever you were looking at out from under the cursor, which is what
  // makes it feel like it is not tracking.
  viewport.addEventListener('wheel', (e) => {
    e.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const cx = e.clientX - rect.left - rect.width / 2;
    const cy = e.clientY - rect.top - rect.height / 2;
    const before = state.mapZoom;
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    state.mapZoom = Math.max(0.6, Math.min(6.0, before * factor));
    const applied = state.mapZoom / before;
    state.mapPan.x = cx - (cx - state.mapPan.x) * applied;
    state.mapPan.y = cy - (cy - state.mapPan.y) * applied;
    clampPan();
    updateMapTransform();
  }, { passive: false });

  elements.btnZoomIn.addEventListener('click', () => {
    state.mapZoom = Math.min(6.0, state.mapZoom * 1.25);
    updateMapTransform();
  });

  elements.btnZoomOut.addEventListener('click', () => {
    state.mapZoom = Math.max(0.6, state.mapZoom * 0.8);
    updateMapTransform();
  });

  elements.btnZoomReset.addEventListener('click', () => {
    state.mapZoom = 1.0;
    state.mapPan = { x: 0, y: 0 };
    updateMapTransform();
  });

  // Coordinate HUD and saved-cell query. Account for object-fit letterboxing:
  // the image element fills the stage, but the pixels may not.
  const mapPoint = (event) => {
    if (!img.naturalWidth || !img.naturalHeight) return null;
    const rect = img.getBoundingClientRect();
    const aspect = img.naturalWidth / img.naturalHeight;
    let contentWidth = rect.width;
    let contentHeight = contentWidth / aspect;
    if (contentHeight > rect.height) {
      contentHeight = rect.height;
      contentWidth = contentHeight * aspect;
    }
    const left = rect.left + (rect.width - contentWidth) / 2;
    const top = rect.top + (rect.height - contentHeight) / 2;
    const nx = (event.clientX - left) / contentWidth;
    const ny = (event.clientY - top) / contentHeight;
    if (nx < 0 || nx > 1 || ny < 0 || ny > 1) return null;
    return { lon: nx * 360.0 - 180.0, lat: 90.0 - ny * 180.0 };
  };

  img.addEventListener('mousemove', (e) => {
    const point = mapPoint(e);
    if (!point) {
      elements.mapMouseCoords.textContent = 'Move onto the map · click to inspect';
      return;
    }
    const lon = point.lon.toFixed(1);
    const lat = point.lat.toFixed(1);
    const ns = lat >= 0 ? 'N' : 'S';
    const ew = lon >= 0 ? 'E' : 'W';
    elements.mapMouseCoords.textContent = `${Math.abs(lat)}°${ns} ${Math.abs(lon)}°${ew} · click to inspect`;
  });

  img.addEventListener('click', (e) => {
    if (state.mapWasDragged || !state.activeWorldId) return;
    if (window.mapEditor && window.mapEditor.activeTool !== 'view') return;
    const point = mapPoint(e);
    if (point) inspectMapCell(point.lat, point.lon);
  });

  elements.btnCloseCellInspector?.addEventListener('click', () => {
    elements.cellInspector?.classList.add('hidden');
  });
}

function cellValue(value, suffix = '', digits = null) {
  if (value == null || value === '') return '<span class="cell-empty">not recorded</span>';
  const shown = typeof value === 'number' && digits != null ? value.toFixed(digits) : value;
  return `${escapeHtml(shown)}${escapeHtml(suffix)}`;
}

function cellRows(rows) {
  return rows.map(([label, value]) =>
    `<div class="cell-reading"><span>${escapeHtml(label)}</span><strong>${value}</strong></div>`
  ).join('');
}

async function inspectMapCell(lat, lon) {
  if (!state.activeWorldId || !elements.cellInspector) return;
  elements.cellInspector.classList.remove('hidden');
  elements.cellInspectorTitle.textContent = `${Math.abs(lat).toFixed(2)}°${lat >= 0 ? 'N' : 'S'} · ${Math.abs(lon).toFixed(2)}°${lon >= 0 ? 'E' : 'W'}`;
  elements.cellInspectorBody.innerHTML = '<p class="cell-loading">Reading saved simulation fields…</p>';
  try {
    const response = await fetch(
      `/api/worlds/${encodeURIComponent(state.activeWorldId)}/cell?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'cell query failed');
    const s = data.surface || {};
    const c = data.climate || {};
    const h = data.hydrology || {};
    const e = data.ecology || {};
    const civ = data.civilization || {};
    const f = data.fantasy || {};
    elements.cellInspectorTitle.textContent = `${e.biome || 'Unclassified'} · ${s.kind || 'unknown'}`;
    elements.cellInspectorBody.innerHTML = `
      <section><h4>Ground &amp; plate</h4>${cellRows([
        ['Elevation', cellValue(s.elevation_m, ' m', 0)],
        ['Plate', cellValue(s.plate_id == null ? null : `#${s.plate_id + 1}`)],
        ['Boundary', cellValue(s.boundary?.name)],
        ['Crust', s.continental_crust ? 'Continental' : 'Oceanic'],
      ])}</section>
      <section><h4>Climate &amp; ecology</h4>${cellRows([
        ['Biome', cellValue(e.biome)],
        ['Annual temperature', cellValue(c.temperature_annual_c, ' °C', 1)],
        ['Warmest / coldest', c.temperature_warmest_c == null ? cellValue(null) : `${cellValue(c.temperature_warmest_c, ' °C', 1)} / ${cellValue(c.temperature_coldest_c, ' °C', 1)}`],
        ['Annual rain', cellValue(c.precipitation_annual_mm, ' mm', 0)],
        ['Ice cover', cellValue(c.ice_fraction == null ? null : c.ice_fraction * 100, '%', 1)],
        ['Canopy', cellValue(e.canopy_fraction == null ? null : e.canopy_fraction * 100, '%', 0)],
      ])}</section>
      <section><h4>Water</h4>${cellRows([
        ['Drainage area', cellValue(h.drainage_km2, ' km²', 0)],
        ['Feature', cellValue([h.river && 'River', h.lake && 'Lake', h.salt_pan && 'Salt pan'].filter(Boolean).join(', ') || 'None')],
        ['Tidal range', cellValue(h.coastal_tidal_range_m ?? h.tidal_range_m, ' m', 2)],
      ])}</section>
      <section><h4>Story layer</h4>${cellRows([
        ['Realm', cellValue(civ.realm)],
        ['Settlement fit', cellValue(civ.settlement_suitability == null ? null : civ.settlement_suitability * 100, '%', 0)],
        ['Fantasy intensity', cellValue(f.intensity == null ? null : f.intensity * 100, '%', 0)],
      ])}</section>
      <p class="cell-grid-note">Grid cell ${data.coordinates.row + 1}, ${data.coordinates.column + 1} · centre ${Math.abs(data.coordinates.cell_center_latitude).toFixed(2)}°${data.coordinates.cell_center_latitude >= 0 ? 'N' : 'S'}, ${Math.abs(data.coordinates.cell_center_longitude).toFixed(2)}°${data.coordinates.cell_center_longitude >= 0 ? 'E' : 'W'}</p>`;
  } catch (error) {
    elements.cellInspectorBody.innerHTML = `<p class="cell-error">Could not inspect this cell: ${escapeHtml(error.message)}</p>`;
  }
}

// Keep at least this much of the map inside the viewport, so it can never be
// thrown off-screen and lost.
const MAP_KEEP_VISIBLE = 0.35;

function clampPan() {
  const viewport = document.getElementById('map-viewport');
  const img = elements.activeMapImg;
  if (!viewport || !img || !img.naturalWidth) return;
  const vr = viewport.getBoundingClientRect();
  // The rendered size before panning: object-fit: contain inside the viewport,
  // then scaled.
  const fit = Math.min(vr.width / img.naturalWidth, vr.height / img.naturalHeight);
  const w = img.naturalWidth * fit * state.mapZoom;
  const h = img.naturalHeight * fit * state.mapZoom;
  const limX = Math.max(0, (w - vr.width) / 2) + vr.width * MAP_KEEP_VISIBLE;
  const limY = Math.max(0, (h - vr.height) / 2) + vr.height * MAP_KEEP_VISIBLE;
  state.mapPan.x = Math.max(-limX, Math.min(limX, state.mapPan.x));
  state.mapPan.y = Math.max(-limY, Math.min(limY, state.mapPan.y));
}

function updateMapTransform() {
  elements.activeMapImg.style.transform =
    `translate(${state.mapPan.x}px, ${state.mapPan.y}px) scale(${state.mapZoom})`;
}

window.focusHealthFinding = (latitude, longitude, layer = 'relief') => {
  if (!state.activeWorldId) return;
  const validLayers = new Set([
    'relief', 'biomes', 'tectonics', 'temperature', 'precipitation',
    'civilization', 'currents', 'tides', 'atlas',
  ]);
  const targetLayer = validLayers.has(layer) ? layer : 'relief';
  switchTab('studio');
  state.activeLayer = targetLayer;
  elements.layerBtns.forEach(button =>
    button.classList.toggle('active', button.dataset.layer === targetLayer));
  const styleSelect = document.getElementById('map-style-select');
  if (styleSelect) styleSelect.value = targetLayer;
  applyLayer(targetLayer);

  const focus = () => {
    const viewport = document.getElementById('map-viewport');
    const img = elements.activeMapImg;
    if (!viewport || !img.naturalWidth || !img.naturalHeight) return;
    const bounds = viewport.getBoundingClientRect();
    const fit = Math.min(
      bounds.width / img.naturalWidth,
      bounds.height / img.naturalHeight,
    );
    const contentWidth = img.naturalWidth * fit;
    const contentHeight = img.naturalHeight * fit;
    const nx = (Number(longitude) + 180.0) / 360.0;
    const ny = (90.0 - Number(latitude)) / 180.0;
    state.mapZoom = Math.max(state.mapZoom, 2.5);
    state.mapPan.x = -(nx - 0.5) * contentWidth * state.mapZoom;
    state.mapPan.y = -(ny - 0.5) * contentHeight * state.mapZoom;
    clampPan();
    updateMapTransform();
    inspectMapCell(Number(latitude), Number(longitude));
  };
  if (elements.activeMapImg.complete && elements.activeMapImg.naturalWidth) {
    requestAnimationFrame(focus);
  } else {
    elements.activeMapImg.addEventListener('load', focus, { once: true });
  }
};

window.prepareHealthRepair = (encodedCheckId) => {
  const report = state.activeWorldData?.simulation_health
    || state.activeWorldData?.summary?.simulation_health;
  const checkId = decodeURIComponent(encodedCheckId || '');
  const finding = report?.checks?.find(check => check.id === checkId);
  if (!finding?.repair || !finding.location) return;
  window.focusHealthFinding(
    Number(finding.location.latitude), Number(finding.location.longitude),
    finding.location.layer || 'relief');
  const prepared = window.mapEditor?.prepareGuidedRepair(
    finding.repair, finding);
  if (!prepared) {
    alert('This guided repair is unavailable in the current editor.');
  }
};

// ==========================================================================
// Layer & Cartography Style Switcher
// ==========================================================================
function setupLayerSwitcher() {
  elements.layerBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      elements.layerBtns.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.activeLayer = btn.dataset.layer;
      const styleSelect = document.getElementById('map-style-select');
      if (styleSelect) styleSelect.value = state.activeLayer;
      applyLayer(state.activeLayer);
    });
  });

  const styleSelect = document.getElementById('map-style-select');
  if (styleSelect) {
    styleSelect.addEventListener('change', (e) => {
      const val = e.target.value;
      if (val.startsWith('style_')) {
        const styleKey = val.replace('style_', '');
        applyStyle(styleKey);
      } else {
        elements.layerBtns.forEach(b => b.classList.toggle('active', b.dataset.layer === val));
        applyLayer(val);
      }
    });
  }

  // Export Dropdown Toggle
  const btnExportDrop = document.getElementById('btn-export-dropdown');
  const exportMenu = document.getElementById('export-dropdown-menu');
  if (btnExportDrop && exportMenu) {
    btnExportDrop.addEventListener('click', (e) => {
      e.stopPropagation();
      exportMenu.classList.toggle('hidden');
    });

    document.addEventListener('click', () => {
      exportMenu.classList.add('hidden');
    });
  }

  const btnDlMercator = document.getElementById('btn-dl-mercator');
  if (btnDlMercator) {
    btnDlMercator.addEventListener('click', (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      const selected = document.getElementById('map-style-select')?.value
        || state.activeLayer || 'relief';
      const supported = selected === 'relief' || selected === 'biomes'
        || selected.startsWith('style_');
      if (!supported) {
        return alert('Mercator export is available for Relief, Biomes, and cartographic styles.');
      }
      window.open(
        `/api/worlds/${state.activeWorldId}/export/mercator?source=${encodeURIComponent(selected)}`,
        '_blank'
      );
    });
  }

  const btnDlSvg = document.getElementById('btn-dl-svg');
  const btnDlTectonics = document.getElementById('btn-dl-tectonics');
  if (btnDlTectonics) {
    btnDlTectonics.addEventListener('click', async (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      const response = await fetch(
        `/api/worlds/${state.activeWorldId}/file/tectonic_provenance.json`);
      if (!response.ok) {
        return alert('This world predates tectonic provenance. Re-simulate it once to create the report.');
      }
      const href = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = href;
      link.download = `${state.activeWorldId}_tectonic_provenance.json`;
      link.click();
      URL.revokeObjectURL(href);
    });
  }

  const btnDlOrbit = document.getElementById('btn-dl-orbit');
  if (btnDlOrbit) {
    btnDlOrbit.addEventListener('click', async (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      const response = await fetch(
        `/api/worlds/${state.activeWorldId}/file/orbital_forcing.json`);
      if (!response.ok) {
        return alert('This world predates orbital provenance. Re-simulate it once to create the report.');
      }
      const href = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = href;
      link.download = `${state.activeWorldId}_orbital_forcing.json`;
      link.click();
      URL.revokeObjectURL(href);
    });
  }

  const btnDlHealth = document.getElementById('btn-dl-health');
  if (btnDlHealth) {
    btnDlHealth.addEventListener('click', async (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      const response = await fetch(
        `/api/worlds/${state.activeWorldId}/health`);
      if (!response.ok) {
        return alert('A simulation health report is not available for this world.');
      }
      const href = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = href;
      link.download = `${state.activeWorldId}_simulation_health.json`;
      link.click();
      URL.revokeObjectURL(href);
    });
  }

  if (btnDlSvg) {
    btnDlSvg.addEventListener('click', (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      window.open(`/api/worlds/${state.activeWorldId}/export/svg`, '_blank');
    });
  }

  const btnDlGeojson = document.getElementById('btn-dl-geojson');
  if (btnDlGeojson) {
    btnDlGeojson.addEventListener('click', (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      window.open(`/api/worlds/${state.activeWorldId}/export/geojson`, '_blank');
    });
  }

  const btnDlVecZip = document.getElementById('btn-dl-vector-zip');
  if (btnDlVecZip) {
    btnDlVecZip.addEventListener('click', (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      window.open(`/api/worlds/${state.activeWorldId}/export/vector_zip`, '_blank');
    });
  }

  const btnDlScientificZip = document.getElementById('btn-dl-scientific-zip');
  if (btnDlScientificZip) {
    btnDlScientificZip.addEventListener('click', (e) => {
      e.preventDefault();
      if (!state.activeWorldId) return alert('Open or generate a world first!');
      window.open(`/api/worlds/${state.activeWorldId}/export/scientific_zip`, '_blank');
    });
  }
}

function applyStyle(styleKey) {
  if (!state.activeWorldId) return;
  const imgUrl = `/api/worlds/${state.activeWorldId}/styles/${styleKey}`;
  const img = elements.activeMapImg;
  img.onerror = () => {
    img.onerror = null;
    applyLayer('relief');
  };
  img.src = imgUrl;
  if (window.planetGlobe) {
    window.planetGlobe.updateTexture(imgUrl);
  }
}

function applyLayer(layerName) {
  if (!state.activeWorldId) {
    return;
  }
  
  const layerFileMap = {
    relief: '01_relief.png',
    biomes: '02_biomes.png',
    tectonics: '04_tectonics.png',
    temperature: '06_temperature_annual.png',
    precipitation: '07_precipitation_annual.png',
    civilization: '12_civilisation.png',
    currents: '11_ocean_currents.png',
    tides: '16_tidal_range.png',
    atlas: 'plates/00-world.png',
  };

  const file = layerFileMap[layerName] || '01_relief.png';
  const imgUrl = `/api/worlds/${state.activeWorldId}/file/${file}`;
  const img = elements.activeMapImg;
  img.onerror = () => {
    img.onerror = null;
    if (layerName === 'atlas') {
      img.src = `/api/worlds/${state.activeWorldId}/file/16_atlas_world.png`;
    } else if (layerName === 'tides') {
      img.src = `/api/worlds/${state.activeWorldId}/file/01_relief.png`;
    }
  };
  img.src = imgUrl;
  // Globe wants an equirectangular physical map, not a labelled atlas plate.
  const globeUrl = (layerName === 'atlas' || layerName === 'civilization')
    ? `/api/worlds/${state.activeWorldId}/file/01_relief.png`
    : imgUrl;
  if (window.planetGlobe) {
    window.planetGlobe.updateTexture(globeUrl);
  }
}

// ==========================================================================
// Codex & Lore Browser with WikiLinks
// ==========================================================================
function setupCodexBrowser() {
  document.querySelectorAll('.codex-nav-link').forEach(link => {
    link.addEventListener('click', (e) => {
      e.preventDefault();
      document.querySelectorAll('.codex-nav-link').forEach(l => l.classList.remove('active'));
      link.classList.add('active');
      state.activeCodexView = link.dataset.view;
      renderActiveCodexView();
    });
  });

  if (elements.codexSearchInput) {
    elements.codexSearchInput.addEventListener('input', (e) => {
      state.codexSearchQuery = e.target.value.toLowerCase().trim();
      renderActiveCodexView();
    });
  }

  if (elements.btnExportObsidianZip) {
    elements.btnExportObsidianZip.addEventListener('click', () => {
      if (!state.activeWorldId) {
        alert('Please generate or open a full world first to download its Obsidian vault!');
        return;
      }
      window.open(`/api/worlds/${state.activeWorldId}/codex/zip`, '_blank');
    });
  }
}

function parseWikiLinks(markdownText) {
  if (!markdownText) return '';
  return markdownText.replace(/\[\[(.*?)\]\]/g, (match, title) => {
    return `<a href="#" class="wikilink" onclick="openCodexArticle('${title.replace(/'/g, "\\'")}'); return false;">${title}</a>`;
  });
}

function renderActiveCodexView() {
  const lore = (state.activeWorldData && state.activeWorldData.lore) || null;
  const dossier = (state.activeWorldData && state.activeWorldData.dossier_markdown) || null;

  if (!lore && !dossier) {
    elements.dossierContent.innerHTML = `
      <div class="empty-state">
        <p>Generate a full world or select one from the archive to explore its rich World Codex & Lore.</p>
      </div>
    `;
    return;
  }

  let mdContent = '';
  const view = state.activeCodexView;

  if (view === 'raw_dossier' || !lore) {
    mdContent = dossier || '# World Physical Dossier\n\nNo physical dossier available.';
  } else if (view === 'overview') {
    mdContent = generateOverviewMarkdown(lore);
  } else if (view === 'realms') {
    mdContent = generateRealmsMarkdown(lore);
  } else if (view === 'cultures') {
    mdContent = generateCulturesMarkdown(lore);
  } else if (view === 'timeline') {
    mdContent = generateTimelineMarkdown(lore);
  } else if (view === 'religions') {
    mdContent = generateReligionsMarkdown(lore);
  } else if (view === 'trade') {
    mdContent = generateTradeMarkdown(lore);
  } else if (view === 'places_of_power') {
    mdContent = generatePlacesMarkdown(lore);
  } else if (view === 'story_hooks') {
    mdContent = generateHooksMarkdown(lore);
  } else if (view === 'names') {
    mdContent = generateNamingStudio(state.activeWorldData);
  }

  // Filter if search query active
  if (state.codexSearchQuery) {
    const lines = mdContent.split('\n');
    const matched = lines.filter(l => l.toLowerCase().includes(state.codexSearchQuery) || l.startsWith('#'));
    mdContent = `# Search Results for "${state.codexSearchQuery}"\n\n` + matched.join('\n');
  }

  // Parse WikiLinks then Markdown
  const parsedWithWiki = parseWikiLinks(mdContent);
  if (typeof marked !== 'undefined') {
    elements.dossierContent.innerHTML = marked.parse(parsedWithWiki);
  } else {
    elements.dossierContent.innerHTML = `<pre>${parsedWithWiki}</pre>`;
  }
}

window.openCodexArticle = (title) => {
  const lore = state.activeWorldData && state.activeWorldData.lore;
  if (!lore) return;

  // Search in realms
  const realm = lore.realms.find(r => r.name.toLowerCase() === title.toLowerCase() || r.capital.toLowerCase() === title.toLowerCase());
  if (realm) {
    state.activeCodexView = 'realms';
    document.querySelectorAll('.codex-nav-link').forEach(l => l.classList.toggle('active', l.dataset.view === 'realms'));
    renderActiveCodexView();
    return;
  }

  // Search in cultures
  const culture = lore.cultures.find(c => c.name.toLowerCase() === title.toLowerCase() || c.primary_hearth.toLowerCase() === title.toLowerCase());
  if (culture) {
    state.activeCodexView = 'cultures';
    document.querySelectorAll('.codex-nav-link').forEach(l => l.classList.toggle('active', l.dataset.view === 'cultures'));
    renderActiveCodexView();
    return;
  }

  // Search in places of power
  const poi = (lore.places_of_power || []).find(p => p.name.toLowerCase() === title.toLowerCase());
  if (poi) {
    state.activeCodexView = 'places_of_power';
    document.querySelectorAll('.codex-nav-link').forEach(l => l.classList.toggle('active', l.dataset.view === 'places_of_power'));
    renderActiveCodexView();
    return;
  }

  // Default fallback search
  if (elements.codexSearchInput) {
    elements.codexSearchInput.value = title;
    state.codexSearchQuery = title.toLowerCase();
    renderActiveCodexView();
  }
};

// Markdown Generator Helpers for Views
// --------------------------------------------------------------------------
// Codex documents
//
// These emit markdown that `marked` renders. Two rules, both broken by the
// version this replaces: no emoji in headings -- a heading is ranked by its
// type, not by a picture glued to the front of it -- and no backtick code
// spans around prose. Monospace means "this is an identifier"; wrapping
// "Hydraulic Empire" in it just makes the sentence stutter.
//
// Structured facts go through kv(), which lays them out as a real definition
// grid instead of a run-on line separated by pipes.
// --------------------------------------------------------------------------

// A signpost to another section of the codex. These used to be [[wikilinks]]
// pointing at names no article had -- "Trade_and_Economy" -- so clicking one
// ran a search for a literal underscore string and blanked the page.
function viewLink(view, label) {
  return `<a href="#" onclick="openCodexView('${view}'); return false;">${label}</a>`;
}

window.openCodexView = (view) => {
  state.activeCodexView = view;
  document.querySelectorAll('.codex-nav-link')
    .forEach(l => l.classList.toggle('active', l.dataset.view === view));
  renderActiveCodexView();
};

function kv(pairs) {
  const rows = pairs
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `<div class="kv-key">${k}</div><div class="kv-val">${v}</div>`)
    .join('');
  return `<div class="kv">${rows}</div>`;
}

function generateOverviewMarkdown(lore) {
  return `
# ${lore.world_name}

> An interconnected atlas, geopolitical matrix and narrative setting — every
> claim in it traceable to something the simulation measured.

## Sovereign realms
${lore.realms.map(r => kv([
  [`[[${r.name}]]`, `${r.government_type} · capital [[${r.capital}]] · [[${r.culture_name}]]`],
])).join('')}

## Cultures
${lore.cultures.map(c => kv([
  [`[[${c.name}]]`, `${c.archetype} — ${c.environment}`],
])).join('')}

${(lore.author_questions || []).length ? `## Author decision queue
${lore.author_questions.map(question => `- **${question.question}**<br>
  ${question.why_now}`).join('\n')}` : ''}

${(lore.interpretation_alternatives || []).length ? `## Interpretations, not destiny
${lore.interpretation_alternatives.map(item => `- **${item.subject}:** suggested ${item.current_suggestion}; alternatives include ${(item.alternatives || []).map(option => option.type || option).join(', ')}.`).join('\n')}` : ''}

## Elsewhere in the codex
${kv([
  [viewLink('timeline', 'History'), `${(lore.timeline || []).length} eras, from deep time to the present day.`],
  [viewLink('religions', 'Pantheon'), lore.religions.map(rel => rel.name).join(', ') + '.'],
  [viewLink('trade', 'Trade'), 'Strategic resources, caravan roads and sea lanes.'],
  [viewLink('places_of_power', 'Places of power'), `${lore.places_of_power ? lore.places_of_power.length : 0} places where the world stops behaving.`],
  [viewLink('story_hooks', 'Story hooks'), `${lore.story_hooks.length} plot seeds, ready to write.`],
])}
  `;
}

function generateRealmsMarkdown(lore) {
  return `
# Realms and geopolitics

${lore.realms.map(r => `
## [[${r.name}]]

*${r.motto}*

${kv([
  ['Government', r.government_type],
  ['Capital', `[[${r.capital}]]`],
  ['Culture', `[[${r.culture_name}]]`],
  ['Ruler', `${r.ruler.name} — ${r.ruler.personality}`],
  ['Ambition', `<em>${r.ruler.secret_motive}</em>`],
  ['Strength', r.strategic_strength],
  ['Weakness', r.strategic_vulnerability],
  ['Allies', r.allies.length ? r.allies.map(a => `[[${a}]]`).join(', ') : 'none — isolated'],
  ['Rivals', r.rivals.length ? r.rivals.map(rv => `[[${rv}]]`).join(', ') : 'none'],
])}

${r.disputes && r.disputes.length ? '**Border disputes**\n' + r.disputes.map(d => `- ${d}`).join('\n') : ''}
`).join('\n')}
  `;
}

function generateCulturesMarkdown(lore) {
  return `
# Cultures

${lore.cultures.map(c => `
## [[${c.name}]]

> ${c.philosophy}

${kv([
  ['Archetype', c.archetype],
  ['Hearth', `[[${c.primary_hearth}]]`],
  ['Environment', c.environment],
  ['Architecture', c.architecture],
  ['Dress', c.attire],
  ['Diet', c.diet],
  ['Taboos', c.taboos],
  ['War', c.military],
  ['Burial', c.burial],
])}
`).join('\n')}
  `;
}

function generateTimelineMarkdown(lore) {
  return `
# History

${lore.timeline.map(era => `
## ${era.era}

*${era.summary}*

${era.events.map(ev => `- **${ev.year}** — ${ev.event}
  - Status: ${ev.canon_status || 'legacy suggestion'}
  - Participants: ${(ev.participants || []).join(', ') || 'unresolved'}
  - Location: ${ev.location || 'unresolved'}
  - Cause: ${ev.cause || 'unresolved'}
  - Result: ${ev.result || 'unresolved'}
  - Persistent consequence: ${ev.persistent_consequence || 'unresolved'}`).join('\n')}
`).join('\n')}
  `;
}

function generateReligionsMarkdown(lore) {
  return `
# Pantheon and faiths

${lore.religions.map(r => `
## ${r.name}

> “${r.commandment}”

${kv([
  ['Domain', r.domain],
  ['Symbol', r.holy_symbol],
  ['Priesthood', r.clergy_title],
  ['Creed', r.primary_doctrine],
])}
`).join('\n')}
  `;
}

function generateTradeMarkdown(lore) {
  const t = lore.trade || {};
  return `
# Trade and economy

${kv([['Currency', t.currency_system || 'Standard currency']])}

## Strategic resources

| Resource | Category | Where | What it is for |
|---|---|---|---|
${(t.resources || []).map(r => `| **${r.name}** | ${r.category} | ${r.location} | ${r.use} |`).join('\n')}

## Trade routes

| Route | From | To | Cargo | Hazard |
|---|---|---|---|---|
${(t.routes || []).map(rt => `| **${rt.name}** | [[${rt.origin}]] | [[${rt.destination}]] | ${rt.goods_traded} | ${rt.major_hazard} |`).join('\n')}
  `;
}

function generatePlacesMarkdown(lore) {
  return `
# Places of power

${(lore.places_of_power || []).map(p => `
## [[${p.name}]]

> ${p.origin_legend}

${kv([
  ['Phenomenon', p.kind],
  ['Position', p.location],
  ['Extent', `${p.extent_km2} km²`],
  ['Manifestation', p.supernatural_phenomenon],
  ['Rumoured relic', p.rumored_relic],
])}
`).join('\n')}
  `;
}

function generateHooksMarkdown(lore) {
  return `
# Story hooks

${lore.story_hooks.map((h, i) => `
## ${i + 1}. ${h.title}

> ${h.synopsis}

${kv([
  ['Category', h.category || 'Misc'],
  ['Factions', h.factions_involved || '—'],
  ['Location', h.key_location ? `[[${h.key_location}]]` : '—'],
])}
`).join('\n')}
  `;
}

function generateNamingStudio(world) {
  const registry = world?.summary?.name_registry || world?.name_registry || {};
  const records = registry.records || [];
  if (!records.length) return '# Naming studio\n\nGenerate or re-simulate this world once to build its stable name registry.';
  const audit = registry.audit || {};
  const important = records.filter(r => r.scope === 'major' ||
    ['continents', 'realms', 'oceans', 'powers'].includes(r.type));
  return `
# Naming studio

> Names are decisions independent of terrain. Locking one records it by stable
> feature identity, so later regeneration cannot silently replace it.

${kv([
  ['Tracked names', audit.total || records.length],
  ['Locked', audit.locked || 0],
  ['Exact collisions', audit.exact_collisions || 0],
  ['Reader-confusion warnings', audit.high_conflicts || 0],
])}

<div class="name-studio-grid">
${important.slice(0, 60).map(record => `
  <article class="name-record ${record.conflicts?.length ? 'has-conflict' : ''}">
    <span class="eyebrow">${escapeHtml(record.type)} · ${escapeHtml(record.feature_id)}</span>
    <h3>${escapeHtml(record.canonical)}</h3>
    <p>${escapeHtml(record.gloss || 'Meaning not yet recorded')} ${record.language ? `· ${escapeHtml(record.language)}` : ''}</p>
    ${record.conflicts?.length ? `<div class="name-warning">Could be confused with ${record.conflicts.map(c => escapeHtml(c.name)).join(', ')}</div>` : ''}
    <div class="name-alternatives">${(record.alternatives || []).slice(0, 4).map(a =>
      `<button type="button" onclick="lockName('${escapeHtml(record.id)}', '${escapeHtml(a.name).replaceAll('&#039;', "\\'")}')"><strong>${escapeHtml(a.name)}</strong><span>${escapeHtml(a.gloss || '')}</span></button>`
    ).join('')}</div>
    <button type="button" class="btn btn-ghost btn-sm" onclick="lockName('${escapeHtml(record.id)}')">Write my own & lock</button>
  </article>`).join('')}
</div>`;
}

window.lockName = async (entityId, suggested) => {
  if (!state.activeWorldId) return;
  const selected = suggested || prompt('Choose the canonical name for this feature:');
  if (!selected) return;
  try {
    const response = await fetch(`/api/worlds/${state.activeWorldId}/names`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ entity_id: entityId, selected, locked: true })
    });
    if (!response.ok) throw new Error((await response.json()).error || 'name save failed');
    await refreshWorldData();
    state.activeCodexView = 'names';
    renderActiveCodexView();
    renderWorldDashboard(state.activeWorldData);
  } catch (error) {
    alert(`Could not lock that name: ${error.message}`);
  }
};

// ==========================================================================
// Deep-Time Geological Foundry
// ==========================================================================
function historySnapshot() {
  const snapshots = state.activeGeologicHistory?.snapshots || [];
  return snapshots[state.activeGeologicSnapshot] || null;
}

function formatHistoryMetric(value, kind) {
  const numeric = Number(value || 0);
  if (kind === 'percent') return `${Math.round(numeric * 100)}%`;
  if (kind === 'temperature') return `${numeric.toFixed(1)}°C`;
  return String(Math.round(numeric));
}

function formatOrbitMetric(value, digits, suffix = '') {
  if (value === undefined || value === null || !Number.isFinite(Number(value))) {
    return '—';
  }
  return `${Number(value).toFixed(digits)}${suffix}`;
}

function renderGeologicSnapshot(index) {
  const history = state.activeGeologicHistory;
  if (!history?.snapshots?.length) return;
  state.activeGeologicSnapshot = Math.max(0, Math.min(history.snapshots.length - 1, Number(index) || 0));
  const snapshot = history.snapshots[state.activeGeologicSnapshot];
  const metrics = snapshot.metrics || {};
  const orbit = metrics.orbital_state || {};
  elements.historyTimeline.value = String(state.activeGeologicSnapshot);
  elements.historyFrame.src = snapshot.frame_url || '';
  document.getElementById('history-age').textContent = `${Math.round(snapshot.age_myr)} Myr`;
  document.getElementById('history-phase').textContent = snapshot.phase || 'geological era';
  document.getElementById('history-timeline-age').textContent = `${Math.round(snapshot.age_myr)} Myr`;
  document.getElementById('history-metrics').innerHTML = [
    ['Continental fragments', formatHistoryMetric(metrics.continental_components)],
    ['Largest landmass', formatHistoryMetric(metrics.largest_continental_component_share, 'percent')],
    ['Dry land', formatHistoryMetric(metrics.dry_land_fraction, 'percent')],
    ['Mean land climate', formatHistoryMetric(metrics.mean_land_temperature_c, 'temperature')],
    ['Axial tilt', formatOrbitMetric(orbit.obliquity_deg, 2, '°')],
    ['Orbital eccentricity', formatOrbitMetric(orbit.eccentricity, 4)],
  ].map(([label, value]) => `<div class="history-metric"><span>${label}</span><strong>${value}</strong></div>`).join('');

  const events = snapshot.events_since_previous_snapshot || {};
  const eventLabels = {
    seafloor_spreading: 'Seafloor spreading',
    continental_rifting: 'Continental rifting',
    opened_rift: 'Opened rifts',
    subduction: 'Subduction',
    continental_collision: 'Continental collision',
    terrane_suture: 'Terrane sutures',
  };
  document.getElementById('history-events').innerHTML = Object.entries(eventLabels).map(([key, label]) => {
    const count = Number(events[key] || 0);
    return `<span class="history-event ${count ? 'is-active' : ''}">${label} · ${count.toLocaleString()}</span>`;
  }).join('');

  const chosen = Number(history.selected_foundation?.selected_age_myr);
  const isSelected = Number.isFinite(chosen) && Math.abs(chosen - Number(snapshot.age_myr)) < 0.01;
  document.getElementById('history-selected-badge').classList.toggle('hidden', !isSelected);
  elements.btnSelectEra.textContent = isSelected ? 'This era is the foundation' : 'Keep this era as foundation';
  elements.btnPromoteEra.disabled = !isSelected;
}

function showGeologicHistory(history) {
  state.activeGeologicHistory = history;
  elements.historyEmpty.classList.add('hidden');
  elements.historyResult.classList.remove('hidden');
  const snapshots = history.snapshots || [];
  elements.historyTimeline.max = String(Math.max(0, snapshots.length - 1));
  const selectedAge = Number(history.selected_foundation?.selected_age_myr);
  let selectedIndex = snapshots.length - 1;
  if (Number.isFinite(selectedAge)) {
    selectedIndex = snapshots.reduce((best, item, index) =>
      Math.abs(Number(item.age_myr) - selectedAge) < Math.abs(Number(snapshots[best].age_myr) - selectedAge)
        ? index : best, 0);
  }
  renderGeologicSnapshot(selectedIndex);
}

async function restoreLatestGeologicHistory() {
  if (!elements.historyResult) return;
  try {
    const listResponse = await fetch('/api/geologic-histories');
    const list = await listResponse.json();
    const latest = (list.histories || [])[0];
    if (!latest) return;
    const response = await fetch(`/api/geologic-history/${encodeURIComponent(latest.id)}`);
    if (response.ok) showGeologicHistory(await response.json());
  } catch (error) {
    console.warn('Could not restore geological history:', error);
  }
}

function setupGeologicHistory() {
  const canvas = elements.historyMaskCanvas;
  if (!canvas) return;
  const context = canvas.getContext('2d', { alpha: false });
  const paintOcean = () => {
    context.fillStyle = '#07111c';
    context.fillRect(0, 0, canvas.width, canvas.height);
  };
  paintOcean();

  let drawing = false;
  let mode = 'land';
  let lastPoint = null;
  const brushButton = document.getElementById('history-brush');
  const eraserButton = document.getElementById('history-eraser');
  const setMode = next => {
    mode = next;
    brushButton.classList.toggle('active', mode === 'land');
    eraserButton.classList.toggle('active', mode === 'ocean');
  };
  brushButton.addEventListener('click', () => setMode('land'));
  eraserButton.addEventListener('click', () => setMode('ocean'));

  const pointFromEvent = event => {
    const box = canvas.getBoundingClientRect();
    return {
      x: (event.clientX - box.left) * canvas.width / box.width,
      y: (event.clientY - box.top) * canvas.height / box.height,
    };
  };
  const drawStroke = (from, to) => {
    const size = Number(document.getElementById('history-brush-size').value || 18) * canvas.width / 720;
    context.strokeStyle = mode === 'land' ? '#ffffff' : '#07111c';
    context.fillStyle = context.strokeStyle;
    context.lineWidth = size;
    context.lineCap = 'round';
    context.lineJoin = 'round';
    [-canvas.width, 0, canvas.width].forEach(offset => {
      context.beginPath();
      context.moveTo(from.x + offset, from.y);
      context.lineTo(to.x + offset, to.y);
      context.stroke();
      context.beginPath();
      context.arc(to.x + offset, to.y, size / 2, 0, Math.PI * 2);
      context.fill();
    });
    state.historyMaskDirty = true;
    elements.historyMaskState.textContent = 'Hand drawn';
  };
  canvas.addEventListener('pointerdown', event => {
    drawing = true;
    canvas.setPointerCapture(event.pointerId);
    lastPoint = pointFromEvent(event);
    drawStroke(lastPoint, lastPoint);
  });
  canvas.addEventListener('pointermove', event => {
    if (!drawing) return;
    const next = pointFromEvent(event);
    drawStroke(lastPoint, next);
    lastPoint = next;
  });
  const stopDrawing = () => { drawing = false; lastPoint = null; };
  canvas.addEventListener('pointerup', stopDrawing);
  canvas.addEventListener('pointercancel', stopDrawing);

  document.getElementById('history-clear').addEventListener('click', () => {
    paintOcean();
    state.historyMaskDirty = true;
    elements.historyMaskState.textContent = 'Empty drawing';
  });
  document.getElementById('history-generated').addEventListener('click', () => {
    paintOcean();
    state.historyMaskDirty = false;
    elements.historyMaskState.textContent = 'Generated';
  });

  elements.historyTimeline.addEventListener('input', event => renderGeologicSnapshot(event.target.value));
  elements.btnRunHistory.addEventListener('click', async () => {
    if (elements.btnRunHistory.disabled) return;
    elements.btnRunHistory.disabled = true;
    elements.historyRunStatus.textContent = 'Evolving plates and persistent crust through deep time…';
    const payload = {
      seed: Number(document.getElementById('history-seed').value || 60613),
      height: 120,
      duration_myr: Number(document.getElementById('history-duration').value || 420),
      step_myr: 5,
      snapshot_interval_myr: 20,
      n_plates: Number(document.getElementById('history-plates').value || 12),
      continental_fraction: Number(document.getElementById('history-land-fraction').value || 0.36),
      star_luminosity_solar: Number(document.getElementById('history-star-luminosity').value || 1),
      orbital_distance_au: Number(document.getElementById('history-orbital-distance').value || 1),
      milankovitch_enabled: document.getElementById('history-milankovitch').checked,
    };
    if (state.historyMaskDirty) payload.initial_mask = canvas.toDataURL('image/png');
    try {
      const response = await fetch('/api/geologic-history/run', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const history = await response.json();
      if (!response.ok) throw new Error(history.error || 'deep-time simulation failed');
      showGeologicHistory(history);
      elements.historyRunStatus.textContent = `Recorded ${history.snapshots.length} eras across ${Math.round(payload.duration_myr)} million years.`;
    } catch (error) {
      elements.historyRunStatus.textContent = `Could not run the cycle: ${error.message}`;
    } finally {
      elements.btnRunHistory.disabled = false;
    }
  });

  elements.btnSelectEra.addEventListener('click', async () => {
    const snapshot = historySnapshot();
    const history = state.activeGeologicHistory;
    if (!snapshot || !history) return;
    elements.btnSelectEra.disabled = true;
    try {
      const response = await fetch(`/api/geologic-history/${encodeURIComponent(history.id)}/select`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ age_myr: snapshot.age_myr }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'era selection failed');
      showGeologicHistory(result.history);
      elements.historyRunStatus.textContent = `${Math.round(result.foundation.selected_age_myr)} Myr is now the foundation for the finished world.`;
    } catch (error) {
      elements.historyRunStatus.textContent = `Could not select that era: ${error.message}`;
    } finally {
      elements.btnSelectEra.disabled = false;
    }
  });

  elements.btnPromoteEra.addEventListener('click', () => {
    const history = state.activeGeologicHistory;
    if (!history) return;
    const seed = Number(history.config?.seed || 60613);
    elements.headerSeedInput.value = String(seed);
    triggerFullGeneration(seed, elements.headerPresetSelect.value || 'balanced', {
      foundationHistoryId: history.id,
    });
  });
}

// ==========================================================================
// Actions & Generation Controls
// ==========================================================================
function setupActions() {
  elements.btnQuickPreview.addEventListener('click', () => {
    state.activeSeed = parseInt(elements.headerSeedInput.value) || 60613;
    state.activePreset = elements.headerPresetSelect.value;
    previewSeed(state.activeSeed, state.activePreset);
    switchTab('studio');
  });

  elements.btnGenerateFull.addEventListener('click', () => {
    const seed = parseInt(elements.headerSeedInput.value) || 60613;
    const preset = elements.headerPresetSelect.value;
    triggerFullGeneration(seed, preset);
  });

  elements.btnRollBatch.addEventListener('click', () => {
    rollBatch(6);
  });

  elements.btnRollSimilar.addEventListener('click', () => {
    const seed = parseInt(elements.headerSeedInput.value) || 60613;
    rollBatch(6, seed);
  });

  elements.btnCloseModal.addEventListener('click', () => {
    elements.generationModal.classList.add('hidden');
  });

  elements.btnCancelGeneration?.addEventListener('click', async () => {
    if (!state.activeJobId) return;
    elements.btnCancelGeneration.disabled = true;
    elements.generationStepText.textContent = 'Cancellation requested; finishing the current safe unit…';
    try {
      const response = await fetch('/api/generate/cancel', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ world_id: state.activeJobId })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'cancel request failed');
    } catch (error) {
      elements.generationStepText.textContent = `Could not cancel: ${error.message}`;
    } finally {
      elements.btnCancelGeneration.disabled = false;
    }
  });

  elements.btnViewGeneratedWorld.addEventListener('click', () => {
    elements.generationModal.classList.add('hidden');
    switchTab('studio');
  });

  elements.btnExportMarkdown.addEventListener('click', () => {
    if (!state.activeWorldId) return;
    window.open(`/api/worlds/${state.activeWorldId}/file/WORLDBOOK.md`, '_blank');
  });
}

// A full atlas run is ten to twenty minutes and most of it is one phase, so
// the modal has to keep proving it is alive: a clock that ticks locally
// between polls, an ETA, and the phase the pipeline says it is in.
function formatDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, '0')}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`;
}

function appendLogLines(lines) {
  if (!lines || !lines.length) return;
  const term = elements.generationLogTerminal;
  const pinned = term.scrollTop + term.clientHeight >= term.scrollHeight - 24;
  const frag = document.createDocumentFragment();
  lines.forEach(l => {
    const div = document.createElement('div');
    div.className = 'log-line';
    div.textContent = l;
    frag.appendChild(div);
  });
  term.appendChild(frag);
  // Only chase the tail if the author had not scrolled up to read something.
  if (pinned) term.scrollTop = term.scrollHeight;
}

// The bar carries a cosmetic minimum width so its sheen has somewhere to run
// during the first phase; the number here is the real one.
function setGenerationClock(pct, elapsed, eta) {
  const parts = [`${Math.round(pct)}%`, `elapsed ${formatDuration(elapsed)}`];
  if (eta !== null && eta !== undefined && eta > 0) {
    parts.push(`about ${formatDuration(eta)} left`);
  }
  elements.generationClock.textContent = parts.join('  ·  ');
}

window.triggerFullGeneration = async (seed, preset, options) => {
  options = options || {};
  if (state.isGenerating) {
    // Silently ignoring the click reads as a dead button.
    elements.generationModal.classList.remove('hidden');
    return;
  }
  state.isGenerating = true;

  const overrides = collectSettingsOverrides();
  const nOver = Object.keys(overrides).length;
  const atlas = !!(document.getElementById('header-atlas') || { checked: true }).checked;
  const quick = !!(document.getElementById('header-quick') || {}).checked;
  const brief = collectBrief();

  elements.generationModal.classList.remove('hidden');
  elements.generationProgressBar.style.width = '0%';
  elements.generationProgressBar.classList.add('working');
  elements.generationProgressBar.classList.remove('failed');
  elements.generationStepText.textContent = 'Starting the simulation…';
  elements.generationSubtitle.textContent =
    `Seed ${seed} · ${preset}` +
    (options.foundationHistoryId ? ' · selected deep-time era' : '') +
    (nOver ? ` · ${nOver} custom setting${nOver === 1 ? '' : 's'}` : ' · preset defaults') +
    (quick ? ' · quick' : '') + (atlas ? ' · full atlas' : '');
  elements.generationClock.textContent = '0%  ·  elapsed 0s';
  elements.generationLogTerminal.innerHTML = '';
  elements.btnViewGeneratedWorld.classList.add('hidden');
  elements.btnCancelGeneration?.classList.remove('hidden');

  try {
    const res = await fetch('/api/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        seed, preset, atlas, quick, overrides, brief,
        foundation_history_id: options.foundationHistoryId || null,
        terrain_import: state.terrainImportUpload,
      })
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'generation request failed');
    state.activeJobId = data.world_id || null;
    pollGenerationLogs(data.world_id || seed);
  } catch (err) {
    console.error('Failed to start generation:', err);
    state.isGenerating = false;
    state.activeJobId = null;
    elements.btnCancelGeneration?.classList.add('hidden');
    elements.generationProgressBar.classList.remove('working');
    elements.generationProgressBar.classList.add('failed');
    elements.generationStepText.textContent =
      `Could not start the run: ${err.message}. Is the studio server still running?`;
  }
};

// `opts.doneText` / `opts.onComplete` let the sculpt re-simulation share this
// poller rather than keep a second, staler copy of it.
async function pollGenerationLogs(worldId, opts) {
  opts = opts || {};
  state.activeJobId = worldId;
  let seen = 0;              // log lines already on screen
  let elapsed = 0;           // server's elapsed, advanced locally between polls
  let eta = null;
  let pct = 0;
  let inFlight = false;

  // The clock runs on its own beat so it keeps counting even while a phase
  // takes minutes without reporting anything.
  const tick = setInterval(() => {
    elapsed += 1;
    if (eta !== null && eta > 0) eta = Math.max(0, eta - 1);
    setGenerationClock(pct, elapsed, eta);
  }, 1000);

  const stop = () => { clearInterval(tick); clearInterval(pollInterval); };

  const pollInterval = setInterval(async () => {
    if (inFlight) return;    // never stack polls behind a slow response
    inFlight = true;
    try {
      const res = await fetch(
        `/api/generate/status?world_id=${encodeURIComponent(worldId)}&since=${seen}`);
      const data = await res.json();
      elements.btnCancelGeneration?.classList.toggle(
        'hidden', !data.cancellable || data.status !== 'running');

      if (data.log_from === seen && data.logs) {
        appendLogLines(data.logs);
        seen = data.log_total;
      } else if (data.logs && data.log_total !== undefined) {
        // Server restarted or the job was replaced: redraw from scratch.
        elements.generationLogTerminal.innerHTML = '';
        appendLogLines(data.logs);
        seen = data.log_total;
      }

      if (typeof data.progress === 'number') {
        pct = data.progress;
        elements.generationProgressBar.style.width = `${pct}%`;
      }
      if (data.current_step) {
        elements.generationStepText.textContent = data.current_step;
      }
      if (typeof data.elapsed === 'number') elapsed = data.elapsed;
      eta = (typeof data.eta === 'number') ? data.eta : null;
      setGenerationClock(pct, elapsed, eta);

      if (data.status === 'completed') {
        stop();
        state.isGenerating = false;
        state.activeJobId = null;
        elements.generationProgressBar.style.width = '100%';
        elements.generationProgressBar.classList.remove('working');
        elements.generationStepText.textContent = opts.doneText ||
          'World generated — atlas, dossier and vault are ready.';
        elements.generationClock.textContent = `finished in ${formatDuration(elapsed)}`;
        elements.btnViewGeneratedWorld.classList.remove('hidden');

        await loadArchive();
        if (opts.onComplete) opts.onComplete(data);
        loadWorldIntoStudio(data.world_id || worldId);
      } else if (data.status === 'failed') {
        stop();
        state.isGenerating = false;
        state.activeJobId = null;
        elements.generationProgressBar.classList.remove('working');
        elements.generationProgressBar.classList.add('failed');
        elements.generationStepText.textContent =
          `Generation failed: ${data.error || 'Unknown error'}`;
        elements.generationClock.textContent = `stopped after ${formatDuration(elapsed)}`;
      } else if (data.status === 'cancelled') {
        stop();
        state.isGenerating = false;
        state.activeJobId = null;
        elements.btnCancelGeneration?.classList.add('hidden');
        elements.generationProgressBar.classList.remove('working');
        elements.generationStepText.textContent = data.current_step || 'Run cancelled safely.';
        elements.generationClock.textContent = `cancelled after ${formatDuration(elapsed)}`;
        await loadArchive();
      }
    } catch (err) {
      console.error('Poll error:', err);
      elements.generationStepText.textContent =
        'Lost contact with the studio server — the run may still be going. Retrying…';
    } finally {
      inFlight = false;
    }
  }, 1000);
}
window.pollGenerationLogs = pollGenerationLogs;

// ==========================================================================
// Archive & Saved Worlds Manager
// ==========================================================================
async function loadArchive() {
  try {
    const res = await fetch('/api/worlds');
    const data = await res.json();
    state.savedWorlds = data.worlds || [];
    elements.archiveCount.textContent = state.savedWorlds.length;
    renderArchiveGrid(state.savedWorlds);
  } catch (err) {
    console.error('Failed to load archive:', err);
  }
}

function renderArchiveGrid(worlds) {
  if (!worlds || worlds.length === 0) {
    elements.archiveGrid.innerHTML = `
      <div class="empty-state">
        <p>Nothing here yet. Roll a few candidates on the Generate tab, then
           build one — finished worlds are kept here with all their plates.</p>
      </div>
    `;
    return;
  }

  elements.archiveGrid.innerHTML = worlds.map(w => {
    const s = w.stats || {};
    const thumbUrl = `/api/worlds/${w.id}/file/01_relief.png`;
    return `
      <article class="world-card">
        <div class="card-media" onclick="loadWorldIntoStudio('${w.id}')">
          <img src="${thumbUrl}" alt="${w.name}" onerror="this.src='/api/worlds/${w.id}/file/02_biomes.png'">
          <button class="card-fav ${w.is_favorite ? 'starred' : ''}"
                  title="${w.is_favorite ? 'Remove from favourites' : 'Add to favourites'}"
                  aria-label="${w.is_favorite ? 'Remove from favourites' : 'Add to favourites'}"
                  onclick="event.stopPropagation(); toggleFavorite('${w.id}', ${!w.is_favorite})">
            <svg class="icon"><use href="#i-star"/></svg>
          </button>
        </div>
        <div class="card-body">
          <div class="card-title-row">
            <h3 class="card-title">${w.name}</h3>
            <span class="card-sub">#${w.seed}</span>
          </div>
          <div class="figures">
            ${figure('Continents', num(s.continent_count))}
            ${figure('Land area', num(s.total_land_mkm2, 'M km²'))}
            ${figure('Revisions', num(w.revision_count || (w.legacy ? 'legacy' : 0)))}
            ${figure('Status', w.legacy ? 'migration ready' : escapeHtml(w.active_revision || 'draft'))}
          </div>
          <div class="card-actions">
            <button class="btn btn-primary" onclick="loadWorldIntoStudio('${w.id}')">Open</button>
            ${w.legacy ? `<button class="btn btn-ghost" onclick="migrateLegacyWorld('${w.id}')">Adopt safely</button>` : ''}
            <button class="icon-btn" title="Delete world" aria-label="Delete ${w.name}"
                    onclick="deleteArchivedWorld('${w.id}')">
              <svg class="icon"><use href="#i-trash"/></svg>
            </button>
          </div>
        </div>
      </article>
    `;
  }).join('');
}

window.migrateLegacyWorld = async (worldId) => {
  if (!confirm('Adopt this legacy world into the revision system?\n\nIts source files will be backed up inside the world folder first. Rendered maps will not be changed.')) return;
  try {
    const response = await fetch(`/api/worlds/${worldId}/migrate`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'migration failed');
    await loadArchive();
    await loadWorldIntoStudio(worldId);
  } catch (error) {
    alert(`Could not adopt that world: ${error.message}`);
  }
};

window.loadWorldIntoStudio = async (worldId, options = {}) => {
  try {
    const res = await fetch(`/api/worlds/${worldId}`);
    const world = await res.json();
    state.activeWorldId = world.id;
    state.activeSeed = world.seed;
    state.activeWorldData = world;
    localStorage.setItem('fantasymap.activeWorldId', world.id);
    window.mapEditor?.activateWorld(world.id);
    
    elements.headerSeedInput.value = world.seed;
    syncPresetUI(world.preset);
    if (world.brief || world.manifest?.brief) {
      state.activeBrief = JSON.parse(JSON.stringify(world.brief || world.manifest.brief));
      fillBriefForm(state.activeBrief);
      saveBrief();
    }
    // Opening a world is inspection, not an implicit "clone this recipe"
    // action. Loading its resolved config here used to contaminate the next
    // generation (including preview-sized grids and solver budgets).
    await loadSettingsSchema({ reset: true });
    elements.activeWorldTitle.textContent = world.name;
    elements.activeWorldBadge.textContent = world.active_revision
      ? `${world.active_revision} · ${world.revision_count} revision${world.revision_count === 1 ? '' : 's'}`
      : 'Legacy world';
    elements.activeWorldBadge.style.color = 'var(--text-gold)';
    
    applyLayer(state.activeLayer);
    renderStatsStrip(world.stats || world.summary && world.summary.planet || {});
    renderWorldDashboard(world);
    loadSimulationHealth(world);
    renderActiveCodexView();
    loadLoreOverrides();
    loadAtlasPlates();
    
    if (options.restoreTab !== false) switchTab('studio');
  } catch (err) {
    console.error('Failed to load world into studio:', err);
  }
};

window.toggleFavorite = async (worldId, isFavorite) => {
  try {
    await fetch(`/api/worlds/${worldId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_favorite: isFavorite })
    });
    await loadArchive();
  } catch (err) {
    console.error('Failed to toggle favorite:', err);
  }
};

window.deleteArchivedWorld = async (worldId) => {
  if (!confirm(`Move '${worldId}' to the project's recoverable trash?`)) return;
  try {
    await fetch(`/api/worlds/${worldId}`, { method: 'DELETE' });
    if (state.activeWorldId === worldId) {
      state.activeWorldId = null;
      state.activeWorldData = null;
      localStorage.removeItem('fantasymap.activeWorldId');
      window.mapEditor?.activateWorld(null);
    }
    await loadArchive();
  } catch (err) {
    console.error('Failed to delete world:', err);
  }
};

// ==========================================================================
// Lore Editor — author edits that survive regeneration
// ==========================================================================
function emptyOverrides() {
  return { renames: {}, realms: {}, cultures: {}, religions: {},
           timeline: { append: [], eras: {} }, story_hooks: { append: [] }, notes: {} };
}

async function loadLoreOverrides() {
  if (!state.activeWorldId) { state.loreOverrides = emptyOverrides(); populateLoreEditor(); return; }
  try {
    const res = await fetch(`/api/worlds/${state.activeWorldId}/lore_overrides`);
    const data = await res.json();
    state.loreOverrides = data.overrides || emptyOverrides();
  } catch (e) {
    state.loreOverrides = emptyOverrides();
  }
  populateLoreEditor();
}

function leLore() {
  return (state.activeWorldData && state.activeWorldData.lore) || null;
}

function leRenameOptions(kind) {
  const lore = leLore();
  const summary = state.activeWorldData && state.activeWorldData.summary;
  const names = (summary && summary.names) || {};
  if (!lore) return [];
  if (kind === 'realm') return lore.realms.map((r, i) => ({ value: r.name, label: r.name + ' (C' + (i + 1) + ')' }));
  if (kind === 'city') return lore.realms.map((r, i) => ({ value: 'C' + (i + 1), label: r.capital + ' (C' + (i + 1) + ')' }));
  if (kind === 'power') return (lore.places_of_power || []).map((p, i) => ({ value: 'P' + (i + 1), label: p.name }));
  if (kind === 'culture') return lore.cultures.map(c => ({ value: c.name, label: c.name }));
  if (kind === 'religion') return lore.religions.map(r => ({ value: r.name, label: r.name }));
  if (kind === 'continent') return Object.entries(names.continents || {}).map(([k, v]) => ({ value: k, label: v + ' (' + k + ')' }));
  if (kind === 'ocean') return Object.entries(names.oceans || {}).map(([k, v]) => ({ value: k, label: v + ' (' + k + ')' }));
  return [];
}

function populateLoreEditor() {
  const lore = leLore();
  const hasWorld = !!state.activeWorldId;
  const body = document.getElementById('lore-editor-body');
  const noWorld = document.getElementById('le-no-world');
  if (!body) return;
  if (noWorld) noWorld.style.display = hasWorld ? 'none' : 'block';
  body.querySelectorAll('input, select, textarea, button').forEach(el => { el.disabled = !hasWorld; });
  if (!hasWorld || !lore) return;

  document.getElementById('le-world-name').value = lore.world_name || '';

  const kind = document.getElementById('le-rename-kind').value;
  const opts = leRenameOptions(kind);
  document.getElementById('le-rename-target').innerHTML = opts.map(o => '<option value="' + o.value + '">' + o.label + '</option>').join('');

  document.getElementById('le-realm-select').innerHTML = lore.realms.map((r, i) => '<option value="' + r.name + '">' + r.name + '</option>').join('');

  document.getElementById('le-era-select').innerHTML = lore.timeline.map(e => '<option value="' + e.era + '">' + e.era + '</option>').join('') + '<option value="__last__">(append to last era)</option>';

  document.getElementById('le-json').value = JSON.stringify(state.loreOverrides, null, 2);
}

async function refreshWorldData() {
  const res = await fetch(`/api/worlds/${state.activeWorldId}`);
  const world = await res.json();
  state.activeWorldData = world;
  renderActiveCodexView();
  renderWorldDashboard(world);
  populateLoreEditor();
}

async function saveLoreOverrides() {
  const status = document.getElementById('lore-editor-status');
  try {
    const res = await fetch(`/api/worlds/${state.activeWorldId}/lore_overrides`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ overrides: state.loreOverrides })
    });
    if (!res.ok) throw new Error('save failed');
    await refreshWorldData();
    status.textContent = 'saved & reapplied';
    status.style.color = 'var(--accent-green)';
    setTimeout(() => { status.textContent = 'survives regeneration'; status.style.color = ''; }, 2500);
  } catch (e) {
    status.textContent = 'error: ' + e.message;
    status.style.color = 'var(--accent-red)';
  }
}

function setupLoreEditor() {
  const el = id => document.getElementById(id);
  if (!el('le-apply-world-name')) return;

  el('le-rename-kind').addEventListener('change', populateLoreEditor);

  el('le-apply-world-name').addEventListener('click', () => {
    const v = el('le-world-name').value.trim();
    if (!v) return;
    state.loreOverrides.renames = state.loreOverrides.renames || {};
    state.loreOverrides.renames.world = v;
    saveLoreOverrides();
  });

  el('le-apply-rename').addEventListener('click', () => {
    const kind = el('le-rename-kind').value;
    const target = el('le-rename-target').value;
    const nv = el('le-rename-new').value.trim();
    if (!target || !nv) return;
    state.loreOverrides.renames = state.loreOverrides.renames || {};
    state.loreOverrides.renames[kind + 's'] = state.loreOverrides.renames[kind + 's'] || {};
    state.loreOverrides.renames[kind + 's'][target] = nv;
    saveLoreOverrides();
  });

  el('le-apply-realm').addEventListener('click', () => {
    const target = el('le-realm-select').value;
    const motto = el('le-realm-motto').value.trim();
    const ruler = el('le-realm-ruler').value.trim();
    if (!target || (!motto && !ruler)) return;
    state.loreOverrides.realms = state.loreOverrides.realms || {};
    const cur = state.loreOverrides.realms[target] || {};
    if (motto) cur.motto = motto;
    if (ruler) cur.ruler = Object.assign({}, cur.ruler || {}, { name: ruler });
    state.loreOverrides.realms[target] = cur;
    saveLoreOverrides();
  });

  el('le-apply-event').addEventListener('click', () => {
    const eraVal = el('le-era-select').value;
    const year = el('le-event-year').value.trim();
    const text = el('le-event-text').value.trim();
    if (!year || !text) return;
    state.loreOverrides.timeline = state.loreOverrides.timeline || { append: [], eras: {} };
    state.loreOverrides.timeline.append = state.loreOverrides.timeline.append || [];
    state.loreOverrides.timeline.append.push({ era: eraVal === '__last__' ? null : eraVal, year: year, event: text });
    saveLoreOverrides();
  });

  el('le-apply-hook').addEventListener('click', () => {
    const title = el('le-hook-title').value.trim();
    if (!title) return;
    state.loreOverrides.story_hooks = state.loreOverrides.story_hooks || { append: [] };
    state.loreOverrides.story_hooks.append = state.loreOverrides.story_hooks.append || [];
    state.loreOverrides.story_hooks.append.push({
      title: title,
      category: el('le-hook-category').value.trim() || 'Misc',
      synopsis: el('le-hook-synopsis').value.trim(),
      factions_involved: '—',
      key_location: '—'
    });
    saveLoreOverrides();
  });

  el('le-apply-note').addEventListener('click', () => {
    const slug = el('le-note-slug').value.trim();
    const text = el('le-note-text').value;
    if (!slug) return;
    state.loreOverrides.notes = state.loreOverrides.notes || {};
    state.loreOverrides.notes[slug] = text;
    saveLoreOverrides();
  });

  el('le-apply-json').addEventListener('click', () => {
    try {
      const parsed = JSON.parse(el('le-json').value);
      state.loreOverrides = parsed;
      saveLoreOverrides();
    } catch (e) {
      const status = el('lore-editor-status');
      status.textContent = 'invalid JSON: ' + e.message;
      status.style.color = 'var(--accent-red)';
    }
  });

  const btnHb = document.getElementById('btn-export-handbooks-zip');
  if (btnHb) {
    btnHb.addEventListener('click', () => {
      if (!state.activeWorldId) return alert('Open a world first!');
      window.open(`/api/worlds/${state.activeWorldId}/handbooks/zip`, '_blank');
    });
  }

  loadLoreOverrides();
}

// ==========================================================================
// Atlas plate browser
// ==========================================================================
async function loadAtlasPlates() {
  const list = document.getElementById('atlas-plate-list');
  const styles = document.getElementById('atlas-style-list');
  if (!list) return;
  if (!state.activeWorldId) {
    list.innerHTML = `<div class="empty-state"><p>Generate a world with Atlas checked, or open one from the library.</p></div>`;
    if (styles) styles.innerHTML = '';
    return;
  }
  try {
    const res = await fetch(`/api/worlds/${state.activeWorldId}/plates`);
    const data = await res.json();
    const plates = data.plates || [];
    if (!plates.length) {
      list.innerHTML = `<div class="empty-state"><p>This world has no illustrated plates. Generate again with Atlas checked.</p></div>`;
    } else {
      // Grouped by scale. Sixteen plates in one flat list is a phone book;
      // the reader is looking for "the continent sheets", not for item 7.
      const order = ['world', 'continent', 'region'];
      const heading = { world: 'The world', continent: 'Continents', region: 'Regions' };
      const groups = new Map();
      plates.forEach(p => {
        const k = order.includes(p.kind) ? p.kind : 'region';
        if (!groups.has(k)) groups.set(k, []);
        groups.get(k).push(p);
      });
      let n = 0;
      list.innerHTML = order.filter(k => groups.has(k)).map(k => `
        <span class="thumb-group">${heading[k]}</span>
        ${groups.get(k).map(p => `
          <button class="atlas-thumb ${n++ === 0 ? 'active' : ''}" data-url="${p.url}" data-title="${p.title}" data-kind="${p.kind}">
            <img src="${p.url}" alt="${p.title}">
            <span>${p.title}</span>
            <em>${p.kind}</em>
          </button>`).join('')}
      `).join('');
      list.querySelectorAll('.atlas-thumb').forEach(btn => {
        btn.addEventListener('click', () => showAtlasPlate(btn.dataset.url, btn.dataset.title, btn.dataset.kind, btn));
      });
      const first = plates[0];
      showAtlasPlate(first.url, first.title, first.kind, list.querySelector('.atlas-thumb'));
    }
    if (styles) {
      styles.innerHTML = (data.styles || []).map(s => `
        <button class="atlas-thumb" data-url="${s.url}" data-title="${s.key}" data-kind="style">
          <img src="${s.url}" alt="${s.key}">
          <span>${s.key}</span>
          <em>style</em>
        </button>
      `).join('');
      styles.querySelectorAll('.atlas-thumb').forEach(btn => {
        btn.addEventListener('click', () => showAtlasPlate(btn.dataset.url, btn.dataset.title, 'style', btn));
      });
    }
  } catch (err) {
    console.error('Failed to load plates:', err);
    list.innerHTML = `<div class="empty-state"><p>Could not load plates.</p></div>`;
  }
}

const atlasView = { zoom: 0, naturalW: 0, naturalH: 0 };

function showAtlasPlate(url, title, kind, btn) {
  const img = document.getElementById('atlas-plate-img');
  const t = document.getElementById('atlas-plate-title');
  const k = document.getElementById('atlas-plate-kind');
  const a = document.getElementById('atlas-open-full');
  if (img) {
    img.onload = () => {
      atlasView.naturalW = img.naturalWidth || 0;
      atlasView.naturalH = img.naturalHeight || 0;
      fitAtlasPlate();
    };
    img.src = url;
  }
  if (t) t.textContent = title || 'Plate';
  if (k) k.textContent = kind || '';
  if (a) { a.href = url; a.classList.toggle('hidden', !url); }
  document.querySelectorAll('.atlas-thumb').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
}

function atlasViewportSize() {
  const vp = document.getElementById('atlas-viewport');
  if (!vp) return { w: 800, h: 600 };
  return {
    w: Math.max(80, vp.clientWidth - 32),
    h: Math.max(80, vp.clientHeight - 32),
  };
}

function fitZoomForPlate() {
  if (!atlasView.naturalW || !atlasView.naturalH) return 1;
  const { w, h } = atlasViewportSize();
  return Math.min(1, w / atlasView.naturalW, h / atlasView.naturalH);
}

function applyAtlasZoom() {
  const img = document.getElementById('atlas-plate-img');
  const label = document.getElementById('atlas-zoom-label');
  if (!img || !atlasView.naturalW) return;
  const fit = fitZoomForPlate();
  const z = atlasView.zoom || fit;
  img.style.width = Math.round(atlasView.naturalW * z) + 'px';
  img.style.height = 'auto';
  if (label) {
    label.textContent = Math.abs(z - fit) < 0.012 ? 'Fit' : `${Math.round(z * 100)}%`;
  }
}

function fitAtlasPlate() {
  atlasView.zoom = 0;
  applyAtlasZoom();
  const vp = document.getElementById('atlas-viewport');
  if (vp) vp.scrollTop = 0;
}

function nudgeAtlasZoom(factor) {
  const fit = fitZoomForPlate();
  const current = atlasView.zoom || fit;
  atlasView.zoom = Math.max(0.15, Math.min(3.0, current * factor));
  applyAtlasZoom();
}

function setupAtlasViewer() {
  const vp = document.getElementById('atlas-viewport');
  const zin = document.getElementById('atlas-zoom-in');
  const zout = document.getElementById('atlas-zoom-out');
  const zfit = document.getElementById('atlas-zoom-fit');
  if (zin) zin.addEventListener('click', () => nudgeAtlasZoom(1.25));
  if (zout) zout.addEventListener('click', () => nudgeAtlasZoom(0.8));
  if (zfit) zfit.addEventListener('click', fitAtlasPlate);
  if (vp) {
    vp.addEventListener('wheel', (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      nudgeAtlasZoom(e.deltaY < 0 ? 1.15 : 0.87);
    }, { passive: false });
  }
  window.addEventListener('resize', () => {
    if (document.getElementById('tab-atlas')?.classList.contains('active')) {
      if (!atlasView.zoom) applyAtlasZoom();
    }
  });
}

// ==========================================================================
// Settings — every PlanetConfig field, no Python edit required
// ==========================================================================
state.settingsSchema = [];
state.settingsValues = {};
state.settingsBaseline = {};
state.settingsPreset = null;

function collectSettingsOverrides() {
  const out = {};
  for (const [k, v] of Object.entries(state.settingsValues || {})) {
    if (state.settingsBaseline[k] === undefined) continue;
    if (String(v) !== String(state.settingsBaseline[k])) out[k] = v;
  }
  return out;
}

async function loadSettingsSchema(options = {}) {
  const body = document.getElementById('settings-body');
  try {
    const preset = (elements.headerPresetSelect && elements.headerPresetSelect.value) || state.activePreset || 'balanced';
    const res = await fetch(`/api/config?preset=${encodeURIComponent(preset)}`);
    const data = await res.json();
    state.settingsSchema = data.groups || [];
    state.settingsBaseline = {};
    const reset = !!options.reset || (state.settingsPreset !== null && state.settingsPreset !== preset);
    if (reset) state.settingsValues = {};
    state.settingsSchema.forEach(g => g.fields.forEach(f => {
      if (reset || state.settingsValues[f.name] === undefined) {
        state.settingsValues[f.name] = f.value;
      }
      state.settingsBaseline[f.name] = f.value;
    }));
    if (options.values) {
      Object.entries(options.values).forEach(([key, value]) => {
        if (state.settingsBaseline[key] !== undefined) state.settingsValues[key] = value;
      });
    }
    state.settingsPreset = preset;
    renderSettings();
  } catch (err) {
    if (body) body.innerHTML = `<div class="empty-state"><p>Could not load settings: ${err}</p></div>`;
  }
}

function renderSettings() {
  const body = document.getElementById('settings-body');
  const nav = document.getElementById('settings-group-nav');
  if (!body) return;
  const groups = state.settingsSchema;
  if (nav) {
    nav.innerHTML = groups.map(g =>
      `<a href="#sg-${cssId(g.id)}" class="settings-nav-link">${g.name} <span>${g.fields.length}</span></a>`
    ).join('');
  }
  body.innerHTML = groups.map(g => `
    <section class="settings-group" id="sg-${cssId(g.id)}">
      <h3>${g.name}</h3>
      <div class="settings-fields">
        ${g.fields.map(renderSettingField).join('')}
      </div>
    </section>
  `).join('');
  body.querySelectorAll('[data-setting]').forEach(el => {
    el.addEventListener('change', onSettingChange);
    el.addEventListener('input', onSettingChange);
  });
  updateOverrideCount();
}

function cssId(s) {
  return String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-');
}

function renderSettingField(f) {
  const val = state.settingsValues[f.name];
  const dirty = String(val) !== String(state.settingsBaseline[f.name]);
  const hasRange = f.min !== null && f.min !== undefined;
  let control = '';
  if (f.type === 'bool') {
    control = `<input type="checkbox" data-setting="${f.name}" data-type="bool" ${val ? 'checked' : ''}>`;
  } else if (f.type === 'int' || f.type === 'float') {
    // Bounded where a value outside the range would break the world rather
    // than merely make a strange one. Fields with no range are unbounded.
    const range = hasRange ? ` min="${f.min}" max="${f.max}"` : '';
    control = `<input type="number" data-setting="${f.name}" data-type="${f.type}"` +
              ` value="${val}" step="${f.type === 'int' ? '1' : 'any'}"${range}>`;
  } else {
    control = `<input type="text" data-setting="${f.name}" data-type="${f.type}" value="${val == null ? '' : val}">`;
  }
  const limit = hasRange ? `<span class="setting-range">${f.min} – ${f.max}</span>` : '';
  return `
    <label class="setting-row ${dirty ? 'dirty' : ''}">
      <div class="setting-meta">
        <span class="setting-name">${f.name}${limit}</span>
        ${f.note ? `<span class="setting-note">${f.note}</span>` : ''}
      </div>
      ${control}
    </label>`;
}

// Clamp as the author types, and say so, rather than accepting a number that
// will be silently corrected somewhere behind the API.
function clampSetting(input) {
  if (input.type !== 'number') return null;
  const lo = input.min === '' ? null : parseFloat(input.min);
  const hi = input.max === '' ? null : parseFloat(input.max);
  let v = parseFloat(input.value);
  if (!isFinite(v)) return null;
  let out = v;
  if (lo !== null && v < lo) out = lo;
  if (hi !== null && v > hi) out = hi;
  if (out === v) { input.classList.remove('out-of-range'); return null; }
  input.value = out;
  input.classList.add('out-of-range');
  setTimeout(() => input.classList.remove('out-of-range'), 900);
  return out;
}

function onSettingChange(e) {
  const el = e.target;
  const name = el.dataset.setting;
  const typ = el.dataset.type;
  if (e.type === 'change') clampSetting(el);
  let val;
  if (typ === 'bool') val = !!el.checked;
  else if (typ === 'int') val = parseInt(el.value, 10);
  else if (typ === 'float') val = parseFloat(el.value);
  else val = el.value;
  state.settingsValues[name] = val;
  el.closest('.setting-row').classList.toggle('dirty',
    String(val) !== String(state.settingsBaseline[name]));
  updateOverrideCount();
}

function updateOverrideCount() {
  const n = Object.keys(collectSettingsOverrides()).length;
  const el = document.getElementById('settings-override-count');
  if (el) {
    el.textContent = state.terrainImportUpload
      ? `Imported terrain${n ? ` plus ${n} setting override${n === 1 ? '' : 's'}` : ''} will apply to the next generate.`
      : n
      ? `${n} override${n === 1 ? '' : 's'} will apply to the next generate.`
      : 'No overrides — using preset defaults.';
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const btnReset = document.getElementById('btn-settings-reset');
  const btnPreset = document.getElementById('btn-settings-preset');
  const btnGen = document.getElementById('btn-settings-generate');
  const terrainFile = document.getElementById('terrain-heightfield-file');
  const clearTerrain = document.getElementById('btn-clear-heightfield');
  if (btnReset) {
    btnReset.addEventListener('click', () => {
      state.settingsValues = Object.assign({}, state.settingsBaseline);
      clearTerrainImport();
      renderSettings();
    });
  }
  if (btnPreset) {
    btnPreset.addEventListener('click', () => {
      state.settingsValues = {};
      clearTerrainImport();
      loadSettingsSchema({ reset: true });
    });
  }
  if (btnGen) {
    btnGen.addEventListener('click', () => {
      const seed = parseInt(elements.headerSeedInput.value, 10) || 60613;
      const preset = elements.headerPresetSelect.value;
      triggerFullGeneration(seed, preset);
    });
  }
  terrainFile?.addEventListener('change', () => {
    const file = terrainFile.files?.[0];
    if (!file) return;
    const status = document.getElementById('terrain-heightfield-status');
    if (file.size > 24 * 1024 * 1024) {
      if (status) status.textContent = 'That file is larger than the 24 MB limit.';
      terrainFile.value = '';
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.terrainImportUpload = {
        name: file.name,
        size: file.size,
        data_url: reader.result,
      };
      if (status) status.textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB · ready`;
      clearTerrain?.classList.remove('hidden');
      updateOverrideCount();
    };
    reader.onerror = () => {
      if (status) status.textContent = 'The browser could not read that image.';
    };
    reader.readAsDataURL(file);
  });
  clearTerrain?.addEventListener('click', clearTerrainImport);
});

function clearTerrainImport() {
  state.terrainImportUpload = null;
  const input = document.getElementById('terrain-heightfield-file');
  const status = document.getElementById('terrain-heightfield-status');
  const button = document.getElementById('btn-clear-heightfield');
  if (input) input.value = '';
  if (status) status.textContent = 'Generated terrain will be used.';
  button?.classList.add('hidden');
  updateOverrideCount();
}
