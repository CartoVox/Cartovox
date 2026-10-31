/* Motion arrows on Import's plate map page.

   A tester: "When importing tectonics, is it possible to define a direction
   on them?" Each region of the plate map shows a dot where the build reads
   its motion (its centre on the sphere, world/tectonic_guide.world_regions);
   dragging out of the dot draws an arrow whose direction is where the
   plate drifts and whose length is its speed in cm/yr. A region with no
   arrow keeps the simulated motion, exactly as before. The arrows travel in
   the Tectonic Director's plan (tectonic-director.js setGuideMotion) as a
   drift bearing and `speed_cm_yr`, and the build fits each plate an Euler
   rotation to its arrow (world/tectonics.py _guided_motions).

   The page also reads what the arrows do along every edge two regions
   share, by the solver's own rule, and says plainly where two plates pull
   apart under mountains the author's map draws: those mountains are not
   what the plates will raise there.

   Pure functions on plain data, so the same code runs in the browser and
   under `node` in the test suite. */
(function attachAtlasImportPlateMotions(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportPlateMotions = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function importPlateMotionsModule() {
  'use strict';

  const PRESETS = Object.freeze({ slow: 2, typical: 5, fast: 10 });
  const MIN_CM_YR = 0.5;
  const MAX_CM_YR = 60;
  /* On the 1000 x 500 sheet a degree is 2.78 units; 10 cm/yr draws 15°. */
  const ARROW_DEGREES_PER_CM_YR = 1.5;
  const SHEET = Object.freeze({ width: 1000, height: 500 });
  /* Mountain points pulling apart before the page calls an edge out. */
  const CONFLICT_POINTS = 2;
  const RADIANS = Math.PI / 180;

  function clampSpeed(value) {
    const speed = Number(value);
    if (!Number.isFinite(speed)) return PRESETS.typical;
    return Math.round(Math.max(MIN_CM_YR, Math.min(MAX_CM_YR, speed)) * 10) / 10;
  }

  function project(point) {
    return { x: (Number(point.lon) + 180) / 360 * SHEET.width,
      y: (90 - Number(point.lat)) / 180 * SHEET.height };
  }

  function unproject(x, y) {
    return { lat: Math.max(-89.9, Math.min(89.9, 90 - y / SHEET.height * 180)),
      lon: ((x / SHEET.width * 360 + 360) % 360) - 180 };
  }

  function unit(lat, lon) {
    return [Math.cos(lat * RADIANS) * Math.cos(lon * RADIANS),
      Math.cos(lat * RADIANS) * Math.sin(lon * RADIANS), Math.sin(lat * RADIANS)];
  }
  function cross(a, b) {
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  }
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function along(lat, lon, bearing) {
    const east = [-Math.sin(lon * RADIANS), Math.cos(lon * RADIANS), 0];
    const north = [-Math.sin(lat * RADIANS) * Math.cos(lon * RADIANS),
      -Math.sin(lat * RADIANS) * Math.sin(lon * RADIANS), Math.cos(lat * RADIANS)];
    const b = bearing * RADIANS;
    return north.map((value, index) => value * Math.cos(b) + east[index] * Math.sin(b));
  }

  function arrowEnd(seed, bearing, speed) {
    const lat = Number(seed.lat) * RADIANS;
    const lon = Number(seed.lon) * RADIANS;
    const delta = clampSpeed(speed) * ARROW_DEGREES_PER_CM_YR * RADIANS;
    const theta = Number(bearing) * RADIANS;
    const lat2 = Math.asin(Math.sin(lat) * Math.cos(delta)
      + Math.cos(lat) * Math.sin(delta) * Math.cos(theta));
    const lon2 = lon + Math.atan2(Math.sin(theta) * Math.sin(delta) * Math.cos(lat),
      Math.cos(delta) - Math.sin(lat) * Math.sin(lat2));
    return { lat: lat2 / RADIANS, lon: ((lon2 / RADIANS + 540) % 360) - 180 };
  }

  /* The bearing at the seed of the great circle to `point`, and the speed
     its arc stands for. */
  function motionFromDrag(seed, point) {
    const lat1 = Number(seed.lat) * RADIANS;
    const lat2 = Number(point.lat) * RADIANS;
    const dLon = (Number(point.lon) - Number(seed.lon)) * RADIANS;
    const y = Math.sin(dLon) * Math.cos(lat2);
    const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
    const cosine = Math.sin(lat1) * Math.sin(lat2) + Math.cos(lat1) * Math.cos(lat2) * Math.cos(dLon);
    const arc = Math.acos(Math.max(-1, Math.min(1, cosine))) / RADIANS;
    const bearing = ((Math.atan2(y, x) / RADIANS) % 360 + 360) % 360;
    return { bearing_deg: Math.round(bearing * 10) / 10,
      speed_cm_yr: clampSpeed(arc / ARROW_DEGREES_PER_CM_YR) };
  }

  /* The solver's rotation for a region given its arrow: the pole a quarter
     turn from the seed, square to the arrow, scaled by the speed. */
  function rotation(seed, motion) {
    if (!motion) return null;
    const where = unit(seed.lat, seed.lon);
    const pole = cross(where, along(seed.lat, seed.lon, motion.bearing_deg));
    const size = Math.hypot(...pole) || 1;
    return pole.map(value => value / size * clampSpeed(motion.speed_cm_yr));
  }

  /* 'converge', 'diverge' or 'transform' at one edge point [lat, lon,
     bearing across from the lower id, mountain?]; null when either side
     is simulated. The classifier's own 0.30 share decides. */
  function pointMotion(first, second, point) {
    if (!first || !second) return null;
    const where = unit(point[0], point[1]);
    const a = cross(first, where);
    const b = cross(second, where);
    const relative = b.map((value, index) => value - a[index]);
    const size = Math.hypot(...relative);
    if (size < 1e-9) return null;
    // The other plate's velocity relative to ours, read along the way
    // across to it: moving toward us closes the edge.
    const closing = -dot(relative, along(point[0], point[1], point[2])) / size;
    if (closing > 0.3) return 'converge';
    if (closing < -0.3) return 'diverge';
    return 'transform';
  }

  /* Each shared edge with what the arrows do along it, and the edges where
     plates pull apart under the author's own mountains. */
  function review(world, motions) {
    const regions = new Map((world?.regions || []).map(row => [Number(row.id), row]));
    const edges = [];
    const conflicts = [];
    for (const edge of world?.edges || []) {
      const [low, high] = (edge.between || []).map(Number);
      const first = regions.get(low);
      const second = regions.get(high);
      if (!first || !second) continue;
      const turns = [rotation(first, motions.get(low)), rotation(second, motions.get(high))];
      const counts = { converge: 0, diverge: 0, transform: 0 };
      let mountains = 0;
      let parting = 0;
      for (const point of edge.points || []) {
        const motion = pointMotion(turns[0], turns[1], point);
        if (motion) counts[motion] += 1;
        if (point[3] === 1) {
          mountains += 1;
          if (motion === 'diverge') parting += 1;
        }
      }
      const known = counts.converge + counts.diverge + counts.transform;
      const main = known ? Object.keys(counts).reduce(
        (best, key) => (counts[key] > counts[best] ? key : best), 'converge') : null;
      const row = { between: [low, high], length_km: Number(edge.length_km || 0), main,
        share: known ? counts[main] / known : 0, mountains, parting };
      edges.push(row);
      if (parting >= CONFLICT_POINTS && parting * 2 >= mountains) conflicts.push(row);
    }
    return { edges, conflicts };
  }

  /* The page's sheet: the plate regions as the world will hold them, a dot
     at each region's seed and its arrow, if it has one. */
  function markup(world, motions, selected, escapeHtml = String) {
    const picture = world?.picture_data_url
      ? `<image href="${escapeHtml(world.picture_data_url)}" x="0" y="0" width="${SHEET.width}" `
        + `height="${SHEET.height}" preserveAspectRatio="none"></image>` : '';
    const arrows = (world?.regions || []).map((region) => {
      const id = Number(region.id);
      const start = project(region);
      const motion = motions.get(id);
      const chosen = selected !== null && selected !== undefined && Number(selected) === id;
      let shaft = '';
      if (motion) {
        const tip = project(arrowEnd(region, motion.bearing_deg, motion.speed_cm_yr));
        if (Math.abs(tip.x - start.x) < SHEET.width / 2) {
          shaft = `<line class="import-plate-shaft" x1="${start.x.toFixed(1)}" y1="${start.y.toFixed(1)}" `
            + `x2="${tip.x.toFixed(1)}" y2="${tip.y.toFixed(1)}"></line>`
            + `<circle class="import-plate-head" cx="${tip.x.toFixed(1)}" cy="${tip.y.toFixed(1)}" r="7"></circle>`;
        }
      }
      return `<g class="import-plate-arrow${chosen ? ' is-selected' : ''}${motion ? ' has-motion' : ''}" `
        + `data-import-plate-region="${id}">${shaft}`
        + `<circle class="import-plate-seed" cx="${start.x.toFixed(1)}" cy="${start.y.toFixed(1)}" r="${chosen ? 11 : 9}"></circle>`
        + `<text class="import-plate-number" x="${start.x.toFixed(1)}" y="${start.y.toFixed(1)}">${id + 1}</text></g>`;
    }).join('');
    return picture + arrows;
  }

  /* The region whose dot or arrow head is nearest a sheet point, within
     `reach` sheet units. */
  function regionAt(world, motions, x, y, reach = 22) {
    let best = null;
    let distance = reach;
    for (const region of world?.regions || []) {
      const points = [project(region)];
      const motion = motions.get(Number(region.id));
      if (motion) points.push(project(arrowEnd(region, motion.bearing_deg, motion.speed_cm_yr)));
      for (const point of points) {
        const gap = Math.hypot(point.x - x, point.y - y);
        if (gap < distance) {
          distance = gap;
          best = Number(region.id);
        }
      }
    }
    return best;
  }

  return { PRESETS, MIN_CM_YR, MAX_CM_YR, SHEET, ARROW_DEGREES_PER_CM_YR, clampSpeed,
    project, unproject, arrowEnd, motionFromDrag, rotation, pointMotion, review, markup,
    regionAt };
}));
