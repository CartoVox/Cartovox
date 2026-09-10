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

  function newEditId() {
    const cryptoApi = typeof globalThis !== 'undefined' ? globalThis.crypto : null;
    if (cryptoApi?.randomUUID) {
      return `edit_${cryptoApi.randomUUID().replace(/-/g, '')}`;
    }
    const entropy = `${Date.now()}:${Math.random()}:${Math.random()}`;
    return `edit_${pendingDigest([entropy])}${pendingDigest([entropy, 'b'])}`;
  }

  function prepareOperation(bucket, value) {
    const operation = { ...(value || {}) };
    if (!/^edit_[a-z0-9_-]{8,80}$/.test(String(operation.id || ''))) {
      operation.id = newEditId();
    }
    operation.schema_version = 2;
    operation.enabled = operation.enabled !== false;
    operation.domain = operation.domain
      || (bucket === 'custom_pois' ? 'story'
        : bucket === 'feature_removals' ? 'world' : 'terrain');
    operation.action = operation.action
      || (bucket === 'custom_pois' ? 'add'
        : bucket === 'feature_removals' ? 'remove' : 'reshape');
    if (!operation.geometry && Number.isFinite(Number(operation.lat))
        && Number.isFinite(Number(operation.lon))) {
      operation.geometry = {
        type: 'Point',
        coordinates: [Number(operation.lon), Number(operation.lat)],
      };
    }
    return operation;
  }

  function appliedEditsChanged(baseline, draft) {
    return stableStringify(baseline || []) !== stableStringify(draft || []);
  }

  function replacementOverrides(template, appliedOperations, pendingEdits) {
    const result = { ...(template || {}) };
    const buckets = ['elevation_nudges', 'feature_removals', 'custom_pois'];
    buckets.forEach(bucket => { result[bucket] = []; });
    (appliedOperations || []).forEach(operation => {
      const bucket = operation?.bucket;
      if (!buckets.includes(bucket)) return;
      const value = { ...operation };
      delete value.bucket;
      result[bucket].push(value);
    });
    buckets.forEach(bucket => {
      (pendingEdits?.[bucket] || []).forEach(operation => {
        result[bucket].push({ ...operation });
      });
    });
    return result;
  }

  const TOOL_PROFILES = Object.freeze({
    view: {
      name: 'Explore map', controls: [],
      description: 'Pan and inspect without adding terrain edits.',
      instruction: 'Choose a build, carve, or refine tool to begin.',
    },
    select: {
      name: 'Select a feature', controls: [],
      description: 'Reads terrain, water, ecology, settlements, routes, realms and magical regions under one map point.',
      instruction: 'Click the map, then choose the exact feature you intend to edit.',
    },
    mountain: {
      name: 'Raise peak', controls: ['radius', 'intensity'],
      description: 'Raises one rounded summit with a soft outer falloff.',
      instruction: 'Hover to place the footprint, then click once to add it as a pending edit.',
      intensityLabel: 'Height',
    },
    ridge: {
      name: 'Raise ridge', controls: ['radius', 'intensity', 'bearing'],
      description: 'Raises an elongated mountain range along the chosen direction.',
      instruction: 'Hover to orient the ridge, then click once. The dotted line is the outer falloff.',
      intensityLabel: 'Height',
    },
    plateau: {
      name: 'Raise plateau', controls: ['radius', 'intensity', 'bearing', 'strength'],
      description: 'Lifts a broad highland and blends it into the saved terrain.',
      instruction: 'Set its direction and blend, hover to inspect the footprint, then click once.',
      intensityLabel: 'Height',
    },
    valley: {
      name: 'Carve strait', controls: ['radius', 'intensity'],
      description: 'Lowers a broad corridor; crossing sea level can open a strait.',
      instruction: 'Hover over the intended crossing, then click once to add the cut.',
      intensityLabel: 'Depth',
    },
    river: {
      name: 'Carve river valley', controls: ['radius', 'intensity', 'bearing'],
      description: 'Carves a long low corridor. Flowing rivers are recalculated after Apply.',
      instruction: 'Point the corridor downhill, hover to check its reach, then click once.',
      intensityLabel: 'Depth',
    },
    basin: {
      name: 'Carve basin', controls: ['radius', 'intensity', 'bearing', 'strength'],
      description: 'Lowers and blends a broad structural depression.',
      instruction: 'Set its shape and blend, hover to inspect the footprint, then click once.',
      intensityLabel: 'Depth',
    },
    land: {
      name: 'Add island',
      controls: ['radius', 'intensity', 'aspect', 'bearing', 'irregularity'],
      description: 'Builds a shaped landmass to the chosen summit, even over deep seabed.',
      instruction: 'Set its elongation, direction, and coast detail; hover to inspect the outline, then click once.',
      intensityLabel: 'Summit',
    },
    ocean: {
      name: 'Deepen water', controls: ['radius', 'intensity'],
      description: 'Lowers seabed or land; crossing sea level creates provisional water.',
      instruction: 'Hover over the target and click once. Check coast crossings in the preview.',
      intensityLabel: 'Depth',
    },
    coast: {
      name: 'Shape coast', controls: ['radius', 'strength'],
      description: 'Pulls nearby elevations toward sea level to soften or reshape a coast.',
      instruction: 'Use a lower blend for a subtle shoreline adjustment, then click once.',
    },
    flatten: {
      name: 'Flatten terrain', controls: ['radius', 'strength'],
      description: 'Blends relief inside the brush toward its local average elevation.',
      instruction: 'Hover over uneven terrain, choose the blend, then click once.',
    },
    smooth: {
      name: 'Smooth terrain', controls: ['radius', 'strength'],
      description: 'Softens abrupt local relief while retaining the larger landform.',
      instruction: 'Hover over rough terrain, choose the blend, then click once.',
    },
    preserve: {
      name: 'Preserve saved terrain', controls: ['radius'],
      description: 'Keeps the saved elevation inside this boundary through sculpting, glaciation and erosion. Rivers, climate and settlements still rebuild across the whole world.',
      instruction: 'Click a boundary to preserve the last saved terrain, including against earlier pending brushes. Apply starts a full rebuild. Disable or remove it in Applied edits to release the area.',
    },
    protect: {
      name: 'Protect sculpt area', controls: ['radius'],
      description: 'Blocks later sculpt brushes inside this boundary. Earlier edits remain. Erosion, climate, rivers and settlements still regenerate.',
      instruction: 'Choose a radius and click the map before adding more brushes. Undo removes a pending protection; disable or remove it in Applied edits after saving.',
    },
    roughen: {
      name: 'Add terrain detail', controls: ['radius', 'intensity', 'strength'],
      description: 'Adds deterministic small-scale relief without moving the whole landform.',
      instruction: 'Set the detail amplitude and blend, hover to inspect its reach, then click once.',
      intensityLabel: 'Detail',
    },
    pin: {
      name: 'Add story pin', controls: [],
      description: 'Authors a named landmark without changing elevation.',
      instruction: 'Click the map, then name and describe the landmark. It is saved on Apply.',
    },
    settlement: {
      name: 'Place settlement', controls: ['settlement'],
      description: 'Adds a deliberate settlement before roads, realms, names, lore and maps are rebuilt.',
      instruction: 'Choose its rank, then click a land site with at least 20% settlement suitability.',
    },
  });

  function toolProfile(tool) {
    return TOOL_PROFILES[tool] || TOOL_PROFILES.view;
  }

  function operationForTool(tool, radiusKm, intensityM, bearingDeg, strengthValue,
                            aspectValue, irregularityValue) {
    const radius = Number(radiusKm);
    const intensity = Number(intensityM);
    const bearing = Number(bearingDeg);
    const suppliedStrength = Number(strengthValue);
    const suppliedAspect = Number(aspectValue);
    const suppliedIrregularity = Number(irregularityValue);
    const strength = fallback => Number.isFinite(suppliedStrength)
      ? Math.max(0.05, Math.min(1, suppliedStrength)) : fallback;
    const common = { radius_km: radius };
    switch (tool) {
      case 'preserve':
        return { ...common, mode: 'protect', protection_scope: 'terrain', label: 'preserved terrain' };
      case 'protect':
        return { ...common, mode: 'protect', label: 'protected sculpt area' };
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
        return { ...common, mode: 'island', delta_m: intensity,
          aspect: Number.isFinite(suppliedAspect)
            ? Math.max(1, Math.min(4, suppliedAspect)) : 1,
          bearing_deg: bearing,
          irregularity: Number.isFinite(suppliedIrregularity)
            ? Math.max(0, Math.min(1, suppliedIrregularity)) : 0,
          label: 'island' };
      case 'ocean':
        return { ...common, mode: 'delta', delta_m: -intensity,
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
    if (mode === 'footprint_target') return operation?.action === 'remove'
      ? 'lower' : 'flatten';
    if (mode === 'footprint_delta') return Number(operation?.delta_m || 0) >= 0
      ? 'raise' : 'lower';
    if (mode === 'footprint_smooth') return 'smooth';
    if (mode === 'protect') return 'protect';
    if (mode === 'plateau') return 'raise';
    if (mode === 'basin') return 'lower';
    if (mode === 'delta') return Number(operation?.delta_m || 0) >= 0
      ? 'raise' : 'lower';
    return ['coast', 'flatten', 'smooth', 'roughen'].includes(mode)
      ? mode : 'raise';
  }

  function operationGlyph(operation) {
    return ({ raise: '+', lower: '−', coast: 'C', flatten: 'F',
      smooth: 'S', roughen: 'R', protect: 'P' })[operationKind(operation)];
  }

  function derivedDetailSeed(operation) {
    if (Number.isFinite(Number(operation?.detail_seed))) {
      return Math.trunc(Number(operation.detail_seed)) & 0x7fffffff;
    }
    const lat = Math.round((Number(operation?.lat || 0) + 90) * 1000);
    const lon = Math.round((Number(operation?.lon || 0) + 180) * 1000);
    return Math.trunc((lat * 1000003 + lon * 97) % 2147483648);
  }

  function irregularBoundaryFactor(angle, amount, detailSeed) {
    const phase1 = (detailSeed % 360) * Math.PI / 180;
    const phase2 = (Math.floor(detailSeed / 7) % 360) * Math.PI / 180;
    const phase3 = (Math.floor(detailSeed / 31) % 360) * Math.PI / 180;
    const warp = 0.56 * Math.sin(3 * angle + phase1)
      + 0.29 * Math.sin(5 * angle + phase2)
      + 0.15 * Math.sin(8 * angle + phase3);
    return Math.max(0.66, Math.min(1.34,
      1 + Math.max(0, Math.min(1, Number(amount) || 0)) * 0.34 * warp));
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
    const irregularity = Math.max(0, Math.min(
      1, Number(operation?.irregularity || 0)));
    const detailSeed = derivedDetailSeed(operation);
    const factor = Number(multiplier || 1);
    const points = [];
    for (let index = 0; index <= 96; index += 1) {
      const angle = index / 96 * Math.PI * 2;
      const boundary = irregularBoundaryFactor(
        angle, irregularity, detailSeed);
      const along = radius * aspect * factor * boundary * Math.cos(angle);
      const across = radius * factor * boundary * Math.sin(angle);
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
    newEditId,
    prepareOperation,
    appliedEditsChanged,
    replacementOverrides,
    toolProfile,
    operationForTool,
    operationKind,
    operationGlyph,
    derivedDetailSeed,
    irregularBoundaryFactor,
    ellipsePoints,
    footprintSegments,
    axisSegments,
  };
}));
