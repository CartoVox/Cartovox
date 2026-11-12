/*
 * CartoVox map-workspace state transitions.
 *
 * The large dashboard controller still owns DOM rendering and network I/O.
 * This module owns the deterministic decisions shared by catalogue selection,
 * pan/zoom gestures, coordinate focus and high-density source selection. It is
 * deliberately DOM-free so those behaviors can be exercised under Node.
 */
(function (root, factory) {
  'use strict';
  const density = typeof module !== 'undefined' && module.exports
    ? require('./map-density.js') : root?.AtlasMapDensity;
  const api = factory(density);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapWorkspace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (density) {
  'use strict';

  const MIN_ZOOM = 0.6;
  const MAX_ZOOM = 6.0;
  // A map drawn in viewport tiles stays sharp past the saved sheet's limit,
  // and the HD region's 8x refinement only reaches the screen past 6x.
  const DEEP_ZOOM = 16.0;
  // How far in a tiled map may go before its street scale is known
  // (map-town-plans.js sets it once the plate is laid out, towns or none):
  // a cell of a Full world some 60 pixels wide. The tiles are drawn for
  // the screen at every zoom (world/map_tiles.py MAX_LEVEL), so going
  // further in is sharper, never a magnified picture.
  const TILED_ZOOM = 64.0;
  const MAP_KEEP_VISIBLE = 0.35;

  function finite(value, fallback = 0) {
    const number = Number(value);
    return Number.isFinite(number) ? number : fallback;
  }

  function clamp(value, minimum, maximum) {
    return Math.max(minimum, Math.min(maximum, value));
  }

  function copyPan(pan) {
    return { x: finite(pan?.x), y: finite(pan?.y) };
  }

  /* The furthest a view may be zoomed: deep for a map the viewport tiles
     redraw (the saved relief and biomes), the sheet's limit for a picture.
     `streetZoom` is the zoom at which the world's towns read street by
     street (map-town-plans.js); a tiled map may go that far in, a picture
     never does. `sharpened`: Sharpen as I zoom redraws the picture at the
     screen's pixels however far in (web/map-sharpen.js ``deepens``: the
     land views and the Settlement sheet), so it goes as deep as a tiled
     map before its street scale. */
  function maxZoomFor(view, streetZoom = null, sharpened = false) {
    if (!view?.resolution?.tiles) return sharpened && view ? TILED_ZOOM : MAX_ZOOM;
    const street = finite(streetZoom, 0);
    return street > TILED_ZOOM ? street : TILED_ZOOM;
  }

  function resetView() {
    return { zoom: 1.0, pan: { x: 0, y: 0 } };
  }

  function zoomBy(options = {}) {
    const before = Math.max(Number.EPSILON, finite(options.zoom, 1));
    const minimum = finite(options.minZoom, MIN_ZOOM);
    const maximum = finite(options.maxZoom, MAX_ZOOM);
    const factor = Math.max(0, finite(options.factor, 1));
    return {
      zoom: clamp(before * factor, minimum, maximum),
      pan: copyPan(options.pan),
    };
  }

  function zoomAround(options = {}) {
    const before = Math.max(Number.EPSILON, finite(options.zoom, 1));
    const next = zoomBy(options);
    const applied = next.zoom / before;
    const point = copyPan(options.point);
    const pan = copyPan(options.pan);
    next.pan = {
      x: point.x - (point.x - pan.x) * applied,
      y: point.y - (point.y - pan.y) * applied,
    };
    return next;
  }

  function clampPan(options = {}) {
    const pan = copyPan(options.pan);
    const zoom = Math.max(0, finite(options.zoom, 1));
    const plateWidth = Math.max(0, finite(options.plateWidth));
    const plateHeight = Math.max(0, finite(options.plateHeight));
    const viewportWidth = Math.max(0, finite(options.viewportWidth));
    const viewportHeight = Math.max(0, finite(options.viewportHeight));
    if (!plateWidth || !plateHeight || !viewportWidth || !viewportHeight) {
      return pan;
    }
    const keepVisible = Math.max(
      0, finite(options.keepVisible, MAP_KEEP_VISIBLE));
    const width = plateWidth * zoom;
    const height = plateHeight * zoom;
    const limitX = Math.max(0, (width - viewportWidth) / 2)
      + viewportWidth * keepVisible;
    const limitY = Math.max(0, (height - viewportHeight) / 2)
      + viewportHeight * keepVisible;
    return {
      x: clamp(pan.x, -limitX, limitX),
      y: clamp(pan.y, -limitY, limitY),
    };
  }

  function focusPoint(options = {}) {
    const minimum = finite(options.minimumZoom, 2.5);
    const maximum = finite(options.maxZoom, MAX_ZOOM);
    const zoom = clamp(Math.max(finite(options.zoom, 1), minimum),
      MIN_ZOOM, maximum);
    return {
      zoom,
      pan: {
        x: -(finite(options.point?.x) - finite(options.stageWidth) / 2) * zoom,
        y: -(finite(options.point?.y) - finite(options.stageHeight) / 2) * zoom,
      },
    };
  }

  function catalogueSelection(catalogue = {}, requestedId = null) {
    const views = Array.isArray(catalogue.views) ? catalogue.views : [];
    const groups = Array.isArray(catalogue.groups) ? catalogue.groups : [];
    const requested = views.find(view =>
      view?.id === requestedId && view.available);
    const selected = requested
      || views.find(view => view?.id === 'relief' && view.available)
      || views.find(view => view?.available)
      || null;
    return { views, groups, selected };
  }

  function catalogueEntries(views = [], groupId = null) {
    const groupedViews = (Array.isArray(views) ? views : [])
      .filter(view => view?.group === groupId);
    if (groupId !== 'atlas') {
      return groupedViews.map(view => ({
        id: view.id, title: view.title, kind: view.kind,
        available: Boolean(view.available), variantGroup: false,
        views: [view],
      }));
    }

    const entries = [];
    const bySource = new Map();
    groupedViews.forEach(view => {
      const source = view.source_file
        || (String(view.id || '').startsWith('atlas_world_')
          ? '00-world' : null);
      if (!view.variant || !source) {
        entries.push({
          id: view.id, title: view.title, kind: view.kind,
          available: Boolean(view.available), variantGroup: false,
          views: [view],
        });
        return;
      }
      const key = `atlas:${source}`;
      let entry = bySource.get(key);
      if (!entry) {
        entry = {
          id: key,
          title: String(view.title || source).replace(
            /\s+—\s+(?:named|labeled|no labels)$/i, ''),
          kind: view.kind,
          available: false,
          variantGroup: true,
          views: [],
        };
        bySource.set(key, entry);
        entries.push(entry);
      }
      entry.views.push(view);
      entry.available = entry.available || Boolean(view.available);
    });
    entries.forEach(entry => {
      if (!entry.variantGroup) return;
      entry.views.sort((left, right) => {
        const order = { named: 0, unlabelled: 1 };
        return (order[left.variant] ?? 2) - (order[right.variant] ?? 2);
      });
    });
    return entries;
  }

  function originalDetailTarget(options = {}) {
    return {
      url: options.originalUrl || null,
      scale: Number.isInteger(Number(options.originalScale))
        ? Number(options.originalScale) : 1,
      original: true,
    };
  }

  function detailTarget(options = {}) {
    const original = originalDetailTarget(options);
    const capability = options.capability;
    if (!density || !capability || options.selection === 'original') return original;
    const scale = options.selection === 'auto'
      ? density.autoScale({
        viewportWidth: options.viewportWidth,
        mapZoom: options.mapZoom,
        devicePixelRatio: options.devicePixelRatio,
        // A sheet's tiers are multiples of the sheet, not of the grid.
        simulationWidth: capability.scale_basis_dimensions?.width
          || capability.simulation_dimensions?.width,
        supportedScales: capability.supported_scales,
        currentScale: options.currentScale,
      })
      : Number(options.selection);
    if (!Number.isInteger(scale) || scale === original.scale) {
      return { ...original, scale: Number.isInteger(scale) ? scale : original.scale };
    }
    const url = density.scaledUrl(
      capability.endpoint, capability.view || options.viewId, scale,
      options.variant, options.originalUrl);
    return url ? { url, scale, original: false } : original;
  }

  /* A globe wraps the equirectangular sheet itself; a presentation
     projection would fold the world twice, so it is dropped here. */
  function withoutProjection(url) {
    if (!url) return url;
    return String(url).replace(/([?&])projection=[^&]*(&|$)/, (_m, lead, tail) => (tail ? lead : ''))
      .replace(/[?&]$/, '');
  }

  function globeTextureUrl(options = {}) {
    const capability = options.capability;
    const original = withoutProjection(options.originalUrl);
    const target = (!density || !capability) ? original : withoutProjection(density.scaledUrl(
      capability.endpoint, capability.view || options.viewId, 1,
      options.variant, original))
      || original;
    if (!target) return null;
    const [path, query = ''] = String(target).split('?');
    const params = new URLSearchParams(query);
    for (const key of ['centre_lon', 'caption', 'key']) params.delete(key);
    params.set('globe', '1');
    return path + '?' + params.toString();
  }

  return {
    MIN_ZOOM,
    MAX_ZOOM,
    DEEP_ZOOM,
    TILED_ZOOM,
    MAP_KEEP_VISIBLE,
    maxZoomFor,
    resetView,
    zoomBy,
    zoomAround,
    clampPan,
    focusPoint,
    catalogueSelection,
    catalogueEntries,
    detailTarget,
    globeTextureUrl,
  };
}));
