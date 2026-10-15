/* The Sculptor's River line tool, in plain words.

   A tester (14 October): "let me edit the rivers directly -- move a course,
   add a tributary, keep a line." A river line is an applied edit stored as
   a drawn road is (world/river_inclusion.py): a `feature_removals` record
   with `domain: hydrology, action: draw, feature_type: river` and its
   points, which the water solve honours on every rebuild wherever the
   ground lets the water run downhill along it. The editor (editor.js) draws
   and stages it the way the Road tool does; this module holds what is
   shared and testable: which records are lines, which keep belongs to which
   line, and what the build's report says became of each, in the words the
   tool shows it by.

   Pure functions on plain data, so the same code runs in the browser and
   under `node` in the test suite. */
(function attachAtlasSculptRiverLines(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptRiverLines = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptRiverLinesModule() {
  'use strict';

  /* A line holds as many points as a drawn road (world/river_lines.py
     MAX_POINTS). */
  const MAX_POINTS = 500;
  /* A drag sketches a point each time the pointer has travelled this far. */
  const SKETCH_STEP_PX = 14;
  /* Why the water could not follow the line at a cell
     (world/river_inclusion.BLOCKED), as the tool says it. */
  const BLOCKED_WORDS = Object.freeze({
    climbs: 'the ground rises',
    flat: 'flat ground drains the other way',
    pit: 'a closed hollow holds the water',
  });

  function isLine(operation) {
    return Boolean(operation && operation.domain === 'hydrology'
      && operation.feature_type === 'river' && operation.action === 'draw');
  }

  /** The Keep its valley edit staged or applied with a line. */
  function keepOf(operations, lineId) {
    return (operations || []).find(operation => operation
      && operation.source_line_id && String(operation.source_line_id) === String(lineId)) || null;
  }

  /** What a line is called before the author names it. */
  function label(name, index) {
    const text = String(name || '').trim();
    return text || `River line ${index}`;
  }

  /** A row of the build's hydrology report as one word: `river`, `partial`,
      `dry` or `sea` (world/river_lines.outcome). */
  function outcome(row) {
    if (!row) return '';
    if (row.outcome) return row.outcome;
    if (!row.affected_cells) return 'sea';
    if (!row.river_cells && !row.under_water) return 'dry';
    return row.status === 'applied' ? 'river' : 'partial';
  }

  function plural(count, one, many) {
    return `${count} ${count === 1 ? one : many}`;
  }

  /** What the rebuild made of a line, in a sentence. `discharge` formats a
      flow in m³/s for the reader's units. */
  function outcomeText(row, discharge = value => `${Math.round(value)} m³/s`) {
    const kind = outcome(row);
    if (!kind) return 'Waiting for the next rebuild.';
    if (kind === 'sea') return 'No land under it, so no river can run there.';
    const mouth = row.mouth || null;
    const flow = mouth && Number.isFinite(Number(mouth.discharge_mean_m3s))
      ? discharge(Number(mouth.discharge_mean_m3s)) : '';
    const ends = mouth?.ends_in ? ` into ${mouth.ends_in}` : '';
    const blocked = row.blocked || {};
    const reasons = Object.keys(BLOCKED_WORDS)
      .filter(key => Number(blocked[key]) > 0)
      .map(key => `${BLOCKED_WORDS[key]} (${plural(Number(blocked[key]), 'cell', 'cells')})`);
    const dry = Number(row.dry_cells) || 0;
    if (dry) reasons.push(`too little water to hold a river (${plural(dry, 'cell', 'cells')})`);
    if (kind === 'river') {
      return `Kept as a river all along it${flow ? `, carrying ${flow} at its mouth` : ''}${ends}.`;
    }
    if (kind === 'dry') {
      return `Dry: no river runs along it${reasons.length ? `, because ${reasons.join('; ')}` : ''}.`;
    }
    const rivers = Number(row.river_cells) || 0;
    const cells = Number(row.affected_cells) || 0;
    const head = rivers + (Number(row.under_water) || 0) >= cells
      ? 'A river runs all along it, but not all of its water follows the line'
      : `Partly dry: ${rivers} of ${plural(cells, 'cell', 'cells')} carry a river`;
    return `${head}${flow ? `, ${flow} at its mouth${ends}` : ''}.`
      + (reasons.length ? ` The water leaves the line where ${reasons.join('; ')}; those cells are marked on the map.` : '');
  }

  /** The divide warning for a check (world/river_lines.check_line), or ''. */
  function divideText(check) {
    return check && check.crosses_divide ? String(check.message || '') : '';
  }

  /** The basin a line stays in, for the hint, or ''. */
  function basinText(check) {
    if (!check || check.crosses_divide || !check.basins?.length) return '';
    const basin = check.basins[0];
    return basin.name ? `Stays in ${basin.label}.` : 'Stays in one river system.';
  }

  return {
    MAX_POINTS,
    SKETCH_STEP_PX,
    BLOCKED_WORDS,
    isLine,
    keepOf,
    label,
    outcome,
    outcomeText,
    divideText,
    basinText,
  };
}));
