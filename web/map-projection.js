/* CartoVox map projection: the lens the whole-world sheets are shown in.

   The simulation grid is equirectangular; a world's presentation may be
   Equal Earth, Robinson, Mollweide, Mercator or the Gott double disk.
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
  /* The Web Mercator latitude cap, the one that makes the sheet square. */
  const MERCATOR_MAX_LAT = Math.atan(Math.sinh(Math.PI)) * 180 / Math.PI;

  const PROJECTIONS = Object.freeze({
    equirectangular: { label: 'Stretched grid (equirectangular)', short: 'Equirectangular', aspect: 2 },
    'equal-earth': { label: 'Equal Earth (natural, areas true)', short: 'Equal Earth', aspect: 2.05458 },
    robinson: { label: 'Robinson (classic atlas look)', short: 'Robinson', aspect: 1.97166 },
    mollweide: { label: 'Mollweide (ellipse, areas true)', short: 'Mollweide', aspect: 2 },
    /* Spherical Web Mercator, the same cap and formula the export uses:
       bearings are straight, the polar caps are off the sheet. */
    mercator: { label: 'Web Mercator (bearings true, poles omitted)', short: 'Mercator', aspect: 1 },
    /* Gott, Goldberg and Vanderbei's double-sided disk: the northern
       hemisphere in the left disk, the southern in the right, each drawn
       azimuthal-equidistant from its pole with the equator as the rim. */
    gott: { label: 'Gott double disk (two hemispheres)', short: 'Two hemispheres', aspect: 2 },
  });
  const IDS = Object.freeze(Object.keys(PROJECTIONS));

  function normalise(value) {
    const key = String(value || 'equirectangular').trim().toLowerCase().replace(/_/g, '-');
    const aliases = { 'plate-carree': 'equirectangular', stretched: 'equirectangular', grid: 'equirectangular', equalearth: 'equal-earth' };
    const resolved = aliases[key] || key;
    return PROJECTIONS[resolved] ? resolved : 'equirectangular';
  }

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

  function extent(id) {
    if (id === 'equal-earth') return equalEarthExtent();
    if (id === 'mollweide') return { x: 2 * SQRT2, y: SQRT2 };
    if (id === 'gott') return { x: 2, y: 1 };
    if (id === 'mercator') return { x: Math.PI, y: Math.PI };
    return { x: 0.8487 * Math.PI, y: 1.3523 };
  }

  /* Forward: degrees to sheet fractions. */
  function toFraction(id, lonDeg, latDeg) {
    const projection = normalise(id);
    let lon = Number(lonDeg);
    lon = ((lon + 180) % 360 + 360) % 360 - 180;
    const lat = Math.max(-90, Math.min(90, Number(latDeg)));
    if (projection === 'equirectangular') {
      return { x: (lon + 180) / 360, y: (90 - lat) / 180 };
    }
    const lonR = lon * Math.PI / 180;
    const latR = lat * Math.PI / 180;
    let x;
    let y;
    if (projection === 'equal-earth') {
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
    } else if (projection === 'mercator') {
      // Mercator sends the poles to infinity, so latitude is clamped to the
      // cap: an overlay beyond it is drawn on the sheet's own edge.
      const capped = Math.max(-MERCATOR_MAX_LAT, Math.min(MERCATOR_MAX_LAT, lat)) * Math.PI / 180;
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
    const projection = normalise(id);
    const px = Number(fx);
    const py = Number(fy);
    if (!Number.isFinite(px) || !Number.isFinite(py)) return null;
    if (projection === 'equirectangular') {
      if (px < 0 || px > 1 || py < 0 || py > 1) return null;
      return { lon: px * 360 - 180, lat: 90 - py * 180 };
    }
    const bounds = extent(projection);
    const x = (px * 2 - 1) * bounds.x;
    const y = (1 - py * 2) * bounds.y;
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
    } else if (projection === 'mercator') {
      // The square is all world: Mercator has no sky around it, only the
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

  function wrapLongitude(value) {
    const lon = Number(value) || 0;
    return ((lon + 180) % 360 + 360) % 360 - 180;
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
    }
    return active;
  }
  function activeId() { return active; }
  function setCentre(lon) { centre = wrapLongitude(lon); return centre; }
  function centreLongitude() { return centre; }
  /* Only a plain equirectangular sheet is a cylinder you can turn: its left
     and right edges are the same meridian, so it tiles. Robinson, Mollweide
     and the double disk have shaped edges and a turned one would tear. */
  function canTurn() { return active === 'equirectangular'; }
  /* The idle map HUD, with the turn named only when there is one. Turning
     is a tool, so the resting map must not promise a gesture that is off. */
  function turnHint(text) {
    if (!centre) return text;
    const degrees = Math.round(Math.abs(centre));
    return `${degrees}°${centre > 0 ? 'E' : 'W'} at the centre · ${text}`;
  }
  function isActive() { return active !== 'equirectangular' || centre !== 0; }
  function activeToFraction(lon, lat) {
    return toFraction(active, Number(lon) - centre, lat);
  }
  function activeFromFraction(fx, fy) {
    const point = fromFraction(active, fx, fy);
    return point ? { lon: wrapLongitude(point.lon + centre), lat: point.lat } : point;
  }
  function describe(id) {
    const projection = normalise(id);
    return { id: projection, ...PROJECTIONS[projection] };
  }

  return {
    PROJECTIONS, IDS, normalise, toFraction, fromFraction, describe,
    setActive, activeId, isActive, activeToFraction, activeFromFraction,
    setCentre, centreLongitude, canTurn, wrapLongitude, turnHint,
  };
}));
