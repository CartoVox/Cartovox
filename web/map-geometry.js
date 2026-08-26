/*
 * Where the simulated world is on screen.
 *
 * Three separate places used to answer this question and all three answered it
 * differently: the lore overlay spread longitude across its own SVG box, the
 * cell inspector spread it across the image's letterboxed pixels, and the
 * terrain editor spread it across the raw element rectangle. None of them
 * accounted for the fact that an analytical sheet draws the world into an
 * axes box inset in a page that also carries a title, tick labels and a colour
 * bar, so a marker or a click could land tens of degrees from where it looked.
 *
 * There is one answer, and it is here: given an element rectangle, the
 * raster's natural size, and the geographic frame the server measured for that
 * raster, return the rectangle that holds exactly -180..180 by 90..-90.
 *
 * Pure functions on plain numbers, so the same code runs in the browser and
 * under `node` in the test suite.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapGeometry = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const FULL_FRAME = { x0: 0, y0: 0, x1: 1, y1: 1 };

  /** Clamp a server-supplied frame to something usable, or fall back to full. */
  function normaliseFrame(frame) {
    if (!frame) return FULL_FRAME;
    const x0 = Number(frame.x0), y0 = Number(frame.y0);
    const x1 = Number(frame.x1), y1 = Number(frame.y1);
    if (![x0, y0, x1, y1].every(Number.isFinite)) return FULL_FRAME;
    const left = Math.max(0, Math.min(1, x0));
    const top = Math.max(0, Math.min(1, y0));
    const right = Math.max(0, Math.min(1, x1));
    const bottom = Math.max(0, Math.min(1, y1));
    if (!(right > left) || !(bottom > top)) return FULL_FRAME;
    return { x0: left, y0: top, x1: right, y1: bottom };
  }

  /**
   * The pixels of an `object-fit: contain` image inside its element box.
   * `box` is {left, top, width, height}; the result is in the same units.
   */
  function containedRect(box, naturalWidth, naturalHeight) {
    if (!box || !(box.width > 0) || !(box.height > 0)) return null;
    if (!(naturalWidth > 0) || !(naturalHeight > 0)) return null;
    const scale = Math.min(box.width / naturalWidth, box.height / naturalHeight);
    const width = naturalWidth * scale;
    const height = naturalHeight * scale;
    return {
      left: box.left + (box.width - width) / 2,
      top: box.top + (box.height - height) / 2,
      width,
      height,
    };
  }

  /** The rectangle that holds the whole world: contain-fit, then the frame. */
  function geoRect(box, naturalWidth, naturalHeight, frame) {
    const content = containedRect(box, naturalWidth, naturalHeight);
    if (!content) return null;
    const f = normaliseFrame(frame);
    return {
      left: content.left + content.width * f.x0,
      top: content.top + content.height * f.y0,
      width: content.width * (f.x1 - f.x0),
      height: content.height * (f.y1 - f.y0),
    };
  }

  /** Read the geographic rectangle of a live <img>, in client coordinates. */
  function geoRectForImage(image, frame) {
    if (!image) return null;
    const box = image.getBoundingClientRect();
    return geoRect(box, image.naturalWidth, image.naturalHeight, frame);
  }

  /**
   * The same rectangle in the untransformed layout space of the image's
   * offset parent. Pan and zoom are a transform on a shared ancestor, so an
   * overlay positioned from these numbers stays registered at any zoom
   * without being recomputed on every frame.
   */
  function geoRectInLayout(image, frame) {
    if (!image || !image.offsetParent) return null;
    const box = {
      left: image.offsetLeft,
      top: image.offsetTop,
      width: image.offsetWidth,
      height: image.offsetHeight,
    };
    return geoRect(box, image.naturalWidth, image.naturalHeight, frame);
  }

  /**
   * Client point to degrees. Returns null outside the plate unless `clamp`.
   * `slack` is a tolerance in the rectangle's own units — the plate edge now
   * falls on a measured sub-pixel boundary, and a point half a pixel outside
   * it is the corner of the map, not a miss.
   */
  function pointToLatLon(rect, clientX, clientY, options) {
    if (!rect || !(rect.width > 0) || !(rect.height > 0)) return null;
    let nx = (clientX - rect.left) / rect.width;
    let ny = (clientY - rect.top) / rect.height;
    if (!(options && options.clamp)) {
      const slack = Number(options && options.slack) || 0;
      const sx = slack / rect.width;
      const sy = slack / rect.height;
      if (nx < -sx || nx > 1 + sx || ny < -sy || ny > 1 + sy) return null;
    }
    nx = Math.max(0, Math.min(1, nx));
    ny = Math.max(0, Math.min(1, ny));
    return { lon: nx * 360.0 - 180.0, lat: 90.0 - ny * 180.0 };
  }

  /** Degrees to a fraction of the plate, 0..1 from its top left corner. */
  function latLonToFraction(lat, lon) {
    return {
      x: (Number(lon) + 180.0) / 360.0,
      y: (90.0 - Number(lat)) / 180.0,
    };
  }

  /** Degrees to a client point inside a geographic rectangle. */
  function latLonToPoint(rect, lat, lon) {
    if (!rect) return null;
    const fraction = latLonToFraction(lat, lon);
    return {
      x: rect.left + fraction.x * rect.width,
      y: rect.top + fraction.y * rect.height,
    };
  }

  return {
    FULL_FRAME,
    normaliseFrame,
    containedRect,
    geoRect,
    geoRectForImage,
    geoRectInLayout,
    pointToLatLon,
    latLonToFraction,
    latLonToPoint,
  };
}));
