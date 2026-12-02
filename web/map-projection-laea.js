/* CartoVox continent frames: Lambert azimuthal equal-area on the sphere.

   A continent map is drawn on its own LAEA frame, centred on the
   continent (world/frames.py LAEAFrame, through world/crs.py). Overlays
   kept in latitude and longitude -- places, realm borders, the world's
   rivers -- are projected here, with the same spherical formulas, so they
   land on the cell the server drew. Plane x runs east and y north, in km
   from the centre.

   It joins AtlasMapProjection (map-projection.js) as `laeaForward`,
   `laeaInverse` and the frame helpers, but loads with the World workspace
   rather than at Library start: only a continent map uses it. */
(function attachAtlasLaea(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) {
    root.AtlasLaea = api;
    if (root.AtlasMapProjection && !Object.isFrozen(root.AtlasMapProjection)) {
      Object.assign(root.AtlasMapProjection, {
        laeaForward: api.forward, laeaInverse: api.inverse,
      });
    }
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function laeaModule() {
  'use strict';
  const RAD = Math.PI / 180;

  /* Plane km of a latitude/longitude (degrees) on a sphere of `radiusKm`
     centred on (lat0, lon0); null at the antipode, which the projection
     spreads into a circle. */
  function forward(lat, lon, lat0, lon0, radiusKm) {
    const phi = lat * RAD;
    const phi0 = lat0 * RAD;
    const dl = (lon - lon0) * RAD;
    const sinPhi = Math.sin(phi);
    const cosPhi = Math.cos(phi);
    const sin0 = Math.sin(phi0);
    const cos0 = Math.cos(phi0);
    const denominator = 1 + sin0 * sinPhi + cos0 * cosPhi * Math.cos(dl);
    if (!(denominator > 1e-12)) return null;
    const k = Math.sqrt(2 / denominator);
    return {
      x: radiusKm * k * cosPhi * Math.sin(dl),
      y: radiusKm * k * (cos0 * sinPhi - sin0 * cosPhi * Math.cos(dl)),
    };
  }

  /* Latitude/longitude (degrees, longitude in [-180, 180)) of plane km;
     null beyond the projection's reach (two radii from the centre). */
  function inverse(x, y, lat0, lon0, radiusKm) {
    const rho = Math.hypot(x, y);
    if (rho > 2 * radiusKm) return null;
    if (rho === 0) return { lat: lat0, lon: wrap(lon0) };
    const c = 2 * Math.asin(Math.min(1, rho / (2 * radiusKm)));
    const phi0 = lat0 * RAD;
    const sinC = Math.sin(c);
    const cosC = Math.cos(c);
    const lat = Math.asin(Math.max(-1, Math.min(1,
      cosC * Math.sin(phi0) + y * sinC * Math.cos(phi0) / rho)));
    const lon = lon0 * RAD + Math.atan2(x * sinC,
      rho * Math.cos(phi0) * cosC - y * Math.sin(phi0) * sinC);
    return { lat: lat / RAD, lon: wrap(lon / RAD) };
  }

  function wrap(lon) {
    return ((((lon + 180) % 360) + 360) % 360) - 180;
  }

  /* A flat world's closer map is a window of its sheet, not a projection
     (world/frames.py LAEAFrame with a sheet, docs/design/flat-worlds.md
     section 14): `sheet` is {width_km, height_km, wraps}. Plane km from
     the frame's centre are its frame degrees read straight, the nearest
     way round a torus; past the edge of a sheet that is not one, a point
     reads the edge. */
  function sheetForward(lat, lon, lat0, lon0, sheet) {
    let x = (lon - lon0) / 360 * sheet.width_km;
    let y = (lat - lat0) / 180 * sheet.height_km;
    if (sheet.wraps) {
      x -= sheet.width_km * Math.round(x / sheet.width_km);
      if (sheet.edge !== 'ring' && sheet.wraps_y !== false) y -= sheet.height_km * Math.round(y / sheet.height_km);
    }
    return { x, y };
  }

  function sheetInverse(x, y, lat0, lon0, sheet) {
    let lat = lat0 + y / sheet.height_km * 180;
    let lon = lon0 + x / sheet.width_km * 360;
    if (sheet.wraps) {
      lat = sheet.edge === 'ring' || sheet.wraps_y === false ? Math.max(-90, Math.min(90, lat)) : ((((lat + 90) % 180) + 180) % 180) - 90;
      lon = wrap(lon);
    } else {
      lat = Math.max(-90, Math.min(90, lat));
      lon = Math.max(-180, Math.min(180, lon));
    }
    return { lat, lon };
  }

  /* Fractions of a frame ({lat0, lon0, radius_km, cell_km, width, height,
     x_min_km, y_max_km}, as GET …/continent-map gives it, with `sheet` on a
     flat world): (0, 0) the frame's north-west corner, (1, 1) its
     south-east, as Frame.fractions. */
  function toFraction(frame, lat, lon) {
    const point = frame.sheet ? sheetForward(lat, lon, frame.lat0, frame.lon0, frame.sheet)
      : forward(lat, lon, frame.lat0, frame.lon0, frame.radius_km);
    if (!point) return null;
    return {
      fx: (point.x - frame.x_min_km) / (frame.width * frame.cell_km),
      fy: (frame.y_max_km - point.y) / (frame.height * frame.cell_km),
    };
  }

  function fromFraction(frame, fx, fy) {
    const x = frame.x_min_km + fx * frame.width * frame.cell_km;
    const y = frame.y_max_km - fy * frame.height * frame.cell_km;
    if (frame.sheet) return sheetInverse(x, y, frame.lat0, frame.lon0, frame.sheet);
    return inverse(x, y, frame.lat0, frame.lon0, frame.radius_km);
  }

  return { forward, inverse, sheetForward, sheetInverse, toFraction, fromFraction };
}));
