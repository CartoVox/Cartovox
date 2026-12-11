import * as Det from './cartovox-settlement-math.js';

/* SPDX-License-Identifier: MIT
 * CartoVox bastioned trace (CB1): an angled enceinte designed from first principles, not
 * taken from another generator.
 *
 * The enceinte is a polygon of fronts. At each corner stands a bastion: two faces meeting
 * in a salient, two flanks running back to the curtain, and a gorge open to the town. The
 * wall line is the enceinte itself: curtain → flank → face → salient → face → flank →
 * curtain, five corners a bastion. The curtain line is the front between two bastions.
 * A bastion's salient stands a fifth of a front beyond its curtain; its faces are a third
 * of the front and its flanks a sixth. The ditch is a constant width outside that line,
 * with the salients rounded; the ravelin is a filled triangle in the ditch before a gate.
 *
 * The frame is the city's: metres, x east, y south. Everything is a pure function of the
 * circuit and the front count, so the same city plans the same trace.
 */

const TAU = Math.PI * 2;
const P = (x, y) => [x, y];
const add = (a, b, k = 1) => P(a[0] + b[0] * k, a[1] + b[1] * k);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
const cross = (a, b) => a[0] * b[1] - a[1] * b[0];
const hypot = (a, b) => Det.hypot(b[0] - a[0], b[1] - a[1]);
const unit = (a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], L = Det.hypot(dx, dy) || 1;
  return [dx / L, dy / L];
};

/** A circuit's own front count: a small fort has five, a great one eight. */
export function frontsForCircuit(circuit) {
  const c = Math.max(0, Number(circuit) || 0);
  return Math.max(5, Math.min(8, Math.round(c / 240)));
}

function round(p) {
  return P(Math.round(p[0] * 100) / 100, Math.round(p[1] * 100) / 100);
}

const strip = ring => ring.length > 1
  && ring[0][0] === ring.at(-1)[0] && ring[0][1] === ring.at(-1)[1]
  ? ring.slice(0, -1) : ring;

/* Where two offset segment lines meet. */
function lineMeet(p, u, q, v) {
  const d = cross(u, v);
  if (Math.abs(d) < 1e-9) return null;
  const t = cross([q[0] - p[0], q[1] - p[1]], v) / d;
  return P(p[0] + u[0] * t, p[1] + u[1] * t);
}

/**
 * A closed line `offset` metres outside `ring`, parallel to every edge and a constant
 * width from it. The outward side is judged from the origin (the city's centre). Convex
 * corners are rounded around their original vertex; re-entrant corners meet at their
 * offset lines. Returns an open ring (the last point does not repeat the first).
 */
export function offsetOutline(ring, offset) {
  const pts = strip(ring);
  const n = pts.length;
  if (n < 3 || !(Math.abs(offset) > 0)) return pts.map(p => [...p]);
  let area2 = 0;
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n];
    area2 += a[0] * b[1] - b[0] * a[1];
  }
  const orient = Math.sign(area2) || 1;
  const segs = pts.map((a, i) => {
    const b = pts[(i + 1) % n], u = unit(a, b);
    let nx = -u[1], ny = u[0];
    const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    if (dot(mid, [nx, ny]) < 0) { nx = -nx; ny = -ny; }
    return {a, b, u, n: [nx, ny]};
  });
  const out = [];
  for (let i = 0; i < n; i++) {
    const here = pts[i], prev = segs[(i - 1 + n) % n], next = segs[i];
    const p1 = add(here, prev.n, offset), p2 = add(here, next.n, offset);
    const convex = cross(prev.u, next.u) * orient > 0;
    if (convex) {
      const a1 = Det.atan2(prev.n[1], prev.n[0]), a2 = Det.atan2(next.n[1], next.n[0]);
      let d = a2 - a1;
      d -= TAU * Math.round(d / TAU);
      const steps = Math.max(1, Math.ceil(Math.abs(d) / (Math.PI / 12)));
      for (let k = 0; k < steps; k++) {
        const a = a1 + d * k / steps;
        out.push(P(here[0] + Det.cos(a) * offset, here[1] + Det.sin(a) * offset));
      }
    } else {
      out.push(lineMeet(p1, prev.u, p2, next.u) || p1);
    }
  }
  return out.map(round);
}

/**
 * The trace around a built circuit of `radius` metres.
 * Returns {fronts, radius, trace, bastions, curtains, ravelins, ditch, glacis}.
 * - trace: the closed wall line, curtain → flank → face → salient → face → flank →
 *   curtain, repeated for every front (5 × fronts corners);
 * - bastions: [{id, point, shoulders, faces, flanks, gorge, ring, front_m,
 *   projection_m, face_m, flank_m}];
 * - curtains: [{id, a, b, front, outward}], the stretch of front between two bastions;
 * - ditch: {inner, outer, width_m}; glacis: {inner, outer, width_m};
 * - ravelins: added by the planner once the roads choose their gates.
 */
export function bastionedTrace({radius, fronts = null, ditchM = null, glacisM = 110,
  faceShare = 1 / 3, flankShare = 1 / 6, projectionShare = 0.2} = {}) {
  const R = Math.max(80, Number(radius) || 0);
  const n = fronts == null ? frontsForCircuit(TAU * R)
    : Math.max(5, Math.min(8, Math.round(fronts)));
  const vertices = [];
  for (let i = 0; i < n; i++) {
    const angle = -Math.PI / 2 + i * TAU / n;
    vertices.push(P(Det.cos(angle) * R, Det.sin(angle) * R));
  }
  const frontsData = vertices.map((p, i) => {
    const q = vertices[(i + 1) % n];
    const F = hypot(p, q);
    const u = unit(p, q);
    let outward = [-u[1], u[0]];
    const mid = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
    if (dot(mid, outward) < 0) outward = [-outward[0], -outward[1]];
    return {p, q, F, u, outward};
  });
  const bastions = [];
  for (let i = 0; i < n; i++) {
    const at = vertices[i];
    const prev = frontsData[(i - 1 + n) % n], here = frontsData[i];
    const leftNormal = prev.outward, rightNormal = here.outward;
    const bsum = [leftNormal[0] + rightNormal[0], leftNormal[1] + rightNormal[1]];
    const bl = Det.hypot(bsum[0], bsum[1]) || 1;
    const bisector = [bsum[0] / bl, bsum[1] / bl];
    const front = here.F, flank = flankShare * front;
    const projection = projectionShare * front;
    const outwardRun = projection / Math.max(1e-6, dot(bisector, leftNormal));
    const point = add(at, bisector, outwardRun);
    const place = g => {
      const leftIn = add(at, prev.u, -g), rightIn = add(at, here.u, g);
      const left = add(leftIn, leftNormal, flank), right = add(rightIn, rightNormal, flank);
      return {leftIn, rightIn, left, right};
    };
    // A face is about a third of its front: find the inner end that makes it so.
    let lo = 0, hi = front * 0.49;
    for (let k = 0; k < 40; k++) {
      const mid = (lo + hi) / 2, p = place(mid);
      const face = (hypot(p.left, point) + hypot(point, p.right)) / 2;
      if (face > faceShare * front) hi = mid; else lo = mid;
    }
    const placed = place((lo + hi) / 2);
    const faces = [[placed.left, point], [point, placed.right]];
    const flanks = [[placed.leftIn, placed.left], [placed.right, placed.rightIn]];
    const ring = [placed.leftIn, placed.left, point, placed.right, placed.rightIn].map(round);
    const face_m = Math.round(faces.reduce((sum, f) => sum + hypot(f[0], f[1]), 0) / 2 * 100) / 100;
    // The terreplein is the earth platform inside the mass, open to the town at the
    // gorge. A short ramp climbs from the town to that opening; the guns sit just
    // inside the faces, facing the field.
    const centre = ring.reduce((sum, p) => add(sum, p, 1 / ring.length), P(0, 0));
    const terreplein = ring.map(p => round(add(centre, [p[0] - centre[0], p[1] - centre[1]], 0.62)));
    const gorgeMid = P((ring[0][0] + ring[4][0]) / 2, (ring[0][1] + ring[4][1]) / 2);
    const up = unit(gorgeMid, point);
    const rampEnd = add(gorgeMid, up, Math.min(24, front * 0.08));
    const side = [-up[1], up[0]], rampHalf = 2.6;
    const ramp = [add(gorgeMid, side, rampHalf), add(rampEnd, side, rampHalf),
      add(rampEnd, side, -rampHalf), add(gorgeMid, side, -rampHalf)].map(round);
    const guns = faces.flatMap(([a, b]) => [0.45, 0.72].map(t => {
      const p = P(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t);
      return round(add(p, unit(p, centre), 4.8));
    }));
    bastions.push({
      id: `bastion-${i + 1}`, point: round(point),
      shoulders: [round(placed.left), round(placed.right)],
      faces: faces.map(([a, b]) => [round(a), round(b)]),
      flanks: flanks.map(([a, b]) => [round(a), round(b)]),
      gorge: [ring[0], ring[4]],
      ring, terreplein, ramp, guns, front_m: Math.round(front * 100) / 100,
      projection_m: Math.round(projection * 100) / 100,
      face_m, flank_m: Math.round(flank * 100) / 100,
      inner: [ring[0], ring[4]],
    });
  }
  const curtains = frontsData.map((front, i) => {
    const a = bastions[i].inner[1];
    const b = bastions[(i + 1) % n].inner[0];
    return {
      id: `curtain-${i + 1}`, a, b, front: i,
      u: unit(a, b), outward: front.outward,
      length_m: Math.round(hypot(a, b) * 100) / 100,
    };
  });
  const trace = [];
  for (const bastion of bastions) trace.push(...bastion.ring);
  const traceRound = trace.map(round);
  // A ditch a hairline at fort scale is no ditch: a seventh of a front, with a floor
  // and ceiling in metres so a small fort still has a ditch and a great one no sea.
  const ditchWidth = ditchM == null ? Math.max(22, Math.min(55, frontsData[0].F / 7)) : ditchM;
  const ditchOuter = offsetOutline(traceRound, ditchWidth);
  const glacisOuter = offsetEnvelope(ditchOuter, glacisM);
  return {
    fronts: n, radius: R,
    trace: traceRound,
    bastions, curtains, ravelins: [],
    ditch: {inner: traceRound, outer: ditchOuter, width_m: Math.round(ditchWidth * 100) / 100},
    glacis: {inner: ditchOuter, outer: glacisOuter, width_m: glacisM},
  };
}

function insideRing(p, ring) {
  let odd = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const a = ring[i], b = ring[j];
    if ((a[1] > p[1]) !== (b[1] > p[1])
      && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]) odd = !odd;
  }
  return odd;
}

function ringDistance(p, ring) {
  let best = Infinity;
  for (let i = 0; i < ring.length; i++) {
    const a = ring[i], b = ring[(i + 1) % ring.length];
    const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2));
    best = Math.min(best, Det.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t));
  }
  return best;
}

/**
 * The outer boundary of a ring buffered by `offset`: the union of the offset edges and
 * the discs round their vertices, sampled as a radial envelope about the city's centre.
 * A plain offset self-intersects at a wide ditch's re-entrant corners, leaving loops;
 * this gives the one smooth outer edge the glacis needs.
 */
export function offsetEnvelope(ring, offset, bins = 1440) {
  const pts = strip(ring), n = pts.length;
  if (n < 3) return pts.map(p => [...p]);
  const samples = [];
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n], u = unit(a, b), L = hypot(a, b);
    let nx = -u[1], ny = u[0];
    const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    if (dot(mid, [nx, ny]) < 0) { nx = -nx; ny = -ny; }
    const steps = Math.max(2, Math.ceil(L / 5));
    for (let k = 0; k <= steps; k++) {
      const t = k / steps;
      samples.push([a[0] + (b[0] - a[0]) * t + nx * offset,
        a[1] + (b[1] - a[1]) * t + ny * offset]);
    }
    for (let k = 0; k < 48; k++) {
      const angle = k / 48 * TAU;
      samples.push([a[0] + Det.cos(angle) * offset, a[1] + Det.sin(angle) * offset]);
    }
  }
  // Keep the outer side of the buffer only. A point of the dilation that is close to
  // another stretch of the counterscarp would make a blobby, lopsided band; dropping it
  // leaves the clean offset points that are the band's outer edge everywhere.
  const outside = samples.filter(p => !insideRing(p, pts) && ringDistance(p, pts) >= offset - 2);
  const best = new Array(bins).fill(null);
  const bestR = new Float64Array(bins).fill(-Infinity);
  for (const p of outside) {
    const r = Det.hypot(p[0], p[1]); if (r <= 0) continue;
    let bin = Math.floor((Det.atan2(p[1], p[0]) + Math.PI) / TAU * bins);
    bin = ((bin % bins) + bins) % bins;
    if (r > bestR[bin]) { bestR[bin] = r; best[bin] = p; }
  }
  const out = [];
  for (let i = 0; i < bins; i++) if (best[i]) out.push(best[i]);
  if (!out.length) return offsetOutline(ring, offset);
  return out.map(round);
}

/** The ravelin before a gate: a filled triangle in the ditch, its apex outward. */
export function ravelinForGate(gate, curtain, { ditchM = 16, base = 0.55 } = {}) {
  const width = Math.min(0.8, base) * (curtain.length_m || hypot(curtain.a, curtain.b));
  const along = unit(curtain.a, curtain.b);
  const outward = curtain.outward;
  const baseAt = add(gate, outward, Math.max(2, ditchM * 0.22));
  const apex = add(gate, outward, ditchM * 0.86);
  const baseA = add(baseAt, along, -width / 2);
  const baseB = add(baseAt, along, width / 2);
  return {
    id: `ravelin-${curtain.front + 1}`,
    curtain: curtain.id,
    gate: round(gate),
    outward: [outward[0], outward[1]],
    ring: [baseA, apex, baseB].map(round),
    width_m: Math.round(width),
  };
}

/** The curtain a point lies nearest, and the point on it: a gate must sit in a curtain. */
export function nearestCurtain(trace, point) {
  let best = null, bestDistance = Infinity;
  for (const curtain of trace.curtains || []) {
    const a = curtain.a, b = curtain.b;
    const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, dot([point[0] - a[0], point[1] - a[1]], [dx, dy]) / L2));
    const q = P(a[0] + dx * t, a[1] + dy * t);
    const distance = Det.hypot(q[0] - point[0], q[1] - point[1]);
    if (distance < bestDistance) { best = { curtain, point: q }; bestDistance = distance; }
  }
  return best;
}
