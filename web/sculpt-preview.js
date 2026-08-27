/* Pure geometry and request identity for pending sculpt previews. */
(function (root, factory) {
  'use strict';
  let geometry = root && root.AtlasMapGeometry;
  if (typeof module !== 'undefined' && module.exports) {
    geometry = require('./map-geometry.js');
  }
  const api = factory(geometry);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptPreview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (geometry) {
  'use strict';

  function stableStringify(value) {
    if (Array.isArray(value)) {
      return `[${value.map(stableStringify).join(',')}]`;
    }
    if (value && typeof value === 'object') {
      return `{${Object.keys(value).sort().map(key =>
        `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`;
    }
    return JSON.stringify(value);
  }

  function pendingDigest(operations) {
    const bytes = new TextEncoder().encode(stableStringify(operations || []));
    let digest = 2166136261;
    bytes.forEach(byte => {
      digest ^= byte;
      digest = Math.imul(digest, 16777619) >>> 0;
    });
    return digest.toString(16).padStart(8, '0');
  }

  function previewKey(worldId, revision, operations) {
    return `${worldId || ''}:${revision || 'legacy'}:${pendingDigest(operations)}`;
  }

  function responseMatches(response, worldId, revision, operations) {
    return Boolean(response
      && response.world_id === worldId
      && String(response.active_revision || 'legacy') === String(revision || 'legacy')
      && response.pending_digest === pendingDigest(operations));
  }

  function operationForTool(tool, radiusKm, intensityM, bearingDeg, strengthValue) {
    const radius = Number(radiusKm);
    const intensity = Number(intensityM);
    const bearing = Number(bearingDeg);
    const suppliedStrength = Number(strengthValue);
    const strength = fallback => Number.isFinite(suppliedStrength)
      ? Math.max(0.05, Math.min(1, suppliedStrength)) : fallback;
    const common = { radius_km: radius };
    switch (tool) {
      case 'mountain':
        return { ...common, mode: 'delta', delta_m: intensity, label: 'peak' };
      case 'ridge':
        return { ...common, delta_m: intensity, aspect: 3.5,
          bearing_deg: bearing, mode: 'delta', label: 'ridge' };
      case 'plateau':
        return { ...common, delta_m: intensity, aspect: 1.8,
          bearing_deg: bearing, mode: 'plateau',
          label: 'plateau', strength: strength(0.82) };
      case 'valley':
        return { ...common, mode: 'delta', delta_m: -intensity,
          label: 'depression' };
      case 'river':
        return { radius_km: Math.max(50, Math.round(radius * 0.55)),
          delta_m: -Math.max(300, Math.round(intensity * 0.45)), aspect: 5,
          bearing_deg: bearing, mode: 'delta', label: 'river valley' };
      case 'basin':
        return { ...common, delta_m: -intensity, aspect: 2.4,
          bearing_deg: bearing, mode: 'basin',
          label: 'structural basin', strength: strength(0.84) };
      case 'land':
        return { ...common, mode: 'delta', delta_m: 1200, label: 'island' };
      case 'ocean':
        return { ...common, mode: 'delta', delta_m: -2500,
          label: 'deep water' };
      case 'coast':
        return { ...common, mode: 'coast', target_m: 0, strength: strength(0.82),
          label: 'coast shaping' };
      case 'flatten':
        return { ...common, mode: 'flatten', strength: strength(0.78),
          label: 'flattening' };
      case 'smooth':
        return { ...common, mode: 'smooth', strength: strength(0.7),
          label: 'smoothing' };
      case 'roughen':
        return { ...common, delta_m: Math.max(120, Math.round(intensity * 0.32)),
          mode: 'roughen', strength: strength(0.72), label: 'terrain detail' };
      default:
        return null;
    }
  }

  function operationKind(operation) {
    const mode = String(operation?.mode || 'delta');
    if (mode === 'plateau') return 'raise';
    if (mode === 'basin') return 'lower';
    if (mode === 'delta') return Number(operation?.delta_m || 0) >= 0
      ? 'raise' : 'lower';
    return ['coast', 'flatten', 'smooth', 'roughen'].includes(mode)
      ? mode : 'raise';
  }

  function operationGlyph(operation) {
    return ({ raise: '+', lower: '−', coast: 'C', flatten: 'F',
      smooth: 'S', roughen: 'R' })[operationKind(operation)];
  }

  function ellipsePoints(operation, planetRadiusKm, multiplier) {
    const radius = Number(operation?.radius_km);
    const planet = Number(planetRadiusKm);
    const lat = Number(operation?.lat);
    const lon = Number(operation?.lon);
    if (!(radius > 0) || !(planet > 0)
        || ![lat, lon].every(Number.isFinite) || !geometry) return [];
    const aspect = Math.max(1, Math.min(8, Number(operation?.aspect || 1)));
    const bearing = Number(operation?.bearing_deg || 0) * Math.PI / 180;
    const factor = Number(multiplier || 1);
    const points = [];
    for (let index = 0; index <= 96; index += 1) {
      const angle = index / 96 * Math.PI * 2;
      const along = radius * aspect * factor * Math.cos(angle);
      const across = radius * factor * Math.sin(angle);
      const north = along * Math.cos(bearing) - across * Math.sin(bearing);
      const east = along * Math.sin(bearing) + across * Math.cos(bearing);
      const distance = Math.hypot(north, east);
      const direction = Math.atan2(east, north) * 180 / Math.PI;
      points.push(geometry.destinationPoint(
        { lat, lon }, direction, distance / planet * 180 / Math.PI));
    }
    return points;
  }

  function footprintSegments(operation, planetRadiusKm, multiplier) {
    return geometry.splitAtAntimeridian(
      ellipsePoints(operation, planetRadiusKm, multiplier))
      .filter(segment => segment.length > 1);
  }

  function axisSegments(operation, planetRadiusKm) {
    const radius = Number(operation?.radius_km);
    const aspect = Math.max(1, Math.min(8, Number(operation?.aspect || 1)));
    const planet = Number(planetRadiusKm);
    if (!(radius > 0) || !(planet > 0) || !geometry) return [];
    const degrees = radius * aspect / planet * 180 / Math.PI;
    const bearing = Number(operation?.bearing_deg || 0);
    const centre = { lat: Number(operation.lat), lon: Number(operation.lon) };
    const points = [
      geometry.destinationPoint(centre, bearing + 180, degrees),
      centre,
      geometry.destinationPoint(centre, bearing, degrees),
    ];
    return geometry.splitAtAntimeridian(points).filter(segment => segment.length > 1);
  }

  return {
    stableStringify,
    pendingDigest,
    previewKey,
    responseMatches,
    operationForTool,
    operationKind,
    operationGlyph,
    ellipsePoints,
    footprintSegments,
    axisSegments,
  };
}));
