/* Application world-inspection composition and UI entry points. Dependencies are per app. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppWorldInspection = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { CELL_RESPONSE_SCHEMA_VERSION, actions, elements, services, state } = environment;

      function composeMapMeasurementDomain() {
        return window.AtlasMapMeasurement.create({
          document,
          state,
          elements: {
            btnMapMeasure: elements.btnMapMeasure,
            btnMeasureUndo: elements.btnMeasureUndo,
            btnMeasureClear: elements.btnMeasureClear,
            measureMapOverlay: elements.measureMapOverlay,
            activeMapImg: elements.activeMapImg,
            mapMeasurePanel: elements.mapMeasurePanel,
            mapMeasureTotal: elements.mapMeasureTotal,
            mapMeasureDetail: elements.mapMeasureDetail,
            mapMouseCoords: elements.mapMouseCoords,
            cellInspector: elements.cellInspector,
          },
          mapGeometry: window.AtlasMapGeometry,
          displayUnit: actions.displayUnit,
          currentMapView: actions.currentMapView,
          currentGeoFrame: actions.currentGeoFrame,
          setRegionLensArmed: actions.setRegionLensArmed,
          setClimateExplainArmed: actions.setClimateExplainArmed,
          selectMapView: actions.selectMapView,
          mapEditor: () => window.mapEditor,
          // World-owned records; browser storage retains migration/recovery copies.
          fetch: (...args) => window.fetch(...args),
          storage: localStorage,
          requestConfirmation: actions.requestConfirmation,
          requestTextInput: actions.requestTextInput,
        });
      }

      function composeRockEditorDomain() {
        return window.AtlasRockEditor.create({
          state,
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          announce: actions.announceInteraction,
          onChanged: async worldId => {
            if (state.activeWorldId === worldId && !await actions.loadMapCatalog()) {
              throw new Error(t('Map catalogue is temporarily unavailable'));
            }
          },
        });
      }

      function composeCellInspectorDomain() {
        return window.AtlasCellInspector.create({
          mountRockEditor: (...args) => services.rockEditorDomain.mount(...args),
          disposeRockEditor: () => services.rockEditorDomain.dispose(),
          speciesStudy: () => {
            if (state.activeLayer !== 'species_ranges') return null;
            const species = state.mapCatalog.find(row => row.id === 'species_ranges');
            if (!species) return null;
            const filter = services.mapCatalogDomain.dynamicMapFilter(species);
            return { layer: species.id, variant: filter.variant, ...filter.parameters };
          },
          document,
          state,
          elements: {
            cellInspector: elements.cellInspector,
            cellInspectorTitle: elements.cellInspectorTitle,
            cellInspectorBody: elements.cellInspectorBody,
          },
          fetch: (...args) => window.fetch(...args),
          escapeHtml: actions.escapeHtml,
          displayUnit: actions.displayUnit,
          displayUnitRange: actions.displayUnitRange,
          displayMetricUnit: actions.displayMetricUnit,
          currentUnits: () => window.AtlasUnits?.current() || 'metric',
          cellResponseSchemaVersion: CELL_RESPONSE_SCHEMA_VERSION,
          // Named mineral and gem deposits near the inspected cell (deposits-layer.js).
          depositsNear: (lat, lon) => services.depositsDomain.near(lat, lon),
          openDeposit: id => services.depositsDomain.reveal(id),
          addDepositAt: (lat, lon) => services.depositsDomain.addAt(lat, lon),
          // Volcanoes, caves and coastal landforms near the inspected cell.
          geositesNear: async (lat, lon) => {
            const worldId = state.activeWorldId;
            if (!worldId) return [];
            const response = await window.fetch(
              `/api/worlds/${encodeURIComponent(worldId)}/geosites?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
            const body = await response.json();
            if (!response.ok) throw new Error(body.error || t('Could not read landforms'));
            return state.activeWorldId === worldId ? (body.sites || []) : [];
          },
          openCanon: place => {
            state.canonPlace = place;
            actions.openCodexView('notes');
          },
          claimWorldPanel: actions.claimWorldPanel,
          showLandRegionPage: actions.showLandRegionPage,
          openGazetteer: id => services.gazetteerDomain.show(id),
          // A volcano near the cell, erupted in the Cataclysm Lab.
          wakeVolcano: site => services.cataclysmLabDomain.wake(site),
          renameCanonicalName: actions.renameCanonicalNameFromMap,
          selectMapView: actions.selectMapView,
          setMapVariant: (viewId, variant) => services.mapCatalogDomain?.setDynamicVariant?.(viewId, variant),
          requestTextInput: actions.requestTextInput,
          announce: actions.announceInteraction,
          onLoreChanged: saved => {
            window.AtlasHelpers.adoptLoreOverrides(state, state.activeWorldId, saved);
            window.AtlasHelpers.adoptWorldLore(state.activeWorldData, saved);
            actions.renderActiveCodexView();
          },
        });
      }

      function composeMapInteractionsDomain() {
        return window.AtlasMapInteractions.create({
          openCity: href => services.embeddedPagesDomain.open(href),
          displayUnit: actions.displayUnit,
          atlasRectanglePoint:point=>services.atlasPlateBrowserDomain?.rectanglePoint?.(point),
          cancelAtlasRectangle:()=>services.atlasPlateBrowserDomain?.cancelRectangle?.(),
          document,
          window,
          state,
          mapWrap: services.mapWrapDomain,
          elements: {
            mapContainer: elements.mapContainer,
            activeMapImg: elements.activeMapImg,
            mapMouseCoords: elements.mapMouseCoords,
            btnZoomIn: elements.btnZoomIn,
            btnZoomOut: elements.btnZoomOut,
            btnZoomReset: elements.btnZoomReset,
            btnCloseCellInspector: elements.btnCloseCellInspector,
            cellInspector: elements.cellInspector,
            measureMapOverlay: elements.measureMapOverlay,
            loreMapOverlay: elements.loreMapOverlay,
            mapPointOverlay: elements.mapPointOverlay,
          },
          mapGeometry: window.AtlasMapGeometry,
          mapWorkspace: window.AtlasMapWorkspace,
          // A control that cannot act says why through the one channel that speaks
          // for blocked controls, rather than a title ui-hints would swallow.
          interactionState: window.AtlasInteractionState,
          escapeHtml: actions.escapeHtml,
          ResizeObserver: window.ResizeObserver,
          requestAnimationFrame: callback => window.requestAnimationFrame(callback),
          currentMapCanMeasure: actions.currentMapCanMeasure,
          defaultMapMouseHint: actions.defaultMapMouseHint,
          setMapMeasureHover: actions.setMapMeasureHover,
          addMapMeasurePoint: actions.addMapMeasurePoint,
          setRegionLensArmed: actions.setRegionLensArmed,
          setClimateExplainArmed: actions.setClimateExplainArmed,
          hotspotsArmed: () => services.worldHotspotsDomain.isArmed() && services.worldHotspotsDomain.armedFor() === null,
          placeHotspot: (lat, lon) => services.worldHotspotsDomain.placeAt(lat, lon),
          // A deposit being added or moved (deposit-editor.js) takes the click.
          depositPlacing: () => Boolean(services.depositsDomain.isPlacing?.()),
          placeDeposit: (lat, lon) => services.depositsDomain.placeAt(lat, lon),
          loadRegionAt: actions.loadRegionAt,
          inspectMapCell,
          syncMapOverlays: actions.syncMapOverlays,
          syncMapLettering: () => services.worldExplorationDomain?.syncLettering?.(),
          mapMarkAt: (...args) => services.worldExplorationDomain?.markAt?.(...args),
          openMapPlace: id => services.worldExplorationDomain?.openFeature?.(id),
          updateMapResolutionBadge: actions.updateMapResolutionBadge,
          scheduleAutoMapDetail: actions.scheduleAutoMapDetail,
          switchTab: actions.switchTab,
          selectMapView: actions.selectMapView,
          mapEditor: () => window.mapEditor,
        });
      }

      function closeCompactWorldPanelsAfterNavigation(nextTabId) {
        return services.worldPanelDomain.closeCompactWorldPanelsAfterNavigation(nextTabId);
      }

      function setupWorkbenchToggles() {
        return services.worldPanelDomain.setupWorkbenchToggles();
      }

      function setupPlanetToggle() {
        return services.worldPanelDomain.setupPlanetToggle();
      }

      function setupPanZoom() {
        return services.mapInteractionsDomain.init();
      }

      function setupCellInspector() {
        return services.cellInspectorDomain.init();
      }

      function cellValue(value, suffix = '', digits = null) {
        return services.cellInspectorDomain.cellValue(value, suffix, digits);
      }

      function cellMeasurement(kind, value, digits = null) {
        return services.cellInspectorDomain.cellMeasurement(kind, value, digits);
      }

      function cellMeasurementRange(kind, values, digits = null) {
        return services.cellInspectorDomain.cellMeasurementRange(kind, values, digits);
      }

      function cellRows(rows) {
        return services.cellInspectorDomain.cellRows(rows);
      }

      async function inspectMapCell(lat, lon, options = {}) {
        return services.cellInspectorDomain.inspect(lat, lon, options);
      }

      function renderClimateWhy(target, data) {
        return services.cellInspectorDomain.renderClimateWhy(target, data);
      }

      function renderClimateContext(target, path, profile) {
        return services.cellInspectorDomain.renderClimateContext(target, path, profile);
      }

      async function explainCellClimate(lat, lon) {
        return services.cellInspectorDomain.explainClimate(lat, lon);
      }

      function clampPan(...args) {
        return services.mapInteractionsDomain.clampPan(...args);
      }

      function renderMapInteractionPoints(view) {
        return services.mapInteractionsDomain.renderMapInteractionPoints(view);
      }

      function updateMapTransform(...args) {
        return services.mapInteractionsDomain.updateTransform(...args);
      }

      function focusWorldMapCoordinate(...args) {
        if (window.AtlasRingSystemView?.instance?.isOpen?.()) {
          window.AtlasRingSystemView.instance.close({ revealCard: true });
        }
        return services.mapInteractionsDomain.focusCoordinate(...args);
      }

      return {
        composeMapMeasurementDomain,
        composeRockEditorDomain,
        composeCellInspectorDomain,
        composeMapInteractionsDomain,
        closeCompactWorldPanelsAfterNavigation,
        setupWorkbenchToggles,
        setupPlanetToggle,
        setupPanZoom,
        setupCellInspector,
        cellValue,
        cellMeasurement,
        cellMeasurementRange,
        cellRows,
        inspectMapCell,
        renderClimateWhy,
        renderClimateContext,
        explainCellClimate,
        clampPan,
        renderMapInteractionPoints,
        updateMapTransform,
        focusWorldMapCoordinate,
      };
    }
    return { create };
}));
