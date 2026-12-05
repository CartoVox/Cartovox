/* Explore in 3D on a doughnut planet, the parts that need no graphics card
   (web/flythrough.js draws with them): the unrolled sheet wrapped onto the
   torus it was unrolled from, cut into pieces round the hole and round the
   tube, the sun the doughnut turns under, and the far side of the ring
   that hides it from the inner equator.

   The viewer keeps the camera and every map position in the flat scene of
   web/flythrough-core.js: x east (round the hole, along the sheet's long
   side), z south (round the tube), y the height drawn above sea level, the
   map's middle at x = 0, z = 0. The sheet's chart is world/planar_grid.py
   ``TorusGrid``'s: x is true where the ground is the major radius R from
   the spin axis, and z true everywhere, so

     u = 2 pi x / C   round the hole (C = 2 pi R, the sheet's width),
     v = 2 pi z / W   round the tube by arc length (W the way round the
                      tube, its height), 0 the outer equator, the middle
                      row of the map,

   and a flat point is drawn on the doughnut by `bend`. The tube's section
   is the header's (world/torus_shape.py ``TubeShape.series``): the level,
   flattened, egg-shaped curve of a spinning fluid ring, or a circle
   (`tubeOf`). The spin axis runs
   along the scene's z through (0, -(R + r), 0), the tube's poles toward
   -z (north) and +z (south), so the outer equator under the map's middle
   stays at the origin with up along y, as the ring keeps its floor there
   (web/flythrough-ring.js): near the camera the doughnut is the flat
   scene, the ground ahead curves away over the outer side and curves up
   overhead on the inner side, and a full turn of either x or z returns to
   the same place, so the sheet has no edges.

   Loads with the World workspace, beside flythrough-core.js. */
(function attachAtlasFlythroughTorus(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFlythroughTorus = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function flythroughTorusModule() {
  'use strict';
  const TAU = 2 * Math.PI;
  /* The sheet is cut into this many pieces round the hole and round the
     tube, at least and at most, each at most PIECE quads a side where the
     sheet is fine enough. */
  const ARCS = Object.freeze([12, 24]);
  const BANDS = Object.freeze([8, 24]);
  const PIECE = 64;
  /* web/flythrough-core.js SEASON_DECLINATION: the sun's declination as a
     share of the axial tilt. */
  const SEASONS = Object.freeze({ midwinter: -1, spring: 0, midsummer: 1, autumn: 0 });
  /* How far off its own ground a ray toward the sun starts, and how near
     the doughnut it must pass to be blocked, as shares of the tube's
     radius (`sunBlocked`). */
  const RAY_START = 0.05;
  const RAY_HIT = 0.001;
  /* The terms of a section's series the shaders read (web/flythrough.js
     TUBE_AT): world/torus_shape.py ORDER + 1 and SERIES. */
  const TUBE_TERMS = 25;

  /* The tube's section in units of r from its series (world/torus_shape.py
     ``TubeShape.series``): the polar radius s(theta) = sum c[n] cos(n
     theta) about the tube's centre, theta 0 toward the outer equator, and
     the sine series between theta and v, the angle round the tube by arc
     length. A circle (or no series) answers with cos v and sin v. */
  function tubeOf(series) {
    const polar = Array.isArray(series?.polar) && series.polar.length ? series.polar.map(Number) : [1];
    const round = polar.length === 1 && polar[0] === 1;
    const forward = round ? [] : (series.v_of_theta || []).map(Number);
    const inverse = round ? [] : (series.theta_of_v || []).map(Number);
    const sines = (terms, angle) => {
      let sum = angle;
      for (let n = 0; n < terms.length; n++) sum += terms[n] * Math.sin((n + 1) * angle);
      return sum;
    };
    /* s(theta) and ds/dtheta. */
    const radius = theta => {
      let s = 0, ds = 0;
      for (let n = 0; n < polar.length; n++) {
        s += polar[n] * Math.cos(n * theta);
        ds -= n * polar[n] * Math.sin(n * theta);
      }
      return [s, ds];
    };
    const thetaOf = v => (round ? v : sines(inverse, v));
    const vOf = theta => (round ? theta : sines(forward, theta));
    /* At v: the point (outward from the tube's centre, up) and the
       ground's unit normal, both in (outward, up). */
    const at = v => {
      if (round) return { x: Math.cos(v), z: Math.sin(v), nx: Math.cos(v), nz: Math.sin(v) };
      const theta = thetaOf(v);
      const [s, ds] = radius(theta);
      const c = Math.cos(theta), sn = Math.sin(theta);
      const tx = ds * c - s * sn, tz = ds * sn + s * c;
      const length = Math.hypot(tx, tz) || 1;
      return { x: s * c, z: s * sn, nx: tz / length, nz: -tx / length };
    };
    let steep = 0, least = Infinity, outer = 1, top = 1;
    if (!round) {
      top = 0;
      for (let k = 0; k <= 720; k++) {
        const theta = Math.PI * (k / 360 - 1);
        const [s, ds] = radius(theta);
        steep = Math.max(steep, Math.abs(ds));
        least = Math.min(least, s);
        top = Math.max(top, s * Math.sin(theta));
        outer = Math.max(outer, s);
      }
    }
    // The lowest of |grad (|q| - s(theta))| outside the curve, for tracing.
    const lipschitz = round ? 1 : 1 / Math.hypot(1, steep / least);
    const poleV = Number.isFinite(Number(series?.pole_v)) ? Number(series.pole_v) : Math.PI / 2;
    /* The series as the shaders take them, TUBE_TERMS each. */
    const padded = terms => Array.from({ length: TUBE_TERMS }, (_, n) => Number(terms[n]) || 0);
    return Object.freeze({
      round, polar, perimeter: round ? TAU : Number(series.perimeter) || TAU, poleV, lipschitz, outer, top,
      thetaOf, vOf, radius, at,
      uniforms: { polar: padded(round ? [1] : polar), arc: padded(forward), round: round ? 1 : 0, lipschitz },
    });
  }
  const ROUND = tubeOf(null);

  /* The doughnut a ground is wrapped onto, from its header (null on any
     other ground). */
  function torusOf(header) {
    const torus = header?.torus;
    if (!torus || !(torus.major_m > 0) || !(torus.minor_m > 0) || !(torus.major_m > torus.minor_m)) return null;
    return {
      major: torus.major_m,
      minor: torus.minor_m,
      circumference: header.extent_m[0],
      width: header.extent_m[1],
      dayHours: Number(torus.day_hours) > 0 ? Number(torus.day_hours) : 24,
      tilt: Number(header.axial_tilt_deg) || 0,
      tube: torus.tube ? tubeOf(torus.tube) : ROUND,
    };
  }

  /* x east brought into [-C/2, C/2) and z south into [-W/2, W/2): one
     place has one position. */
  function wrapX(torus, x) {
    const c = torus.circumference;
    return ((x + c / 2) % c + c) % c - c / 2;
  }
  function wrapZ(torus, z) {
    const w = torus.width;
    return ((z + w / 2) % w + w) % w - w / 2;
  }

  /* The short way from `a` to `b` round the hole, and round the tube. */
  function deltaX(torus, a, b) { return wrapX(torus, b - a); }
  function deltaZ(torus, a, b) { return wrapZ(torus, b - a); }

  /* The angles round the hole (u) and round the tube (v) of flat (x, z). */
  function anglesOf(torus, x, z) {
    return { u: TAU * x / torus.circumference, v: TAU * z / torus.width };
  }

  /* The tube's section of a doughnut (a circle if it has none). */
  function sectionOf(torus) { return torus.tube || ROUND; }

  /* How much wider the ground is than the sheet draws it, east to west,
     at flat z: (R + r x(v)) / R, (R + r cos v) / R on a round tube. Above
     1 toward the outer equator, below toward the inner. */
  function stretch(torus, z) {
    const v = TAU * z / torus.width;
    const tube = sectionOf(torus);
    return (torus.major + torus.minor * (tube.round ? Math.cos(v) : tube.at(v).x)) / torus.major;
  }

  /* The scene's outer equator under the map's middle sits at the origin:
     the spin axis is the outer equator's reach, R + r x(0), from it. */
  function axisOffset(torus) {
    return torus.major + torus.minor * sectionOf(torus).at(0).x;
  }

  /* A flat point (x east, y drawn height, z south) on the doughnut: on
     the section at v, raised y along the ground's normal. */
  function bend(torus, x, y, z, out = [0, 0, 0], at = 0) {
    const u = TAU * x / torus.circumference, v = TAU * z / torus.width;
    const section = sectionOf(torus);
    let reach, rise;
    if (section.round) {
      const tube = Math.max(torus.minor + y, torus.minor * 0.02);
      reach = torus.major + tube * Math.cos(v);
      rise = tube * Math.sin(v);
    } else {
      const ground = section.at(v);
      const lift = Math.max(y, -0.98 * torus.minor * Math.min(1, section.radius(section.thetaOf(v))[0]));
      reach = torus.major + torus.minor * ground.x + lift * ground.nx;
      rise = torus.minor * ground.z + lift * ground.nz;
    }
    out[at] = reach * Math.sin(u);
    out[at + 1] = reach * Math.cos(u) - axisOffset(torus);
    out[at + 2] = rise;
    return out;
  }

  /* A point of the doughnut's scene back on the flat scene: x round the
     hole, z round the tube (both wrapped), y the height above sea level
     along the ground's normal. Off a round tube the ground's foot is found
     by sliding along the section from the point's polar angle until the
     point stands square over it. */
  function unbend(torus, px, py, pz) {
    const qy = py + axisOffset(torus);
    const reach = Math.hypot(px, qy);
    const u = Math.atan2(px, qy);
    const section = sectionOf(torus);
    let v = section.vOf(Math.atan2(pz, reach - torus.major));
    let y = Math.hypot(reach - torus.major, pz) - torus.minor;
    if (!section.round) {
      // Ground km per radian of v, the section's perimeter over 2 pi.
      const step = section.perimeter * torus.minor / TAU;
      for (let k = 0; k < 6; k++) {
        const ground = section.at(v);
        const dx = reach - torus.major - torus.minor * ground.x, dz = pz - torus.minor * ground.z;
        y = dx * ground.nx + dz * ground.nz;
        // Along the ground toward the tube's top: (-nz, nx).
        const slide = (-dx * ground.nz + dz * ground.nx) / step;
        v += slide;
        if (Math.abs(slide) < 1e-12) break;
      }
    }
    return {
      x: wrapX(torus, u / TAU * torus.circumference),
      y,
      z: wrapZ(torus, v / TAU * torus.width),
    };
  }

  /* The ground's frame at flat (x, z): along (east, round the hole), up
     (away from the tube's centre) and across (south, round the tube), as
     unit scene vectors. along x up = across, as x east x y up = z south. */
  function frameAt(torus, x, z) {
    const u = TAU * x / torus.circumference, v = TAU * z / torus.width;
    const ground = sectionOf(torus).at(v);
    const cu = Math.cos(u), su = Math.sin(u), cv = ground.nx, sv = ground.nz;
    return {
      along: [cu, -su, 0],
      up: [cv * su, cv * cu, sv],
      across: [-sv * su, -sv * cu, cv],
    };
  }

  /* A flat direction at (x, z) turned into the doughnut's scene: its
     east, up and south parts along the frame there. A direction keeps its
     true bearing (the frame is the ground's own, unit both ways). */
  function turn(torus, x, z, dx, dy, dz, out = [0, 0, 0], at = 0) {
    const f = frameAt(torus, x, z);
    for (let c = 0; c < 3; c++) out[at + c] = dx * f.along[c] + dy * f.up[c] + dz * f.across[c];
    return out;
  }

  /* A mesh of flat positions (and normals) wrapped onto the doughnut in
     place. A normal's east part is first divided by the stretch there (a
     slope drawn over a column of the sheet runs over (R + r cos v) / R
     times as much ground), its length kept. */
  function bendMesh(torus, mesh) {
    const p = mesh.positions, n = mesh.normals;
    for (let k = 0; k < p.length; k += 3) {
      const x = p[k], z = p[k + 2];
      if (n) {
        // Its length kept (a river's aside is longer at a bend).
        const east = n[k] / stretch(torus, z);
        const scale = (Math.hypot(n[k], n[k + 1], n[k + 2]) || 1) / (Math.hypot(east, n[k + 1], n[k + 2]) || 1);
        turn(torus, x, z, east * scale, n[k + 1] * scale, n[k + 2] * scale, n, k);
      }
      bend(torus, x, p[k + 1], z, p, k);
    }
    return mesh;
  }

  /* The viewer's distances for a doughnut of this size:
       ceiling: the highest the camera flies over sea level (far enough to
         see the whole doughnut from over a pole of the tube);
       start: how high the view opens over the spot;
       far: the camera's far plane, past the far side of the ring. */
  function limits(torus) {
    const R = torus.major, r = torus.minor * sectionOf(torus).outer;
    return {
      ceiling: 4 * (R + r),
      start: Math.min(torus.width * 0.04, r * 0.05),
      far: (R + r) * 12,
    };
  }

  /* A map cell (column, row of a `columns` x `rows` sheet, centres at
     whole numbers) at `height` metres drawn, in the doughnut's scene. */
  function cellToScene(torus, columns, rows, column, row, height = 0) {
    const x = ((column + 0.5) / columns - 0.5) * torus.circumference;
    const z = ((row + 0.5) / rows - 0.5) * torus.width;
    return bend(torus, x, height, z);
  }

  /* The cell under a point of the doughnut's scene, and its height drawn. */
  function sceneToCell(torus, columns, rows, px, py, pz) {
    const flat = unbend(torus, px, py, pz);
    const fx = flat.x / torus.circumference + 0.5, fy = flat.z / torus.width + 0.5;
    return { column: Math.min(columns - 1, Math.floor(fx * columns)), row: Math.min(rows - 1, Math.floor(fy * rows)),
      height: flat.y, fx, fy };
  }

  /* The sheet's node grid (`width` x `height` nodes, the first and last
     columns both on the seam round the hole and the first and last rows
     both on the seam round the tube) cut into arcs round the hole and
     bands round the tube: every quad in exactly one piece. */
  function chunkLayout(width, height, piece = PIECE) {
    const along = width - 1, across = height - 1;
    const count = (quads, [least, most]) => Math.max(1, Math.min(quads, Math.max(least, Math.min(most, Math.ceil(quads / piece)))));
    const arcs = count(along, ARCS), bands = count(across, BANDS);
    const cut = (quads, parts, k) => Math.round(k * quads / parts);
    const chunks = [];
    for (let cy = 0; cy < bands; cy++) {
      for (let cx = 0; cx < arcs; cx++) {
        chunks.push({ cx, cy, x0: cut(along, arcs, cx), x1: cut(along, arcs, cx + 1),
          y0: cut(across, bands, cy), y1: cut(across, bands, cy + 1) });
      }
    }
    return { arcs, bands, chunks };
  }

  /* A piece's sphere in the doughnut's scene (for its level of detail)
     and its longer side in metres of ground. Read at five by five points
     at its lowest and highest heights, then widened by the bow of the
     surface between two of them. */
  function chunkSphere(torus, ground, chunk, exaggeration = 1) {
    const h = ground.header, w = h.width;
    const nodeX = i => i * h.spacing_m[0] - h.extent_m[0] / 2;
    const nodeZ = j => j * h.spacing_m[1] - h.extent_m[1] / 2;
    let low = 0, high = 0;
    for (let j = chunk.y0; j <= chunk.y1; j += 4) {
      for (let i = chunk.x0; i <= chunk.x1; i += 4) {
        const value = ground.heights[j * w + i] * exaggeration;
        if (value < low) low = value;
        if (value > high) high = value;
      }
    }
    const points = [];
    for (let a = 0; a <= 4; a++) {
      for (let b = 0; b <= 4; b++) {
        const x = nodeX(chunk.x0 + (chunk.x1 - chunk.x0) * a / 4), z = nodeZ(chunk.y0 + (chunk.y1 - chunk.y0) * b / 4);
        for (const y of [low, high]) points.push(bend(torus, x, y, z));
      }
    }
    const centre = [0, 0, 0];
    for (const p of points) for (let c = 0; c < 3; c++) centre[c] += p[c] / points.length;
    let radius = 0;
    for (const p of points) radius = Math.max(radius, Math.hypot(p[0] - centre[0], p[1] - centre[1], p[2] - centre[2]));
    const spanX = (nodeX(chunk.x1) - nodeX(chunk.x0)) * (torus.major + torus.minor * sectionOf(torus).outer) / torus.major;
    const spanZ = nodeZ(chunk.y1) - nodeZ(chunk.y0);
    // Between two samples a quarter of the piece apart the surface bows
    // out by its sagitta, the tighter of its two curves.
    const reach = Math.max(spanX, spanZ) / 4;
    radius += reach * reach / (8 * Math.max(1, torus.minor + low));
    return { centre, radius, size: Math.max(spanX, spanZ) };
  }

  /* The distance from a scene point to a piece's sphere. */
  function sphereDistance(sphere, point) {
    return Math.max(0, Math.hypot(point[0] - sphere.centre[0], point[1] - sphere.centre[1], point[2] - sphere.centre[2]) - sphere.radius);
  }

  /* How far a facet a quad of the sheet wide stands off the surface toward
     the open sky at share `t` of its way east, at flat z: round the hole
     the inner half of the tube is hollow (the ground curves up away from
     the sky like a ring's floor), so a chord between two nodes passes
     over it; the outer half and round the tube it bows the other way and
     the chord passes under, and nothing stands off. */
  function chordLift(torus, z, t, spanMetres) {
    const v = TAU * z / torus.width;
    const section = sectionOf(torus);
    const ground = section.at(v);
    // The ground's normal's outward part (cos v on a round tube).
    const cv = ground.nx;
    if (cv >= 0) return 0;
    const reach = torus.major + torus.minor * (section.round ? Math.cos(v) : ground.x);
    const along = spanMetres * reach / torus.major;
    return t * (1 - t) * along * along * (-cv) / (2 * reach);
  }

  // -- the sun -------------------------------------------------------------

  /* The sun's direction (a unit scene vector) at `hour` of the doughnut's
     day, counted at the map's middle meridian (x = 0), in `season`
     (SEASONS): at noon there the sun stands over that meridian, the hours
     turn it west round the spin axis (the doughnut turns east under it),
     and the season's declination leans it toward the north pole of the
     tube (-z) or the south. One sun for the whole doughnut. */
  function sunDirection(torus, hour, season = 'spring') {
    const share = SEASONS[season] ?? 0;
    const declination = share * torus.tilt * Math.PI / 180;
    const phi = TAU * (0.5 - hour / torus.dayHours);
    const cd = Math.cos(declination);
    return [cd * Math.sin(phi), cd * Math.cos(phi), -Math.sin(declination)];
  }

  /* The hour (at the map's middle meridian) of local noon at flat x. */
  function noonAt(torus, x) {
    const share = ((0.5 - wrapX(torus, x) / torus.circumference) % 1 + 1) % 1;
    return share * torus.dayHours;
  }

  /* The doughnut's distance field at a scene point (negative inside its
     sea-level surface): exact on a round tube, else a bound that never
     overstates it (world/torus_shape.py ``distance_bound``). */
  function distance(torus, px, py, pz) {
    const qy = py + axisOffset(torus);
    const section = sectionOf(torus);
    const ring = Math.hypot(px, qy) - torus.major;
    if (section.round) return Math.hypot(ring, pz) - torus.minor;
    const gap = Math.hypot(ring, pz) - torus.minor * section.radius(Math.atan2(pz, ring))[0];
    return gap * section.lipschitz;
  }

  /* Whether a ray from a scene point toward the sun (`direction`, a unit
     vector) passes through the doughnut: the far side of the ring hiding
     the sun from the inner half of the tube (world/torus_world.py
     ``sun_hours``'s shadow hours). The point itself must face the sun.
     Sphere traced, as the web/flythrough.js shaders trace each pixel. */
  function sunBlocked(torus, point, direction, steps = 160) {
    const r = torus.minor;
    let t = Math.max(0, -distance(torus, ...point)) + RAY_START * r;
    for (let k = 0; k < steps; k++) {
      const d = distance(torus, point[0] + direction[0] * t, point[1] + direction[1] * t, point[2] + direction[2] * t);
      if (d < RAY_HIT * r) return true;
      // A ray grazing the ground crawls: a least step keeps it moving.
      t += Math.max(d, 2 * RAY_HIT * r);
      if (t > 4 * (torus.major + r * sectionOf(torus).outer)) return false;
    }
    return false;
  }

  /* A pose that sees the whole doughnut: far over the north pole of the
     tube under the map's middle, looking down past the tube toward the
     middle of the hole, so the whole ring stands in view. */
  function overviewPose(torus) {
    const R = torus.major, r = torus.minor * sectionOf(torus).top;
    const height = limits(torus).ceiling * 0.75;
    // Over the pole the tube's up points along -z, and north on the sheet
    // (yaw 0) runs over the inner equator toward the axis. The pole is
    // where the ground faces straight up (a quarter of the way round a
    // round tube).
    const pole = torus.width * sectionOf(torus).poleV / TAU;
    return { x: 0, z: -pole, y: height, yaw: 0, pitch: -Math.atan2(r + height, R) };
  }

  return {
    TAU, ARCS, BANDS, PIECE, SEASONS, RAY_START, RAY_HIT, TUBE_TERMS, ROUND,
    tubeOf, axisOffset, torusOf, wrapX, wrapZ, deltaX, deltaZ, anglesOf, stretch, bend, unbend, frameAt, turn, bendMesh,
    limits, cellToScene, sceneToCell, chunkLayout, chunkSphere, sphereDistance, chordLift,
    sunDirection, noonAt, distance, sunBlocked, overviewPose,
  };
}));
