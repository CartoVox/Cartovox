/* Application world-exploration composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppWorldExploration = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    function create(environment) {
      const { actions, elements, services, state } = environment;

      function composeWorldExplorationDomain() {
        const moveLabel = feature => window.AtlasInterfaceLanguage.t('Move {name}', { name: feature.name });
        const canUndoPower = feature => services.loreEditorDomain.history().undo.at(-1) === moveLabel(feature);
        return window.AtlasWorldExploration.create({
          // A realm's or division's own child map, from its name on the map.
          openRegionChildMap: (id, name, control) => services.regionalProjectsDomain.openRegion(id, name, control),
          openImportedNote: (batch,page) => services.loreImportDomain.openMappedNote(batch,page),
          // A volcano, cave or coastal landform opens its gazetteer dossier.
          openGazetteer: id => services.gazetteerDomain.show(id),
          // A map name that is a realm or capital opens its gazetteer page.
          openGazetteerName: title => services.gazetteerDomain.showName(title),
          // A town or place of power written about in the drawer on the map.
          canWriteAbout: feature => Boolean(window.AtlasPlaceCanon.target(feature, state.activeWorldData?.lore)),
          writeAbout: feature => services.placeCanonDomain.show(feature),
          editPower: async feature => {
            await actions.switchTab('dossier');
            actions.openDescribeSheet({ bucket: 'places_of_power', id: feature.power_id.replace(/^P/, 'poi_'),
              from: { view: 'places_of_power', label: window.AtlasInterfaceLanguage.t('Places of power') } });
          },
          movePower: async (feature, point, worldId) => {
            const Helpers = window.AtlasHelpers;
            const result = await Helpers.updateLoreOverrides({ fetch: (...args) => window.fetch(...args),
              label: moveLabel(feature) }, worldId, overrides => {
              const places = overrides.places_of_power || (overrides.places_of_power = {});
              const key = places[feature.power_id] ? feature.power_id : feature.power_id.replace(/^P/, 'poi_');
              places[key] = { ...places[key], map_position: [point.lon, point.lat] };
            });
            if (state.activeWorldId !== worldId || !result) return;
            Helpers.adoptLoreOverrides(state, worldId, result);
            Helpers.adoptWorldLore(state.activeWorldData, result);
            await services.worldExplorationDomain.load({ force: true });
          },
          canUndoPower,
          undoPower: async feature => {
            if (!canUndoPower(feature) || !await services.loreEditorDomain.undo()) return false;
            await services.worldExplorationDomain.load({ force: true });
            return true;
          },
          openHotspot: (target, available) => services.worldHotspotsDomain.open(target, available),
          editHotspot: id => services.worldHotspotsDomain.edit(id),
          hotspotPlacing: () => services.worldHotspotsDomain.isArmed() && services.worldHotspotsDomain.armedFor() === null,
          document,
          state,
          elements,
          storage: localStorage,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          displayUnit: actions.displayUnit,
          currentUnits: () => window.AtlasUnits?.current() || 'metric',
          currentMapView: actions.currentMapView,
          currentGeoFrame: actions.currentGeoFrame,
          mapGeometry: window.AtlasMapGeometry,
          syncMapMeasurementOverlay: actions.syncMapMeasurementOverlay,
          renderPoliticalLayers: () => services.politicalLayersDomain?.render?.(),
          syncEditorOverlay: () => {
            // Placed at the next frame while the Sculptor is closed
            // (editor.js placePreviewOverlay).
            const editor = window.mapEditor;
            const synced = editor?.placePreviewOverlay
              ? editor.placePreviewOverlay() : editor?.syncPreviewOverlay();
            services.nationsPanel?.sync?.();
            services.regionsPanel?.sync?.();
            return synced;
          },
          // In Sculpt the landmarks stay on the map as the Sculptor's targets.
          sculptLandmarks: () => Boolean(window.mapEditor?.landmarksVisible?.()),
          sculptActivate: featureId => Boolean(window.mapEditor?.activateLandmark?.(featureId)),
          decorateOverlay: svg => window.mapEditor?.decorateLandmarks?.(svg),
          claimWorldPanel: actions.claimWorldPanel,
          selectMapView: actions.selectMapView,
          setMapMeasureEnabled: actions.setMapMeasureEnabled,
          cancelAtlasRectangle: () => services.atlasPlateBrowserDomain?.cancelRectangle?.(),
          defaultMapMouseHint: actions.defaultMapMouseHint,
          switchTab: actions.switchTab,
          renderActiveCodexView: actions.renderActiveCodexView,
          saveActiveRegionToCampaign: actions.saveActiveRegionToCampaign,
          createRegionalProjectFromLens: actions.createRegionalProjectFromLens,
          createOption: (text, value) => new Option(text, value),
          logWarn: (...args) => console.warn(...args),
        });
      }

      function composeDepositsDomain() {
        return window.AtlasDeposits.create({
          document,
          state,
          storage: localStorage,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          mapGeometry: window.AtlasMapGeometry,
          currentGeoFrame: actions.currentGeoFrame,
          currentMapView: actions.currentMapView,
          claimWorldPanel: actions.claimWorldPanel,
          displayDistance: km => actions.displayUnit('distance-km', km, 0),
          focusCoordinate: (lat, lon) => actions.focusWorldMapCoordinate(
            lat, lon, state.activeLayer || 'relief', false),
          measureFrom: (lat, lon) => {
            actions.setMapMeasureEnabled(false);
            actions.setMapMeasureEnabled(true);
            actions.addMapMeasurePoint({ lat: Number(lat), lon: Number(lon) });
          },
          inspectCell: (lat, lon, label) => actions.inspectMapCell(
            lat, lon, { selectionLabel: label, focusSection: 'cell-section-resources' }),
          // The author's deposit edits (deposit-editor.js): a mine's
          // landmark, a market's goods and the map's words follow them.
          announce: (kind, text) => actions.announceInteraction(kind, text),
          hint: text => {
            if (elements.mapMouseCoords) elements.mapMouseCoords.textContent = text || actions.defaultMapMouseHint();
          },
          changed: () => {
            state.loreMapData = null;
            actions.renderLoreOverlay();
            actions.loadWorldExploration({ force: true });
          },
        });
      }

      function composePoliticalLayersDomain() {
        return window.AtlasPoliticalLayers.create({
          document,
          state,
          escapeHtml: actions.escapeHtml,
          load: () => loadWorldExploration(),
          enabled: () => services.worldExplorationDomain.overlayEnabled(),
          categories: () => services.worldExplorationDomain.overlayCategories(),
          setLayer: (id, on) => services.worldExplorationDomain.setCategory(id, on),
          openHierarchy: () => actions.openPoliticalDivisions(),
        });
      }

      function composeWorldHotspotsDomain() {
        return window.AtlasWorldHotspots.create({
          document,
          state,
          refreshOverlay: async () => {
            await services.worldExplorationDomain.load({ force: true });
            services.worldExplorationDomain.render();
            services.worldExplorationDomain.refreshVisibility();
            services.regionalProjectsDomain.renderMap();
          },
          // An outline being drawn is shown on the map it is drawn on.
          redraw: map => (map ? services.regionalProjectsDomain.renderMap() : services.worldExplorationDomain.render()),
          placingChanged: () => {
            services.worldExplorationDomain.refreshVisibility();
            services.regionalProjectsDomain.renderMap();
          },
          showCard: () => {
            actions.claimWorldPanel('lore-feature-card');
            elements.cellInspector?.classList.add('hidden');
            elements.loreFeatureCard?.classList.remove('hidden');
          },
          closeCard: () => services.worldExplorationDomain.closeFeature(),
          announce: (kind, text) => actions.announceInteraction(kind, text),
          hint: text => {
            if (elements.mapMouseCoords) elements.mapMouseCoords.textContent = text || actions.defaultMapMouseHint();
          },
          navigate: url => services.embeddedPagesDomain.navigate(url),
          // A Compendium page opens where pages are read: the Write workspace's world panel.
          openArticle: async target => {
            await actions.switchTab('manuscript');
            return services.manuscriptDomain.openLinkTarget(target.path || target.title, { reveal: true });
          },
          openChapter: async (book, chapter) => {
            await actions.switchTab('manuscript');
            return services.manuscriptDomain.openChapter(book, chapter);
          },
        });
      }

      function composeAtlasPlateBrowserDomain() {
        return window.AtlasPlateBrowser.create({
          defaultMapMouseHint: actions.defaultMapMouseHint,
          prepareRectangle:()=>{
            actions.setRegionLensArmed(false);actions.setClimateExplainArmed(false);actions.setMapMeasureEnabled(false);
            actions.hideWorldPanel('region-explorer', {persist:false});
            actions.hideWorldPanel('cell-inspector', {persist:false});
          },
          document,
          window,
          state,
          elements,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          pollGenerationLogs: actions.pollGenerationLogs,
          setGenerationCancellationAvailable: actions.setGenerationCancellationAvailable,
          presentJob: job => services.generationRunnerDomain.presentJob(job),
          refreshWorldData: actions.refreshWorldData,
          announceInteraction: actions.announceInteraction,
          loadMapCatalog: actions.loadMapCatalog,
          renderLoreOverlay,
          saveLoreOverlayChoices,
          switchTab: actions.switchTab,
          selectMapView: actions.selectMapView,
          logError: (...args) => console.error(...args),
        });
      }

      function saveLoreOverlayChoices() {
        return services.worldExplorationDomain.saveChoices();
      }

      function refreshLoreOverlayVisibility() {
        const result = services.worldExplorationDomain.refreshVisibility();
        services.politicalLayersDomain?.render?.();
        return result;
      }

      function renderLoreOverlay() {
        return services.worldExplorationDomain.render();
      }

      function syncLoreOverlay() {
        return services.worldExplorationDomain.syncLore();
      }

      function syncMapOverlays() {
        return window.AtlasMapGeometry.withLayoutBatch(() => {
          const result = services.worldExplorationDomain.syncAll();
          services.depositsDomain.sync();
          return result;
        });
      }

      function closeLoreFeature() {
        return services.worldExplorationDomain.closeFeature();
      }

      function openLoreFeature(featureId) {
        return services.worldExplorationDomain.openFeature(featureId);
      }

      function setLoreOverlayEnabled(enabled) {
        return services.worldExplorationDomain.setLoreEnabled(enabled);
      }

      function setRegionLensArmed(armed) {
        return services.worldExplorationDomain.setRegionArmed(armed);
      }

      function setClimateExplainArmed(armed) {
        return services.worldExplorationDomain.setClimateArmed(armed);
      }

      function regionImageUrl(region, view = null) {
        return services.worldExplorationDomain.regionImageUrl(region, view);
      }

      function renderLensSummary(region) {
        return services.worldExplorationDomain.renderRegion(region);
      }

      async function loadRegionAt(lat, lon, radius = null, title = null) {
        return services.worldExplorationDomain.loadRegion(lat, lon, radius, title);
      }

      function renderRegionCatalog() {
        return services.worldExplorationDomain.renderRegionCatalog();
      }

      async function loadWorldExploration(options = {}) {
        return services.worldExplorationDomain.load(options);
      }

      function setupWorldExploration() {
        return services.worldExplorationDomain.init();
      }

      async function loadAtlasPlates() {
        return services.atlasPlateBrowserDomain.load();
      }

      function refreshAtlasLabels() {
        return services.atlasPlateBrowserDomain.refreshLabels();
      }

      function fitAtlasPlate() {
        return services.atlasPlateBrowserDomain.fit();
      }

      function relayoutAtlasPlate() {
        return services.atlasPlateBrowserDomain.relayout();
      }

      function setupAtlasViewer() {
        return services.atlasPlateBrowserDomain.init();
      }

      return {
        composeWorldExplorationDomain,
        composeDepositsDomain,
        composePoliticalLayersDomain,
        composeWorldHotspotsDomain,
        composeAtlasPlateBrowserDomain,
        saveLoreOverlayChoices,
        refreshLoreOverlayVisibility,
        renderLoreOverlay,
        syncLoreOverlay,
        syncMapOverlays,
        closeLoreFeature,
        openLoreFeature,
        setLoreOverlayEnabled,
        setRegionLensArmed,
        setClimateExplainArmed,
        regionImageUrl,
        renderLensSummary,
        loadRegionAt,
        renderRegionCatalog,
        loadWorldExploration,
        setupWorldExploration,
        loadAtlasPlates,
        refreshAtlasLabels,
        fitAtlasPlate,
        relayoutAtlasPlate,
        setupAtlasViewer,
      };
    }
    return { create };
}));
