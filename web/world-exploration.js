/*
 * CartoVox world-exploration controller.
 *
 * Saved Lore coordinates and regional summaries remain server-owned. This
 * module owns the map overlays, regional lens presentation, persistence, and
 * their browser listeners.
 */
(function attachAtlasWorldExploration(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldExploration = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function worldExplorationModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function markerGlyph(icon) {
    const glyphs = {
      // The towns as an engraved atlas sets them: a solid star for a
      // capital, a solid dot for a town, inside the symbol's paper ring.
      capital: '<path class="is-solid" d="M0-4.2 1.25-1.45 4.2-1.2 1.95.7 2.65 3.8 0 2.1-2.65 3.8-1.95.7-4.2-1.2-1.25-1.45Z"/>',
      settlement: '<circle class="is-solid" r="1.9"/>',
      port: '<path d="M0-4.5v7.8M-2.2-2.4h4.4M-4 1.2c.7 2 2 3 4 3s3.3-1 4-3M0-4.5a1 1 0 1 0 0-2a1 1 0 1 0 0 2Z"/>',
      wonder: '<path d="M0-5.2 1.2-1.2 5 0 1.2 1.2 0 5.2-1.2 1.2-5 0-1.2-1.2Z"/>',
      fortress: '<path d="M-4 4V-2h1.8v1.6h1.3V-2H.9v1.6h1.3V-2H4v6ZM-1.1 4V1.5h2.2V4"/>',
      ruins: '<path d="M-4 4h8M-3 2.7V-3M0 2.7V-1.2M3 2.7V-3M-4-3h2M2-3h2"/>',
      shrine: '<path d="M-4 4h8M-3 2.8h6M-2.2 2.8V-.5M2.2 2.8V-.5M-3.5-.5h7L0-4.5Z"/>',
      dungeon: '<path d="M-4 3.8V.5a4 4 0 0 1 8 0v3.3ZM-1.2 3.8V1.1h2.4v2.7"/>',
      volcano: '<path d="M-5 4.2-1.6-2.4h3.2L5 4.2ZM-1.6-2.4-.6-3.6M1.6-2.4.6-3.6M0-3.8V-6"/>',
      spring: '<path d="M-4.6 3.6c1.4 1 7.8 1 9.2 0M-4 1.6h8M-2.2-.4c-.9-1.1.9-2.2 0-3.4M0-.4c-.9-1.4.9-2.6 0-4.2M2.2-.4c-.9-1.1.9-2.2 0-3.4"/>',
      vent: '<path d="M-4.6 4.4h9.2M-1.6 4.4-1-1.8H1l.6 6.2M-.4-1.8C-2.4-3-1.2-4.4.2-4.6c1.6-.2 3 .8 2.4 2"/>',
      coast: '<path d="M-5 3c1.2-1.2 2.3-1.2 3.4 0s2.3 1.2 3.4 0 2.3-1.2 3.2 0M-5-.2c1.2-1.2 2.3-1.2 3.4 0s2.3 1.2 3.4 0 2.3-1.2 3.2 0M-4.4-4.6h3.4L0-2.6"/>',
      pass: '<path d="M-5 3.8-2-2l2.1 3.5L2-1.2l3 5M0-4.5v3.2M-1.3-3.2h2.6"/>',
      regiment: '<path d="M-4-4 4 4M4-4-4 4M-4.6 1.8-1.8 4.6M4.6 1.8 1.8 4.6"/>',
      market: '<path d="M0-4.6v9.2M-4.4-2.6h8.8M-4.4-2.6-5.6 1a1.6 1.6 0 0 0 2.4 0ZM4.4-2.6 3.2 1a1.6 1.6 0 0 0 2.4 0ZM-2.4 4.6h4.8"/>',
      fleet: '<path d="M-4.5 1.5h9L3 4H-3ZM0 1.5V-5M0-5 3.5-.5H0M0-4-3-.5h3"/>',
      landmark: '<path d="M0 5C-3.2 1.6-4.4-.4-4.4-2.3A4.4 4.4 0 0 1 0-6.7a4.4 4.4 0 0 1 4.4 4.4C4.4-.4 3.2 1.6 0 5ZM0-3.8a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2Z"/>',
    };
    // An icon an author chose for a pin, or a route site's (web/pin-icons.js).
    return glyphs[icon] || globalThis.AtlasPinIcons?.glyph?.(icon) || glyphs.landmark;
  }

  /* A layer's name in the reader's language: a division level's from the
     message the server sent beside it (world/divisions.py level_label), the
     rest from the catalogue (web/map-political-layers.js layerName). */
  function layerName(row) {
    const said = globalThis.AtlasInterfaceLanguage?.say;
    return row.i18n?.label && said ? said(row.i18n.label, row.label) : t(row.label);
  }

  /* Why a Landmarks layer cannot be ticked. English reads its name in
     lower case inside the sentence; other languages quote it as shown. */
  function emptyLayerReason(row) {
    const name = layerName(row);
    const english = (globalThis.__atlasInterfaceLanguage?.language?.() || 'en') === 'en';
    return t('No {layer} are available in this world.', { layer: english ? name.toLowerCase() : name });
  }

  /* The sheet's projection module, when the page has loaded it. */
  const lens = () => globalThis.AtlasMapProjection || null;

  /* A saved line in degrees ([lon, lat] points) as the runs it is drawn in
     on a plate `width` x `height`: walked in short steps and parted at every
     cut of a butterfly or the icosahedron (map-projection.js lineRuns), then
     broken where a step still jumps a quarter of the sheet (the seam of a
     turned sheet, the double disk's rim). Each run is a list of {x, y}. */
  function linePlateRuns(points, width, height, toFraction) {
    const projection = lens();
    const walked = projection?.activeLineRuns
      ? projection.activeLineRuns(points || [])
      : [(points || []).map(point => ({ lon: Number(point?.[0]), lat: Number(point?.[1]) }))];
    const runs = [];
    for (const stretch of walked) {
      let run = [];
      let previous = null;
      for (const point of stretch) {
        const fraction = toFraction?.(point.lat, ((point.lon + 540) % 360) - 180);
        if (!fraction || !Number.isFinite(fraction.x) || !Number.isFinite(fraction.y)) {
          if (run.length > 1) runs.push(run);
          run = [];
          previous = null;
          continue;
        }
        if (previous && (Math.abs(fraction.x - previous.x) > 0.25 || Math.abs(fraction.y - previous.y) > 0.25)) {
          if (run.length > 1) runs.push(run);
          run = [];
        }
        run.push({ x: fraction.x * width, y: fraction.y * height });
        previous = fraction;
      }
      if (run.length > 1) runs.push(run);
    }
    return runs;
  }

  /* A filled area's ring in degrees as its pieces on the plate, each a list
     of [x, y]: on a butterfly or the icosahedron clipped to each face it
     reaches (map-projection.js ringPieces), so it is filled up to the lobes'
     edges and never as one ring spanning the gap; on other sheets the ring
     as it is. */
  function ringPlatePieces(ring, width, height, toFraction) {
    const projection = lens();
    const pieces = projection?.isActive?.() ? projection.activeRingPieces?.(ring || []) : null;
    if (pieces) return pieces.map(piece => piece.map(([x, y]) => [x * width, y * height]));
    const points = (ring || []).map(point => toFraction?.(Number(point?.[1]), Number(point?.[0])))
      .filter(fraction => fraction && Number.isFinite(fraction.x) && Number.isFinite(fraction.y))
      .map(fraction => [fraction.x * width, fraction.y * height]);
    return [points];
  }

  /* Rings in degrees as one path's data, each piece closed. */
  function ringsPlatePath(rings, width, height, toFraction) {
    return (rings || []).flatMap(ring => ringPlatePieces(ring, width, height, toFraction))
      .filter(piece => piece.length >= 3)
      .map(piece => `M${piece.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join('L')}Z`).join('');
  }

  /* A ring (or, open, a line) in degrees as one points attribute: the
     largest piece where a cut parts it. */
  function ringPlatePoints(ring, width, height, toFraction, closed = true) {
    const pieces = closed
      ? ringPlatePieces(ring, width, height, toFraction)
      : linePlateRuns(ring, width, height, toFraction).map(run => run.map(point => [point.x, point.y]));
    const span = piece => piece.reduce((total, point, index) => (index
      ? total + Math.hypot(point[0] - piece[index - 1][0], point[1] - piece[index - 1][1]) : 0), 0);
    const largest = pieces.reduce((best, piece) => (!best || span(piece) > span(best) ? piece : best), null) || [];
    return largest.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(' ');
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const storage = context.storage;
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const displayUnit = context.displayUnit || (() => '—');
    const currentUnits = context.currentUnits || (() => 'metric');
    const currentMapView = context.currentMapView || (() => null);
    const currentGeoFrame = context.currentGeoFrame || (() => null);
    const mapGeometry = context.mapGeometry || {};
    const syncMapMeasurementOverlay =
      context.syncMapMeasurementOverlay || (() => {});
    const syncEditorOverlay = context.syncEditorOverlay || (() => {});
    const claimWorldPanel = context.claimWorldPanel || (() => {});
    const selectMapView = context.selectMapView || (() => {});
    const setMapMeasureEnabled = context.setMapMeasureEnabled || (() => {});
    const defaultMapMouseHint = context.defaultMapMouseHint
      || (() => 'Hover for coordinates');
    const switchTab = context.switchTab || (() => {});
    const renderActiveCodexView = context.renderActiveCodexView || (() => {});
    const saveActiveRegionToCampaign =
      context.saveActiveRegionToCampaign || (() => {});
    const createRegionalProjectFromLens =
      context.createRegionalProjectFromLens || (() => {});
    const createOption = context.createOption
      || ((text, value) => ({ text, value }));
    const logWarn = context.logWarn || (() => {});
    // While the Sculptor is out the overlay is its editing layer: drawn in
    // the author's categories whether or not Landmarks is switched on, and
    // its markers belong to the Sculptor (sculpt-landmarks.js).
    const sculpting = () => Boolean(context.sculptLandmarks?.());
    const ownedListeners = [];
    let citiesChannel = null;
    const win = context.window || globalThis;
    let declutterTimer = null;
    let bakedNames = null;
    // The map's deep zoom (map-workspace.js DEEP_ZOOM).
    const ROUTE_ZOOM = 16;
    let initialized = false, regionRequest = 0;
    let regionReturn = null;
    let loadVersion = 0;
    // The place card last asked for while its places were still being read.
    let featureAsked = 0;
    let powerDrag = null;
    let powerSaving = false;
    let draggedPower = false;

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function loreOverlayStorageKey() {
      return `cartovox.loreOverlay.${state.activeWorldId || 'none'}`;
    }

    const politicalKeys = {realms: 'realm', states: 'states', counties: 'counties'};
    const politicalViews = Object.keys(politicalKeys);
    const politicalKey = () => politicalKeys[currentMapView()?.id];
    const isPoliticalMap = () => Boolean(politicalKey());
    const politicalDefaults = view => new Set(['realm_borders', 'provinces',
      ...(view === 'states' ? [] : ['divisions_2']),
      'capitals', 'settlements', 'ports', 'roads', 'sea_lanes', 'railways', 'river_services', 'walls', 'canals', 'dams', 'reservoirs',
      'drawn_realms', 'drawn_cities']);
    const overlayEnabled = () => isPoliticalMap()
      ? state[`${politicalKey()}OverlayEnabled`] !== false : state.loreOverlayEnabled;
    const overlayCategories = () => isPoliticalMap()
      ? (state[`${politicalKey()}OverlayCategories`] || politicalDefaults(currentMapView()?.id))
      : (state.loreOverlayCategories || new Set());
    let renderedMapView = null;
    let marks = null;
    const settlementKind = feature => feature.category === 'capitals' ? 'capital'
      : feature.category === 'ports' ? 'port' : feature.sheet_mark || 'settlement';
    const settlementCategories = new Set(['capitals', 'settlements', 'ports']);

    function markLegend(view) {
      if (!overlayEnabled() || elements.loreMapOverlay?.classList.contains('hidden')
          || ['civilization', 'landmarks_routes'].includes(view?.id)) return [];
      const selected = overlayCategories();
      const legend = {
        capitals: ['Capital', 'capital-star'], settlements: ['Settlement', 'dot'],
        ports: ['Port', 'port-anchor'], roads: ['Road', 'line'],
        sea_lanes: ['Sea lane', 'dashed'], railways: ['Railway', 'dashed'],
        river_services: ['River service', 'dashed'],
      };
      return (state.loreMapData?.categories || []).flatMap(category => {
        const entry = legend[category.id];
        if (!entry || !category.count || !selected.has(category.id)) return [];
        if (settlementCategories.has(category.id) && state.mapLettering?.icons === false) return [];
        return [{ label: entry[0], colour: category.colour, symbol: entry[1] }];
      });
    }

    function markAt(clientX, clientY, plate) {
      const data = state.loreMapData;
      const reading = win.AtlasMapMarkReading;
      if (!reading || !data || data.worldId !== state.activeWorldId || !plate?.width || !plate.height) return null;
      const view = currentMapView()?.id;
      const baked = view === 'civilization' || view === 'landmarks_routes';
      const overlay = overlayEnabled() && !elements.loreMapOverlay?.classList.contains('hidden');
      if (!baked && !overlay) return null;
      const categories = overlayCategories();
      if (!baked && ![...reading.roadCategories].some(category => categories.has(category))) return null;
      const projection = lens();
      const key = [view, projection?.activeId?.(), projection?.centreLongitude?.()].join('|');
      if (marks?.data !== data || marks.key !== key) {
        const places = (data.features || []).filter(feature => feature.sheet_mark
          && (view !== 'landmarks_routes' || feature.sheet_mark !== 'town')).flatMap(feature => {
          const fraction = mapGeometry.latLonToFraction(feature.lat, feature.lon);
          return fraction ? [{ ...feature, ...fraction, kind: feature.sheet_mark, place: true }] : [];
        });
        const routes = (data.routes || []).filter(route => reading.roadCategories.has(route.category))
          .flatMap(route => (route.segments || []).flatMap(segment =>
            linePlateRuns(segment, 1, 1, mapGeometry.latLonToFraction)
              .map(run => reading.line(route, run.map(({ x, y }) => [x, y])))));
        marks = { data, key, places, routes };
      }
      const x = (clientX - plate.left) / plate.width, y = (clientY - plate.top) / plate.height;
      return (baked && reading.hitPlace(marks.places, x, y, plate.width, plate.height))
        || reading.hitLine(marks.routes, x, y, plate.width, plate.height,
          row => baked || categories.has(row.category));
    }
    // A map of its own open over the World map (a disc, a continent, a
    // region: continent-maps.js): the landmarks are drawn on it.
    const ownMap = () => {
      const maps = globalThis.AtlasContinentMaps?.instance;
      return maps?.isOpen?.() ? maps : null;
    };
    /* What such a map draws from its own ground, with its own switches: its
       towns, roads and borders, which the World map's would only double. */
    const OWN_MAP_DRAWS = new Set(['capitals', 'settlements', 'ports', 'roads', 'sea_lanes',
      'realm_borders', 'provinces']);
    const ownMapDraws = category => OWN_MAP_DRAWS.has(category) || String(category).startsWith('divisions');
    // Named on such a map beside their mark: the author's and the rare ones.
    const OWN_MAP_NAMED = new Set(['hotspots', 'wonders', 'story_pins', 'author_labels', 'passes',
      'drawn_cities', 'imported_notes']);

    function saveLoreOverlayChoices() {
      if (!state.activeWorldId) return;
      try {
        storage?.setItem(loreOverlayStorageKey(), JSON.stringify({
          enabled: state.loreOverlayEnabled,
          lettering: state.mapLettering,
          categories: Array.from(state.loreOverlayCategories),
          // Every category the author has been offered, so one added later
          // arrives with its own default rather than unticked.
          known: Array.from(state.loreOverlayKnown || []),
          sculpt: state.sculptLandmarks === true,
          realm_enabled: state.realmOverlayEnabled !== false,
          realm_categories: Array.from(state.realmOverlayCategories || politicalDefaults('realms')),
          political: Object.fromEntries(['states', 'counties'].map(view => [view, {
            enabled: state[`${view}OverlayEnabled`] !== false,
            categories: Array.from(state[`${view}OverlayCategories`] || politicalDefaults(view)),
          }])),
        }));
      } catch (_) { /* local persistence may be unavailable */ }
    }

    function restoreLoreOverlayChoices(data) {
      let saved = null;
      try {
        saved = JSON.parse(storage?.getItem(loreOverlayStorageKey()) || 'null');
      } catch (_) { saved = null; }
      const valid = new Set((data.categories || []).map(row => row.id));
      const selected = Array.isArray(saved?.categories)
        ? saved.categories.filter(value => valid.has(value))
        : (data.categories || []).filter(
          row => row.default !== false).map(row => row.id);
      if (Array.isArray(saved?.categories) && Array.isArray(saved?.known)) {
        const known = new Set(saved.known);
        (data.categories || []).forEach(row => {
          if (!known.has(row.id) && row.default !== false) selected.push(row.id);
        });
      }
      state.loreOverlayCategories = new Set(selected);
      state.loreOverlayKnown = new Set(
        [...valid, ...(Array.isArray(saved?.known) ? saved.known : [])]);
      state.loreOverlayEnabled = Boolean(saved?.enabled);
      const lettering=saved?.lettering || {};
      state.mapLettering={text:lettering.text!==false,icons:lettering.icons!==false,fixedSize:lettering.fixedSize!==false,
        textSize:Math.max(.6,Math.min(1.8,Number(lettering.textSize)||1)),
        iconSize:Math.max(.6,Math.min(1.8,Number(lettering.iconSize)||1))};
      for (const view of politicalViews) {
        const key = view === 'realms' ? 'realm' : view;
        const choice = view === 'realms'
          ? {enabled: saved?.realm_enabled, categories: saved?.realm_categories}
          : saved?.political?.[view];
        const defaults = politicalDefaults(view);
        state[`${key}OverlayEnabled`] = choice?.enabled !== false;
        state[`${key}OverlayPanelOpen`] = false;
        const categories = new Set(Array.isArray(choice?.categories)
          ? choice.categories.filter(value => valid.has(value))
          : [...defaults].filter(value => valid.has(value)));
        // New subdivisions arrive with the map's defaults. Known layers
        // that the author switched off keep their choice.
        if (Array.isArray(choice?.categories) && Array.isArray(saved?.known)) {
          const known = new Set(saved.known);
          for (const id of defaults) if (valid.has(id) && !known.has(id)) categories.add(id);
        }
        state[`${key}OverlayCategories`] = categories;
      }
      state.sculptLandmarks = saved?.sculpt === true;
    }

    function activePowerId() {
      if (elements.loreFeatureCard?.classList.contains('hidden')) return null;
      const feature = state.loreMapData?.features?.find(row => row.id === state.activeLoreFeatureId);
      return feature?.power_id ? feature.id : null;
    }

    function refreshLoreOverlayVisibility() {
      const view = currentMapView();
      if (renderedMapView !== view?.id && state.loreMapData) { renderLoreOverlay(); return; }
      const canPlace = Boolean(
        view && view.layout === 'world-map' && view.inspectable !== false);
      const hotspots = (state.loreMapData?.features || []).some(row => row.category === 'hotspots')
        || Boolean(state.hotspotAreaDraft && !state.hotspotAreaDraft.map);
      const editing = sculpting();
      const enabled = overlayEnabled();
      const visible = (enabled || hotspots || editing || activePowerId()) && canPlace && state.loreMapData && !ownMap();
      elements.loreMapOverlay?.classList.toggle('is-sculpting', editing);
      // While a hotspot is being placed, a click inside an area places, not opens.
      elements.loreMapOverlay?.classList.toggle('is-placing', Boolean(context.hotspotPlacing?.()));
      elements.loreMapOverlay?.classList.toggle('hidden', !visible);
      elements.loreOverlayPanel?.classList.toggle(
        'hidden', !enabled || (isPoliticalMap() && !state[`${politicalKey()}OverlayPanelOpen`]));
      const button = doc.getElementById('btn-lore-overlay');
      button?.setAttribute('aria-pressed', String(Boolean(enabled)));
      if (button) {
        button.textContent = enabled
          ? t('Landmarks on') : t('Landmarks');
      }
      if (enabled && !canPlace && !ownMap()) {
        const note = doc.getElementById('lore-overlay-note');
        if (note) {
          note.textContent =
            t('Choose an inspectable whole-world map to place these coordinates.');
        }
      }
      // Placed (and its names decluttered) once, last, and only when shown:
      // a hidden overlay is placed afresh here when it next shows, and
      // placing it before and decluttering it after laid the whole page out
      // twice a call as a world opened.
      if (visible) syncLoreOverlay();
    }

    /* One cartographic hierarchy for every name on the overlay, culled by
       priority so no two names and no name and symbol overlap:

       1. The towns' symbols first, greatest first (a capital, then by
          people): a lesser town whose symbol would sit mostly under a
          greater one's waits for a closer look, its name with it.
       2. Then every name, greatest first (``nameRank``: a realm, a capital,
          a province, a city, a division, a town; within each by area or
          people). Each is tested against the names already kept and the
          World map's own names (web/map-names.js) in 96 px screen cells,
          and against the kept symbols. A town's name tries the four sides
          of its own symbol; an area's name (a realm's, a province's, a
          faith's) steps up or down by a line or two to the nearest place
          that covers no symbol. Where none is free, a realm's name keeps
          its place and the lesser towns under it give way; any other name
          waits for a closer look.

       A hidden overlay measures nothing, so this runs again once shown, and
       again when the map's fonts finish loading: measured in a fallback
       face, a name was narrower than it is drawn and overlapped its
       neighbour. A name's class is written only when its answer changes. */
    const DECLUTTER_CELL = 96;
    // The places a name may step to, in its own widths and lines, nearest first.
    const NAME_STEPS = [[0, -1], [0, 1], [-.25, 0], [.25, 0], [-.25, -1], [.25, -1], [-.25, 1], [.25, 1],
      [0, -2], [0, 2], [-.25, -2], [.25, -2], [-.25, 2], [.25, 2]];
    // A realm's name, which keeps its place over lesser towns, looks further.
    const REALM_STEPS = [...NAME_STEPS, [-.5, 0], [.5, 0], [-.5, -1], [.5, -1], [-.5, 1], [.5, 1],
      [0, -3], [0, 3], [-.25, -3], [.25, -3], [-.25, 3], [.25, 3]];
    // What covering a capital counts for against a lesser town.
    const CAPITAL_COVER = 100;
    // The towns whose symbols give way to a greater town's.
    const CULLED_MARKS = new Set(['capitals', 'settlements', 'ports']);
    // How much of a lesser symbol a greater one may cover before it yields.
    const MARK_OVERLAP = .3;
    // Screen pixels between a town's symbol and its name.
    const NAME_GAP = 3;
    /* What a political map names at each zoom (the map's own, 1 at fit):
       the realms at every zoom, their provinces from twice, the counties
       and baronies below them from four times (a level deeper, deeper
       still), the cities from twice and the towns from three times. At
       the whole world the Realms map was a wall of about 150 names. */
    const PROVINCE_ZOOM = 1.9;
    const DIVISION_ZOOM = 3.8;
    const DIVISION_LEVEL_ZOOM = 1.6;
    const CITY_ZOOM = 1.9;
    const TOWN_ZOOM = 2.8;
    /* At most this many names stand in any DENSITY_CELL-pixel square of the
       screen (counted at each name's middle), the greatest first, so a
       crowded realm reads as a few names rather than a block of type. */
    const DENSITY_CELL = 200;
    const DENSITY_LIMIT = 3;
    function zoomAllows(label, political) {
      if (!political) return true;
      const zoom = Math.max(1, Number(state.mapZoom) || 1);
      if (label.classList.contains('is-province')) return zoom >= PROVINCE_ZOOM;
      if (label.classList.contains('is-division')) {
        const level = Math.max(2, Number(label.dataset.level) || 2);
        return zoom >= DIVISION_ZOOM + (level - 2) * DIVISION_LEVEL_ZOOM;
      }
      return true;
    }
    function markZoomAllows(marker, political) {
      if (!political || !CULLED_MARKS.has(marker.dataset.loreCategory)) return true;
      const zoom = Math.max(1, Number(state.mapZoom) || 1);
      const tier = Math.floor(Number(marker.dataset.rank || 0) / 1e13);
      if (tier >= NAME_TIERS.capital) return true;
      return zoom >= (tier >= NAME_TIERS.city ? CITY_ZOOM : TOWN_ZOOM);
    }
    function bakedNameBoxes() {
      const image = elements.activeMapImg;
      const source = image?.getAttribute?.('src');
      const view = currentMapView();
      if (!source || !view?.id?.startsWith('style_') || view.key_mode || !image.complete
          || !image.naturalWidth || !request) return [];
      // A complete sharpening batch replaces the visible style with
      // name-free windows. The live names occupy their own screen boxes.
      if (state.mapSharpened?.source === 'style' && !state.mapSharpening) return [];
      if (bakedNames?.source === source) return bakedNames.boxes;
      const target = new win.URL(source, win.location.href);
      target.searchParams.set('label_boxes', '1');
      const entry = { source, boxes: [] };
      bakedNames = entry;
      request(`${target.pathname}${target.search}`).then(response =>
        response.ok ? response.json() : null).then(result => {
        if (bakedNames !== entry || image.getAttribute('src') !== source) return;
        entry.boxes = result?.boxes || [];
        declutterLater();
      }).catch(() => {});
      return entry.boxes;
    }

    let fontsWatched = false;
    function declutterProvinceNames() {
      win.clearTimeout?.(declutterTimer);
      declutterTimer = null;
      const overlay = elements.loreMapOverlay;
      setLettering(overlay);
      if (!fontsWatched && doc.fonts?.ready?.then) {
        fontsWatched = true;
        doc.fonts.ready.then(() => declutterLater()).catch(() => {});
      }
      const labels = [...(overlay?.querySelectorAll(
        '.lore-label.is-province, .lore-label.is-division, .lore-label.is-realm, '
        + '.lore-label.is-religion, .lore-label.is-culture, .lore-place-name') || [])];
      const cells = new Map();
      const symbols = new Map();
      const crowded = new Set();
      const steps = new Map();
      const span = (low, high) => [Math.floor(low / DECLUTTER_CELL), Math.floor(high / DECLUTTER_CELL)];
      const near = box => {
        const [x0, x1] = span(box.left, box.right);
        const [y0, y1] = span(box.top, box.bottom);
        const keys = [];
        for (let x = x0; x <= x1; x += 1) for (let y = y0; y <= y1; y += 1) keys.push(`${x},${y}`);
        return keys;
      };
      const file = (index, box) => near(box).forEach(key => {
        if (index.has(key)) index.get(key).push(box); else index.set(key, [box]);
      });
      const meets = (box, other) => box.left < other.right && box.right > other.left
        && box.top < other.bottom && box.bottom > other.top;
      const hits = (index, box) => near(box).some(key => index.get(key)?.some(other => meets(box, other)));
      const shared = (box, other) => Math.max(0, Math.min(box.right, other.right) - Math.max(box.left, other.left))
        * Math.max(0, Math.min(box.bottom, other.bottom) - Math.max(box.top, other.top));
      // A symbol filed in two cells is one symbol; a town's name does not
      // count its own.
      const coveredBy = (box, own = null) => new Set(near(box).flatMap(key =>
        (symbols.get(key) || []).filter(other => other.marker !== own && meets(box, other))));
      const covered = (box, own) => [...coveredBy(box, own)]
        .reduce((sum, town) => sum + (town.capital ? CAPITAL_COVER : 1), 0);
      const moved = (box, dx, dy) => ({ left: box.left + dx, right: box.right + dx,
        top: box.top + dy, bottom: box.bottom + dy });
      const rectOf = rect => ({ left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom });
      // The towns a realm's name prints over at its last place: hidden.
      const under = new Set();
      // Each name is measured where it stands, not where it last stepped to.
      const textOf = label => (label.classList.contains('lore-label')
        ? label.querySelector('.lore-label-text') : label);
      labels.forEach(label => {
        if (label.dataset.nameStep) textOf(label)?.removeAttribute('transform');
      });
      // A name stands only within the map's window and on the drawn world,
      // never off either edge: the map's edge counts as a name already set.
      const frame = doc.getElementById?.('map-viewport')?.getBoundingClientRect?.();
      const plate = mapGeometry.geoRectForImage?.(elements.activeMapImg, currentGeoFrame());
      const onWorld = (x, y) => !plate || !mapGeometry.pointToLatLon
        || Boolean(mapGeometry.pointToLatLon(plate, x, y));
      // On a butterfly or the icosahedron a name must also stand on one
      // piece of the sheet: read along its middle and edges, no point may
      // fall in the gap between two lobes, and no two neighbours may lie on
      // faces the sheet has parted, however narrow the gap.
      const projection = globalThis.AtlasMapProjection;
      const faceted = Boolean(plate && mapGeometry.pointToLatLon && projection?.isActive?.()
        && projection.activeOutlines?.() && projection.activeTears);
      const whole = box => {
        if (!faceted) return true;
        if (projection.isAtlasProjection?.(projection.activeId?.())) {
          return projection.atlasBoxOnSheet(projection.activeId?.(),
            (box.left - plate.left) / plate.width, (box.top - plate.top) / plate.height,
            (box.right - plate.left) / plate.width, (box.bottom - plate.top) / plate.height);
        }
        const across = Math.max(2, Math.ceil((box.right - box.left) / 6));
        for (const y of [box.top, (box.top + box.bottom) / 2, box.bottom]) {
          let previous = null;
          for (let k = 0; k <= across; k += 1) {
            const at = mapGeometry.pointToLatLon(plate, box.left + (box.right - box.left) * k / across, y);
            if (!at) return false;
            if (previous && projection.activeTears(previous.lon, previous.lat, at.lon, at.lat)) return false;
            previous = at;
          }
        }
        return true;
      };
      const inside = box => (!frame || (box.left >= frame.left && box.right <= frame.right
        && box.top >= frame.top && box.bottom <= frame.bottom))
        && onWorld(box.left, box.top) && onWorld(box.right, box.top)
        && onWorld(box.left, box.bottom) && onWorld(box.right, box.bottom) && whole(box);
      const political = isPoliticalMap();
      // On a whole-world Realms sheet, leave visible land between names and
      // capital symbols. Ease the extra spacing away as provinces come into view.
      const zoom = Math.max(1, Number(state.mapZoom) || 1);
      const fit = currentMapView()?.id === 'realms'
        ? Math.max(0, (PROVINCE_ZOOM - zoom) / (PROVINCE_ZOOM - 1)) : 0;
      const fitNames = new Map(), fitMarks = new Map();
      const padded = (box, x, y) => ({left: box.left - x, right: box.right + x,
        top: box.top - y, bottom: box.bottom + y});
      // How many names stand in each DENSITY_CELL square, by their middles.
      const density = new Map();
      const densityKey = box => `${Math.floor((box.left + box.right) / 2 / DENSITY_CELL)},`
        + `${Math.floor((box.top + box.bottom) / 2 / DENSITY_CELL)}`;
      const roomy = box => (density.get(densityKey(box)) || 0) < DENSITY_LIMIT
        && (!fit || !hits(fitNames, box));
      const count = box => {
        const key = densityKey(box);
        density.set(key, (density.get(key) || 0) + 1);
        if (fit) file(fitNames, padded(box, 24 * fit, 18 * fit));
      };
      // The World map's own names are kept already, and the workspace's
      // panels over the map hide what is under them: the overlay's names
      // step clear of both (web/map-names.js CHROME_SELECTOR).
      doc.querySelectorAll?.('.map-name-layer .map-name')?.forEach(name => {
        const rect = name.getBoundingClientRect?.();
        if (rect?.width) file(cells, rectOf(rect));
      });
      if (plate && labels.length) {
        for (const [left, top, right, bottom] of bakedNameBoxes()) {
          const box = {
            left: Math.max(frame?.left ?? -Infinity, plate.left + left * plate.width),
            top: Math.max(frame?.top ?? -Infinity, plate.top + top * plate.height),
            right: Math.min(frame?.right ?? Infinity, plate.left + right * plate.width),
            bottom: Math.min(frame?.bottom ?? Infinity, plate.top + bottom * plate.height),
          };
          if (box.right > box.left && box.bottom > box.top) file(cells, box);
        }
      }
      const chrome = win.AtlasMapNames?.CHROME_SELECTOR;
      if (chrome) {
        doc.querySelectorAll?.(chrome)?.forEach(panel => {
          const rect = panel.getBoundingClientRect?.();
          if (rect?.width && panel.offsetParent) file(cells, rectOf(rect));
        });
      }
      // 1. The symbols, greatest first.
      const crowdedMarks = new Set();
      const ringOf = new Map();
      [...(overlay?.querySelectorAll('.lore-marker:not(.lore-label)') || [])]
        .map(marker => ({ marker, ring: marker.querySelector('.lore-marker-ring') }))
        .filter(row => row.ring)
        .sort((a, b) => Number(b.marker.dataset.rank || 0) - Number(a.marker.dataset.rank || 0))
        .forEach(({ marker, ring }) => {
          // A town too small for this zoom waits for a closer look.
          if (!markZoomAllows(marker, political)) {
            crowdedMarks.add(marker);
            return;
          }
          const rect = ring.getBoundingClientRect();
          if (!rect.width) return;
          const box = rectOf(rect);
          const area = Math.max(1, (box.right - box.left) * (box.bottom - box.top));
          if (CULLED_MARKS.has(marker.dataset.loreCategory)) {
            if ((fit && hits(fitMarks, box))
                || [...coveredBy(box)].some(other => shared(box, other) > MARK_OVERLAP * area)) {
              crowdedMarks.add(marker);
              return;
            }
            if (fit) file(fitMarks, padded(box, 16 * fit, 16 * fit));
          }
          ringOf.set(marker, box);
          file(symbols, { ...box, marker, capital: marker.dataset.loreCategory === 'capitals' });
        });
      // 2. The names, greatest first.
      labels.sort((a, b) => Number(b.dataset.rank || 0) - Number(a.dataset.rank || 0)).forEach(label => {
        const marker = label.closest('.lore-marker');
        // A hidden town's own name takes no room.
        if (under.has(marker) || crowdedMarks.has(marker)) return;
        // A province's or a county's name below its zoom waits for it.
        if (!zoomAllows(label, political)) {
          crowded.add(label);
          return;
        }
        const box = rectOf(label.getBoundingClientRect());
        if (!(box.right > box.left)) return;
        if (!label.classList.contains('lore-label')) {
          // A town's name: right of its symbol, else left, above or below.
          const ring = ringOf.get(marker);
          const width = box.right - box.left;
          const height = box.bottom - box.top;
          const middle = ring ? (ring.left + ring.right - width) / 2 - box.left : 0;
          const sides = ring ? [[0, 0], [ring.left - NAME_GAP - width - box.left, 0],
            [middle, ring.top - NAME_GAP - height - box.top],
            [middle, ring.bottom + NAME_GAP - box.top]] : [[0, 0]];
          const side = sides.find(([dx, dy]) => {
            const place = moved(box, dx, dy);
            return !hits(cells, place) && !covered(place, marker) && inside(place) && roomy(place);
          });
          if (!side) {
            crowded.add(label);
            return;
          }
          if (side[0] || side[1]) steps.set(label, side);
          file(cells, moved(box, side[0], side[1]));
          count(moved(box, side[0], side[1]));
          return;
        }
        let placed = box;
        let cover = covered(box);
        const realm = label.classList.contains('is-realm');
        // A name over a cut of the sheet first steps onto one piece of it,
        // the nearest step that stands whole.
        if (faceted && !whole(box)) {
          const step = (realm ? REALM_STEPS : NAME_STEPS).find(([across, down]) => inside(moved(box,
            across * (box.right - box.left), down * (box.bottom - box.top))));
          if (step) {
            const dx = step[0] * (box.right - box.left);
            const dy = step[1] * (box.bottom - box.top);
            placed = moved(box, dx, dy);
            cover = covered(placed);
            steps.set(label, [dx, dy]);
          }
        }
        // Where the towns are too thick for any clear line, the name takes
        // the line that covers the fewest of them, a capital above all.
        for (const [across, down] of cover ? (realm ? REALM_STEPS : NAME_STEPS) : []) {
          const dx = across * (box.right - box.left);
          const dy = down * (box.bottom - box.top);
          const place = moved(box, dx, dy);
          const count = covered(place);
          if (count < cover && !hits(cells, place) && inside(place)) {
            placed = place;
            cover = count;
            steps.set(label, [dx, dy]);
            if (!count) break;
          }
        }
        if (hits(cells, placed) || !inside(placed) || !roomy(placed)) {
          crowded.add(label);
          steps.delete(label);
          return;
        }
        if (cover) {
          // Over a capital, or not a realm's: the name gives way.
          if (!realm || cover >= CAPITAL_COVER) {
            crowded.add(label);
            steps.delete(label);
            return;
          }
          coveredBy(placed).forEach(town => under.add(town.marker));
        }
        file(cells, placed);
        count(placed);
      });
      overlay?.querySelectorAll('.lore-marker:not(.lore-label)').forEach(marker => {
        if (marker.classList.contains('is-under-name') !== under.has(marker)) marker.classList.toggle('is-under-name');
        if (marker.classList.contains('is-crowded-mark') !== crowdedMarks.has(marker)) {
          marker.classList.toggle('is-crowded-mark');
        }
      });
      labels.forEach(label => {
        if (label.classList.contains('is-crowded') !== crowded.has(label)) label.classList.toggle('is-crowded');
        const text = textOf(label);
        const shift = steps.get(label);
        if (!text || !shift) {
          delete label.dataset.nameStep;
          return;
        }
        // The step is in screen pixels; the name is drawn in its mark's own
        // units, which the zoom and the lettering size scale.
        const screen = text.getBoundingClientRect().height;
        const ratio = screen ? text.getBBox().height / screen : 0;
        text.setAttribute('transform', `translate(${(shift[0] * ratio).toFixed(2)} ${(shift[1] * ratio).toFixed(2)})`);
        label.dataset.nameStep = shift.join(' ');
      });
    }

    /* The lettering the overlay's names and symbols are set in for the look
       under them, as web/map-names.js sets the World map's own names: dark
       ink on a paper halo on a light map, light ink on a dark halo on the
       dark looks and Natural colour, and the plain orbital lettering on
       Satellite (map-appearance.css). */
    const DARK_LETTERING = new Set(['satellite', 'graphical', 'blueprint', 'night']);
    const PAPER_LETTERING = new Set(['paper', 'parchment', 'vintage', 'fantasy', 'woodcut',
      'portolan', 'admiralty', 'ink_wash', 'watercolour']);
    function setLettering(overlay) {
      if (!overlay?.dataset) return;
      const look = doc.getElementById?.('map-style-select')?.value || '';
      const lettering = DARK_LETTERING.has(look) || currentMapView()?.id === 'natural_colour' ? 'dark'
        : PAPER_LETTERING.has(look) ? 'paper' : 'atlas';
      if (overlay.dataset.lettering !== lettering) overlay.dataset.lettering = lettering;
    }

    /* A name's place in the one hierarchy (``declutterProvinceNames``):
       its tier, then its area or its people within the tier. */
    const NAME_TIERS = { realm: 6, capital: 5, province: 4, city: 3, religion: 3, culture: 3,
      division: 2, town: 1 };
    function nameRank(tier, size) {
      return (NAME_TIERS[tier] || 1) * 1e13 + Math.min(9.9e12, Math.max(0, Number(size) || 0));
    }

    /* Fixed-size lettering: the stage is scaled by the zoom, so each mark's
       body (inside the mark's own translate) is scaled by the inverse, about
       its anchor (map-appearance.css). A zoom step writes that one property
       per mark and nothing else; which names give way is settled once the
       hand stops. Not a custom property on the overlay: every element under
       it inherits one, so a single write restyled the whole overlay. Every
       mark, hidden names too: a crowded name left at the old scale made each
       frame's raster about half as long again. Both were measured in
       docs/scientific-evidence/map-pan-zoom-2026-10-18. */
    function scaleLettering() {
      const scale = state.mapLettering?.fixedSize !== false
        ? String(1 / Math.max(.01, state.mapZoom || 1)) : '';
      elements.loreMapOverlay?.querySelectorAll('.lore-marker-body').forEach(body => {
        if (body.style.scale !== scale) body.style.scale = scale;
      });
      // A road grows with the zoom as the square root of it, so the ranks
      // still read apart, and stops growing at the deep zoom where town
      // plans show (map-town-plans.js). Grown with the zoom itself, a road
      // was a band 29 px wide at the deep zoom, covering the sharpened
      // ground's rivers it ran beside.
      const zoom = Math.max(1, state.mapZoom || 1);
      const routes = String(Math.sqrt(Math.min(zoom, ROUTE_ZOOM)) / zoom);
      const svg = elements.loreMapOverlay;
      if (svg && svg.style.getPropertyValue('--lore-route-scale') !== routes) {
        svg.style.setProperty('--lore-route-scale', routes);
      }
    }

    function declutterLater() {
      win.clearTimeout?.(declutterTimer);
      declutterTimer = win.setTimeout?.(declutterProvinceNames, 140) ?? null;
    }

    /* A town's name in the script of the tongue it was named in, drawn
       under its mark from the tongue's hand (world/lore_map.py scripts):
       each sign a path, set one after the other and slanted as the hand
       leans, its letters in the tooltip. */
    function scriptName(feature, hands, colour = '#e8dcc0') {
      const hand = hands[feature.script?.tongue];
      if (!hand) return '';
      let at = 0;
      const paths = (feature.script.signs || []).map(unit => {
        if (!unit) { at += 10; return ''; }
        const sign = hand.signs?.[unit];
        if (!sign) return '';
        const path = `<path transform="translate(${at.toFixed(1)} 0)" d="${escapeHtml(sign.d)}"/>`;
        at += Number(sign.advance) || 12;
        return path;
      }).join('');
      const width = Math.max(0, at - 4);
      const scale = 0.55;
      const slant = Number(hand.slant) ? ` skewX(${-Number(hand.slant)})` : '';
      return `<g class="lore-marker lore-script-name" tabindex="0" role="button"
                 aria-label="${escapeHtml(feature.summary || feature.name)}" data-tip="Inspect this feature and its local details on the map." data-lore-feature="${escapeHtml(feature.id)}"
                 data-lat="${Number(feature.lat)}" data-lon="${Number(feature.lon)}" style="--marker-colour:${escapeHtml(colour)}">
                <g class="lore-marker-body"><g class="lore-script-signs"
                   transform="translate(${(-width * scale / 2).toFixed(1)} 8) scale(${scale})${slant}">${paths}</g></g>
                <title>${escapeHtml(feature.summary || feature.name)}</title>
              </g>`;
    }

    function renderLoreOverlay() {
      const data = state.loreMapData;
      const svg = elements.loreMapOverlay;
      const choices = elements.loreOverlayCategories;
      if (!data || !svg || !choices) return;
      const lettering=state.mapLettering || {text:true,icons:true,fixedSize:true,textSize:1,iconSize:1};
      svg.classList.toggle('hide-text',!lettering.text);
      svg.classList.toggle('hide-symbols',!lettering.icons);
      svg.classList.toggle('is-fixed-lettering',lettering.fixedSize !== false);
      svg.style.setProperty('--lore-text-size',lettering.textSize);
      svg.style.setProperty('--lore-icon-size',lettering.iconSize);
      for (const key of ['text','icons','fixedSize','textSize','iconSize']) {
        const input=doc.getElementById('map-lettering-'+key);
        if (input) { if (input.type==='checkbox') input.checked=lettering[key]; else input.value=lettering[key]; }
      }
      renderedMapView = currentMapView()?.id;
      const selected = overlayCategories();
      const colour = new Map(
        (data.categories || []).map(row => [row.id, row.colour]));
      const always = new Set((data.categories || []).filter(row => row.always).map(row => row.id));
      choices.innerHTML = (data.categories || []).filter(category => !category.always).map(category => `
        <label>
          <input type="checkbox" data-tip="${escapeHtml(t('Show or hide {name} on the map.', {name: layerName(category)}))}" data-lore-category="${escapeHtml(category.id)}"
                 ${selected.has(category.id) ? 'checked' : ''}
                 ${!category.count ? `disabled data-disabled-reason="${escapeHtml(emptyLayerReason(category))}"`
                   : ownMap() && ownMapDraws(category.id) ? `disabled data-disabled-reason="${escapeHtml(t('This map draws its own towns, roads and borders: use the switches on the map.'))}"` : ''}>
          <i class="${category.geometry === 'line' ? 'is-route' : ''}"
             style="--marker-colour:${escapeHtml(category.colour)}"></i>
          <span>${escapeHtml(layerName(category))}</span>
          <em>${deviceNumber(Number(category.count || 0))}</em>
        </label>`).join('');
      // Hotspots are the author's navigation and show with or without the
      // Landmarks overlay; everything else follows it and its filters.
      const drawn = overlayEnabled() || sculpting();
      const activePower = activePowerId();
      const allVisible = (data.features || []).filter(feature => always.has(feature.category)
        || feature.id === activePower || (drawn && selected.has(feature.category)));
      // Hundreds of marks: only those near the view are put in the overlay.
      const visible = cullToView(allVisible, activePower);
      const visibleRoutes = drawn ? (data.routes || []).filter(route =>
        selected.has(route.category)) : [];
      renderRelationsChoice();
      // Every realm tinted by its stance toward the chosen one, under the
      // routes and marks (world/realm_shapes.py, world/diplomacy.py).
      const tints = relationTints();
      const tintMarkup = tints.map(row =>
        `<path class="lore-realm-tint${row.chosen ? ' is-chosen' : ''}" data-realm-shape="${row.index}"
               fill-rule="evenodd" style="--tint:${escapeHtml(row.colour)}"><title>${escapeHtml(row.title)}</title></path>`).join('');
      // A road's kind and a railway's ties are drawn by its class
      // (world/route_kinds.py); a railway is its line and a path of ties,
      // a wall a dark casing, its stone line and the teeth on one side.
      const routeParts = route => (route.category === 'railways' ? ['', ' is-ties']
        : route.category === 'walls' ? [' is-casing', '', ' is-teeth']
          : route.category === 'river_services' ? ['', ' is-chevrons']
          // A canal or a dam the author built: a dark casing under its line.
          : ['canals', 'dams'].includes(route.category) ? [' is-casing', ''] : ['']);
      const routeMarkup = visibleRoutes.flatMap(route =>
        (route.segments || []).flatMap((_segment, index) =>
          routeParts(route).map(extra =>
          `<path class="lore-route is-${escapeHtml(route.category)} is-kind-${escapeHtml(route.kind || '')}${extra}"
               data-lore-route="${escapeHtml(route.id)}"
               data-route-segment="${index}"${['canals', 'dams'].includes(route.category) && !extra ? ' tabindex="0" role="button"' : ''}
               style="--marker-colour:${escapeHtml(colour.get(route.category) || '#c0956d')}">
             <title>${escapeHtml(route.name)}</title>
           </path>`))).join('')
        // A wall's name lies along the middle of its longest stretch, on the
        // side away from its teeth (placed by syncLoreOverlay), and keeps
        // its size as the map zooms, as the other names do.
        + visibleRoutes.filter(route => route.category === 'walls')
          .map(route => `<g class="lore-wall-label" data-lore-wall="${escapeHtml(route.id)}">
              <g class="lore-marker-body"><text class="lore-wall-name" text-anchor="middle"
                style="--marker-colour:${escapeHtml(colour.get('walls') || '#d8c7ad')}">${escapeHtml(route.name)}</text></g>
            </g>`).join('');
      // Where an imported map's faiths and peoples are held, filled under
      // the routes; each area in its own colour when the file gave one.
      const areaFills = drawn ? (data.areas || []).filter(area =>
        selected.has(area.category)).map(area =>
        `<path class="lore-area is-${escapeHtml(area.category)}" data-lore-area="${escapeHtml(area.id)}"
               fill-rule="evenodd" style="--tint:${escapeHtml(area.colour || colour.get(area.category) || '#b69ae0')}"><title>${escapeHtml(area.name)}</title></path>`).join('') : '';
      // Realms' names sized by their area, the largest a third larger than
      // the smallest, on a log scale (the one type hierarchy).
      const realmAreas = allVisible.filter(feature => feature.label_kind === 'realm')
        .map(feature => Math.log(Math.max(1, Number(feature.area_km2) || 1)));
      const areaLow = realmAreas.length ? Math.min(...realmAreas) : 0;
      const areaSpan = realmAreas.length ? Math.max(...realmAreas) - areaLow : 0;
      const nameScale = feature => (feature.label_kind !== 'realm' || !(areaSpan > 0) ? 1
        : .9 + .45 * (Math.log(Math.max(1, Number(feature.area_km2) || 1)) - areaLow) / areaSpan).toFixed(3);
      const markerMarkup = visible.map(feature => {
        if (feature.category === 'script_names') return scriptName(feature, data.scripts || {}, colour.get('script_names'));
        const named = ['province', 'division', 'realm', 'religion', 'culture'].includes(feature.label_kind);
        if (feature.category === 'author_labels' || named) {
          // A hand-written label is its text, not a symbol with a tooltip;
          // so is a realm's or a province's name, set where its land is.
          const centred = named;
          return `<g class="lore-marker lore-label is-${escapeHtml(feature.label_kind || 'place')}"
                     data-rank="${nameRank(feature.label_kind, feature.area_km2)}"
                     ${feature.level ? `data-level="${Number(feature.level)}"` : ''}
                     tabindex="0" role="button"
                     aria-label="${escapeHtml(feature.name)}" data-tip="Inspect this feature and its local details on the map." data-lore-feature="${escapeHtml(feature.id)}"
                     data-lat="${Number(feature.lat)}" data-lon="${Number(feature.lon)}"
                    style="--marker-colour:${escapeHtml(colour.get(feature.category) || '#f3d58a')};--name-scale:${nameScale(feature)}">
                    <g class="lore-marker-body">
                      <circle class="lore-label-anchor" r="2.4"></circle>
                      <text class="lore-label-text" text-anchor="middle" dy="${centred ? '0.35em' : '-7'}">${escapeHtml(feature.name)}</text>
                    </g>
                    <title>${escapeHtml(feature.name)}</title>
                  </g>`;
        }
        // A town the author built as a city is drawn at the size its city
        // holds now (world/city_world.py map_marks): a town grown to a
        // metropolis outranks the capitals round it.
        const built = feature.city?.size;
        const radius = built === 'metropolis' ? 7.8
          : feature.category === 'capitals' || feature.category === 'wonders' || built === 'city' ? 6.2
            : 4.6;
        // A river town's city stands on its drawn river, off the cell's centre the
        // place is recorded at: its dot is drawn where the city's market is.
        const centre = Array.isArray(feature.city?.centre) ? feature.city.centre : null;
        // Its place in the one hierarchy: a capital, a city, a town.
        const rank = nameRank(feature.category === 'capitals' ? 'capital'
          : built === 'metropolis' || built === 'city' ? 'city' : 'town', feature.city?.people);
        // A pin the author coloured keeps its coloured disc; the rest are
        // engraved, ink on the map's paper (styles.css .lore-marker).
        return `<g class="lore-marker${feature.colour ? ' has-own-colour' : ''}" tabindex="0" role="button"
                   data-rank="${rank}"
                   aria-label="${escapeHtml(feature.name)}" data-tip="Inspect this feature and its local details on the map." data-lore-feature="${escapeHtml(feature.id)}"
                   data-lore-category="${escapeHtml(feature.category || '')}"
                   ${feature.power_id ? `data-power-id="${escapeHtml(feature.power_id)}"` : ''}
                   data-lat="${Number(centre ? centre[1] : feature.lat)}" data-lon="${Number(centre ? centre[0] : feature.lon)}"
                  style="--marker-colour:${escapeHtml(feature.colour || colour.get(feature.category) || '#e4b85f')}">
                  <g class="lore-marker-body">
                    <circle class="lore-marker-ring" r="${radius}"></circle>
                    <g class="lore-marker-glyph">${markerGlyph(feature.icon)}</g>
                    ${isPoliticalMap() && ['capitals', 'settlements', 'ports'].includes(feature.category)
                      ? `<text class="lore-label-text lore-place-name" data-rank="${rank}" x="${radius + 3}" dy="4">${escapeHtml(feature.name)}</text>` : ''}
                  </g>
                  <title>${escapeHtml(feature.name)}</title>
                </g>`;
      }).join('');
      // A hotspot drawn as an area is its outline under its pin, and the
      // outline being drawn is shown as it grows.
      const areaMarkup = visible.filter(feature => Array.isArray(feature.area)).map(feature =>
        `<path class="lore-hotspot-area" data-lore-feature="${escapeHtml(feature.id)}"
                  data-area-points="${escapeHtml(JSON.stringify(feature.area))}"
                  style="--marker-colour:${escapeHtml(colour.get(feature.category) || '#f2c14e')}">
           <title>${escapeHtml(feature.name)}</title></path>`).join('');
      const draft = state.hotspotAreaDraft && !state.hotspotAreaDraft.map ? state.hotspotAreaDraft.points : [];
      const draftMarkup = draft.length ? `<g class="lore-hotspot-draft">
          <${draft.length > 2 ? 'polygon' : 'polyline'} data-area-points="${escapeHtml(JSON.stringify(draft))}"></${draft.length > 2 ? 'polygon' : 'polyline'}>
          ${draft.map(([lon, lat]) => `<g class="lore-draft-point" data-lat="${Number(lat)}" data-lon="${Number(lon)}"><circle class="lore-marker-body" r="4"></circle></g>`).join('')}
        </g>` : '';
      svg.innerHTML = tintMarkup + areaFills + routeMarkup + areaMarkup + markerMarkup + draftMarkup;
      // Placed by refreshLoreOverlayVisibility below, once it is shown;
      // placed here as well, it was laid out twice for every drawing.
      syncOwnMap(allVisible, visibleRoutes, colour);
      // The server's note explains the overlay; the panel keeps the line
      // for the one state worth saying (a map it cannot place on).
      const note = doc.getElementById('lore-overlay-note');
      if (note) note.textContent = '';
      refreshLoreOverlayVisibility();
      if (!ownMap()) win.renderMapLayerLegend?.(currentMapView());
    }

    /* The landmarks on a map of its own, drawn through its plane: those it
       does not draw itself, a click on one opening its card. */
    function syncOwnMap(features, routes, colour) {
      const maps = ownMap();
      if (!maps?.setToolLayer) return;
      const points = features.filter(feature => !ownMapDraws(feature.category)).map(feature => ({
        id: feature.id, lat: Number(feature.lat), lon: Number(feature.lon),
        colour: colour.get(feature.category) || '#e4b85f',
        label: OWN_MAP_NAMED.has(feature.category) ? feature.name : '' }));
      const lines = routes.filter(route => !ownMapDraws(route.category)).flatMap(route =>
        (route.segments || []).map(points => ({ points, colour: colour.get(route.category) || '#c0956d', width: 1.6 })));
      maps.setToolLayer('landmarks', points.length || lines.length
        ? { points, lines, onPick: id => openLoreFeature(id) } : null);
    }

    function setMapLettering(value) {
      state.mapLettering = {...(state.mapLettering || {}), ...value};
      renderLoreOverlay();
      saveLoreOverlayChoices();
    }

    function previewMapLettering(value) {
      state.mapLettering = {...(state.mapLettering || {}), ...value};
      const svg = elements.loreMapOverlay;
      if (!svg) return;
      svg.style.setProperty('--lore-text-size', state.mapLettering.textSize ?? 1);
      svg.style.setProperty('--lore-icon-size', state.mapLettering.iconSize ?? 1);
      declutterLater();
    }

    /* The realm whose relations tint the map, and the realms' outlines. */
    function renderRelationsChoice() {
      const select = doc.getElementById('lore-overlay-relations');
      const key = doc.getElementById('lore-overlay-relations-key');
      if (!select) return;
      const lore = state.activeWorldData?.lore || {};
      const realms = (lore.realms || []).filter(row => row.id);
      if (state.relationsRealm && !realms.some(row => row.id === state.relationsRealm)) state.relationsRealm = '';
      const options = '<option value="" data-i18n="no realm">no realm</option>' + realms.map(row =>
        `<option value="${escapeHtml(row.id)}"${row.id === state.relationsRealm ? ' selected' : ''}>${escapeHtml(row.name)}</option>`).join('');
      if (select.innerHTML !== options) select.innerHTML = options;
      select.value = state.relationsRealm || '';
      select.disabled = !realms.length;
      if (key) {
        const stances = lore.diplomacy?.stances || [];
        key.innerHTML = state.relationsRealm && stances.length ? stances.map(row =>
          `<span><i style="--marker-colour:${escapeHtml(row.colour)}"></i>${escapeHtml(row.label)}</span>`).join('') : '';
      }
    }

    function relationTints() {
      if (!overlayEnabled() || !state.relationsRealm) return [];
      const shapes = state.realmShapes;
      if (!shapes || shapes.worldId !== state.activeWorldId
          || shapes.revision !== realmShapesRevision()) { loadRealmShapes(); return []; }
      const lore = state.activeWorldData?.lore || {};
      const chosen = (lore.realms || []).find(row => row.id === state.relationsRealm);
      if (!chosen) return [];
      const stances = new Map((lore.diplomacy?.stances || []).map(row => [row.id, row]));
      const toward = new Map((chosen.relations || []).map(row => [row.id, row.stance]));
      return (shapes.realms || []).map((shape, index) => {
        if (shape.id === chosen.id) return {index, chosen: true, colour: '#f3d58a', title: `${chosen.name}`};
        const stance = stances.get(toward.get(shape.id) || 'neutral') || {label: t('Neutral'), colour: '#b8b2a2'};
        return {index, chosen: false, colour: stance.colour, title: t('{realm}: {stance} toward {chosen}', { realm: shape.name, stance: t(stance.label), chosen: chosen.name })};
      });
    }

    /* The outlines are held for one saved build of the world: a rebuild
       that adds a nation or moves a border is a new revision, and its
       realms are traced again. Held by the world alone, the tints went on
       showing the realms from before the rebuild until the app restarted. */
    const realmShapesRevision = () => String(state.activeWorldData?.active_revision || '');

    let shapesLoading = null;
    function loadRealmShapes() {
      const worldId = state.activeWorldId;
      const revision = realmShapesRevision();
      const loading = `${worldId}\n${revision}`;
      if (!worldId || shapesLoading === loading) return;
      shapesLoading = loading;
      request(`/api/worlds/${encodeURIComponent(worldId)}/realm-shapes`)
        .then(response => response.json().then(body => ({ok: response.ok, body})))
        .then(({ok, body}) => {
          if (!ok || state.activeWorldId !== worldId || realmShapesRevision() !== revision) return;
          state.realmShapes = {...body, worldId, revision};
          renderLoreOverlay();
        })
        .catch(() => {})
        .finally(() => { if (shapesLoading === loading) shapesLoading = null; });
    }

    /** Where a wall's name goes: the middle of its longest run on the sheet,
        turned to read along it and upright; null for a wall too short to
        hold a word. */
    function wallLabelPlace(runs) {
      let best = null;
      for (const run of runs) {
        let total = 0;
        for (let index = 1; index < run.length; index += 1) {
          total += Math.hypot(run[index].x - run[index - 1].x, run[index].y - run[index - 1].y);
        }
        if (!best || total > best.total) best = { run, total };
      }
      if (!best || best.total < 24) return null;
      let left = best.total / 2;
      for (let index = 1; index < best.run.length; index += 1) {
        const a = best.run[index - 1];
        const b = best.run[index];
        const step = Math.hypot(b.x - a.x, b.y - a.y);
        if (step <= 0 || left > step) {
          left -= step;
          continue;
        }
        let angle = Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI;
        const flipped = angle > 90 || angle < -90;
        if (flipped) angle += angle > 0 ? -180 : 180;
        return { x: a.x + (b.x - a.x) * left / step, y: a.y + (b.y - a.y) * left / step,
          angle, flipped };
      }
      return null;
    }

    function syncLoreOverlay() {
      const svg = elements.loreMapOverlay;
      const image = elements.activeMapImg;
      if (!svg || !image) return;
      // Hidden, it is placed when refreshLoreOverlayVisibility shows it.
      if (svg.classList?.contains('hidden')) return;
      const plate = mapGeometry.geoRectInLayout?.(
        image, currentGeoFrame());
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
      // Laid out at its size on screen and placed by a translation
      // (map-geometry.js fitPlateOverlay): drawn as sharp as the map at any
      // zoom, where laid out at the plate's size its drop shadow made WebKit
      // draw it at the plate's pixels and magnify it; and no rounded layout
      // offset puts a marker a street off its town past the deep zoom.
      fitLoreOverlay(plate);
      svg.setAttribute(
        'viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      const routes = new Map(
        (state.loreMapData?.routes || []).map(route => [route.id, route]));
      // Each wall's line on the sheet, run by run, for its name.
      const wallRuns = new Map();
      svg.querySelectorAll('.lore-route').forEach(line => {
        const route = routes.get(line.dataset.loreRoute);
        const segment = route?.segments?.[Number(line.dataset.routeSegment)];
        if (!segment) return;
        // Drawn through the sheet's projection and turn, and broken where
        // the line leaves one edge for the other (the seam of a turned
        // sheet) or crosses a cut between a butterfly's or the
        // icosahedron's lobes, however narrow the gap there.
        const runs = linePlateRuns(segment, plate.width, plate.height, mapGeometry.latLonToFraction);
        let d = runs.map(run => run.map((point, index) =>
          `${index ? 'L' : 'M'}${point.x.toFixed(2)},${point.y.toFixed(2)}`).join('')).join('');
        // A wall's teeth stand on the side to the left of the way it was
        // drawn, as on every other map (world/route_kinds.py).
        if (line.classList.contains('is-teeth')) {
          const unit = Math.max(1.6, plate.width / 900);
          d = runs.map(run => mapGeometry.wallTeethPath?.(run, route.kind, unit) || '').join('');
        } else if (route.category === 'walls' && !line.classList.contains('is-casing')) {
          wallRuns.set(route.id, [...(wallRuns.get(route.id) || []), ...runs]);
        }
        line.setAttribute('d', d);
      });
      svg.querySelectorAll('.lore-wall-label').forEach(label => {
        const placed = wallLabelPlace(wallRuns.get(label.dataset.loreWall) || []);
        if (!placed) {
          label.setAttribute('display', 'none');
          return;
        }
        label.removeAttribute('display');
        label.setAttribute('transform', `translate(${placed.x.toFixed(2)} ${placed.y.toFixed(2)}) `
          + `rotate(${placed.angle.toFixed(1)})`);
        // Read upright, the name sits on the side away from the teeth.
        label.querySelector('text')?.setAttribute('dy', placed.flipped ? '-0.55em' : '1.2em');
      });
      const areas = new Map((state.loreMapData?.areas || []).map(area => [area.id, area]));
      svg.querySelectorAll('.lore-area').forEach(path => {
        const area = areas.get(path.dataset.loreArea);
        if (!area) return;
        path.setAttribute('d', ringsPlatePath(area.rings, plate.width, plate.height, mapGeometry.latLonToFraction));
      });
      svg.querySelectorAll('.lore-realm-tint').forEach(path => {
        const shape = state.realmShapes?.realms?.[Number(path.dataset.realmShape)];
        if (!shape) return;
        path.setAttribute('d', ringsPlatePath(shape.rings, plate.width, plate.height, mapGeometry.latLonToFraction));
      });
      svg.querySelectorAll('[data-area-points]').forEach(shape => {
        let area = [];
        try { area = JSON.parse(shape.dataset.areaPoints || '[]'); } catch (_) { area = []; }
        if (shape.tagName?.toLowerCase() === 'path') {
          shape.setAttribute('d', ringsPlatePath([area], plate.width, plate.height, mapGeometry.latLonToFraction));
          return;
        }
        // A draft is one polygon or polyline: on a butterfly or the
        // icosahedron, the largest of its pieces over a cut.
        shape.setAttribute('points', ringPlatePoints(area, plate.width, plate.height, mapGeometry.latLonToFraction,
          shape.tagName?.toLowerCase() === 'polygon'));
      });
      svg.querySelectorAll('.lore-marker, .lore-draft-point').forEach(marker => {
        const fraction = mapGeometry.latLonToFraction?.(
          Number(marker.dataset.lat), Number(marker.dataset.lon));
        if (!fraction) return;
        marker.setAttribute(
          'transform', `translate(${(fraction.x * plate.width).toFixed(3)} `
            + `${(fraction.y * plate.height).toFixed(3)})`);
      });
      scaleLettering();
      declutterProvinceNames();
      context.decorateOverlay?.(svg);
    }

    function syncMapOverlays() {
      syncLoreOverlay();
      syncMapMeasurementOverlay();
      syncEditorOverlay();
    }

    function fitLoreOverlay(plate) {
      mapGeometry.fitPlateOverlay?.(elements.loreMapOverlay, plate, state.mapZoom || 1);
    }

    /* The World map's marks near the view (the fork's 25k culled pins,
       Dec 2026). Past CULL_FROM marks, those on the plate more than half a
       view beyond the screen's edges are left out of the overlay; every
       mark was an SVG group laid out, scaled on each zoom and decluttered.
       When a zoom, a pan's end or a turn of the sheet brings the screen
       out of what was drawn (or a zoom in leaves it a small part of it),
       the overlay is drawn again (recullLater). A map of its own draws
       every mark through its plane (continent-maps.js holds their places). */
    const CULL_FROM = 250;
    let culledTo = null;
    let cullTimer = null;

    function viewOnPlate(pad) {
      const plate = mapGeometry.geoRectForImage?.(elements.activeMapImg, currentGeoFrame());
      const view = doc.getElementById?.('map-viewport')?.getBoundingClientRect?.();
      if (!plate || !view || !(plate.width > 0) || !(plate.height > 0)
          || !(view.width > 0) || !(view.height > 0)) return null;
      const x0 = (view.left - plate.left) / plate.width;
      const x1 = (view.right - plate.left) / plate.width;
      const y0 = (view.top - plate.top) / plate.height;
      const y1 = (view.bottom - plate.top) / plate.height;
      const px = (x1 - x0) * pad;
      const py = (y1 - y0) * pad;
      return { x0: x0 - px, x1: x1 + px, y0: y0 - py, y1: y1 + py };
    }

    function cullToView(features, activePower) {
      culledTo = null;
      if (features.length <= CULL_FROM || ownMap()) return features;
      const rect = viewOnPlate(0.5);
      // Nothing of the plate is shown (all of it, or none, is in view).
      if (!rect || (rect.x0 <= 0 && rect.y0 <= 0 && rect.x1 >= 1 && rect.y1 >= 1)) return features;
      culledTo = rect;
      return features.filter(feature => {
        if (feature.id === activePower || feature.id === state.activeLoreFeatureId
          || Array.isArray(feature.area)) return true;
        const centre = Array.isArray(feature.city?.centre) ? feature.city.centre : null;
        const at = mapGeometry.latLonToFraction?.(
          Number(centre ? centre[1] : feature.lat), Number(centre ? centre[0] : feature.lon));
        return Boolean(at) && at.x >= rect.x0 && at.x <= rect.x1 && at.y >= rect.y0 && at.y <= rect.y1;
      });
    }

    function recullLater() {
      if (!culledTo) return;
      win.clearTimeout?.(cullTimer);
      cullTimer = win.setTimeout?.(() => {
        cullTimer = null;
        if (!culledTo || elements.loreMapOverlay?.classList?.contains('hidden')) return;
        const now = viewOnPlate(0);
        if (!now) return;
        const inside = now.x0 >= culledTo.x0 && now.x1 <= culledTo.x1
          && now.y0 >= culledTo.y0 && now.y1 <= culledTo.y1;
        // Zoomed well in, what was drawn is mostly off screen: drawn again
        // for the closer view.
        const small = (now.x1 - now.x0) * (now.y1 - now.y0)
          < 0.11 * (culledTo.x1 - culledTo.x0) * (culledTo.y1 - culledTo.y0);
        if (!inside || small) renderLoreOverlay();
      }, 140) ?? null;
    }

    function syncLetteringZoom() {
      if (!elements.loreMapOverlay) return;
      if (elements.loreMapOverlay.classList?.contains('hidden')) return;
      const image = elements.activeMapImg;
      const plate = image && mapGeometry.geoRectInLayout?.(image, currentGeoFrame());
      if (plate && plate.width > 0 && plate.height > 0) fitLoreOverlay(plate);
      scaleLettering();
      declutterLater();
    }

    function closeLoreFeature() {
      const power = activePowerId();
      featureAsked += 1;
      state.activeLoreFeatureId = null;
      elements.loreFeatureCard?.classList.add('hidden');
      if (power) renderLoreOverlay();
    }

    /* Where a mapped thing is: on a disc so far from its hub, else its
       latitude and longitude. */
    function featureWhere(feature) {
      const disc = ownMap()?.disc?.();
      const plane = globalThis.AtlasContinentMaps?.discPlane;
      if (disc?.globe_radius_km && plane) return plane.where(disc, feature.lat, feature.lon);
      return `${decimalText(Math.abs(feature.lat).toFixed(1))}°${feature.lat >= 0 ? 'N' : 'S'} · ${decimalText(Math.abs(feature.lon).toFixed(1))}°${feature.lon >= 0 ? 'E' : 'W'}`;
    }

    function openLoreFeature(featureId) {
      if (!elements.loreFeatureCard) return;
      const worldId = state.activeWorldId;
      if (worldId && state.loreMapData?.worldId !== worldId) {
        // The places are still being read, or were just changed: Back, a
        // scene's link and a saved move can all ask first.
        const asked = ++featureAsked;
        worldPlaces(worldId).then(ready => {
          if (ready && asked === featureAsked) openLoreFeature(featureId);
        });
        return;
      }
      featureAsked += 1;
      const feature = state.loreMapData?.features?.find(
        row => row.id === featureId);
      if (!feature) return;
      state.activeLoreFeatureId = feature.id;
      doc.getElementById('lore-feature-kind').textContent =
        feature.kind || t('Mapped lore');
      doc.getElementById('lore-feature-name').textContent = feature.name;
      const meta = [
        feature.realm, feature.culture, feature.canon_status, featureWhere(feature),
      ].filter(Boolean);
      if (feature.category === 'hotspots') {
        const opens = globalThis.AtlasWorldHotspots?.OPENS?.[feature.target?.kind] || 'Open';
        doc.getElementById('lore-feature-body').innerHTML = `
          <div class="lore-feature-meta"><span>${escapeHtml(meta[meta.length - 1])}</span></div>
          <p>${escapeHtml(feature.summary || '')}</p>
          ${feature.available === false ? '<p class="hotspot-gone" data-i18n="Its destination has gone. Edit the hotspot to choose another.">Its destination has gone. Edit the hotspot to choose another.</p>' : ''}
          <div class="lore-feature-actions">
            <button type="button" class="btn btn-primary btn-sm" data-lore-action="hotspot-open"${feature.available === false ? ' disabled' : ''}>${opens}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-lore-action="hotspot-edit" data-i18n="Edit hotspot">Edit hotspot</button>
          </div>`;
        claimWorldPanel('lore-feature-card');
        elements.cellInspector?.classList.add('hidden');
        elements.loreFeatureCard.classList.remove('hidden');
        return;
      }
      // The place-action row (place-actions.js): Inspect, a journey from or
      // to it, Write lore and Plan this settlement -- the same row the cell
      // inspector and the gazetteer show. A town is one click from its
      // street plan: Settlement Studio opens with this world chosen and
      // this place selected. The map's settlement ids are the catalogue's
      // (C1, s3, t7); the name is the fallback for places the catalogue
      // numbers differently.
      const settlement = ['capitals', 'settlements', 'ports'].includes(feature.category);
      const placeRow = globalThis.AtlasPlaceActions?.rowHtml(
        { id: feature.id, name: feature.name, lat: feature.lat, lon: feature.lon },
        { worldId: state.activeWorldId,
          can: { write: !feature.power_id && Boolean(context.canWriteAbout?.(feature)),
            ...(settlement ? {} : { plan: false, 'journey-from': false, 'journey-to': false }) } }) || '';
      // A town with a plan (map-town-plans.js) is one click from seeing it
      // at its true size.
      const townPlan = settlement && globalThis.AtlasTownPlans?.instance?.hasPlan?.(feature.id)
        ? '<button type="button" class="btn btn-ghost btn-sm" data-lore-action="town-plan" data-i18n="Show town plan">Show town plan</button>' : '';
      const hooks = feature.story_hooks?.length
        ? `<p><strong data-i18n="Story hooks:">Story hooks:</strong> ${feature.story_hooks.map(
          escapeHtml).join(' · ')}</p>` : '';
      doc.getElementById('lore-feature-body').innerHTML = `
        <div class="lore-feature-meta">${meta.map(
          value => `<span>${escapeHtml(value)}</span>`).join('')}</div>
        <p>${escapeHtml(feature.summary
          || t('A mapped place awaiting the author’s interpretation.'))}</p>
        ${hooks}
        ${settlement ? '<section class="living-world-heard" data-living-heard aria-live="polite"></section>' : ''}
        ${placeRow}
        ${feature.power_id ? `<p class="side-note" id="power-move-status" role="status">${escapeHtml(ownMap()
          ? '' : t('Drag the marker to move this place.'))}</p>` : ''}
        <div class="lore-feature-actions">
          ${feature.power_id ? `<button type="button" class="btn btn-ghost btn-sm" data-lore-action="power-edit">${escapeHtml(t('Edit'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-lore-action="power-undo"${context.canUndoPower?.(feature) ? '' : ' hidden'}>${escapeHtml(t('Undo move'))}</button>` : ''}
          ${townPlan}
          <a class="btn btn-ghost btn-sm" href="/scene-studio.html?world_id=${encodeURIComponent(state.activeWorldId)}&amp;feature_id=${encodeURIComponent(feature.id)}" data-i18n="Linked scenes">Linked scenes</a>
          <button type="button" class="btn btn-ghost btn-sm" data-lore-action="region" data-i18n="Explore region">Explore region</button>
          ${feature.region_id && context.openRegionChildMap ? `<button type="button" class="btn btn-ghost btn-sm" data-lore-action="child-map">${escapeHtml(t('Open a working map of {name}', { name: feature.name }))}</button>` : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-lore-action="codex" data-i18n="Open in Lore">Open in Lore</button>
          ${feature.source === 'route_sites' ? '<button type="button" class="btn btn-ghost btn-sm" data-lore-action="keep-site" data-i18n="Keep as a story pin">Keep as a story pin</button>' : ''}
        </div>`;
      // What the town has heard on the active campaign's day (web/living-world.js),
      // for the game master only.
      if (settlement) {
        globalThis.AtlasLivingWorld?.heardHere({document: doc, state, fetch: request, escapeHtml,
          host: doc.querySelector('#lore-feature-body [data-living-heard]'), placeId: feature.id});
      }
      claimWorldPanel('lore-feature-card');
      elements.cellInspector?.classList.add('hidden');
      elements.loreFeatureCard.classList.remove('hidden');
      // Opening the card can close the Landmarks panel. Keep the selected
      // place available to grab even when the other markers are hidden.
      if (feature.power_id && !overlayEnabled()) renderLoreOverlay();
    }

    function powerMoveStatus(text) {
      const el = doc.getElementById('power-move-status');
      if (el) el.textContent = text;
    }

    function beginPowerDrag(event) {
      event.stopPropagation();
      draggedPower = false;
      if (event.button !== 0 || powerSaving || sculpting() || state.mapPickHandler
          || state.mapMeasureEnabled || state.regionLensArmed || state.climateExplainArmed) return;
      const marker = event.target.closest?.('.lore-marker[data-power-id]');
      if (!marker) return;
      const feature = state.loreMapData?.features?.find(row => row.id === marker.dataset.loreFeature);
      if (!feature) return;
      powerDrag = { marker, feature, worldId: state.activeWorldId, pointer: event.pointerId,
        x: event.clientX, y: event.clientY, point: null };
      marker.setPointerCapture?.(event.pointerId);
    }

    function previewPowerDrag(event) {
      const held = powerDrag;
      if (!held || held.pointer !== event.pointerId) return;
      if (!draggedPower && Math.hypot(held.x - event.clientX, held.y - event.clientY) < 5) return;
      draggedPower = true;
      const rect = mapGeometry.geoRectForImage?.(elements.activeMapImg, currentGeoFrame(), event);
      held.point = mapGeometry.pointToLatLon?.(rect, event.clientX, event.clientY) || null;
      if (!held.point) return;
      const fraction = mapGeometry.latLonToFraction?.(held.point.lat, held.point.lon);
      const box = elements.loreMapOverlay?.viewBox?.baseVal;
      if (fraction && box) held.marker.setAttribute('transform', `translate(${fraction.x * box.width} ${fraction.y * box.height})`);
    }

    async function finishPowerDrag(event) {
      const held = powerDrag;
      if (!held || held.pointer !== event.pointerId) return;
      powerDrag = null;
      if (!draggedPower) return;
      syncLoreOverlay();
      if (event.type !== 'pointerup' || !held.point || state.activeWorldId !== held.worldId) return;
      openLoreFeature(held.feature.id);
      powerSaving = true;
      powerMoveStatus(t('Saving…'));
      try {
        await context.movePower?.(held.feature, held.point, held.worldId);
        if (state.activeWorldId === held.worldId) {
          openLoreFeature(held.feature.id);
          powerMoveStatus(t('Place moved.'));
        }
      } catch (error) {
        powerMoveStatus(error.message);
      } finally {
        powerSaving = false;
      }
    }

    function setLoreOverlayEnabled(enabled) {
      if (isPoliticalMap()) state[`${politicalKey()}OverlayPanelOpen`] = Boolean(enabled);
      state[isPoliticalMap() ? `${politicalKey()}OverlayEnabled` : 'loreOverlayEnabled'] = Boolean(enabled && state.activeWorldId);
      if (overlayEnabled() && !state.loreMapData) {
        loadWorldExploration().then(renderLoreOverlay);
      }
      renderLoreOverlay();
      saveLoreOverlayChoices();
    }

    function setOverlayCategories(categories) {
      state[isPoliticalMap() ? `${politicalKey()}OverlayCategories` : 'loreOverlayCategories'] = new Set(categories);
    }

    function setOverlayCategory(id, on) {
      if (isPoliticalMap() && !state[`${politicalKey()}OverlayCategories`]) setOverlayCategories(politicalDefaults(currentMapView()?.id));
      if (!isPoliticalMap() && !state.loreOverlayCategories) setOverlayCategories([]);
      const selected = overlayCategories();
      if (on) selected.add(id); else selected.delete(id);
      if (on && !overlayEnabled()) setLoreOverlayEnabled(true);
      else { renderLoreOverlay(); saveLoreOverlayChoices(); }
    }

    // Only the Atlas browser arms its rectangle, so it is the one to cancel
    // it (atlas-browser.js cancelRectangle keeps the button's words marked).
    function cancelAtlasSelection() {
      if (state.atlasRectangleArmed) context.cancelAtlasRectangle?.();
    }

    function syncRegionTool() {
      const closer = Boolean(win.AtlasContinentMaps?.instance?.isOpen?.());
      const button = doc.getElementById('btn-region-lens');
      if (button) {
        button.textContent = closer ? t('Zoom to a spot') : t('Preview area');
        button.setAttribute('aria-controls', closer ? 'continent-stage' : 'region-explorer');
      }
      const canvas = closer && doc.getElementById('continent-canvas');
      if (canvas) canvas.setAttribute('aria-description', state.regionLensArmed
        ? t('Use the arrow keys to pan. Press Enter to zoom to the centre of the map.')
        : t('Arrow keys pan, + and − zoom, Enter reads the middle of the map'));
      if (state.regionLensArmed && elements.mapMouseCoords) {
        elements.mapMouseCoords.textContent = closer
          ? t('Click the map to zoom to that spot')
          : t('Click the map to preview an area');
      }
    }

    function setRegionLensArmed(armed) {
      if(armed)cancelAtlasSelection();
      if (armed && state.climateExplainArmed) setClimateExplainArmed(false);
      if (armed && state.mapMeasureEnabled) setMapMeasureEnabled(false);
      state.regionLensArmed = Boolean(armed && state.activeWorldId);
      const button = doc.getElementById('btn-region-lens');
      button?.setAttribute('aria-pressed', String(state.regionLensArmed));
      // The button waits inside the closed Tools menu, so the armed state
      // shows where the author looks: the Tools trigger and the cursor.
      doc.getElementById('map-tools-menu')?.classList.toggle('is-armed', state.regionLensArmed);
      doc.getElementById('map-viewport')?.classList.toggle('is-picking-closeup', state.regionLensArmed);
      syncRegionTool();
      if (state.regionLensArmed) {
        regionReturn = state.activeRegion && !elements.regionExplorer?.classList.contains('hidden')
          ? {world: state.activeWorldId, region: state.activeRegion} : null;
        // Free the map for the next centre, including on narrow windows
        // where the current lens occupies the whole exposed map area.
        regionRequest += 1;
        state.pendingRegion = null;
        elements.regionExplorer?.classList.add('hidden');
        // A continent or region map open over the World map takes the
        // click itself and looks closer there (continent-maps.js
        // closeUpAt); the hidden World map's view is left as it is.
        const ownMap = win.AtlasContinentMaps?.instance?.isOpen?.();
        const view = currentMapView();
        if (!ownMap && (!view || view.layout !== 'world-map'
            || view.inspectable === false)) selectMapView('relief');
      } else if (elements.mapMouseCoords && !state.climateExplainArmed) {
        elements.mapMouseCoords.textContent = defaultMapMouseHint();
      }
      if (!state.regionLensArmed) regionReturn = null;
    }

    function cancelRegionSelection() {
      const previous = regionReturn;
      setRegionLensArmed(false);
      if (previous?.world === state.activeWorldId && previous.region === state.activeRegion) {
        claimWorldPanel('region-explorer');
        elements.regionExplorer?.classList.remove('hidden');
      }
    }

    function setClimateExplainArmed(armed) {
      if(armed)cancelAtlasSelection();
      if (armed && state.regionLensArmed) setRegionLensArmed(false);
      if (armed && state.mapMeasureEnabled) setMapMeasureEnabled(false);
      state.climateExplainArmed = Boolean(armed && state.activeWorldId);
      const button = doc.getElementById('btn-climate-explain');
      button?.setAttribute('aria-pressed', String(state.climateExplainArmed));
      if (button) {
        button.textContent = state.climateExplainArmed
          ? t('Choose climate cell') : t('Explain climate');
      }
      if (state.climateExplainArmed) {
        const view = currentMapView();
        if (!win.AtlasContinentMaps?.instance?.isOpen?.()
            && (!view || view.layout !== 'world-map'
            || view.inspectable === false)) selectMapView('relief');
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent =
            t('Choose a map cell to explain its climate');
        }
      } else if (elements.mapMouseCoords && !state.regionLensArmed) {
        elements.mapMouseCoords.textContent = defaultMapMouseHint();
      }
    }

    function regionImageUrl(region, view = null) {
      if (!state.activeWorldId || !region) return '';
      const params = new URLSearchParams({
        lat: region.center.lat,
        lon: region.center.lon,
        radius_km: region.radius_km,
        view: view || doc.getElementById('region-view')?.value || 'relief',
      });
      return `/api/worlds/${encodeURIComponent(state.activeWorldId)}/region/image?${params}`;
    }

    function regionActions(ready) {
      for (const id of ['btn-promote-region-project', 'btn-save-region-campaign']) {
        const control = doc.getElementById(id); if (control) control.disabled = !ready;
      }
    }

    /* A county-sized lens is a few of the world's cells, drawn large: said
       plainly, since the picture alone looks like missing detail. */
    function smallLensNote(region) {
      const cells = Number(region.resolution?.cells_across_lens);
      if (!region.resolution?.available || !(cells <= 20)) return '';
      return `<p class="region-narrative region-scale-note">${escapeHtml(t('Only {count} world cells across; a working map refines them.', { count: cells }))}</p>`;
    }

    const sayRegionText = (message, fallback) =>
      globalThis.AtlasInterfaceLanguage?.say?.(message, fallback) ?? fallback;

    function renderRegionTitle(title) {
      const heading = doc.getElementById('region-title');
      heading.removeAttribute?.('data-i18n');
      heading.textContent = title;
    }

    function renderLensText(region) {
      renderRegionTitle(sayRegionText(region.i18n?.title, region.title) || t('Area preview'));
      const stats = region.stats || {};
      const percent = value => value == null
        ? '—' : `${Math.round(Number(value) * 100)}%`;
      const entries = [
        ['Extent', displayUnit('distance-km', 2 * region.radius_km, 0)],
        ['Working resolution', region.resolution?.cells_across_lens
          ? t('{count} cells across', {count:Math.round(region.resolution.cells_across_lens)}) : t('Not recorded')],
        ['Land', percent(stats.land_share)],
        ['Mean elevation', displayUnit(
          'length-m', stats.mean_land_elevation_m, 0)],
        ['Highest point', displayUnit(
          'length-m', stats.highest_elevation_m, 0)],
        ['Ecology', stats.dominant_biome ? t(stats.dominant_biome) : '—'],
        ['Mean climate', stats.mean_temperature_c == null ? '—'
          : `${displayUnit('temperature-c', stats.mean_temperature_c, 1)} · ${displayUnit('precipitation-mm', stats.mean_rainfall_mm || 0, currentUnits() === 'imperial' ? 1 : 0)}`],
        ['Largest realm', stats.dominant_realm || t('Unclaimed / mixed')],
      ];
      doc.getElementById('region-summary').innerHTML = entries.map(
        ([label, value]) =>
          `<div class="region-stat"><span data-i18n="${escapeHtml(label)}">${escapeHtml(t(label))}</span><strong>${escapeHtml(value)}</strong></div>`
      ).join('') + `<p class="region-narrative">${
        // Each sentence in the reader's language, from the message the
        // server sent beside its English (world/regions.py).
        (region.narrative || []).map((line, index) => escapeHtml(
          sayRegionText(region.i18n?.narrative?.[index], line))).join('. ')}${
        region.narrative?.length ? '.' : ''}</p>${smallLensNote(region)}${[
        sayRegionText(region.i18n?.model_note, region.model_note),
        sayRegionText(region.i18n?.resolution_note, region.resolution?.note),
      ].filter(Boolean).map(note => `<p class="region-narrative">${escapeHtml(note)}</p>`).join('')}`;
      const nearby = region.nearby_features || [];
      doc.getElementById('region-nearby').innerHTML = nearby.length
        ? `<strong>${escapeHtml(t('Nearby named features'))}</strong><div class="region-nearby-list">${nearby.slice(0, 18).map(feature =>
          `<button type="button" data-region-feature="${escapeHtml(feature.id)}">${escapeHtml(feature.name)} · ${escapeHtml(displayUnit('distance-km', feature.distance_km, 0))}</button>`
        ).join('')}</div>`
        : `<strong>${escapeHtml(t('No named feature lies inside this lens yet'))}</strong>`;
    }

    function renderLensSummary(region) {
      if (!region) return;
      state.activeRegion = region;
      regionActions(true);
      renderLensText(region);
      const image = doc.getElementById('region-map-image');
      if (image) { image.hidden = false; image.src = regionImageUrl(region); }
      claimWorldPanel('region-explorer');
      elements.regionExplorer?.classList.remove('hidden');
      elements.cellInspector?.classList.add('hidden');
      closeLoreFeature();
    }

    async function loadRegionAt(lat, lon, radius = null, title = null, titleMessage = null) {
      if (!state.activeWorldId) return;
      const ticket = ++regionRequest, worldId = state.activeWorldId;
      const owns = () => ticket === regionRequest && state.activeWorldId === worldId;
      state.activeRegion = null; state.pendingRegion = {center: {lat, lon}, title, i18n: {title: titleMessage}};
      regionActions(false);
      const image = doc.getElementById('region-map-image'); if (image) image.hidden = true;
      const nearby = doc.getElementById('region-nearby'); if (nearby) nearby.innerHTML = '';
      const radiusControl = doc.getElementById('region-radius');
      const radiusKm = Number(radius || radiusControl?.value || 1400);
      claimWorldPanel('region-explorer');
      elements.regionExplorer?.classList.remove('hidden');
      renderRegionTitle(sayRegionText(titleMessage, title) || t('Reading saved region…'));
      doc.getElementById('region-summary').innerHTML =
        '<p class="region-narrative" data-i18n="Summarising terrain, climate, water, society, and nearby lore…">Summarising terrain, climate, water, society, and nearby lore…</p>';
      try {
        const params = new URLSearchParams({
          lat, lon, radius_km: radiusKm,
        });
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/region?${params}`);
        const region = await response.json();
        if (!response.ok) {
          throw new Error(region.error || t('Could not read this region'));
        }
        if (!owns()) return;
        if (title) {
          region.title = title;
          region.i18n = { ...region.i18n, title: titleMessage };
        }
        if (radiusControl) {
          const exact = String(region.radius_km);
          if (![...radiusControl.options].some(
            option => option.value === exact)) {
            radiusControl.add(createOption(
              displayUnit('distance-km', region.radius_km, 0), exact));
          }
          radiusControl.value = exact;
        }
        renderLensSummary(region);
      } catch (error) {
        if (!owns()) return;
        doc.getElementById('region-summary').innerHTML =
          `<p class="region-narrative">${escapeHtml(error.message)}</p>`;
      } finally { if (owns()) state.pendingRegion = null; }
    }

    function renderRegionCatalog() {
      const data = state.regionCatalog;
      if (!data) return;
      const preset = doc.getElementById('region-preset');
      const radius = doc.getElementById('region-radius');
      const view = doc.getElementById('region-view');
      if (!preset || !radius || !view) return;
      const selectedPreset = preset.value;
      const selectedView = view.value;
      preset.innerHTML = `<option value="">${escapeHtml(t('Choose on map'))}</option>`
        + (data.regions || []).map((row, index) =>
          `<option value="${index}">${escapeHtml(sayRegionText(row.i18n?.title, row.title))}</option>`).join('');
      preset.value = selectedPreset;
      const selectedRadius = Number(radius.value || 1400);
      radius.innerHTML = (
        Array.from(new Set([...(data.radius_options_km || [500, 900, 1400, 2200, 3500]),
          selectedRadius])).sort((a, b) => a - b)
      ).map(value =>
        `<option value="${value}" ${value === selectedRadius ? 'selected' : ''}>${escapeHtml(displayUnit('distance-km', value, 0))}</option>`
      ).join('');
      view.innerHTML = (data.views || []).map(row =>
        `<option value="${escapeHtml(row.id)}" data-i18n="${escapeHtml(row.label)}">${escapeHtml(t(row.label))}</option>`
      ).join('');
      if (selectedView) view.value = selectedView;
    }

    /* The newest reading of the places; an older one gives way to it. */
    let placesReading = null;

    function loadWorldExploration(options = {}) {
      const reading = readWorldExploration(options);
      placesReading = reading;
      const done = () => { if (placesReading === reading) placesReading = null; };
      reading.then(done, done);
      return reading;
    }

    /* Resolves when the open world's places are here, or cannot be read: a
       reading that a newer one replaced waits for the newer. */
    async function worldPlaces(worldId) {
      let reading = null;
      while (state.activeWorldId === worldId && state.loreMapData?.worldId !== worldId) {
        if (reading && !placesReading) return false;
        reading = placesReading || loadWorldExploration();
        await reading;
      }
      return state.activeWorldId === worldId;
    }

    async function readWorldExploration(options = {}) {
      const { signal } = options;
      if (signal?.aborted || !state.activeWorldId) return;
      if (state.loreMapData?.worldId === state.activeWorldId
          && !options.force) return;
      const version = ++loadVersion;
      const worldId = state.activeWorldId;
      const base = `/api/worlds/${encodeURIComponent(worldId)}`;
      try {
        const [loreResponse, regionResponse] = await Promise.all([
          request(`${base}/lore-map`, { signal }), request(`${base}/regions`, { signal }),
        ]);
        const lore = await loreResponse.json();
        const regions = await regionResponse.json();
        if (!loreResponse.ok) {
          throw new Error(lore.error || t('Could not load map lore'));
        }
        if (!regionResponse.ok) {
          throw new Error(regions.error || t('Could not load regions'));
        }
        if (signal?.aborted || version !== loadVersion || state.activeWorldId !== worldId) return;
        lore.worldId = worldId;
        regions.worldId = worldId;
        state.loreMapData = lore;
        state.regionCatalog = regions;
        restoreLoreOverlayChoices(lore);
        renderLoreOverlay();
        context.renderPoliticalLayers?.();
        renderRegionCatalog();
      } catch (error) {
        if (!signal?.aborted && version === loadVersion && state.activeWorldId === worldId) {
          logWarn('Could not load world exploration tools:', error);
        }
      }
    }

    function setupWorldExploration() {
      if (initialized) return controller;
      const loreButton = doc.getElementById('btn-lore-overlay');
      const regionButton = doc.getElementById('btn-region-lens');
      if (!loreButton && !regionButton && !elements.loreMapOverlay) {
        return controller;
      }
      initialized = true;
      listen(loreButton, 'click', () =>
        setLoreOverlayEnabled(!overlayEnabled()));
      listen(doc.getElementById('btn-close-lore-overlay'), 'click', () =>
        setLoreOverlayEnabled(false));
      // A pin drawn differently now (a story pin's chosen symbol) is read
      // again with the rest of the overlay.
      listen(doc, 'cartovox:lore-overlay-stale', () => loadWorldExploration({ force: true }));
      // The World map's own names were set again: the overlay's names are
      // placed clear of them in the one collision space (web/map-names.js).
      listen(doc, 'cartovox:map-names-drawn', declutterLater);
      listen(doc, 'cartovox:map-sharpened', declutterLater);
      // The marks near the view follow a zoom, a pan's end and a turn.
      listen(doc, 'cartovox:map-moved', recullLater);
      listen(doc, 'cartovox:map-turned', recullLater);
      listen(elements.activeMapImg, 'load', declutterLater);
      // A city saved in the city builder: its town's name and the size its
      // people make it are read again, with no rebuild of the world.
      listen(doc, 'cartovox:city-saved', event => {
        if (!event.detail?.worldId || event.detail.worldId === state.activeWorldId) loadWorldExploration({ force: true });
      });
      // The city builder in a window of its own says so on the cities channel:
      // passed on as the event the World, continent and region maps listen for.
      const Channel = globalThis.BroadcastChannel;
      if (typeof Channel === 'function') {
        citiesChannel = new Channel('cartovox-cities');
        citiesChannel.onmessage = message => {
          const { type, worldId, placeId } = message.data || {};
          if (type === 'city-saved') doc.dispatchEvent(new CustomEvent('cartovox:city-saved', { detail: { worldId, placeId } }));
        };
      }
      // A size slider resizes the names as it moves and is saved once let
      // go; a switch is saved as it changes.
      for (const key of ['text','icons','fixedSize','textSize','iconSize']) {
        const input = doc.getElementById('map-lettering-'+key);
        const value = event => {
          state.mapLettering ||= {text:true,icons:true,fixedSize:true,textSize:1,iconSize:1};
          return event.target.type==='checkbox'?event.target.checked:Number(event.target.value);
        };
        if (key === 'textSize' || key === 'iconSize') listen(input,'input',event=>previewMapLettering({[key]:value(event)}));
        listen(input,'change',event=>setMapLettering({[key]:value(event)}));
      }
      listen(regionButton, 'click', event => {
        if (state.regionLensArmed) return cancelRegionSelection();
        setRegionLensArmed(true);
        if (event.detail !== 0 || !state.regionLensArmed) return;
        // The dock closes its disclosure after the tool's click bubbles.
        win.requestAnimationFrame(() => {
          if (!state.regionLensArmed) return;
          if (win.AtlasContinentMaps?.instance?.isOpen?.()) {
            doc.getElementById('continent-canvas')?.focus({preventScroll: true});
          } else {
            const cursor = doc.getElementById('keyboard-map-control');
            if (!cursor) return;
            cursor.dataset.keyboardRevealed = '';
            cursor.open = true;
            doc.getElementById('keyboard-map-surface')?.focus({preventScroll: true});
          }
        });
      });
      listen(doc, 'keydown', event => {
        if (event.key === 'Escape' && state.regionLensArmed && !event.defaultPrevented) {
          event.preventDefault();
          cancelRegionSelection();
        }
        // Explain climate waits for a click as the Close-up does, and is
        // put down the same way; it stayed armed under Escape, the only
        // pick-a-point tool that did.
        if (event.key === 'Escape' && state.climateExplainArmed && !event.defaultPrevented) {
          event.preventDefault();
          setClimateExplainArmed(false);
        }
      });
      listen(doc.getElementById('btn-move-region-lens'), 'click', () => setRegionLensArmed(true));
      // Detail preview takes the next drag on the map, so it disarms the
      // Close-up rather than leave two tools waiting for one click.
      listen(doc, 'click', event => {
        if (state.regionLensArmed && event.target?.closest?.('#btn-map-hd')) setRegionLensArmed(false);
      }, true);
      listen(doc.getElementById('btn-climate-explain'), 'click', () =>
        setClimateExplainArmed(!state.climateExplainArmed));
      listen(doc.getElementById('btn-close-region'), 'click', () => {
        regionRequest += 1;
        state.pendingRegion = null;
        elements.regionExplorer?.classList.add('hidden');
      });
      listen(doc.getElementById('btn-close-lore-feature'),
        'click', closeLoreFeature);
      // A click armed for one map must be made on that map.
      listen(doc, 'cartovox:own-map', () => {
        if (state.regionLensArmed) setRegionLensArmed(false);
        else syncRegionTool();
        if (state.loreMapData) renderLoreOverlay();
      });
      listen(win, 'atlas:interface-language-changed', () => {
        syncRegionTool();
        renderRegionCatalog();
        if (state.activeRegion) renderLensText(state.activeRegion);
        else if (state.pendingRegion) {
          renderRegionTitle(
            sayRegionText(state.pendingRegion.i18n?.title, state.pendingRegion.title)
            || t('Reading saved region…'));
        }
      });
      syncRegionTool();
      listen(doc.getElementById('lore-overlay-relations'), 'change', event => {
        state.relationsRealm = event.target.value || '';
        renderLoreOverlay();
      });
      listen(elements.loreOverlayCategories, 'change', event => {
        const input = event.target.closest('[data-lore-category]');
        if (!input) return;
        setOverlayCategory(input.dataset.loreCategory, input.checked);
      });
      listen(elements.loreMapOverlay, 'pointerdown', beginPowerDrag);
      listen(elements.loreMapOverlay, 'pointermove', previewPowerDrag);
      listen(elements.loreMapOverlay, 'pointerup', finishPowerDrag);
      listen(elements.loreMapOverlay, 'pointercancel', finishPowerDrag);
      listen(elements.loreMapOverlay, 'pointerover', event => {
        if (sculpting() || state.mapMeasureEnabled || state.regionLensArmed || state.mapPickHandler) return;
        const id = event.target.closest?.('[data-lore-feature]')?.dataset.loreFeature;
        const feature = state.loreMapData?.features?.find(row => row.id === id);
        const readout = doc.getElementById('map-mouse-coords');
        if (readout && settlementCategories.has(feature?.category) && win.AtlasMapMarkReading) {
          readout.textContent = win.AtlasMapMarkReading.text({ ...feature, kind: settlementKind(feature) });
        }
      });
      function waterworksFlowSvg(flow) {
        if (!flow || !Array.isArray(flow.before_m3s) || !Array.isArray(flow.after_m3s) || flow.before_m3s.length < 2) return '';
        const before = flow.before_m3s.map(Number);
        const after = flow.after_m3s.map(Number);
        const n = Math.min(before.length, after.length);
        const peak = Math.max(1e-3, ...before.slice(0, n), ...after.slice(0, n));
        const w = 260, h = 84, padL = 8, padR = 8, padT = 8, padB = 18;
        const plotW = w - padL - padR, plotH = h - padT - padB;
        const pts = arr => arr.slice(0, n).map((val, idx) => {
          const x = padL + (idx / Math.max(1, n - 1)) * plotW;
          const y = padT + plotH - (Math.max(0, val) / peak) * plotH;
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        }).join(' ');
        const months = [t('Midwinter'), t('Spring'), t('Midsummer'), t('Autumn')];
        const labels = [0, 3, 6, 9].map((m, idx) => {
          const x = padL + (m / Math.max(1, n - 1)) * plotW;
          return `<text x="${x.toFixed(1)}" y="${h - 3}" text-anchor="${idx === 0 ? 'start' : idx === 3 ? 'end' : 'middle'}" class="ww-flow-axis">${escapeHtml(months[idx])}</text>`;
        }).join('');
        const peakText = peak >= 100 ? Math.round(peak).toLocaleString() : peak.toFixed(1);
        return `<div class="ww-flow-chart">
          <div class="ww-flow-head"><span>${escapeHtml(t('Monthly flow below dam (m³/s)'))}</span><span class="side-note">${escapeHtml(t('Peak {peak} m³/s', { peak: peakText }))}</span></div>
          <svg viewBox="0 0 ${w} ${h}" class="ww-flow-svg" role="img" aria-label="${escapeHtml(t('Monthly river flow before and after the dam'))}">
            <line x1="${padL}" y1="${padT + plotH}" x2="${w - padR}" y2="${padT + plotH}" class="ww-flow-grid"></line>
            <polyline points="${pts(before)}" class="ww-flow-before"></polyline>
            <polyline points="${pts(after)}" class="ww-flow-after"></polyline>
            ${labels}
          </svg>
          <div class="ww-flow-legend">
            <span class="ww-flow-key is-before">${escapeHtml(t('Before dam'))}</span>
            <span class="ww-flow-key is-after">${escapeHtml(t('After dam'))}</span>
          </div>
        </div>`;
      }

      function openWaterworksRoute(route) {
        if (!route || !elements.loreFeatureCard) return;
        state.activeLoreFeatureId = '';
        state.activeWaterworkRouteId = route.id;
        const isDam = route.category === 'dams';
        doc.getElementById('lore-feature-kind').textContent = isDam ? t('Dam') : t('Canal');
        doc.getElementById('lore-feature-name').textContent = route.name || (isDam ? t('Dam') : t('Canal'));
        const facts = [];
        if (isDam) {
          if (route.crest_m != null) facts.push([t('Crest elevation'), `${route.crest_m} m`]);
          if (route.area_km2 != null) facts.push([t('Reservoir area'), `${route.area_km2} km²`]);
          if (route.volume_km3 != null) facts.push([t('Reservoir volume'), `${route.volume_km3} km³`]);
          const drowned = Array.isArray(route.submerged) ? route.submerged : [];
          facts.push([t('Drowned towns'), drowned.length ? drowned.join(', ') : t('None')]);
          if (route.flow?.low_change != null) {
            facts.push([t('Dry-season flow change'), `${Math.round(route.flow.low_change * 100) >= 0 ? '+' : ''}${Math.round(route.flow.low_change * 100)}%`]);
          }
        } else {
          if (route.length_km != null) facts.push([t('Length'), `${route.length_km} km`]);
          if (route.cut_km != null) facts.push([t('Cut across land'), `${route.cut_km} km`]);
          facts.push([t('Sea lanes rerouted'), String(route.lanes || 0)]);
          if (route.km_saved) {
            facts.push([t('Greatest distance saved'), `${route.km_saved} km (${route.days_saved || 0} d)`]);
          }
        }
        const factHtml = facts.map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd>`).join('');
        doc.getElementById('lore-feature-body').innerHTML = `
          <div class="ww-name-row">
            <input id="waterworks-name-input" type="text" maxlength="120" value="${escapeHtml(route.name || '')}" aria-label="${escapeHtml(t('Waterwork name'))}">
            <button type="button" class="btn btn-secondary btn-sm" data-lore-action="waterworks-rename">${escapeHtml(t('Save name'))}</button>
          </div>
          <dl class="ww-facts">${factHtml}</dl>
          ${isDam ? waterworksFlowSvg(route.flow) : ''}
          <p id="waterworks-card-status" class="side-note" role="status" aria-live="polite"></p>
          <div class="lore-feature-actions">
            ${route.gazetteer_id ? `<button type="button" class="btn btn-ghost btn-sm" data-lore-action="waterworks-dossier">${escapeHtml(t('Open dossier'))}</button>` : ''}
            <button type="button" class="btn btn-danger btn-sm" data-lore-action="waterworks-withdraw">${escapeHtml(t('Withdraw'))}</button>
          </div>`;
        claimWorldPanel('lore-feature-card');
        elements.cellInspector?.classList.add('hidden');
        elements.loreFeatureCard.classList.remove('hidden');
      }

      /* A click on a mark selects it; a double-click, or Enter, opens its
         card (owner, 19 Dec, as on the map beneath: map-interactions.js). */
      const selectMarker = marker => {
        elements.loreMapOverlay.querySelectorAll('.is-selected').forEach(other => {
          if (other !== marker) other.classList.remove('is-selected');
        });
        marker.classList.add('is-selected');
        if (doc.activeElement !== marker) marker.focus?.({ preventScroll: true });
      };
      const activateMarker = event => {
        if (event.type === 'click' && draggedPower) { draggedPower = false; return; }
        const marker = event.target.closest('[data-lore-feature]');
        if (marker) {
          // In Sculpt a marker is chosen for editing, not opened as lore.
          if (context.sculptActivate?.(marker.dataset.loreFeature)) return;
          if (event.type === 'click') { selectMarker(marker); return; }
          openLoreFeature(marker.dataset.loreFeature);
          return;
        }
        if (event.type === 'click') return;
        const routeEl = event.target.closest('[data-lore-route]');
        if (routeEl) {
          const route = (state.loreMapData?.routes || []).find(r => r.id === routeEl.dataset.loreRoute);
          if (route && ['canals', 'dams'].includes(route.category)) {
            openWaterworksRoute(route);
            return;
          }
        }
        const areaEl = event.target.closest('[data-lore-area]');
        if (areaEl) {
          const area = (state.loreMapData?.areas || []).find(a => a.id === areaEl.dataset.loreArea);
          if (area && area.category === 'reservoirs') {
            const dam = (state.loreMapData?.routes || []).find(r => r.category === 'dams' && r.reservoir_name === area.name);
            if (dam) openWaterworksRoute(dam);
          }
        }
      };
      listen(elements.loreMapOverlay, 'click', activateMarker);
      listen(elements.loreMapOverlay, 'dblclick', activateMarker);
      listen(elements.loreMapOverlay, 'keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          activateMarker(event);
        }
      });
      listen(elements.loreFeatureCard, 'click', async event => {
        const action = event.target.closest(
          '[data-lore-action]')?.dataset.loreAction;
        if (!action) return;
        if (action.startsWith('waterworks-')) {
          const route = (state.loreMapData?.routes || []).find(r => r.id === state.activeWaterworkRouteId);
          if (!route) return;
          const statusEl = doc.getElementById('waterworks-card-status');
          if (action === 'waterworks-rename') {
            const nextName = String(doc.getElementById('waterworks-name-input')?.value || '').trim();
            if (!nextName) { if (statusEl) statusEl.textContent = t('Give the canal or dam a name.'); return; }
            if (statusEl) statusEl.textContent = t('Saving name…');
            try {
              const resp = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/waterworks`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'rename', id: route.edit_id || route.id, name: nextName }),
              });
              const body = await resp.json().catch(() => ({}));
              if (!resp.ok) throw new Error(body.error || t('Could not rename waterwork.'));
              route.name = nextName;
              doc.getElementById('lore-feature-name').textContent = nextName;
              renderLoreOverlay();
              if (statusEl) statusEl.textContent = t('Name saved.');
            } catch (err) {
              if (statusEl) statusEl.textContent = err.message || t('Could not rename waterwork.');
            }
            return;
          }
          if (action === 'waterworks-dossier' && route.gazetteer_id && context.openGazetteer) {
            context.openGazetteer(route.gazetteer_id);
            return;
          }
          if (action === 'waterworks-withdraw') {
            const editId = String(route.edit_id || '');
            const editor = globalThis.mapEditor || win?.mapEditor;
            if (editor?.removeAppliedEdit && editId) {
              editor.removeAppliedEdit(editId);
              const toolbar = doc.getElementById('editor-toolbar');
              if (toolbar && !toolbar.open) doc.getElementById('btn-open-sculptor')?.click?.();
              if (statusEl) statusEl.textContent = t('Marked for withdrawal in Sculpt terrain: click Apply to rebuild.');
            } else if (statusEl) {
              statusEl.textContent = t('Open Sculpt terrain to withdraw this applied edit.');
            }
            return;
          }
        }
        const feature = state.loreMapData?.features?.find(
          row => row.id === state.activeLoreFeatureId);
        if (!feature) return;
        if (action === 'power-edit') { context.editPower?.(feature); return; }
        if (action === 'power-undo' && !powerSaving) {
          powerSaving = true;
          try {
            if (await context.undoPower?.(feature)) {
              openLoreFeature(feature.id);
              powerMoveStatus(t('Undone.'));
            }
          } finally { powerSaving = false; }
          return;
        }
        if (action === 'hotspot-open') { context.openHotspot?.(feature.target, feature.available !== false); return; }
        if (action === 'hotspot-edit') { context.editHotspot?.(feature.hotspot_id); return; }
        if (action === 'write') { context.writeAbout?.(feature); return; }
        if (action === 'town-plan') { globalThis.AtlasTownPlans?.instance?.showPlan?.(feature.id); return; }
        // A proposed roadside site, kept: the editor saves it as a story pin
        // with its name, kind, note and symbol (web/editor.js).
        if (action === 'keep-site') {
          doc.dispatchEvent(new CustomEvent('cartovox:keep-as-story-pin', { detail: {
            name: feature.name, lat: feature.lat, lon: feature.lon, kind: feature.kind,
            description: feature.summary || '', icon: feature.icon } }));
          return;
        }
        if (action === 'child-map') {
          context.openRegionChildMap?.(feature.region_id, feature.name,
            event.target.closest('[data-lore-action]'));
          return;
        }
        if (action === 'region') {
          loadRegionAt(feature.lat, feature.lon, 900, feature.name);
        }
        if (action === 'codex' && feature.source === 'imported_lore') {
          context.openImportedNote?.(feature.batch_id,feature.page_id); return;
        }
        if (action === 'codex' && feature.gazetteer_id && context.openGazetteer) {
          context.openGazetteer(feature.gazetteer_id); return;
        }
        if (action === 'codex' && feature.codex_view === 'realms' && context.openGazetteerName) {
          // Realms & geopolitics is retired into the gazetteer: the realm or
          // capital named here opens its own gazetteer page.
          context.openGazetteerName(feature.name); return;
        }
        if (action === 'codex') {
          state.activeCodexView = feature.codex_view || 'overview';
          state.codexSearchQuery = feature.name;
          if (elements.codexSearchInput) {
            elements.codexSearchInput.value = feature.name;
          }
          switchTab('dossier');
          renderActiveCodexView();
        }
      });
      listen(doc.getElementById('region-preset'), 'change', event => {
        const row = state.regionCatalog?.regions?.[event.target.value];
        if (row) loadRegionAt(row.lat, row.lon, row.radius_km, row.title, row.i18n?.title);
      });
      listen(doc.getElementById('region-radius'), 'change', event => {
        const region = state.activeRegion || state.pendingRegion;
        if (region) {
          loadRegionAt(
            region.center.lat, region.center.lon,
            Number(event.target.value), region.title, region.i18n?.title);
        }
      });
      listen(doc.getElementById('region-view'), 'change', () => {
        if (state.activeRegion) {
          doc.getElementById('region-map-image').src =
            regionImageUrl(state.activeRegion);
        }
      });
      listen(doc.getElementById('btn-save-region-campaign'),
        'click', saveActiveRegionToCampaign);
      listen(doc.getElementById('btn-promote-region-project'),
        'click', createRegionalProjectFromLens);
      listen(doc.getElementById('region-nearby'), 'click', event => {
        const button = event.target.closest('[data-region-feature]');
        if (!button) return;
        elements.regionExplorer?.classList.add('hidden');
        openLoreFeature(button.dataset.regionFeature);
      });
      return controller;
    }

    function dispose() {
      citiesChannel?.close();
      citiesChannel = null;
      win.clearTimeout?.(declutterTimer);
      declutterTimer = null;
      bakedNames = null;
      regionReturn = null;
      regionRequest++; state.pendingRegion = null;
      loadVersion += 1;
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupWorldExploration,
      render: renderLoreOverlay,
      dispose,
      load: loadWorldExploration,
      saveChoices: saveLoreOverlayChoices,
      restoreChoices: restoreLoreOverlayChoices,
      refreshVisibility: refreshLoreOverlayVisibility,
      syncLore: syncLoreOverlay,
      syncLettering: syncLetteringZoom,
      syncAll: syncMapOverlays,
      closeFeature: closeLoreFeature,
      openFeature: openLoreFeature,
      markAt, markLegend,
      setLoreEnabled: setLoreOverlayEnabled,
      setLettering: setMapLettering,
      overlayEnabled, overlayCategories, setCategory: setOverlayCategory, setOverlayCategories,
      setRegionArmed: setRegionLensArmed,
      setClimateArmed: setClimateExplainArmed,
      regionImageUrl,
      renderRegion: renderLensSummary,
      loadRegion: loadRegionAt,
      renderRegionCatalog,
    });
    return controller;
  }

  return { create, markerGlyph, linePlateRuns, ringPlatePieces, ringsPlatePath };
}));
