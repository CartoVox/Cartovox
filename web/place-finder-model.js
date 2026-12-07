/* Geographic matches use saved values only. Null is unknown, never zero. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlaceFinderModel = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const METRICS = Object.freeze([
    ['elevation', 'Elevation', 'm', -100000, 100000],
    ['temperature', 'Annual temperature', Units.unit('temperature-c', 'metric'), -300, 1000],
    ['rainfall', 'Annual rainfall', 'mm', 0, 1000000],
    ['population', 'Saved population', 'people', 0, 100000000000],
    ['coast', 'Distance to sea', 'km', 0, 1000000],
  ]);
  function match(entries, criteria) {
    const rows = []; let unknown = 0;
    const needle = (criteria.q || '').trim().toLocaleLowerCase();
    for (const row of entries) {
      if (criteria.kind && row.kind !== criteria.kind) continue;
      if (needle && !`${row.name} ${row.search || ''}`.toLocaleLowerCase().includes(needle)) continue;
      const checks = [];
      for (const key of ['realm', 'biome', 'port']) {
        if (!criteria[key]) continue;
        const raw = row.facts[key];
        const value = key === 'realm' ? raw?.id : key === 'port' && raw != null ? (raw ? 'yes' : 'no') : raw;
        checks.push(value == null ? null : value === criteria[key]);
      }
      for (const [key] of METRICS) {
        const value = row.facts[key];
        for (const bound of ['min', 'max']) {
          if (criteria[`${key}_${bound}`] == null) continue;
          checks.push(!Number.isFinite(value) ? null : bound === 'min'
            ? value >= criteria[`${key}_${bound}`] : value <= criteria[`${key}_${bound}`]);
        }
      }
      if (checks.includes(false)) continue;
      if (checks.includes(null)) unknown += 1;
      else rows.push(row);
    }
    return {rows, unknown};
  }
  function evidence(row) {
    const facts = row.facts;
    const result = [];
    if (facts.realm) result.push(['Realm here', facts.realm.name, row.sources.realm]);
    if (facts.biome) result.push(['Biome here', facts.biome, row.sources.biome]);
    for (const [key, label, unit] of METRICS) {
      if (!Number.isFinite(facts[key])) continue;
      // A reading in words ("on the coast") is what every other view says;
      // the number beside it is what the range filters compare.
      const said = row.readings?.[key];
      const kind = Units.kindForMetricUnit(unit);
      const figure = kind ? Units.format(kind, facts[key], { digits: 1 })
        : `${deviceNumber(facts[key], {maximumFractionDigits: 1, signDisplay: 'negative'})} ${unit}`;
      result.push([label, said || figure, row.sources[key]]);
    }
    if (facts.port != null) result.push(['Port', facts.port ? 'Yes' : 'No', row.sources.port]);
    return result;
  }
  return {METRICS, match, evidence};
}));
