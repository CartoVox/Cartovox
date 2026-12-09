/* CartoVox map projection: the lens the whole-world sheets are shown in.

   The simulation grid is equirectangular; a world's presentation may be
   Equal Earth, Robinson, Mollweide, Mercator, the Gott double disk, a
   butterfly or the polyhedral icosahedron.
   The server warps the sheets; this
   module carries the same forward and inverse formulas so every overlay,
   hover reading, marker and measurement lands on the same spot of the
   warped sheet. Everything works in sheet fractions: (0, 0) top-left,
   (1, 1) bottom-right of a whole-world sheet, whatever its aspect. */
(function attachAtlasMapProjection(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapProjection = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapProjectionModule() {
  'use strict';

  const EQUAL_EARTH = [1.340264, -0.081106, 0.000893, 0.003796];
  const ROBINSON_X = [1.0000, 0.9986, 0.9954, 0.9900, 0.9822, 0.9730, 0.9600, 0.9427, 0.9216,
    0.8962, 0.8679, 0.8350, 0.7986, 0.7597, 0.7186, 0.6732, 0.6213, 0.5722, 0.5322];
  const ROBINSON_Y = [0.0000, 0.0620, 0.1240, 0.1860, 0.2480, 0.3100, 0.3720, 0.4340, 0.4958,
    0.5571, 0.6176, 0.6769, 0.7346, 0.7903, 0.8435, 0.8936, 0.9394, 0.9761, 1.0000];
  const SQRT3 = Math.sqrt(3);
  const SQRT2 = Math.sqrt(2);
  /* Where the Mercator world sheet stops: Mercator's height two thirds of its
     width, a 3:2 landscape sheet to about 76° (world/projection.py). The Web
     Mercator square (85°) is the export's and the map tiles'. */
  const MERCATOR_Y = 2 * Math.PI / 3;
  const MERCATOR_MAX_LAT = Math.atan(Math.sinh(MERCATOR_Y)) * 180 / Math.PI;
  const WEB_MERCATOR_MAX_LAT = Math.atan(Math.sinh(Math.PI)) * 180 / Math.PI;

  // The unit sphere, with north positive. Keep in step with world/atlas_projections.py.
  const HALF_PI = Math.PI / 2;
  const WINKEL_X = (Math.PI + 2) / 2;
  const GOODE_JOIN = (40 + 44 / 60 + 11.8 / 3600) * Math.PI / 180;
  const GOODE_OFFSET = 0.0528035274542;
  const GOODE_LOBES = [
    [-180, -40, 0, 90, -100], [-40, 180, 0, 90, 30],
    [-180, -100, -90, 0, -160], [-100, -20, -90, 0, -60],
    [-20, 80, -90, 0, 20], [80, 180, -90, 0, 140],
  ];
  const ORTHOGRAPHIC_BOX = [[-90, 90, -90, 90, 0]];
  const ATLAS_WORLD_BOX = [[-180, 180, -90, 90, 0]];
  const ATLAS_EXTENTS = {
    orthographic: { x: 1, y: 1 },
    'winkel-tripel': { x: WINKEL_X, y: HALF_PI },
    sinusoidal: { x: Math.PI, y: HALF_PI },
    'goode-homolosine': { x: Math.PI, y: SQRT2 - GOODE_OFFSET },
  };
  const radians = degrees => degrees * Math.PI / 180;
  const asin = value => Math.asin(Math.max(-1, Math.min(1, value)));
  const lobeIndex = (lon, lat) => lat >= 0 ? (lon < -40 ? 0 : 1)
    : 2 + Number(lon >= -100) + Number(lon >= -20) + Number(lon >= 80);

  function goodeProfile(lat) {
    if (Math.abs(lat) <= GOODE_JOIN) return [Math.cos(lat), lat];
    if (Math.abs(lat) >= HALF_PI) return [0, Math.sign(lat) * (SQRT2 - GOODE_OFFSET)];
    let low = 0;
    let high = HALF_PI;
    const target = Math.PI * Math.sin(Math.abs(lat));
    for (let i = 0; i < 40; i += 1) {
      const mid = (low + high) / 2;
      if (2 * mid + Math.sin(2 * mid) < target) low = mid;
      else high = mid;
    }
    const theta = (low + high) / 2;
    return [2 * SQRT2 / Math.PI * Math.cos(theta),
      Math.sign(lat) * (SQRT2 * Math.sin(theta) - GOODE_OFFSET)];
  }

  function goodeInverseProfile(y) {
    if (Math.abs(y) <= GOODE_JOIN) return [Math.cos(y), y];
    if (Math.abs(y) >= ATLAS_EXTENTS['goode-homolosine'].y - 1e-14) return [0, Math.sign(y) * HALF_PI];
    const theta = asin((Math.abs(y) + GOODE_OFFSET) / SQRT2);
    return [2 * SQRT2 / Math.PI * Math.cos(theta),
      Math.sign(y) * asin((2 * theta + Math.sin(2 * theta)) / Math.PI)];
  }

  function winkel(lon, lat, jacobian = false) {
    const c = Math.cos(lat);
    const s = Math.sin(lat);
    const ch = Math.cos(lon / 2);
    const sh = Math.sin(lon / 2);
    const q = Math.max(-1, Math.min(1, c * ch));
    const alpha = Math.acos(q);
    const sinAlpha = Math.sin(alpha);
    const small = alpha < 1e-4;
    const scale = small ? 1 + alpha ** 2 / 6 : alpha / sinAlpha;
    const x = c * sh * scale + lon / Math.PI;
    const y = (s * scale + lat) / 2;
    if (!jacobian) return [x, y];
    const ds = small ? -1 / 3 : (alpha * q - sinAlpha) / sinAlpha ** 3;
    const dl = -ds * c * sh / 2;
    const dp = -ds * s * ch;
    return [x, y, (c * ch * scale + 2 / Math.PI) / 2 + c * sh * dl,
      sh * (c * dp - s * scale), s * dl / 2, (c * scale + s * dp + 1) / 2];
  }

  function atlasForward(id, lon, lat, lobe = null) {
    if (id === 'orthographic') {
      return Math.abs(lon) <= HALF_PI + 1e-12 ? [Math.cos(lat) * Math.sin(lon), Math.sin(lat)] : [NaN, NaN];
    }
    if (id === 'winkel-tripel') return winkel(lon, lat);
    if (id === 'sinusoidal') return [lon * Math.cos(lat), lat];
    const centre = radians((lobe || GOODE_LOBES[lobeIndex(lon * 180 / Math.PI, lat)])[4]);
    const [scale, y] = goodeProfile(lat);
    return [centre + (lon - centre) * scale, y];
  }

  function atlasInverse(id, x, y) {
    if (id === 'orthographic') {
      const r2 = x * x + y * y;
      return r2 <= 1 + 1e-12 ? [Math.atan2(x, Math.sqrt(Math.max(0, 1 - r2))), asin(y)] : null;
    }
    if (id === 'sinusoidal') {
      const scale = Math.cos(y);
      return Math.abs(y) <= HALF_PI && Math.abs(x) <= Math.PI * scale + 1e-12
        ? [Math.max(-Math.PI, Math.min(Math.PI, x / Math.max(scale, 1e-15))), y] : null;
    }
    if (id === 'goode-homolosine') {
      if (Math.abs(y) > ATLAS_EXTENTS[id].y) return null;
      const [scale, lat] = goodeInverseProfile(y);
      let lon = null;
      for (const [west, east, south, , centre] of GOODE_LOBES) {
        if ((y >= 0) !== (south === 0)) continue;
        const dx = x - radians(centre);
        if (dx >= radians(west - centre) * scale - 1e-12 && dx <= radians(east - centre) * scale + 1e-12) {
          lon = Math.max(-Math.PI, Math.min(Math.PI, radians(centre) + dx / Math.max(scale, 1e-15)));
        }
      }
      return lon === null ? null : [lon, lat];
    }
    let lon = Math.max(-Math.PI, Math.min(Math.PI, x * Math.PI / WINKEL_X));
    let lat = Math.max(-HALF_PI, Math.min(HALF_PI, y));
    for (let i = 0; i < 10; i += 1) {
      const [px, py, a, b, c, d] = winkel(lon, lat, true);
      const dx = px - x;
      const dy = py - y;
      if (Math.abs(dx) < 1e-14 && Math.abs(dy) < 1e-14) return [lon, lat];
      const det = a * d - b * c;
      lon = Math.max(-Math.PI, Math.min(Math.PI, lon - (d * dx - b * dy) / det));
      lat = Math.max(-HALF_PI, Math.min(HALF_PI, lat - (a * dy - c * dx) / det));
    }
    const [px, py] = winkel(lon, lat);
    return Math.abs(px - x) < 1e-9 && Math.abs(py - y) < 1e-9 ? [lon, lat] : null;
  }

  function atlasBoxOnSheet(id, x0, y0, x1, y1) {
    const projection = base(id);
    if (!ATLAS_EXTENTS[projection]) return true;
    if (!(0 <= x0 && x0 <= x1 && x1 <= 1 && 0 <= y0 && y0 <= y1 && y1 <= 1)) return false;
    if (projection === 'goode-homolosine') {
      return [y0, y1].every(fy => {
        const y = (1 - 2 * fy) * ATLAS_EXTENTS[projection].y;
        if (y === 0) return true;
        const [scale] = goodeInverseProfile(y);
        return GOODE_LOBES.some(([west, east, south, , centre]) => (south === 0) === (y >= 0)
          && (centre + (west - centre) * scale + 180) / 360 <= x0
          && x1 <= (centre + (east - centre) * scale + 180) / 360);
      });
    }
    return [x0, x1].every(x => fromFraction(projection, x, y0) && fromFraction(projection, x, y1));
  }

  const PROJECTIONS = Object.freeze({
    equirectangular: { label: 'Stretched grid (equirectangular)', short: 'Equirectangular', aspect: 2 },
    'equal-earth': { label: 'Equal Earth (natural, areas true)', short: 'Equal Earth', aspect: 2.05458 },
    robinson: { label: 'Robinson (classic atlas look)', short: 'Robinson', aspect: 1.97166 },
    mollweide: { label: 'Mollweide (ellipse, areas true)', short: 'Mollweide', aspect: 2 },
    orthographic: { label: 'Orthographic', short: 'Orthographic', aspect: 1 },
    'winkel-tripel': { label: 'Winkel tripel', short: 'Winkel tripel', aspect: WINKEL_X / HALF_PI },
    sinusoidal: { label: 'Sinusoidal', short: 'Sinusoidal', aspect: 2 },
    'goode-homolosine': { label: 'Interrupted Goode homolosine', short: 'Interrupted Goode homolosine',
      aspect: ATLAS_EXTENTS['goode-homolosine'].x / ATLAS_EXTENTS['goode-homolosine'].y },
    /* Spherical Mercator on a 3:2 sheet: bearings are straight, the polar
       caps past 76° are off the sheet. */
    mercator: { label: 'Mercator (bearings true, poles cut at 76°)', short: 'Mercator', aspect: 1.5 },
    /* The Web Mercator square of the export bundle; never offered in a menu. */
    'web-mercator': { label: 'Web Mercator (spherical)', short: 'Web Mercator', aspect: 1, hidden: true },
    /* Gott, Goldberg and Vanderbei's double-sided disk: the northern
       hemisphere in the left disk, the southern in the right, each drawn
       azimuthal-equidistant from its pole with the equator as the rim. */
    gott: { label: 'Gott double disk (two hemispheres)', short: 'Two hemispheres', aspect: 2 },
    /* Butterfly maps (world/polyhedral.py): the globe on a polyhedron, each
       face projected from the centre, unfolded round the North Pole. */
    cahill: { label: 'Cahill butterfly (octahedral, for sea charts)', short: 'Cahill butterfly', aspect: 1.73205 },
    waterman: { label: 'Waterman butterfly (cut corners, for sea charts)', short: 'Waterman butterfly', aspect: 1.61642 },
    /* The role-playing games' hex-map icosahedron (world/icosahedral.py):
       twenty triangles, five, ten and five, each Snyder's equal-area face. */
    dymaxion: { label: 'Dymaxion (Fuller)', short: 'Dymaxion (Fuller)', aspect: 2.11695 },
    icosahedron: { label: 'Polyhedral (icosahedron, for hex maps)', short: 'Polyhedral', aspect: 2.11695 },
  });
  /* The projections a person can choose; the Web Mercator square is only
     read back from the export bundle's own sheets. */
  const IDS = Object.freeze(Object.keys(PROJECTIONS).filter(id => !PROJECTIONS[id].hidden));

  /* A turned icosahedron's id carries its turn: the unit quaternion
     (w, x, y, z) in millionths, each signed p or m (world/icosahedral.py
     turn_id). The World map's "Fewest cuts" is this world's own turn. */
  const TURN_ID = /^icosahedron-turn-([pm]\d{7})-([pm]\d{7})-([pm]\d{7})-([pm]\d{7})$/;
  const isTurned = id => TURN_ID.test(String(id || ''));

  const FULLER = 'dymaxion-145ffd47-p0356694-p0568248-m0396259-p0626772';
  const DYMAXION_ID = /^dymaxion-([0-3][0-9a-f]{7})-((?:[pm]\d{7}-){3}[pm]\d{7})$/;
  const dymaxionKey = id => id === 'dymaxion' ? FULLER : id;
  let lastNetId, lastNetValid;
  function isDymaxion(id) {
    if (id === 'dymaxion') return true;
    if (typeof id !== 'string' || !id.startsWith('dymaxion-')) return false;
    if (id === lastNetId) return lastNetValid;
    const match = DYMAXION_ID.exec(id);
    let valid = false;
    if (match && /[1-9]/.test(match[2])) {
      try { unfolded(parseInt(match[1], 16)); valid = true; }
      catch { /* A disconnected tree cannot describe a projection. */ }
    }
    lastNetId = id; lastNetValid = valid;
    return valid;
  }
  // Clipping planes and adjacent polygons depend only on the hinges.
  const layoutKey = id => dymaxionKey(id).split('-').slice(0, 2).join('-') + '-p1000000-p0000000-p0000000-p0000000';
  const isIco = id => id === 'icosahedron' || isDymaxion(id);

  /* Flat sheets an author can open about another meridian; the id carries
     it in hundredths, signed p or m (world/presentation.py meridian_id). */
  const MERIDIAN_BASES = Object.freeze(['equirectangular', 'equal-earth', 'robinson', 'mollweide', 'mercator', ...Object.keys(ATLAS_EXTENTS)]);
  const MERIDIAN_ID = new RegExp(`^(${MERIDIAN_BASES.join('|')})-meridian-([pm])(\\d{5})$`);
  const foldLongitude = lon => ((lon + 180) % 360 + 360) % 360 - 180;

  function normaliseMeridian(value) {
    const degrees = Number(value);
    if (!Number.isFinite(degrees)) return 0;
    let hundredths = Math.round(foldLongitude(degrees) * 100);
    if (hundredths >= 18000) hundredths -= 36000;
    return hundredths / 100 || 0;
  }

  function meridianId(id, meridian) {
    const plain = base(id);
    const degrees = normaliseMeridian(meridian);
    if (!MERIDIAN_BASES.includes(plain) || !degrees) return plain;
    const hundredths = Math.round(degrees * 100);
    return `${plain}-meridian-${hundredths < 0 ? 'm' : 'p'}${String(Math.abs(hundredths)).padStart(5, '0')}`;
  }

  function meridianOf(id) {
    const match = MERIDIAN_ID.exec(String(id || '').trim().toLowerCase().replace(/_/g, '-'));
    if (!match) return 0;
    return normaliseMeridian((match[2] === 'm' ? -1 : 1) * Number(match[3]) / 100);
  }

  function normalise(value) {
    const key = String(value || 'equirectangular').trim().toLowerCase().replace(/_/g, '-');
    if (isDymaxion(key) || isTurned(key)) return key;
    const shifted = MERIDIAN_ID.exec(key);
    if (shifted) return meridianId(shifted[1], meridianOf(key));
    const aliases = { 'plate-carree': 'equirectangular', stretched: 'equirectangular', grid: 'equirectangular', equalearth: 'equal-earth' };
    const resolved = aliases[key] || key;
    return PROJECTIONS[resolved] ? resolved : 'equirectangular';
  }

  /* The projection a (possibly turned) id is drawn with. */
  function base(id) {
    const projection = normalise(id);
    if (isDymaxion(projection)) return 'dymaxion';
    if (isTurned(projection)) return 'icosahedron';
    const shifted = MERIDIAN_ID.exec(projection);
    return shifted ? shifted[1] : projection;
  }

  /* The rotation a turn id names, as world/icosahedral.py rotation_of
     builds it: the same digits made unit again, the same matrix. */
  const ROTATIONS = {};
  function rotationOf(id) {
    const net = DYMAXION_ID.exec(dymaxionKey(id));
    if (net) id = 'icosahedron-turn-' + net[2];
    if (ROTATIONS[id]) return ROTATIONS[id];
    const match = TURN_ID.exec(String(id || ''));
    if (!match) return null;
    const q = match.slice(1).map(part => (part[0] === 'm' ? -1 : 1) * Number(part.slice(1)) / 1e6);
    const norm = Math.hypot(q[0], q[1], q[2], q[3]);
    if (norm < 1e-6) return null;
    const [w, x, y, z] = q.map(value => value / norm);
    ROTATIONS[id] = [
      [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
      [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
      [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ];
    return ROTATIONS[id];
  }
  /* The world to the solid's frame (R p), and back (R^T p). */
  const turnPoint = (m, p) => [dot(m[0], p), dot(m[1], p), dot(m[2], p)];
  const unturnPoint = (m, p) => [
    m[0][0] * p[0] + m[1][0] * p[1] + m[2][0] * p[2],
    m[0][1] * p[0] + m[1][1] * p[1] + m[2][1] * p[2],
    m[0][2] * p[0] + m[1][2] * p[1] + m[2][2] * p[2]];

  function interp(x, xs, ys) {
    if (x <= xs[0]) return ys[0];
    const last = xs.length - 1;
    if (x >= xs[last]) return ys[last];
    let i = 1;
    while (xs[i] < x) i += 1;
    const t = (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
    return ys[i - 1] + t * (ys[i] - ys[i - 1]);
  }
  const ROBINSON_LATITUDES = ROBINSON_X.map((_v, i) => i * 5);

  function equalEarthExtent() {
    const [a1, a2, a3, a4] = EQUAL_EARTH;
    const theta = Math.asin(SQRT3 / 2);
    return {
      x: 2 * SQRT3 * Math.PI / (3 * a1),
      y: a1 * theta + a2 * theta ** 3 + a3 * theta ** 7 + a4 * theta ** 9,
    };
  }

  /* ---- Butterfly maps: the same construction as world/polyhedral.py. ---- */
  const OCTAHEDRON = [[0, 90], [-90, 0], [0, 0], [90, 0], [180, 0], [0, -90]];
  const OCTAHEDRON_FACES = [[0, 2, 1], [0, 3, 2], [5, 1, 2], [5, 2, 3], [0, 1, 4], [0, 4, 3], [5, 4, 1], [5, 3, 4]];
  const BUTTERFLY_PARENTS = [-1, 0, 0, 1, 0, 1, 4, 5];
  const WATERMAN_NEAR = 3 / Math.sqrt(10);
  const WATERMAN_FAR = 1 / Math.sqrt(10);
  /* The tie rule every polyhedral sheet chooses a face by, here and in
     world/polyhedral.py (FACE_TIE): a point within this much of a face (its
     edge planes, or for the icosahedron its centre's lead over the nearest
     centre) is on it, and of the faces a point is on -- along an edge, at a
     corner, at a pole -- the lowest-numbered one draws it. On a cut edge the
     two faces sit apart on the sheet, so both lenses must break the tie alike. */
  const FACE_TIE = 1e-9;
  // Degrees inside its edge a line parted at a flat sheet's seam stops.
  const SEAM_INSET = 1e-9;
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const unit = v => { const n = Math.hypot(v[0], v[1], v[2]); return [v[0] / n, v[1] / n, v[2] / n]; };
  const add = (...vs) => vs.reduce((sum, v) => [sum[0] + v[0], sum[1] + v[1], sum[2] + v[2]], [0, 0, 0]);
  const scaled = (v, k) => [v[0] * k, v[1] * k, v[2] * k];
  const cartesianOf = (lonDeg, latDeg) => {
    const lon = lonDeg * Math.PI / 180;
    const lat = latDeg * Math.PI / 180;
    return [Math.cos(lat) * Math.cos(lon), Math.cos(lat) * Math.sin(lon), Math.sin(lat)];
  };
  // Complex numbers as [re, im], for the similarity that places a face.
  const cmul = (a, b) => [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]];
  const cdiv = (a, b) => { const d = b[0] * b[0] + b[1] * b[1]; return [(a[0] * b[0] + a[1] * b[1]) / d, (a[1] * b[0] - a[0] * b[1]) / d]; };
  const csub = (a, b) => [a[0] - b[0], a[1] - b[1]];
  const cadd = (a, b) => [a[0] + b[0], a[1] + b[1]];

  function makeFace(vertices, centreVector) {
    const centre = unit(centreVector);
    const seed = Math.abs(centre[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
    const e1 = unit(cross(seed, centre));
    const e2 = cross(centre, e1);
    const middle = unit(add(...vertices));
    const normals = vertices.map((a, i) => {
      let n = cross(a, vertices[(i + 1) % vertices.length]);
      if (dot(n, middle) < 0) n = scaled(n, -1);
      return unit(n);
    });
    const face = { vertices, centre, e1, e2, normals, scale: [1, 0], shift: [0, 0], outline: [] };
    face.plane = p => { const depth = dot(p, centre); return [dot(p, e1) / depth, dot(p, e2) / depth]; };
    face.place = uv => cadd(cmul(face.scale, uv), face.shift);
    face.unplace = xy => cdiv(csub(xy, face.shift), face.scale);
    face.contains = p => dot(p, centre) > 0 && normals.every(n => dot(n, p) >= -FACE_TIE);
    return face;
  }

  function unfold(faces, parents) {
    const placed = faces.map(() => false);
    let pending = faces.map((_f, i) => i);
    while (pending.length) {
      let progress = false;
      for (const index of [...pending]) {
        const parent = parents[index];
        const face = faces[index];
        if (parent >= 0) {
          if (!placed[parent]) continue;
          const other = faces[parent];
          const same = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) < 1e-9;
          const shared = face.vertices.filter(v => other.vertices.some(w => same(v, w)));
          const za = face.plane(shared[0]);
          const zb = face.plane(shared[1]);
          const ta = other.place(other.plane(shared[0]));
          const tb = other.place(other.plane(shared[1]));
          face.scale = cdiv(csub(tb, ta), csub(zb, za));
          face.shift = csub(ta, cmul(face.scale, za));
        }
        placed[index] = true;
        pending = pending.filter(i => i !== index);
        progress = true;
      }
      if (!progress) throw new Error('The unfolding tree does not reach every face.');
    }
  }

  function makeButterfly(faces, parents) {
    unfold(faces, parents);
    const sheetPoint = p => { const face = faces.find(f => f.contains(p)); return face.place(face.plane(p)); };
    const pole = sheetPoint(cartesianOf(0, 90));
    const middle = sheetPoint(cartesianOf(0, 45));
    const angle = Math.atan2(middle[1] - pole[1], middle[0] - pole[0]);
    const turn = [Math.cos(-Math.PI / 2 - angle), Math.sin(-Math.PI / 2 - angle)];
    let xMin = Infinity, xMax = -Infinity, yMin = Infinity, yMax = -Infinity;
    for (const face of faces) {
      face.scale = cmul(face.scale, turn);
      face.shift = cmul(face.shift, turn);
      face.outline = face.vertices.map(v => face.place(face.plane(v)));
      for (const [x, y] of face.outline) {
        xMin = Math.min(xMin, x); xMax = Math.max(xMax, x);
        yMin = Math.min(yMin, y); yMax = Math.max(yMax, y);
      }
    }
    return { faces, xMin, xMax, yMin, yMax, aspect: (xMax - xMin) / (yMax - yMin) };
  }

  function octahedronFaces() {
    const vertices = OCTAHEDRON.map(([lon, lat]) => cartesianOf(lon, lat));
    return OCTAHEDRON_FACES.map(face => face.map(i => vertices[i]));
  }

  const BUTTERFLIES = {};
  function butterfly(id) {
    if (BUTTERFLIES[id]) return BUTTERFLIES[id];
    const faces = [];
    const parents = [...BUTTERFLY_PARENTS];
    if (id === 'cahill') {
      for (const corners of octahedronFaces()) faces.push(makeFace(corners, add(...corners)));
    } else {
      const cornersOf = [];
      for (const corners of octahedronFaces()) {
        const hexagon = [];
        let previous = corners[corners.length - 1];
        for (const current of corners) {
          hexagon.push(unit(add(scaled(previous, WATERMAN_NEAR), scaled(current, WATERMAN_FAR))));
          hexagon.push(unit(add(scaled(current, WATERMAN_NEAR), scaled(previous, WATERMAN_FAR))));
          previous = current;
        }
        faces.push(makeFace(hexagon, add(...hexagon)));
        cornersOf.push(corners.map((corner, i) => [corner, hexagon[(2 * i + 2) % 6], hexagon[(2 * i + 1) % 6]]));
      }
      cornersOf.forEach((triangles, octant) => triangles.forEach(triangle => {
        faces.push(makeFace(triangle, triangle[0]));
        parents.push(octant);
      }));
    }
    BUTTERFLIES[id] = makeButterfly(faces, parents);
    return BUTTERFLIES[id];
  }

  function inConvex(x, y, outline) {
    let positive = true, negative = true;
    for (let i = 0; i < outline.length; i += 1) {
      const [ax, ay] = outline[i];
      const [bx, by] = outline[(i + 1) % outline.length];
      const side = (bx - ax) * (y - ay) - (by - ay) * (x - ax);
      if (side < -1e-12) positive = false;
      if (side > 1e-12) negative = false;
    }
    return positive || negative;
  }

  /* The butterfly face a unit vector is drawn on (FACE_TIE): the
     lowest-numbered that holds it, -1 for none. */
  const butterflyFace = (shape, p) => shape.faces.findIndex(f => f.contains(p));

  function butterflyForward(id, lonDeg, latDeg) {
    const shape = butterfly(id);
    const p = cartesianOf(lonDeg, latDeg);
    const face = shape.faces[Math.max(0, butterflyFace(shape, p))];
    const [x, y] = face.place(face.plane(p));
    return { x: (x - shape.xMin) / (shape.xMax - shape.xMin), y: (shape.yMax - y) / (shape.yMax - shape.yMin) };
  }

  function butterflyInverse(id, fx, fy) {
    const shape = butterfly(id);
    const x = shape.xMin + fx * (shape.xMax - shape.xMin);
    const y = shape.yMax - fy * (shape.yMax - shape.yMin);
    const face = shape.faces.find(f => inConvex(x, y, f.outline));
    if (!face) return null;
    const [u, v] = face.unplace([x, y]);
    const p = unit(add(face.centre, scaled(face.e1, u), scaled(face.e2, v)));
    return { lon: Math.atan2(p[1], p[0]) * 180 / Math.PI, lat: Math.asin(Math.max(-1, Math.min(1, p[2]))) * 180 / Math.PI };
  }

  /* ---- The icosahedron: the same construction as world/icosahedral.py,
     with a corner on each pole (the Traveller sheet). Net units are one
     face edge; x east, y north. ---- */
  const ICO_ROW = SQRT3 / 2;
  const ICO_LEFT = -0.5;
  const ICO_RIGHT = 5;
  const ICO_TOP = 3 * ICO_ROW;
  let ICOSAHEDRON = null;
  function icosahedron(id) {
    if (isDymaxion(id)) return unfolded(parseInt(dymaxionKey(id).split('-')[1], 16));
    if (ICOSAHEDRON) return ICOSAHEDRON;
    const ringLat = Math.atan(0.5) * 180 / Math.PI;
    const corner = { N: [0, 0, 1], S: [0, 0, -1] };
    for (let k = 0; k < 5; k += 1) {
      corner[`U${k}`] = cartesianOf(-144 + 72 * k, ringLat);
      corner[`L${k}`] = cartesianOf(-180 + 72 * k, -ringLat);
    }
    const upper = k => [k, 2 * ICO_ROW];
    const lower = k => [k - 0.5, ICO_ROW];
    const layout = [];
    for (let k = 0; k < 5; k += 1) layout.push([[`U${k}`, `U${(k + 1) % 5}`, 'N'], [upper(k), upper(k + 1), [k + 0.5, 3 * ICO_ROW]]]);
    for (let k = 0; k < 5; k += 1) {
      layout.push([[`L${k}`, `L${(k + 1) % 5}`, `U${k}`], [lower(k), lower(k + 1), upper(k)]]);
      layout.push([[`U${k}`, `U${(k + 1) % 5}`, `L${(k + 1) % 5}`], [upper(k), upper(k + 1), lower(k + 1)]]);
    }
    for (let k = 0; k < 5; k += 1) layout.push([[`L${k}`, `L${(k + 1) % 5}`, 'S'], [lower(k), lower(k + 1), [k, 0]]]);
    // Snyder's constants: centre-to-edge angle h, flat inradius r, and the
    // area of each of a face's six right triangles (a sixtieth of the sphere).
    const a0 = corner.U0;
    const b0 = corner.U1;
    const centre0 = unit(add(a0, b0, corner.N));
    const h = Math.acos(dot(centre0, unit(add(a0, b0))));
    const subArea = Math.PI / 30;
    const r = Math.sqrt(2 * subArea / Math.tan(Math.PI / 3));
    const faces = layout.map(([names, net]) => {
      let corners = names.map(name => corner[name]);
      let places = net;
      const centre = unit(add(...corners));
      const turn = cross(add(corners[1], scaled(corners[0], -1)), add(corners[2], scaled(corners[0], -1)));
      if (dot(turn, centre) < 0) {
        corners = [corners[0], corners[2], corners[1]];
        places = [places[0], places[2], places[1]];
        names = [names[0], names[2], names[1]];
      }
      const middle = unit(add(corners[0], corners[1]));
      const e1 = unit(add(middle, scaled(centre, -dot(middle, centre))));
      const e2 = cross(centre, e1);
      const local = [-Math.PI / 3, Math.PI / 3].map(t => [2 * r * Math.cos(t), 2 * r * Math.sin(t)]);
      const scale = cdiv(csub(places[1], places[0]), csub(local[1], local[0]));
      const shift = csub(places[0], cmul(scale, local[0]));
      return { centre, e1, e2, net: places, scale, shift, corners, names };
    });
    const edges = [];
    faces.forEach((face, a) => faces.slice(a + 1).forEach((other, j) => {
      const shared = face.names.filter(n => other.names.includes(n));
      if (shared.length === 2) edges.push({a, b: a + j + 1, shared, arc: shared.map(n => corner[n])});
    }));
    ICOSAHEDRON = { faces, h, r, subArea, edges, left: ICO_LEFT, top: ICO_TOP,
      width: ICO_RIGHT - ICO_LEFT, height: ICO_TOP };
    return ICOSAHEDRON;
  }

  // The queue follows the 19 hinges. Reflect the parent's opposite corner
  // across the shared edge to place the child on the triangular lattice.
  const nets = new Map();
  function unfolded(mask) {
    if (nets.has(mask)) return nets.get(mask);
    if (!Number.isInteger(mask) || mask < 0 || mask >= 2**30
        || mask.toString(2).replace(/0/g,'').length !== 19) throw new Error('Invalid Dymaxion net');
    const template = icosahedron();
    const faces = [];
    faces[0] = template.faces[0];
    const queue = [0];
    for (const parent of queue) {
      const old = faces[parent];
      template.edges.forEach(({a, b, shared}, bit) => {
        if (!(mask & (1 << bit)) || (parent !== a && parent !== b)) return;
        const child = parent === a ? b : a;
        if (faces[child]) return;
        const face = template.faces[child];
        const [p, q] = shared.map(n => old.net[old.names.indexOf(n)]);
        const tip = old.net[old.names.findIndex(n => !shared.includes(n))];
        const net = face.names.map(n => shared.includes(n) ? old.net[old.names.indexOf(n)] : csub(cadd(p, q), tip));
        const ratio = cdiv(csub(net[1], net[0]), csub(face.net[1], face.net[0]));
        faces[child] = {...face, net, scale: cmul(ratio, face.scale),
          shift: cadd(net[0], cmul(ratio, csub(face.shift, face.net[0])))};
        queue.push(child);
      });
    }
    if (queue.length !== 20) throw new Error('Invalid Dymaxion net');
    const xy = faces.flatMap(f => f.net);
    const left = Math.min(...xy.map(p => p[0]));
    const top = Math.max(...xy.map(p => p[1]));
    const shape = {...template, faces, left, top, width: Math.max(...xy.map(p => p[0])) - left,
      height: top - Math.min(...xy.map(p => p[1]))};
    if (nets.size >= 32) nets.delete(nets.keys().next().value);
    nets.set(mask, shape);
    return shape;
  }

  function icoFlat(face, p) {
    const { h, r, subArea } = icosahedron();
    const cosZ = Math.max(-1, Math.min(1, dot(p, face.centre)));
    const azimuth = Math.atan2(dot(p, face.e2), dot(p, face.e1));
    const sector = Math.round(azimuth / (2 * Math.PI / 3));
    const offset = azimuth - sector * (2 * Math.PI / 3);
    const alpha = Math.min(Math.abs(offset), Math.PI / 3);
    const area = alpha + Math.acos(Math.max(-1, Math.min(1, Math.cos(h) * Math.sin(alpha)))) - Math.PI / 2;
    const alphaFlat = Math.atan(SQRT3 * area / subArea);
    const edgeZ = Math.atan(Math.tan(h) / Math.cos(alpha));
    const rho = r / Math.cos(alphaFlat) * Math.sqrt(Math.max(0, 1 - cosZ) / (1 - Math.cos(edgeZ)));
    const theta = sector * (2 * Math.PI / 3) + Math.sign(offset) * alphaFlat;
    return [rho * Math.cos(theta), rho * Math.sin(theta)];
  }

  function icoUnflat(face, flat) {
    const { h, r, subArea } = icosahedron();
    const rho = Math.hypot(flat[0], flat[1]);
    const theta = Math.atan2(flat[1], flat[0]);
    const sector = Math.round(theta / (2 * Math.PI / 3));
    const offset = theta - sector * (2 * Math.PI / 3);
    const alphaFlat = Math.min(Math.abs(offset), Math.PI / 3);
    const target = subArea * Math.tan(alphaFlat) / SQRT3;
    const cosH = Math.cos(h);
    let alpha = alphaFlat;
    for (let i = 0; i < 12; i += 1) {
      const sinA = Math.sin(alpha);
      const value = alpha + Math.acos(Math.max(-1, Math.min(1, cosH * sinA))) - Math.PI / 2 - target;
      let slope = 1 - cosH * Math.cos(alpha) / Math.sqrt(Math.max(1 - (cosH * sinA) ** 2, 1e-15));
      if (Math.abs(slope) < 1e-12) slope = 1e-12;
      alpha = Math.max(0, Math.min(Math.PI / 3, alpha - value / slope));
    }
    const edgeZ = Math.atan(Math.tan(h) / Math.cos(alpha));
    const edgeRho = r / Math.cos(alphaFlat);
    const z = Math.acos(Math.max(-1, Math.min(1, 1 - (rho / edgeRho) ** 2 * (1 - Math.cos(edgeZ)))));
    const azimuth = sector * (2 * Math.PI / 3) + Math.sign(offset) * alpha;
    const direction = add(scaled(face.e1, Math.cos(azimuth)), scaled(face.e2, Math.sin(azimuth)));
    return add(scaled(face.centre, Math.cos(z)), scaled(direction, Math.sin(z)));
  }

  /* The icosahedron face a (turned) unit vector is drawn on: the nearest
     centre, ties within FACE_TIE of it to the lowest number
     (world/icosahedral.py face_of). */
  function icoFace(p) {
    const closeness = icosahedron().faces.map(face => dot(p, face.centre));
    const best = Math.max(...closeness);
    return closeness.findIndex(d => d >= best - FACE_TIE);
  }

  function icoForward(lonDeg, latDeg, rotation = null, id) {
    const { faces, left, top, width, height } = icosahedron(id);
    const p = rotation ? turnPoint(rotation, cartesianOf(lonDeg, latDeg)) : cartesianOf(lonDeg, latDeg);
    const face = faces[icoFace(p)];
    const [x, y] = cadd(cmul(face.scale, icoFlat(face, p)), face.shift);
    return { x: (x - left) / width, y: (top - y) / height };
  }

  function icoInverse(fx, fy, rotation = null, id) {
    const { faces, left, top, width, height } = icosahedron(id);
    const x = left + fx * width;
    const y = top - fy * height;
    const face = faces.find(f => inConvex(x, y, f.net));
    if (!face) return null;
    const flat = icoUnflat(face, cdiv(csub([x, y], face.shift), face.scale));
    const p = rotation ? unturnPoint(rotation, flat) : flat;
    return { lon: Math.atan2(p[1], p[0]) * 180 / Math.PI, lat: Math.asin(Math.max(-1, Math.min(1, p[2]))) * 180 / Math.PI };
  }

  /* Which face of a butterfly or the icosahedron a point is drawn on, as
     the forward formulas choose it; -1 on every other sheet. */
  function faceOf(id, lonDeg, latDeg) {
    const projection = base(normalise(id));
    // Read as toFraction reads them, so a point on a face's edge (the date
    // line itself) is given the face it is drawn on.
    const lon = ((Number(lonDeg) + 180) % 360 + 360) % 360 - 180;
    const p = cartesianOf(lon, Math.max(-90, Math.min(90, Number(latDeg))));
    if (projection === 'cahill' || projection === 'waterman') return butterflyFace(butterfly(projection), p);
    if (!isIco(projection)) return -1;
    const rotation = rotationOf(id);
    return icoFace(rotation ? turnPoint(rotation, p) : p);
  }

  /* Which faces meet along an edge on the sheet: two faces whose outlines
     share two corners (world/polyhedral.py joined_faces). */
  const JOINED = {};
  function joinedFaces(projection) {
    if (JOINED[projection]) return JOINED[projection];
    const shapes = isIco(projection)
      ? icosahedron(projection).faces.map(face => face.net)
      : butterfly(projection).faces.map(face => face.outline);
    const joined = shapes.map((_a, i) => shapes.map((_b, j) => i === j));
    for (let i = 0; i < shapes.length; i += 1) {
      for (let j = i + 1; j < shapes.length; j += 1) {
        const shared = shapes[i].filter(([ax, ay]) => shapes[j].some(([bx, by]) => Math.hypot(ax - bx, ay - by) < 1e-9));
        if (shared.length >= 2) { joined[i][j] = true; joined[j][i] = true; }
      }
    }
    JOINED[projection] = joined;
    return joined;
  }

  /* Whether a step between two points crosses a cut of the sheet, so a
     line drawn between them would run over the sky between the lobes:
     from one face of a butterfly or the icosahedron to a face it does not
     meet there, however narrow the gap (world/presentation.py
     crosses_cut). Other sheets report none; their callers cut the date
     line and the double disk's rim themselves. */
  const POLYHEDRAL = new Set(['cahill', 'waterman', 'icosahedron', 'dymaxion']);
  /* A flat sheet's seam is the meridian opposite its middle: a step across
     it the short way round, and the step parted there, each end on its own
     edge (world/presentation.py crosses_cut). */
  function crossesSeam(meridian, lonA, lonB) {
    const start = foldLongitude(Number(lonA) - meridian);
    const end = start + foldLongitude(Number(lonB) - Number(lonA));
    return end < -180 || end >= 180;
  }
  function seamSplit(meridian, lonA, latA, lonB, latB) {
    if (!crossesSeam(meridian, lonA, lonB)) return [];
    const start = foldLongitude(Number(lonA) - meridian);
    const span = foldLongitude(Number(lonB) - Number(lonA));
    const edge = start + span >= 180 ? 180 : -180;
    const t = span ? (edge - start) / span : 0;
    const lat = Number(latA) + (Number(latB) - Number(latA)) * t;
    const inside = edge - Math.sign(edge) * SEAM_INSET;
    return [[{ lon: foldLongitude(inside + meridian), lat }, { lon: foldLongitude(-inside + meridian), lat }]];
  }
  /* Geographic rectangles are enough for the Goode lobes and an
     equatorial orthographic hemisphere. Clip before applying the warp. */
  function atlasBoxes(id) {
    if (id === 'goode-homolosine') return GOODE_LOBES;
    if (id === 'orthographic') return ORTHOGRAPHIC_BOX;
    return ATLAS_WORLD_BOX;
  }

  function atlasPoint(id, lon, lat, box) {
    const { x, y } = ATLAS_EXTENTS[id];
    const [px, py] = atlasForward(id, radians(lon), radians(lat), box);
    return [(px / x + 1) / 2, (1 - py / y) / 2];
  }

  function pointAlong(a, b, t) {
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
  }

  function atlasEdges(box) {
    return [[0, box[0], 1], [0, box[1], -1], [1, box[2], 1], [1, box[3], -1]];
  }

  function clipAtlasStep(a, b, box) {
    let start = 0;
    let end = 1;
    for (const [axis, edge, sign] of atlasEdges(box)) {
      const da = (a[axis] - edge) * sign;
      const db = (b[axis] - edge) * sign;
      if (da < 0 && db < 0) return null;
      if (da < 0) start = Math.max(start, da / (da - db));
      if (db < 0) end = Math.min(end, da / (da - db));
    }
    return start < end ? [start, end] : null;
  }

  function atlasStepWindows(id, a, b) {
    const pieces = [];
    const first = Math.floor((Math.min(a[0], b[0]) + 180) / 360);
    const last = Math.floor((Math.max(a[0], b[0]) + 180) / 360);
    for (let k = first; k <= last; k += 1) {
      for (const box of atlasBoxes(id)) {
        if (box[3] === 0 && a[1] >= 0 && b[1] >= 0) continue;
        const local = ([lon, lat]) => [lon - 360 * k, lat];
        const span = clipAtlasStep(local(a), local(b), box);
        if (span) pieces.push({ span, box, k });
      }
    }
    return pieces.sort((a, b) => a.span[0] - b.span[0]);
  }

  /* Geographic run endpoints remain just inside the clipped lobe, so the
     ordinary point projector can draw either copy of an interrupted edge. */
  function atlasRunPoint(a, b, t, { box, k }, meridian) {
    const [lon, lat] = pointAlong(a, b, t);
    const [west, east, , north] = box;
    const inset = east === 90 ? 0 : SEAM_INSET;
    const local = Math.max(west + inset, Math.min(east - inset, lon - 360 * k));
    return { lon: foldLongitude(local + meridian), lat: north === 0 ? Math.min(lat, -1e-10) : lat };
  }

  function atlasLineRuns(id, points, step, meridian) {
    const runs = [];
    let previous = null;
    let run = [];
    let lastPiece = null;
    const close = () => {
      if (run.length > 1) runs.push(run);
      run = [];
      lastPiece = null;
    };
    for (const point of points || []) {
      const lon = Number(point?.[0]);
      const lat = Number(point?.[1]);
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) {
        close();
        previous = null;
        continue;
      }
      const local = foldLongitude(lon - meridian);
      if (previous) {
        const next = [previous[0] + foldLongitude(local - previous[0]), lat];
        const pieces = atlasStepWindows(id, previous, next);
        for (const piece of pieces) {
          const [start, end] = piece.span;
          if (!lastPiece || start > 0 || lastPiece.box !== piece.box || lastPiece.k !== piece.k) {
            close();
            run.push(atlasRunPoint(previous, next, start, piece, meridian));
          }
          const a = pointAlong(previous, next, start);
          const b = pointAlong(previous, next, end);
          const count = Math.max(1, Math.ceil(Math.max(Math.abs(b[0] - a[0]), Math.abs(b[1] - a[1])) / step));
          for (let i = 1; i <= count; i += 1) {
            run.push(atlasRunPoint(previous, next, start + (end - start) * i / count, piece, meridian));
          }
          lastPiece = piece;
          if (end < 1) close();
        }
        if (!pieces.length) close();
        previous = next;
      } else {
        previous = [local, lat];
      }
    }
    close();
    return runs;
  }

  function atlasRing(id, ring, step, meridian) {
    const points = [];
    for (const point of ring || []) {
      const lon = Number(point?.[0]);
      const lat = Number(point?.[1]);
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
      const prev = points.at(-1)?.[0] ?? 0;
      points.push([prev + foldLongitude(lon - meridian - prev), lat]);
    }
    if (points.length < 3) return [];
    const longs = points.map(point => point[0]);
    const first = Math.floor((Math.min(...longs) + 180) / 360);
    const last = Math.floor((Math.max(...longs) + 180) / 360);
    const pieces = [];
    for (let k = first; k <= last; k += 1) {
      for (const box of atlasBoxes(id)) {
        let kept = points.map(([lon, lat]) => [lon - 360 * k, lat]);
        for (const [axis, edge, sign] of atlasEdges(box)) {
          const input = kept;
          kept = [];
          for (let i = 0; i < input.length; i += 1) {
            const a = input[i];
            const b = input[(i + 1) % input.length];
            const da = (a[axis] - edge) * sign;
            const db = (b[axis] - edge) * sign;
            if (da >= 0) kept.push(a);
            if ((da >= 0) !== (db >= 0)) kept.push(pointAlong(a, b, da / (da - db)));
          }
          if (kept.length < 3) break;
        }
        if (kept.length >= 3) pieces.push(atlasRingPoints(id, kept, step, box));
      }
    }
    return pieces;
  }

  function atlasRingPoints(id, ring, step, box) {
    return ring.flatMap((a, index) => {
      const b = ring[(index + 1) % ring.length];
      const count = Math.max(1, Math.ceil(Math.hypot(a[0] - b[0], a[1] - b[1]) / step));
      return Array.from({ length: count }, (_, i) => {
        const [lon, lat] = pointAlong(a, b, i / count);
        return atlasPoint(id, lon, lat, box);
      });
    });
  }

  function atlasTears(id, meridian, lonA, latA, lonB, latB) {
    const a = foldLongitude(lonA - meridian);
    const b = foldLongitude(lonB - meridian);
    if (id === 'orthographic') return Math.abs(a) > 90 || Math.abs(b) > 90;
    if (Math.abs(a - b) > 180) return true;
    if (id !== 'goode-homolosine') return false;
    if ((latA >= 0) === (latB >= 0)) return lobeIndex(a, latA) !== lobeIndex(b, latB);
    const equator = a + (b - a) * latA / (latA - latB);
    return lobeIndex(a, latA) !== lobeIndex(equator, latA)
      || lobeIndex(b, latB) !== lobeIndex(equator, latB);
  }

  function tears(id, lonA, latA, lonB, latB) {
    const projection = base(normalise(id));
    const meridian = meridianOf(id);
    if (ATLAS_EXTENTS[projection]) return atlasTears(projection, meridian, lonA, latA, lonB, latB);
    if (meridian) return crossesSeam(meridian, lonA, lonB);
    if (!POLYHEDRAL.has(projection)) return false;
    const a = faceOf(id, lonA, latA);
    const b = faceOf(id, lonB, latB);
    if (a === b) return false;
    return a < 0 || b < 0 || !joinedFaces(isDymaxion(id) ? layoutKey(id) : projection)[a][b];
  }

  /* Where a step parts at the sheet's cuts: for each cut it crosses, the
     last point before it and the first after (degrees, along the step's
     straight run in longitude and latitude, the short way round), so a
     sparse line is drawn up to each lobe's edge rather than stopping a
     whole step short. Empty when the step stays in one piece. */
  function splitStep(id, lonA, latA, lonB, latB) {
    const out = [];
    const meridian = meridianOf(id);
    const projection = base(id);
    if (ATLAS_EXTENTS[projection]) {
      const a = [foldLongitude(lonA - meridian), latA];
      const b = [a[0] + foldLongitude(lonB - lonA), latB];
      const pieces = atlasStepWindows(projection, a, b);
      return pieces.slice(1).map((piece, i) => [
        atlasRunPoint(a, b, pieces[i].span[1], pieces[i], meridian),
        atlasRunPoint(a, b, piece.span[0], piece, meridian),
      ]);
    }
    if (meridian) return seamSplit(meridian, lonA, latA, lonB, latB);
    if (!POLYHEDRAL.has(base(normalise(id)))) return out;
    const span = ((Number(lonB) - Number(lonA) + 540) % 360) - 180;
    const at = t => ({ lon: Number(lonA) + span * t, lat: Number(latA) + (Number(latB) - Number(latA)) * t });
    const STEPS = 16;
    for (let k = 1; k <= STEPS; k += 1) {
      let low = (k - 1) / STEPS;
      let high = k / STEPS;
      const start = at(low);
      const end = at(high);
      if (!tears(id, start.lon, start.lat, end.lon, end.lat)) continue;
      for (let i = 0; i < 24; i += 1) {
        const middle = (low + high) / 2;
        const point = at(middle);
        if (tears(id, start.lon, start.lat, point.lon, point.lat)) high = middle;
        else low = middle;
      }
      // Within FACE_TIE of a pole the tie rule can give the points either
      // side of the cut to a third face; carry each back onto the face its
      // side of the step is on, or a line would run from that face's tip.
      const faceAt = t => faceOf(id, at(t).lon, at(t).lat);
      const from = faceOf(id, start.lon, start.lat);
      const onward = faceOf(id, end.lon, end.lat);
      for (let reach = high - low; low > (k - 1) / STEPS && faceAt(low) !== from; reach *= 2) {
        low = Math.max((k - 1) / STEPS, high - reach * 2);
      }
      for (let reach = high - low; high < k / STEPS && faceAt(high) !== onward; reach *= 2) {
        high = Math.min(k / STEPS, low + reach * 2);
      }
      out.push([at(low), at(high)]);
    }
    return out;
  }

  /* A line in degrees as the runs it is drawn in: walked in steps of at
     most `step` degrees (the short way round) and parted at every cut of a
     butterfly or the icosahedron, or at the seam of a flat sheet about
     another meridian (its id's, or `seam`), each part carried to its edge.
     Points are [lon, lat]; runs are lists of {lon, lat}, wrapped. Other
     sheets' callers still break at the date line and on jumps. */
  function lineRuns(id, points, step = 2, seam = null) {
    const flat = MERIDIAN_BASES.includes(base(id));
    const meridian = flat ? (seam === null ? meridianOf(id) : foldLongitude(Number(seam) || 0)) : 0;
    if (ATLAS_EXTENTS[base(id)]) return atlasLineRuns(base(id), points, step, meridian);
    if (meridian) id = base(id);
    const cut = (a, b) => (meridian ? crossesSeam(meridian, a.lon, b.lon) : tears(id, a.lon, a.lat, b.lon, b.lat));
    const split = (a, b) => (meridian ? seamSplit(meridian, a.lon, a.lat, b.lon, b.lat)
      : splitStep(id, a.lon, a.lat, b.lon, b.lat));
    const faceted = POLYHEDRAL.has(base(normalise(id))) || Boolean(meridian);
    const wrap = lon => ((lon + 180) % 360 + 360) % 360 - 180;
    const runs = [];
    let run = [];
    let last = null;
    const close = () => {
      if (run.length > 1) runs.push(run);
      run = [];
    };
    for (const point of points || []) {
      const lon = Number(point?.[0]);
      const lat = Number(point?.[1]);
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) {
        close();
        last = null;
        continue;
      }
      const walked = [];
      if (last) {
        const span = ((lon - last.lon + 540) % 360) - 180;
        const count = Math.min(180, Math.ceil(Math.max(Math.abs(span), Math.abs(lat - last.lat)) / step));
        for (let k = 1; k < count; k += 1) {
          walked.push({ lon: wrap(last.lon + span * k / count), lat: last.lat + (lat - last.lat) * k / count });
        }
      }
      walked.push({ lon: wrap(lon), lat });
      for (const next of walked) {
        if (faceted && last && (faceOf(id, last.lon, last.lat) !== faceOf(id, next.lon, next.lat)
          || cut(last, next))) {
          for (const [before, after] of split(last, next)) {
            run.push({ lon: wrap(before.lon), lat: before.lat });
            close();
            run = [{ lon: wrap(after.lon), lat: after.lat }];
          }
        }
        run.push(next);
        last = next;
      }
    }
    close();
    if (!faceted) return runs;
    // Where the tie rule gives a point on an edge or at a pole to a face
    // other than its neighbour's (a crossing found within FACE_TIE of a
    // pole), part the run there too: no run keeps a step that tears.
    return runs.flatMap(whole => {
      const parts = [[whole[0]]];
      for (let i = 1; i < whole.length; i += 1) {
        const a = whole[i - 1];
        const b = whole[i];
        if (cut(a, b)) parts.push([]);
        parts[parts.length - 1].push(b);
      }
      return parts.filter(part => part.length > 1);
    });
  }

  /* Each face of a butterfly or the icosahedron as the sphere sees it:
     the planes through the centre that bound it (inside where the dot is
     not negative) and how a point of the solid's frame on it is drawn, in
     sheet fractions. Null on every other sheet. */
  const SOLID_FACES = {};
  function solidFaces(projection) {
    if (SOLID_FACES[projection]) return SOLID_FACES[projection];
    let faces = null;
    if (isIco(projection)) {
      const {left, top, width, height} = icosahedron(projection);
      faces = icosahedron(projection).faces.map(face => {
        const normals = face.corners.map((a, i) => {
          let n = cross(a, face.corners[(i + 1) % face.corners.length]);
          if (dot(n, face.centre) < 0) n = scaled(n, -1);
          return unit(n);
        });
        const draw = p => {
          const [x, y] = cadd(cmul(face.scale, icoFlat(face, p)), face.shift);
          return [(x - left) / width, (top - y) / height];
        };
        return { planes: [face.centre, ...normals], draw };
      });
    } else if (projection === 'cahill' || projection === 'waterman') {
      const shape = butterfly(projection);
      faces = shape.faces.map(face => ({
        planes: [face.centre, ...face.normals],
        draw: p => {
          const [x, y] = face.place(face.plane(p));
          return [(x - shape.xMin) / (shape.xMax - shape.xMin), (shape.yMax - y) / (shape.yMax - shape.yMin)];
        },
      }));
    }
    SOLID_FACES[projection] = faces;
    return faces;
  }

  /* A filled area's ring in degrees as the pieces it is drawn in on a
     butterfly or the icosahedron: the ring walked in short steps, then
     clipped on the sphere to each face it reaches and drawn through that
     face alone, so an area over a cut is filled up to each lobe's edge and
     never as one ring spanning the gap. Each piece is a closed list of
     [x, y] sheet fractions. Null on every other sheet, whose callers draw
     the ring as it is. */
  function ringPieces(id, ring, step = 1) {
    const projection = base(normalise(id));
    if (ATLAS_EXTENTS[projection]) return atlasRing(projection, ring, step, meridianOf(id));
    const faces = solidFaces(isDymaxion(id) ? layoutKey(id) : projection);
    if (!faces) return null;
    const rotation = rotationOf(id);
    const points = [];
    const corners = (ring || []).map(point => [Number(point?.[0]), Number(point?.[1])])
      .filter(([lon, lat]) => Number.isFinite(lon) && Number.isFinite(lat));
    corners.forEach(([lon, lat], index) => {
      const [nextLon, nextLat] = corners[(index + 1) % corners.length];
      const span = ((nextLon - lon + 540) % 360) - 180;
      const count = Math.max(1, Math.min(360, Math.ceil(Math.max(Math.abs(span), Math.abs(nextLat - lat)) / step)));
      for (let k = 0; k < count; k += 1) {
        const p = cartesianOf(lon + span * k / count, Math.max(-90, Math.min(90, lat + (nextLat - lat) * k / count)));
        points.push(rotation ? turnPoint(rotation, p) : p);
      }
    });
    if (points.length < 3) return [];
    const pieces = [];
    for (const face of faces) {
      // Wholly beyond one of its planes: nowhere on this face.
      if (face.planes.some(n => points.every(p => dot(n, p) < 0))) continue;
      let kept = points;
      for (const n of face.planes) {
        const input = kept;
        kept = [];
        for (let i = 0; i < input.length; i += 1) {
          const a = input[i];
          const b = input[(i + 1) % input.length];
          const da = dot(n, a);
          const db = dot(n, b);
          if (da >= 0) kept.push(a);
          if ((da >= 0) !== (db >= 0)) {
            const t = da / (da - db);
            kept.push(unit(add(a, scaled(add(b, scaled(a, -1)), t))));
          }
        }
        if (kept.length < 3) break;
      }
      if (kept.length >= 3) pieces.push(kept.map(face.draw));
    }
    return pieces;
  }

  /* A polyhedral sheet's faces, in sheet fractions, for clipping. */
  function outlines(id) {
    const projection = base(id);
    if (projection === 'orthographic') {
      return [Array.from({ length: 360 }, (_, i) => [(1 + Math.cos(radians(i))) / 2,
        (1 + Math.sin(radians(i))) / 2])];
    }
    if (ATLAS_EXTENTS[projection]) {
      return atlasBoxes(projection).map(box => {
        const [west, east, south, north] = box;
        return atlasRingPoints(projection, [[west, south], [west, north], [east, north], [east, south]], 1, box);
      });
    }
    if (isIco(projection)) {
      const {left, top, width, height} = icosahedron(id);
      return icosahedron(id).faces.map(face => face.net.map(([x, y]) => [
        (x - left) / width, (top - y) / height]));
    }
    if (projection !== 'cahill' && projection !== 'waterman') return null;
    const shape = butterfly(projection);
    return shape.faces.map(face => face.outline.map(([x, y]) => [
      (x - shape.xMin) / (shape.xMax - shape.xMin), (shape.yMax - y) / (shape.yMax - shape.yMin)]));
  }

  function extent(id) {
    if (ATLAS_EXTENTS[id]) return ATLAS_EXTENTS[id];
    if (id === 'equal-earth') return equalEarthExtent();
    if (id === 'mollweide') return { x: 2 * SQRT2, y: SQRT2 };
    if (id === 'gott') return { x: 2, y: 1 };
    if (id === 'mercator') return { x: Math.PI, y: MERCATOR_Y };
    if (id === 'web-mercator') return { x: Math.PI, y: Math.PI };
    return { x: 0.8487 * Math.PI, y: 1.3523 };
  }

  /* Forward: degrees to sheet fractions. */
  function toFraction(id, lonDeg, latDeg) {
    const meridian = meridianOf(id);
    if (meridian) return toFraction(base(id), Number(lonDeg) - meridian, latDeg);
    if (isTurned(id) || isDymaxion(id)) {
      let turnedLon = Number(lonDeg);
      turnedLon = ((turnedLon + 180) % 360 + 360) % 360 - 180;
      return icoForward(turnedLon, Math.max(-90, Math.min(90, Number(latDeg))), rotationOf(id), id);
    }
    const projection = normalise(id);
    let lon = Number(lonDeg);
    lon = ((lon + 180) % 360 + 360) % 360 - 180;
    const lat = Math.max(-90, Math.min(90, Number(latDeg)));
    if (projection === 'equirectangular') {
      return { x: (lon + 180) / 360, y: (90 - lat) / 180 };
    }
    if (projection === 'cahill' || projection === 'waterman') return butterflyForward(projection, lon, lat);
    if (projection === 'icosahedron') return icoForward(lon, lat);
    const lonR = lon * Math.PI / 180;
    const latR = lat * Math.PI / 180;
    let x;
    let y;
    if (ATLAS_EXTENTS[projection]) {
      [x, y] = atlasForward(projection, lonR, latR);
    } else if (projection === 'equal-earth') {
      const [a1, a2, a3, a4] = EQUAL_EARTH;
      const theta = Math.asin(SQRT3 / 2 * Math.sin(latR));
      const t2 = theta * theta;
      const t6 = t2 * t2 * t2;
      x = 2 * SQRT3 * lonR * Math.cos(theta)
        / (3 * (a1 + 3 * a2 * t2 + t6 * (7 * a3 + 9 * a4 * t2)));
      y = theta * (a1 + a2 * t2 + t6 * (a3 + a4 * t2));
    } else if (projection === 'mollweide') {
      let theta = latR;
      const target = Math.PI * Math.sin(latR);
      for (let i = 0; i < 12; i += 1) {
        theta -= (2 * theta + Math.sin(2 * theta) - target) / (2 + 2 * Math.cos(2 * theta) + 1e-12);
      }
      x = 2 * SQRT2 / Math.PI * lonR * Math.cos(theta);
      y = SQRT2 * Math.sin(theta);
    } else if (projection === 'mercator' || projection === 'web-mercator') {
      // Mercator sends the poles to infinity, so latitude is clamped to the
      // cap: an overlay beyond it is drawn on the sheet's own edge.
      const cap = projection === 'mercator' ? MERCATOR_MAX_LAT : WEB_MERCATOR_MAX_LAT;
      const capped = Math.max(-cap, Math.min(cap, lat)) * Math.PI / 180;
      x = lonR;
      y = Math.log(Math.tan(Math.PI / 4 + capped / 2));
    } else if (projection === 'gott') {
      // Unit disks centred at x = -1 (north) and x = +1 (south, mirrored
      // so the faces meet when folded). Radius is colatitude; the prime
      // meridian lies along the sheet's horizontal midline.
      const north = latR >= 0;
      const r = 1 - Math.abs(latR) / (Math.PI / 2);
      x = north ? -1 + r * Math.cos(lonR) : 1 - r * Math.cos(lonR);
      y = r * Math.sin(lonR);
    } else {
      const absLat = Math.abs(lat);
      x = 0.8487 * interp(absLat, ROBINSON_LATITUDES, ROBINSON_X) * lonR;
      y = 1.3523 * interp(absLat, ROBINSON_LATITUDES, ROBINSON_Y) * Math.sign(lat);
    }
    const bounds = extent(projection);
    return { x: (x / bounds.x + 1) / 2, y: (1 - y / bounds.y) / 2 };
  }

  /* Inverse: sheet fractions to degrees, or null off the world. */
  function fromFraction(id, fx, fy) {
    const meridian = meridianOf(id);
    if (meridian) {
      const point = fromFraction(base(id), fx, fy);
      return point ? { lon: foldLongitude(point.lon + meridian), lat: point.lat } : point;
    }
    const projection = normalise(id);
    const px = Number(fx);
    const py = Number(fy);
    if (!Number.isFinite(px) || !Number.isFinite(py)) return null;
    if (isTurned(projection) || isDymaxion(projection)) return icoInverse(px, py, rotationOf(projection), projection);
    if (projection === 'equirectangular') {
      if (px < 0 || px > 1 || py < 0 || py > 1) return null;
      return { lon: px * 360 - 180, lat: 90 - py * 180 };
    }
    if (projection === 'cahill' || projection === 'waterman') return butterflyInverse(projection, px, py);
    if (projection === 'icosahedron') return icoInverse(px, py);
    const bounds = extent(projection);
    const x = (px * 2 - 1) * bounds.x;
    const y = (1 - py * 2) * bounds.y;
    if (ATLAS_EXTENTS[projection]) {
      const point = atlasInverse(projection, x, y);
      return point ? { lon: point[0] * 180 / Math.PI, lat: point[1] * 180 / Math.PI } : null;
    }
    let lon;
    let lat;
    if (projection === 'equal-earth') {
      const [a1, a2, a3, a4] = EQUAL_EARTH;
      let theta = Math.max(-Math.PI / 3, Math.min(Math.PI / 3, y / a1));
      for (let i = 0; i < 10; i += 1) {
        const t2 = theta * theta;
        const value = theta * (a1 + a2 * t2 + t2 * t2 * t2 * (a3 + a4 * t2));
        const derivative = a1 + 3 * a2 * t2 + t2 * t2 * t2 * (7 * a3 + 9 * a4 * t2);
        theta -= (value - y) / derivative;
      }
      const sinLat = 2 * Math.sin(theta) / SQRT3;
      if (Math.abs(sinLat) > 1.000001) return null;
      lat = Math.asin(Math.max(-1, Math.min(1, sinLat)));
      const t2 = theta * theta;
      const polynomial = a1 + 3 * a2 * t2 + t2 * t2 * t2 * (7 * a3 + 9 * a4 * t2);
      lon = x * 3 * polynomial / (2 * SQRT3 * Math.cos(theta));
    } else if (projection === 'mollweide') {
      const ratio = y / SQRT2;
      if (Math.abs(ratio) > 1) return null;
      const theta = Math.asin(ratio);
      lat = Math.asin(Math.max(-1, Math.min(1, (2 * theta + Math.sin(2 * theta)) / Math.PI)));
      const cosTheta = Math.cos(theta);
      lon = cosTheta > 1e-9 ? Math.PI * x / (2 * SQRT2 * cosTheta) : 0;
    } else if (projection === 'mercator' || projection === 'web-mercator') {
      // The sheet is all world: Mercator has no sky around it, only the
      // polar caps it never drew.
      lat = Math.atan(Math.sinh(y));
      lon = x;
    } else if (projection === 'gott') {
      const north = x < 0;
      const dx = north ? x + 1 : 1 - x;
      const r = Math.hypot(dx, y);
      if (r > 1 + 1e-9) return null;
      lat = (1 - Math.min(r, 1)) * (Math.PI / 2) * (north ? 1 : -1);
      lon = Math.atan2(y, dx);
    } else {
      const ratio = Math.abs(y) / 1.3523;
      if (ratio > 1) return null;
      const latDeg = interp(ratio, ROBINSON_Y, ROBINSON_LATITUDES);
      const coefficient = interp(latDeg, ROBINSON_LATITUDES, ROBINSON_X);
      lon = x / (0.8487 * coefficient);
      lat = latDeg * Math.PI / 180 * Math.sign(y || 1);
    }
    if (Math.abs(lon) > Math.PI + 1e-9) return null;
    return { lon: lon * 180 / Math.PI, lat: lat * 180 / Math.PI };
  }

  /* The projection the open sheet is drawn in: set by the catalogue when a
     view is shown, read by every overlay and pointer conversion. */
  let active = 'equirectangular';
  /* Which longitude sits at the middle of the sheet. A world map is a
     cylinder cut open somewhere, and where it is cut is a choice, not a
     fact: a continent that straddles the cut is drawn in two halves at
     opposite edges and cannot be looked at. Turning the cylinder moves the
     cut. Every overlay already asks this module where a degree lands, so
     they all turn with it. */
  let centre = 0;
  /* A doughnut planet's sheet wraps north to south too (its top and bottom
     edges are the inner equator), so it can also be turned that way: the
     frame latitude at the middle of the sheet. Zero on every other sheet. */
  let centreLat = 0;

  function wrapLongitude(value) {
    const lon = Number(value) || 0;
    return ((lon + 180) % 360 + 360) % 360 - 180;
  }
  /* Frame latitude folded into [-90, 90): the sheet's top edge and its
     bottom edge are one line on a doughnut. */
  function wrapLatitude(value) {
    const lat = Number(value) || 0;
    return ((lat + 90) % 180 + 180) % 180 - 90;
  }
  /* Whether a step crosses the shown top and bottom edge of a sheet turned
     north to south, taken the short way round. */
  function crossesRow(latA, latB) {
    if (!centreLat) return false;
    const start = wrapLatitude(Number(latA) - centreLat);
    const end = start + wrapLatitude(Number(latB) - Number(latA));
    return end < -90 || end >= 90;
  }
  function rowSplit(lonA, latA, lonB, latB) {
    if (!crossesRow(latA, latB)) return [];
    const start = wrapLatitude(Number(latA) - centreLat);
    const span = wrapLatitude(Number(latB) - Number(latA));
    const edge = start + span >= 90 ? 90 : -90;
    const t = span ? (edge - start) / span : 0;
    const lonSpan = foldLongitude(Number(lonB) - Number(lonA));
    const lon = foldLongitude(Number(lonA) + lonSpan * t);
    const inside = edge - Math.sign(edge) * SEAM_INSET;
    return [[{ lon, lat: wrapLatitude(inside + centreLat) }, { lon, lat: wrapLatitude(-inside + centreLat) }]];
  }

  function setActive(id) {
    const next = normalise(id);
    if (next !== active) {
      // A different lens is a different view of the world, and it opens the
      // way the world was made. A turn made on one projection is not a turn
      // anybody asked for on another -- and carrying it across left the
      // picture at one meridian and every marker on it at another.
      active = next;
      centre = 0;
      centreLat = 0;
      // Overlays drawn in degrees (the map grid) redraw in the new lens even
      // when no new picture arrives to tell them.
      const doc = typeof document !== 'undefined' ? document : null;
      if (doc?.dispatchEvent && typeof CustomEvent === 'function') {
        doc.dispatchEvent(new CustomEvent('cartovox:projection-changed', { detail: { id: next } }));
      }
    }
    return active;
  }
  function activeId() { return active; }
  function setCentre(lon) { centre = wrapLongitude(lon); return centre; }
  function centreLongitude() { return centre; }
  function setCentreLatitude(lat) { centreLat = wrapLatitude(lat); return centreLat; }
  function centreLatitude() { return centreLat; }
  const shiftLat = lat => (centreLat ? wrapLatitude(Number(lat) - centreLat) : lat);
  /* Only an equirectangular sheet tiles when turned: its edges are one
     meridian. Shaped sheets are redrawn by the server. */
  function canTurn() { return base(active) === 'equirectangular'; }
  /* The idle map HUD, with the turn named only when there is one. Turning
     is a tool, so the resting map must not promise a gesture that is off. */
  function turnHint(text) {
    if (!centre) return text;
    const degrees = Math.round(Math.abs(centre));
    return `${degrees}°${centre > 0 ? 'E' : 'W'} at the centre · ${text}`;
  }
  function isActive() { return active !== 'equirectangular' || centre !== 0 || centreLat !== 0; }
  /* The meridian at the middle of the flat sheet on screen, turn included;
     0 on sheets not cut at a meridian. */
  function activeMeridian() {
    if (!MERIDIAN_BASES.includes(base(active))) return 0;
    return foldLongitude(meridianOf(active) + centre);
  }
  function activeToFraction(lon, lat) {
    return toFraction(active, Number(lon) - centre, shiftLat(lat));
  }
  function activeOutlines() { return outlines(active); }
  function activeTears(lonA, latA, lonB, latB) {
    if (crossesRow(latA, latB)) return true;
    const seam = activeMeridian();
    if (ATLAS_EXTENTS[base(active)]) return atlasTears(base(active), seam, lonA, latA, lonB, latB);
    if (seam) return crossesSeam(seam, lonA, lonB);
    return tears(active, Number(lonA) - centre, latA, Number(lonB) - centre, latB);
  }
  function activeSplitStep(lonA, latA, lonB, latB) {
    if (crossesRow(latA, latB)) return rowSplit(lonA, latA, lonB, latB);
    const seam = activeMeridian();
    if (ATLAS_EXTENTS[base(active)]) return splitStep(meridianId(active, seam), lonA, latA, lonB, latB);
    if (seam) {
      return seamSplit(seam, lonA, latA, lonB, latB)
        .map(pair => pair.map(point => ({ lon: wrapLongitude(point.lon), lat: point.lat })));
    }
    return splitStep(active, Number(lonA) - centre, latA, Number(lonB) - centre, latB)
      .map(pair => pair.map(point => ({ lon: wrapLongitude(point.lon + centre), lat: point.lat })));
  }
  /* Runs parted where they cross a north-south turned sheet's shown edge. */
  function rowRuns(runs) {
    if (!centreLat) return runs;
    return runs.flatMap(whole => {
      const parts = [[whole[0]]];
      for (let i = 1; i < whole.length; i += 1) {
        const a = whole[i - 1];
        const b = whole[i];
        for (const [before, after] of rowSplit(a.lon, a.lat, b.lon, b.lat)) {
          parts[parts.length - 1].push(before);
          parts.push([after]);
        }
        parts[parts.length - 1].push(b);
      }
      return parts.filter(part => part.length > 1);
    });
  }
  function activeLineRuns(points, step) {
    return rowRuns(shiftedLineRuns(points, step));
  }
  function shiftedLineRuns(points, step) {
    const seam = activeMeridian();
    if (seam || ATLAS_EXTENTS[base(active)]) return lineRuns(base(active), points, step, seam);
    const shifted = (points || []).map(point => [Number(point?.[0]) - centre, Number(point?.[1])]);
    return lineRuns(active, shifted, step)
      .map(run => run.map(point => ({ lon: wrapLongitude(point.lon + centre), lat: point.lat })));
  }
  function activeRingPieces(ring, step) {
    return ringPieces(active, (ring || []).map(point => [Number(point?.[0]) - centre, shiftLat(Number(point?.[1]))]), step);
  }
  function activeFromFraction(fx, fy) {
    const point = fromFraction(active, fx, fy);
    return point ? { lon: wrapLongitude(point.lon + centre),
      lat: centreLat ? wrapLatitude(point.lat + centreLat) : point.lat } : point;
  }
  /* Project a decoded north-up, 2:1 world preview. At any Equal Earth
     latitude longitude is linear, so one scanline can use the shared
     inverse for latitude and the left limb for its horizontal span. */
  function paintEqualEarthPreview(canvas, image) {
    const width = image.naturalWidth;
    const height = image.naturalHeight;
    if (!image.complete || width < 2 || width !== 2 * height) return false;
    const projection = 'equal-earth';
    canvas.width = width;
    canvas.height = Math.round(width / PROJECTIONS[projection].aspect);
    const context = canvas.getContext('2d');
    if (!context) return false;
    context.imageSmoothingQuality = 'high';
    for (let y = 0; y < canvas.height; y += 1) {
      const point = fromFraction(projection, .5, (y + .5) / canvas.height);
      if (!point) continue;
      const left = width * toFraction(projection, -180, point.lat).x;
      const sourceY = Math.min(height - 1, Math.max(0, height * (90 - point.lat) / 180 - .5));
      context.drawImage(image, 0, sourceY, width, 1, left, y, width - 2 * left, 1);
    }
    return true;
  }

  function describe(id) {
    const projection = normalise(id);
    const meridian = meridianOf(projection);
    const shape = isDymaxion(id) ? icosahedron(id) : null;
    return { id: projection, ...PROJECTIONS[base(projection)], ...(shape ? {aspect: shape.width / shape.height} : {}), ...(isTurned(projection) ? { turn: 'fewest-cuts' } : {}),
      ...(meridian ? { central_meridian: meridian } : {}) };
  }

  return {
    fullerNet: FULLER, unfolded,
    PROJECTIONS, IDS, MERIDIAN_BASES, normalise, base, isTurned, toFraction, fromFraction, describe,
    normaliseMeridian, meridianId, meridianOf, activeMeridian,
    setActive, activeId, isActive, activeToFraction, activeFromFraction,
    setCentre, centreLongitude, canTurn, wrapLongitude, turnHint,
    setCentreLatitude, centreLatitude, wrapLatitude,
    outlines, activeOutlines, paintEqualEarthPreview, atlasBoxOnSheet,
    faceOf, tears, splitStep, activeTears, activeSplitStep,
    lineRuns, ringPieces, activeLineRuns, activeRingPieces,
    isAtlasProjection: id => Boolean(ATLAS_EXTENTS[base(id)]),
  };
}));
