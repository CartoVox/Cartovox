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

  function previewKey(worldId, revision, operations, projection = 'equirectangular') {
    return `${worldId || ''}:${revision || 'legacy'}:${projection}:${pendingDigest(operations)}`;
  }

  function responseMatches(response, worldId, revision, operations,
                           projection = 'equirectangular') {
    return Boolean(response
      && response.world_id === worldId
      && String(response.active_revision || 'legacy') === String(revision || 'legacy')
      && (response.projection || 'equirectangular') === projection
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
        : bucket === 'region_briefs' ? 'story'
        : bucket === 'feature_removals' ? 'world' : 'terrain');
    operation.action = operation.action
      || (bucket === 'custom_pois' ? 'add'
        : bucket === 'region_briefs' ? 'describe'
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
    const buckets = [
      'elevation_nudges', 'feature_removals', 'custom_pois', 'region_briefs',
    ];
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
      instruction: 'Click to place the summit, or hold and drag out its footprint and then move to set its height.',
      intensityLabel: 'Height',
    },
    ridge: {
      name: 'Draw a range',
      controls: ['radius', 'intensity', 'bearing', 'roughness'],
      path: true,
      description: 'Draws a range through the peaks you click: summits on your points, saddles between them, one edit for the whole crest.',
      instruction: 'Click each peak along the range. Hold a peak and drag up or down to give it its own height. Finish on the last peak (or press Enter), then move to set the height and click.',
      intensityLabel: 'Height',
    },
    plateau: {
      name: 'Raise plateau', controls: ['radius', 'intensity', 'bearing', 'strength'],
      description: 'Lifts a broad highland and blends it into the saved terrain.',
      instruction: 'Set the blend, then click to place — or hold and drag to lay out the highland and its direction on the map.',
      intensityLabel: 'Height',
    },
    valley: {
      name: 'Carve strait', controls: ['radius', 'intensity'],
      description: 'Lowers a broad corridor; crossing sea level can open a strait.',
      instruction: 'Click the intended crossing, or hold and drag to size the cut before setting its depth.',
      intensityLabel: 'Depth',
    },
    river: {
      name: 'Carve a valley course',
      controls: ['radius', 'intensity', 'bearing', 'roughness'],
      path: true,
      description: 'Carves a valley along the course you click, corner by corner. Flowing rivers are recalculated after Apply.',
      instruction: 'Click the course downhill, bend by bend. Hold a point and drag to deepen it. Finish on the last point (or press Enter), then move to set the depth and click.',
      intensityLabel: 'Depth',
    },
    basin: {
      name: 'Carve basin', controls: ['radius', 'intensity', 'bearing', 'strength'],
      description: 'Lowers and blends a broad structural depression.',
      instruction: 'Set the blend, then click to place — or hold and drag to lay out the depression and its direction.',
      intensityLabel: 'Depth',
    },
    land: {
      name: 'Add island',
      controls: ['radius', 'intensity', 'aspect', 'bearing', 'irregularity'],
      description: 'Builds a shaped landmass to the chosen summit, even over deep seabed.',
      instruction: 'Set the coast detail, then click to place — or hold and drag to lay out the island along the direction you drag.',
      intensityLabel: 'Summit',
    },
    ocean: {
      name: 'Deepen water', controls: ['radius', 'intensity'],
      description: 'Lowers seabed or land; crossing sea level creates provisional water.',
      instruction: 'Click the target, or hold and drag to size it before setting the depth. Check coast crossings in the preview.',
      intensityLabel: 'Depth',
    },
    coast: {
      name: 'Shape coast', controls: ['radius', 'strength'],
      description: 'Pulls nearby elevations toward sea level to soften or reshape a coast.',
      instruction: 'Use a lower blend for a subtle shoreline adjustment. Click to place, or hold and drag to size it on the coast.',
    },
    flatten: {
      name: 'Flatten terrain', controls: ['radius', 'strength'],
      description: 'Blends relief inside the brush toward its local average elevation.',
      instruction: 'Choose the blend, then click uneven terrain — or hold and drag to size the area first.',
    },
    smooth: {
      name: 'Smooth terrain', controls: ['radius', 'strength'],
      description: 'Softens abrupt local relief while retaining the larger landform.',
      instruction: 'Choose the blend, then click rough terrain — or hold and drag to size the area first.',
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
      instruction: 'Set the amplitude and blend, then click — or hold and drag to size its reach on the map.',
      intensityLabel: 'Detail',
    },
    pin: {
      name: 'Add story pin', controls: [],
      description: 'Authors a named landmark without changing elevation.',
      instruction: 'Click the map, then name and describe the landmark. It is saved on Apply.',
    },
    region: {
      name: 'Describe a region', controls: ['radius', 'region'],
      description: 'Draws a circle or a square and asks what belongs there. '
        + 'Words CartoVox knows place a region on the map and can move the '
        + 'ground under it; the rest is kept as your own words.',
      instruction: 'Set the size, choose circle or square, then click where it '
        + 'goes and say what is there — "this island is volcanic", "there '
        + 'needs to be a cave system here".',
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

  /* What the pointer does for this tool, in the order it does it. A brush is
     driven on the map -- press, drag out the footprint, move for the height --
     and the sliders are the same numbers seen from the panel. */
  function toolGesture(tool) {
    const profile = toolProfile(tool);
    const controls = profile.controls || [];
    return {
      size: controls.includes('radius'),
      height: controls.includes('intensity'),
      direction: controls.includes('bearing') && !profile.path,
      path: Boolean(profile.path),
    };
  }

  function gestureHint(tool) {
    const gesture = toolGesture(tool);
    if (!gesture.size && !gesture.height && !gesture.path) return '';
    if (gesture.path) {
      return 'Click each point · hold a point to set its height · Enter finishes · Esc cancels';
    }
    const shape = gesture.direction ? 'size and direction' : 'size';
    return `Click to place · hold and drag for ${shape}`
      + `${gesture.height ? ' · then move for height and click' : ''} · Esc cancels`;
  }

  /* A drag on the map states the footprint it wants. Two tools derive a
     narrower or shallower record from the shared brush, so the slider has to
     be set to whatever produces the footprint that was actually dragged. */
  const TOOL_FOOTPRINT_SCALE = Object.freeze({ river: 0.55 });
  const TOOL_CHANGE_SCALE = Object.freeze({ river: 0.45, roughen: 0.32 });

  function brushRadiusForFootprint(tool, footprintKm) {
    const value = Number(footprintKm);
    if (!Number.isFinite(value)) return null;
    return value / (TOOL_FOOTPRINT_SCALE[tool] || 1);
  }

  function brushIntensityForChange(tool, changeM) {
    const value = Number(changeM);
    if (!Number.isFinite(value)) return null;
    return Math.abs(value) / (TOOL_CHANGE_SCALE[tool] || 1);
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
    if (mode === 'delta' || mode === 'range') {
      return Number(operation?.delta_m || 0) >= 0 ? 'raise' : 'lower';
    }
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

  /* ----- drawn ranges -------------------------------------------------
     A range is a crest the author clicked, not a centre and a bearing. The
     outline below mirrors `world/range_brush.py` exactly: the same seed, the
     same breathing half-width, so the dotted belt on the map is the belt the
     terrain engine will raise. */

  const RANGE_MIN_NODES = 2;
  const RANGE_MAX_NODES = 24;
  const RANGE_REACH = 2;
  const WIDTH_VARIATION = 0.22;

  /* A peak with no height of its own follows the range. `Number(null)` is 0,
     which would silently turn every such peak into a sea-level one. */
  function nodeHeight(value) {
    if (value === null || value === undefined || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function rangeNodes(operation) {
    const raw = operation?.path;
    if (!Array.isArray(raw)) return [];
    const nodes = [];
    for (const item of raw) {
      const lat = Number(item?.lat);
      const lon = Number(item?.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return [];
      nodes.push({ lat, lon, height_m: nodeHeight(item?.height_m) });
    }
    return nodes.length > RANGE_MAX_NODES ? nodes.slice(0, RANGE_MAX_NODES) : nodes;
  }

  function isRange(operation) {
    return String(operation?.mode || '') === 'range'
      && rangeNodes(operation).length >= RANGE_MIN_NODES;
  }

  function rangeSeed(nodes, supplied) {
    if (Number.isFinite(Number(supplied))) {
      return Math.trunc(Number(supplied)) & 0x7fffffff;
    }
    const lat = Math.round((Number(nodes[0]?.lat || 0) + 90) * 1000);
    const lon = Math.round((Number(nodes[0]?.lon || 0) + 180) * 1000);
    return Math.trunc(
      (lat * 1000003 + lon * 97 + nodes.length * 131) % 2147483648);
  }

  function seedPhases(seed) {
    return [
      (seed % 360) * Math.PI / 180,
      (Math.floor(seed / 7) % 360) * Math.PI / 180,
      (Math.floor(seed / 31) % 360) * Math.PI / 180,
    ];
  }

  function crestHeightFactor(arcKm, radiusKm, roughness, seed) {
    const [first, second, third] = seedPhases(seed);
    const turn = 2 * Math.PI * arcKm;
    const wave = 0.55 * Math.sin(turn / (2.6 * radiusKm) + first)
      + 0.30 * Math.sin(turn / (1.3 * radiusKm) + second)
      + 0.15 * Math.sin(turn / (0.65 * radiusKm) + third);
    return Math.max(0.42, Math.min(1.45, 1 + roughness * 0.42 * wave));
  }

  function crestWidthFactor(arcKm, radiusKm, roughness, seed) {
    const [first, second] = seedPhases(Math.floor(seed / 3) + 17);
    const turn = 2 * Math.PI * arcKm;
    const wave = 0.62 * Math.sin(turn / (3.4 * radiusKm) + first)
      + 0.38 * Math.sin(turn / (1.7 * radiusKm) + second);
    return Math.max(0.7, Math.min(1.3,
      1 + roughness * WIDTH_VARIATION * wave));
  }

  function rangeLengthKm(operation, planetRadiusKm) {
    const nodes = rangeNodes(operation);
    if (nodes.length < 2 || !geometry) return 0;
    return Number(geometry.pathDistanceKm(nodes, planetRadiusKm) || 0);
  }

  /** The crest itself, as great-circle display segments. */
  function crestSegments(operation) {
    const nodes = rangeNodes(operation);
    if (nodes.length < 2 || !geometry) return [];
    return geometry.greatCircleSegments(nodes, 1.5);
  }

  /** Points along the crest with the local forward bearing at each one. */
  function crestSamples(operation, planetRadiusKm) {
    const nodes = rangeNodes(operation);
    const planet = Number(planetRadiusKm);
    if (nodes.length < 2 || !(planet > 0) || !geometry) return [];
    const samples = [];
    let travelled = 0;
    for (let index = 1; index < nodes.length; index += 1) {
      const from = nodes[index - 1];
      const to = nodes[index];
      const legKm = Number(geometry.greatCircleDistanceKm(from, to, planet) || 0);
      if (!(legKm > 0)) continue;
      const leg = geometry.sampleGreatCircle(from, to, 2);
      for (let step = 0; step < leg.length; step += 1) {
        if (index > 1 && step === 0) continue;
        const forward = step + 1 < leg.length
          ? geometry.initialBearingDegrees(leg[step], leg[step + 1])
          : geometry.initialBearingDegrees(leg[step - 1], leg[step]);
        samples.push({
          point: leg[step],
          bearing: Number(forward) || 0,
          arcKm: travelled + legKm * step / (leg.length - 1 || 1),
        });
      }
      travelled += legKm;
    }
    return samples;
  }

  /** The belt a drawn range occupies, as one closed outline. */
  function rangeSegments(operation, planetRadiusKm, multiplier) {
    const samples = crestSamples(operation, planetRadiusKm);
    const radius = Number(operation?.radius_km);
    const planet = Number(planetRadiusKm);
    if (!samples.length || !(radius > 0) || !(planet > 0)) return [];
    const roughness = Math.max(0, Math.min(1,
      Number(operation?.roughness ?? 0.45) || 0));
    const seed = rangeSeed(rangeNodes(operation), operation?.detail_seed);
    const factor = Number(multiplier || 1);
    const offsetDegrees = sample => radius
      * crestWidthFactor(sample.arcKm, radius, roughness, seed)
      * factor / planet * 180 / Math.PI;
    const left = samples.map(sample => geometry.destinationPoint(
      sample.point, sample.bearing - 90, offsetDegrees(sample)));
    const right = samples.map(sample => geometry.destinationPoint(
      sample.point, sample.bearing + 90, offsetDegrees(sample)));
    const cap = (sample, from) => {
      const degrees = offsetDegrees(sample);
      const points = [];
      for (let step = 1; step < 8; step += 1) {
        points.push(geometry.destinationPoint(
          sample.point, from + 180 * step / 8, degrees));
      }
      return points;
    };
    const last = samples[samples.length - 1];
    const first = samples[0];
    const ring = [
      ...left,
      ...cap(last, last.bearing - 90),
      ...right.reverse(),
      ...cap(first, first.bearing + 90),
      left[0],
    ].filter(Boolean);
    return geometry.splitAtAntimeridian(ring).filter(segment => segment.length > 1);
  }

  /** One record for the whole crest, built from a template and the clicks. */
  function rangeOperationFromPath(template, nodes, options) {
    const path = (nodes || []).map(node => {
      const record = { lat: Number(node.lat), lon: Number(node.lon) };
      const height = nodeHeight(node.height_m);
      if (height !== null) record.height_m = height;
      return record;
    });
    if (path.length < RANGE_MIN_NODES) return null;
    const source = template || {};
    const operation = {
      mode: 'range',
      lat: path[0].lat,
      lon: path[0].lon,
      radius_km: Number(source.radius_km),
      delta_m: Number(source.delta_m),
      roughness: Math.max(0, Math.min(1,
        Number(options?.roughness ?? source.roughness ?? 0.45) || 0)),
      path,
      label: Number(source.delta_m) >= 0 ? 'mountain range' : 'valley course',
    };
    if (Number.isFinite(Number(source.detail_seed))) {
      operation.detail_seed = Number(source.detail_seed);
    }
    return operation;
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
    toolGesture,
    gestureHint,
    brushRadiusForFootprint,
    brushIntensityForChange,
    operationForTool,
    operationKind,
    operationGlyph,
    derivedDetailSeed,
    irregularBoundaryFactor,
    ellipsePoints,
    footprintSegments,
    axisSegments,
    RANGE_MIN_NODES,
    RANGE_MAX_NODES,
    isRange,
    nodeHeight,
    rangeNodes,
    rangeSeed,
    crestHeightFactor,
    crestWidthFactor,
    crestSegments,
    crestSamples,
    rangeSegments,
    rangeLengthKm,
    rangeOperationFromPath,
  };
}));
