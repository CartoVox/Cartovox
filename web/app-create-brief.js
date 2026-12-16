/* Application create-brief composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCreateBrief = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, elements, services, state } = environment;

      function composePlanetClassificationDomain() {
        return window.AtlasPlanetClassification.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          // The strip's world shape names both decisions, so it repaints when the
          // planet half changes — from the pills, a thesis cue or a legacy preset id.
          onProfileChange: (_profile, options = {}) => {
            if (options.applyStarter) services.worldBriefDomain?.applyPlanetStarter?.();
            services.createPresetsDomain?.renderComposedName?.();
            // The contract line names the planet too, so it repaints with the strip.
            actions.renderCreateContractInputs();
            services.worldBriefDomain?.refreshReading?.();
            // The planet's values are the Advanced sheet's starting values.
            services.advancedSettingsDomain?.rebase?.();
          },
          onGeographyReset: geography => services.createPresetsDomain?.sync?.(geography),
        });
      }

      function composeCreatePresetsDomain() {
        return window.AtlasCreatePresets.create({
          document,
          state,
          elements: {
            headerPresetSelect: elements.headerPresetSelect,
            presetPills: elements.presetPills,
          },
          fetch: (...args) => window.fetch(...args),
          renderContract: () => {
            actions.renderCreateContractInputs();
            services.worldBriefDomain?.refreshReading?.();
          },
          readRecipes: actions.readRecipes,
          loadPlanetTaxonomy,
          geographyIds: () => services.planetClassificationDomain.geographyIds(),
          // Both halves of the composed world-shape name.
          currentPlanetProfile: () => services.planetClassificationDomain.currentProfile(),
          planetProfileName: profileId => services.planetClassificationDomain.profileName(profileId),
          switchTab: actions.switchTab,
          confirmPresetChange: actions.confirmPresetChange,
          applyStarterBrief,
          loadSettingsSchema: actions.loadSettingsSchema,
          resolvePlanetComposition,
          applyRecipe: actions.applyRecipe,
          syncRecipeControls: actions.syncRecipeControls,
          setRecipeStatus: actions.setRecipeStatus,
          logError: (...args) => console.error(...args),
        });
      }

      function composeNationBriefDomain() {
        return window.AtlasNationBrief.create({
          homelandMap: () => {
            if (state.activeWorldId) return {
              url: `/api/worlds/${encodeURIComponent(state.activeWorldId)}/file/01_relief.png?projection=equirectangular&caption=0`,
              radius: state.activeWorldData?.planet_radius_km,
              note: 'Showing the open world. Click or tap the land where this realm should begin.',
            };
            const upload = state.terrainImportUpload;
            if (upload?.placement_data_url) return {
              url: upload.placement_data_url, radius: state.settingsValues?.radius_km,
              note: 'Showing your imported coastline positioned within the whole world. Unfilled surroundings have no terrain yet.',
            };
            if (state.activeWorldData?.thumbnail) return {
              url: state.activeWorldData.thumbnail, radius: state.settingsValues?.radius_km,
              note: 'Showing the candidate preview. Small coast details may change when the world is generated.',
            };
            return { radius: state.settingsValues?.radius_km };
          },
          document,
          state,
          storage: localStorage,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
          isEarlier: key => services.createRememberedDomain.isEarlier('nations', key),
          onEdited: key => services.createRememberedDomain.markEdited('nations', key),
          onRosterChange: () => services.createRememberedDomain.render(),
        });
      }

      // What Create remembers from an earlier session (create-remembered.js).
      function composeCreateRememberedDomain() {
        return window.AtlasCreateRemembered.create({ document, state, services, actions });
      }

      function composeBriefFamilyRulesDomain() {
        return window.AtlasFamilyRules.create({
          host: () => document.getElementById('brief-family-rules'),
          name: 'brief',
          ...window.AtlasFamilyRules.selectFields(
            document, 'brief-family-allowed', 'brief-family-forbidden'),
        });
      }

      function renderBriefFamilyRules() {
        services.briefFamilyRulesDomain.init();
        services.briefFamilyRulesDomain.render();
      }

      function composeTonguesDomain() {
        return window.AtlasTongues.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          logError: (...args) => console.error(...args),
          requestConfirmation: actions.requestConfirmation,
          onFamilyOptions: () => renderBriefFamilyRules(),
          // A tongue changed: the brief is saved with it, and the realm rows offer it.
          onChange: () => {
            if (typeof saveBrief === 'function') saveBrief();
            if (services.nationBriefDomain.isInitialized()) services.nationBriefDomain.render();
            services.createRememberedDomain.render();
          },
        });
      }

      function composeWorldBriefDomain() {
        return window.AtlasWorldBrief.create({
          document,
          state,
          storage: localStorage,
          fetch: (...args) => window.fetch(...args),
          prepareOptions: () => services.tonguesDomain.render(),
          // What came back from storage is what an earlier session left.
          onRestored: () => {
            state.briefRestored = true;
            services.createRememberedDomain.render();
          },
          onFilled: () => {
            if (services.nationBriefDomain.isInitialized()) services.nationBriefDomain.render();
            renderBriefFamilyRules();
          },
          renderContract: actions.renderCreateContractInputs,
          // A brief choice moves the Advanced sheet's starting values.
          onBriefChanged: () => {
            services.advancedSettingsDomain?.rebase?.();
            // A tongue or area added here is this session's (create-remembered.js).
            services.createRememberedDomain.render();
            // A recipe or a new sheet brings its own marked mountains, or none.
            globalThis.AtlasCreateMountainSketch?.instance?.render?.();
          },
          reconcileDomestication: actions.reconcileDomesticationIntent,
          updateOverrideCount: actions.updateOverrideCount,
          loadCreationChecklist: () => {
            if (typeof actions.loadCreationChecklist === 'function') actions.loadCreationChecklist();
          },
          switchTab: actions.switchTab,
          adjustGeneratedRecipe: actions.adjustGeneratedRecipe,
          logError: (...args) => console.error(...args),
          escapeHtml: actions.escapeHtml,
          /* Applying a silhouette from the thesis reading is the same act as
             clicking its pill, so it takes the same four steps — including asking
             before Advanced changes are discarded, and reloading the settings
             baseline for the new preset. It used to do only the first two, which
             left `state.settingsPreset` naming the old preset: the next time
             Advanced Settings opened, it noticed the mismatch and quietly wiped
             every value the author had changed. */
          /* ``confirmed`` comes from a word applied as it was typed, and only
             when every Advanced change came from the description's own words
             (world-brief.js liveOwnsOverrides): nothing of the author's is
             lost, and those words go on again after the switch. */
          applyArchetype: async (archetype, options = {}) => {
            if (!archetype || archetype === state.activePreset) return true;
            const label = (state.presets || []).find(preset => preset.id === archetype)
              ?.name || 'That shape';
            if (!options.confirmed && !await actions.confirmPresetChange(label)) return false;
            // syncPresetUI already rebuilds this control's own option and selects
            // it; the list no longer carries every shape, so writing the value past
            // it would set an option that is not there.
            syncPresetUI(archetype);
            applyStarterBrief(archetype, false);
            await actions.loadSettingsSchema({ reset: true });
            await resolvePlanetComposition();
            return true;
          },
          // A thesis cue can name a whole planet or a group of Advanced fields.
          // Both are applied through the control that owns them, so the override
          // count, the recipe and Reset all see them like any other change.
          settingsOverrides: () => actions.collectSettingsOverrides(),
          // The Build step's account lists each Advanced change and can
          // drop one back to the land shape's value.
          advancedChanges: () => services.advancedSettingsDomain?.changes?.() || [],
          revertSetting: name => services.advancedSettingsDomain?.revertSetting?.(name),
          reviewSetting: setting => actions.openAdvancedSettings({setting}),
          placementAnchors: () => services.nationBriefDomain?.payload?.() || null,
          prepareRestore: () => services.planetClassificationDomain.ready(),
          // A restored brief's land shape is put back on the sheet as it was,
          // with no question asked: nothing the author set is being replaced.
          restoreGeography: archetype => syncPresetUI(archetype),
          planetProfile: () => services.planetClassificationDomain.currentProfile(),
          applyPlanetProfile: profile => services.planetClassificationDomain.select(profile),
          applySettings: async values => {
            await actions.loadSettingsSchema();
            return services.advancedSettingsDomain.applyValues(values);
          },
          requestConfirmation: actions.requestConfirmation,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          // Words apply as they are typed, shown as chips.
          liveApply: true,
          // "Your world so far" draws this brief once the reading settles.
          onReadingSettled: () => {
            briefLivePreview?.schedule?.();
            // The search-depth menu's times, worked out on this machine.
            services.createGenerationControlsDomain?.loadSearchPace?.();
          },
        });
      }

      function syncPresetUI(preset) {
        return services.createPresetsDomain.sync(preset);
      }

      function setupCreatePresets() {
        return services.createPresetsDomain.init();
      }

      async function loadPresets() {
        return services.createPresetsDomain.load();
      }

      async function loadBriefStarters() {
        return services.worldBriefDomain.load();
      }

      function applyStarterBrief(archetype, overwriteCreativeFields = true) {
        return services.worldBriefDomain.applyStarter(archetype, overwriteCreativeFields);
      }

      function fillBriefForm(brief) {
        return services.worldBriefDomain.fill(brief);
      }

      function syncBriefFamilyRange() {
        return services.worldBriefDomain.syncFamilyRange();
      }

      function collectBrief() {
        return services.worldBriefDomain.collect();
      }

      function collectWorldRecipe() {
        const seed = Number(elements.headerSeedInput?.value);
        const atlasNode = document.getElementById('header-atlas');
        const upload = state.terrainImportUpload;
        return {
          kind: 'cartovox-world-recipe',
          schema_version: 1,
          seed: Number.isInteger(seed) && seed >= 0 ? seed : null,
          preset: state.activePreset || 'balanced',
          // The Advanced changes alone: the planet type travels as itself.
          overrides: actions.collectSettingsOverrides(),
          planet_profile: services.planetClassificationDomain?.currentProfile?.() || null,
          brief: collectBrief() || null,
          nation_brief: services.nationBriefDomain.payload(),
          tectonic_intent: services.tectonicDirectorDomain.payload(),
          tier: (() => {
            const chosen = document.querySelector('input[name="header-tier"]:checked');
            return ['sketch', 'quick', 'full'].includes(chosen?.value)
              ? chosen.value : 'full';
          })(),
          memory_profile: document.getElementById('header-memory-profile')?.value === 'low_memory'
            ? 'low_memory' : 'standard',
          atlas: atlasNode ? Boolean(atlasNode.checked) : true,
          atlas_options: services.createGenerationControlsDomain.atlasOptions(),
          // What nearby variations of a candidate may change.
          variation_choices: services.candidateResultsDomain?.variationChoices?.() || null,
          terrain_import: upload ? {
            name: upload.name,
            size: upload.size,
            data_url: upload.data_url,
            // A streamed upload (IM-1) names its file on this device.
            ...(upload.upload_id ? { upload_id: upload.upload_id, url: upload.url || '' } : {}),
            ...(upload.source_world ? { source_world: upload.source_world } : {}),
            interpretation: { ...(upload.interpretation || {}), confirmed: false },
            ...(upload.drawn ? { drawn: upload.drawn } : {}),
            ...(upload.traced ? { traced: upload.traced } : {}),
            ...(upload.guides ? { guides: upload.guides } : {}),
            ...(upload.mosaic ? { mosaic: upload.mosaic } : {}),
          } : null,
        };
      }

      function saveBrief() {
        return services.worldBriefDomain.save();
      }

      /* Search candidates waits for the reading and always starts the
         search (web/search-suggestions.js); "Your world so far" draws a
         quick map of this brief (web/brief-live-preview.js). One each per
         app, owned here with the brief. */
      let searchGate = null;
      let briefLivePreview = null;

      function setupBriefComposer() {
        const controller = services.worldBriefDomain.init();
        services.tonguesDomain.init();
        if (!searchGate && window.AtlasSearchSuggestions) {
          searchGate = window.AtlasSearchSuggestions.create({
            document,
            brief: () => services.worldBriefDomain,
            scanning: () => Boolean(state.isScanning),
            openRequiredPurpose: () => services.createRoutingDomain.openSearchPurpose(),
            // A search pressed while its button is held starts by itself
            // once it is free; the author is told so, with the reason.
            // (announceInteraction says its words from the catalog.)
            onQueued: reason => actions.announceInteraction?.('loading',
              'Your search starts as soon as it can',
              reason || 'It starts by itself; nothing else is needed.'),
          }).init();
        }
        if (!briefLivePreview && window.AtlasBriefLivePreview) {
          briefLivePreview = window.AtlasBriefLivePreview.create({
            document,
            fetch: (...args) => window.fetch(...args),
            setTimeout: (callback, delay) => window.setTimeout(callback, delay),
            clearTimeout: timer => window.clearTimeout(timer),
            // Drawing the map is a read. Collecting the form also saves it,
            // which could recreate a draft just cleared by Start a new brief.
            inputs: () => actions.generationInputs({ brief: state.activeBrief || null }),
            seed: () => actions.generationSeedValue?.(),
            preset: () => state.activePreset || 'balanced',
          }).init();
        }
        return controller;
      }

      function setupCandidateWorkspace() {
        return services.candidateWorkspaceDomain.init();
      }

      function saveCandidateWorkspace() {
        return services.candidateWorkspaceDomain.save();
      }

      function restoreCandidateWorkspace() {
        return services.candidateWorkspaceDomain.restore();
      }

      function candidateSearchSummary(result) {
        return services.candidateWorkspaceDomain.searchSummary(result);
      }

      function candidateTasteExample(candidate) {
        return services.candidateWorkspaceDomain.tasteExample(candidate);
      }

      function buildTasteProfile() {
        return services.candidateWorkspaceDomain.tasteProfile();
      }

      function updateTasteSummary() {
        return services.candidateWorkspaceDomain.renderTaste();
      }

      function setupCandidateResults() {
        return services.candidateResultsDomain.init();
      }

      function revealCandidateResults() {
        return services.candidateResultsDomain.reveal();
      }

      async function loadNationBriefReport(worldId) {
        if (!worldId) { state.nationBriefReport = null; return; }
        try {
          const response = await fetch(
            `/api/worlds/${encodeURIComponent(worldId)}/nation-brief`);
          const data = await response.json();
          state.nationBriefReport = response.ok ? data.report : null;
        } catch (error) {
          state.nationBriefReport = null;
        }
      }

      async function loadClimatePlausibility(worldId) {
        if (!worldId) { state.climatePlausibility = null; return; }
        try {
          const response = await fetch(
            `/api/worlds/${encodeURIComponent(worldId)}/climate-plausibility`);
          const data = await response.json();
          state.climatePlausibility = response.ok ? data : null;
        } catch (error) {
          state.climatePlausibility = null;
        }
      }

      function setupNationBrief() {
        return services.nationBriefDomain.init();
      }

      function nationBriefPayload() {
        return services.nationBriefDomain.payload();
      }

      function renderNationBriefRealms() {
        return services.nationBriefDomain.render();
      }

      function renderNationVerdicts(report) {
        return services.nationBriefDomain.renderVerdicts(report);
      }

      async function checkNationBrief() {
        return services.nationBriefDomain.check();
      }

      async function refreshNationBriefVocabulary(worldId) {
        return services.nationBriefDomain.refresh(worldId);
      }

      function setupPlanetClassification() {
        return services.planetClassificationDomain.init();
      }

      async function loadPlanetTaxonomy() {
        return services.planetClassificationDomain.load();
      }

      function planetProfileForPreset(presetId) {
        return services.planetClassificationDomain.profileForPreset(presetId);
      }

      function renderPlanetPills() {
        return services.planetClassificationDomain.render();
      }

      async function resolvePlanetComposition() {
        return services.planetClassificationDomain.resolve();
      }

      function renderPlanetClassCard(data) {
        return services.planetClassificationDomain.renderCard(data);
      }

      function planetOverrides() {
        return services.planetClassificationDomain.overrides();
      }

      return {
        composePlanetClassificationDomain,
        composeCreatePresetsDomain,
        composeNationBriefDomain,
        composeCreateRememberedDomain,
        composeBriefFamilyRulesDomain,
        renderBriefFamilyRules,
        composeTonguesDomain,
        composeWorldBriefDomain,
        syncPresetUI,
        setupCreatePresets,
        loadPresets,
        loadBriefStarters,
        applyStarterBrief,
        fillBriefForm,
        syncBriefFamilyRange,
        collectBrief,
        collectWorldRecipe,
        saveBrief,
        setupBriefComposer,
        setupCandidateWorkspace,
        saveCandidateWorkspace,
        restoreCandidateWorkspace,
        candidateSearchSummary,
        candidateTasteExample,
        buildTasteProfile,
        updateTasteSummary,
        setupCandidateResults,
        revealCandidateResults,
        loadNationBriefReport,
        loadClimatePlausibility,
        setupNationBrief,
        nationBriefPayload,
        renderNationBriefRealms,
        renderNationVerdicts,
        checkNationBrief,
        refreshNationBriefVocabulary,
        setupPlanetClassification,
        loadPlanetTaxonomy,
        planetProfileForPreset,
        renderPlanetPills,
        resolvePlanetComposition,
        renderPlanetClassCard,
        planetOverrides,
      };
    }
    return { create };
}));
