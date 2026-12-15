/* Gesture prediction for candidate ground. Angles are integer microdegrees,
   positions [longitude, latitude]. Python owns raster coverage and conflicts. */
(function attach(root, factory) {
  'use strict';
  if (typeof module !== 'undefined' && module.exports) module.exports = factory(require('./sculpt-engine.js'));
  else root.AtlasCandidateTransforms = factory(root.AtlasSculptEngine);
}(globalThis, function candidateTransforms(engine) {
  'use strict';
  const MICRO = 1000000;
  const radians = Math.PI / 180;
  function unit([lon, lat]) {
    const c = Math.cos(lat * radians);
    return [c * Math.cos(lon * radians), c * Math.sin(lon * radians), Math.sin(lat * radians)];
  }
  function coordinate([lon, lat]) { return {lon: lon / MICRO, lat: lat / MICRO}; }
  function compile({pivot, destination = pivot, turn_udeg = 0, scale_ppm = MICRO}) {
    const start = coordinate(pivot);
    const axis = unit([start.lon, start.lat]);
    const matrix = (engine || globalThis.AtlasSculptEngine).moveRotation(start, coordinate(destination), turn_udeg / MICRO);
    const scale = scale_ppm / MICRO;
    function rotate(v, back) {
      return [0, 1, 2].map(i => v.reduce((sum, x, j) =>
        sum + x * (back ? matrix[j][i] : matrix[i][j]), 0));
    }
    return (v, inverse = false) => {
      if (inverse) v = rotate(v, true);
      if (scale !== 1) {
        const cosine = Math.min(1, Math.max(-1, v.reduce((sum, x, i) => sum + x * axis[i], 0)));
        const tangent = v.map((x, i) => x - cosine * axis[i]);
        const sine = Math.hypot(...tangent);
        const angle = Math.atan2(sine, cosine) * (inverse ? 1 / scale : scale);
        if (angle >= Math.PI - 1e-12 || (sine < 1e-12 && cosine < 0)) return null;
        v = tangent.map((x, i) => Math.cos(angle) * axis[i] + Math.sin(angle) * x / Math.max(sine, 1e-15));
      }
      return inverse ? v : rotate(v, false);
    };
  }
  return Object.freeze({unit, compile});
}));
