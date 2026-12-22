/* Application campaign composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppCampaign = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { Formatting, actions, services, state } = environment;

      function composeTravelDomain() {
        return window.AtlasTravel.create({
          writeScene:(place, journey) => services.manuscriptHandoffDomain.open(place, journey),
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          displayUnit: actions.displayUnit,
          saveToCampaign: () => saveTravelRouteToCampaign(),
        });
      }

      function composeCampaignDomain() {
        return window.AtlasCampaign.create({
          document,
          annotations: window.AtlasMapAnnotations,
          state,
          journeySaved: result => services.travelDomain.acceptJourney(result),
          fetch: (...args) => window.fetch(...args),
          storage: localStorage,
          dateStamp: value => Formatting.dateStamp(value),
          escapeHtml: actions.escapeHtml,
          mapViewUrl: actions.mapViewUrl,
          journeyBookmark: () => services.travelDomain.journeyBookmark(),
          assumedLines: result => services.travelDomain.assumedLines(result),
          // A journey saved from Travel, planned again there as it was.
          openJourney: journey => {
            state.travelInclude = [journey.from, journey.to].filter(Boolean);
            actions.switchTab('travel');
            return services.travelDomain.showJourney(journey);
          },
          travelSvgGeometry: coordinates => services.travelDomain.svgGeometry(coordinates),
          displayUnit: actions.displayUnit,
          requestTextInput: actions.requestTextInput,
          requestConfirmation: actions.requestConfirmation,
          switchTab: actions.switchTab,
          // A journey a player proposed and the game master accepted.
          planJourney: async (from, to) => {
            state.travelInclude = [...new Set([...(state.travelInclude || []), from, to].filter(Boolean))];
            actions.switchTab('travel');
            if (from) await services.travelDomain.planJourney(from, 'from');
            return services.travelDomain.planJourney(to, 'to');
          },
          loadRegionAt: actions.loadRegionAt,
          regionImageUrl: actions.regionImageUrl,
          // The player atlas is drawn as a background job, followed like the atlas.
          startJob: (worldId, options) => services.generationRunnerDomain.attach(worldId, options),
        });
      }

      function composeCampaignTableDomain() {
        return window.AtlasCampaignTable.create({
          document,
          state,
          annotations: window.AtlasMapAnnotations,
          campaign: services.campaignDomain,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
          openSpecies: id => actions.openGazetteerEntry(`species:${id}`),
        });
      }

      // A region world's region as the campaign's table (campaign-region.js).
      function composeCampaignRegionDomain() {
        return window.AtlasCampaignRegion.create({
          document,
          state,
          campaign: services.campaignDomain,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          openTabletop: options => window.CartoVoxTabletop.open(options),
        });
      }

      // The campaign board: its links open where the linked thing lives.
      function composeCampaignBoardDomain() {
        return window.AtlasCampaignBoard.create({
          document,
          state,
          campaign: services.campaignDomain,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
          open: {
            gazetteer: id => services.gazetteerDomain.show(id),
            map: (latitude, longitude, label) => actions.focusWorldMapCoordinate(
              latitude, longitude, 'relief', false, { label, glyph: '◆' }),
            loreFeature: id => actions.openLoreFeature(id),
            chronicleEvent: async (id, branch) => {
              const worldId = state.activeWorldId;
              await services.workspaceAssets.ensure('chronicle');
              if (state.activeWorldId !== worldId) return false;
              const opened = await services.chronicleDomain.openEvent(id, branch);
              if (opened && state.activeWorldId === worldId) await actions.switchTab('chronicle');
              return opened;
            },
            scene: async scene => {
              const worldId = state.activeWorldId;
              await services.workspaceAssets.ensure('manuscript');
              if (state.activeWorldId !== worldId || !await services.manuscriptDomain.flush()) return false;
              if (!await services.manuscriptDomain.load({ force: true }) || state.activeWorldId !== worldId) return false;
              if (!await services.manuscriptDomain.openChapter(scene.book, scene.chapter) || state.activeWorldId !== worldId) return false;
              if (!services.manuscriptDomain.selectScene(scene.scene, { reveal: true })) {
                throw new Error(t('This manuscript scene is no longer in the book. Remove the link, or link the scene again.'));
              }
              await actions.switchTab('manuscript');
              return true;
            },
          },
        });
      }

      // The battle simulator: its forces are the campaign's saved ones.
      function composeCampaignBattleDomain() {
        return window.AtlasCampaignBattle.create({
          document,
          state,
          campaign: services.campaignDomain,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
        });
      }

      // The war animator: a campaign's war played on its map and exported.
      function composeCampaignWarDomain() {
        return window.AtlasCampaignWar.create({
          document,
          state,
          campaign: services.campaignDomain,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          requestConfirmation: actions.requestConfirmation,
        });
      }

      function composeRegionalProjectsDomain() {
        return window.AtlasRegionalProjects.create({
          document,
          annotations: window.AtlasMapAnnotations,
          state,
          fetch: (...args) => window.fetch(...args),
          storage: localStorage,
          escapeHtml: actions.escapeHtml,
          skippedRecordNote,
          requestTextInput: actions.requestTextInput,
          requestConfirmation: actions.requestConfirmation,
          switchTab: actions.switchTab,
          openLoreFeature: actions.openLoreFeature,
          // Regional maps place and show hotspots through the World map's module.
          hotspots: () => services.worldHotspotsDomain,
        });
      }

      function travelElements() {
        return services.travelDomain.elements();
      }

      function resetTravelLab() {
        return services.travelDomain.reset();
      }

      function placeOption(place) {
        return services.travelDomain.placeOption(place);
      }

      function refreshTravelModes() {
        return services.travelDomain.refreshModes();
      }

      async function loadTravelLab(options = {}) {
        return services.travelDomain.load(options);
      }

      function travelSvgGeometry(coordinates) {
        return services.travelDomain.svgGeometry(coordinates);
      }

      function renderTravelRouteGeometry(route, colour = null) {
        return services.travelDomain.renderGeometry(route, colour);
      }

      function travelElevationChart(profile) {
        return services.travelDomain.elevationChart(profile);
      }

      async function showTravelRouteChoice(index) {
        return services.travelDomain.showRouteChoice(index);
      }

      function renderTravelRoute(result) {
        return services.travelDomain.render(result);
      }

      async function solveTravelRoute() {
        return services.travelDomain.solve();
      }

      function setupTravelLab() {
        return services.travelDomain.init();
      }

      function skippedRecordNote(payload) {
        return services.campaignDomain.skippedRecordNote(payload);
      }

      function activeCampaign() {
        return services.campaignDomain.active();
      }

      async function loadCampaigns(options = {}) {
        return services.campaignDomain.load(options);
      }

      function renderCampaignLinks(campaign) {
        return services.campaignDomain.renderLinks(campaign);
      }

      function setCampaignPlayerMode(enabled, options = {}) {
        return services.campaignDomain.setPlayerMode(enabled, options);
      }

      function restorePlayerMode() {
        return services.campaignDomain.restorePlayerMode();
      }

      async function saveTravelRouteToCampaign() {
        return services.campaignDomain.saveTravelRoute();
      }

      async function saveActiveRegionToCampaign() {
        return services.campaignDomain.saveActiveRegion();
      }

      function setupCampaignStudio() {
        return services.campaignDomain.init();
      }

      function activeRegionalProject() {
        return services.regionalProjectsDomain.active();
      }

      async function loadRegionalProjects(options = {}) {
        return services.regionalProjectsDomain.load(options);
      }

      async function createRegionalProjectFromLens() {
        return services.regionalProjectsDomain.createFromLens();
      }

      function setupRegionalProjects() {
        return services.regionalProjectsDomain.init();
      }

      return {
        composeTravelDomain,
        composeCampaignDomain,
        composeCampaignTableDomain,
        composeCampaignBoardDomain,
        composeCampaignRegionDomain,
        composeCampaignBattleDomain,
        composeCampaignWarDomain,
        composeRegionalProjectsDomain,
        travelElements,
        resetTravelLab,
        placeOption,
        refreshTravelModes,
        loadTravelLab,
        travelSvgGeometry,
        renderTravelRouteGeometry,
        travelElevationChart,
        showTravelRouteChoice,
        renderTravelRoute,
        solveTravelRoute,
        setupTravelLab,
        skippedRecordNote,
        activeCampaign,
        loadCampaigns,
        renderCampaignLinks,
        setCampaignPlayerMode,
        restorePlayerMode,
        saveTravelRouteToCampaign,
        saveActiveRegionToCampaign,
        setupCampaignStudio,
        activeRegionalProject,
        loadRegionalProjects,
        createRegionalProjectFromLens,
        setupRegionalProjects,
      };
    }
    return { create };
}));
