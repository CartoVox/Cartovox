import * as Det from './cartovox-settlement-math.js';

/* SPDX-License-Identifier: MIT
 * CartoVox bastioned trace (CB1 Phase B): an angled enceinte designed from first
 * principles, not taken from another generator.
 *
 * A trace is a polygon of fronts. At each salient stands a bastion: two faces meeting in
 * a point, two flanks returning from the shoulders, and a gorge open to the town. The
 * face is about a third of its front, so a face's fire sweeps the neighbouring curtain;
 * the flank meets the curtain roughly square. The curtains between the bastions carry
 * the gates, and each gate has a ravelin, a triangular detached work, in the ditch in
 * front of it. The ditch follows the trace, and the covered way and glacis lie outside.
 *
 * The frame is the city's: metres, x east, y south. Everything is a pure function of
 * the circuit and the front count, so the same city plans the same trace.
 */

const TAU = Math.PI * 2;
const P = (x, y) => [x, y];
const add = (a, b, k = 1) => P(a[0] + b[0] * k, a[1] + b[1] * k);
const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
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

/* A closed loop pushed `offset` metres out from the town's centre, so a ditch or a
   glacis follows the trace's own angles rather than a circle. */
function offsetLoop(ring, offset) {
  const points = ring.length > 1
    && ring[0][0] === ring.at(-1)[0] && ring[0][1] === ring.at(-1)[1]
    ? ring.slice(0, -1) : ring;
  const out = [];
  for (let i = 0; i < points.length; i++) {
    const before = points[(i - 1 + points.length) % points.length];
    const here = points[i];
    const after = points[(i + 1) % points.length];
    const u = unit(before, here), v = unit(here, after);
    let n = [u[0] + v[0], u[1] + v[1]];
    const L = Det.hypot(n[0], n[1]) || 1;
    n = [n[0] / L, n[1] / L];
    if (dot(here, n) < 0) n = [-n[0], -n[1]];
    out.push(P(here[0] + n[0] * offset, here[1] + n[1] * offset));
  }
  if (out.length) out.push([...out[0]]);
  return out.map(round);
}

/** The ravelin before a gate: a triangle in the ditch, its base along the curtain. */
export function ravelinForGate(gate, curtain, { ditchM = 18, base = 0.55 } = {}) {
  const width = hypot(curtain.a, curtain.b) * base;
  const along = unit(curtain.a, curtain.b);
  const baseA = add(gate, along, -width / 2);
  const baseB = add(gate, along, width / 2);
  const point = add(gate, [curtain.outward[0], curtain.outward[1]], ditchM * 0.9);
  return {
    id: `ravelin-${curtain.front + 1}`,
    curtain: curtain.id,
    gate: round(gate),
    ring: [baseA, baseB, point].map(round),
    width_m: Math.round(width),
  };
}

/**
 * The trace around a built circuit of `radius` metres.
 * Returns {fronts, radius, trace, bastions, curtains, ravelins, ditch, glacis}.
 * - trace: the closed outer line of the faces and curtains;
 * - bastions: [{id, point, shoulders, faces, flanks, gorge, ring}];
 * - curtains: [{id, a, b, front, outward}];
 * - ditch: {inner, outer}; glacis: {inner, outer};
 * - ravelins: added by the planner once the roads choose their gates.
 */
export function bastionedTrace({ radius, fronts = null, ditchM = 18, glacisM = 110,
  faceShare = 1 / 3, flankShare = 1 / 3 } = {}) {
  const R = Math.max(80, Number(radius) || 0);
  const n = fronts == null ? frontsForCircuit(TAU * R)
    : Math.max(5, Math.min(8, Math.round(fronts)));
  const points = [];
  for (let i = 0; i < n; i++) {
    const angle = -Math.PI / 2 + i * TAU / n;
    points.push(P(Det.cos(angle) * R, Det.sin(angle) * R));
  }
  const frontsData = points.map((p, i) => {
    const q = points[(i + 1) % n];
    const F = hypot(p, q);
    const u = unit(p, q);
    const shoulders = [add(p, u, F * faceShare), add(q, u, -F * faceShare)];
    const mid = [(shoulders[0][0] + shoulders[1][0]) / 2,
      (shoulders[0][1] + shoulders[1][1]) / 2];
    let inward = [-u[1], u[0]];
    if (dot(mid, inward) > 0) inward = [-inward[0], -inward[1]];
    return {p, q, F, u, a: shoulders[0], b: shoulders[1], inward,
      outward: [-inward[0], -inward[1]]};
  });
  const curtains = frontsData.map((front, i) => ({
    id: `curtain-${i + 1}`, a: front.a, b: front.b, front: i,
    u: front.u, outward: front.outward,
  }));
  const bastions = frontsData.map((front, i) => {
    const previous = frontsData[(i - 1 + n) % n];
    const left = previous.b;
    const right = front.a;
    const leftIn = add(left, previous.inward, previous.F * flankShare);
    const rightIn = add(right, front.inward, front.F * flankShare);
    return {
      id: `bastion-${i + 1}`,
      point: front.p,
      shoulders: [left, right],
      faces: [[left, front.p], [front.p, right]],
      flanks: [[right, rightIn], [left, leftIn]],
      gorge: [rightIn, leftIn],
      ring: [left, front.p, right, rightIn, leftIn].map(round),
      front_m: Math.round(front.F),
    };
  });
  const trace = [];
  points.forEach((point, i) => {
    trace.push(point, frontsData[i].a, frontsData[i].b);
  });
  trace.push(points[0]);
  const traceRound = trace.map(round);
  const ditchOuter = offsetLoop(traceRound, ditchM);
  const glacisOuter = offsetLoop(traceRound, ditchM + glacisM);
  return {
    fronts: n,
    radius: R,
    trace: traceRound,
    bastions,
    curtains,
    ravelins: [],
    ditch: {inner: traceRound, outer: ditchOuter},
    glacis: {inner: ditchOuter, outer: glacisOuter},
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
