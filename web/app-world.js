/* Application world composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppWorld = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { SIMULATION_HEALTH_SCHEMA_VERSION, actions, elements, services, state } = environment;
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      // A finding's title, from the message the server saved beside it.
      const checkTitle = check => globalThis.AtlasInterfaceLanguage?.say?.(check?.i18n?.title, check?.title) ?? check?.title;

      function composeVoxelViewer() {
        return window.AtlasVoxels.create({
          getSelection: () => state.mapSelection && {
            worldId:state.activeWorldId, latitude:state.mapSelection.lat, longitude:state.mapSelection.lon,
          },
          getWorld: () => state.activeWorldData,
          fetch: (...args) => window.fetch(...args),
        });
      }

      function composeWorldDashboardDomain() {
        return window.AtlasWorldDashboard.create({
          document,
          state,
          renderRealms: () => services.realmsApi.render(),
          elements: {
            worldStatsStrip: elements.worldStatsStrip,
            headerPresetSelect: elements.headerPresetSelect,
            generationModal: elements.generationModal,
            generationProgressBar: elements.generationProgressBar,
            generationStepText: elements.generationStepText,
            generationLogTerminal: elements.generationLogTerminal,
            generationSubtitle: elements.generationSubtitle,
            generationClock: elements.generationClock,
            btnViewGeneratedWorld: elements.btnViewGeneratedWorld,
          },
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          value: actions.num,
          displayUnit: actions.displayUnit,
          focusMap: (latitude, longitude, marker) =>
            actions.focusWorldMapCoordinate(latitude, longitude, 'relief', true, marker),
          openWorldFinding,
          bestMapDrawingsPreferred: actions.bestMapDrawingsPreferred,
          requestConfirmation: actions.requestConfirmation,
          requestTextInput: actions.requestTextInput,
          setGenerationCancellationAvailable: actions.setGenerationCancellationAvailable,
          pollGenerationLogs: actions.pollGenerationLogs,
          versionUpdateText: (...args) => window.AtlasLibrary.versionUpdateText(...args),
          versionUpdateDialog: (...args) => window.AtlasLibrary.versionUpdateDialog(...args),
          openWorld: worldId => actions.loadWorldIntoStudio(worldId, { fresh: true }),
          pauseMapDrawing: () => services.mapDetailDomain.pause(),
          loadClimatePlausibility: actions.loadClimatePlausibility,
          loadNationBriefReport: actions.loadNationBriefReport,
          healthSchemaVersion: () => SIMULATION_HEALTH_SCHEMA_VERSION,
          updateActiveWorldBadge: actions.updateActiveWorldBadge,
          loadArchive: actions.loadArchive,
          announce: actions.announceInteraction,
          readRecipes: actions.readRecipes,
          recipeSchema: () => services.generationRecipesDomain.schemaVersion,
          newRecipeId: actions.newRecipeId,
          cleanRecipeName: actions.cleanRecipeName,
          switchTab: actions.switchTab,
          authoredRecipes: actions.authoredRecipes,
          maxRecipes: () => services.generationRecipesDomain.maxRecipes,
          writeRecipes: actions.writeRecipes,
          renderPresetOptions: actions.renderPresetOptions,
          applyRecipe: actions.applyRecipe,
          setRecipeStatus: actions.setRecipeStatus,
          syncPresetUI: actions.syncPresetUI,
          loadSettingsSchema: actions.loadSettingsSchema,
          syncRecipeControls: actions.syncRecipeControls,
          logWarn: (...args) => console.warn(...args),
        });
      }

      function composeRealmsControl() {
        return window.AtlasRealmsControl.create({
          document,
          fetch: (...args) => window.fetch(...args),
          worldId: () => state.activeWorldId,
          worldSetting: () => (state.activeWorldId && state.activeWorldData?.id === state.activeWorldId
            ? state.activeWorldData.realms_setting : null),
          holdWorldDrawing: worldId => services.generationRunnerDomain.holdDrawing(worldId),
          followJob: (worldId, onFailure) => actions.pollGenerationLogs(worldId, { kind: 'civilisation', onFailure }),
          announce: actions.announceInteraction,
          requestConfirmation: actions.requestConfirmation,
          reveal: () => revealRealmsControl(),
          openDivisions: () => actions.openPoliticalDivisions(),
          openNations: () => openNationsPanel(),
        }).init();
      }

      /* The Regions panel (regions-panel.js): what it saves is read again
         by the map's names and the gazetteer. */
      function composeRegionsPanel() {
        return window.AtlasRegionsPanel.create({
          document, window, state,
          fetch: (...args) => window.fetch(...args),
          announce: actions.announceInteraction,
          requestConfirmation: actions.requestConfirmation,
          claimPanel: panelId => actions.claimWorldPanel(panelId),
          currentGeoFrame: () => actions.currentGeoFrame(),
          renameRegion: (regionId, name, current) => services.loreEditorDomain.rename('regions', regionId, name, current),
          openDossier: id => services.gazetteerDomain.show(id),
          focusMap: (latitude, longitude, label) => actions.focusWorldMapCoordinate(
            latitude, longitude, state.activeLayer || 'relief', false, { label, glyph: '◆' }),
          regionsChanged: () => {
            document.dispatchEvent(new CustomEvent('cartovox:regions-changed'));
          },
        });
      }

      function composeNationsPanel() {
        return window.AtlasNations.create({
          document, window, state,
          fetch: (...args) => window.fetch(...args),
          announce: actions.announceInteraction,
          rename: (entityId, name) => actions.renameCanonicalNameFromMap(entityId, name),
          describe: loreId => services.gazetteerDomain.editPage(loreId),
          claimPanel: panelId => actions.claimWorldPanel(panelId),
          currentGeoFrame: () => actions.currentGeoFrame(),
          focusMap: (latitude, longitude, label) => actions.focusWorldMapCoordinate(
            latitude, longitude, state.activeLayer || 'relief', false, { label, glyph: '◆' }),
          followJob: worldId => actions.pollGenerationLogs(worldId, { kind: 'civilisation' }),
          holdWorldDrawing: worldId => services.generationRunnerDomain.holdDrawing(worldId),
          // A colour is drawn by the realm maps the next time they are asked
          // for; the filtered one on screen is asked again now.
          refreshRealmMaps: () => {
            if (actions.currentMapView()?.dynamic) actions.refreshActiveDynamicMap();
          },
        });
      }

      /* Open the Nations panel on the World map, from wherever it is asked
         for: the dashboard row, the Tools grid, the Sculptor, the Lore
         editor or the command palette. */
      async function openNationsPanel() {
        if (!state.activeWorldId) {
          actions.announceInteraction('unavailable', 'Nations',
            'Open a saved world first: its nations are edited on its map.');
          return;
        }
        await actions.switchTab('studio');
        if (document.getElementById('btn-focus-map')?.getAttribute('aria-pressed') === 'true') {
          document.getElementById('btn-focus-map').click();
        }
        await services.nationsPanel.ensure?.();
        services.nationsPanel.open();
      }

      function composeRealmsApi() {
        return Object.freeze({
          reveal: () => revealRealmsControl(),
          clear: () => services.realmsControl.clear(),
          keep: () => services.realmsControl.keep(),
          render: () => services.realmsControl.render(),
          summary: () => services.realmsControl.summary(),
          current: () => services.realmsControl.current(),
        });
      }

      function revealRealmsControl() {
        if (!state.activeWorldId) {
          actions.announceInteraction('unavailable', 'Realms & settlements',
            'Open a saved world first: its realms are chosen on its dashboard.');
          return;
        }
        actions.switchTab('studio');
        if (document.getElementById('btn-focus-map')?.getAttribute('aria-pressed') === 'true') {
          document.getElementById('btn-focus-map').click();
        }
        /* The map-first shell keeps the World drawer shut until it is asked for
           (world-workspace.js); asking for it again would close it. */
        const workspace = window.AtlasWorldWorkspaceController;
        const drawerOpen = !document.querySelector('#tab-studio .studio-layout')
          ?.classList.contains('world-panel-collapsed');
        if (workspace?.selectTask) {
          if (!(drawerOpen && workspace.activeTask?.() === 'world')) workspace.selectTask('world');
        } else {
          actions.setWorldPanelCollapsed(false);
        }
        services.realmsControl.open(true);
        document.getElementById('world-realms')?.scrollIntoView?.({ block: 'nearest' });
      }

      function setWorldUIState(mode) {
        const next = ['empty', 'preview', 'saved'].includes(mode) ? mode : 'empty';
        document.body.dataset.worldState = next;
        const hasSavedWorld = next === 'saved';
        if (!hasSavedWorld) {
          actions.setMapMeasureEnabled(false);
          services.voxelViewer.close();
        }
        if (elements.btnMapMeasure) {
          elements.btnMapMeasure.disabled = !hasSavedWorld;
          elements.btnMapMeasure.setAttribute('aria-disabled', String(!hasSavedWorld));
        }
        [
          document.getElementById('btn-focus-map'),
          document.getElementById('btn-open-sculptor'),
          document.getElementById('btn-open-voxels'),
          document.getElementById('btn-open-render'),
          elements.btnExportMarkdown,
          elements.btnExportObsidianZip,
          elements.btnExportScrivener,
          elements.btnExportEllipsus,
          elements.btnImportWriting,
          elements.writingImportSource,
          document.getElementById('btn-export-handbooks-zip'),
        ].forEach(control => {
          if (!control) return;
          control.disabled = !hasSavedWorld;
          control.setAttribute('aria-disabled', String(!hasSavedWorld));
        });
        if (!hasSavedWorld) actions.discardWorldMapFocus();

        if (next !== 'empty') return;
        elements.activeWorldTitle.textContent = t('World map');
        elements.activeWorldBadge.textContent = '';
        elements.activeWorldBadge.hidden = true;
        actions.cancelCandidatePreview({ hide: true });
        if (elements.worldDashboard) {
          elements.worldDashboard.innerHTML = `
      <span class="eyebrow" data-i18n="World workspace">World workspace</span>
      <h2 data-i18n="No world open">No world open</h2>
      <p data-i18n="Choose a saved project from Home, or begin in Create.">Choose a saved project from Home, or begin in Create.</p>`;
        }
        elements.activeMapImg?.removeAttribute('src');
        elements.cellInspector?.classList.add('hidden');
        elements.regionExplorer?.classList.add('hidden');
        elements.loreOverlayPanel?.classList.add('hidden');
        services.depositsDomain.reset();
        document.getElementById('climate-lab-panel')?.classList.add('hidden');
        services.weatherYearDomain.close();
        document.getElementById('director-audit-panel')?.classList.add('hidden');
        document.getElementById('erosion-lab-panel')?.classList.add('hidden');
        services.coastLabDomain?.close();
        services.cataclysmLabDomain?.close();
      }

      async function followSceneLink(params) {
        const sceneWorld = params.get('scene_world');
        if (!sceneWorld) return false;
        if (state.activeWorldId !== sceneWorld) {
          await actions.loadWorldIntoStudio(sceneWorld, { restoreTab: false });
          if (state.activeWorldId !== sceneWorld) return false;
        }
        actions.switchTab('studio');
        const feature = params.get('scene_feature');
        const article = params.get('scene_article');
        // A scene's hotspot can open a Compendium page, read in the Write workspace.
        const page = params.get('scene_page');
        if (feature) actions.openLoreFeature(feature);
        else if (article) actions.openGazetteerEntry(article);
        else if (page) {
          await actions.switchTab('manuscript');
          await services.manuscriptDomain.openLinkTarget(page, { reveal: true });
        }
        const region = params.get('scene_region');
        if (!feature && !article && !page && state.regionalProjectData?.projects?.some(row => row.id === region)) {
          // Use the same saved-map activation as the directory: a scene's
          // return link restores drafts and remains selected after reload.
          const navigationRevision = state.primaryNavigationRevision;
          await services.regionalProjectsDomain.command({action: 'activate', project_id: region});
          if (state.activeWorldId !== sceneWorld || state.primaryNavigationRevision !== navigationRevision) return false;
          await actions.switchTab('region-project');
        }
        if (params.get('scene_create_region') === '1') {
          actions.switchTab('studio'); actions.setRegionLensArmed(true);
        }
        return true;
      }

      function setupWorldDashboard() {
        return services.worldDashboardDomain.init();
      }

      function renderStatsStrip(stats) {
        return services.worldDashboardDomain.renderStats(stats);
      }

      function renderWorldDashboard(world) {
        return services.worldDashboardDomain.render(world);
      }

      function upgradeSimulationResolution() {
        return services.worldDashboardDomain.upgradeResolution();
      }

      function loadWorldBuildRecord(worldId) {
        return services.worldDashboardDomain.loadBuildRecord(worldId);
      }

      function renderWorldBuildRecord(data) {
        return services.worldDashboardDomain.renderBuildRecord(data);
      }

      function reuseWorldRecipe() {
        return services.worldDashboardDomain.reuseRecipe();
      }

      function renderBuildRecordAtlas(atlas) {
        return services.worldDashboardDomain.renderBuildRecordAtlas(atlas);
      }

      function renderProjectFinding(finding) {
        return services.worldDashboardDomain.renderFinding(finding);
      }

      function renderProjectFindings(findings) {
        return services.worldDashboardDomain.renderFindings(findings);
      }

      function renderSimulationHealth(report, canLoad, reviewFindings = []) {
        return services.worldDashboardDomain.renderHealth(report, canLoad, reviewFindings);
      }

      function loadSimulationHealth(world) {
        return services.worldDashboardDomain.loadHealth(world);
      }

      function createCheckpoint() {
        return services.worldDashboardDomain.createCheckpoint();
      }

      function restoreRevision(revisionId) {
        return services.worldDashboardDomain.restoreRevision(revisionId);
      }

      function openWorldFinding(finding, { why = false } = {}) {
        const place = finding?.place;
        if (!place || !state.activeWorldId) return false;
        const latitude = Number(place.latitude);
        const longitude = Number(place.longitude);
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return false;
        const target = finding.map || {};
        const view = (state.mapCatalog || []).find(
          item => item.id === target.view && item.available);
        if (view && target.variant) {
          services.mapCatalogDomain.setDynamicVariant(view.id, target.variant);
        }
        actions.focusWorldMapCoordinate(latitude, longitude, view ? view.id : 'relief',
          false, { label: place.name || finding.title, detail: place.detail || '', glyph: '\u25c6' });
        if (!why) return true;
        const cause = finding.why || {};
        actions.inspectMapCell(latitude, longitude, cause.kind === 'climate'
          ? { explainClimate: true, focusSection: 'cell-why' }
          : { focusSection: cause.section || '' });
        return true;
      }

      /* Simulation health on the map and its repairs live in a World asset
         (web/health-repairs.js); before it has loaded a finding is shown at
         its cell, as every finding was. */
      let healthRepairs = null;
      function repairs() {
        if (!healthRepairs && window.AtlasHealthRepairs) {
          healthRepairs = window.AtlasHealthRepairs.create({ state, actions, services, document, window });
        }
        return healthRepairs;
      }

      function focusHealthFinding(latitude, longitude, layer = 'relief', checkId = '') {
        return repairs()?.focus(latitude, longitude, layer, checkId)
          ?? actions.focusWorldMapCoordinate(latitude, longitude, layer, true);
      }

      function prepareHealthRepair(encodedCheckId) {
        repairs()?.prepare(decodeURIComponent(encodedCheckId || ''));
      }

      function applyHealthRepair(encodedCheckId) {
        return repairs()?.apply(decodeURIComponent(encodedCheckId || ''));
      }

      function discardHealthRepair() {
        repairs()?.discard();
      }

      function showHealthRepairReach() {
        return repairs()?.showReach();
      }

      /* A climate plausibility finding (world/climate_lab.py plausibility)
         saves the same kind of place a health finding does, around its
         worst cell: framed and outlined like one, or shown at that cell. */
      function plausibilityFinding(checkId) {
        return (state.climatePlausibility?.checks || []).find(check => check.id === checkId) || null;
      }

      function focusPlausibilityFinding(checkId) {
        const check = plausibilityFinding(checkId);
        if (!check) return false;
        const layer = check.layer || 'relief';
        if (check.place?.cells?.length
            && services.mapInteractionsDomain?.focusArea?.(check.place, layer, { label: checkTitle(check) })) {
          return true;
        }
        const worst = check.locations?.[0];
        if (!worst) return false;
        return actions.focusWorldMapCoordinate(
          Number(worst.latitude_deg), Number(worst.longitude_deg), layer, true);
      }

      /* Explain this cell at a finding's worst place: the cell inspector's
         climate attribution, which links a large rainfall surplus on to the
         moisture map that traces it (web/cell-inspector.js rainSourceNote). */
      function explainPlausibilityFinding(checkId) {
        const check = plausibilityFinding(checkId);
        const worst = check?.locations?.[0];
        if (!worst) return false;
        return openWorldFinding({
          place: { latitude: worst.latitude_deg, longitude: worst.longitude_deg },
          title: checkTitle(check), map: { view: check.layer || 'relief' }, why: { kind: 'climate' },
        }, { why: true });
      }

      return {
        composeVoxelViewer,
        composeWorldDashboardDomain,
        composeRealmsControl,
        composeRealmsApi,
        composeNationsPanel,
        composeRegionsPanel,
        openNationsPanel,
        revealRealmsControl,
        setWorldUIState,
        followSceneLink,
        setupWorldDashboard,
        renderStatsStrip,
        renderWorldDashboard,
        upgradeSimulationResolution,
        loadWorldBuildRecord,
        renderWorldBuildRecord,
        reuseWorldRecipe,
        renderBuildRecordAtlas,
        renderProjectFinding,
        renderProjectFindings,
        renderSimulationHealth,
        loadSimulationHealth,
        createCheckpoint,
        restoreRevision,
        openWorldFinding,
        focusHealthFinding,
        prepareHealthRepair,
        openBasinRepair: checkId => repairs()?.openBasin(checkId),
        previewBasinRepair: pit => repairs()?.previewBasin(pit),
        undoBasinRepair: revision => repairs()?.undoBasin(revision),
        applyHealthRepair,
        discardHealthRepair,
        showHealthRepairReach,
        focusPlausibilityFinding,
        explainPlausibilityFinding,
      };
    }
    return { create };
}));
