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
      description: 'Keeps the core creation and map journey calm while placing recovery and specialist panels one Layout click away.',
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
      description: 'Prioritizes briefs, Compendium, and Chronicle by quieting cartographic tool bars and play-analysis results.',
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
      description: 'Keeps maps, legends, drawing controls, and atlas tools prominent while reducing unrelated writing and play detail.',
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
      description: 'Prioritizes generation, Deep Time, diagnostics, and physical map evidence over introductory and campaign detail.',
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
      description: 'Your exact manual visibility choices. The last curated preset remains available as a baseline.',
      hidden: Object.freeze([]),
    }),
  ]);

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
    preset,
    normalizeState,
    serializeState,
    markCustom,
    preview,
    applyPreset,
  });
}));
