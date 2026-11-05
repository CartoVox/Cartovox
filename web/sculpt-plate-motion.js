/* The Sculptor's Plate motion tool, in plain words.

   A tester asked to change a plate's direction in the editor, "though idk
   how that would work with mountains + other geology". Each plate shows
   the arrow it moves along; dragging the arrow's head sets a new bearing
   and speed. One drag is one `elevation_nudges` record,
   `{mode: 'plate_motion', plate, bearing_deg, speed_cm_yr}`, which the
   rebuild hands to the tectonics before any boundary is read
   (world/plate_motion.py). Every boundary of that plate is classified again
   from the new relative motion, so the ranges the generator raised follow
   it and the old ones fade; the author's own sculpting replays on top.

   The arrow sits on the plate cell nearest its centre (the same cell the
   rebuild fits the motion at) and its length is the speed: one cm/yr is
   ARROW_DEGREES_PER_CM_YR degrees of arc.

   Pure functions on plain data, so the same code runs in the browser and
   under `node` in the test suite. */
(function attachAtlasSculptPlateMotion(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptPlateMotion = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptPlateMotionModule() {
  'use strict';

  const MODE = 'plate_motion';
  const ARROW_DEGREES_PER_CM_YR = 0.6;
  /* world/plate_motion.py SPEED_PRESETS and limits. */
  const PRESETS = Object.freeze({ slow: 2, typical: 5, fast: 10 });
  const MIN_CM_YR = 0.5;
  const MAX_CM_YR = 60;
  const RADIANS = Math.PI / 180;

  function isMotion(operation) {
    return Boolean(operation) && operation.mode === MODE;
  }

  function clampSpeed(value) {
    const speed = Number(value);
    if (!Number.isFinite(speed)) return PRESETS.typical;
    return Math.round(Math.max(MIN_CM_YR, Math.min(MAX_CM_YR, speed)) * 10) / 10;
  }

  function normaliseBearing(value) {
    const bearing = Number(value);
    return Number.isFinite(bearing) ? Math.round((((bearing % 360) + 360) % 360) * 10) / 10 : 0;
  }

  /* Where an arrow of this speed ends, from its plate's anchor. */
  function arrowEnd(anchor, bearing, speed) {
    const lat = Number(anchor.lat) * RADIANS;
    const lon = Number(anchor.lon) * RADIANS;
    const delta = clampSpeed(speed) * ARROW_DEGREES_PER_CM_YR * RADIANS;
    const theta = Number(bearing) * RADIANS;
    const lat2 = Math.asin(Math.sin(lat) * Math.cos(delta)
      + Math.cos(lat) * Math.sin(delta) * Math.cos(theta));
    const lon2 = lon + Math.atan2(Math.sin(theta) * Math.sin(delta) * Math.cos(lat),
      Math.cos(delta) - Math.sin(lat) * Math.sin(lat2));
    return { lat: lat2 / RADIANS, lon: ((lon2 / RADIANS + 540) % 360) - 180 };
  }

  /* The bearing and speed an arrow dragged from `anchor` to `point` asks for. */
  function motionFromDrag(anchor, point) {
    const lat1 = Number(anchor.lat) * RADIANS;
    const lat2 = Number(point.lat) * RADIANS;
    const dLon = (Number(point.lon) - Number(anchor.lon)) * RADIANS;
    const y = Math.sin(dLon) * Math.cos(lat2);
    const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
    const cosine = Math.sin(lat1) * Math.sin(lat2) + Math.cos(lat1) * Math.cos(lat2) * Math.cos(dLon);
    const arc = Math.acos(Math.max(-1, Math.min(1, cosine))) / RADIANS;
    return { bearing_deg: normaliseBearing(Math.atan2(y, x) / RADIANS),
      speed_cm_yr: clampSpeed(arc / ARROW_DEGREES_PER_CM_YR) };
  }

  /* The motion every plate has now: its last staged record, else its last
     applied (enabled) record, else what the saved world built. */
  function effectiveMotions(plates, pending, applied) {
    const out = new Map();
    for (const plate of plates || []) {
      if (Number.isFinite(Number(plate.bearing_deg)) && Number.isFinite(Number(plate.speed_cm_yr))) {
        out.set(Number(plate.id), { bearing_deg: Number(plate.bearing_deg),
          speed_cm_yr: Number(plate.speed_cm_yr), source: 'built' });
      }
    }
    const take = (rows, source) => (rows || []).forEach((row) => {
      if (!isMotion(row) || row.enabled === false) return;
      out.set(Number(row.plate), { bearing_deg: Number(row.bearing_deg),
        speed_cm_yr: Number(row.speed_cm_yr), source, id: row.id });
    });
    take(applied, 'applied');
    take(pending, 'pending');
    return out;
  }

  function plateName(plate) {
    return plate?.name || `Plate ${Number(plate?.id) + 1}`;
  }

  /* One record for a plate's new motion. */
  function record(plate, motion) {
    const bearing = normaliseBearing(motion.bearing_deg);
    const speed = clampSpeed(motion.speed_cm_yr);
    return {
      mode: MODE, tool: MODE, plate: Number(plate.id),
      bearing_deg: bearing, speed_cm_yr: speed,
      lat: Number(plate.lat), lon: Number(plate.lon),
      feature_action_label: `${plateName(plate)} · ${Math.round(bearing)}° · ${speed} cm/yr`,
    };
  }

  /* The reversed motion: the same speed, the other way. */
  function reversed(motion) {
    return { bearing_deg: normaliseBearing(Number(motion.bearing_deg) + 180),
      speed_cm_yr: clampSpeed(motion.speed_cm_yr) };
  }

  /* How a plate's boundaries divide now, km each way. */
  function boundaryShares(plate) {
    const km = plate?.boundary_km || {};
    const total = ['converge', 'diverge', 'transform']
      .reduce((sum, key) => sum + Math.max(0, Number(km[key]) || 0), 0);
    if (!total) return null;
    const share = key => Math.round(100 * Math.max(0, Number(km[key]) || 0) / total);
    return { km: Math.round(total), converge: share('converge'), diverge: share('diverge'),
      transform: share('transform') };
  }

  /* The arrows as SVG, on a sheet `project` maps lat/lon onto. */
  function markup(plates, motions, selected, project) {
    const parts = [];
    for (const plate of plates || []) {
      const motion = motions.get(Number(plate.id));
      const start = project(plate);
      if (!start) continue;
      const chosen = selected !== null && selected !== undefined && Number(selected) === Number(plate.id);
      const classes = ['plate-motion-arrow', chosen ? 'is-selected' : '',
        motion?.source === 'pending' ? 'is-pending' : '', motion?.source === 'applied' ? 'is-applied' : '']
        .filter(Boolean).join(' ');
      let line = '';
      let head = '';
      if (motion) {
        const tip = project(arrowEnd(plate, motion.bearing_deg, motion.speed_cm_yr));
        // An arrow that crosses the seam is drawn on the near side.
        if (tip && Math.abs(tip.x - start.x) < (project.width || Infinity) / 2) {
          line = `<line class="plate-motion-shaft" x1="${start.x.toFixed(1)}" y1="${start.y.toFixed(1)}" `
            + `x2="${tip.x.toFixed(1)}" y2="${tip.y.toFixed(1)}"></line>`;
          head = `<circle class="plate-motion-head" data-plate-motion-head="${Number(plate.id)}" `
            + `cx="${tip.x.toFixed(1)}" cy="${tip.y.toFixed(1)}" r="${chosen ? 8 : 6}"></circle>`;
        }
      }
      parts.push(`<g class="${classes}" data-plate-motion="${Number(plate.id)}">${line}`
        + `<circle class="plate-motion-anchor" cx="${start.x.toFixed(1)}" cy="${start.y.toFixed(1)}" r="4"></circle>`
        // Its number, a few screen pixels off the anchor at any zoom
        // (map-geometry.js plateMarkMarkup).
        + `${head}<g transform="translate(${start.x.toFixed(1)} ${start.y.toFixed(1)})"><g class="plate-mark">`
        + `<text class="plate-motion-label" x="7" y="-7">${Number(plate.id) + 1}</text></g></g></g>`);
    }
    return parts.join('');
  }

  return {
    MODE, PRESETS, MIN_CM_YR, MAX_CM_YR, ARROW_DEGREES_PER_CM_YR,
    isMotion, clampSpeed, normaliseBearing, arrowEnd, motionFromDrag,
    effectiveMotions, record, reversed, boundaryShares, markup, plateName,
  };
}));
