/* Application State initialization. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppState = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  function create() {
    return {
      presets: [],
      activePreset: 'balanced',
      activeSeed: 60613,
      activeWorldId: null,
      activeLayer: 'relief',
      activeMapGroup: 'terrain',
      mapCatalog: [],
      mapCatalogGroups: [],
      mapCatalogTasks: [],
      mapEvidenceClasses: [],
      mapEvidenceFilter: 'all',
      dynamicMapFilters: {},
      mapClassesCollapsed: null,
      mapDetailSelections: {},
      mapDetailActiveScale: null,
      mapDetailActiveUrl: null,
      mapDetailRequestToken: 0,
      mapDetailDebounceTimer: null,
      mapDetailStatusTimer: null,
      mapDetailPending: false,
      mapDetailFailedUrl: null,
      activeWorldData: null,
      loreOverrides: null,
      // The overrides as last read or saved, with the revision the next save
      // names ({world, revision, overrides}; AtlasHelpers.adoptLoreOverrides).
      loreSaved: null,
      candidateWorlds: [],
      // Step 2's nearby coast/relief choices, and the parent card's identity.
      candidateVariations: [],
      candidateVariationParent: null,
      variationResult: null,
      candidateView: 'matches',
      // The candidate chosen on step 2 (choice_id, or a legacy seed), and whether the comparison is
      // open over the grid.
      candidateSelected: null,
      candidateCompareOpen: false,
      candidateSearchHistory: [],
      candidateSearchId: '',
      candidateSearchSerial: 0,
      // The last approximate preview, which Choose shows for a typed seed.
      lastPreview: null,
      compareSeeds: new Set(),
      activeBrief: null,
      briefSaveFailed: false,
      briefStarters: [],
      searchResult: null,
      candidateCuration: {},
      candidateFilter: 'all',
      candidateSort: 'score',
      candidateTasteInfluence: 'balanced',
      savedWorlds: [],
      trashData: null,
      isScanning: false,
      isGenerating: false,
      // The kind of the job isGenerating follows (generation-runner.js);
      // background plate drawing gives way to a build or a search.
      generationJobKind: null,
      activeJobId: null,
      activeGeologicHistory: null,
      activeGeologicSnapshot: 0,
      travelCatalog: null,
      travelResult: null,
      // The line drawn by hand in Travel, while its route is the drawn one:
      // {worldId, points} on the planet's map (travel.js syncWay).
      travelDrawn: null,
      travelDisplayedAlternative: null,
      loreMapData: null,
      loreOverlayEnabled: false,
      loreOverlayCategories: new Set(),
      // The realm whose relations tint the map, and every realm's outline.
      relationsRealm: '',
      realmShapes: null,
      activeLoreFeatureId: null,
      regionCatalog: null,
      activeRegion: null,
      regionLensArmed: false,
      climateExplainArmed: false,
      mapMeasureEnabled: false,
      mapMeasurePoints: [],
      mapMeasureHover: null,
      campaignData: null,
      campaignPlayerMode: false,
      campaignTrackDrag: null,
      regionalProjectData: null,
      activeRegionalProjectTool: 'inspect',
      regionalRouteDraft: [],
      regionalRouteDrag: null,
      historicalMapData: null,
      historicalEraIndex: 0,
      chroniclePlaybackTimer: null,
      historicalDrawPoints: [],
      historicalDrawing: false,
      historicalEditingEventId: null,
      historicalEditingEraId: null,
      // The Chronicle read by era or by year (web/chronicle.js), and the year.
      chronicleScale: 'era',
      chronicleYear: null,
      cartographerPacks: null,
      nameBatchSuggestions: [],
      nameBatchSource: null,
      nameEditDrafts: {},
      nameMeaningDrafts: {},
      nameBulkDrafts: new Map(),
      activeCartographerPack: null,
      historyPlaybackTimer: null,
      generationAtlasPhase: false,
      historyMaskDirty: false,
      terrainImportUpload: null,
      climatePlausibility: null,
      nationBriefReport: null,
      desktopInfo: null,
      desktopWelcomePending: false,
      worldPanelCollapsed: false,

      // Compendium State
      activeCodexView: 'overview',
      codexSearchQuery: '',
      codexWorldSection: '',
      landGazetteer: null,
      landGazetteerLoadingWorldId: null,
      activeLandRegionId: null,
      landRegionDetails: new Map(),
      landRegionLoading: new Set(),

      // Pan & Zoom Map State
      mapZoom: 1.0,
      mapPan: { x: 0, y: 0 },
      // How far in a tiled map may zoom while the world has towns to read,
      // and how many town plans are on screen (map-town-plans.js).
      mapStreetZoom: null,
      mapTownPlansShown: 0,
      // Turning the world is a tool, off until it is asked for: a map opens
      // panning and zooming, and a drag must not quietly reproject it.
      mapTurnArmed: false,
      isPanning: false,
      panStart: { x: 0, y: 0 },
      panPointerStart: { x: 0, y: 0 },
      mapWasDragged: false,
      previewReturnWorldId: null,
      // The world an open is under way for (app-library.js), named by the
      // world chip until it is the open world.
      openingWorldId: null,
      // The Create sheet advances its one emphasized action only after this exact
      // seed and shape have been previewed. Changing either makes Preview current
      // again without hiding Search or Generate.
      createPreviewInput: null,
      createCandidateBrief: null,
    };
  }
  return { create };
}));
