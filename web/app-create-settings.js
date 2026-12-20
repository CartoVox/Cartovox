/* Application create-settings composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCreateSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, elements, services, state } = environment;
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      /* The author's own biomes for the next world (web/custom-biomes.js),
         remembered like the rest of Create until a new brief starts. */
      const CUSTOM_BIOMES_KEY = 'cartovox.customBiomes.v1';
      function readCustomBiomes() {
        try {
          const list = JSON.parse(localStorage.getItem(CUSTOM_BIOMES_KEY) || '[]');
          return Array.isArray(list) ? list : [];
        } catch (_error) {
          return [];
        }
      }
      state.customBiomes = readCustomBiomes();
      const customBiomes = {
        get: () => (Array.isArray(state.customBiomes) ? state.customBiomes : []),
        set(list) {
          state.customBiomes = window.AtlasCustomBiomes?.normalise?.(list) ?? (Array.isArray(list) ? list : []);
          try {
            if (state.customBiomes.length) localStorage.setItem(CUSTOM_BIOMES_KEY, JSON.stringify(state.customBiomes));
            else localStorage.removeItem(CUSTOM_BIOMES_KEY);
          } catch (_error) { /* kept for this session only */ }
          services.advancedPreviewDomain?.settingsChanged?.();
        },
      };
      let recipeWildlife = {};
      const wildlife = {
        get: () => recipeWildlife,
        set(values = {}) {
          recipeWildlife = {};
          if (Array.isArray(values.custom_species) && values.custom_species.length) {
            recipeWildlife.custom_species = values.custom_species;
          }
          if (['flexible', 'balanced', 'realistic'].includes(values.ecosystem_mode)) {
            recipeWildlife.ecosystem_mode = values.ecosystem_mode;
          }
        },
      };

      function composeAdvancedSettingsDomain() {
        return window.AtlasAdvancedSettings.create({
          document,
          state,
          storage: localStorage,
          elements: {
            headerPresetSelect: elements.headerPresetSelect,
          },
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          CSS: window.CSS,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          collectSettingsOverrides,
          readRecipes,
          queueSettingsDraft,
          renderCreateContractInputs: actions.renderCreateContractInputs,
          // The sheet starts from the brief and planet composed on the preset.
          compositionInputs: () => ({
            brief: state.activeBrief || null,
            planet_profile: services.planetClassificationDomain?.currentProfile?.() || null,
          }),
          customBiomes,
          wildlife,
          onSettingChange: () => services.celestialSettingsDomain?.syncFromState(),
          // What the settings do, beside them, follows every change.
          // ... and so do the Setup checks in the brief's reading.
          onOverridesChanged: () => {
            services.advancedPreviewDomain?.settingsChanged();
            services.worldBriefDomain?.settingsChanged?.();
          },
        });
      }

      async function openAdvancedSettings(options = {}) {
        // The brief and its route controller arrive with Create. A direct
        // link to Advanced can be the first visit, before a source is set.
        await actions.switchTab('explorer');
        if (services.createRoute?.surfaceMode === 'asking') {
          const routing = services.createRoutingDomain;
          if (!routing.resumeDraft()) routing.skipCreateRoute();
        }
        const shell = window.AtlasCreateWorkspaceController;
        const named = Boolean(options.group || options.setting);
        shell?.openAdvanced?.({ focus: !named });
        if (options.settings || !state.settingsSchema?.length) {
          await loadSettingsSchema(options.settings || {});
        }
        if (options.setting) {
          services.advancedSettingsDomain.revealSetting(options.setting, { clearSearch: true });
        } else if (options.group) {
          services.advancedSettingsDomain.showGroup(options.group, { focus: true });
        }
        return true;
      }

      function composeGenerationRecipesDomain() {
        return window.AtlasGenerationRecipes.create({
          document,
          window,
          state,
          storage: localStorage,
          elements: {
            headerPresetSelect: elements.headerPresetSelect,
            generationModal: elements.generationModal,
          },
          Blob: window.Blob,
          URL: window.URL,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          collectSettingsOverrides,
          requestTextInput: actions.requestTextInput,
          renderPresetOptions,
          syncPresetUI: actions.syncPresetUI,
          loadSettingsSchema,
          switchTab: actions.switchTab,
          openAdvancedSettings: () => openAdvancedSettings(),
          requestConfirmation: actions.requestConfirmation,
          collectWorldRecipe: actions.collectWorldRecipe,
          applyWorldRecipe: (recipe, options) => services.worldRecipeDomain.apply(recipe, options),
          importWorldRecipe: (raw, options) => services.worldRecipeDomain.importRaw(raw, options),
        });
      }

      function composeWorldRecipeDomain() {
        return window.AtlasWorldRecipe.create({
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          Blob: window.Blob,
          URL: window.URL,
          FileReader: window.FileReader,
          clipboard: window.navigator?.clipboard,
          requestConfirmation: actions.requestConfirmation,
          announce: actions.announceInteraction,
          setStatus: message => setRecipeStatus(message),
          hooks: {
            collectWorldRecipe: () => actions.collectWorldRecipe(),
            switchTab: actions.switchTab,
            // Only a question still being asked is answered; a chosen or
            // skipped route is the author's own.
            settleCreateRoute: () => {
              const routing = services.createRoutingDomain;
              if (['asking', 'loading'].includes(routing?.route?.surfaceMode)) routing.skipCreateRoute();
            },
            syncPresetUI: actions.syncPresetUI,
            loadSettingsSchema,
            setSeed: (seed) => {
              if (!elements.headerSeedInput) return;
              elements.headerSeedInput.value = String(seed);
              elements.headerSeedInput.dispatchEvent(new Event('input', { bubbles: true }));
            },
            fillBrief: (brief) => {
              state.activeBrief = brief;
              actions.fillBriefForm(brief);
              actions.collectBrief();
            },
            // The planet type travels as itself; Earth-like when none.
            applyPlanetProfile: profile => services.planetClassificationDomain?.select?.(profile, { applyStarter: false }),
            applyNationBrief: document => services.nationBriefDomain.replace(document),
            applyTectonicIntent: intent => services.tectonicDirectorDomain.replace(intent),
            restoreTerrainUpload: upload => services.importWorkshopDomain.restoreUpload(upload),
            clearTerrainImport: actions.clearTerrainImport,
            applyGenerationOptions: options => services.createGenerationControlsDomain.applyOptions(options),
            applyVariationChoices: choices => services.candidateResultsDomain.applyVariationChoices(choices),
            updateOverrideCount,
            renderCreateContractInputs: actions.renderCreateContractInputs,
            loadCreationChecklist: () => {
              if (typeof actions.loadCreationChecklist === 'function') actions.loadCreationChecklist();
            },
          },
        });
      }

      function orderRecipes(list) {
        return services.generationRecipesDomain.orderRecipes(list);
      }

      function authoredRecipes() {
        return services.generationRecipesDomain.authoredRecipes();
      }

      function cleanRecipeName(value) {
        return services.generationRecipesDomain.cleanRecipeName(value);
      }

      function readRecipes() {
        return services.generationRecipesDomain.readRecipes();
      }

      function writeRecipes(recipes) {
        return services.generationRecipesDomain.writeRecipes(recipes);
      }

      function newRecipeId(existing) {
        return services.generationRecipesDomain.newRecipeId(existing);
      }

      function currentRecipe() {
        return services.generationRecipesDomain.currentRecipe();
      }

      function syncRecipeControls() {
        return services.generationRecipesDomain.syncRecipeControls();
      }

      function validateRecipe(raw, existing) {
        return services.generationRecipesDomain.validateRecipe(raw, existing);
      }

      function exportCurrentRecipe() {
        return services.generationRecipesDomain.exportCurrentRecipe();
      }

      function setRecipeStatus(message) {
        return services.generationRecipesDomain.setRecipeStatus(message);
      }

      async function saveCurrentRecipe() {
        return services.generationRecipesDomain.saveCurrentRecipe();
      }

      function rememberGenerationRecipe(preset, worldName) {
        return services.generationRecipesDomain.rememberGenerationRecipe(preset, worldName);
      }

      function nameGenerationRecipe(record, worldName) {
        return services.generationRecipesDomain.nameGenerationRecipe(record, worldName);
      }

      function writeSettingsDraft() {
        return services.generationRecipesDomain.writeSettingsDraft();
      }

      function queueSettingsDraft() {
        return services.generationRecipesDomain.queueSettingsDraft();
      }

      function flushSettingsDraft() {
        return services.generationRecipesDomain.flushSettingsDraft();
      }

      function readSettingsDraft() {
        return services.generationRecipesDomain.readSettingsDraft();
      }

      function forgetSettingsDraft() {
        return services.generationRecipesDomain.forgetSettingsDraft();
      }

      async function restoreSettingsDraft() {
        return services.generationRecipesDomain.restoreSettingsDraft();
      }

      function setGenerationRecipeNote(record) {
        return services.generationRecipesDomain.setGenerationRecipeNote(record);
      }

      async function adjustGeneratedRecipe() {
        return services.generationRecipesDomain.adjustGeneratedRecipe();
      }

      function overridesAreSaved(preset, overrides) {
        return services.generationRecipesDomain.overridesAreSaved(preset, overrides);
      }

      async function confirmPresetChange(label) {
        return services.generationRecipesDomain.confirmPresetChange(label);
      }

      function renderPresetOptions() {
        return services.createPresetsDomain.renderOptions();
      }

      function restorePresetSelection(select, selected) {
        return services.createPresetsDomain.restoreSelection(select, selected);
      }

      async function applyRecipe(recipeId) {
        return services.generationRecipesDomain.applyRecipe(recipeId);
      }

      function collectSettingsOverrides() {
        const out = {};
        for (const [k, v] of Object.entries(state.settingsValues || {})) {
          if (state.settingsBaseline[k] === undefined) continue;
          if (String(v) !== String(state.settingsBaseline[k])) out[k] = v;
        }
        // This causal choice deliberately stays out of the 288-field settings
        // sheet. Only a tick is sent: off is the preset's own value, and an
        // override equal to it would count as one more custom setting.
        if (document.getElementById('brief-domestication-hearths')?.checked) {
          out.use_domestication_hearths = true;
        }
        // The author's own biomes have their own editor, not a field.
        if (customBiomes.get().length) out.custom_biomes = customBiomes.get();
        return { ...out, ...wildlife.get() };
      }

      /* Generate chosen while a map is still attached. Every build would be
         made from the map, so Create stays on Import/Draw with the map kept
         unless the author starts clean, which is Reset all without asking
         twice. True when Generate may open. */
      async function leaveImportForGenerate() {
        const upload = state.terrainImportUpload;
        if (!upload) return true;
        const say = (key, values) => globalThis.AtlasInterfaceLanguage?.t(key, values)
          ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
        const answer = await actions.requestConfirmation({
          eyebrow: 'Create',
          title: upload.drawn ? 'Your drawing is still in Create' : 'Your map is still in Create',
          description: say('{name} is kept as your Import/Draw draft, and while it is attached every world is built from it, so Create stays on Import/Draw. Start a clean generated world to return every Create input to its default, as Start a new brief does. Saved worlds and named recipes are not changed.',
            { name: upload.name || (upload.drawn ? 'Your drawing' : 'Your map') }),
          confirmLabel: 'Start a clean generated world',
          alternativeLabel: upload.drawn ? 'Keep my drawing' : 'Keep my map',
        });
        if (answer !== true) return false;
        return resetAllCreateInputs({ confirmed: true });
      }

      /* What Create keeps for the next world; Start a new brief and the app
         settings reset (RESET_KEYS) clear it. Named recipes stay. */
      const CREATE_STORAGE_KEYS = Object.freeze([
        'fantasymap.worldBrief',
        'fantasymap.worldBriefTouched',
        'cartovox.nationBrief',
        'cartovox.generationOptions',
        'fantasymap.planetProfile',
        'cartovox.settingsDraft.v1',
        'cartovox.tectonicIntent',
        'cartovox.tectonicIntentDraft',
        'fantasymap.candidateWorkspace',
        'cartovox.worldCanvasDraft',
        'cartovox.regionChoices.v1',
        'cartovox.customBiomes.v1',
      ]);

      function forgetCreateStorage() {
        CREATE_STORAGE_KEYS.forEach((key) => {
          try { globalThis.localStorage?.removeItem(key); } catch (_error) { /* nothing kept */ }
        });
      }

      /* Start a new brief: every input to its default and nothing remembered
         left; one Undo. The settings reset runs it without asking or Undo. */
      async function resetAllCreateInputs(options = {}) {
        const count = Object.keys(collectSettingsOverrides()).length;
        const hasImport = Boolean(state.terrainImportUpload);
        const nationCount = services.nationBriefDomain.payload()?.realms?.length || 0;
        const hasTectonicIntent = Boolean(services.tectonicDirectorDomain.payload());
        // Asked already (leaveImportForGenerate); a click passes its event.
        const confirmed = options?.confirmed === true || await actions.requestConfirmation({
          eyebrow: 'Create',
          title: 'Start a new brief?',
          description: [
            t('This clears every Create input, including what it remembers from earlier sessions: shape, seed, outputs, World Brief, Advanced changes, terrain, realm roster, tectonic plan and shortlist. Saved worlds and named recipes are not deleted. Saved drawing drafts remain in Drawings & drafts. You can undo this while the page is open.'),
            (count || hasImport || nationCount || hasTectonicIntent)
              ? ` ${t('Pending work found: {items}.', { items: [
                count === 1 ? t('1 Advanced change') : t('{count} Advanced changes', { count }),
                hasImport ? t('imported terrain') : '',
                nationCount ? (nationCount === 1 ? t('1 realm on the roster')
                  : t('{count} realms on the roster', { count: nationCount })) : '',
                hasTectonicIntent ? t('tectonic intent') : '',
              ].filter(Boolean).join(', ') })}`
              : '',
          ].filter(Boolean).join(' '),
          confirmLabel: 'Start a new brief',
        });
        if (!confirmed) return false;

        if (!await services.worldCanvasDomain.flushDraft()) {
          setRecipeStatus(t('Create inputs were not reset: the open drawing could not be saved. Open Drawings & drafts to save a copy or download a draft backup, then reset again.'));
          return false;
        }

        const undo = options?.undo === false ? null
          : await services.createRememberedDomain.snapshot(CREATE_STORAGE_KEYS);
        services.createRememberedDomain?.pause?.();
        try {
          // The preset's schema and the planet's composition come back from the
          // server, so the button says so rather than sitting still under the
          // closed dialog. Quick by nature; no held notice.
          await actions.trackWork(async () => {
            if (elements.headerSeedInput) elements.headerSeedInput.value = '60613';
            services.createGenerationControlsDomain.resetPreferences();
            actions.syncPresetUI('balanced');
            await services.planetClassificationDomain.reset();
            actions.applyStarterBrief('balanced', true);
            // Empty values: the author's own biomes go with the rest.
            await loadSettingsSchema({ reset: true, values: {} });
            services.nationBriefDomain.clear();
            services.tectonicDirectorDomain.clearAll();
            actions.clearTerrainImport();
            await services.worldCanvasDomain.clearDraft();
            actions.clearDomesticationIntent();
            forgetSettingsDraft();
            forgetCreateStorage();
            actions.restoreCandidateWorkspace();
            actions.renderSeedGrid(state.candidateWorlds || []);
            setRecipeStatus(t('All pending Create inputs returned to built-in defaults.'));
            actions.renderCreateContractInputs();
            actions.loadCreationChecklist();
          }, {
            control: document.getElementById('btn-reset-create-defaults'),
            working: 'Resetting…',
            notice: false,
          });
        } finally {
          services.createRememberedDomain?.resume?.();
        }
        if (undo) services.createRememberedDomain.offerUndo(undo);
        return true;
      }

      async function loadSettingsSchema(options = {}) {
        const result = await services.advancedSettingsDomain.loadSettingsSchema(options);
        services.celestialSettingsDomain?.syncFromState();
        return result;
      }

      async function loadSettingsHelp(options = {}) {
        return services.advancedSettingsDomain.loadSettingsHelp(options);
      }

      function renderSettings() {
        const result = services.advancedSettingsDomain.renderSettings();
        services.celestialSettingsDomain?.syncFromState();
        return result;
      }

      function setupCelestialSettings() {
        return services.celestialSettingsDomain?.init();
      }

      function cssId(value) {
        return services.advancedSettingsDomain.cssId(value);
      }

      function renderSettingChoiceOptions(choices, selectedValue) {
        return services.advancedSettingsDomain.renderSettingChoiceOptions(
          choices, selectedValue);
      }

      function fallbackSettingLabel(name) {
        return services.advancedSettingsDomain.fallbackSettingLabel(name);
      }

      function renderSettingField(field) {
        return services.advancedSettingsDomain.renderSettingField(field);
      }

      function renderSettingCostBadge(help) {
        return services.advancedSettingsDomain.renderSettingCostBadge(help);
      }

      function renderSettingHelp(field, help) {
        return services.advancedSettingsDomain.renderSettingHelp(field, help);
      }

      function renderSettingDemoSlot(field) {
        return services.advancedSettingsDomain.renderSettingDemoSlot(field);
      }

      async function showSettingDemo(name) {
        return services.advancedSettingsDomain.showSettingDemo(name);
      }

      function renderSettingChart(data) {
        return services.advancedSettingsDomain.renderSettingChart(data);
      }

      function renderSettingWarnings(help) {
        return services.advancedSettingsDomain.renderSettingWarnings(help);
      }

      function renderSettingProvenance(help) {
        return services.advancedSettingsDomain.renderSettingProvenance(help);
      }

      function settingProvenanceText(help) {
        return services.advancedSettingsDomain.settingProvenanceText(help);
      }

      function refreshSettingHelpBlocks() {
        return services.advancedSettingsDomain.refreshSettingHelpBlocks();
      }

      function clampSetting(input) {
        return services.advancedSettingsDomain.clampSetting(input);
      }

      function onSettingChange(event) {
        return services.advancedSettingsDomain.onSettingChange(event);
      }

      function refreshSettingRowHelp(name) {
        return services.advancedSettingsDomain.refreshSettingRowHelp(name);
      }

      function isSettingsGate(name) {
        return services.advancedSettingsDomain.isSettingsGate(name);
      }

      function scheduleSettingsHelpRefresh() {
        return services.advancedSettingsDomain.scheduleSettingsHelpRefresh();
      }

      function updateOverrideCount() {
        return services.advancedSettingsDomain.updateOverrideCount();
      }

      function renderResolvedSettings() {
        return services.advancedSettingsDomain.renderResolvedSettings();
      }

      return {
        composeAdvancedSettingsDomain,
        openAdvancedSettings,
        composeGenerationRecipesDomain,
        composeWorldRecipeDomain,
        orderRecipes,
        authoredRecipes,
        cleanRecipeName,
        readRecipes,
        writeRecipes,
        newRecipeId,
        currentRecipe,
        syncRecipeControls,
        validateRecipe,
        exportCurrentRecipe,
        setRecipeStatus,
        saveCurrentRecipe,
        rememberGenerationRecipe,
        nameGenerationRecipe,
        writeSettingsDraft,
        queueSettingsDraft,
        flushSettingsDraft,
        readSettingsDraft,
        forgetSettingsDraft,
        restoreSettingsDraft,
        setGenerationRecipeNote,
        adjustGeneratedRecipe,
        overridesAreSaved,
        confirmPresetChange,
        renderPresetOptions,
        restorePresetSelection,
        applyRecipe,
        collectSettingsOverrides,
        resetAllCreateInputs,
        leaveImportForGenerate,
        loadSettingsSchema,
        loadSettingsHelp,
        renderSettings,
        setupCelestialSettings,
        cssId,
        renderSettingChoiceOptions,
        fallbackSettingLabel,
        renderSettingField,
        renderSettingCostBadge,
        renderSettingHelp,
        renderSettingDemoSlot,
        showSettingDemo,
        renderSettingChart,
        renderSettingWarnings,
        renderSettingProvenance,
        settingProvenanceText,
        refreshSettingHelpBlocks,
        clampSetting,
        onSettingChange,
        refreshSettingRowHelp,
        isSettingsGate,
        scheduleSettingsHelpRefresh,
        updateOverrideCount,
        renderResolvedSettings,
      };
    }
    return { create };
}));
