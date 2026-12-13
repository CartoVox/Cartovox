/* Saved views compose existing map owners; they do not render maps themselves. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapSavedState = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({state, catalog, interactions, projection, image, extras,
    loadLandmarks, applyLandmarks, captureLandmarks = null, pauseDrawing, setTimeout, clearTimeout}) {
    function capture() {
      const transient = extras().transientView?.();
      if (transient) throw new Error(t('Close {view} before saving the main map view.', { view: transient }));
      const layer = state.mapCatalog.find(row => row.id === state.activeLayer && row.available);
      const camera = interactions.captureCamera();
      if (!state.activeWorldId || !layer || !camera || !image().naturalWidth) {
        throw new Error(t('Open a saved world and wait for its map to finish drawing.'));
      }
      const filter = catalog.dynamicMapFilter(layer);
      const landmarks = captureLandmarks ? captureLandmarks() : {
        enabled: Boolean(state.loreOverlayEnabled), categories: [...state.loreOverlayCategories],
        realm: state.relationsRealm || ''};
      if (state.mapLettering) landmarks.lettering = {...state.mapLettering};
      return {
        layer: layer.id, layer_title: layer.title, camera,
        presentation: {
          ...Object.fromEntries(['projection', 'map_style', 'shallows'].map(key =>
            [key, state.mapPresentation?.[key] || ({projection: 'equirectangular', map_style: 'natural', shallows: 'glow'})[key]])),
          rivers: state.mapPresentation?.rivers !== false,
          // The meridian at the middle of a flat map, 0 at the prime meridian.
          central_meridian: Number(state.mapPresentation?.central_meridian) || 0,
        },
        turn: projection.centreLongitude(),
        filters: filter ? {selected: [...filter.selected], overlays: {...filter.overlays},
          variant: filter.variant, parameters: {...filter.parameters}} : null,
        landmarks,
        grid: extras().captureGrid(),
      };
    }

    function checkFilters(layer, filter) {
      if (!filter) return;
      const dynamic = layer.dynamic;
      const has = (rows, key) => (rows || []).some(row => row.key === key);
      if (!dynamic || filter.selected.some(key => !has(dynamic.categories, key))
          || Object.keys(filter.overlays).some(key => !has(dynamic.overlays, key))
          || (filter.variant && !has(dynamic.variants, filter.variant))
          || Object.entries(filter.parameters).some(([key, value]) =>
            !has(dynamic.parameters?.find(row => row.key === key)?.options, value))) {
        throw new Error(t('Some saved class filters are no longer available. Choose the current map settings and use Replace.'));
      }
    }

    function ready(isCurrent) {
      const target = image();
      if (target.complete) return target.naturalWidth ? Promise.resolve()
        : Promise.reject(new Error(t('The saved map could not be drawn. Try opening the view again.')));
      return new Promise((resolve, reject) => {
        let timer;
        const finish = () => {
          target.removeEventListener('load', finish);
          target.removeEventListener('error', finish);
          clearTimeout(timer);
          if (!isCurrent()) reject(new Error(t('Opening this view was cancelled.')));
          else if (!target.complete || !target.naturalWidth) reject(new Error(t('The map is still unavailable. Try opening the view again.')));
          else resolve();
        };
        target.addEventListener('load', finish);
        target.addEventListener('error', finish);
        timer = setTimeout(finish, 30000);
      });
    }

    async function restore(view, isCurrent) {
      const world = state.activeWorldId;
      const current = () => isCurrent() && state.activeWorldId === world;
      const guard = () => { if (!current()) throw new Error(t('Opening this view was cancelled.')); };
      let layer = state.mapCatalog.find(row => row.id === view.layer && row.available);
      if (!layer) throw new Error(t('{map} is no longer available in this world. The saved view has been kept.', { map: view.layer_title }));
      checkFilters(layer, view.filters);
      // flat_sheet is the sheet's native frame, never a projection a
      // globe can switch to. Accept it only on the matching kind of map.
      const sheet = state.mapPresentation?.projection === 'flat_sheet';
      const supported = sheet ? view.presentation.projection === 'flat_sheet'
        : projection.PROJECTIONS[view.presentation.projection];
      if (!supported
          || (view.presentation.map_style !== state.mapPresentation?.map_style
            && !state.mapPresentation?.style_options?.some(row => row.id === view.presentation.map_style))) {
        throw new Error(t('This saved map appearance is no longer available. The saved view has been kept.'));
      }
      await loadLandmarks(); guard();
      const categories = new Set(state.loreMapData?.categories?.map(row => row.id) || []);
      if (view.landmarks.enabled && view.landmarks.categories.some(id => !categories.has(id))) {
        throw new Error(t('Some saved borders or places are unavailable. Reload the world, or choose new settings and use Replace.'));
      }
      const release = pauseDrawing();
      try {
        extras().showMainMap?.();
        const updates = Object.fromEntries(Object.entries(view.presentation)
          .filter(([key]) => !sheet || Object.hasOwn(state.mapPresentation, key))
          .filter(([key, value]) => (key === 'central_meridian'
            ? Number(value) !== (Number(state.mapPresentation?.central_meridian) || 0)
            : value !== state.mapPresentation?.[key])));
        if (Object.keys(updates).length) {
          if (!await catalog.changePresentation(updates)) throw new Error(t('The saved map appearance could not be restored. Try again.'));
          guard();
        }
        layer = state.mapCatalog.find(row => row.id === view.layer && row.available);
        if (!layer) throw new Error(t('The saved map layer is unavailable after refreshing the maps.'));
        checkFilters(layer, view.filters);
        if (view.filters) {
          const filter = catalog.dynamicMapFilter(layer);
          Object.assign(filter, {...view.filters, selected: new Set(view.filters.selected),
            overlays: {...view.filters.overlays}, parameters: {...view.filters.parameters}});
        }
        // A saved season becomes this world's preference, just like choosing
        // it in the legend. Scenario Journey direction remains per view.
        catalog.restoreMapSeason?.(layer, view.filters?.parameters?.season);
        catalog.selectMapView(view.layer, {preserveCamera: false});
        await ready(current); guard();
        interactions.turnTo(view.turn);
        if (!interactions.restoreCamera(view.camera)) throw new Error(t('The map position could not be restored. Try again.'));
        applyLandmarks(view.landmarks);
        extras().applyGrid(view.grid);
      } finally { release?.(); }
    }
    return {capture, restore};
  }
  return {create};
}));
