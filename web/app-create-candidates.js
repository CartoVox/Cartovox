/* Application create-candidates composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCreateCandidates = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { InteractionState, actions, elements, services, state } = environment;

      function composeCandidateWorkspaceDomain() {
        return window.AtlasCandidateWorkspace.create({
          document,
          state,
          storage: localStorage,
          compareCount: elements.compareCount,
          escapeHtml: actions.escapeHtml,
          interactionState: InteractionState,
          requestConfirmation: actions.requestConfirmation,
          renderCandidates: worlds => renderSeedGrid(worlds),
          renderComparison: () => renderCompareGrid(),
          onRestore: () => {
            actions.syncGenerationAction();
            services.candidateChoiceDomain.sync();
          },
        });
      }

      function composeCandidateResultsDomain() {
        return window.AtlasCandidateResults.create({
          document,
          state,
          elements: {
            headerSeedInput: elements.headerSeedInput,
            seedScanStatus: elements.seedScanStatus,
            scanStatusText: elements.scanStatusText,
            seedGrid: elements.seedGrid,
            compareCount: elements.compareCount,
          },
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          renderProductState: actions.renderProductState,
          generationInputs: options => actions.generationInputs(options),
          briefSignature: () => services.createGenerationControlsDomain.briefSignature(),
          history: services.candidateWorkspaceDomain,
          generationSeedValue: actions.generationSeedValue,
          renderCreateContract: actions.renderCreateContractInputs,
          buildTasteProfile: actions.buildTasteProfile,
          saveWorkspace: actions.saveCandidateWorkspace,
          renderTaste: actions.updateTasteSummary,
          searchSummary: actions.candidateSearchSummary,
          tasteExample: actions.candidateTasteExample,
          announce: actions.announceInteraction,
          requestTextInput: actions.requestTextInput,
          value: actions.num,
          rounded: actions.rounded,
          displayUnit: actions.displayUnit,
          interactionState: InteractionState,
          logError: (...args) => console.error(...args),
          detailFor: world => services.candidateViewDomain?.detailFor(world),
          openVariationControls: () => services.candidateChoiceDomain.openVariations(),
          selectedTier: () => document.querySelector('input[name="header-tier"]:checked')?.value,
          onChange: () => {
            services.candidateChoiceDomain.sync();
            services.createGenerationControlsDomain.renderSearchCost();
          },
        });
      }

      function composeCandidateViewDomain() {
        return window.AtlasCandidateView.create({
          document,
          window,
          Image: window.Image,
          state,
          elements: { seedGrid: elements.seedGrid },
          results: services.candidateResultsDomain,
          escapeHtml: actions.escapeHtml,
          fetch: (...args) => window.fetch(...args),
          // globe.js loads with three.js, after this is composed.
          ensurePlanet: () => services.workspaceAssets.ensure('planet'),
          get Globe() { return typeof PlanetGlobe === 'function' ? PlanetGlobe : null; },
          select: seed => services.candidateChoiceDomain.select(seed),
          generationInputs: options => actions.generationInputs(options),
          briefSignature: () => services.createGenerationControlsDomain.briefSignature(),
          seedValue: actions.generationSeedValue,
          onSharp: () => {
            services.candidateChoiceDomain.renderChoose();
            if (state.candidateCompareOpen) services.candidateResultsDomain.renderCompare();
          },
          onChooseShown: () => services.candidateChoiceDomain.sync(),
        });
      }

      function composeCandidateChoiceDomain() {
        return window.AtlasCandidateChoice.create({
          document,
          window,
          state,
          elements: {
            headerSeedInput: elements.headerSeedInput,
            seedGrid: elements.seedGrid,
          },
          results: services.candidateResultsDomain,
          escapeHtml: actions.escapeHtml,
          interactionState: InteractionState,
          saveWorkspace: actions.saveCandidateWorkspace,
          syncPresetUI: actions.syncPresetUI,
          syncGenerationAction: actions.syncGenerationAction,
          chosenSeed: () => services.createGenerationControlsDomain.chosenSeed(),
          briefSignature: () => services.createGenerationControlsDomain.briefSignature(),
          searchSummary: actions.candidateSearchSummary,
          seedValue: actions.generationSeedValue,
          chosenImport: seed => ({
            name: services.importCandidatesDomain?.chosenName?.(seed) || '',
            picture: services.importCandidatesDomain?.chosenPicture?.(seed) || '',
          }),
          copyText: text => navigator.clipboard.writeText(text),
          shape: window.AtlasShapeEditor?.create({
            state, save: actions.saveCandidateWorkspace,
            own: seed => services.importCandidatesDomain?.shapeSource?.(seed),
            resync: () => services.candidateChoiceDomain.sync(),
            refresh: () => {
              if (state.terrainImportUpload) services.importCandidatesDomain?.render();
              else if (state.candidateWorlds?.length) services.candidateResultsDomain.render();
              services.candidateChoiceDomain.sync();
            },
            inputs: candidate => actions.generationInputs({ candidate, brief: state.activeBrief || null }),
          }),
          view: services.candidateViewDomain,
          setStepStatus: (step, text) =>
            window.AtlasCreateWorkspaceController?.setStepStatus?.(step, text),
          history: services.candidateWorkspaceDomain,
        });
      }

      function composeCandidatePreviewDomain() {
        return window.AtlasCandidatePreview.create({
          prepareWorld: () => services.workspaceAssets.ensure('world'),
          document,
          window,
          Image: window.Image,
          state,
          elements: {
            headerSeedInput: elements.headerSeedInput,
            mapLoadingState: elements.mapLoadingState,
            mapMouseCoords: elements.mapMouseCoords,
            activeWorldTitle: elements.activeWorldTitle,
            activeWorldBadge: elements.activeWorldBadge,
            cellInspector: elements.cellInspector,
            regionExplorer: elements.regionExplorer,
            loreOverlayPanel: elements.loreOverlayPanel,
            activeMapImg: elements.activeMapImg,
          },
          fetch: (...args) => window.fetch(...args),
          setWorldUIState: actions.setWorldUIState,
          resetTravelLab: actions.resetTravelLab,
          clearMapCatalog: actions.clearMapCatalog,
          closeLoreFeature: actions.closeLoreFeature,
          renderWorldDashboard: actions.renderWorldDashboard,
          renderStatsStrip: actions.renderStatsStrip,
          renderActiveCodexView: actions.renderActiveCodexView,
          generationInputs: options => actions.generationInputs(options),
          inputSignature: () => services.createGenerationControlsDomain.briefSignature(),
          generationAction: actions.currentGenerationActionModel,
          syncPresetUI: actions.syncPresetUI,
          saveWorkspace: actions.saveCandidateWorkspace,
          switchTab: actions.switchTab,
          announce: actions.announceInteraction,
          logError: (...args) => console.error(...args),
          onPreview: () => services.candidateChoiceDomain.sync(),
        });
      }

      async function rollBatch(count = 12, baseSeed = null) {
        // Collect before the search signs its submitted inputs. The results
        // domain replaces that signature only when new candidates arrive;
        // a failed request must leave the previous set's signature intact.
        actions.collectBrief();
        const started = performance.now();
        const result = await services.candidateResultsDomain.search(count, baseSeed);
        // A finished search's own pace becomes the search-depth menu's
        // estimate (create-generation-controls.js recordSearchPace).
        const finished = baseSeed === null ? state.searchResult : null;
        if (result && finished?.status === 'completed' && Number(finished.budget) > 0) {
          services.createGenerationControlsDomain?.recordSearchPace?.(
            finished.budget, (performance.now() - started) / 1000);
        }
        actions.syncGenerationAction();
        return result;
      }

      function candidateCardMarkup(world) {
        return services.candidateResultsDomain.cardMarkup(world);
      }

      function renderSeedGrid(worlds) {
        return services.candidateResultsDomain.render(worlds);
      }

      function toggleCompare(seed) {
        return services.candidateResultsDomain.toggleCompare(seed);
      }

      async function curateCandidate(seed, action) {
        return services.candidateResultsDomain.curate(seed, action);
      }

      function renderCompareGrid() {
        return services.candidateResultsDomain.renderCompare();
      }

      function clearCandidateComparison() {
        return services.candidateResultsDomain.clearComparison();
      }

      function resetCandidateFilter() {
        return services.candidateResultsDomain.resetFilter();
      }

      function setupCandidatePreview() {
        return services.candidatePreviewDomain.init();
      }

      function selectAndInspectWorld(seed) {
        const result = services.candidatePreviewDomain.inspect(seed);
        actions.syncGenerationAction();
        return result;
      }

      function previewSeed(seed, preset) {
        return services.candidatePreviewDomain.preview(seed, preset);
      }

      function cancelCandidatePreview(options = {}) {
        return services.candidatePreviewDomain.cancel(options);
      }

      return {
        composeCandidateWorkspaceDomain,
        composeCandidateResultsDomain,
        composeCandidateViewDomain,
        composeCandidateChoiceDomain,
        composeCandidatePreviewDomain,
        rollBatch,
        candidateCardMarkup,
        renderSeedGrid,
        toggleCompare,
        curateCandidate,
        renderCompareGrid,
        clearCandidateComparison,
        resetCandidateFilter,
        setupCandidatePreview,
        selectAndInspectWorld,
        previewSeed,
        cancelCandidatePreview,
      };
    }
    return { create };
}));
