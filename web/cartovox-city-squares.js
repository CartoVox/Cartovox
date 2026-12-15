/* SPDX-License-Identifier: MIT
 * CartoVox planned squares (CB1 Phase G): their exact plan rings and the quiet furniture
 * a lived-in square carries — paving, a fountain or well, trees along its edges and, on
 * a market square, the rows of stalls that stand there on market day.
 *
 * A square is planned once and set in the plan header, so the fill, the canvas, the
 * oblique view and the 3D model all read the same ring and the same furniture. The
 * furniture is a pure function of the square's ring, kind and the plan's landmarks.
 */
import {pointInRing,distToSegment} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';

const round = value => Math.round(value * 100) / 100;
const point = p => [round(p[0]), round(p[1])];
const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k];
const hypot = (a, b) => Det.hypot(b[0] - a[0], b[1] - a[1]);
const unit = (a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], length = Det.hypot(dx, dy) || 1;
  return [dx / length, dy / length];
};
const areaOf = ring => Math.abs(ring.reduce((sum, p, i) => {
  const q = ring[(i + 1) % ring.length];
  return sum + p[0] * q[1] - q[0] * p[1];
}, 0)) / 2;

/** The square's long and short axes, its centre and its true size in metres. */
export function squareFrame(square) {
  const ring = square.ring || [];
  const half = Math.max(5, (Number(square.size) || 60) / 2);
  const width = Math.max(5, Number(square.width) || half * 2);
  const length = Math.max(5, Number(square.length) || width);
  const angle = Number(square.angle) || 0;
  const u = [Det.cos(angle), Det.sin(angle)], v = [-u[1], u[0]];
  let centre = [0, 0];
  if (ring.length) for (const p of ring) centre = add(centre, p, 1 / ring.length);
  return {ring, centre, width, length, half, u, v, angle, area: areaOf(ring)};
}

/**
 * The exact ring a planned square asks for. `shape:'round'` is a circle; a market is a
 * long rectangle widening the street, and any other square is its rectangle. `width`,
 * `length` and `angle` let the style set a street market; `size` remains the side of a
 * plain square and the short side of a market.
 */
export function intentSquareRing(square) {
  const at = square.point || square.centre || [0, 0];
  const size = Math.max(10, Number(square.size) || 70);
  if (['oval','octagon','diamond'].includes(square.shape)) {
    const count=square.shape==='oval'?40:square.shape==='diamond'?4:8;
    const angle=Number(square.angle)||0;
    const u=[Det.cos(angle),Det.sin(angle)],v=[-u[1],u[0]];
    return Array.from({length:count},(_,k)=>{
      const a=k*2*Math.PI/count;
      return point(add(add(at,u,Det.cos(a)*size/2),v,Det.sin(a)*size*(square.shape==='oval'?.30:.5)));
    });
  }
  if (square.shape === 'round') {
    const out = [], radius = size / 2;
    for (let k = 0; k < 40; k++) {
      const a = k / 40 * Math.PI * 2;
      out.push(point([at[0] + Det.cos(a) * radius, at[1] + Det.sin(a) * radius]));
    }
    return out;
  }
  const width = square.shape==='rectangle'?size*.6:Math.max(5, Number(square.width) || size);
  const length = square.shape==='rectangle'?size:Math.max(width, Number(square.length) || size);
  const angle = Number(square.angle) || 0;
  const u = [Det.cos(angle), Det.sin(angle)], v = [-u[1], u[0]];
  return [
    point(add(add(at, u, -length / 2), v, -width / 2)),
    point(add(add(at, u, length / 2), v, -width / 2)),
    point(add(add(at, u, length / 2), v, width / 2)),
    point(add(add(at, u, -length / 2), v, width / 2)),
  ];
}

/** True when a disc of radius r at p lies wholly inside the square's ring. */
function insideWithRadius(p, r, ring) {
  if (!pointInRing(p, ring)) return false;
  for (let k = 0; k < 12; k++) {
    const a = k / 12 * Math.PI * 2;
    if (!pointInRing([p[0] + Det.cos(a) * r, p[1] + Det.sin(a) * r], ring)) return false;
  }
  return true;
}

/** The nearest landmark point, and whether a spot keeps clear of every landmark. */
function clearOfLandmarks(p, pad, landmarks) {
  return landmarks.every(mark => hypot(p, mark) >= pad);
}

/** Clear of the fountain, the trees already laid and the square's landmark. */
function clearOfFurniture(p, pad, furniture, landmarks) {
  if (!clearOfLandmarks(p, pad + 8, landmarks)) return false;
  if (furniture.fountain && hypot(p, furniture.fountain.point) < pad + furniture.fountain.radius + 2) return false;
  if (furniture.trees.some(tree => hypot(p, tree.point) < pad + tree.radius + 1.2)) return false;
  return furniture.stalls.every(stall => hypot(p, stall.point) >= pad + Math.max(stall.width, stall.depth) * .55 + 1);
}

const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));

/**
 * The furniture of one planned square: {paving, fountain, trees, stalls, marketDay}.
 * Points are in frame metres. A fountain or well stands at the square's heart unless a
 * landmark is there; trees line two edges; market squares get two rows of stalls.
 */
export function squareFurniture(square, {landmarks = [], population = 0} = {}) {
  const frame = squareFrame(square);
  const {ring, centre, width, length, u, v} = frame;
  if (ring.length < 3) return {paving: 'flags', trees: [], stalls: [], marketDay: false};
  if (square.kind === 'stadium') return {paving: null, trees: [], stalls: [], marketDay: false};
  const marks = landmarks
    .filter(mark => Array.isArray(mark?.point) && pointInRing(mark.point, ring))
    .map(mark => mark.point);
  const market = !!square.market;
  const kind = square.market ? 'market' : (square.kind || 'square');
  const furniture = {
    paving: square.paving || (market ? 'flags' : 'cobbles'),
    fountain: null,
    trees: [],
    stalls: [],
    marketDay: market,
  };
  const radius = clamp(Math.min(width, length) * .055, 2, 4.2);
  const candidates = market ? (marks.length ? [
    add(centre, u, length * .12),
    add(centre, u, -length * .12),
    add(centre, v, width * .33),
    add(centre, v, -width * .33),
    centre,
  ] : [
    centre,
    add(centre, u, length * .38),
    add(centre, u, -length * .38),
    add(centre, v, width * .33),
    add(centre, v, -width * .33),
  ]) : [
    centre,
    add(centre, u, length * .33),
    add(centre, u, -length * .33),
    add(centre, v, width * .33),
    add(centre, v, -width * .33),
    add(add(centre, u, length * .28), v, width * .22),
    add(add(centre, u, -length * .28), v, -width * .22),
  ];
  const clear = p => insideWithRadius(p, radius + 1, ring) && clearOfLandmarks(p, radius + 7, marks);
  const at = candidates.find(clear) || candidates.slice(1).sort((a, b) => {
    const near = p => Math.min(...marks.map(mark => hypot(p, mark)));
    return near(b) - near(a);
  })[0] || centre;
  furniture.fountain = {point: point(at), radius: round(radius), kind: kind === 'courtyard' ? 'well' : 'fountain'};

  // A market's stall rows go down the two sides of the widened street, clear of the
  // fountain; trees then keep off the stalls.
  if (market) {
    const positions = length >= 55 ? [-.2, 0, .2] : [-.16, .16];
    const stallW = clamp(length * .075, 3.2, 5.2);
    const stallD = clamp(width * .12, 1.8, 2.8);
    for (const side of [-1, 1]) {
      for (const t of positions) {
        const p = add(add(centre, u, length * t), v, side * width * .18);
        if (!insideWithRadius(p, Math.max(stallW, stallD) * .62, ring)) continue;
        if (!clearOfFurniture(p, Math.max(stallW, stallD) * .55, furniture, marks)) continue;
        furniture.stalls.push({point: point(p), width: round(stallW), depth: round(stallD), angle: round(frame.angle)});
      }
    }
  }

  // Trees line the two long edges, a little inside the frontage. A small square gets a
  // pair; a great one gets three on each side.
  const samples = length >= 80 ? [-.34, 0, .34] : [-.27, .27];
  const inset = clamp(width * .16, 2.4, 5.5);
  const treeRadius = clamp(length * .018, 2.3, 3.6);
  for (const side of [-1, 1]) {
    for (const t of samples) {
      const p = add(add(centre, u, length * t), v, side * (width / 2 - inset));
      if (!insideWithRadius(p, treeRadius, ring)) continue;
      if (!clearOfFurniture(p, treeRadius, furniture, marks)) continue;
      furniture.trees.push({point: point(p), radius: round(treeRadius)});
    }
  }
  return furniture;
}

/** The square's area, for the plan's own tests and notes. */
export function squareArea(square) {
  return areaOf(square.ring || []);
}

/** Each ward crossed by a paved square needs its boundary in the face
 * graph, even if the centre (and the furniture) belongs to a neighbour. */
export function squareFrontages(local, shared) {
  if (!shared?.length) return local;
  return [...local.filter(p => !shared.some(q => q.id === p.id)),
          ...shared.map(q => ({...q, planned:true}))];
}

export function pavedFace(face, squares) {
  return squares.some(q => q.planned && face.ring.every(p =>
    pointInRing(p,q.ring) || q.ring.some((a,i)=>distToSegment(p,a,q.ring[(i+1)%q.ring.length])<2)));
}
