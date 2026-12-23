/* Application world-maps composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppWorldMaps = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { BEST_MAP_DRAWING_KEY_PREFIX, Formatting, InteractionState, actions, elements, services, state } = environment;

      function composeMapDetailDomain() {
        return window.AtlasMapDetail.create({
          document,
          body: document.body,
          state,
          storage: localStorage,
          interactionState: InteractionState,
          mapDensity: window.AtlasMapDensity,
          mapWorkspace: window.AtlasMapWorkspace,
          mapTiles: window.AtlasMapTiles,
          mapGeometry: window.AtlasMapGeometry,
          projection: window.AtlasMapProjection,
          fetch: (...args) => window.fetch(...args),
          URL: window.URL,
          AbortController: window.AbortController,
          units: window.AtlasUnits,
          Image: window.Image,
          bestDrawingKeyPrefix: BEST_MAP_DRAWING_KEY_PREFIX,
          elements: {
            activeMapImg: elements.activeMapImg,
            mapResolutionBadge: elements.mapResolutionBadge,
            mapResolutionSummary: elements.mapResolutionSummary,
            mapResolutionExplanation: elements.mapResolutionExplanation,
            mapDetailControl: elements.mapDetailControl,
            mapDetailSelect: elements.mapDetailSelect,
            mapDetailStatus: elements.mapDetailStatus,
            btnOpenCurrentMap: elements.btnOpenCurrentMap,
            btnDownloadCurrentMap: elements.btnDownloadCurrentMap,
          },
          currentMapView,
          mapViewUrl,
          dynamicMapFilter,
          setMapActionLink,
          devicePixelRatio: () => window.devicePixelRatio || 1,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
        });
      }

      function composeMapLegendDomain() {
        return window.AtlasMapLegend.create({
          element: elements.mapLayerLegend,
          worldId: () => state.activeWorldId,
          units: window.AtlasUnits,
          displayUnitNumber: actions.displayUnitNumber,
          escapeHtml: actions.escapeHtml,
          dynamicMapFilter,
          mapClassesAreCollapsed,
          mapSeason: view => services.mapCatalogDomain?.mapSeason?.(view),
          canMakeBiome: () => Boolean(state.activeWorldId && !state.activeWorldData?.flat_world),
        });
      }

      function composeSurfaceDepthDomain() {
        return window.AtlasSurfaceDepth.create({
          document,
          window,
          switchTab: tab => actions.switchTab(tab),
          selectMapView: id => selectMapView(id),
          preferences: () => window.atlasAppSettings,
          onChange: () => {
            try { services.mapCatalogDomain?.renderMapCatalog?.(); }
            catch (_error) { /* depth applies even before the catalog exists */ }
          },
        });
      }

      function composeMapCatalogDomain() {
        return window.AtlasMapCatalog.create({
          captureMapCamera: () => services.mapInteractionsDomain?.captureCamera?.(),
          restoreMapCamera: camera => services.mapInteractionsDomain?.restoreCamera?.(camera),
          document,
          window,
          state,
          surfaceDepth: services.surfaceDepthDomain,
          pauseMapDrawing: () => services.mapDetailDomain?.pause?.(),
          storage: localStorage,
          sessionStorage,
          fetch: (...args) => window.fetch(...args),
          mapWorkspace: window.AtlasMapWorkspace,
          interactionState: InteractionState,
          escapeHtml: actions.escapeHtml,
          openBiomeEditor: signature => services.climateLabDomain.openBiomeEditor(signature),
          rebuildForSignatureEdit: (...args) => services.climateLabDomain.rebuildForSignatureEdit(...args),
          openSpeciesEditor: (action, key, options) =>
            services.speciesEditorDomain?.open?.(action, key, options),
          refreshMarketLore: () => {
            state.loreMapData = null;
            actions.renderLoreOverlay();
            actions.loadWorldExploration({ force: true });
          },
          announce: (kind, title, detail, recovery) => actions.announceInteraction(kind, title, detail, recovery),
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          URL: window.URL,
          origin: window.location.origin,
          elements: {
            layerBar: elements.layerBar,
            layerScrollPrev: elements.layerScrollPrev,
            layerScrollNext: elements.layerScrollNext,
            mapCategoryBar: elements.mapCategoryBar,
            mapEvidenceFilter: elements.mapEvidenceFilter,
            activeMapEvidence: elements.activeMapEvidence,
            activeMapEvidenceClass: elements.activeMapEvidenceClass,
            activeMapEvidenceDefinition: elements.activeMapEvidenceDefinition,
            activeMapProjection: elements.activeMapProjection,
            mapProjectionSelect: elements.mapProjectionSelect,
            activeMapEvidenceScale: elements.activeMapEvidenceScale,
            activeMapEvidenceLimitation: elements.activeMapEvidenceLimitation,
            mapLayerLegend: elements.mapLayerLegend,
            activeMapViewTitle: elements.activeMapViewTitle,
            activeMapViewDescription: elements.activeMapViewDescription,
            mapViewCount: elements.mapViewCount,
            mapMouseCoords: elements.mapMouseCoords,
            btnOpenCurrentMap: elements.btnOpenCurrentMap,
            btnDownloadCurrentMap: elements.btnDownloadCurrentMap,
            btnDownloadMapProvenance: elements.btnDownloadMapProvenance,
            mapDetailSelect: elements.mapDetailSelect,
            mapDetailControl: elements.mapDetailControl,
            activeMapImg: elements.activeMapImg,
            generationModal: elements.generationModal,
            generationProgressBar: elements.generationProgressBar,
            generationStepText: elements.generationStepText,
            generationSubtitle: elements.generationSubtitle,
            generationClock: elements.generationClock,
            generationLogTerminal: elements.generationLogTerminal,
            btnViewGeneratedWorld: elements.btnViewGeneratedWorld,
          },
          cancelMapDetailRequest,
          renderMapLayerLegend,
          renderMapInteractionPoints: actions.renderMapInteractionPoints,
          updateMapResolutionBadge,
          mapDetailOriginalScale,
          updateMapDrawingActions,
          updateMapDetailControl,
          mapDetailSelection,
          scheduleAutoMapDetail,
          requestMapDetail,
          mapGlobeTextureUrl,
          mapDetailTarget,
          updateGlobeTextureFrom,
          updateMapTransform: actions.updateMapTransform,
          // Showing a sheet puts the world back at its own meridian, alongside the
          // zoom and the pan the catalogue already resets.
          resetMapTurn: () => services.mapInteractionsDomain.resetTurn(),
          syncEditorProjection: () => window.mapEditor?.projectionChanged(),
          refreshLoreOverlayVisibility: actions.refreshLoreOverlayVisibility,
          refreshMapMeasurementVisibility,
          setGenerationCancellationAvailable: actions.setGenerationCancellationAvailable,
          pollGenerationLogs: actions.pollGenerationLogs,
          loadAtlasPlates: actions.loadAtlasPlates,
          bestMapDrawingsPreferred,
          saveBestMapDrawingPreference,
          mapDetailCapability,
          mapDetailKey,
          renderWorldDashboard: actions.renderWorldDashboard,
          setWorkbenchOpen,
          openMapLibrary,
          currentMapView,
          announce: actions.announceInteraction,
          logError: (...args) => console.error(...args),
        });
      }

      function composeMapExportsDomain() {
        window.AtlasMapSketches?.init({
          state, currentMapView,
          exportWorld: () => services.mapExportsDomain.saveOnScreenIfAvailable(),
        });
        return window.AtlasMapExports.create({
          async openTransferDestination(destination) {
            if (destination === 'recipes') {
              await actions.openAdvancedSettings({ group: 'recipes' });
            } else if (destination === 'compendium') {
              await actions.switchTab('dossier');
              const transfers = document.getElementById('compendium-transfers');
              if (transfers) transfers.open = true;
            } else if (destination === 'lexicon') {
              await actions.openCodexView('lexicon');
            } else {
              await services.makeGuidesDomain.openBookTransfer(destination);
            }
          },
          requestConfirmation: actions.requestConfirmation,
          holdWorldDrawing: worldId => services.generationRunnerDomain.holdDrawing(worldId),
          followJob: worldId => actions.pollGenerationLogs(worldId, { kind: 'resimulate' }),
          // Export › Large map… follows its job in the build dock.
          pollGenerationLogs: (worldId, options) => actions.pollGenerationLogs(worldId, options),
          flushDocuments: () => services.renderStudioDomain.flush(),
          // Export › Large map puts the Map layers drawer away.
          closeMapLibrary: options => closeMapLibrary(options),
          document,
          state,
          fetch: (...args) => window.fetch(...args),
          openExternal: actions.openAppFile,
          URL: window.URL,
          formatBytes: bytes => Formatting.bytes(bytes),
          setInterval: (...args) => window.setInterval(...args),
          clearInterval: timer => window.clearInterval(timer),
          setupMapCatalog,
          announce: actions.announceInteraction,
          loadArchive: actions.loadArchive,
          loadWorld: worldId => actions.loadWorldIntoStudio(worldId),
          visibleBounds: () => window.AtlasMapExtras?.instance?.visibleBounds?.() || null,
          // Projected exports of a map drawn on request carry its on-screen choices.
          currentMapView: () => currentMapView(),
          mapViewUrl: view => mapViewUrl(view),
          // The vector map is drawn in the projection and turn on screen.
          projection: window.AtlasMapProjection,
          // The vector map starts from the view's rivers and grid.
          extras: () => window.AtlasMapExtras?.instance || null,
          // The chip for the projection on screen saves the map as shown.
          viewPicture: window.AtlasMapViewPicture?.create({
            document,
            window,
            state,
            fetch: (...args) => window.fetch(...args),
            URL: window.URL,
            setTimeout: (...args) => window.setTimeout(...args),
            currentMapView: () => currentMapView(),
            mapViewUrl: view => mapViewUrl(view),
            dynamicMapFilter: view => dynamicMapFilter(view),
            extras: () => window.AtlasMapExtras?.instance || null,
            projection: window.AtlasMapProjection,
            geometry: window.AtlasMapGeometry,
            density: window.AtlasMapDensity,
            sketches: () => window.AtlasMapSketches?.worldPicture(),
            names: () => window.AtlasMapNames?.instance || null,
          }) || null,
        });
      }

      /* A continent or region map's saved view is listed, and the dialog
         captioned, by the map and its view ("Skjoldoy · Biomes"). */
      function mapCaption(maps, map, fallback) {
        const name = map.name || (map.kind === 'region' ? 'Region' : 'Continent');
        return `${name} · ${maps.viewTitle() || fallback}`.slice(0, 120);
      }

      function composeSavedMapViewsDomain() {
        const savedState = window.AtlasMapSavedState.create({
          state, catalog: services.mapCatalogDomain, interactions: services.mapInteractionsDomain,
          projection: window.AtlasMapProjection, image: () => elements.activeMapImg,
          extras: () => window.AtlasMapExtras.instance,
          loadLandmarks: () => services.worldExplorationDomain.load(),
          captureLandmarks: () => ({enabled: Boolean(services.worldExplorationDomain.overlayEnabled()),
            categories: [...services.worldExplorationDomain.overlayCategories()], realm: state.relationsRealm || ''}),
          applyLandmarks: value => {
            if (value.lettering) services.worldExplorationDomain.setLettering(value.lettering);
            services.worldExplorationDomain.setOverlayCategories(value.categories);
            state.relationsRealm = value.realm;
            services.worldExplorationDomain.setLoreEnabled(value.enabled);
            services.worldExplorationDomain.render();
            services.politicalLayersDomain.render();
          },
          pauseDrawing: () => services.mapDetailDomain.pause(),
          setTimeout: (...args) => window.setTimeout(...args), clearTimeout: timer => window.clearTimeout(timer),
        });
        return window.AtlasMapSavedViews.create({
          document, state, fetch: (...args) => window.fetch(...args),
          interactionState: InteractionState,
          escapeHtml: actions.escapeHtml,
          capture: () => {
            if (document.getElementById('map-viewport')?.getAttribute('aria-busy') === 'true') {
              throw new Error(t('Wait for the map appearance to finish changing before saving a view.'));
            }
            const view = savedState.capture();
            // On a continent or region map, the view is that map's: which
            // one, its view and where it looks (continent-maps.js).
            const maps = window.AtlasContinentMaps?.instance;
            const map = maps?.isOpen() ? maps.captureMap() : null;
            if (!map) return view;
            return { ...view, map, layer_title: mapCaption(maps, map, view.layer_title) };
          },
          restore: async (view, isCurrent) => {
            const maps = window.AtlasContinentMaps?.instance;
            await savedState.restore(view, isCurrent);
            if (!isCurrent()) return;
            if (!view.map) {
              if (maps?.isOpen()) maps.close();
              return;
            }
            if (!await maps?.restoreMap(view.map)) {
              throw new Error(view.map.name
                ? t('{name} can no longer be opened. The saved view has been kept.', { name: view.map.name })
                : t('That map can no longer be opened. The saved view has been kept.'));
            }
          },
          preview: () => window.AtlasContinentMaps?.instance?.canvas?.() || null,
          caption: () => {
            const maps = window.AtlasContinentMaps?.instance;
            const map = maps?.isOpen() ? maps.captureMap() : null;
            return map ? mapCaption(maps, map, '') : null;
          },
        });
      }

      function composePlaceFinderDomain() {
        return window.AtlasPlaceFinder.create({
          document, state, fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml, model: window.AtlasPlaceFinderModel,
          captureExtent: () => {
            const maps = window.AtlasContinentMaps?.instance;
            return {
              map: maps?.isOpen() ? maps.captureMap() : null,
              camera: services.mapInteractionsDomain?.captureCamera(),
            };
          },
          restoreExtent: ({map, camera}) => {
            const maps = window.AtlasContinentMaps?.instance;
            if (map) {
              maps?.restoreMap(map);
              return;
            }
            if (maps?.isOpen()) maps.close();
            document.getElementById('btn-clear-map-focus')?.click();
            services.mapInteractionsDomain?.restoreCamera(camera);
          },
          focusMap: row => row.region_map && window.AtlasContinentMaps?.instance
            ? showOnRegion(row)
            : actions.focusWorldMapCoordinate(row.lat, row.lon,
              state.activeLayer || 'relief', true, {label: row.name, glyph: '◆'}),
          openDossier: id => services.gazetteerDomain.show(id),
        });
      }

      /* A region world's own town or division, on its region map, with its
         card open (the planet under it has no such place). */
      async function showOnRegion(row) {
        const maps = window.AtlasContinentMaps.instance;
        const [region, level] = String(row.region_map).split(':');
        const current = maps.current();
        if (!current || current.region !== region || current.level !== level) {
          if (!await maps.openRegion(region, level, { home: true })) return;
        }
        if (Array.isArray(row.region_at) && row.region_at.length === 2) maps.flyTo(row.region_at[0], row.region_at[1]);
        // The back of a two-sided disc is a map of its own, with its own ids.
        maps.openCard(String(row.id).split(':').slice(1).join(':').replace(/^back:/, ''));
      }

      function composeMapWrapDomain() {
        return window.AtlasMapWrap.create({
          document,
          mapGeometry: window.AtlasMapGeometry,
          projection: window.AtlasMapProjection,
          image: () => elements.activeMapImg,
          stage: () => elements.mapContainer,
          frame: () => currentGeoFrame(),
        });
      }

      function composeWorldPanelDomain() {
        return window.AtlasWorldPanelManager.create({
          document,
          window,
          state,
          storage: localStorage,
          Event: window.Event,
          setTimeout: (callback, delay) => window.setTimeout(callback, delay),
          clearTimeout: timer => window.clearTimeout(timer),
          setWorldPanelCollapsed: actions.setWorldPanelCollapsed,
        });
      }

      function currentMapView(...args) {
        return services.mapInteractionsDomain.currentMapView(...args);
      }

      function currentMapIsInspectable(...args) {
        return services.mapInteractionsDomain.currentMapIsInspectable(...args);
      }

      function currentGeoFrame(...args) {
        return services.mapInteractionsDomain.currentGeoFrame(...args);
      }

      function currentGeoRect(...args) {
        return services.mapInteractionsDomain.currentGeoRect(...args);
      }

      function currentMapCanMeasure(...args) {
        return services.mapMeasurementDomain.currentMapCanMeasure(...args);
      }

      function activePlanetRadiusKm(...args) {
        return services.mapMeasurementDomain.activePlanetRadiusKm(...args);
      }

      function formatMapDistance(...args) {
        return services.mapMeasurementDomain.formatMapDistance(...args);
      }

      function defaultMapMouseHint(...args) {
        return services.mapMeasurementDomain.defaultMapMouseHint(...args);
      }

      function measurementPointMarkup(...args) {
        return services.mapMeasurementDomain.measurementPointMarkup(...args);
      }

      function measurementSegmentsMarkup(...args) {
        return services.mapMeasurementDomain.measurementSegmentsMarkup(...args);
      }

      function renderMapMeasurementOverlay(...args) {
        return services.mapMeasurementDomain.renderOverlay(...args);
      }

      function syncMapMeasurementOverlay(...args) {
        return services.mapMeasurementDomain.syncOverlay(...args);
      }

      function updateMapMeasurementUI(...args) {
        return services.mapMeasurementDomain.updateUI(...args);
      }

      function refreshMapMeasurementVisibility(...args) {
        return services.mapMeasurementDomain.refreshVisibility(...args);
      }

      function setMapMeasureEnabled(...args) {
        return services.mapMeasurementDomain.setEnabled(...args);
      }

      function setMapMeasureHover(...args) {
        return services.mapMeasurementDomain.setHover(...args);
      }

      function addMapMeasurePoint(...args) {
        return services.mapMeasurementDomain.addPoint(...args);
      }

      function setupMapMeasurement() {
        return services.mapMeasurementDomain.init();
      }

      function mapEventTargetsInterface(...args) {
        return services.mapInteractionsDomain.mapEventTargetsInterface(...args);
      }

      function planetIsVisible() {
        return services.worldPanelDomain.planetIsVisible();
      }

      function applyPlanetVisibility(visible) {
        return services.worldPanelDomain.applyPlanetVisibility(visible);
      }

      function worldPanelZone(panelId) {
        return services.worldPanelDomain.worldPanelZone(panelId);
      }

      function worldPanelIsOpen(panelId) {
        return services.worldPanelDomain.worldPanelIsOpen(panelId);
      }

      function rememberWorldRightPanel(panelId) {
        return services.worldPanelDomain.rememberWorldRightPanel(panelId);
      }

      function setMapLibraryOpen(open, options = {}) {
        return services.worldPanelDomain.setMapLibraryOpen(open, options);
      }

      function closeMapLibrary(options = {}) {
        return services.worldPanelDomain.closeMapLibrary(options);
      }

      function openMapLibrary(options = {}) {
        return services.worldPanelDomain.openMapLibrary(options);
      }

      function hideWorldPanel(panelId, options = {}) {
        return services.worldPanelDomain.hideWorldPanel(panelId, options);
      }

      function showWorldPanel(panelId, options = {}) {
        return services.worldPanelDomain.showWorldPanel(panelId, options);
      }

      function claimWorldPanel(panelId, options = {}) {
        return services.worldPanelDomain.claimWorldPanel(panelId, options);
      }

      function clearRightEdge(options = {}) {
        return services.worldPanelDomain.clearRightEdge(options);
      }

      function pinWorldPanel(panelId) {
        return services.worldPanelDomain.setPinnedPanel(panelId);
      }

      function pinnedWorldPanel() {
        return services.worldPanelDomain.pinnedPanel();
      }

      function setWorkbenchOpen(panelId, open, options = {}) {
        return services.worldPanelDomain.setWorkbenchOpen(panelId, open, options);
      }

      function setupRightEdgeExclusion() {
        return services.worldPanelDomain.setupRightEdgeExclusion();
      }

      function captureWorldWorkspacePanels() {
        return services.worldPanelDomain.captureWorldWorkspacePanels();
      }

      function updateMapFocusAction() {
        return services.worldPanelDomain.updateMapFocusAction();
      }

      function restoreFocusedWorldWorkspace() {
        return services.worldPanelDomain.restoreFocusedWorldWorkspace();
      }

      function discardWorldMapFocus() {
        return services.worldPanelDomain.discardWorldMapFocus();
      }

      function focusWorldMap() {
        return services.worldPanelDomain.focusWorldMap();
      }

      function restoreWorldPanelArrangement() {
        return services.worldPanelDomain.restoreWorldPanelArrangement();
      }

      function setupWorldPanelManager() {
        return services.worldPanelDomain.setupWorldPanelManager();
      }

      function setupMapCatalog() {
        return services.mapCatalogDomain.init();
      }

      function setMapActionLink(...args) {
        return services.mapCatalogDomain.setMapActionLink(...args);
      }

      function clearMapCatalog(...args) {
        return services.mapCatalogDomain.clearMapCatalog(...args);
      }

      function catalogViewsForGroup(...args) {
        return services.mapCatalogDomain.catalogViewsForGroup(...args);
      }

      function mapLibraryEntriesForGroup(...args) {
        return services.mapCatalogDomain.mapLibraryEntriesForGroup(...args);
      }

      function mapViewKindLabel(...args) {
        return services.mapCatalogDomain.mapViewKindLabel(...args);
      }

      function updateLayerScrollControls(...args) {
        return services.mapCatalogDomain.updateLayerScrollControls(...args);
      }

      function scrollLayerViews(...args) {
        return services.mapCatalogDomain.scrollLayerViews(...args);
      }

      function handleTablistKey(...args) {
        return services.mapCatalogDomain.handleTablistKey(...args);
      }

      function revealActiveLayerButton(...args) {
        return services.mapCatalogDomain.revealActiveLayerButton(...args);
      }

      function renderMapLibraryEntry(...args) {
        return services.mapCatalogDomain.renderMapLibraryEntry(...args);
      }

      function renderMapCatalog(...args) {
        return services.mapCatalogDomain.renderMapCatalog(...args);
      }

      function selectMapGroup(...args) {
        return services.mapCatalogDomain.selectMapGroup(...args);
      }

      function dynamicMapFilterKey(...args) {
        return services.mapCatalogDomain.dynamicMapFilterKey(...args);
      }

      function dynamicMapFilter(...args) {
        return services.mapCatalogDomain.dynamicMapFilter(...args);
      }

      function mapClassesAreCollapsed(...args) {
        return services.mapCatalogDomain.mapClassesAreCollapsed(...args);
      }

      function setMapClassesCollapsed(...args) {
        return services.mapCatalogDomain.setMapClassesCollapsed(...args);
      }

      function mapViewUrl(...args) {
        return services.mapCatalogDomain.mapViewUrl(...args);
      }

      function setupMapDetail() {
        return services.mapDetailDomain.init();
      }

      function mapDetailKey(view) {
        return services.mapDetailDomain.detailKey(view);
      }

      function bestMapDrawingPreferenceKey(worldId = state.activeWorldId) {
        return services.mapDetailDomain.bestPreferenceKey(worldId);
      }

      function bestMapDrawingsPreferred(worldId = state.activeWorldId) {
        return services.mapDetailDomain.bestPreferred(worldId);
      }

      function saveBestMapDrawingPreference(enabled, worldId = state.activeWorldId) {
        return services.mapDetailDomain.saveBestPreference(enabled, worldId);
      }

      function mapDetailCapability(view) {
        return services.mapDetailDomain.capability(view);
      }

      function mapDetailSelection(view) {
        return services.mapDetailDomain.selection(view);
      }

      function mapDetailOriginalScale(view) {
        return services.mapDetailDomain.originalScale(view);
      }

      function activeMapDrawingDimensions(view) {
        return services.mapDetailDomain.activeDrawingDimensions(view);
      }

      function updateMapResolutionBadge(view = currentMapView()) {
        return services.mapDetailDomain.updateResolutionBadge(view);
      }

      function setupMapResolutionBadge() {
        return services.mapDetailDomain.init();
      }

      function mapDetailUnavailableCopy(view) {
        return services.mapDetailDomain.unavailableCopy(view);
      }

      function setMapDetailStatus(message = '', kind = '') {
        return services.mapDetailDomain.setStatus(message, kind);
      }

      function hideMapDetailStatusSoon() {
        return services.mapDetailDomain.hideStatusSoon();
      }

      function cancelMapDetailRequest(clearStatus = true) {
        return services.mapDetailDomain.cancel(clearStatus);
      }

      function updateMapDetailControl(view) {
        return services.mapDetailDomain.updateControl(view);
      }

      function mapDetailTarget(view) {
        return services.mapDetailDomain.target(view);
      }

      function finishMapDetailSwap(view, target, token) {
        return services.mapDetailDomain.finishSwap(view, target, token);
      }

      function swapToPreloadedMapSource(view, target, token) {
        return services.mapDetailDomain.swapToPreloadedSource(view, target, token);
      }

      function fallbackToOriginalMapSource(view, token) {
        return services.mapDetailDomain.fallbackToOriginal(view, token);
      }

      function requestMapDetail(view = currentMapView(), options = {}) {
        return services.mapDetailDomain.request(view, options);
      }

      function scheduleAutoMapDetail() {
        // Every zoom, pan end and resize passes here. Layers drawn in the
        // browser (the Sculptor's live terrain) sharpen for the new view on
        // the same signal the base map's tiles do.
        if (typeof CustomEvent === 'function') document.dispatchEvent?.(new CustomEvent('cartovox:map-moved'));
        return services.mapDetailDomain.scheduleAuto();
      }

      function mapGlobeTextureUrl(view) {
        return services.mapDetailDomain.globeTextureUrl(view);
      }

      function drawingDownloadName(view, scale) {
        return services.mapDetailDomain.downloadName(view, scale);
      }

      function updateMapDrawingActions(view, target) {
        return services.mapDetailDomain.updateDrawingActions(view, target);
      }

      function updateMapViewDetails(...args) {
        return services.mapCatalogDomain.updateMapViewDetails(...args);
      }

      function displayMapView(...args) {
        return services.mapCatalogDomain.displayMapView(...args);
      }

      function updateGlobeTextureFrom(img, url, frame = null) {
        if (!window.planetGlobe || !url) return;
        // Resolved, not raw: `currentSrc` is absolute and `url` is root-relative.
        const resolved = new URL(url, window.location.href).href;
        if (img && img.complete && img.naturalWidth > 0 && img.currentSrc === resolved) {
          window.planetGlobe.updateTexture(url, img, frame);
          return;
        }
        if (!img) {
          window.planetGlobe.updateTexture(url, null, frame);
          return;
        }
        img.addEventListener(
          'load', () => window.planetGlobe.updateTexture(url, img, frame), { once: true });
      }

      function refreshActiveDynamicMap(...args) {
        return services.mapCatalogDomain.refreshActiveDynamicMap(...args);
      }

      function selectMapView(...args) {
        return services.mapCatalogDomain.selectMapView(...args);
      }

      function createMapView(...args) {
        return services.mapCatalogDomain.createMapView(...args);
      }

      function loadMapCatalog(...args) {
        return services.mapCatalogDomain.loadMapCatalog(...args);
      }

      function toggleBestQualityMaps(...args) {
        return services.mapCatalogDomain.toggleBestQualityMaps(...args);
      }

      function setupLayerSwitcher() {
        return services.mapExportsDomain.init();
      }

      function applyStyle(styleKey) {
        selectMapView(`style_${styleKey}`);
      }

      function mapScaleDisplay(scale) {
        return services.mapLegendDomain.scaleDisplay(scale);
      }

      function precipitationLegendEntries() {
        return services.mapLegendDomain.precipitationEntries();
      }

      function renderMapLayerLegend(view) {
        // A continent or region map open over the World map shows its own
        // view's key here (continent-maps.js `legendView`).
        const continent = window.AtlasContinentMaps?.instance?.legendView?.();
        if (continent !== undefined) return services.mapLegendDomain.render(continent);
        if (window.AtlasMapKeyView?.enabled(state, view)) {
          services.mapLegendDomain.render(null);
          return;
        }
        const marks = services.worldExplorationDomain?.markLegend?.(view);
        return services.mapLegendDomain.render(marks?.length ? { ...view, marks } : view);
      }

      return {
        composeMapDetailDomain,
        composeMapLegendDomain,
        composeSurfaceDepthDomain,
        composeMapCatalogDomain,
        composeMapExportsDomain,
        composeSavedMapViewsDomain,
        composePlaceFinderDomain,
        composeMapWrapDomain,
        composeWorldPanelDomain,
        currentMapView,
        currentMapIsInspectable,
        currentGeoFrame,
        currentGeoRect,
        currentMapCanMeasure,
        activePlanetRadiusKm,
        formatMapDistance,
        defaultMapMouseHint,
        measurementPointMarkup,
        measurementSegmentsMarkup,
        renderMapMeasurementOverlay,
        syncMapMeasurementOverlay,
        updateMapMeasurementUI,
        refreshMapMeasurementVisibility,
        setMapMeasureEnabled,
        setMapMeasureHover,
        addMapMeasurePoint,
        setupMapMeasurement,
        mapEventTargetsInterface,
        planetIsVisible,
        applyPlanetVisibility,
        worldPanelZone,
        worldPanelIsOpen,
        rememberWorldRightPanel,
        setMapLibraryOpen,
        closeMapLibrary,
        openMapLibrary,
        hideWorldPanel,
        showWorldPanel,
        claimWorldPanel,
        clearRightEdge,
        pinWorldPanel,
        pinnedWorldPanel,
        setWorkbenchOpen,
        setupRightEdgeExclusion,
        captureWorldWorkspacePanels,
        updateMapFocusAction,
        restoreFocusedWorldWorkspace,
        discardWorldMapFocus,
        focusWorldMap,
        restoreWorldPanelArrangement,
        setupWorldPanelManager,
        setupMapCatalog,
        setMapActionLink,
        clearMapCatalog,
        catalogViewsForGroup,
        mapLibraryEntriesForGroup,
        mapViewKindLabel,
        updateLayerScrollControls,
        scrollLayerViews,
        handleTablistKey,
        revealActiveLayerButton,
        renderMapLibraryEntry,
        renderMapCatalog,
        selectMapGroup,
        dynamicMapFilterKey,
        dynamicMapFilter,
        mapClassesAreCollapsed,
        setMapClassesCollapsed,
        mapViewUrl,
        setupMapDetail,
        mapDetailKey,
        bestMapDrawingPreferenceKey,
        bestMapDrawingsPreferred,
        saveBestMapDrawingPreference,
        mapDetailCapability,
        mapDetailSelection,
        mapDetailOriginalScale,
        activeMapDrawingDimensions,
        updateMapResolutionBadge,
        setupMapResolutionBadge,
        mapDetailUnavailableCopy,
        setMapDetailStatus,
        hideMapDetailStatusSoon,
        cancelMapDetailRequest,
        updateMapDetailControl,
        mapDetailTarget,
        finishMapDetailSwap,
        swapToPreloadedMapSource,
        fallbackToOriginalMapSource,
        requestMapDetail,
        scheduleAutoMapDetail,
        mapGlobeTextureUrl,
        drawingDownloadName,
        updateMapDrawingActions,
        updateMapViewDetails,
        displayMapView,
        updateGlobeTextureFrom,
        refreshActiveDynamicMap,
        selectMapView,
        createMapView,
        loadMapCatalog,
        toggleBestQualityMaps,
        setupLayerSwitcher,
        applyStyle,
        mapScaleDisplay,
        precipitationLegendEntries,
        renderMapLayerLegend,
      };
    }
    return { create };
}));
