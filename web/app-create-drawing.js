/* Application create-drawing composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCreateDrawing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, services, state } = environment;

      function openImportBench(options = {}) {
        const workshop = document.getElementById('import-workshop');
        if (!workshop) return false;
        actions.switchTab('explorer');
        // The bench is the Import/Draw path's review; open its stage, on the
        // page asked for (a new map: its coastline) or the one on screen.
        window.AtlasCreateWorkspaceController?.revealStageOf?.(workshop, options || {});
        return true;
      }

      function composeImportViewerDomain() {
        return window.AtlasImportViewer.create({
          document,
          coastlineDetection: window.AtlasCoastlineDetection,
          fetch: (...args) => window.fetch(...args),
          AbortController: window.AbortController,
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
          Image: window.Image,
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
          devicePixelRatio: window.devicePixelRatio,
        });
      }

      function composeWorldCanvasDomain() {
        return window.AtlasWorldCanvas.create({
          document,
          fetch: (...args) => window.fetch(...args),
          coastlineDetection: window.AtlasCoastlineDetection,
          tracing: window.AtlasImportViewer,
          AbortController: window.AbortController,
          storage: localStorage,
          durableDrafts: true,
          notifySaveFailure: message => actions.announceInteraction('failed', 'Drawing draft not saved', message),
          Image: window.Image,
          FileReader: window.FileReader,
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
          devicePixelRatio: window.devicePixelRatio,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          onApply: result => services.importWorkshopDomain.applyDrawing(result),
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeImportWorkshopDomain() {
        return window.AtlasImportWorkshop.create({
          // The review step of the Import/Draw path.
          openAdvanced: () => openImportBench(),
          continueToCreate: () => actions.switchTab('explorer'),
          showMapReview: options => openImportBench(options),
          // Confirming the coastline opens the review's next page.
          onCoastlineConfirmed: () => window.AtlasCreateWorkspaceController?.coastlineConfirmed?.(),
          // A plate map's regions become the Tectonic Director's plates.
          onPlateGuide: guide => services.tectonicDirectorDomain.setGuide(guide),
          // A motion arrow drawn on a region of it, or taken away.
          setPlateMotion: (region, motion) => services.tectonicDirectorDomain.setGuideMotion(region, motion),
          plateMotions: () => services.tectonicDirectorDomain.guideMotions(),
          openTectonicDirector: () => {
            const workspace = window.AtlasCreateWorkspaceController;
            workspace?.go?.('describe');
            workspace?.showBriefSection?.('tectonics', { focus: true, reveal: true });
          },
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          updateOverrideCount: actions.updateOverrideCount,
          viewer: services.importViewerDomain,
          openCanvas: () => services.worldCanvasDomain.open(),
          // The coastline review's globe: three.js and globe.js load when
          // it is first asked for.
          globe: window.AtlasImportGlobe.create({
            document,
            window,
            ensurePlanet: () => services.workspaceAssets.ensure('planet'),
            get Globe() { return typeof PlanetGlobe === 'function' ? PlanetGlobe : null; },
          }),
          // Several map files of one world, arranged and combined into one picture.
          openMosaic: options => services.importMosaicDomain.open(options),
          requestConfirmation: actions.requestConfirmation,
          renderCreateContract: actions.renderCreateContractInputs,
          FileReader: window.FileReader,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
        });
      }

      /* The Import/Draw path's Candidates step (import-candidates.js): the
         same request Build sends, without a seed, and the chosen card's
         seed written where Build reads it. */
      function composeImportCandidatesDomain() {
        return window.AtlasImportCandidates.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          generationInputs: () => actions.generationInputs(),
          formatDuration: seconds => window.AtlasFormatting?.duration?.(seconds) ?? `${seconds}s`,
          logError: (...args) => console.error(...args),
          onChoose: card => {
            const input = document.getElementById('header-seed-input');
            if (card && input) {
              input.value = String(card.seed);
              state.activeSeed = Number(card.seed);
              input.dispatchEvent(new window.Event('input', { bubbles: true }));
            }
            services.createGenerationControlsDomain?.syncPrimaryAction?.();
          },
        });
      }

      function composeImportMosaicDomain() {
        return window.AtlasImportMosaic.create({
          document,
          window,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          FileReader: window.FileReader,
          maxSourceBytes: () => services.importWorkshopDomain.maxSourceBytes,
          onApply: result => services.importWorkshopDomain.applyMosaic(result),
        });
      }

      function composeTracingDraftsDomain() {
        return window.AtlasTracingDrafts.create({
          document, window,
          fetch: (...args) => window.fetch(...args),
          getDraft: images => services.importViewerDomain.draft(images),
          restoreDraft: draft => services.importWorkshopDomain.resumeTraceDraft(draft),
        });
      }

      function resetImportCleanup() {
        return services.importWorkshopDomain.resetImportCleanup();
      }

      function syncImportGenerateAvailability() {
        return services.importWorkshopDomain.syncImportGenerateAvailability();
      }

      function importOperations() {
        return services.importWorkshopDomain.importOperations();
      }

      async function inspectImportSource() {
        return services.importWorkshopDomain.inspectImportSource();
      }

      function renderImportWorkshop(panel, data) {
        return services.importWorkshopDomain.renderImportWorkshop(panel, data);
      }

      function setupImportWorkshop() {
        return services.importWorkshopDomain.init();
      }

      return {
        openImportBench,
        composeImportViewerDomain,
        composeWorldCanvasDomain,
        composeImportWorkshopDomain,
        composeImportCandidatesDomain,
        composeImportMosaicDomain,
        composeTracingDraftsDomain,
        resetImportCleanup,
        syncImportGenerateAvailability,
        importOperations,
        inspectImportSource,
        renderImportWorkshop,
        setupImportWorkshop,
      };
    }
    return { create };
}));
