/* The Sculptor's River line tool, in plain words.

   A tester (14 October): "let me edit the rivers directly -- move a course,
   add a tributary, keep a line." A river line is an applied edit stored as
   a drawn road is (world/river_inclusion.py): a `feature_removals` record
   with `domain: hydrology, action: draw, feature_type: river` and its
   points, which the water solve honours on every rebuild wherever the
   ground lets the water run downhill along it. A line that leaves a river
   and rejoins it (or takes it to a new mouth) may replace the old course
   between: the record then carries that stretch as `replaces`, and the
   rebuild leaves it dry where no other water keeps it a river
   (world/river_inclusion.retire_courses). The editor (editor.js) draws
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

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A field the server wrote, from the message it sent beside its English
  // (world/ui_text.py), or that English.
  const said = (record, field) => {
    const english = String(record?.[field] || '');
    return globalThis.AtlasInterfaceLanguage?.say(record?.i18n?.[field], english) ?? english;
  };

  /** A river's saved label -- "the Arn", or "the river" for an unnamed one
      (world/river_branches.py) -- in the reader's language. */
  function riverName(label) {
    const text = String(label || '');
    if (!text || text === 'the river') return t('the river');
    return text.startsWith('the ') ? t('the {river}', {river: text.slice(4)}) : text;
  }

  /** "1 cell", "12 cells". */
  function cellCount(count) {
    return count === 1 ? t('{count} cell', {count}) : t('{count} cells', {count});
  }

  /** Where a line's water ends (world/river_inclusion.ENDS), said. */
  function endsWord(value) {
    return {'the sea': t('the sea'), 'a lake with no outlet': t('a lake with no outlet'),
      'a closed hollow': t('a closed hollow')}[value] || String(value);
  }

  function isLine(operation) {
    return Boolean(operation && operation.domain === 'hydrology'
      && operation.feature_type === 'river' && operation.action === 'draw');
  }

  /** A branch taken away from a river (world/river_branches.py). */
  function isBranchRemoval(operation) {
    return Boolean(operation && operation.domain === 'hydrology'
      && operation.feature_type === 'river' && operation.action === 'remove_branch');
  }

  /** A river source catchment input (world/river_sources.py, RV3). */
  function isSource(operation) {
    return Boolean(operation && operation.domain === 'hydrology'
      && operation.feature_type === 'river_source' && operation.action === 'source');
  }

  /** What the tool's Action menu does: draw a line, reshape an existing
      river spline, place a river source, add a branch, take a branch away,
      or suggest downhill routes. */
  const MODES = Object.freeze(['line', 'reshape', 'source', 'add-branch', 'remove-branch', 'suggest', 'suggest-branch']);

  /** The hint for an action before anything is drawn. */
  function modeText(mode) {
    if (mode === 'reshape') {
      return t('Click any river on the map or choose one from the list to edit its spline and nodes.');
    }
    if (mode === 'source') {
      return t('Click or drag on land to place a river source and trace its water live down the elevation.');
    }
    if (mode === 'suggest') return t('Click the river source on the map.');
    if (mode === 'suggest-branch') return t('Choose the river to join, then click the tributary source.');
    if (mode === 'add-branch') {
      return t('Draw the branch from where it rises to the river it joins; its end joins that river.');
    }
    if (mode === 'remove-branch') {
      return t('Click a tributary to take it away. Its water still runs down the same valley, without a channel.');
    }
    return '';
  }

  /** Where a branch being drawn joins a river (the check's `join`), or why
      it does not yet. */
  function joinText(check) {
    return check?.join ? said(check.join, 'message') : '';
  }

  /** The Keep its valley edit staged or applied with a line. */
  function keepOf(operations, lineId) {
    return (operations || []).find(operation => operation
      && operation.source_line_id && String(operation.source_line_id) === String(lineId)) || null;
  }

  /** What a line is called before the author names it. */
  function label(name, index) {
    const text = String(name || '').trim();
    return text || t('River line {number}', {number: index});
  }

  /** A row of the build's hydrology report as one word: `river`, `partial`,
      `dry` or `sea` (world/river_lines.outcome). */
  function outcome(row) {
    if (!row) return '';
    if (row.outcome) return row.outcome;
    if (row.action === 'remove_branch') return row.status === 'applied' ? 'removed' : 'unmatched';
    if (!row.affected_cells) return 'sea';
    if (!row.river_cells && !row.under_water) return 'dry';
    return row.status === 'applied' ? 'river' : 'partial';
  }

  /** What the rebuild made of a line, in a sentence. `discharge` formats a
      flow in m³/s for the reader's units. */
  function outcomeText(row, discharge = value => `${Math.round(value)} m³/s`) {
    const kind = outcome(row);
    if (!kind) return t('Waiting for the next rebuild.');
    if (kind === 'sea') return t('No land under it, so no river can run there.');
    const mouth = row.mouth || null;
    const flow = mouth && Number.isFinite(Number(mouth.discharge_mean_m3s))
      ? discharge(Number(mouth.discharge_mean_m3s)) : '';
    const place = mouth?.ends_in ? endsWord(mouth.ends_in) : '';
    const blocked = row.blocked || {};
    const words = {climbs: t('the ground rises'), flat: t('flat ground drains the other way'),
      pit: t('a closed hollow holds the water')};
    const reasons = Object.keys(BLOCKED_WORDS)
      .filter(key => Number(blocked[key]) > 0)
      .map(key => t('{reason} ({cells})', {reason: words[key], cells: cellCount(Number(blocked[key]))}));
    const dry = Number(row.dry_cells) || 0;
    if (dry) reasons.push(t('too little water to hold a river ({cells})', {cells: cellCount(dry)}));
    const because = reasons.join('; ');
    if (kind === 'river') {
      if (flow && place) return t('Kept as a river all along it, carrying {flow} at its mouth into {place}.', {flow, place});
      if (flow) return t('Kept as a river all along it, carrying {flow} at its mouth.', {flow});
      if (place) return t('Kept as a river all along it into {place}.', {place});
      return t('Kept as a river all along it.');
    }
    if (kind === 'dry') {
      return reasons.length ? t('Dry: no river runs along it, because {reasons}.', {reasons: because})
        : t('Dry: no river runs along it.');
    }
    const rivers = Number(row.river_cells) || 0;
    const cells = Number(row.affected_cells) || 0;
    const head = rivers + (Number(row.under_water) || 0) >= cells
      ? t('A river runs all along it, but not all of its water follows the line')
      : t('Partly dry: {rivers} of {cells} carry a river', {rivers, cells: cellCount(cells)});
    const sentence = !flow ? `${head}.`
      : place ? t('{head}, {flow} at its mouth into {place}.', {head, flow, place})
        : t('{head}, {flow} at its mouth.', {head, flow});
    return sentence
      + (reasons.length ? ` ${t('The water leaves the line where {reasons}; those cells are marked on the map.', {reasons: because})}` : '');
  }

  /** What became of a branch removal after the rebuild, in a sentence. */
  function removalText(row, river = 'the river') {
    const kind = outcome(row);
    if (!kind) return t('Waiting for the next rebuild.');
    if (kind === 'unmatched') {
      // The saved report's reason (world/river_branches.apply) is a catalog message.
      return t('Nothing taken away: {reason}', {reason: row.reason ? t(String(row.reason)) : t('no branch runs there now.')});
    }
    const cells = Number(row.affected_cells) || 0;
    return t('Taken away: {cells} of channel. Its water still runs into {river} down the same valley.',
      {cells: cellCount(cells), river: riverName(river)});
  }

  /** What became of the old course a line replaced (the report row's
      `replaced`, world/river_inclusion.replaced_report), in a sentence;
      '' when the line replaces none. */
  function replacedText(row, discharge = value => `${Math.round(value)} m³/s`) {
    const old = row?.replaced;
    if (!old) return '';
    const cells = Number(old.cells) || 0;
    if (!cells) return t('Its old course is under water or under the line, so nothing went dry.');
    // Read again on the rebuilt ground (world/river_inclusion.current_course).
    const moved = Number(old.moved_cells) > 0
      ? ` ${t('A later edit moved it; the dashed stretch is where it runs now.')}` : '';
    const fed = old.fed_by || {};
    const why = [];
    if (Number(fed.line) > 0) why.push(t('the water could not leave along the line'));
    if (Number(fed.river) > 0) {
      const count = Number(fed.river);
      why.push(count === 1 ? t('{count} tributary still joins it', {count}) : t('{count} tributaries still join it', {count}));
    }
    if (Number(fed.lake) > 0) {
      const count = Number(fed.lake);
      why.push(count === 1 ? t('{count} lake still overflows into it', {count}) : t('{count} lakes still overflow into it', {count}));
    }
    const lakes = (old.lakes || []).filter(lake => !lake.overflows).length;
    const still = !lakes ? '' : ` ${lakes === 1 ? t('{count} lake on it no longer overflows.', {count: lakes})
      : t('{count} lakes on it no longer overflow.', {count: lakes})}`;
    if (old.status === 'dry') {
      const local = Number(old.dry_discharge_max_m3s) > 0
        ? ` ${t("Only its valley's own water crosses it now, at most {flow}, with no channel.", {flow: discharge(Number(old.dry_discharge_max_m3s))})}` : '';
      return `${t('Its old course is dry ({cells}).', {cells: cellCount(cells)})}${local}${still}${moved}`;
    }
    const reasons = why.join('; ');
    if (old.status === 'kept') {
      return `${why.length ? t('Its old course still carries a river, because {reasons}.', {reasons})
        : t('Its old course still carries a river.')}${still}${moved}`;
    }
    const values = {dry: Number(old.dry_cells) || 0, cells: cellCount(cells), reasons};
    return `${why.length ? t('Its old course is dry for {dry} of {cells}; below that it still carries a river, because {reasons}.', values)
      : t('Its old course is dry for {dry} of {cells}; below that it still carries a river.', values)}${still}${moved}`;
  }

  /** The offer to replace the old course, for the hint, or ''. */
  function courseText(check) {
    return check?.course ? said(check.course, 'message') : '';
  }

  /** The `replaces` a staged line keeps: the old course as the check read
      it off the saved world (world/river_lines.old_course). */
  function replacesOf(check) {
    const course = check?.course;
    if (!course || !Array.isArray(course.points) || !course.points.length) return null;
    return {
      points: course.points.map(point => [Number(point[0]), Number(point[1])]),
      ends: course.ends, river: course.river || null, label: course.label,
      leaves: course.leaves, meets: course.meets,
    };
  }

  /** The divide warning for a check (world/river_lines.check_line), or ''. */
  function divideText(check) {
    return check && check.crosses_divide ? said(check, 'message') : '';
  }

  /** The basin a line stays in, for the hint, or ''. */
  function basinText(check) {
    if (!check || check.crosses_divide || !check.basins?.length) return '';
    const basin = check.basins[0];
    return basin.name ? t('Stays in {basin}.', {basin: said(basin, 'label')}) : t('Stays in one river system.');
  }

  /* ----- editable river spline geometry (RV2b, pure & node-testable) ---- */

  function _wrapLon(lon) {
    let x = ((Number(lon) + 180) % 360 + 360) % 360 - 180;
    if (x === -180 && Number(lon) > 0) x = 180;
    return Number(x.toFixed(4));
  }

  function _clampLat(lat) {
    return Number(Math.max(-89.5, Math.min(89.5, Number(lat))).toFixed(4));
  }

  function _toPair(node) {
    return Array.isArray(node)
      ? [Number(node[0]), Number(node[1])]
      : [Number(node.lon), Number(node.lat)];
  }

  function _fromPair(lon, lat, sample) {
    const wLon = _wrapLon(lon);
    const cLat = _clampLat(lat);
    return Array.isArray(sample) ? [wLon, cLat] : { lon: wLon, lat: cLat };
  }

  function _unwrapPairs(nodes) {
    const out = (nodes || []).map(_toPair);
    for (let i = 1; i < out.length; i += 1) {
      const dx = out[i][0] - out[i - 1][0];
      if (dx > 180) {
        for (let j = i; j < out.length; j += 1) out[j][0] -= 360;
      } else if (dx < -180) {
        for (let j = i; j < out.length; j += 1) out[j][0] += 360;
      }
    }
    return out;
  }

  /** Centripetal Catmull-Rom spline through editable river control nodes,
      wrapping longitude cleanly across ±180°. Returns dense points in the
      same shape ({lon, lat} or [lon, lat]) as `nodes`. */
  function evaluateSpline(nodes, samplesPerSeg = 6) {
    if (!Array.isArray(nodes) || nodes.length < 2) return (nodes || []).slice();
    if (nodes.length === 2) return nodes.map(n => (Array.isArray(n) ? [...n] : { ...n }));
    const sample = nodes[0];
    const pts = _unwrapPairs(nodes);
    const n = pts.length;
    const segs = n - 1;
    const perSeg = Math.max(1, Math.min(samplesPerSeg, Math.floor((MAX_POINTS - 1) / segs)));
    const firstLeg = [pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]];
    const lastLeg = [pts[n - 1][0] - pts[n - 2][0], pts[n - 1][1] - pts[n - 2][1]];
    const ext = [
      [pts[0][0] - firstLeg[0], pts[0][1] - firstLeg[1]],
      ...pts,
      [pts[n - 1][0] + lastLeg[0], pts[n - 1][1] + lastLeg[1]],
    ];
    const dist = (a, b) => Math.max(Math.hypot(b[0] - a[0], b[1] - a[1]), 1e-6);
    const lerp = (a, b, ta, tb, t) => {
      const w = (t - ta) / Math.max(tb - ta, 1e-9);
      return [a[0] * (1 - w) + b[0] * w, a[1] * (1 - w) + b[1] * w];
    };
    const out = [_fromPair(pts[0][0], pts[0][1], sample)];
    for (let i = 0; i < segs; i += 1) {
      const p0 = ext[i], p1 = ext[i + 1], p2 = ext[i + 2], p3 = ext[i + 3];
      const t0 = 0;
      const t1 = t0 + Math.sqrt(dist(p0, p1));
      const t2 = t1 + Math.sqrt(dist(p1, p2));
      const t3 = t2 + Math.sqrt(dist(p2, p3));
      for (let s = 1; s <= perSeg; s += 1) {
        const t = t1 + (t2 - t1) * (s / perSeg);
        const a1 = lerp(p0, p1, t0, t1, t);
        const a2 = lerp(p1, p2, t1, t2, t);
        const a3 = lerp(p2, p3, t2, t3, t);
        const b1 = lerp(a1, a2, t0, t2, t);
        const b2 = lerp(a2, a3, t1, t3, t);
        const c = lerp(b1, b2, t1, t2, t);
        out.push(_fromPair(c[0], c[1], sample));
      }
    }
    return out;
  }

  /** Smooth interior spline nodes (keeping endpoints fixed). Optional `range`
      [startIdx, endIdx] restricts smoothing to one stretch. */
  function smoothNodes(nodes, { passes = 1, strength = 0.5, range = null } = {}) {
    if (!Array.isArray(nodes) || nodes.length < 3) return (nodes || []).slice();
    const sample = nodes[0];
    let pts = _unwrapPairs(nodes);
    const lo = range ? Math.max(1, Number(range[0])) : 1;
    const hi = range ? Math.min(pts.length - 2, Number(range[1])) : pts.length - 2;
    const w = Math.max(0, Math.min(1, Number(strength)));
    for (let p = 0; p < Math.max(1, passes); p += 1) {
      const next = pts.map(pair => [pair[0], pair[1]]);
      for (let i = lo; i <= hi; i += 1) {
        const avgLon = 0.25 * pts[i - 1][0] + 0.5 * pts[i][0] + 0.25 * pts[i + 1][0];
        const avgLat = 0.25 * pts[i - 1][1] + 0.5 * pts[i][1] + 0.25 * pts[i + 1][1];
        next[i][0] = pts[i][0] + (avgLon - pts[i][0]) * w;
        next[i][1] = pts[i][1] + (avgLat - pts[i][1]) * w;
      }
      pts = next;
    }
    return pts.map(([lon, lat]) => _fromPair(lon, lat, sample));
  }

  /** Insert a bend node perpendicular to segment (index, index + 1). */
  function addBend(nodes, index, { side = 1, factor = 0.32 } = {}) {
    if (!Array.isArray(nodes) || nodes.length < 2 || nodes.length >= MAX_POINTS) {
      return { nodes: (nodes || []).slice(), insertedIndex: -1 };
    }
    const sample = nodes[0];
    const pts = _unwrapPairs(nodes);
    const i = Math.max(0, Math.min(pts.length - 2, Number(index)));
    const a = pts[i], b = pts[i + 1];
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const len = Math.max(Math.hypot(dx, dy), 0.25);
    const nx = -dy / len, ny = dx / len;
    const offset = Math.max(0.2, Math.min(4.0, len * Number(factor))) * (side >= 0 ? 1 : -1);
    const mid = [(a[0] + b[0]) * 0.5 + nx * offset, (a[1] + b[1]) * 0.5 + ny * offset];
    const next = [...pts.slice(0, i + 1), mid, ...pts.slice(i + 1)];
    return {
      nodes: next.map(([lon, lat]) => _fromPair(lon, lat, sample)),
      insertedIndex: i + 1,
    };
  }

  /** Remove one interior bend node (refuses when <= 2 nodes or endpoint). */
  function removeNode(nodes, index) {
    if (!Array.isArray(nodes) || nodes.length <= 2) {
      return { nodes: (nodes || []).slice(), activeIndex: Math.max(0, (nodes || []).length - 1), removed: false };
    }
    const i = Number(index);
    if (i <= 0 || i >= nodes.length - 1) {
      return { nodes: nodes.slice(), activeIndex: Math.max(0, Math.min(nodes.length - 1, i)), removed: false };
    }
    const next = [...nodes.slice(0, i), ...nodes.slice(i + 1)];
    return { nodes: next, activeIndex: Math.min(i, next.length - 1), removed: true };
  }

  /** Nudge a single control node by (dLon, dLat) degrees. */
  function nudgeNode(nodes, index, dLon, dLat) {
    if (!Array.isArray(nodes) || !nodes.length) return [];
    const sample = nodes[0];
    const i = Math.max(0, Math.min(nodes.length - 1, Number(index)));
    const out = nodes.map(n => (Array.isArray(n) ? [...n] : { ...n }));
    const [lon, lat] = _toPair(out[i]);
    out[i] = _fromPair(lon + Number(dLon), lat + Number(dLat), sample);
    return out;
  }

  /** Shift a contiguous stretch [startIdx..endIdx] by (dLon, dLat), with
      smooth raised-cosine feathering so the shifted stretch blends cleanly. */
  function shiftStretch(nodes, startIdx, endIdx, dLon, dLat, { feather = true } = {}) {
    if (!Array.isArray(nodes) || !nodes.length) return [];
    const sample = nodes[0];
    const pts = _unwrapPairs(nodes);
    const lo = Math.max(0, Math.min(pts.length - 1, Math.min(Number(startIdx), Number(endIdx))));
    const hi = Math.max(0, Math.min(pts.length - 1, Math.max(Number(startIdx), Number(endIdx))));
    const span = Math.max(1, hi - lo);
    for (let i = lo; i <= hi; i += 1) {
      let weight = 1.0;
      if (feather && span >= 2) {
        const u = (i - lo) / span;
        weight = 0.5 - 0.5 * Math.cos(2 * Math.PI * u);
        // Keep the centre at full displacement and edges smoothly feathered.
        if (i === lo || i === hi) weight = (i === 0 || i === pts.length - 1) ? 0.35 : 0.25;
        else weight = Math.max(0.35, Math.sin(Math.PI * u));
      }
      pts[i][0] += Number(dLon) * weight;
      pts[i][1] += Number(dLat) * weight;
    }
    return pts.map(([lon, lat]) => _fromPair(lon, lat, sample));
  }

  /** Insert a control node at (lon, lat) along the nearest segment. */
  function insertNodeOnSegment(nodes, lon, lat) {
    if (!Array.isArray(nodes) || nodes.length < 2 || nodes.length >= MAX_POINTS) {
      return { nodes: (nodes || []).slice(), insertedIndex: -1 };
    }
    const sample = nodes[0];
    const pts = _unwrapPairs(nodes);
    let bestSeg = 0;
    let bestDist = Infinity;
    for (let i = 0; i < pts.length - 1; i += 1) {
      const a = pts[i], b = pts[i + 1];
      let px = Number(lon);
      while (px - a[0] > 180) px -= 360;
      while (px - a[0] < -180) px += 360;
      const py = Number(lat);
      const dx = b[0] - a[0], dy = b[1] - a[1];
      const len2 = dx * dx + dy * dy;
      const t = len2 > 1e-9 ? Math.max(0, Math.min(1, ((px - a[0]) * dx + (py - a[1]) * dy) / len2)) : 0.5;
      const d = Math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy));
      if (d < bestDist) {
        bestDist = d;
        bestSeg = i;
      }
    }
    const inserted = _fromPair(lon, lat, sample);
    const next = [...nodes.slice(0, bestSeg + 1), inserted, ...nodes.slice(bestSeg + 1)];
    return { nodes: next, insertedIndex: bestSeg + 1 };
  }

  return {
    MAX_POINTS,
    SKETCH_STEP_PX,
    BLOCKED_WORDS,
    isLine,
    isBranchRemoval,
    isSource,
    MODES,
    modeText,
    joinText,
    removalText,
    riverName,
    keepOf,
    label,
    outcome,
    outcomeText,
    replacedText,
    courseText,
    replacesOf,
    divideText,
    basinText,
    evaluateSpline,
    smoothNodes,
    addBend,
    removeNode,
    nudgeNode,
    shiftStretch,
    insertNodeOnSegment,
  };
}));
