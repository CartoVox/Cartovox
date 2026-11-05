/* The Sculptor's Mountain guide tool, in plain words.

   A tester asked: "here are my mountains, can you base YOUR mountains on my
   placement". The tool paints where mountains go, not the mountains. Every
   stroke the author paints joins one `elevation_nudges` record,
   `{mode: 'mountain_guide', strokes: [{points, width_km, strength}],
   own_ranges}`, which the rebuild hands to the tectonics before a single
   boundary is classified (world/mountain_guide.py). They build their own
   ranges along the marks -- parallel ridges, foothills, valleys -- and keep
   their other ranges low, unless `own_ranges` asks for those too.

   Pure functions on plain data, so the same code runs in the browser and
   under `node` in the test suite. */
(function attachAtlasSculptMountainGuide(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptMountainGuide = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptMountainGuideModule() {
  'use strict';

  const MODE = 'mountain_guide';
  /* world/mountain_guide.py STRENGTHS, WIDTH_KM, MAX_STROKES, MAX_POINTS. */
  const STRENGTHS = Object.freeze(['hills', 'mountains', 'high']);
  const WIDTH_KM = Object.freeze({ min: 20, max: 1500, default: 160 });
  const MAX_STROKES = 240;
  const MAX_POINTS = 600;
  const COLOURS = Object.freeze({ hills: '#c4aa70', mountains: '#965f36', high: '#f4f0e8' });

  function isGuide(operation) {
    return Boolean(operation) && operation.mode === MODE;
  }

  function clampWidth(value) {
    const width = Number(value);
    if (!Number.isFinite(width)) return WIDTH_KM.default;
    return Math.round(Math.max(WIDTH_KM.min, Math.min(WIDTH_KM.max, width)));
  }

  function strengthOf(value) {
    return STRENGTHS.includes(value) ? value : 'mountains';
  }

  /* Points a stroke keeps: one every quarter of its width on the ground,
     and always its last, so a long sweep stays small and replays exactly. */
  function spacingKm(widthKm) {
    return Math.max(clampWidth(widthKm) * 0.25, 5);
  }

  function point(lat, lon) {
    return { lat: Math.round(Number(lat) * 1000) / 1000, lon: Math.round(Number(lon) * 1000) / 1000 };
  }

  /* The pending record with one more stroke, or a new record holding it. */
  function withStroke(record, stroke, ownRanges) {
    const strokes = [...(record?.strokes || []), {
      points: (stroke.points || []).slice(0, MAX_POINTS).map(row => point(row.lat, row.lon)),
      width_km: clampWidth(stroke.width_km),
      strength: strengthOf(stroke.strength),
    }].slice(-MAX_STROKES);
    return {
      ...(record || {}), mode: MODE, tool: 'mountain-guide', strokes,
      own_ranges: Boolean(ownRanges),
      feature_action_label: label(strokes),
    };
  }

  function label(strokes) {
    const count = (strokes || []).length;
    return `Mountain guide · ${count} stroke${count === 1 ? '' : 's'}`;
  }

  /* Every stroke of every guide record that is switched on. */
  function strokesOf(records) {
    const out = [];
    for (const record of records || []) {
      if (!isGuide(record) || record.enabled === false) continue;
      for (const stroke of record.strokes || []) out.push(stroke);
    }
    return out;
  }

  /* The strokes as SVG on a sheet `project` maps lat/lon onto; `kmPerPx` is
     the sheet's scale at the equator, so a stroke is drawn its true width. */
  function markup(strokes, project, kmPerPx, draft) {
    const parts = [];
    const draw = (stroke, extra) => {
      const points = (stroke.points || []).map(project).filter(Boolean);
      if (!points.length) return;
      const width = Math.max(2, clampWidth(stroke.width_km) / Math.max(kmPerPx, 1e-6));
      const colour = COLOURS[strengthOf(stroke.strength)];
      // A stroke that crosses the seam is broken there, not drawn across the map.
      const runs = [[points[0]]];
      for (let i = 1; i < points.length; i += 1) {
        if (Math.abs(points[i].x - points[i - 1].x) > (project.width || Infinity) / 2) runs.push([]);
        runs[runs.length - 1].push(points[i]);
      }
      for (const run of runs) {
        const d = run.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
          + (run.length === 1 ? ` l0.01 0` : '');
        parts.push(`<path class="mountain-guide-stroke${extra}" d="${d}" stroke="${colour}" `
          + `stroke-width="${width.toFixed(1)}" data-mountain-guide-strength="${strengthOf(stroke.strength)}"></path>`);
      }
    };
    for (const stroke of strokes || []) draw(stroke, '');
    if (draft) draw(draft, ' is-draft');
    return parts.join('');
  }

  /* The review's numbers, as the panel says them. */
  function reviewFacts(review) {
    if (!review) return null;
    const share = value => (value === null || value === undefined ? null : Math.round(Number(value) * 100));
    return {
      honoured: share(review.mountain_share_above_1500m ?? review.honoured_share),
      outside: share(review.outside_share_above_1500m),
      missed: (review.unhonoured || []).length,
      overSea: Math.round(Number(review.marked_over_sea_km2 || 0)),
    };
  }

  return {
    MODE, STRENGTHS, WIDTH_KM, MAX_STROKES, MAX_POINTS, COLOURS,
    isGuide, clampWidth, strengthOf, spacingKm, withStroke, label, strokesOf, markup, reviewFacts,
  };
}));
