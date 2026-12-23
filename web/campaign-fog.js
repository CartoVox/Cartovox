/* Fog of war on a campaign's world map (world/campaign_fog.py): the same
   rule -- the last step that reaches a place decides whether the players can
   see it -- and the fog drawn as an SVG mask in whatever projection the
   campaign map is shown in. On a flat world the measure is its sheet
   ({sheet: {width_km, height_km, wraps}} in place of the radius): points
   are the sheet's frame degrees and every reach is straight km on it. */
(function attachAtlasCampaignFog(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignFog = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignFogModule() {
  'use strict';
  const EARTH_RADIUS_KM = 6371;
  const RAD = Math.PI / 180;
  const wrap = delta => ((delta + 180) % 360 + 360) % 360 - 180;

  /* The flat world's sheet a measure names, or null for a planet's radius. */
  const sheetOf = measure => (measure && typeof measure === 'object' && measure.sheet?.width_km > 0
    && measure.sheet?.height_km > 0 ? measure.sheet : null);

  /* (east, north) km from frame point a to b on a sheet, the nearest way round a torus. */
  function sheetOffsets(sheet, a, b) {
    let east = (b[0] - a[0]) / 360 * sheet.width_km, north = (b[1] - a[1]) / 180 * sheet.height_km;
    if (sheet.wraps) {
      east -= sheet.width_km * Math.round(east / sheet.width_km);
      if (sheet.edge !== 'ring') north -= sheet.height_km * Math.round(north / sheet.height_km);
    }
    return [east, north];
  }

  function distanceKm(a, b, radiusKm = EARTH_RADIUS_KM) {
    const sheet = sheetOf(radiusKm);
    if (sheet) return Math.hypot(...sheetOffsets(sheet, a, b));
    const [lon1, lat1, lon2, lat2] = [a[0], a[1], b[0], b[1]].map(value => value * RAD);
    const h = Math.sin((lat2 - lat1) / 2) ** 2
      + Math.cos(lat1) * Math.cos(lat2) * Math.sin((lon2 - lon1) / 2) ** 2;
    return 2 * radiusKm * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function segmentKm(point, a, b, radiusKm) {
    const sheet = sheetOf(radiusKm);
    if (sheet) {
      const [ax, ay] = sheetOffsets(sheet, point, a), [dx, dy] = sheetOffsets(sheet, a, b);
      const length = dx * dx + dy * dy;
      const t = length === 0 ? 0 : Math.max(0, Math.min(1, -(ax * dx + ay * dy) / length));
      return Math.hypot(ax + t * dx, ay + t * dy);
    }
    const km = Math.PI * radiusKm / 180, scale = Math.cos(point[1] * RAD);
    const local = p => [wrap(p[0] - point[0]) * scale * km, (p[1] - point[1]) * km];
    const [ax, ay] = local(a), bx = ax + wrap(b[0] - a[0]) * scale * km, by = (b[1] - point[1]) * km;
    const dx = bx - ax, dy = by - ay, length = dx * dx + dy * dy;
    const t = length === 0 ? 0 : Math.max(0, Math.min(1, -(ax * dx + ay * dy) / length));
    return Math.hypot(ax + t * dx, ay + t * dy);
  }

  function unwrapped(ring) {
    const xs = [Number(ring[0][0])];
    for (const point of ring.slice(1)) xs.push(xs[xs.length - 1] + wrap(Number(point[0]) - xs[xs.length - 1]));
    return xs;
  }

  function insideArea([x, y], ring) {
    const xs = unwrapped(ring);
    return [x, x + 360, x - 360].some(probe => {
      let hit = false;
      for (let i = 0; i < ring.length; i++) {
        const x1 = xs[i], y1 = ring[i][1], x2 = xs[(i + 1) % ring.length], y2 = ring[(i + 1) % ring.length][1];
        if ((y1 > y) !== (y2 > y) && probe < (x2 - x1) * (y - y1) / (y2 - y1) + x1) hit = !hit;
      }
      return hit;
    });
  }

  function reaches(step, lon, lat, radiusKm = EARTH_RADIUS_KM) {
    const point = [Number(lon), Number(lat)], points = step.points || [];
    if (step.kind === 'area') return points.length >= 3 && insideArea(point, points);
    const reach = Number(step.radius_km);
    if (step.kind === 'circle' || points.length === 1) return distanceKm(point, points[0], radiusKm) <= reach;
    for (let i = 1; i < points.length; i++) if (segmentKm(point, points[i - 1], points[i], radiusKm) <= reach) return true;
    return false;
  }

  /* Whether the players can see this place. */
  function visible(fog, lon, lat, radiusKm = EARTH_RADIUS_KM) {
    if (!fog?.enabled) return true;
    let shown = false;
    for (const step of fog.steps || []) if (reaches(step, lon, lat, radiusKm)) shown = step.op === 'reveal';
    return shown;
  }

  /* Points every half reach along a path; circles there cover the corridor. */
  function pathSamples(points, reachKm, radiusKm = EARTH_RADIUS_KM, limit = 2000) {
    const out = [points[0]];
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1], b = points[i];
      const count = Math.max(1, Math.min(400, Math.ceil(distanceKm(a, b, radiusKm) / Math.max(reachKm / 2, 1e-6))));
      for (let k = 1; k <= count; k++) out.push([a[0] + wrap(b[0] - a[0]) * k / count, a[1] + (b[1] - a[1]) * k / count]);
    }
    return out.slice(0, limit);
  }

  /* A circle on the sphere as a ring of [lon, lat] points. */
  function circleRing([lon, lat], reachKm, radiusKm = EARTH_RADIUS_KM, sides = 28) {
    const sheet = sheetOf(radiusKm);
    if (sheet) {
      // A circle in the sheet's km, as frame degrees.
      return Array.from({length: sides}, (_, i) => {
        const bearing = 2 * Math.PI * i / sides;
        return [lon + Math.sin(bearing) * reachKm / sheet.width_km * 360,
          lat + Math.cos(bearing) * reachKm / sheet.height_km * 180];
      });
    }
    const d = reachKm / radiusKm, lat1 = lat * RAD, lon1 = lon * RAD, ring = [];
    for (let i = 0; i < sides; i++) {
      const bearing = 2 * Math.PI * i / sides;
      const lat2 = Math.asin(Math.sin(lat1) * Math.cos(d) + Math.cos(lat1) * Math.sin(d) * Math.cos(bearing));
      const lon2 = lon1 + Math.atan2(Math.sin(bearing) * Math.sin(d) * Math.cos(lat1), Math.cos(d) - Math.sin(lat1) * Math.sin(lat2));
      ring.push([wrap(lon2 / RAD), lat2 / RAD]);
    }
    return ring;
  }

  /* The rings one step paints, as [lon, lat] rings. */
  function rings(step, radiusKm = EARTH_RADIUS_KM) {
    if (step.kind === 'area') return [step.points];
    const centres = step.kind === 'circle' ? step.points.slice(0, 1) : pathSamples(step.points, Number(step.radius_km), radiusKm);
    return centres.map(centre => circleRing(centre, Number(step.radius_km), radiusKm));
  }

  /* A ring projected onto the 1000 x 500 plate, split where it would jump
     across the whole plate at the date line (drawn once each side). */
  function projectedPolygons(ring, project) {
    // On a whole-world butterfly or icosahedron sheet the ring is clipped to
    // each face it reaches (map-annotations.js ringRuns), so fog and its
    // clearings stop at the lobes' edges instead of spanning the gaps.
    const marks = globalThis.AtlasMapAnnotations;
    if (marks?.ringRuns && project === marks.projectWorld && globalThis.AtlasMapProjection?.activeOutlines?.()
        && globalThis.AtlasMapProjection.isActive?.()) {
      return marks.ringRuns(ring, project).filter(points => points.length >= 3);
    }
    const points = ring.map(([lon, lat]) => project(lon, lat)).filter(Boolean);
    if (points.length < 3) return [];
    const jumps = points.some((point, index) => Math.abs(point.x - points[(index + 1) % points.length].x) > 500);
    if (!jumps) return [points];
    // Pull every point to the side its first point is on, then draw that shape
    // and its twin one plate-width over.
    const anchor = points[0].x;
    const pulled = points.map(point => ({x: point.x + (point.x - anchor > 500 ? -1000 : anchor - point.x > 500 ? 1000 : 0), y: point.y}));
    return [pulled, pulled.map(point => ({x: point.x + (anchor < 500 ? 1000 : -1000), y: point.y}))];
  }

  /* The fog as an SVG mask and the rectangle it cuts, or '' with fog off.
     ``sheet`` is where the map lies on the plate when it does not fill it (a
     region's, as fractions): nothing is revealed beside it. */
  function svg(fog, project, {radiusKm = EARTH_RADIUS_KM, id = 'campaign-fog-mask', className = 'campaign-fog', sheet = null} = {}) {
    if (!fog?.enabled) return '';
    const shapes = (fog.steps || []).map(step => {
      const fill = step.op === 'reveal' ? 'black' : 'white';
      return rings(step, radiusKm).flatMap(ring => projectedPolygons(ring, project))
        .map(points => `<polygon fill="${fill}" points="${points.map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' ')}"></polygon>`)
        .join('');
    }).join('');
    const beside = sheet ? `<path fill="white" fill-rule="evenodd" d="M-4 -4h1008v508h-1008z M${(sheet.left * 1000).toFixed(1)} ${(sheet.top * 500).toFixed(1)}`
      + `h${(sheet.width * 1000).toFixed(1)}v${(sheet.height * 500).toFixed(1)}h${(-sheet.width * 1000).toFixed(1)}z"></path>` : '';
    // A little past the sheet on every side, so rounding never leaves a
    // hairline of the map showing at its edge.
    return `<defs><mask id="${id}" maskUnits="userSpaceOnUse" x="-4" y="-4" width="1008" height="508">`
      + `<rect x="-4" y="-4" width="1008" height="508" fill="white"></rect>${shapes}${beside}</mask></defs>`
      + `<rect class="${className}" x="-4" y="-4" width="1008" height="508" mask="url(#${id})"></rect>`;
  }

  /* What a campaign's fog is measured by: a flat world's sheet when the
     world's summary names one (world/flat_world.py ``planet.sheet_km``,
     ``flat_world.edge``), else ``planet``'s radius as before. */
  function measureFor(summary, planet) {
    const sheet = summary?.planet?.sheet_km;
    if (Array.isArray(sheet) && sheet[0] > 0 && sheet[1] > 0) {
      return {sheet: {width_km: Number(sheet[0]), height_km: Number(sheet[1]),
        wraps: ['wrap', 'ring'].includes(summary?.flat_world?.edge),
        ...(summary?.flat_world?.edge === 'ring' ? {edge: 'ring'} : {})}};
    }
    return planet?.radius_km || EARTH_RADIUS_KM;
  }

  return {visible, reaches, distanceKm, pathSamples, circleRing, rings, svg, measureFor};
}));
