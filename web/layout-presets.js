/*
 * Curated CartoVox layout presets.
 *
 * This module is deliberately DOM-free. The dashboard shell remains the only
 * writer of visible state; this file owns the versioned preference contract,
 * preset metadata, and preview math so migrations and changes can be tested
 * under Node without pretending to be a browser.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLayoutPresets = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const SCHEMA_VERSION = 2;
  const CUSTOM_ID = 'custom';

  const PRESETS = Object.freeze([
    Object.freeze({
      id: 'beginner',
      label: 'Beginner',
      description: 'The core creation and map path; specialist panels stay quiet.',
      hidden: Object.freeze([
        'home.trash',
        'world.atlas-zoom',
        'write.chronicle-details',
        'play.campaign-footer',
        'panel:director-panel',
      ]),
    }),
    Object.freeze({
      id: 'writer',
      label: 'Writer',
      description: 'Brief, Compendium and Chronicle first; map tool bars quiet.',
      hidden: Object.freeze([
        'home.trash',
        'world.map-legend',
        'world.map-tools',
        'world.map-toolbar',
        'world.atlas-zoom',
        'play.travel-results',
        'play.campaign-footer',
      ]),
    }),
    Object.freeze({
      id: 'cartographer',
      label: 'Cartographer',
      description: 'Maps, legends, drawing and atlas tools first.',
      hidden: Object.freeze([
        'home.welcome',
        'write.chronicle-details',
        'play.travel-results',
        'play.campaign-footer',
      ]),
    }),
    Object.freeze({
      id: 'simulation',
      label: 'Simulation',
      description: 'Generation, Deep Time and diagnostics first.',
      hidden: Object.freeze([
        'home.welcome',
        'create.route',
        'write.chronicle-timeline',
        'write.chronicle-details',
        'play.campaign-footer',
      ]),
    }),
    Object.freeze({
      id: CUSTOM_ID,
      label: 'Custom',
      description: 'Your own choices.',
      hidden: Object.freeze([]),
    }),
  ]);

  /* What each Layout zone is called, by its key -- by what the zone is for,
     never by what it currently says. The drawer used to read a zone's own
     heading, so a Chronicle with eras was offered as "No historical eras
     yet" (the heading it carried when the page loaded), the manuscript's
     menus as "More" and "Lenses", and the Sculptor as "Sculpt terrain Hide
     controls". A page heading without an id was worse: its text was also
     its key, so the zone changed identity when its heading changed and a
     hidden choice was stranded. Page headings are keyed by their tab now
     (`region:<tab>-heading`), and every zone the shipped page carries has a
     fixed name here or in the shell's own catalogue; a test holds the two
     together. A zone missing from both is named from its stable attributes
     (data-layout-label, data-collapse-label, data-map-label, aria-label,
     id) -- still never from its content. */
  const ZONE_LABELS = Object.freeze({
    // Library: Trash folds away beneath the shelf.
    'region:trash-section': 'Library: Trash',
    'region:sync-safety-panel': 'Library: sync safety',
    'region:world-collection': 'Library: World collection',
    // World: the map, its toolbar and its workbenches.
    'region:map-tools-menu': 'Map toolbar: Tools menu',
    'region:map-view-menu': 'Map toolbar: Map appearance menu',
    'region:map-name-style': 'Map appearance: map names',
    'region:keyboard-map-control': 'Keyboard map',
    'region:export-all-formats': 'Export menu: every format',
    'region:active-map-evidence': 'How this map was made',
    'region:flat-world-night': 'Day & night',
    'region:flat-world-sculpt': 'Sculpt',
    'region:applied-edits-panel': 'Applied author edits',
    'region:detail-sections-panel': 'Detail sections',
    'region:live-vault-panel': 'Compendium: live vault',
    'region:rebuild-drafts-panel': 'Rebuilt-world comparison',
    'region:world-rebuild-settings': 'Rebuild settings',
    'region:editor-toolbar': 'Sculpt terrain workbench',
    'region:sculpt-shortcuts': 'Sculpt: keys and gestures',
    'region:sculpt-quick-look': 'Sculpt: quick look',
    'region:sculpt-landmark-kinds': 'Sculpt: landmark kinds',
    'region:render-studio': 'Render Studio',
    'region:render-arrange-panel': 'Render Studio: align and space',
    'region:render-clip-controls': 'Render Studio: clipping masks',
    'region:render-object-style-controls': 'Render Studio: copy artwork style',
    'region:render-lighting-atmosphere': 'Render Studio: overall darkness',
    'region:render-lighting-controls': 'Render Studio: lighting and atmosphere',
    'region:render-light-details': 'Render Studio: selected light',
    'region:render-feature-label-panel': 'Render Studio: label a map feature',
    'region:render-layer-appearance': 'Render Studio: layer appearance',
    'region:render-layer-tree-controls': 'Render Studio: layer tree',
    'region:render-editable-terrain-panel': 'Render Studio: editable terrain',
    'region:render-group-move-controls': 'Render Studio: move selected group',
    'region:render-group-controls': 'Render Studio: nested groups',
    'region:render-kit-panel': 'Render Studio: artwork kits',
    'region:render-reference-controls': 'Render Studio: reference image',
    'region:render-pivot-controls': 'Render Studio: transform pivot',
    'region:render-showcase-review-panel': 'Render Studio: showcase review',
    'region:structure-library-panel': 'Render Studio: structure library',
    'region:structure-links-panel': 'Render Studio: linked copies',
    'region:style-library-panel': 'Render Studio: saved styles',
    'region:artwork-library-panel': 'Render Studio: shared artwork',
    'region:symbol-packs-panel': 'Render Studio: your symbol packs',
    'region:author-fonts-panel': 'Render Studio: your fonts',
    'region:campaign-templates-panel': 'Campaign templates',
    'region:campaign-heading': 'Campaign heading',
    'region:campaign-invitation': 'Campaign: invite players',
    'region:campaign-player-exports': 'Campaign: player exports',
    'region:weather-animation-export': 'Weather: animated export',
    'region:region-wind': 'Weather: what-if wind',
    'region:realm-animation-export': 'Realm map: animated export',
    'region:history-animation-export': 'History: animated export',
    'region:cataclysm-animation-export': 'Cataclysm Lab: animated export',
    'region:ring-night-animation-export': 'Ringworld day: animated export',
    'region:history-booklet-export': 'History: printed booklet',
    'region:atlas-poster-group': 'Atlas: print poster',
    'region:slope-coordinates': 'Slope detail: coordinates',
    'region:travel-heading': 'Journey heading',
    'region:travel-assumptions': 'Journey: route assumptions',
    'region:travel-itinerary': 'Journey: stops on the way',
    'region:travel-export': 'Journey: export',
    'region:region-project-heading': 'Regional project heading',
    'region:region-words': 'Region: your own words',
    'region:region-orbit': 'Region: star and orbit',
    // Create: the brief, the strip and the stops on the way.
    'region:brief-group-land': 'Brief: land and sea',
    'region:brief-group-shape-checks': 'Brief: shape checks',
    'region:brief-group-climate': 'Brief: climate and water',
    'region:brief-group-peoples': 'Brief: peoples and magic',
    'region:brief-group-languages': 'Brief: language families',
    'region:brief-group-mountain-guide': 'Brief: mark your mountains',
    'region:advanced-brief-tools': 'Brief: advanced tools',
    'region:nation-brief-panel': 'Brief: realm roster',
    'region:celestial-designer': 'Star, orbit and moon',
    'region:director-panel': 'Tectonic Director',
    'region:composer-options': 'Generation options',
    'region:create-cost-details': 'Build: run details',
    'region:explorer-heading': 'Candidate search heading',
    'region:candidate-view-options': 'Candidates: view options',
    'region:candidate-history-panel': 'Candidates: recent searches',
    'region:candidate-search-options': 'Candidates: search controls',
    'region:candidate-seed-options': 'Candidates: which seeds to try',
    'region:candidate-variation-sampling': 'Candidates: variation sampling',
    'region:history-heading': 'Deep Time heading',
    'region:history-plate-settings': 'Deep Time: plates and crust',
    'region:history-climate-settings': 'Deep Time: climate and orbit',
    'region:history-age-world': 'Deep Time: age my world',
    'region:history-event-details': 'Deep Time: timeline events',
    'region:compare-heading': 'Comparison heading',
    'region:compare-spread': 'Comparison: maps side by side',
    // Write: the manuscript's menus, the Compendium and the Chronicle.
    'region:write-book-menu': 'Manuscript: Book menu',
    'region:write-chapter-menu': 'Manuscript: Chapter menu',
    'region:write-more': 'Manuscript: More menu',
    'region:manuscript-lens-menu': 'Manuscript: lenses menu',
    'region:manuscript-plotline-filters': 'Manuscript: plotline filters',
    'region:manuscript-structure-menu': 'Manuscript: Add a structure menu',
    'region:manuscript-planning-menu': 'Manuscript: labels and fields menu',
    'region:manuscript-outline-filters': 'Manuscript: outline filters',
    'region:notes-inbox-panel': 'Compendium: phone notes inbox',
    'region:lore-editor': 'Lore editor',
    'region:chronicle-heading': 'Chronicle heading',
    'region:chronicle-date-views': 'Chronicle: event views',
    'region:chronicle-calendar': 'Chronicle: world calendar',
    'region:trade-panel': 'Chronicle: trade & empire growth',
    // Library.
    'region:gallery-heading': 'Map gallery heading',
  });

  function humanize(value) {
    const text = String(value || '').replace(/[-_]+/g, ' ').trim();
    return text ? text.charAt(0).toUpperCase() + text.slice(1) : '';
  }

  /* The fixed name for a zone key, or the name its stable attributes give
     it. `attributes` is what the shell read off the element: never text. */
  function zoneLabel(key, attributes = {}) {
    if (Object.prototype.hasOwnProperty.call(ZONE_LABELS, key)) return ZONE_LABELS[key];
    return String(attributes.layoutLabel || attributes.collapseLabel
      || attributes.mapLabel || attributes.ariaLabel || humanize(attributes.id)
      || 'Workspace area').replace(/\s+/g, ' ').trim();
  }

  const PRESET_BY_ID = Object.freeze(Object.fromEntries(
    PRESETS.map(preset => [preset.id, preset])));
  const CURATED_IDS = Object.freeze(
    PRESETS.filter(preset => preset.id !== CUSTOM_ID).map(preset => preset.id));

  function preset(id) {
    return PRESET_BY_ID[id] || PRESET_BY_ID[CUSTOM_ID];
  }

  function curatedId(id) {
    return CURATED_IDS.includes(id) ? id : null;
  }

  function hiddenKeys(value) {
    if (!Array.isArray(value)) return [];
    return Array.from(new Set(value.filter(key => typeof key === 'string'))).sort();
  }

  function parseRecord(raw) {
    if (raw && typeof raw === 'object' && !Array.isArray(raw)) return raw;
    if (typeof raw !== 'string' || !raw.trim()) return {};
    try {
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
        ? parsed : {};
    } catch (_error) {
      return {};
    }
  }

  function normalizeState(raw) {
    const source = parseRecord(raw);
    const versionTwo = Number(source.version) >= SCHEMA_VERSION;
    const requested = versionTwo && PRESET_BY_ID[source.preset]
      ? source.preset : CUSTOM_ID;
    const baseline = curatedId(source.baseline)
      || (requested !== CUSTOM_ID ? requested : null);
    const extra = Object.fromEntries(Object.entries(source).filter(
      ([key]) => !['version', 'preset', 'baseline', 'hidden'].includes(key)));
    return {
      version: SCHEMA_VERSION,
      preset: requested,
      baseline,
      hidden: hiddenKeys(source.hidden),
      extra,
      migrated: Object.keys(source).length > 0 && !versionTwo,
    };
  }

  function serializeState(state) {
    return Object.assign({}, state?.extra || {}, {
      version: SCHEMA_VERSION,
      preset: PRESET_BY_ID[state?.preset] ? state.preset : CUSTOM_ID,
      baseline: curatedId(state?.baseline),
      hidden: hiddenKeys(state?.hidden),
    });
  }

  function markCustom(state) {
    const normalized = normalizeState(serializeState(state || {}));
    const baseline = curatedId(normalized.preset) || normalized.baseline;
    return Object.assign({}, normalized, {
      preset: CUSTOM_ID,
      baseline,
      migrated: false,
    });
  }

  function normalizedZones(zones) {
    const seen = new Set();
    return (Array.isArray(zones) ? zones : []).filter(zone => {
      if (!zone || typeof zone.key !== 'string' || seen.has(zone.key)) return false;
      seen.add(zone.key);
      return true;
    }).map(zone => ({
      key: zone.key,
      label: String(zone.label || zone.key),
      group: String(zone.group || 'app'),
      kind: String(zone.kind || 'region'),
    }));
  }

  function preview(presetId, zones, currentHidden) {
    const definition = preset(presetId);
    const rows = normalizedZones(zones);
    const current = new Set(hiddenKeys(currentHidden));
    if (definition.id === CUSTOM_ID) {
      return {
        preset: definition.id,
        hidden: Array.from(current).sort(),
        showCount: 0,
        hideCount: 0,
        unchangedCount: rows.length,
        changes: [],
      };
    }
    const wanted = new Set(definition.hidden);
    const next = new Set(current);
    const changes = [];
    rows.forEach(zone => {
      const wasHidden = current.has(zone.key);
      const willHide = wanted.has(zone.key);
      if (willHide) next.add(zone.key);
      else next.delete(zone.key);
      if (wasHidden !== willHide) {
        changes.push(Object.assign({}, zone, {
          action: willHide ? 'hide' : 'show',
        }));
      }
    });
    changes.sort((a, b) => a.label.localeCompare(b.label));
    return {
      preset: definition.id,
      hidden: Array.from(next).sort(),
      showCount: changes.filter(change => change.action === 'show').length,
      hideCount: changes.filter(change => change.action === 'hide').length,
      unchangedCount: rows.length - changes.length,
      changes,
    };
  }

  function applyPreset(state, presetId, zones) {
    const definition = preset(presetId);
    if (definition.id === CUSTOM_ID) return markCustom(state);
    const normalized = normalizeState(serializeState(state || {}));
    const result = preview(definition.id, zones, normalized.hidden);
    return Object.assign({}, normalized, {
      preset: definition.id,
      baseline: definition.id,
      hidden: result.hidden,
      migrated: false,
    });
  }

  return Object.freeze({
    SCHEMA_VERSION,
    CUSTOM_ID,
    PRESETS,
    CURATED_IDS,
    ZONE_LABELS,
    zoneLabel,
    preset,
    normalizeState,
    serializeState,
    markCustom,
    preview,
    applyPreset,
  });
}));
