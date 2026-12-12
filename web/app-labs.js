/* Application labs composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppLabs = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, elements, services, state } = environment;

      function composeClimateLabDomain() {
        return window.AtlasClimateLab.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          displayMetricUnit: actions.displayMetricUnit,
          requestConfirmation: actions.requestConfirmation,
          // An applied change is a whole rebuild, followed in the build window.
          startJob: (worldId, options) => services.generationRunnerDomain.attach(worldId, options),
        });
      }

      function composeWeatherYearDomain() {
        return window.AtlasWeatherYear.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          startJob: (worldId, options) => services.generationRunnerDomain.attach(worldId, options),
          openStarPoster: options => services.mapExportsDomain.showStarPosterSetup(options),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeErosionLabDomain() {
        return window.AtlasErosionLab.create({
          document,
          window,
          state,
          projection: window.AtlasMapProjection,
          geometry: window.AtlasMapGeometry,
          currentGeoFrame: () => window.AtlasEditorBridge?.currentGeoFrame(),
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          displayUnit: actions.displayUnit,
          URLSearchParams: window.URLSearchParams,
          setInterval: (...args) => window.setInterval(...args),
          clearInterval: timer => window.clearInterval(timer),
          requestConfirmation: actions.requestConfirmation,
          // An applied setting is a whole rebuild, followed in the build window.
          startJob: (worldId, options) => services.generationRunnerDomain.attach(worldId, options),
        });
      }

      function composeCoastLabDomain() {
        return window.AtlasCoastLab.create({
          document,
          window,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          displayUnit: actions.displayUnit,
          requestConfirmation: actions.requestConfirmation,
          // An applied try is a whole rebuild, followed in the build window.
          startJob: (worldId, options) => services.generationRunnerDomain.attach(worldId, options),
        });
      }

      function composeRenderStudioDomain() {
        return services.workspaceAssets.defer('render', () => window.AtlasRenderStudio.create({
          storage: localStorage,
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          setWorkbenchOpen: actions.setWorkbenchOpen,
          selectMapView: actions.selectMapView,
          mapDetailSelect: elements.mapDetailSelect,
          requestConfirmation: actions.requestConfirmation,
          URL: window.URL,
          setInterval: (...args) => window.setInterval(...args),
          clearInterval: timer => window.clearInterval(timer),
        }), {flush: () => Promise.resolve(true)});
      }

      function composeTesterReportsDomain() {
        return window.AtlasTesterReports.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeTectonicDirectorDomain() {
        return window.AtlasTectonicDirector.create({
          document,
          window,
          state,
          storage: localStorage,
          fetch: (...args) => window.fetch(...args),
          mapGeometry: window.AtlasMapGeometry,
          escapeHtml: actions.escapeHtml,
          MouseEvent: window.MouseEvent,
          requestConfirmation: actions.requestConfirmation,
          selectMapView: (...args) => actions.selectMapView(...args),
        });
      }

      function setupClimateLab() {
        return services.climateLabDomain.init();
      }

      async function loadClimateLabSeasons() {
        return services.climateLabDomain.load();
      }

      function renderClimateLabSeason() {
        return services.climateLabDomain.render();
      }

      async function runClimateComparison() {
        return services.climateLabDomain.compare();
      }

      async function writeClimateReview() {
        return services.climateLabDomain.writeReview();
      }

      function setupRenderStudio() {
        services.renderStudioDomain.init();
        const panel = document.getElementById('render-studio');
        panel?.addEventListener('toggle', async () => {
          if (!panel.open || services.workspaceAssets.isLoaded('render')) return;
          try {
            await services.renderStudioDomain.ensure();
            if (panel.open) await services.renderStudioDomain.open();
          } catch (error) {
            actions.announceInteraction('failed', 'Render Studio could not open', error.message, 'Close and open it again to retry.');
          }
        });
      }

      function renderStudioPayload() {
        return services.renderStudioDomain.payload();
      }

      async function loadRenderStudioCatalog() {
        return services.renderStudioDomain.load();
      }

      function renderStudioBaseDefaults(baseId) {
        return services.renderStudioDomain.baseDefaults(baseId);
      }

      function renderStudioControls() {
        return services.renderStudioDomain.renderControls();
      }

      function renderStudioTextures() {
        return services.renderStudioDomain.renderTextures();
      }

      async function refreshRenderPlan() {
        return services.renderStudioDomain.refreshPlan();
      }

      function renderNote(text, kind) {
        return services.renderStudioDomain.note(text, kind);
      }

      async function runRenderPreview() {
        return services.renderStudioDomain.preview();
      }

      async function startRenderBundle() {
        return services.renderStudioDomain.start();
      }

      function pollRenderJob() {
        return services.renderStudioDomain.poll();
      }

      async function loadRenderList() {
        return services.renderStudioDomain.loadList();
      }

      function renderStudioViewTitle(entry) {
        return services.renderStudioDomain.viewTitle(entry);
      }

      function viewRenderStudioOutput(entry) {
        return services.renderStudioDomain.viewOutput(entry);
      }

      async function openRenderStudio() {
        return services.renderStudioDomain.open();
      }

      function setupTesterReports() {
        return services.testerReportsDomain.init();
      }

      async function loadReportCatalog() {
        return services.testerReportsDomain.load();
      }

      function renderReportSections() {
        return services.testerReportsDomain.renderSections();
      }

      function renderReportPrivacy() {
        return services.testerReportsDomain.renderPrivacy();
      }

      function renderReportChecklist() {
        return services.testerReportsDomain.renderChecklist();
      }

      function renderReportAnswers(chosen) {
        return services.testerReportsDomain.renderAnswers(chosen);
      }

      function reportPayload() {
        return services.testerReportsDomain.payload();
      }

      function captureReportShot() {
        return services.testerReportsDomain.captureShot();
      }

      function setupReportCanvas() {
        return services.testerReportsDomain.setupCanvas();
      }

      function reportScreenshot() {
        return services.testerReportsDomain.screenshot();
      }

      function openReportModal(place) {
        return services.testerReportsDomain.open(place);
      }

      function closeReportModal() {
        return services.testerReportsDomain.close();
      }

      async function previewTesterReport() {
        return services.testerReportsDomain.preview();
      }

      async function writeTesterReport() {
        return services.testerReportsDomain.write();
      }

      function setupTectonicDirector() {
        return services.tectonicDirectorDomain.init();
      }

      function directorPayload() {
        return services.tectonicDirectorDomain.payload();
      }

      async function loadDirectorCatalog() {
        return services.tectonicDirectorDomain.load();
      }

      function directorDocument(source) {
        return services.tectonicDirectorDomain.document(source);
      }

      async function checkDirector(source) {
        return services.tectonicDirectorDomain.check(source);
      }

      async function applyDirector() {
        return services.tectonicDirectorDomain.apply();
      }

      async function loadDirectorAudit() {
        return services.tectonicDirectorDomain.audit();
      }

      function setupErosionLab() {
        return services.erosionLabDomain.init();
      }

      async function loadErosionCatalog() {
        return services.erosionLabDomain.load();
      }

      function renderErosionControls() {
        return services.erosionLabDomain.renderControls();
      }

      async function runErosionBench() {
        return services.erosionLabDomain.run();
      }

      function renderErosionPreview(data) {
        return data === undefined
          ? services.erosionLabDomain.render()
          : services.erosionLabDomain.renderPreview(data);
      }

      function renderErosionOverlayButtons() {
        return services.erosionLabDomain.renderOverlayButtons();
      }

      function clearErosionOverlay() {
        return services.erosionLabDomain.clearOverlay();
      }

      function showErosionOverlay(overlay) {
        return services.erosionLabDomain.showOverlay(overlay);
      }

      async function acceptErosion() {
        return services.erosionLabDomain.accept();
      }

      function pollErosionJob() {
        return services.erosionLabDomain.poll();
      }

      return {
        composeClimateLabDomain,
        composeWeatherYearDomain,
        composeErosionLabDomain,
        composeCoastLabDomain,
        composeRenderStudioDomain,
        composeTesterReportsDomain,
        composeTectonicDirectorDomain,
        setupClimateLab,
        loadClimateLabSeasons,
        renderClimateLabSeason,
        runClimateComparison,
        writeClimateReview,
        setupRenderStudio,
        renderStudioPayload,
        loadRenderStudioCatalog,
        renderStudioBaseDefaults,
        renderStudioControls,
        renderStudioTextures,
        refreshRenderPlan,
        renderNote,
        runRenderPreview,
        startRenderBundle,
        pollRenderJob,
        loadRenderList,
        renderStudioViewTitle,
        viewRenderStudioOutput,
        openRenderStudio,
        setupTesterReports,
        loadReportCatalog,
        renderReportSections,
        renderReportPrivacy,
        renderReportChecklist,
        renderReportAnswers,
        reportPayload,
        captureReportShot,
        setupReportCanvas,
        reportScreenshot,
        openReportModal,
        closeReportModal,
        previewTesterReport,
        writeTesterReport,
        setupTectonicDirector,
        directorPayload,
        loadDirectorCatalog,
        directorDocument,
        checkDirector,
        applyDirector,
        loadDirectorAudit,
        setupErosionLab,
        loadErosionCatalog,
        renderErosionControls,
        runErosionBench,
        renderErosionPreview,
        renderErosionOverlayButtons,
        clearErosionOverlay,
        showErosionOverlay,
        acceptErosion,
        pollErosionJob,
      };
    }
    return { create };
}));
