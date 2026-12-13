/* Pure 3D gimbal, spin, eclipse, ray-picking and calendar maths for
   CartoVox ring systems (K10b).

   Zero DOM dependencies: runs identically in the browser (System view,
   Ring System view) and under Node unit tests.

   Coordinate convention (WebGL Y-up, right-handed):
     Maps world/ring_system.py Z-up (X, Y, Z) -> WebGL (X, Z, -Y), so a
     ring with tilt = 0, node = 0 lies horizontally in XZ with spin axis
     n = (0, 1, 0), ascending node u = (1, 0, 0) and v = (0, 0, -1).
     Local cylinder vertices follow web/title-ring.js:
       angle = (1 - fx) * 2*pi
       localPos = (R * sin(angle), (0.5 - fy) * W, R * cos(angle))
       localInwardNormal = (-sin(angle), 0, -cos(angle))

   Gimbal precession ladder (inspired by Helios Concentric Ringworld Viewer):
     Rings are ordered innermost (0) to outermost (N - 1) by radius_km.
     Each inner ring i has parent p = i + 1; its plane meets its parent's
     along the nodal line a_{p,i} = normalize(n_p x n_i). At day t of a
     realignment period T = syzygy_days, ring i precesses around a_{p,i} by
     2*pi * precession_k * (t / T) inside its parent's gimbal frame, so:
       - at every instant t, the world hinge line lies in both planes;
       - at t = 0 and t = T, every ring's gimbal plane and normal are equal;
       - each ring independently spins about its own axis n_i(t) at
         dir * 2*pi / spin.hours radians per hour. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxRingSystemMath = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const TAU = Math.PI * 2;
  const DEG = Math.PI / 180;
  const DEFAULT_SYZYGY_DAYS = 360;
  const ECLIPSE_UMBRA_DEPTH = 0.78;
  const COPLANAR_PEAK_DEPTH = 0.28;
  const PENUMBRA_MIN_DEG = 1.5;
  const MAX_ECLIPSE_DEPTH = 0.90;
  const MIN_VISUAL_UNIT_WIDTH = 0.018;

  /* Star tint colours by world/ring_system.py STAR_TYPES. */
  const STAR_COLOURS = Object.freeze({
    g: Object.freeze([1.0, 0.95, 0.82]),
    k: Object.freeze([1.0, 0.79, 0.50]),
    m: Object.freeze([1.0, 0.56, 0.36]),
    fusion: Object.freeze([0.78, 0.90, 1.0]),
    diffuse: Object.freeze([0.92, 0.95, 1.0]),
  });

  function clamp(value, lo, hi) {
    return Math.max(lo, Math.min(hi, value));
  }

  function smoothstep(edge0, edge1, x) {
    const diff = edge1 - edge0;
    if (Math.abs(diff) < 1e-12) return x >= edge1 ? 1 : 0;
    const t = clamp((x - edge0) / diff, 0, 1);
    return t * t * (3 - 2 * t);
  }

  /* --- 3-vectors -------------------------------------------------------- */
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function cross(a, b) {
    return [
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0],
    ];
  }
  function add(a, b) { return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]; }
  function sub(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
  function scale(a, k) { return [a[0] * k, a[1] * k, a[2] * k]; }
  function length(a) { return Math.hypot(a[0], a[1], a[2]); }
  function normalize(a) {
    const l = Math.hypot(a[0], a[1], a[2]);
    return l > 1e-12 ? [a[0] / l, a[1] / l, a[2] / l] : [0, 1, 0];
  }

  /* --- Quaternions [x, y, z, w] ----------------------------------------- */
  function quatIdentity() { return [0, 0, 0, 1]; }

  function quatFromAxisAngle(axis, angleRad) {
    const u = normalize(axis);
    const half = angleRad * 0.5;
    const s = Math.sin(half);
    return [u[0] * s, u[1] * s, u[2] * s, Math.cos(half)];
  }

  function quatMul(a, b) {
    const [ax, ay, az, aw] = a;
    const [bx, by, bz, bw] = b;
    return [
      aw * bx + ax * bw + ay * bz - az * by,
      aw * by - ax * bz + ay * bw + az * bx,
      aw * bz + ax * by - ay * bx + az * bw,
      aw * bw - ax * bx - ay * by - az * bz,
    ];
  }

  function quatNorm(q) {
    const l = Math.hypot(q[0], q[1], q[2], q[3]) || 1;
    return [q[0] / l, q[1] / l, q[2] / l, q[3] / l];
  }

  function quatRotateVec(q, v) {
    const [qx, qy, qz, qw] = q;
    const [vx, vy, vz] = v;
    const tx = 2 * (qy * vz - qz * vy);
    const ty = 2 * (qz * vx - qx * vz);
    const tz = 2 * (qx * vy - qy * vx);
    return [
      vx + qw * tx + (qy * tz - qz * ty),
      vy + qw * ty + (qz * tx - qx * tz),
      vz + qw * tz + (qx * ty - qy * tx),
    ];
  }

  /* --- 4x4 matrices (column-major for WebGL2) --------------------------- */
  function mat4Multiply(a, b) {
    const out = new Float32Array(16);
    for (let col = 0; col < 4; col += 1) {
      for (let row = 0; row < 4; row += 1) {
        let sum = 0;
        for (let k = 0; k < 4; k += 1) sum += a[k * 4 + row] * b[col * 4 + k];
        out[col * 4 + row] = sum;
      }
    }
    return out;
  }

  function mat4Perspective(fov, aspect, near, far) {
    const f = 1 / Math.tan(fov * 0.5);
    const range = 1 / (near - far);
    return new Float32Array([
      f / Math.max(aspect, 1e-4), 0, 0, 0,
      0, f, 0, 0,
      0, 0, (near + far) * range, -1,
      0, 0, 2 * near * far * range, 0,
    ]);
  }

  function mat4LookAt(eye, target, up) {
    const f = normalize(sub(target, eye));
    let side = cross(f, up || [0, 1, 0]);
    if (dot(side, side) < 1e-10) {
      side = cross(f, Math.abs(f[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0]);
    }
    const s = normalize(side);
    const u = cross(s, f);
    return new Float32Array([
      s[0], u[0], -f[0], 0,
      s[1], u[1], -f[1], 0,
      s[2], u[2], -f[2], 0,
      -dot(s, eye), -dot(u, eye), dot(f, eye), 1,
    ]);
  }

  function mat4FromAxes(col0, col1, col2) {
    return new Float32Array([
      col0[0], col0[1], col0[2], 0,
      col1[0], col1[1], col1[2], 0,
      col2[0], col2[1], col2[2], 0,
      0, 0, 0, 1,
    ]);
  }

  /* --- Coordinate basis (Z-up world/ring_system.py <-> WebGL Y-up) ------ */
  function zUpToGl(v) { return [v[0], v[2], -v[1]]; }
  function glToZUp(v) { return [v[0], -v[2], v[1]]; }

  /* Orthonormal basis (u, v, n) in WebGL Y-up coordinates matching
     world/ring_system.py plane_basis(tilt_deg, node_deg) at day = 0. */
  function initialPlaneBasis(tiltDeg, nodeDeg) {
    const tilt = (Number(tiltDeg) || 0) * DEG;
    const omega = (Number(nodeDeg) || 0) * DEG;
    const ci = Math.cos(tilt);
    const si = Math.sin(tilt);
    const co = Math.cos(omega);
    const so = Math.sin(omega);
    // Z-up: u = [co, so, 0], v = [-so*ci, co*ci, si], n = [so*si, -co*si, ci]
    // Y-up (X, Z, -Y):
    return {
      u: [co, 0, -so],
      v: [-so * ci, si, -co * ci],
      n: [so * si, ci, co * si],
    };
  }

  /* --- System normalization & gimbal ladder ----------------------------- */
  /* The share of the belt's width beyond a field set in from each edge
     (world/ringworld.py airless): 0 unless the field holds the air and
     stands in from the edge; never more than the 0.4 the setting allows. */
  function exposedShare(airHolder, insetKm, widthKm) {
    const inset = Number(insetKm) || 0;
    if (airHolder !== 'field' || !(inset > 0) || !(Number(widthKm) > 0)) return 0;
    return clamp(inset / Number(widthKm), 0, 0.4);
  }

  function normalizeRingEntry(raw, sourceIndex) {
    const radiusKm = Number(raw?.radius_km) > 0
      ? Number(raw.radius_km)
      : (Number(raw?.mapped_length_km) > 0 ? Number(raw.mapped_length_km) / TAU : 3000);
    const mappedLengthKm = Number(raw?.mapped_length_km) > 0
      ? Number(raw.mapped_length_km)
      : radiusKm * TAU;
    const widthKm = Number(raw?.width_km) > 0
      ? Number(raw.width_km)
      : Math.max(200, radiusKm * 0.25);
    const planeRaw = raw?.plane || {};
    const tiltDeg = Number(planeRaw.tilt_deg ?? raw?.tilt_deg ?? 0) || 0;
    const nodeDeg = Number(planeRaw.node_deg ?? raw?.node_deg ?? 0) || 0;
    const precessionK = Math.round(Number(planeRaw.precession_k ?? raw?.precession_k ?? 0) || 0);
    const spinRaw = raw?.spin || {};
    const spinHours = Number(spinRaw.hours) > 0 ? Number(spinRaw.hours) : 24;
    const direction = String(spinRaw.direction || 'prograde').toLowerCase() === 'retrograde'
      ? 'retrograde' : 'prograde';
    const settings = raw?.settings || {};
    const cycleHours = Number(settings.ring_cycle_hours || spinRaw.cycle_hours || 24) || 24;
    const rimHeightM = Number(settings.ring_rim_height_m ?? 1000);
    const airHolder = String(settings.ring_air_holder || 'walls');
    return {
      id: String(raw?.id || `ring-${sourceIndex + 1}`),
      name: String(raw?.name || raw?.id || `Ring ${sourceIndex + 1}`),
      role: String(raw?.role || ''),
      sourceIndex,
      radius_km: radiusKm,
      width_km: widthKm,
      mapped_length_km: mappedLengthKm,
      rim_height_m: Number.isFinite(rimHeightM) ? Math.max(0, rimHeightM) : 1000,
      air_holder: airHolder,
      exposed: exposedShare(airHolder, settings.ring_field_inset_km, widthKm),
      plane: { tilt_deg: tiltDeg, node_deg: nodeDeg, precession_k: precessionK },
      spin: {
        hours: spinHours,
        direction,
        gravity_ms2: Number(spinRaw.gravity_ms2) || 9.81,
        speed_kms: Number(spinRaw.speed_kms) || 0,
        rpm: Number(spinRaw.rpm) || 0,
        cycle_hours: cycleHours,
      },
      sheet: raw?.sheet || '',
      sheetFallback: raw?.sheetFallback || '',
      baseBasis: initialPlaneBasis(tiltDeg, nodeDeg),
    };
  }

  /* Prepare a ring system for simulation and rendering.
     Rings are ordered innermost -> outermost by physical radius_km, matching
     world/ring_system.py rings_by_radius(). Each inner ring stores its parent
     index and its exact pairwise nodal hinge axis a_{p,i} = normalize(n_p x n_i). */
  function prepareSystem(rawSystem) {
    const rawRings = Array.isArray(rawSystem?.rings) ? rawSystem.rings : [];
    const rings = rawRings.map(normalizeRingEntry);
    rings.sort((a, b) => (a.radius_km - b.radius_km) || a.id.localeCompare(b.id));

    const rawPlanet = rawSystem?.system_mode === 'planet_ring' && rawSystem?.planet ? rawSystem.planet : null;
    const maxRadiusKm = rings.reduce((hi, ring) => Math.max(hi, ring.radius_km), 1);
    const starRaw = rawSystem?.star || {};
    const starType = String(starRaw.star_type || 'g').toLowerCase();
    const lightSource = rawPlanet ? 'orbital' : String(starRaw.light_source || 'central').toLowerCase();
    const clockRaw = rawSystem?.clock || {};
    const syzygyDays = Number(clockRaw.syzygy_days) > 0 ? Number(clockRaw.syzygy_days) : DEFAULT_SYZYGY_DAYS;
    const precessionEnabled = Boolean(clockRaw.precession_enabled);
    const eclipsesEnabled = clockRaw.eclipses_enabled !== false;

    const prepared = rings.map((ring, index) => {
      const unitRadius = ring.radius_km / maxRadiusKm;
      const trueUnitWidth = ring.width_km / maxRadiusKm;
      const unitWidth = Math.max(MIN_VISUAL_UNIT_WIDTH, trueUnitWidth);
      const parentIndex = index < rings.length - 1 ? index + 1 : -1;
      let nodalAxis;
      if (parentIndex >= 0) {
        const parentN = rings[parentIndex].baseBasis.n;
        const c = cross(parentN, ring.baseBasis.n);
        nodalAxis = length(c) > 1e-6 ? normalize(c) : ring.baseBasis.u.slice();
      } else {
        const c = cross([0, 1, 0], ring.baseBasis.n);
        nodalAxis = length(c) > 1e-6 ? normalize(c) : ring.baseBasis.u.slice();
      }
      const wallRatio = clamp((ring.rim_height_m / 1000) / Math.max(ring.radius_km, 1), 0.008, 0.045);
      return {
        ...ring,
        index,
        parentIndex,
        nodalAxis,
        unitRadius,
        trueUnitWidth,
        unitWidth,
        wallInset: unitRadius * (1 - wallRatio),
        hullRadius: unitRadius * 1.012,
      };
    });

    const planet = rawPlanet ? {
      id: 'planet',
      name: String(rawPlanet.name || 'Planet'),
      radius_km: Number(rawPlanet.radius_km) > 0 ? Number(rawPlanet.radius_km) : 6371,
      gravity: Number(rawPlanet.gravity) > 0 ? Number(rawPlanet.gravity) : 9.81,
      day_length_hours: Number(rawPlanet.day_length_hours) > 0 ? Number(rawPlanet.day_length_hours) : 24,
      axial_tilt_deg: Number.isFinite(Number(rawPlanet.axial_tilt_deg)) ? Number(rawPlanet.axial_tilt_deg) : 23.4,
      habitat_mode: String(rawSystem?.habitat_mode || 'inside'),
      unitRadius: clamp((Number(rawPlanet.radius_km) || 6371) / maxRadiusKm, 0.16, 0.84),
    } : null;

    return {
      name: String(rawSystem?.name || ''),
      system_mode: String(rawSystem?.system_mode || (planet ? 'planet_ring' : 'rings')),
      habitat_mode: planet ? planet.habitat_mode : null,
      planet,
      preset: String(rawSystem?.preset || 'custom'),
      primary_ring_id: String(rawSystem?.primary_ring_id || prepared[0]?.id || ''),
      active_ring_id: String(rawSystem?.active_ring_id || rawSystem?.primary_ring_id || prepared[0]?.id || ''),
      maxRadiusKm,
      star: {
        light_source: lightSource,
        star_type: starType,
        stellar_irradiance_wm2: Number(starRaw.stellar_irradiance_wm2) || 825,
        colour: STAR_COLOURS[starType] || STAR_COLOURS.g,
      },
      clock: {
        syzygy_days: syzygyDays,
        precession_enabled: precessionEnabled,
        eclipses_enabled: eclipsesEnabled,
      },
      rings: prepared,
    };
  }

  /* Angular spin rate (radians / hour) from a ring's spin period & direction. */
  function spinRateRadPerHour(ring) {
    const hours = Number(ring?.spin?.hours) > 0 ? Number(ring.spin.hours) : 24;
    const dir = String(ring?.spin?.direction || 'prograde').toLowerCase() === 'retrograde' ? -1 : 1;
    return dir * TAU / hours;
  }

  /* Evaluate every ring's gimbal orientation, nodal hinge line, spin angle and
     model matrix at time `day` (days since syzygy). */
  function evaluateSystem(prepared, day = 0, options = {}) {
    const rings = prepared?.rings || [];
    const n = rings.length;
    const states = new Array(n);
    const syz = prepared?.clock?.syzygy_days > 0 ? prepared.clock.syzygy_days : DEFAULT_SYZYGY_DAYS;
    const precOn = Boolean(prepared?.clock?.precession_enabled);
    const includeSpin = options.includeSpin !== false;
    const tDays = Number(day) || 0;
    const phase = tDays / syz;

    for (let i = n - 1; i >= 0; i -= 1) {
      const ring = rings[i];
      const k = precOn ? ring.plane.precession_k : 0;
      const precessAngle = TAU * k * phase;
      const qLocal = k !== 0 ? quatFromAxisAngle(ring.nodalAxis, precessAngle) : quatIdentity();
      const parentState = ring.parentIndex >= 0 ? states[ring.parentIndex] : null;
      const gimbalQuat = parentState ? quatNorm(quatMul(parentState.gimbalQuat, qLocal)) : qLocal;
      const worldNodalAxis = parentState
        ? normalize(quatRotateVec(parentState.gimbalQuat, ring.nodalAxis))
        : ring.nodalAxis.slice();

      const uGimbal = normalize(quatRotateVec(gimbalQuat, ring.baseBasis.u));
      const vGimbal = normalize(quatRotateVec(gimbalQuat, ring.baseBasis.v));
      const nWorld = normalize(quatRotateVec(gimbalQuat, ring.baseBasis.n));

      const rate = spinRateRadPerHour(ring);
      const spinAngle = includeSpin ? rate * (tDays * 24) : 0;
      const cs = Math.cos(spinAngle);
      const sn = Math.sin(spinAngle);
      const uSpin = normalize(add(scale(uGimbal, cs), scale(vGimbal, sn)));
      const vSpin = normalize(sub(scale(vGimbal, cs), scale(uGimbal, sn)));

      // Cylinder local axes: +X = uSpin, +Y = nWorld (spin axis), +Z = -vSpin = uSpin x nWorld.
      const col0 = uSpin;
      const col1 = nWorld;
      const col2 = scale(vSpin, -1);
      const modelMat4 = mat4FromAxes(col0, col1, col2);
      const gimbalMat4 = mat4FromAxes(uGimbal, nWorld, scale(vGimbal, -1));

      states[i] = {
        index: i,
        id: ring.id,
        ring,
        precessAngle,
        spinAngle,
        spinRateRadPerHour: rate,
        gimbalQuat,
        worldNodalAxis,
        uGimbal,
        vGimbal,
        u: uSpin,
        v: vSpin,
        n: nWorld,
        col0,
        col1,
        col2,
        modelMat4,
        gimbalMat4,
      };
    }
    return states;
  }

  /* Transform a ring-map coordinate (fx in [0,1] east, fy in [0,1] north->south)
     into world position and inward-facing floor normal at the given ring state. */
  function ringSurfacePoint(state, fx = 0, fy = 0.5, { useSpin = true } = {}) {
    const ring = state.ring;
    const angle = (1 - (Number(fx) || 0)) * TAU;
    const s = Math.sin(angle);
    const c = Math.cos(angle);
    const lx = ring.unitRadius * s;
    const ly = (0.5 - (Number(fy) || 0)) * ring.unitWidth;
    const lz = ring.unitRadius * c;
    const col0 = useSpin ? state.col0 : state.uGimbal;
    const col1 = state.n;
    const col2 = useSpin ? state.col2 : scale(state.vGimbal, -1);
    const position = [
      lx * col0[0] + ly * col1[0] + lz * col2[0],
      lx * col0[1] + ly * col1[1] + lz * col2[1],
      lx * col0[2] + ly * col1[2] + lz * col2[2],
    ];
    const inwardNormal = normalize([
      -s * col0[0] - c * col2[0],
      -s * col0[1] - c * col2[1],
      -s * col0[2] - c * col2[2],
    ]);
    return { position, inwardNormal };
  }

  /* Orbiting star direction (WebGL Y-up) matching world/ring_system.py L681-684. */
  function orbitalStarDirection(day, syzygyDays = DEFAULT_SYZYGY_DAYS) {
    const angle = TAU * ((Number(day) || 0) / Math.max(1, Number(syzygyDays) || DEFAULT_SYZYGY_DAYS));
    const c45 = Math.SQRT1_2;
    return [c45 * Math.cos(angle), c45, -c45 * Math.sin(angle)];
  }

  /* Inner sibling-ring eclipse caster descriptors for ring `ringIndex`,
     matching world/ring_system.py eclipse_context / _single_caster_attenuation. */
  function computeEclipseCasters(prepared, states, ringIndex) {
    const star = prepared?.star || {};
    if (!prepared?.clock?.eclipses_enabled || star.light_source === 'distributed') return [];
    const target = states[ringIndex];
    if (!target) return [];
    const targetR = target.ring.radius_km;
    const casters = [];
    for (let j = 0; j < ringIndex; j += 1) {
      const caster = states[j];
      if (!caster || caster.ring.radius_km >= targetR - 1e-3) continue;
      const rJ = caster.ring.unitRadius;
      const hJ = 0.5 * caster.ring.unitWidth;
      const deltaJ = Math.max(0.15 * hJ, rJ * Math.tan(PENUMBRA_MIN_DEG * DEG));
      const alpha = Math.acos(clamp(Math.abs(dot(target.n, caster.n)), 0, 1));
      const thetaJ = Math.atan2(hJ, rJ);
      const coplanarWeight = 1 - smoothstep(0, Math.max(thetaJ, 1 * DEG), alpha);
      casters.push({
        index: j,
        id: caster.id,
        normal: caster.n,
        unitRadius: rJ,
        halfWidth: hJ,
        penumbra: deltaJ,
        coplanarWeight,
      });
    }
    return casters;
  }

  /* CPU mirror of the fragment shader eclipse calculation (for unit tests
     and the 2D Canvas fallback renderer). */
  function eclipseAttenuation(prepared, states, ringIndex, worldPos, yLocal = 0, day = 0) {
    const casters = computeEclipseCasters(prepared, states, ringIndex);
    if (!casters.length) return 0;
    const light = prepared?.star?.light_source || 'central';
    const target = states[ringIndex];
    const hI = 0.5 * target.ring.unitWidth;
    let transmission = 1;

    if (light === 'orbital') {
      const sDir = orbitalStarDirection(day, prepared.clock.syzygy_days);
      for (const caster of casters) {
        const nj = caster.normal;
        const pPar = dot(worldPos, nj);
        const sPar = dot(sDir, nj);
        const r = sub(worldPos, scale(nj, pPar));
        const d = sub(sDir, scale(nj, sPar));
        const a = dot(d, d);
        if (a < 1e-12) continue;
        const b = 2 * dot(r, d);
        const c = dot(r, r) - caster.unitRadius * caster.unitRadius;
        const disc = b * b - 4 * a * c;
        if (disc < 0) continue;
        const root = Math.sqrt(disc);
        const s1 = (-b - root) / (2 * a);
        const s2 = (-b + root) / (2 * a);
        const sHit = s1 > 0 ? s1 : (s2 > 0 ? s2 : -1);
        if (sHit <= 0) continue;
        const zJ = pPar + sHit * sPar;
        const geom = smoothstep(caster.halfWidth + caster.penumbra, caster.halfWidth - caster.penumbra, Math.abs(zJ));
        const atten = clamp(0.55 * ECLIPSE_UMBRA_DEPTH * geom, 0, ECLIPSE_UMBRA_DEPTH);
        transmission *= (1 - atten);
      }
      return clamp(1 - transmission, 0, MAX_ECLIPSE_DEPTH);
    }

    const dist = Math.max(length(worldPos), 1e-12);
    const dHat = scale(worldPos, 1 / dist);
    for (const caster of casters) {
      const dPar = dot(dHat, caster.normal);
      const dPerp = Math.sqrt(Math.max(1 - dPar * dPar, 1e-12));
      const zJ = caster.unitRadius * (dPar / dPerp);
      const geom = smoothstep(caster.halfWidth + caster.penumbra, caster.halfWidth - caster.penumbra, Math.abs(zJ));
      let atten = ECLIPSE_UMBRA_DEPTH * geom;
      if (caster.coplanarWeight > 1e-6) {
        const midSigma = Math.max(0.32 * hI, 1e-4);
        const core = Math.exp(-0.5 * (yLocal / midSigma) * (yLocal / midSigma));
        const copAtten = COPLANAR_PEAK_DEPTH * geom * (0.35 + 0.65 * core);
        atten = (1 - caster.coplanarWeight) * atten + caster.coplanarWeight * copAtten;
      }
      transmission *= (1 - clamp(atten, 0, ECLIPSE_UMBRA_DEPTH));
    }
    return clamp(1 - transmission, 0, MAX_ECLIPSE_DEPTH);
  }

  /* --- Camera ray & exact ray-cylinder picking -------------------------- */
  function cameraRay(eye, target, up, fov, aspect, ndcX, ndcY) {
    const f = normalize(sub(target, eye));
    let side = cross(f, up || [0, 1, 0]);
    if (dot(side, side) < 1e-10) {
      side = cross(f, Math.abs(f[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0]);
    }
    const s = normalize(side);
    const u = cross(s, f);
    const tanHalf = Math.tan(fov * 0.5);
    const dir = normalize(add(
      f,
      add(scale(s, ndcX * aspect * tanHalf), scale(u, ndcY * tanHalf)),
    ));
    return { origin: eye.slice(), direction: dir };
  }

  /* Intersect a world-space ray against all rings in `states`. Returns the
     closest visible ring surface hit with map coordinates (fx, fy) and
     whether the inner floor or outer hull was struck, or null on sky/gaps. */
  function pickRing(rayOrigin, rayDir, prepared, states) {
    let best = null;
    for (let i = 0; i < states.length; i += 1) {
      const state = states[i];
      const ring = state.ring;
      const { col0, col1, col2 } = state;
      // Transform ray into ring's orthonormal local frame (transpose of R).
      const o = [dot(rayOrigin, col0), dot(rayOrigin, col1), dot(rayOrigin, col2)];
      const d = [dot(rayDir, col0), dot(rayDir, col1), dot(rayDir, col2)];
      const R = ring.unitRadius;
      const half = ring.unitWidth * 0.5;
      const a = d[0] * d[0] + d[2] * d[2];
      if (a < 1e-10) continue;
      const b = 2 * (o[0] * d[0] + o[2] * d[2]);
      const c = o[0] * o[0] + o[2] * o[2] - R * R;
      const disc = b * b - 4 * a * c;
      if (disc < 0) continue;
      const root = Math.sqrt(disc);
      const hits = [(-b - root) / (2 * a), (-b + root) / (2 * a)];
      for (let h = 0; h < 2; h += 1) {
        const dist = hits[h];
        if (dist <= 1e-3 || (best && dist >= best.distance)) continue;
        const ly = o[1] + dist * d[1];
        if (Math.abs(ly) > half) continue;
        const lx = o[0] + dist * d[0];
        const lz = o[2] + dist * d[2];
        // Radial outward dot with ray direction > 0 means ray exited cylinder (inner face).
        const radialDot = lx * d[0] + lz * d[2];
        const innerFace = radialDot > 0;
        const angle = Math.atan2(lx, lz);
        const fx = ((1 - angle / TAU) % 1 + 1) % 1;
        const fy = clamp((half - ly) / Math.max(1e-6, ring.unitWidth), 0, 1);
        best = {
          ringIndex: i,
          id: ring.id,
          ring,
          distance: dist,
          fx,
          fy,
          innerFace,
          worldPos: add(rayOrigin, scale(rayDir, dist)),
        };
      }
    }
    return best;
  }

  /* --- World calendar date formatting ----------------------------------- */
  function formatClockTime(dayFraction, dayHours = 24) {
    const hrs = ((Number(dayFraction) || 0) % 1 + 1) % 1 * (Number(dayHours) > 0 ? Number(dayHours) : 24);
    const wholeH = Math.floor(hrs);
    const mins = Math.floor((hrs - wholeH) * 60);
    return `${String(wholeH).padStart(2, '0')}:${String(mins).padStart(2, '0')}`;
  }

  /* Format `day` (0..syzygyDays) in the world's own calendar (culture calendar
     months/era when available, else world calendar months/days), returning
     both the formatted label and whether the clock is near syzygy. */
  function formatSystemDate(day, calendarData = null, syzygyDays = DEFAULT_SYZYGY_DAYS, translate = null) {
    const t = translate || ((key, values = {}) => String(key).replace(
      /\{(\w+)\}/g, (m, k) => (k in values ? String(values[k]) : m)));
    const period = Number(syzygyDays) > 0 ? Number(syzygyDays) : DEFAULT_SYZYGY_DAYS;
    const rawDay = Math.max(0, Number(day) || 0);
    const wrapped = ((rawDay % period) + period) % period;
    const dayIndex = Math.floor(wrapped); // 0-based
    const frac = wrapped - dayIndex;
    const worldCal = calendarData?.world_calendar || calendarData?.calendar || calendarData || null;
    const dayHours = Number(worldCal?.day?.hours) > 0 ? Number(worldCal.day.hours) : 24;
    const yearDays = Number(worldCal?.year?.days) > 0 ? Number(worldCal.year.days) : 365.25;
    const designs = Array.isArray(calendarData?.calendars) ? calendarData.calendars : [];
    const design = calendarData?.design || designs[0] || null;
    const clockStr = formatClockTime(frac, dayHours);
    const atSyzygy = wrapped < 0.5 || (period - wrapped) < 0.5;

    const yearOffset = Math.floor(dayIndex / Math.max(1, Math.floor(yearDays)));
    const dayInYear = dayIndex - yearOffset * Math.max(1, Math.floor(yearDays)); // 0-based

    if (design && Array.isArray(design.months) && design.months.length) {
      const eraStart = Number.isInteger(design.era?.start_year) ? design.era.start_year : 1;
      const yearNum = eraStart + yearOffset;
      const eraShort = String(design.era?.short || '').trim();
      let remaining = dayInYear;
      let monthName = '';
      let dayOfMonth = 1;
      for (const month of design.months) {
        const len = Math.max(1, Math.round(Number(month?.days) || 30));
        if (remaining < len) {
          monthName = String(month?.name || '');
          dayOfMonth = remaining + 1;
          break;
        }
        remaining -= len;
      }
      if (!monthName) {
        monthName = String(design.outside_days_name || t('Intercalary'));
        dayOfMonth = remaining + 1;
      }
      const yearTag = eraShort ? `${yearNum} ${eraShort}` : t('Year {year}', { year: yearNum });
      const text = t('{day} {month}, {year} · {time}', {
        day: dayOfMonth, month: monthName, year: yearTag, time: clockStr,
      });
      return { text, day: dayIndex + 1, clock: clockStr, atSyzygy, calendarName: design.name || '' };
    }

    const synodic = Number(worldCal?.month?.synodic_days);
    if (Number.isFinite(synodic) && synodic >= 1) {
      const monthIdx = Math.floor(dayInYear / synodic) + 1;
      const dayOfMonth = Math.floor(dayInYear - (monthIdx - 1) * synodic) + 1;
      const text = t('Month {month}, Day {day} · {time}', {
        month: monthIdx, day: dayOfMonth, time: clockStr,
      });
      return { text, day: dayIndex + 1, clock: clockStr, atSyzygy, calendarName: '' };
    }

    const text = t('Day {day} of {total} · {time}', {
      day: dayIndex + 1, total: Math.round(period), time: clockStr,
    });
    return { text, day: dayIndex + 1, clock: clockStr, atSyzygy, calendarName: '' };
  }

  const LOD_HANDOVER = 0.58;

  /* Tile URL & UV rectangle for a spot (fx, fy) on `ringId` at zoom progress. */
  function ringTileForSpot(worldId, ringId, fx, fy, progress, tileOffsets = [1, 0]) {
    const p = clamp(Number(progress) || 0, 0, 1);
    if (!worldId || p < LOD_HANDOVER) return null;
    const level = p >= 0.84 ? 2 : (p >= 0.70 ? 1 : 0);
    const cols = 2 ** Math.max(0, level + (tileOffsets?.[0] ?? 1));
    const rows = 2 ** Math.max(0, level + (tileOffsets?.[1] ?? 0));
    const uu = Math.max(0, Math.min(0.999999, Number(fx) || 0));
    const vv = Math.max(0, Math.min(0.999999, Number(fy) || 0));
    const x = Math.floor(uu * cols);
    const y = Math.floor(vv * rows);
    const ringPart = ringId ? `&ring=${encodeURIComponent(ringId)}` : '';
    const url = `/api/worlds/${encodeURIComponent(worldId)}/map-tile?view=flat_relief`
      + `&level=${level}&x=${x}&y=${y}${ringPart}`;
    return {
      url, level, x, y,
      u0: x / cols, v0: y / rows, u1: (x + 1) / cols, v1: (y + 1) / rows,
      bleed: 2,
    };
  }

  function lerp3(a, b, k) {
    return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
  }

  /* Reversible camera path from an orbit camera (`from`: { eye, target, up })
     down over the ring's rim and onto its inner inhabited floor at `(fx, fy)`. */
  function approachCamera(from, ringState, fx = 0.5, fy = 0.5, progress = 0) {
    if (!ringState) return from;
    const p = smoothstep(0, 1, progress);
    const ring = ringState.ring;
    const spot = ringSurfacePoint(ringState, fx, fy, { useSpin: true });
    const spinward = normalize(cross(ringState.n, spot.inwardNormal));
    const rimLift = ring.unitWidth * 0.62 + ring.unitRadius * 0.24;
    const rimEye = add(
      add(spot.position, scale(spot.inwardNormal, ring.unitRadius * 0.42)),
      scale(ringState.n, rimLift),
    );
    const rimTarget = add(spot.position, scale(spinward, ring.unitRadius * 0.14));
    const floorHeight = Math.max(0.025, ring.unitRadius * 0.065);
    const floorEye = add(spot.position, scale(spot.inwardNormal, floorHeight));
    const floorTarget = add(
      add(floorEye, scale(spinward, ring.unitRadius * 0.35)),
      scale(spot.inwardNormal, ring.unitRadius * 0.04),
    );
    const startUp = from.up || [0, 1, 0];
    if (p < 0.55) {
      const k = smoothstep(0, 1, p / 0.55);
      return {
        eye: lerp3(from.eye, rimEye, k),
        target: lerp3(from.target || [0, 0, 0], rimTarget, k),
        up: normalize(lerp3(startUp, spot.inwardNormal, k * 0.35)),
        stage: p < 0.34 ? 'system' : 'rim',
      };
    }
    const k = smoothstep(0, 1, (p - 0.55) / 0.45);
    return {
      eye: lerp3(rimEye, floorEye, k),
      target: lerp3(rimTarget, floorTarget, k),
      up: normalize(lerp3(normalize(lerp3(startUp, spot.inwardNormal, 0.35)), spot.inwardNormal, k)),
      stage: 'floor',
    };
  }

  /* Ray-sphere intersection against a central planet of radius `radius` at the origin. */
  function pickPlanet(rayOrigin, rayDir, radius) {
    if (!(radius > 0)) return null;
    const b = 2 * dot(rayOrigin, rayDir);
    const c = dot(rayOrigin, rayOrigin) - radius * radius;
    const disc = b * b - 4 * c;
    if (disc < 0) return null;
    const t = 0.5 * (-b - Math.sqrt(disc));
    if (t <= 1e-4) return null;
    const point = add(rayOrigin, scale(rayDir, t));
    return { t, point, id: 'planet', ringIndex: -2, isPlanet: true };
  }

  return {
    TAU, DEG, DEFAULT_SYZYGY_DAYS,
    ECLIPSE_UMBRA_DEPTH, COPLANAR_PEAK_DEPTH, PENUMBRA_MIN_DEG, MAX_ECLIPSE_DEPTH,
    MIN_VISUAL_UNIT_WIDTH, STAR_COLOURS, LOD_HANDOVER,
    clamp, smoothstep,
    dot, cross, add, sub, scale, length, normalize,
    quatIdentity, quatFromAxisAngle, quatMul, quatNorm, quatRotateVec,
    mat4Multiply, mat4Perspective, mat4LookAt, mat4FromAxes,
    zUpToGl, glToZUp, initialPlaneBasis,
    exposedShare, prepareSystem, spinRateRadPerHour, evaluateSystem, ringSurfacePoint,
    orbitalStarDirection, computeEclipseCasters, eclipseAttenuation,
    cameraRay, pickRing, pickPlanet, formatClockTime, formatSystemDate,
    ringTileForSpot, approachCamera,
  };
}));
