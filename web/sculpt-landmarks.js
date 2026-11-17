/* The places on the map, while the Sculptor is out.

   A tester: "the settlement map doesn't line up with the exact location, and
   the Landmarks overlay disappears as soon as I hit sculpt. So if I want to
   edit a city, I still have to make sure I'm blindly clicking near the
   simulated space." The first half was the projection (overlay-projection.js);
   this is the second. The Landmarks overlay (world/lore_map.py, drawn by
   world-exploration.js) stays on the map in Sculpt, with the author's own
   choice of categories, and what it draws becomes something to aim at:

   - In Select, a marker under the pointer is highlighted with its name, a
     click selects the feature it stands for (the same feature panel a click
     on its cell opens), and a settlement's marker can be dragged to stage a
     move -- the same staged move the panel's Move button makes, checked by
     the same server rule, undone by the same Undo.
   - A staged edit shows where it will land at once: a moved or removed city
     keeps a ghost where it stands today, and the new place is marked, before
     anything is re-simulated.

   Every other tool keeps the map. A brush that stopped painting because a
   town was under it would be a worse bug than the one this fixes, so markers
   are targets in Select only and pictures everywhere else.

   Hit-testing is done here in screen pixels from each marker's projected
   point rather than by the browser under the pointer: the same code answers
   at every zoom (the reach grows with the drawn marker), on every projection
   and turn (points come from AtlasMapGeometry, which knows both), and near
   the seam of a turned sheet, where a marker can sit a sheet's width away.

   Pure functions on plain data, so the same code runs in the browser and
   under `node` in the test suite. */
(function attachAtlasSculptLandmarks(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptLandmarks = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptLandmarksModule() {
  'use strict';

  /* The Landmarks categories whose markers stand for something the Sculptor
     can select. Roads, borders and labels are drawn but not aimed at: a road
     is selected from its own cells, and a realm's name is not the realm. */
  const TARGET_CATEGORIES = Object.freeze([
    'capitals', 'settlements', 'ports', 'wonders', 'story_pins', 'passes',
    'drawn_cities',
  ]);
  // Generated settlements keep their summary ids (C capitals, s regional
  // centres, t towns) on the Landmarks overlay and in the Sculptor alike.
  const SETTLEMENT_ID = /^[Cst]\d+$/;
  const SETTLEMENT_CATEGORIES = new Set(['capitals', 'settlements', 'ports']);
  // A marker's ring in screen pixels (world-exploration.js draws it as a
  // .plate-mark, its size on screen at any zoom), and so is its reach.
  const MARKER_RADIUS = { capitals: 6.2, wonders: 6.2 };
  const DEFAULT_MARKER_RADIUS = 4.6;
  const MIN_REACH_PX = 12;

  function finite(value) {
    // Number(null) is 0, which is a place; a missing coordinate is not.
    if (value === null || value === undefined || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function escapeText(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[char]);
  }

  /** The Sculptor feature id of a generated settlement's marker, or null. */
  function settlementFeatureId(target) {
    if (!target || !SETTLEMENT_CATEGORIES.has(target.category)) return null;
    const id = String(target.id || '');
    return SETTLEMENT_ID.test(id) ? `civilization:settlement:${id}` : null;
  }

  /** The markers on screen that stand for an editable feature. `shown` is
      the set of Landmarks categories the author has ticked. */
  function targets(loreData, shown) {
    const chosen = shown instanceof Set ? shown : new Set(shown || []);
    return (loreData?.features || []).flatMap(feature => {
      if (!TARGET_CATEGORIES.includes(feature.category)
          || !chosen.has(feature.category)) return [];
      const lat = finite(feature.lat);
      const lon = finite(feature.lon);
      if (lat === null || lon === null) return [];
      const target = {
        id: String(feature.id || ''),
        name: String(feature.name || feature.id || 'Place'),
        category: feature.category,
        lat, lon,
      };
      target.featureId = settlementFeatureId(target);
      // Only a generated settlement is dragged: a placed city is the
      // author's own ask of the brief, and a landmark has nothing to move.
      target.draggable = Boolean(target.featureId);
      target.radius = MARKER_RADIUS[feature.category] || DEFAULT_MARKER_RADIUS;
      return [target];
    });
  }

  function sameName(left, right) {
    return String(left || '').trim().toLowerCase()
      === String(right || '').trim().toLowerCase();
  }

  /** Which of the Sculptor's candidates under a marker the marker means.

      The server offers everything within reach of a point, nearest first:
      the town, the road through it, its realm, its biome. The marker names
      one of them. By id when the two agree on one (settlements, story pins),
      then by name (places of power, passes), then the nearest place of the
      same sort, and only then whatever the server put first. */
  function matchCandidate(target, candidates) {
    const rows = Array.isArray(candidates) ? candidates : [];
    if (!target || !rows.length) return rows[0] || null;
    const wanted = new Set([target.featureId,
      target.category === 'story_pins' ? `story:story_pin:${target.id}` : null]
      .filter(Boolean));
    const byId = rows.find(row => wanted.has(String(row.id || '')));
    if (byId) return byId;
    const byName = rows.find(row => sameName(row.name, target.name)
      && ['civilization', 'fantasy', 'story', 'settlement'].includes(row.domain));
    if (byName) return byName;
    const places = SETTLEMENT_CATEGORIES.has(target.category)
      || target.category === 'drawn_cities'
      ? rows.find(row => row.domain === 'civilization' && row.type === 'settlement')
      : rows.find(row => ['fantasy', 'story'].includes(row.domain)
        || (row.domain === 'settlement' && row.type === 'pass'));
    return places || rows[0];
  }

  /** The nearest of `points` ({x, y, reach}) to `pointer`, within reach.

      `seamWidth` is the sheet's width on screen: a turned sheet repeats, so
      a marker a sheet's width away is under the pointer as well. */
  function hitTest(points, pointer, seamWidth) {
    if (!pointer || !Array.isArray(points)) return null;
    const width = Number(seamWidth) > 0 ? Number(seamWidth) : 0;
    let best = null;
    let bestDistance = Infinity;
    for (const point of points) {
      if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) continue;
      let dx = Math.abs(pointer.x - point.x);
      if (width) dx = Math.min(dx, Math.abs(dx - width));
      const distance = Math.hypot(dx, pointer.y - point.y);
      const reach = Number(point.reach) > 0 ? Number(point.reach) : MIN_REACH_PX;
      if (distance <= reach && distance < bestDistance) {
        best = point;
        bestDistance = distance;
      }
    }
    return best;
  }

  /** How far from a marker's centre a pointer still reaches it, in screen
      pixels. The marker keeps its size on screen at any zoom, so the reach
      does too: deep in the zoom it once grew to a hundred pixels and more,
      and a click meant for the ground beside a town picked the town. */
  function reachPx(target) {
    const drawn = Number(target?.radius) || DEFAULT_MARKER_RADIUS;
    return Math.max(MIN_REACH_PX, drawn + 5);
  }

  /** The staged edits that move a place, in the terms the overlay draws.

      Only edits with a place: a settlement moved, placed, removed or kept,
      a landmark removed, a story pin added. Terrain edits draw their own
      footprints (editor.js) and are not repeated here. */
  function pendingMarks(pendingEdits) {
    const marks = [];
    const point = (lat, lon) => {
      const latitude = finite(lat);
      const longitude = finite(lon);
      return latitude === null || longitude === null
        ? null : { lat: latitude, lon: longitude };
    };
    (pendingEdits?.feature_removals || []).forEach((operation, index) => {
      if (!operation || operation.enabled === false) return;
      const action = String(operation.action || '');
      const name = String(operation.feature_name || 'Place');
      const base = {
        bucket: 'feature_removals', index, id: operation.id ?? null, name,
        featureId: operation.feature_id || null,
      };
      if (operation.domain === 'civilization' && action === 'move') {
        const from = point(operation.lat, operation.lon);
        const to = point(operation.target_lat, operation.target_lon);
        if (from && to) marks.push({ ...base, kind: 'move', from, to });
      } else if (operation.domain === 'civilization' && action === 'add') {
        const to = point(operation.target_lat, operation.target_lon);
        if (to) marks.push({ ...base, kind: 'add', from: null, to });
      } else if (action === 'keep') {
        const from = point(operation.lat, operation.lon);
        if (from && operation.domain === 'civilization') {
          marks.push({ ...base, kind: 'keep', from, to: null });
        }
      } else if (action === 'remove'
          && ['civilization', 'fantasy', 'story', 'settlement'].includes(operation.domain)
          && !['road', 'sea_lane', 'railway', 'wall', 'realm'].includes(operation.feature_type)) {
        const from = point(operation.lat, operation.lon);
        if (from) marks.push({ ...base, kind: 'remove', from, to: null });
      }
    });
    (pendingEdits?.custom_pois || []).forEach((pin, index) => {
      const to = point(pin?.lat, pin?.lon);
      if (to) {
        marks.push({ bucket: 'custom_pois', index, id: pin.id ?? null,
          name: String(pin.name || 'Story pin'), featureId: null,
          kind: 'pin', from: null, to });
      }
    });
    return marks;
  }

  /** The markers a staged edit takes away from where they stand today. */
  function ghostedTargets(marks, allTargets) {
    const away = new Set();
    for (const mark of marks || []) {
      if (!['move', 'remove'].includes(mark.kind) || !mark.from) continue;
      const match = (allTargets || []).find(target =>
        (mark.featureId && target.featureId === mark.featureId)
        || (sameName(target.name, mark.name)
          && Math.abs(target.lat - mark.from.lat) < 2
          && Math.abs(((target.lon - mark.from.lon + 540) % 360) - 180) < 2));
      if (match) away.add(match.id);
    }
    return away;
  }

  /* A staged edit's own picture from the server (the coral old place and
     green new place of a moved town, a reshaped boundary's cells) is kept
     by the edit's id and shown only while that edit is still waiting. It
     used to be a copy held beside the edit: removing the edit from the
     Edits list, switching it off or closing the Sculptor left the town's
     old and new cells painted on the map in any map mode (a V16.1 tester). */
  const PREVIEW_BUCKETS = ['feature_removals', 'elevation_nudges', 'custom_pois'];

  function isWaiting(pendingEdits, id) {
    if (id === null || id === undefined) return false;
    return PREVIEW_BUCKETS.some(bucket => (pendingEdits?.[bucket] || []).some(
      row => row && String(row.id) === String(id) && row.enabled !== false));
  }

  /** The picture to draw for the staged edit `id`, or null when the
      Sculptor is closed or the edit is gone or switched off. `previews` is
      a Map of edit id to picture. */
  function stagedPreview(pendingEdits, previews, id, { open = true } = {}) {
    if (!open || !previews?.get || !isWaiting(pendingEdits, id)) return null;
    return previews.get(id) || null;
  }

  /* Dragging a town selects it so the move goes through the panel's own
     check. That selection was the drag's, not the author's: once its move
     is undone, removed or discarded, the town is let go again, so the map
     goes back to the picture it showed before the drag (no selection cross
     where the town stands). `drag` is {featureId, operationId}. */
  function dragSelectionLapsed(drag, pendingEdits, selectedId) {
    if (!drag) return false;
    if (String(selectedId ?? '') !== String(drag.featureId ?? '')) return false;
    return !(pendingEdits?.feature_removals || []).some(
      row => row && String(row.id) === String(drag.operationId));
  }

  /** Where settlements fit, read from the fit picture the server paints
      (world/feature_civilization.py: green passes, dark fails, clear is sea
      or an occupied cell). `pixels` is an ImageData-like {data,width,height}
      in degrees. Answers 'fits', 'poor', 'none' or null when unknown. */
  function cellOf(width, height, lat, lon) {
    const latitude = finite(lat);
    const longitude = finite(lon);
    if (latitude === null || longitude === null) return null;
    const wrapped = ((longitude + 180) % 360 + 360) % 360;
    return {
      column: Math.min(width - 1, Math.floor(wrapped / 360 * width)),
      row: Math.min(height - 1, Math.max(0, Math.floor((90 - latitude) / 180 * height))),
    };
  }

  /* The picture is one pixel per saved cell, so it also says when a marker
     is let go in the cell it came from: 'here', and nothing to stage. */
  function fitAt(pixels, lat, lon, from = null) {
    if (!pixels?.data || !(pixels.width > 0) || !(pixels.height > 0)) return null;
    const cell = cellOf(pixels.width, pixels.height, lat, lon);
    if (!cell) return null;
    const origin = from && cellOf(pixels.width, pixels.height, from.lat, from.lon);
    if (origin && origin.row === cell.row && origin.column === cell.column) return 'here';
    const { row, column } = cell;
    const at = (row * pixels.width + column) * 4;
    const alpha = pixels.data[at + 3];
    if (!alpha) return 'none';
    return pixels.data[at + 1] > 120 ? 'fits' : 'poor';
  }

  /* ----- drawing ------------------------------------------------------- */

  /** SVG for the editing layer, a fitted overlay (map-geometry.js
      fitPlateOverlay). `project(lat, lon)` answers a point in the layer's
      own units, or null off the sheet. Rings, crosses and names are drawn
      round their point in screen pixels (.plate-mark, as plateMarkMarkup
      writes it), so they keep their size at any zoom without a redraw;
      deep in the zoom a moved town's rings were once hundreds of pixels
      across and hid the ground they marked. */
  function markup(options) {
    const project = options?.project;
    if (typeof project !== 'function') return '';
    const parts = [];
    const at = place => (place ? project(place.lat, place.lon) : null);
    const pointMark = (point, inner) => point
      ? `<g transform="translate(${point.x.toFixed(2)} ${point.y.toFixed(2)})">`
        + `<g class="plate-mark">${inner}</g></g>` : '';
    const label = (point, text, className) => pointMark(point,
      `<text class="sculpt-landmark-label${className ? ` ${className}` : ''}" x="9" y="-9" `
        + `style="font-size:11px">${escapeText(text)}</text>`);
    // A ring is `radius` screen pixels, but never smaller than the marker
    // it circles, which keeps its size on screen too.
    const ring = (point, radius, className, around = DEFAULT_MARKER_RADIUS) => pointMark(point,
      `<circle class="${className}" r="${Math.max(radius, around + 2.5).toFixed(3)}"></circle>`);
    const link = (from, to, className) => {
      if (!from || !to) return '';
      // A move that crosses the seam of a turned sheet is not drawn across
      // the whole map; the two marks say enough.
      if (Math.abs(from.x - to.x) > (Number(options.width) || Infinity) / 2) return '';
      return `<line class="${className}" x1="${from.x.toFixed(2)}" y1="${from.y.toFixed(2)}" `
        + `x2="${to.x.toFixed(2)}" y2="${to.y.toFixed(2)}"></line>`;
    };
    for (const mark of options.marks || []) {
      const from = at(mark.from);
      const to = at(mark.to);
      const title = `<title>${escapeText(({
        move: `Move ${mark.name} (staged)`, add: `${mark.name} (staged)`,
        remove: `Remove ${mark.name} (staged)`, keep: `Keep ${mark.name} in place (staged)`,
        pin: `${mark.name} (staged story pin)`,
      })[mark.kind] || mark.name)}</title>`;
      const group = [];
      if (mark.kind === 'move') {
        group.push(link(from, to, 'sculpt-landmark-link'));
        group.push(ring(from, 8, 'sculpt-landmark-ghost'));
        group.push(ring(to, 7, 'sculpt-landmark-new'));
        group.push(label(to, `${mark.name} · staged`, 'is-pending'));
      } else if (mark.kind === 'add' || mark.kind === 'pin') {
        group.push(ring(to, 7, `sculpt-landmark-new${mark.kind === 'pin' ? ' is-pin' : ''}`));
        group.push(label(to, `${mark.name} · staged`, 'is-pending'));
      } else if (mark.kind === 'remove' && from) {
        group.push(ring(from, 8, 'sculpt-landmark-ghost'));
        group.push(pointMark(from, '<path class="sculpt-landmark-cross" d="M-7 -7L7 7M7 -7L-7 7"></path>'));
      } else if (mark.kind === 'keep') {
        group.push(ring(from, 9.5, 'sculpt-landmark-kept'));
      }
      parts.push(`<g class="sculpt-landmark-pending is-${mark.kind}" `
        + `data-pending-kind="${mark.kind}" data-pending-name="${escapeText(mark.name)}">`
        + `${title}${group.join('')}</g>`);
    }
    const hover = options.hover;
    if (hover && !options.drag) {
      const point = at(hover);
      if (point) {
        parts.push(`<g class="sculpt-landmark-hover${hover.draggable ? ' is-draggable' : ''}" `
          + `data-hover-name="${escapeText(hover.name)}">`
          + ring(point, (Number(hover.radius) || DEFAULT_MARKER_RADIUS) + 4.5,
            'sculpt-landmark-halo', Number(hover.radius) || DEFAULT_MARKER_RADIUS)
          + label(point, hover.hint ? `${hover.name} · ${hover.hint}` : hover.name, '')
          + '</g>');
      }
    }
    const drag = options.drag;
    if (drag?.to) {
      const from = at(drag.from);
      const to = at(drag.to);
      const verdict = drag.fit === 'fits' ? 'is-fit'
        : drag.fit === 'poor' || drag.fit === 'none' ? 'is-unfit' : '';
      const note = drag.fit === 'fits' ? 'settles here'
        : drag.fit === 'poor' ? 'too poor to settle'
          : drag.fit === 'none' ? 'no room here'
            : drag.fit === 'here' ? 'where it stands' : 'release to check';
      parts.push(`<g class="sculpt-landmark-drag ${verdict}" data-drag-fit="${escapeText(drag.fit || '')}">`
        + link(from, to, 'sculpt-landmark-link')
        + ring(from, 8, 'sculpt-landmark-ghost')
        + ring(to, 7.5, 'sculpt-landmark-new')
        + label(to, `Move ${drag.name} · ${note}`, verdict)
        + '</g>');
    }
    return parts.join('');
  }

  /* Where the Road tool joins an end to a town. The rebuild's rule
     (world/settlement.author_route_join_km): an end joins the nearest town
     within `km` of it on the ground, or within one grid cell where a cell is
     larger, since a town is a whole cell. The tool shows an end joined by that
     same rule, so the town it names is the town the rebuild reaches. A town's
     dot within `px` on screen is aimed at too, as a hand aims at a dot at any
     zoom; the end is then put on the town, which the rebuild joins as well.
     An end joined to a town follows it `follow` times as far on a rebuild, so
     a sculpt that moves the town a cell does not cut the road off it. */
  const ROAD_JOIN = Object.freeze({ km: 30, cells: 1, follow: 2, px: 14 });

  function roadJoinKm(cellKm, joined = false) {
    const cell = Number(cellKm);
    const reach = Math.max(ROAD_JOIN.km, ROAD_JOIN.cells * (Number.isFinite(cell) ? cell : 0));
    return reach * (joined ? ROAD_JOIN.follow : 1);
  }

  /** Great-circle distance in km (haversine), as world/settlement.ground_km. */
  function groundKm(lon1, lat1, lon2, lat2, radiusKm) {
    const rad = Math.PI / 180;
    const phi1 = lat1 * rad;
    const phi2 = lat2 * rad;
    const dphi = phi2 - phi1;
    const dlmb = (lon2 - lon1) * rad;
    const a = Math.sin(dphi / 2) ** 2 + Math.cos(phi1) * Math.cos(phi2) * Math.sin(dlmb / 2) ** 2;
    return 2 * Number(radiusKm) * Math.asin(Math.sqrt(Math.min(1, Math.max(0, a))));
  }

  /** The town a road's end joins, if any: `places` are `{name, lat, lon}`,
      `point` the clicked `{lat, lon}`; `options.joinKm` is the world's join
      distance (roadJoinKm of its cell), `options.radiusKm` its planet, and
      `options.screenPx(place)` how far the town's dot is from the pointer on
      screen (null when it is not drawn). Returns `{place, km, by}` with `by`
      'ground' (the rebuild's rule) or 'screen' (aimed at), or null. */
  function roadJoin(places, point, options = {}) {
    const lat = finite(point?.lat);
    const lon = finite(point?.lon);
    if (lat === null || lon === null) return null;
    const radiusKm = Number(options.radiusKm) > 0 ? Number(options.radiusKm) : 6371;
    const joinKm = Number(options.joinKm) > 0 ? Number(options.joinKm) : roadJoinKm(0);
    let ground = null;
    let screen = null;
    for (const place of places || []) {
      const placeLat = finite(place?.lat);
      const placeLon = finite(place?.lon);
      if (placeLat === null || placeLon === null) continue;
      const km = groundKm(lon, lat, placeLon, placeLat, radiusKm);
      if (km <= joinKm && (!ground || km < ground.km)) ground = { place, km, by: 'ground' };
      const px = typeof options.screenPx === 'function' ? options.screenPx(place) : null;
      if (Number.isFinite(px) && px <= ROAD_JOIN.px && (!screen || px < screen.px)) {
        screen = { place, km, px, by: 'screen' };
      }
    }
    if (ground) return ground;
    return screen ? { place: screen.place, km: screen.km, by: 'screen' } : null;
  }

  return {
    TARGET_CATEGORIES,
    ROAD_JOIN,
    roadJoinKm,
    groundKm,
    roadJoin,
    targets,
    settlementFeatureId,
    matchCandidate,
    hitTest,
    reachPx,
    pendingMarks,
    ghostedTargets,
    stagedPreview,
    dragSelectionLapsed,
    fitAt,
    markup,
  };
}));
