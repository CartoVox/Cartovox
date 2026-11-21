/* Application create-generation composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCreateGeneration = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { Formatting, InteractionState, actions, elements, services, state } = environment;

      function composeGenerationJobsDomain() {
        return window.AtlasGenerationJobs.create({
          document,
          body: document.body,
          state,
          fetch: (...args) => window.fetch(...args),
          sessionStorage,
          interactionState: InteractionState,
          generationModal: elements.generationModal,
          reattach: (worldId, options) => pollGenerationLogs(worldId, options),
          presentJob: job => services.generationRunnerDomain.presentJob(job),
          openWorld: worldId => actions.loadWorldIntoStudio(worldId, { fresh: true }),
          switchTab: actions.switchTab,
          // Create's Build step shows the same job on its own sheet.
          onRender: view => services.createGenerationControlsDomain.renderRun(view),
        });
      }

      function composeCreationChecklistDomain() {
        return window.AtlasCreationChecklist.create({
          document,
          state,
          storage: localStorage,
          route: services.createRoutingDomain.route,
          skipped: services.createRoutingDomain.skipped,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          cssId: actions.cssId,
          Event: window.Event,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          collectSettingsOverrides: actions.collectSettingsOverrides,
          // collectBrief writes the model and synchronizes Create. Cost reads
          // that already-current model so a contract sync cannot recurse.
          generationInputs: () => generationInputs({ brief: state.activeBrief || null, candidate:
            services.createGenerationControlsDomain?.chosenSeed?.() == null
              ? null : state.candidateSelected }),
          timingSource: () => ({ terrain_import: Boolean(state.terrainImportUpload),
            nation_brief: Boolean(actions.nationBriefPayload?.()?.realms?.length) }),
          collectAtlasOptions,
          renderSettingChoiceOptions: actions.renderSettingChoiceOptions,
          saveGenerationPreferences,
          onSettingChange: actions.onSettingChange,
          renderSettings: actions.renderSettings,
          switchTab: actions.switchTab,
          openAdvancedSettings: () => actions.openAdvancedSettings(),
          revealControl: actions.revealControl,
          openCreateRouteChooser: actions.openCreateRouteChooser,
          skipCreateRoute: actions.skipCreateRoute,
          // The build step's details read the same preflight as the cost strip.
          onGenerationPreflight: () => {
            services.createGenerationControlsDomain?.syncPrimaryAction?.();
          },
        });
      }

      function composeCreateGenerationControlsDomain() {
        return window.AtlasCreateGenerationControls.create({
            document,
            state,
            storage: localStorage,
            workflow: window.AtlasCreateWorkflow,
            interactionState: InteractionState,
            elements: {
              headerSeedInput: elements.headerSeedInput,
              headerPresetSelect: elements.headerPresetSelect,
              btnQuickPreview: elements.btnQuickPreview,
              btnGenerateFull: elements.btnGenerateFull,
              btnRollBatch: elements.btnRollBatch,
              btnRollSimilar: elements.btnRollSimilar,
              btnCloseModal: elements.btnCloseModal,
              generationModal: elements.generationModal,
              btnCancelGeneration: elements.btnCancelGeneration,
              generationStepText: elements.generationStepText,
              btnViewGeneratedWorld: elements.btnViewGeneratedWorld,
              btnExportMarkdown: elements.btnExportMarkdown,
            },
            fetch: (...args) => window.fetch(...args),
            // The other half of the world shape, for the contract line.
            planetProfileName: () => services.planetClassificationDomain.profileName(),
            // How many of an imported plate map's regions the build moves.
            platesGivenMotion: () => services.tectonicDirectorDomain.guideMotionCount(),
            // The inputs a search was made from, signed to tell when it is stale.
            generationInputs: options => generationInputs(options),
            previewSeed: actions.previewSeed,
            switchTab: actions.switchTab,
            openWorld: worldId => actions.loadWorldIntoStudio(worldId, { fresh: true }),
            rollBatch: actions.rollBatch,
            onSync: () => {
              services.candidateChoiceDomain?.sync();
              services.creationChecklistDomain?.refreshForInputs?.();
            },
            triggerFullGeneration,
            // The foundation map row beside Generate: where it goes, and how it is
            // dropped without leaving Create.
            reviewImportMap: () => services.importWorkshopDomain.reviewMap(),
            removeImportMap: () => services.importWorkshopDomain.requestRemoveMap(),
            openExternal: actions.openAppFile,
            onSelectionDropped: () => services.candidateChoiceDomain.selectionDropped(),
            // The Build sheet names the world it builds by the name Choose gave it.
            // The Import/Draw card chosen for this seed, by its name.
            chosenImportName: seed => services.importCandidatesDomain?.chosenName?.(seed) || '',
            chosenName: seed => {
              const world = services.candidateResultsDomain.findCandidate(state.candidateSelected);
              return world ? services.candidateResultsDomain.candidateName(world) : '';
            },
          });
      }

      function composeGenerationRunnerDomain() {
        return window.AtlasGenerationRunner.create({
          document,
          state,
          sessionStorage,
          interactionState: InteractionState,
          elements: {
            headerSeedInput: elements.headerSeedInput,
            generationModal: elements.generationModal,
            generationProgressBar: elements.generationProgressBar,
            generationStepText: elements.generationStepText,
            generationLogTerminal: elements.generationLogTerminal,
            generationSubtitle: elements.generationSubtitle,
            generationClock: elements.generationClock,
            btnViewGeneratedWorld: elements.btnViewGeneratedWorld,
            btnCancelGeneration: elements.btnCancelGeneration,
          },
          fetch: (...args) => window.fetch(...args),
          formatDuration: seconds => Formatting.duration(seconds),
          seedValue: value => window.AtlasCreateWorkflow.seedValue(value),
          switchTab: actions.switchTab,
          syncPresetUI: actions.syncPresetUI,
          generationInputs: () => generationInputs({ candidate:
            services.createGenerationControlsDomain.chosenSeed() === null
              ? null : state.candidateSelected }),
          chosenCandidate,
          openingCandidateImage: () => services.candidateViewDomain.openingImageFor?.(
            services.candidateResultsDomain.findCandidate(state.candidateSelected)),
          rememberGenerationRecipe: actions.rememberGenerationRecipe,
          nameGenerationRecipe: actions.nameGenerationRecipe,
          setGenerationRecipeNote: actions.setGenerationRecipeNote,
          collectAtlasOptions,
          nationBriefPayload: actions.nationBriefPayload,
          confirmRemembered: () => services.createRememberedDomain?.confirmBuild?.() ?? true,
          resetDockDismissal: () => services.generationJobsDomain.resetDismissal(),
          showDock: job => services.generationJobsDomain.render(job),
          // A run blocked by an unchecked foundation map offers to drop it rather
          // than dumping the author in Advanced settings with no way out.
          requestConfirmation: actions.requestConfirmation,
          requestTextInput: actions.requestTextInput,
          clearTerrainImport: actions.clearTerrainImport,
          reviewImportMap: () => services.importWorkshopDomain.reviewMap(),
          // A reading still on its way (a placement or a guide just changed)
          // is waited for, so a build never races it.
          importSettled: () => services.importWorkshopDomain.whenSettled?.(),
          loadArchive: actions.loadArchive,
          loadWorldIntoStudio: actions.loadWorldIntoStudio,
          // The address the World map draws its open view from, for the
          // reveal's last picture (generation-runner.js revealFirstFrame).
          mapViewUrl: view => actions.mapViewUrl(view),
          prepareWorld: () => services.workspaceAssets.ensure('world'),
          pauseMapDrawing: () => services.mapDetailDomain?.pause(),
          setInterval: (...args) => window.setInterval(...args),
          clearInterval: timer => window.clearInterval(timer),
          logError: (...args) => console.error(...args),
        });
      }

      function currentGenerationActionModel() {
        return services.createGenerationControlsDomain.actionModel();
      }

      function syncGenerationAction() {
        return services.createGenerationControlsDomain.syncAction();
      }

      function generationSeedValue() {
        return services.createGenerationControlsDomain.seedValue();
      }

      /* The structural inputs of a world, from the page: the one place the
         search, the variations, every preview and the build get them.
         `brief` stands in for the collected brief (the staleness signature
         reads the brief as it was last collected, without collecting), and
         `settingsOverrides` for the Advanced changes (the Advanced preview
         draws the preset's side without them). */
      function generationInputs(options = {}) {
        const candidate = options.candidate === null || options.candidate === undefined
          ? null : services.candidateResultsDomain?.findCandidate?.(options.candidate);
        const settings = 'settingsOverrides' in options
          ? options.settingsOverrides : actions.collectSettingsOverrides();
        return window.AtlasCreateWorkflow.generationInputs({
          brief: 'brief' in options ? options.brief : actions.collectBrief(),
          settingsOverrides: { ...settings, ...(candidate?.variation_overrides || {}) },
          planetProfile: services.planetClassificationDomain?.currentProfile?.() || null,
          tectonicIntent: actions.directorPayload(),
        });
      }

      /* The candidate the run builds, if the author chose one: its seed, the
         search that found it, the inputs it was drawn from and what its card
         promised. The world keeps it (world/candidate_promise.py). */
      function chosenCandidate(seed) {
        // A card of an imported or drawn map (import-candidates.js).
        const imported = services.importCandidatesDomain?.chosenCandidate?.(seed);
        if (imported) return imported;
        const chosen = services.createGenerationControlsDomain.chosenSeed();
        if (chosen === null || Number(chosen) !== Number(seed)) return null;
        const world = services.candidateResultsDomain.findCandidate(state.candidateSelected);
        if (!world) return null;
        return {
          seed: Number(world.seed),
          search_seed: world.search_seed ?? null,
          ...(world.variation_sampling ? {variation_sampling:world.variation_sampling} : {}),
          parent_seed: world.parent_seed ?? null,
          inputs_hash: world.inputs_hash || null,
          resolution: world.preview?.resolution || null,
          contract: world.contract || null,
        };
      }

      function renderCreateContractInputs() {
        const contract = services.createGenerationControlsDomain.renderContract();
        services.createGenerationControlsDomain.syncPrimaryAction();
        return contract;
      }

      function focusInvalidGenerationSeed() {
        return services.createGenerationControlsDomain.focusInvalidSeed();
      }

      function saveGenerationPreferences() {
        return services.createGenerationControlsDomain.savePreferences();
      }

      function restoreGenerationPreferences() {
        return services.createGenerationControlsDomain.restorePreferences();
      }

      function collectAtlasOptions() {
        return services.createGenerationControlsDomain.atlasOptions();
      }

      function setupActions() {
        return services.createGenerationControlsDomain.init();
      }

      function setupGenerationRunner() {
        return services.generationRunnerDomain.init();
      }

      function formatDuration(seconds) {
        return services.generationRunnerDomain.formatDuration(seconds);
      }

      function appendLogLines(lines) {
        return services.generationRunnerDomain.appendLogLines(lines);
      }

      function dockElements() {
        return services.generationJobsDomain.elements();
      }

      function hideDock() {
        return services.generationJobsDomain.hide();
      }

      function showDock(job) {
        return services.generationJobsDomain.render(job);
      }

      function updateGenerationConflicts(running) {
        return services.generationJobsDomain.updateConflicts(running);
      }

      async function restoreGenerationState() {
        return services.generationJobsDomain.restore();
      }

      function setupGenerationDock() {
        return services.generationJobsDomain.init();
      }

      function setGenerationClock(pct, elapsed, eta) {
        return services.generationRunnerDomain.setClock(pct, elapsed, eta);
      }

      function setGenerationCancellationAvailable(available, atlasPhase = false) {
        return services.generationRunnerDomain.setCancellationAvailable(
          available, atlasPhase);
      }

      async function triggerFullGeneration(seed, preset, options) {
        return services.generationRunnerDomain.start(seed, preset, options);
      }

      async function pollGenerationLogs(worldId, opts) {
        return services.generationRunnerDomain.poll(worldId, opts);
      }

      function readChecklistState() {
        return services.creationChecklistDomain.readChecklistState();
      }

      function saveChecklistState() {
        return services.creationChecklistDomain.saveChecklistState();
      }

      async function loadCreationChecklist() {
        return services.creationChecklistDomain.loadCreationChecklist();
      }

      function renderCreationChecklist() {
        return services.creationChecklistDomain.renderCreationChecklist();
      }

      function dismissPreflightNotice(notice) {
        return services.creationChecklistDomain.dismissPreflightNotice(notice);
      }

      function armPreflightNotice(notice) {
        return services.creationChecklistDomain.armPreflightNotice(notice);
      }

      function showPreflightNotices(warnings) {
        return services.creationChecklistDomain.showPreflightNotices(warnings);
      }

      function renderGenerationPreflight(preflight) {
        return services.creationChecklistDomain.renderGenerationPreflight(preflight);
      }

      function renderChecklistStep(step) {
        return services.creationChecklistDomain.renderChecklistStep(step);
      }

      function renderChecklistBody(step) {
        return services.creationChecklistDomain.renderChecklistBody(step);
      }

      function renderChecklistSettings(step) {
        return services.creationChecklistDomain.renderChecklistSettings(step);
      }

      function renderChecklistField(field) {
        return services.creationChecklistDomain.renderChecklistField(field);
      }

      function renderChecklistReview() {
        return services.creationChecklistDomain.renderChecklistReview();
      }

      function wireChecklistStep(list) {
        return services.creationChecklistDomain.wireChecklistStep(list);
      }

      function scheduleChecklistRefresh() {
        return services.creationChecklistDomain.scheduleChecklistRefresh();
      }

      function setChecklistOpen(open) {
        return services.creationChecklistDomain.setChecklistOpen(open);
      }

      function syncChecklistChip() {
        return services.creationChecklistDomain.syncChecklistChip();
      }

      function setupCreationChecklist() {
        return services.creationChecklistDomain.setupCreationChecklist();
      }

      return {
        composeGenerationJobsDomain,
        composeCreationChecklistDomain,
        composeCreateGenerationControlsDomain,
        composeGenerationRunnerDomain,
        currentGenerationActionModel,
        syncGenerationAction,
        generationSeedValue,
        generationInputs,
        renderCreateContractInputs,
        focusInvalidGenerationSeed,
        saveGenerationPreferences,
        restoreGenerationPreferences,
        collectAtlasOptions,
        setupActions,
        setupGenerationRunner,
        formatDuration,
        appendLogLines,
        dockElements,
        hideDock,
        showDock,
        updateGenerationConflicts,
        restoreGenerationState,
        setupGenerationDock,
        setGenerationClock,
        setGenerationCancellationAvailable,
        triggerFullGeneration,
        pollGenerationLogs,
        readChecklistState,
        saveChecklistState,
        loadCreationChecklist,
        renderCreationChecklist,
        dismissPreflightNotice,
        armPreflightNotice,
        showPreflightNotices,
        renderGenerationPreflight,
        renderChecklistStep,
        renderChecklistBody,
        renderChecklistSettings,
        renderChecklistField,
        renderChecklistReview,
        wireChecklistStep,
        scheduleChecklistRefresh,
        setChecklistOpen,
        syncChecklistChip,
        setupCreationChecklist,
      };
    }
    return { create };
}));
