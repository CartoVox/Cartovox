/* Application Startup initialization. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppStartup = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  function create(environment) {
    const { InteractionState, actions, elements, services, state } = environment;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function installLibraryProjectImport() {
      const button = document.getElementById('btn-import-project');
      const input = document.getElementById('project-backup-file');
      // The chooser must open in the click's user gesture. Loading the World
      // first both wastes work on cancellation and can consume that gesture.
      // The import itself -- busy label, upload, opening the world, failure
      // -- belongs to map-exports.js importProjectBackup; this only loads it.
      button?.addEventListener('click', () => { if (!button.disabled) input?.click(); });
      input?.addEventListener('change', async () => {
        if (!input.files?.[0]) return;
        try {
          await services.mapExportsDomain.ensure();
          await services.mapExportsDomain.importProjectBackup();
        } catch (error) {
          input.value = '';
          actions.announceInteraction('failed', t('Project backup was not imported'), error.message,
            t('No existing world was changed. Check the backup file and try again.'));
        }
      });
    }
    // Until startup knows whether it reopens the last world, the draft waits:
    // until it is restored nothing writes it, so that world's reset of the
    // sheet cannot overwrite it. Whichever of the two finishes last restores it.
    let startupSettled = false;
    let sheetBooted = false;

    /* Create's sheet, set up and restored as its scripts arrive (the
       `brief` group: app.js). It used to run here at every start, before the
       Library could paint; now it runs once the Library has painted and the
       page is idle, or sooner when Create, a world or anything else needs it.
       Its order is the order these ran in at startup. */
    async function bootCreateSheet() {
      await services.workspaceAssets.ready();
      actions.restoreCandidateWorkspace();
      actions.restoreGenerationPreferences();
      actions.setupTectonicDirector();
      actions.setupNationBrief();
      actions.setupCreatePresets();
      actions.setupCelestialSettings();
      actions.setupActions();
      services.worldRecipeDomain.init();
      actions.setupBriefComposer();
      actions.setupCandidateWorkspace();
      actions.setupCandidateResults();
      services.candidateViewDomain.init();
      services.candidateChoiceDomain.init();
      actions.setupCandidatePreview();
      actions.setupCreationChecklist();

      await actions.loadPresets();
      await actions.loadBriefStarters();
      await actions.loadSettingsSchema();

      /* Don't burn a dozen tectonics scans on every page load.

         Measured on a fast Apple Silicon Mac against this sandbox: a Quick search
         is 19.1s and a Thorough one 44-46s. So the last result set is restored
         instead, which makes every visit after the first open on real candidates
         at no cost. Only a genuinely first run is empty, and it cannot honestly be
         filled: sample pictures are not candidates -- they carry no seed to build
         and no score against this author's brief -- and spending 45s unasked is
         the thing this comment already refused. */
      if (elements.seedGrid && state.candidateWorlds.length) {
        actions.renderSeedGrid(state.candidateWorlds);
        actions.renderCompareGrid();
      } else if (elements.seedGrid) {
        /* What the old copy said was "choose your starting conditions, then find
           six strong matches" — instructions for controls already on screen, 40px
           above. It never said why the space was empty, what filling it costs, or
           that the answer is kept.

           It carries no action of its own. It used to offer a second "Find
           strong matches" under the real one, and with variations and filters
           beside them that was four next steps for an empty box (design audit,
           2026-10-02). Before there are results the search above is the one
           action here; variations and filters arrive with the results. */
        actions.renderSeedGrid([]);
        const emptyGrid = elements.seedGrid.firstElementChild;
        /* The shape of what a search returns -- twelve worlds, each with a map
           and a fit against the brief -- drawn as empty slots rather than sample
           pictures, which would be candidates that are not candidates. */
        emptyGrid?.insertAdjacentHTML?.('afterbegin',
          '<div class="candidate-ghosts" aria-hidden="true">'
          + Array.from({ length: 12 }, (_, i) => i + 1).map(n => '<span class="candidate-ghost">'
            + `<span class="candidate-ghost-map"><b>${String(n).padStart(2, '0')}</b></span>`
            + '<span class="candidate-ghost-fit"></span></span>').join('')
          + '</div>');
      }
      sheetBooted = true;
      if (startupSettled) await actions.restoreSettingsDraft();
      if (services.creationChecklistAsked) actions.loadCreationChecklist();
    }

    /* After the Library's first paint, when the page has a moment: the first
       open of Create then finds its sheet already restored. */
    function whenIdleAfterPaint() {
      return new Promise(resolve => {
        const later = window.requestIdleCallback
          || (callback => window.setTimeout(callback, 50));
        window.requestAnimationFrame(() => window.requestAnimationFrame(
          () => later(() => resolve(), { timeout: 1000 })));
      });
    }

    function installWorkspaceBoot() {
      services.workspaceAssets.register('brief', bootCreateSheet);
      document.addEventListener('DOMContentLoaded', async () => {
        document.addEventListener('click', async event => {
          /* Your fonts, from App settings, Manuscript's Style or the cover
             builder: its manager loads with Render Studio's art, so that is
             fetched first (author-fonts.js openDialog). */
          const fonts = event.target.closest?.('[data-open-author-fonts]');
          if (fonts) {
            event.preventDefault();
            await services.workspaceAssets.ensure('art');
            window.AtlasAuthorFonts?.openDialog?.(document, { confirm: actions.requestConfirmation });
            return;
          }
          const link = event.target.closest?.('a[href^="/scene-studio.html"], a[href^="/city-builder.html"]');
          if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.button) return;
          event.preventDefault();
          // The studio opens in its tab; this window, and everything open in it,
          // stays where it is. Nothing is left, so nothing has to be saved first.
          await actions.trackWork(() => services.embeddedPagesDomain.open(link.href),
            { control: link, notice: false });
        });
        actions.setWorldUIState('empty');
        InteractionState?.setupDisabledExplanations(document);
        actions.setupDelegatedActions();
        actions.setupWorkspaceNavigation();
        actions.setupPlanetClassification();
        actions.setupClimateLab();
        services.weatherYearDomain.init();
        actions.setupErosionLab();
        services.coastLabDomain.init();
        services.cataclysmLabDomain.init();
        actions.setupRenderStudio();
        actions.setupTesterReports();
        services.createRememberedDomain.init();
        actions.setupTravelLab();
        actions.setupCampaignStudio();
        actions.setupRegionalProjects();
        actions.setupChronicle();
        actions.setupManuscript();
        actions.setupWorldExploration();
        services.politicalLayersDomain.init();
        services.depositsDomain.init();
        actions.setupMapMeasurement();
        actions.setupCellInspector();
        services.dialogsDomain.init();
        actions.setupDesktopIntegration();
        actions.offerFirstRunTour();
        actions.setupPanZoom();
        actions.setupPlanetToggle();
        actions.setupWorkbenchToggles();
        actions.setupRightEdgeExclusion();
        actions.setupWorldPanelManager();
        actions.setupMapDetail();
        actions.setupLayerSwitcher();
        installLibraryProjectImport();
        actions.setupLandsBrowser();
        actions.setupCodexContent();
        actions.setupCodexBrowser();
        services.gazetteerDomain.init();
        actions.setupTrash();
        actions.setupGenerationRunner();
        actions.setupWorldDashboard();
        actions.setupImportWorkshop();
        services.importCandidatesDomain.init();
        actions.setupLoreEditor();
        actions.setupAtlasViewer();
        actions.setupGeologicHistory();

        // The Library is the first screen and stays blank until its list is
        // read; Create's sheet waits for it (bootCreateSheet).
        await actions.loadArchive();

        const sceneNavigation = new URLSearchParams(location.search);
        const sceneWorld = sceneNavigation.get('scene_world');
        // An old id of a world whose folder followed its name (a Scenes link,
        // an earlier visit) opens the world where it is now.
        const folders = window.AtlasWorldFolder;
        const remembered = sceneWorld || localStorage.getItem('fantasymap.activeWorldId');
        const priorWorldId = remembered && folders ? folders.current(remembered) : remembered;
        if (priorWorldId && state.savedWorlds.some(world =>
          world.id === priorWorldId && world.ready)) {
          // Quietly: it is opened for speed, and says nothing (no notice, no
          // bar, no failure) until the author chooses it (app-library.js).
          await actions.loadWorldIntoStudio(priorWorldId, { restoreTab: false, fresh: true, quiet: !sceneWorld });
        }
        // Last, deliberately: opening a prior world resets the sheet, so anything
        // restored before this point would be silently thrown away again. A
        // sheet still to load restores it as it loads.
        startupSettled = true;
        if (sheetBooted) await actions.restoreSettingsDraft();
        if (sceneWorld && state.activeWorldId === priorWorldId) {
          await actions.followSceneLink(sceneNavigation);
          for (const key of ['scene_world', 'scene_feature', 'scene_article', 'scene_page', 'scene_region', 'scene_create_region']) sceneNavigation.delete(key);
          history.replaceState(null, '', location.pathname + (sceneNavigation.size ? '?' + sceneNavigation : '') + location.hash);
        }
        // Ready means the sheet is restored too, as it always did.
        await whenIdleAfterPaint();
        // The tooltip layer (ui-hints.js, the `hints` group): nobody hovers
        // before the Library paints, so it is fetched in this same idle
        // moment, before the focus switch and Create's sheet.
        await services.workspaceAssets.ensure('hints').then(() => null, () => null);
        // The top bar's workspace focus (focus-switch.js), beside the chip.
        await services.workspaceAssets.ensure('focus-switch')
          .then(() => window.AtlasFocusSwitch?.mount(), () => null);
        await services.workspaceAssets.ensure('brief');
        // Create's route controller follows in the same idle moment, so the
        // sheet's way in is settled (not left "loading") before anyone opens
        // Create; the Library has already painted.
        await services.workspaceAssets.ensure('create');
        // Settled: read once by anything that loads after the event
        // (usage.js), so nothing has to poll for it.
        window.__cartovoxSettledAt = performance.now();
        window.__cartovoxSettled = true;
        window.dispatchEvent(new Event('atlas:ready'));
        // A reopened world already warms its catalogue. For a fresh Library
        // launch, prepare just the first available card after startup settles.
        if (!state.activeWorldId) {
          const card = state.savedWorlds.find(world => world.ready && !world.archived && !world.region_world?.built);
          if (card) void whenIdleAfterPaint().then(() => {
            if (!state.activeWorldId) return window.fetch(`/api/worlds/${encodeURIComponent(card.id)}/maps?part=warm`,
              {priority: 'low', cache: 'no-store'});
          }).catch(() => {});
        }
      });
    }

    function installAdvancedSettingsActions() {
      document.addEventListener('DOMContentLoaded', () => {
        const btnReset = document.getElementById('btn-settings-reset');
        const btnSaveRecipe = document.getElementById('btn-settings-save-recipe');
        document.getElementById('btn-reset-create-defaults')
          ?.addEventListener('click', actions.resetAllCreateInputs);
        window.addEventListener?.('atlas:preferences-changed', (event) => {
          if (event.detail?.resetAll) actions.resetAllCreateInputs({ confirmed: true, undo: false });
        });
        if (btnReset) {
          btnReset.addEventListener('click', async () => {
            // Tuning 288 inputs is half an hour of work and this throws all of it
            // away, so it asks first — and says how much there is to lose, because
            // "are you sure" without a number is a dialog people learn to dismiss.
            const count = Object.keys(actions.collectSettingsOverrides()).length;
            if (count && !await actions.requestConfirmation({
              eyebrow: 'Advanced settings',
              title: count === 1 ? t('Discard 1 changed setting?') : t('Discard {count} changed settings?', { count }),
              description: t('Everything returns to the starting values from your land shape, planet and description choices. Save these as a recipe first if you want them back later.'),
              confirmLabel: 'Discard changes',
            })) return;
            // Undo can bring the values back; an imported map it cannot, so a
            // reset that drops one starts the sheet's history afresh instead.
            if (!state.terrainImportUpload) services.advancedSettingsDomain.noteChange(t('returning to the starting values'));
            state.settingsValues = Object.assign({}, state.settingsBaseline);
            actions.clearTerrainImport();
            actions.renderSettings();
            actions.setRecipeStatus(count ? t('Back to the starting values.') : '');
          });
        }
        if (btnSaveRecipe) {
          btnSaveRecipe.addEventListener('click', () => actions.saveCurrentRecipe());
        }
        const btnExport = document.getElementById('btn-settings-export-recipe');
        if (btnExport) btnExport.addEventListener('click', () => actions.exportCurrentRecipe());
        const recipeFile = document.getElementById('settings-recipe-file');
        document.getElementById('btn-settings-import-recipe')
          ?.addEventListener('click', () => recipeFile?.click());
        if (recipeFile) {
          recipeFile.addEventListener('change', event => {
            const file = event.target.files && event.target.files[0];
            event.target.value = '';
            if (!file) return;
            if (file.size > services.generationRecipesDomain.maxRecipeBytes) {
              actions.setRecipeStatus(t('That file is larger than the {size} MB a recipe may be.', {
                size: Math.round(services.generationRecipesDomain.maxRecipeBytes / 1024 / 1024) }));
              return;
            }
            const reader = new FileReader();
            reader.onerror = () => actions.setRecipeStatus(t('That file could not be read.'));
            reader.onload = async () => {
              // Parsed as data, then confirmed, inside the recipe domain: a world
              // recipe and an older settings-only file take different roads to
              // the same list. Choosing a file never changes the sheet on its own.
              await services.generationRecipesDomain.importRecipeText(
                String(reader.result), file.name);
            };
            reader.readAsText(file);
          });
        }
        const btnDeleteRecipe = document.getElementById('btn-settings-delete-recipe');
        if (btnDeleteRecipe) {
          btnDeleteRecipe.addEventListener('click', async () => {
            const recipe = actions.currentRecipe();
            if (!recipe) return;
            if (!await actions.requestConfirmation({
              eyebrow: 'Saved recipe',
              title: t('Delete "{name}"?', { name: recipe.name }),
              description: t('The settings stay on the sheet; only the saved recipe goes. No world is affected.'),
              confirmLabel: 'Delete recipe',
            })) return;
            actions.writeRecipes(actions.readRecipes().filter(entry => entry.id !== recipe.id));
            actions.renderPresetOptions();
            // Fall back to the shape the deleted recipe was built on, through the
            // one owner of that state rather than past it.
            actions.syncPresetUI(recipe.preset);
            actions.syncRecipeControls();
            actions.setRecipeStatus(t('Deleted "{name}". Its settings are still here.', { name: recipe.name }));
          });
        }
      });
    }

    function installCreateBoot() {
      document.addEventListener('DOMContentLoaded', () => {
        actions.installCreateChoices();
        actions.setupCapabilityTour();
        actions.loadCreateCatalogue();
        actions.setupGenerationDock();
        actions.setupMapResolutionBadge();
      });
    }
    return { installWorkspaceBoot, installAdvancedSettingsActions, installCreateBoot };
  }
  return { create };
}));
