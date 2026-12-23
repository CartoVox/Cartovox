/* Application create-routing composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCreateRouting = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;

    function create(environment) {
      const { actions, services, state } = environment;

      function composeCreateRoutingDomain() {
        return window.AtlasCreateRouting.create({
          document,
          state,
          route: services.createRoute,
          storage: localStorage,
          workflow: window.AtlasCreateWorkflow,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          leaveImportDraft: () => actions.leaveImportForGenerate(),
          Event: window.Event,
          window,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          collectBrief: actions.collectBrief,
          updateOverrideCount: actions.updateOverrideCount,
          renderCapabilityTour: actions.renderCapabilityTour,
          syncGenerationAction: actions.syncGenerationAction,
          loadSettingsSchema: actions.loadSettingsSchema,
          renderCreateContractInputs: actions.renderCreateContractInputs,
          loadCreationChecklist: actions.loadCreationChecklist,
          switchTab: actions.switchTab,
          revealControl: actions.revealControl,
          claimCreateNextAction: (next, resolved) =>
            window.AtlasCreateWorkspaceController?.claimNextAction?.(next, resolved) === true,
        });
      }

      function clearTerrainImport() {
        return services.importWorkshopDomain.clearTerrainImport();
      }

      function createRouteElements() {
        return services.createRoutingDomain.createRouteElements();
      }

      function clearDomesticationIntent() {
        return services.createRoutingDomain.clearDomesticationIntent();
      }

      function reconcileDomesticationIntent() {
        return services.createRoutingDomain.reconcileDomesticationIntent();
      }

      function setCreateRouteSurface(mode, resolved = null) {
        return services.createRoutingDomain.setCreateRouteSurface(mode, resolved);
      }

      function readSavedRoute() {
        return services.createRoutingDomain.readSavedRoute();
      }

      function saveRoute(value) {
        return services.createRoutingDomain.saveRoute(value);
      }

      async function loadCreateRoute() {
        return services.createRoutingDomain.loadCreateRoute();
      }

      function renderCreateRoute() {
        return services.createRoutingDomain.renderCreateRoute();
      }

      async function applyCreateRoute(options = {}) {
        return services.createRoutingDomain.applyCreateRoute(options);
      }

      async function answerCreateRoute(path, purpose, options = {}) {
        if (!path) return null;
        await services.createRoutingDomain.ensure();
        services.createRoute.path = String(path);
        services.createRoute.purpose = purpose == null ? null : String(purpose);
        services.createRoute.stage = 'path';
        return services.createRoutingDomain.applyCreateRoute(options);
      }

      function renderSkippedRoute() {
        return services.createRoutingDomain.renderSkippedRoute();
      }

      function openCreateRouteChooser(...args) {
        return services.createRoutingDomain.openCreateRouteChooser(...args);
      }

      function skipCreateRoute() {
        return services.createRoutingDomain.skipCreateRoute();
      }

      function carryCreateChoice(choice, attempt = 0) {
        const path = String(choice || '');
        if (!path) return false;
        const route = services.createRoutingDomain.route;
        if (route.surfaceMode === 'loading' && attempt < 40) {
          window.setTimeout(() => carryCreateChoice(path, attempt + 1), 100);
          return true;
        }
        if (path === 'earth') {
          // Real Earth's card opens on the start page, over its choices.
          openCreateRouteChooser();
          const earth = document.getElementById('create-start-earth');
          if (earth?.getAttribute('aria-expanded') !== 'true') earth?.click();
          return true;
        }
        const workspace = window.AtlasCreateWorkspaceController;
        const purpose = workspace?.knownPurpose?.() || '';
        if (!purpose && route.surfaceMode === 'asking') {
          if (route.stage === 'purpose' && route.path === path) return true;
          if (route.stage === 'purpose') {
            Object.assign(route, window.AtlasCreateWorkflow.backRoute(route));
          }
          return services.createRoutingDomain.chooseRoute(path);
        }
        if (path === 'generate' && workspace?.startAtFirstStep) {
          return workspace.startAtFirstStep();
        }
        if (workspace?.chooseSegment) {
          workspace.chooseSegment(path);
          return true;
        }
        return services.createRoutingDomain.chooseRoute(path);
      }

      function setupCreateRoute() {
        return services.createRoutingDomain.setupCreateRoute();
      }

      function installCreateChoices() {
        // Start cards dispatch before the workspace's scripts have arrived.
        document.addEventListener('atlas:create-choice', event => {
          const choice = event.detail?.choice;
          services.createRoutingDomain.ensure()
            .then(() => {
              actions.clearWorkspaceFailure?.('explorer');
              return carryCreateChoice(choice);
            })
            .catch(error => actions.announceWorkspaceFailure(error, 'explorer'));
        });
      }

      async function loadCreateCatalogue() {
        // Help uses the task catalogue even when Create has never opened.
        // Reading that data does not need Create's controller or controls.
        try {
          const response = await window.fetch('/api/workflows');
          services.createRoute.catalog = await response.json();
          actions.renderCapabilityTour?.();
        } catch (_error) {
          // Opening Create retries the catalogue through its loading state.
        }
      }

      return {
        composeCreateRoutingDomain,
        clearTerrainImport,
        createRouteElements,
        clearDomesticationIntent,
        reconcileDomesticationIntent,
        setCreateRouteSurface,
        readSavedRoute,
        saveRoute,
        loadCreateRoute,
        renderCreateRoute,
        applyCreateRoute,
        answerCreateRoute,
        renderSkippedRoute,
        openCreateRouteChooser,
        skipCreateRoute,
        carryCreateChoice,
        setupCreateRoute,
        installCreateChoices,
        loadCreateCatalogue,
      };
    }
    return { create };
}));
