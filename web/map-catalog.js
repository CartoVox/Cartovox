/* CartoVox saved-map catalog, selection, and dynamic-filter ownership. */
(function attachAtlasMapCatalog(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapCatalog = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapCatalogModule() {
    'use strict';

    // Interface words in the reader's language (web/interface-language.js).
    // A map's title, description and kind come from the server in English;
    // they are catalogue messages too, said where they are shown, so the
    // catalogue itself (and every URL and test built from it) stays English.
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* The map HUD's resting line, saying where the world is centred when it
       has been turned away from its own meridian. It does not advertise a
       gesture: turning is a tool now, and a drag pans unless it is on. */
    function turnHint(text) {
      const projection = typeof globalThis !== 'undefined'
        ? globalThis.AtlasMapProjection : null;
      return projection?.turnHint ? projection.turnHint(text) : text;
    }


    /* A small picture of one of this world's own maps
       (studio_routes/map_thumbnails.py): a saved sheet shrunk, or a
       saved-field view drawn once at its plain size and shrunk, kept by the
       server under the revision the catalogue gives the view. Views drawn
       some other way (an illustrated style, an atlas sheet, the vector
       sheet) have none and show their own colours instead. Shared with the
       command palette (atlas-command.js). */
    function thumbnailUrl(worldId, view) {
      // A thumbnail must not commission a full analytical sheet just
      // because its layer scrolled into the list.
      if (!worldId || !view || view.available === false || view.sheet_on_demand) return '';
      const url = String(view.url || '');
      const file = /\/file\/([^?/#]+\.(?:png|webp|jpe?g))(?:[?#]|$)/i.exec(url)?.[1] || '';
      const dynamic = /\/dynamic-map\?(?:[^#]*&)?view=([a-z0-9_]+)/.exec(url)?.[1] || '';
      let source = '';
      if (dynamic) source = `view=${dynamic}`;
      else if (file) source = `file=${encodeURIComponent(decodeURIComponent(file))}`;
      if (!source) return '';
      const revision = /[?&]rev=([0-9a-f]{1,40})(?:&|#|$)/.exec(url)?.[1];
      return `/api/worlds/${encodeURIComponent(worldId)}/map-thumbnail?${source}${revision ? `&rev=${revision}` : ''}`;
    }

    /* The view's own key colours as bands: the tile a view without a
       thumbnail shows, so even it looks like this map and no other. */
    function keyColours(view) {
      const rows = view?.dynamic?.colour_key || view?.legend?.items || view?.legend || [];
      return (Array.isArray(rows) ? rows : [])
        .map(row => String(row?.colour || row?.color || ''))
        .filter(colour => /^#[0-9a-f]{3,8}$/i.test(colour))
        .slice(0, 6);
    }

    /* Thumbnails load two at a time, and only once their row comes near the
       list's visible part: the first opening of a drawer of a hundred maps
       draws the few in sight, not every map at once. A picture once shown
       is set straight away on the next drawing of the list. */
    function createThumbnailLoader(win) {
      const shown = new Set();
      const queue = [];
      const LIMIT = 2;
      let busy = 0;
      const Observer = win?.IntersectionObserver;
      const observer = typeof Observer === 'function'
        ? new Observer(entries => {
          entries.forEach(entry => {
            if (!entry.isIntersecting) return;
            observer.unobserve(entry.target);
            queue.push(entry.target);
          });
          pump();
        }, { rootMargin: '160px 0px' })
        : null;
      function pump() {
        while (busy < LIMIT && queue.length) {
          const image = queue.shift();
          const url = image.getAttribute('data-thumb-src');
          if (!image.isConnected || image.getAttribute('src') || !url) continue;
          busy += 1;
          let settled = false;
          const done = ok => {
            if (settled) return;
            settled = true;
            busy -= 1;
            if (ok) shown.add(url);
            else image.closest('.layer-thumb')?.classList.add('is-missing');
            pump();
          };
          image.addEventListener('load', () => done(true), { once: true });
          image.addEventListener('error', () => done(false), { once: true });
          image.setAttribute('src', url);
        }
      }
      function watch(root) {
        root?.querySelectorAll?.('img[data-thumb-src]:not([src])').forEach(image => {
          if (shown.has(image.getAttribute('data-thumb-src'))) {
            image.setAttribute('src', image.getAttribute('data-thumb-src'));
          } else if (observer) {
            observer.observe(image);
          } else {
            queue.push(image);
          }
        });
        pump();
      }
      return { watch, shown: url => shown.has(url) };
    }

    const MAP_CLASSES_COLLAPSE_KEY = 'cartovox.mapClassesCollapsed';
    // Which map each world was left on, for this window only. Scenes,
    // Settlement Studio and the other separate pages hand the author back to
    // the world with a full page load; without this the world reopened on
    // Physical relief whatever map they had left it showing.
    const MAP_VIEW_SESSION_KEY = 'cartovox.mapView';
    const KeyView = typeof module !== 'undefined' && module.exports
      ? require('./map-key-view.js') : globalThis.AtlasMapKeyView;

    /* Pictures already shown, held decoded so a return to a view is instant.

       An <img> given an address the page already holds a loaded image for
       shows it at once, with no request and no decode. Without a holder the
       browser let each map go as soon as the next one replaced it, so every
       visit asked the server again and decoded again -- a long wait each
       time on a map drawn on request.

       Only an address carrying `rev=` is held: the catalogue gives one to a
       picture only when the address names exactly one picture (its look,
       its choices and what it is drawn from). Bounded by decoded bytes. */
    function createPictureCache(options = {}) {
      const ImageConstructor = options.Image || null;
      const memory = Number(options.deviceMemory);
      const small = Number.isFinite(memory) && memory > 0 && memory <= 4;
      const large = Number.isFinite(memory) && memory > 8;
      // Web views often omit deviceMemory. Use a conservative budget there;
      // this is only decoded-picture retention, not total application RAM.
      const maxBytes = options.maxBytes ?? (small ? 48 : large ? 192 : 96) * 1024 * 1024;
      const maxCount = options.maxCount ?? (small ? 16 : large ? 32 : 24);
      const kept = new Map();
      let total = 0;

      function keepable(url) {
        return Boolean(url) && /[?&]rev=/.test(String(url));
      }

      function drop(url) {
        const entry = kept.get(url);
        if (!entry) return;
        kept.delete(url);
        total -= entry.bytes;
      }

      function evict(protectedUrl = null) {
        while (total > maxBytes) {
          let largest = null;
          for (const [url, entry] of kept) {
            if (url !== protectedUrl && (!largest || entry.bytes > kept.get(largest).bytes)) largest = url;
          }
          if (!largest) break;
          drop(largest);
        }
        for (const url of kept.keys()) {
          if (kept.size <= maxCount) break;
          if (url !== protectedUrl) drop(url);
        }
      }

      function keep(url, { low = false } = {}) {
        if (!keepable(url) || !ImageConstructor || maxBytes <= 0 || maxCount <= 0) return null;
        const existing = kept.get(url);
        if (existing) {
          kept.delete(url);
          kept.set(url, existing);
          return existing.image;
        }
        const image = new ImageConstructor();
        const entry = { image, bytes: 0 };
        kept.set(url, entry);
        if (low) image.fetchPriority = 'low';
        image.decoding = 'async';
        image.onload = () => {
          if (kept.get(url) !== entry) return;
          entry.bytes = Math.max(1, (image.naturalWidth || 0) * (image.naturalHeight || 0) * 4);
          total += entry.bytes;
          if (entry.bytes > maxBytes) {
            // The visible map can still display it; an extra cache holder
            // must not evict every small view and exceed the budget alone.
            drop(url);
            return;
          }
          image.decode?.().catch?.(() => {});
          evict(url);
        };
        image.onerror = () => {
          if (kept.get(url) === entry) drop(url);
        };
        image.src = url;
        evict(url);
        return image;
      }

      function has(url) {
        const entry = kept.get(url);
        return Boolean(entry?.image?.complete && entry.image.naturalWidth > 0);
      }

      function clear() {
        kept.clear();
        total = 0;
      }

      return Object.freeze({
        keep, has, clear, keepable,
        size: () => kept.size,
        bytes: () => total,
      });
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const storage = context.storage || {
        getItem: () => null,
        setItem: () => {},
      };
      const sessionStorage = context.sessionStorage || null;
      const workspace = context.mapWorkspace;
      const interactionState = context.interactionState;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const requestFrame = context.requestAnimationFrame
        || (callback => callback());
      const setTimeoutFn = context.setTimeout || setTimeout;
      const seasonPreferences = new Map();
      const thumbnails = createThumbnailLoader(win);
      const SEASON_LABELS = {annual: 'Annual', midwinter: 'Midwinter', spring: 'Spring', midsummer: 'Midsummer', autumn: 'Autumn'};
      const SHARED_SEASON_VIEWS = new Set(['natural_colour', 'maritime_accessibility']);
      function seasonParameter(view) {
        return SHARED_SEASON_VIEWS.has(view?.id)
          ? view.dynamic?.parameters?.find(row => row.key === 'season') : null;
      }
      function windSeason(view) {
        return /^wind_(midwinter|spring|midsummer|autumn)$/.exec(view?.id || '')?.[1] || null;
      }
      function mapSeason(view) {
        // A continent's or region's own view keeps its season in its bar.
        if (!state.activeWorldId || !view || view.continentKey) return null;
        const preferred = seasonPreferences.get(state.activeWorldId) || 'annual';
        const parameter = seasonParameter(view);
        const options = parameter?.options || (windSeason(view)
          ? state.mapCatalog.filter(row => row.available && windSeason(row)).map(row => ({key: windSeason(row), label: t(SEASON_LABELS[windSeason(row)])})) : []);
        const effective = windSeason(view) || (parameter
          ? (options.some(row => row.key === preferred) ? preferred
            : options.some(row => row.key === 'annual') ? 'annual' : parameter.default || options[0]?.key)
          : null);
        // A map with no seasons (relief, a style, a yearly figure) says
        // nothing about them. It used to carry the season last chosen on
        // Winds or Natural colour into its key ("Midsummer retained for
        // compatible maps…") on Tolkien and Modern, where no season applies.
        // The preference itself is kept for the next seasonal map.
        if (!options.length) return null;
        const seasonLabel = key => (SEASON_LABELS[key] ? t(SEASON_LABELS[key]) : key);
        return {preferred, effective, options,
          label: seasonLabel(preferred),
          note: effective === preferred ? t('Season follows compatible maps in this world.')
            : t('{preferred} unavailable here; showing {effective}. Your preferred season is retained.', {
              preferred: seasonLabel(preferred), effective: seasonLabel(effective) })};
      }
      function restoreMapSeason(view, value) {
        value = value || windSeason(view);
        const choices = mapSeason(view);
        if (!choices?.options.some(row => row.key === value)) return false;
        seasonPreferences.set(state.activeWorldId, value);
        return true;
      }
      function setMapSeason(value) {
        const view = state.mapCatalog.find(row => row.id === state.activeLayer);
        const choices = mapSeason(view);
        if (!choices?.options.some(row => row.key === value)) return false;
        restoreMapSeason(view, value);
        if (windSeason(view)) return selectMapView(`wind_${value}`);
        refreshActiveDynamicMap();
        return true;
      }
      let initialized = false;
      let displayVersion = 0;
      let pictureListeners = null;
      let drawFailure = null;
      let catalogVersion = 0;
      // The world whose home view (the author's own imported picture, when
      // they chose to keep it as the map) has already been opened once; after
      // that the author's own choice of view stands.
      let homeViewShownFor = null;
      let creationVersion = 0;
      const pictures = context.pictureCache
        || createPictureCache({ Image: context.Image || win.Image, deviceMemory: win.navigator?.deviceMemory });
      let picturesWorldId = null;
      let prefetchTimer = null;
      let presentationPause = null;
      const discovery = (context.mapDiscovery || win.AtlasMapDiscovery)?.create({
        state, storage: context.storage, document: doc, window: win,
        onChange: () => renderMapCatalog({reveal: false}),
      });
      /* Maps by question (map-tasks.js) is a World workspace asset, so it
         arrives after this controller is made: it is created on first use,
         by when opening a world has loaded it. */
      let tasks = null;
      function refreshFocusOrder() {
        if (state.mapCatalog.length) renderMapCatalog({reveal: false});
      }
      function mapTasks() {
        if (!tasks) {
          tasks = (context.mapTasks || win.AtlasMapTasks)?.create({
            state, document: doc, window: win, storage: context.storage, escapeHtml,
            surfaceDepth: () => context.surfaceDepth,
            recentViews: () => discovery?.recent?.() || [],
            selectMapView: viewId => selectMapView(viewId, {revealIn: 'shortlist'}),
          }) || null;
          if (tasks && initialized) tasks.init();
        }
        return tasks;
      }

      function releasePresentationDrawing(owner = presentationPause) {
        if (!owner || owner.released) return;
        owner.released = true;
        if (presentationPause === owner) presentationPause = null;
        owner.release?.();
      }

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      /* Every picture the map shows is held, so the next visit to it -- the
         plain sheet or the denser drawing that replaced it -- is instant. */
      function handleActiveMapLoad() {
        const src = elements.activeMapImg?.getAttribute?.('src');
        if (!src || !state.activeWorldId) return;
        if (picturesWorldId !== state.activeWorldId) {
          pictures.clear();
          picturesWorldId = state.activeWorldId;
        }
        pictures.keep(src);
        schedulePrefetch();
      }

      /* While the author looks at a map, its neighbours in the list are
         fetched and decoded in the background -- saved sheets only, which
         cost a file read; nothing is drawn on the author's behalf. */
      const PREFETCH_MAX_PIXELS = 4.2e6;

      function cheapToPrefetch(view) {
        if (!view?.available || view.dynamic) return false;
        const url = mapViewUrl(view);
        if (!url || !url.includes('/file/') || /[?&]appearance=/.test(url)) return false;
        const size = view.resolution?.source_dimensions;
        const pixels = Number(size?.width) * Number(size?.height);
        return Number.isFinite(pixels) && pixels > 0 && pixels <= PREFETCH_MAX_PIXELS;
      }

      function schedulePrefetch() {
        if (prefetchTimer) (context.clearTimeout || clearTimeout)(prefetchTimer);
        prefetchTimer = setTimeoutFn(() => {
          prefetchTimer = null;
          const views = catalogViewsForGroup(state.activeMapGroup);
          const index = views.findIndex(view => view.id === state.activeLayer);
          if (index < 0) return;
          for (const view of [views[index + 1], views[index - 1]]) {
            if (cheapToPrefetch(view)) pictures.keep(mapViewUrl(view), { low: true });
          }
        }, 700);
      }

      function rememberedViews() {
        try {
          const saved = JSON.parse(
            sessionStorage?.getItem(MAP_VIEW_SESSION_KEY) || '{}');
          return saved && typeof saved === 'object' ? saved : {};
        } catch (_error) { return {}; }
      }

      /* A fresh open of a world: forget the map it was left on and treat
         the next catalogue load as an arrival, so it shows the world's home
         view even when the same world is opened again. */
      function forgetView(worldId) {
        if (homeViewShownFor === worldId) homeViewShownFor = null;
        if (!worldId || !sessionStorage) return;
        try {
          const saved = rememberedViews();
          if (!(worldId in saved)) return;
          delete saved[worldId];
          sessionStorage.setItem(MAP_VIEW_SESSION_KEY, JSON.stringify(saved));
        } catch (_error) { /* nothing remembered, nothing to forget */ }
      }

      function rememberView(worldId, viewId) {
        if (!worldId || !viewId || !sessionStorage) return;
        try {
          sessionStorage.setItem(MAP_VIEW_SESSION_KEY, JSON.stringify(
            { ...rememberedViews(), [worldId]: viewId }));
        } catch (_error) { /* a full or blocked store only costs the memory */ }
      }

      function setMapFiltering(image, filtering) {
        if (!image) return;
        image.classList.toggle('is-filtering', Boolean(filtering));
        if (filtering) image.setAttribute('aria-busy', 'true');
        else image.removeAttribute('aria-busy');
      }

      function handleRefreshActiveMap(event) {
        refreshActiveDynamicMap(event.detail || {});
      }

      async function handleHomeFateChanged(event) {
        const id = event.detail?.worldId;
        if (!id || id !== state.activeWorldId) return;
        pictures.clear();
        state.historicalMapData = null;
        if (await loadMapCatalog() && state.activeWorldId === id) selectMapView('natural_colour');
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        discovery?.init();
        mapTasks()?.init();
        elements.layerBar?.addEventListener?.('click', handleLayerClick);
        node('map-key-toggle')?.addEventListener?.('click', handleKeyViewClick);
        node('active-map-related')?.addEventListener?.('click', handleRelatedClick);
        elements.mapCategoryBar?.addEventListener?.('click', handleCategoryClick);
        elements.mapEvidenceFilter?.addEventListener?.(
          'change', handleEvidenceFilterChange);
        elements.mapProjectionSelect?.addEventListener?.(
          'change', handleProjectionChange);
        node('map-style-select')?.addEventListener?.('change', handleMapStyleChange);
        node('map-name-style')?.addEventListener?.('input', previewNameStyle);
        node('map-name-style')?.addEventListener?.('change', saveNameStyle);
        node('map-shallows-select')?.addEventListener?.('change', handleShallowsChange);
        node('map-planet-palette-select')?.addEventListener?.('change', handlePlanetPaletteChange);
        node('map-realm-palette-select')?.addEventListener?.('change', handleRealmPaletteChange);
        node('btn-map-look-defaults')?.addEventListener?.('click', saveLookDefaults);
        doc.addEventListener?.('cartovox:own-map', refreshFocusOrder);
        doc.addEventListener?.('cartovox:home-fate', handleHomeFateChanged);
        doc.addEventListener?.('cartovox:colour-ramps-changed', handleColourRampsChanged);
        doc.addEventListener?.('atlas:refresh-active-map', handleRefreshActiveMap);
        for (const id of ['map-dymaxion-edit', 'planet-dymaxion-edit']) node(id)?.addEventListener?.('click', openDymaxion);
        node('map-polyhedral-turn-select')?.addEventListener?.('change', handlePolyhedralTurnChange);
        node('map-meridian-range')?.addEventListener?.('input', handleMeridianInput);
        node('map-meridian-range')?.addEventListener?.('change', handleMeridianChange);
        node('map-meridian-ocean')?.addEventListener?.('click', handleMeridianOcean);
        // The Rivers aid is made by map-extras.js and moved into the View
        // menu by the dock, so it is heard wherever it ends up.
        doc.addEventListener?.('click', handleRiversClick);
        elements.layerScrollPrev?.addEventListener?.('click', handlePrevious);
        elements.layerScrollNext?.addEventListener?.('click', handleNext);
        // A legend that opens under the Maps list moves the list's floor;
        // keep the map just chosen in view above it.
        win.addEventListener?.('atlas:workspace-focus-changed', refreshFocusOrder);
        win.addEventListener?.('atlas:map-readout-resized', revealActiveLayerButton);
        // The drawer's floor can also move a moment after that event (its
        // placement settles on the new legend), which left the shortlist
        // row just pressed half under the legend at 1280 x 720. For a short
        // while after a choice, a drawer that changes size reveals it again.
        const library = node('generated-map-library');
        if (library && win.ResizeObserver) {
          libraryResize = new win.ResizeObserver(() => {
            if (Date.now() < revealUntil) revealActiveLayerButton();
          });
          libraryResize.observe(library);
        }
        elements.layerBar?.addEventListener?.(
          'scroll', updateLayerScrollControls, { passive: true });
        elements.layerBar?.addEventListener?.('keydown', handleLayerKey);
        elements.mapCategoryBar?.addEventListener?.(
          'keydown', handleCategoryKey);
        win.addEventListener?.('resize', updateLayerScrollControls);
        win.addEventListener?.('atlas:interface-language-changed', sayActiveMapNames);
        elements.mapLayerLegend?.addEventListener?.(
          'click', handleLegendClick);
        elements.mapLayerLegend?.addEventListener?.(
          'change', handleLegendChange);
        elements.mapLayerLegend?.addEventListener?.(
          'input', handleLegendInput);
        elements.mapLayerLegend?.addEventListener?.(
          'keydown', handleLegendKey);
        elements.activeMapImg?.addEventListener?.('load', handleActiveMapLoad);
        return controller;
      }

      function dispose() {
        displayVersion += 1;
        seasonPreferences.clear();
        releasePresentationDrawing();
        if (!initialized) return;
        initialized = false;
        discovery?.dispose();
        tasks?.dispose();
        catalogVersion += 1;
        creationVersion += 1;
        elements.mapProjectionSelect?.removeEventListener?.('change', handleProjectionChange);
        node('map-style-select')?.removeEventListener?.('change', handleMapStyleChange);
        node('map-name-style')?.removeEventListener?.('input', previewNameStyle);
        node('map-name-style')?.removeEventListener?.('change', saveNameStyle);
        node('map-shallows-select')?.removeEventListener?.('change', handleShallowsChange);
        node('map-planet-palette-select')?.removeEventListener?.('change', handlePlanetPaletteChange);
        node('map-realm-palette-select')?.removeEventListener?.('change', handleRealmPaletteChange);
        node('btn-map-look-defaults')?.removeEventListener?.('click', saveLookDefaults);
        doc.removeEventListener?.('cartovox:own-map', refreshFocusOrder);
        doc.removeEventListener?.('cartovox:home-fate', handleHomeFateChanged);
        doc.removeEventListener?.('cartovox:colour-ramps-changed', handleColourRampsChanged);
        doc.removeEventListener?.('atlas:refresh-active-map', handleRefreshActiveMap);
        for (const id of ['map-dymaxion-edit', 'planet-dymaxion-edit']) node(id)?.removeEventListener?.('click', openDymaxion);
        node('map-polyhedral-turn-select')?.removeEventListener?.('change', handlePolyhedralTurnChange);
        node('map-meridian-range')?.removeEventListener?.('input', handleMeridianInput);
        node('map-meridian-range')?.removeEventListener?.('change', handleMeridianChange);
        node('map-meridian-ocean')?.removeEventListener?.('click', handleMeridianOcean);
        doc.removeEventListener?.('click', handleRiversClick);
        win.removeEventListener?.('atlas:workspace-focus-changed', refreshFocusOrder);
        win.removeEventListener?.('atlas:map-readout-resized', revealActiveLayerButton);
        libraryResize?.disconnect?.();
        libraryResize = null;
        win.removeEventListener?.('atlas:interface-language-changed', sayActiveMapNames);
        elements.layerBar?.removeEventListener?.('click', handleLayerClick);
        node('map-key-toggle')?.removeEventListener?.('click', handleKeyViewClick);
        node('active-map-related')?.removeEventListener?.('click', handleRelatedClick);
        elements.mapCategoryBar?.removeEventListener?.(
          'click', handleCategoryClick);
        elements.mapEvidenceFilter?.removeEventListener?.(
          'change', handleEvidenceFilterChange);
        elements.layerScrollPrev?.removeEventListener?.('click', handlePrevious);
        elements.layerScrollNext?.removeEventListener?.('click', handleNext);
        elements.layerBar?.removeEventListener?.(
          'scroll', updateLayerScrollControls, { passive: true });
        elements.layerBar?.removeEventListener?.('keydown', handleLayerKey);
        elements.mapCategoryBar?.removeEventListener?.(
          'keydown', handleCategoryKey);
        win.removeEventListener?.('resize', updateLayerScrollControls);
        elements.mapLayerLegend?.removeEventListener?.(
          'click', handleLegendClick);
        elements.mapLayerLegend?.removeEventListener?.(
          'change', handleLegendChange);
        elements.mapLayerLegend?.removeEventListener?.(
          'input', handleLegendInput);
        elements.mapLayerLegend?.removeEventListener?.(
          'keydown', handleLegendKey);
        elements.activeMapImg?.removeEventListener?.('load', handleActiveMapLoad);
        if (prefetchTimer) (context.clearTimeout || clearTimeout)(prefetchTimer);
        prefetchTimer = null;
        pictures.clear();
      }

      function handleLayerClick(event) {
        const keyButton = event.target?.closest?.('[data-map-key]');
        if (keyButton) {
          if (!keyButton.disabled) toggleMapKey(keyButton.dataset.mapKey);
          return;
        }
        let button = event.target?.closest?.(
          '[data-map-atlas-variant], .layer-btn');
        // An atlas card is one target: a click on its blank ground, beside
        // the chips, opens the plate its name row would.
        if (!button) {
          const entry = event.target?.closest?.('.atlas-map-entry');
          button = entry?.querySelector?.('.layer-btn') || null;
        }
        if (!button || button.disabled) return;
        if (button.dataset.createMapView) {
          const view = state.mapCatalog.find(
            item => item.id === button.dataset.createMapView);
          createMapView(view);
          return;
        }
        selectMapView(button.dataset.layer);
      }

      function handleKeyViewClick() { toggleMapKey(state.activeLayer); }

      function toggleMapKey(viewId) {
        const view = state.mapCatalog.find(row => row.id === viewId);
        if (!view?.available || !view.url) return false;
        KeyView.set(state, view, !KeyView.enabled(state, view));
        if (KeyView.enabled(state, view)) win.mapEditor?.cancelGesture?.('Changed to Key sheet');
        const stage = node('map-container');
        if (stage) stage.scrollTop = 0;
        selectMapView(viewId);
        syncProjectionControl();
        return true;
      }

      function keyViewButton(view) {
        const keyed = KeyView.enabled(state, view);
        return `<button type="button" class="map-key-toggle" data-map-key="${escapeHtml(view.id)}"
          aria-pressed="${keyed}" ${view.available && view.url ? '' : 'disabled'}
          aria-label="${escapeHtml(t('{map} key view', { map: t(view.title) }))}"
          title="${escapeHtml(keyed ? t('Return to the normal map') : t('Show the key inside the map'))}" data-i18n="Key">Key</button>`;
      }

      function handleCategoryClick(event) {
        const retry = event.target?.closest?.('[data-retry-map-catalog]');
        if (retry) {
          loadMapCatalog(null, undefined, { keepCurrentDrawing: Boolean(state.mapCatalog.length) });
          return;
        }
        const button = event.target?.closest?.('.map-category-btn');
        if (!button) return;
        // Favourites are a category of their own (map-discovery.js); any
        // other category leaves them.
        if (button.dataset.mapList === 'favourites') {
          discovery?.showList('favourites');
          return;
        }
        const leaving = discovery?.listing?.() === 'favourites';
        if (leaving) discovery.showList('all');
        if (leaving && button.dataset.mapGroup === state.activeMapGroup) return;
        selectMapGroup(button.dataset.mapGroup);
      }

      function mapEvidence(view) {
        return view?.contract?.evidence || null;
      }

      function mapMatchesEvidence(view, evidenceClass = state.mapEvidenceFilter) {
        if (!evidenceClass || evidenceClass === 'all') return true;
        return (mapEvidence(view)?.included_classes || []).includes(
          evidenceClass);
      }

      function handleEvidenceFilterChange(event) {
        const value = String(event.target?.value || 'all');
        const allowed = new Set([
          'all', ...(state.mapEvidenceClasses || []).map(row => row.id),
        ]);
        state.mapEvidenceFilter = allowed.has(value) ? value : 'all';
        const active = state.mapCatalog.find(
          view => view.id === state.activeLayer && view.available);
        if (!active || !mapMatchesEvidence(active)) {
          const replacement = state.mapCatalog.find(
            view => view.available && mapMatchesEvidence(view));
          if (replacement) {
            selectMapView(replacement.id);
            return;
          }
        }
        renderMapCatalog();
      }

      function handlePrevious() {
        scrollLayerViews(-1);
      }

      function handleNext() {
        scrollLayerViews(1);
      }

      /* The Maps list is a toolbar of maps: it reads across as a bar and
         down as the library's column, so both pairs of arrows move. */
      function handleLayerKey(event) {
        handleTablistKey(event, '.layer-btn', { vertical: true });
      }

      function handleCategoryKey(event) {
        handleTablistKey(event, '.map-category-btn');
      }

      /* A continent or region map open over the World map shows its own
         view's key in the World map's (continent-maps.js `legendView`):
         its choices change that map. */
      function continentMap() {
        const continent = context.window?.AtlasContinentMaps?.instance;
        return continent?.legendView?.() !== undefined ? continent : null;
      }

      function legendView() {
        const continent = continentMap();
        if (continent) return continent.legendView();
        return state.mapCatalog.find(item => item.id === state.activeLayer);
      }

      function refreshLegendView() {
        const continent = continentMap();
        if (continent) continent.refreshChoices();
        else refreshActiveDynamicMap();
      }

      let wildlifeEditor = null;

      async function selectSavedSpecies(worldId, key) {
        if (!await loadMapCatalog() || state.activeWorldId !== worldId) return;
        const view = legendView();
        if (!key || view?.id !== 'species_ranges' || continentMap()) return;
        const filter = dynamicMapFilter(view);
        filter.parameters.species = key;
        filter.browse = {};
        refreshLegendView();
      }

      async function showSpecies(key) {
        const worldId = state.activeWorldId;
        if (!worldId || (!state.mapCatalog.length && !await loadMapCatalog()) || state.activeWorldId !== worldId) return false;
        const view = state.mapCatalog.find(row => row.id === 'species_ranges' && row.available);
        const species = view?.dynamic?.parameters?.find(row => row.key === 'species');
        if (!species?.options?.some(row => row.key === key)) return false;
        const filter = dynamicMapFilter(view);
        filter.parameters.species = key;
        filter.variant = 'suitability';
        filter.browse = {};
        if (continentMap()) win.AtlasContinentMaps?.instance?.close?.();
        context.openMapLibrary?.();
        return selectMapView(view.id);
      }

      function handleLegendClick(event) {
        if (event.target?.closest?.('[data-make-biome]')) {
          context.openBiomeEditor?.();
          return;
        }
        const speciesAction = event.target?.closest?.('[data-wildlife-action]');
        if (speciesAction) {
          const worldId = state.activeWorldId;
          /* One editor serves this legend and the Compendium's Species tab
             (web/app-compendium-editing.js); the map's pick follows a save. */
          const hosted = context.openSpeciesEditor;
          if (hosted) {
            const { wildlifeAction, wildlifeSpecies } = speciesAction.dataset;
            const parameter = legendView()?.dynamic?.parameters?.find(row => row.key === 'species');
            const selected = parameter?.options?.find(row => row.key === wildlifeSpecies);
            if (worldId) {
              hosted(wildlifeAction, wildlifeSpecies, {
                broadRange: Boolean(selected?.broad_range),
                onApply: (id, key) => selectSavedSpecies(id, key),
              });
            }
            return;
          }
          wildlifeEditor ||= win.AtlasAuthorSpecies?.create({
            document: doc, worldId: () => state.activeWorldId, request, escapeHtml,
            onApply: (id, key, saved) => {
              if (saved?.species) {
                doc.dispatchEvent(new win.CustomEvent('atlas:wildlife-saved', {
                  detail: {worldId: id, species: saved.species},
                }));
              }
              if (saved?.lore_changed) context.refreshMarketLore?.();
              if (saved?.incomplete?.length) context.announce?.('failed', saved.incomplete.join(' '));
              return selectSavedSpecies(id, key);
            },
            onBiome: state.activeWorldData?.flat_world ? null : context.openBiomeEditor,
            onSignatureEdit: context.rebuildForSignatureEdit,
          });
          const { wildlifeAction, wildlifeSpecies } = speciesAction.dataset;
          const parameter = legendView()?.dynamic?.parameters?.find(row => row.key === 'species');
          const selected = parameter?.options?.find(row => row.key === wildlifeSpecies);
          if (worldId) wildlifeEditor?.open(wildlifeAction, wildlifeSpecies, Boolean(selected?.broad_range));
          return;
        }
        const action = event.target?.closest?.('[data-map-filter-action]');
        if (!action) return;
        const view = legendView();
        const filter = dynamicMapFilter(view);
        if (!filter) return;
        if (action.dataset.mapFilterAction === 'collapse') {
          setMapClassesCollapsed(!mapClassesAreCollapsed());
          context.renderMapLayerLegend?.(view);
          return;
        }
        if (action.dataset.mapFilterAction === 'expand') {
          filter.expanded = !filter.expanded;
          context.renderMapLayerLegend?.(view);
          return;
        }
        const keys = (view.dynamic.categories || []).map(
          category => category.key);
        // All leaves on the World map's classes a continent's own list
        // does not show.
        filter.selected = action.dataset.mapFilterAction === 'all'
          ? new Set([...filter.selected, ...keys]) : new Set();
        refreshLegendView();
      }

      function handleLegendChange(event) {
        const input = event.target;
        const view = legendView();
        if (input.matches?.('[data-map-season]')
            || (input.dataset?.mapParameter === 'season' && seasonParameter(view))) {
          setMapSeason(input.value);
          continentMap()?.refreshChoices?.();
          return;
        }
        const filter = dynamicMapFilter(view);
        if (!filter) return;
        if (input.matches?.('[data-map-variant]')) {
          filter.variant = input.dataset.mapVariant;
          refreshLegendView();
        } else if (input.matches?.('[data-map-parameter-group]')) {
          // A group narrows the list; the map keeps what it shows until a
          // species is chosen.
          browseState(filter, input.dataset.mapParameterGroup).group = input.value;
          context.renderMapLayerLegend?.(view);
        } else if (input.matches?.('[data-map-parameter]')) {
          if (!filter.parameters) filter.parameters = {};
          filter.parameters[input.dataset.mapParameter] = input.value;
          if (input.dataset.mapParameter === 'palette') {
            try { storage?.setItem(`cartovox.mapPalette.${view.id}`, input.value); } catch (_) { /* Session choice still applies. */ }
          }
          if (view.id === 'species_ranges' && input.dataset.mapParameter === 'compare_species'
              && input.value === 'none') filter.variant = 'suitability';
          refreshLegendView();
        } else if (input.matches?.('[data-map-class]')) {
          if (input.checked) filter.selected.add(input.dataset.mapClass);
          else filter.selected.delete(input.dataset.mapClass);
          refreshLegendView();
        } else if (input.matches?.('[data-map-overlay]')) {
          filter.overlays[input.dataset.mapOverlay] = input.checked;
          refreshLegendView();
        }
      }

      /* Search and group of a browsable parameter (the species picker),
         kept on the view's filter so they survive every redraw of the key. */
      function browseState(filter, key) {
        if (!filter.browse) filter.browse = {};
        if (!filter.browse[key]) filter.browse[key] = { query: '', group: '' };
        return filter.browse[key];
      }

      function handleLegendInput(event) {
        const input = event.target;
        if (!input?.matches?.('[data-map-parameter-search]')) return;
        const view = legendView();
        const filter = dynamicMapFilter(view);
        if (!filter) return;
        browseState(filter, input.dataset.mapParameterSearch).query = input.value;
        context.renderMapLayerLegend?.(view);
      }

      /* Enter in the search shows its first match; Escape clears a search
         before it closes anything else. */
      function handleLegendKey(event) {
        const input = event.target;
        if (!input?.matches?.('[data-map-parameter-search]')) return;
        const view = legendView();
        const filter = dynamicMapFilter(view);
        if (!filter) return;
        const key = input.dataset.mapParameterSearch;
        if (event.key === 'Enter') {
          event.preventDefault();
          const first = input.dataset.firstMatch;
          if (!first || filter.parameters?.[key] === first) return;
          if (!filter.parameters) filter.parameters = {};
          filter.parameters[key] = first;
          refreshLegendView();
        } else if (event.key === 'Escape' && input.value) {
          event.preventDefault();
          event.stopPropagation();
          browseState(filter, key).query = '';
          context.renderMapLayerLegend?.(view);
        }
      }

      function setMapActionLink(link, href, downloadName = null) {
        if (!link) return;
        if (!href) {
          link.href = '#';
          link.classList.add('disabled');
          interactionState?.setDisabled?.(
            link, true,
            'Open a saved world and choose an available map first.');
          link.removeAttribute('download');
          return;
        }
        // Plates and city plans are kept as WebP; their PNG address serves
        // the same pixels as a PNG, which is what a download names them.
        link.href = downloadName && /\.png$/i.test(downloadName)
          ? String(href).replace(/\.webp(?=$|[?#])/i, '.png') : href;
        link.classList.remove('disabled');
        interactionState?.setDisabled?.(link, false);
        if (downloadName) link.setAttribute('download', downloadName);
      }

      function clearMapCatalog(label = 'No world open', options = {}) {
        seasonPreferences.clear();
        node('tab-studio')?.classList?.remove('key-view-open');
        node('map-viewport')?.classList?.remove('is-key-view', 'is-species-map');
        const stage = node('map-container');
        if (stage) stage.scrollTop = 0;
        const keyButton = node('map-key-toggle');
        if (keyButton) { keyButton.disabled = true; keyButton.setAttribute('aria-pressed', 'false'); }
        renderRelatedMaps(null);
        state.mapPresentation = null;
        syncProjectionControl();
        context.cancelMapDetailRequest?.();
        state.mapCatalog = [];
        state.mapCatalogGroups = [];
        state.mapCatalogTasks = [];
        state.mapEvidenceClasses = [];
        state.mapEvidenceFilter = 'all';
        state.activeMapGroup = 'terrain';
        state.activeLayer = 'relief';
        discovery?.render(0);
        mapTasks()?.render();
        if (elements.mapCategoryBar) {
          elements.mapCategoryBar.innerHTML = '';
          elements.mapCategoryBar.hidden = false;
        }
        if (elements.mapEvidenceFilter) {
          elements.mapEvidenceFilter.innerHTML =
            '<option value="all" data-i18n="All map methods">All map methods</option>';
          elements.mapEvidenceFilter.value = 'all';
          elements.mapEvidenceFilter.disabled = true;
        }
        renderActiveMapEvidence(null);
        context.renderMapInteractionPoints?.(null);
        if (elements.layerBar) {
          elements.layerBar.innerHTML = '<button class="layer-btn active" data-layer="relief" aria-pressed="true" tabindex="0" aria-controls="map-viewport" data-i18n="Physical relief">Physical relief</button>';
          elements.layerBar.scrollLeft = 0;
        }
        requestFrame(updateLayerScrollControls);
        if (elements.activeMapViewTitle) {
          elements.activeMapViewTitle.textContent = t(label);
        }
        if (elements.activeMapViewDescription) {
          elements.activeMapViewDescription.textContent = options.message
            || (state.activeWorldId
              ? t('The generated map catalogue could not be loaded.')
              : t('Generate or open a full world to browse every rendered map.'));
        }
        if (elements.mapViewCount) elements.mapViewCount.textContent = t(label);
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent = state.activeWorldId
            ? t('Generated map catalogue unavailable')
            : t('Preview only · generate this world for cell inspection');
        }
        setMapActionLink(elements.btnOpenCurrentMap, null);
        setMapActionLink(elements.btnDownloadCurrentMap, null);
        if (elements.btnDownloadMapProvenance) {
          elements.btnDownloadMapProvenance.disabled = true;
        }
        if (elements.mapDetailSelect) {
          elements.mapDetailSelect.value = 'original';
          interactionState?.setDisabled?.(
            elements.mapDetailSelect, true,
            state.activeWorldId
              ? 'Map detail is unavailable until the saved map catalogue reconnects.'
              : 'Open a saved, rerenderable map before choosing drawing detail.');
        }
        if (elements.mapDetailControl) {
          const hint = t('Open a saved world to choose map detail.');
          const control = elements.mapDetailControl;
          if (control.getAttribute?.('data-tip') !== hint && control.title !== hint) control.title = hint;
        }
        context.renderMapLayerLegend?.(null);
        if (elements.activeMapImg && state.activeWorldId) {
          elements.activeMapImg.removeAttribute('src');
          elements.activeMapImg.alt = '';
        }
        state.mapDetailActiveScale = null;
        state.mapDetailActiveUrl = null;
        context.updateMapResolutionBadge?.(null);
        if (options.retry) offerCatalogueRetry(options);
      }

      function offerCatalogueRetry(options) {
        const categories = elements.mapCategoryBar;
        if (categories && !categories.querySelector?.('[data-retry-map-catalog]')) {
          categories.insertAdjacentHTML('beforeend', `
            <button type="button" class="btn btn-ghost btn-sm"
                    data-retry-map-catalog data-i18n="Retry maps">Retry maps</button>`);
        }
        context.announce?.(
          'retrying', options.title || 'Saved maps are temporarily unavailable',
          options.message || 'CartoVox could not reach the saved map catalogue.',
          options.recovery || 'The map files remain on disk. Retry now, or restart CartoVox and open this world again.');
      }

      /* Essentials keeps the ten maps a world is actually read from. The
         other thirty-five are generated and saved exactly as before; they
         are one click away, and the library says how many it is holding. */
      function mapMatchesDepth(view, { held = false } = {}) {
        const depth = context.surfaceDepth;
        if (!depth) return true;
        if (!held && depth.isEntryRevealed?.(`map:${view?.id}`)) return true;
        // "More maps" shows the held-back maps here for this session; the
        // depth itself stays Essentials. `held` asks what Essentials holds
        // whether or not they are being shown, which is what the entry counts.
        if (!held && depth.isRevealed?.('maps')) return true;
        // Whatever is on screen stays reachable: changing depth must never
        // strand an author on a map its own library denies exists.
        if (view?.id && view.id === state.activeLayer) return true;
        return !depth.hidesMap?.(view?.id);
      }

      /* Whether the map showing draws a layer: every layer on the World
         map, a continent's, region's or disc's own while one is open (one
         map shell, map-shell.js). */
      function offeredHere(view) {
        return (context.window || globalThis).AtlasMapShell?.instance?.offers?.(view.id) ?? true;
      }

      function shownViews() {
        return state.mapCatalog.filter(
          view => mapMatchesEvidence(view) && mapMatchesDepth(view) && offeredHere(view));
      }

      function catalogViewsForGroup(groupId) {
        return shownViews().filter(view => view.group === groupId);
      }

      function mapLibraryEntriesForGroup(groupId, views = shownViews()) {
        return workspace?.catalogueEntries?.(views, groupId) || [];
      }

      /* One view can become several library entries -- four seasons, a set
         of plates -- so "N more maps" has to be counted in entries like the
         "N of M views" line beside it, or the two disagree in front of the
         reader by a dozen. */
      function heldBackEntryCount() {
        const depth = context.surfaceDepth;
        if (!depth) return 0;
        // Not `.filter(mapMatchesEvidence)`: filter passes the index as the
        // second argument, which this function reads as an evidence class.
        const all = state.mapCatalog.filter(view => mapMatchesEvidence(view) && offeredHere(view));
        const kept = all.filter(view => mapMatchesDepth(view, { held: true }));
        const count = views => state.mapCatalogGroups.reduce(
          (total, group) => total + mapLibraryEntriesForGroup(
            group.id, views).length, 0);
        return Math.max(0, count(all) - count(kept));
      }

      function mapViewKindLabel(view) {
        if (view.kind) return t(view.kind);
        const labels = {
          'seasonal-panel': t('4 seasons'),
          'legend-sheet': t('key'),
          'atlas-plate': t('plate'),
          projection: t('projection'),
          composite: t('sheet'),
        };
        return labels[view.layout] || '';
      }

      function updateLayerScrollControls() {
        const bar = elements.layerBar;
        if (!bar) return;
        const maxScroll = Math.max(0, bar.scrollWidth - bar.clientWidth);
        const hasOverflow = maxScroll > 2;
        if (elements.layerScrollPrev) {
          elements.layerScrollPrev.disabled = !hasOverflow
            || bar.scrollLeft <= 2;
        }
        if (elements.layerScrollNext) {
          elements.layerScrollNext.disabled = !hasOverflow
            || bar.scrollLeft >= maxScroll - 2;
        }
      }

      function scrollLayerViews(direction) {
        const bar = elements.layerBar;
        if (!bar) return;
        const distance = Math.max(220, Math.round(bar.clientWidth * 0.72));
        bar.scrollBy({ left: distance * direction, behavior: 'smooth' });
      }

      function handleTablistKey(event, selector, { vertical = false } = {}) {
        const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
        if (vertical) keys.push('ArrowUp', 'ArrowDown');
        if (!keys.includes(event.key)) return;
        const current = event.target.closest?.(selector);
        const tabs = Array.from(
          event.currentTarget.querySelectorAll(selector))
          .filter(tab => !tab.disabled && tab.getClientRects().length);
        if (!tabs.length) return;
        const index = current ? tabs.indexOf(current) : -1;
        let next;
        if (event.key === 'Home') next = 0;
        else if (event.key === 'End') next = tabs.length - 1;
        else if (index < 0) return;
        else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
          next = (index + 1) % tabs.length;
        }
        else next = (index - 1 + tabs.length) % tabs.length;
        event.preventDefault();
        tabs[next].focus();
        tabs[next].scrollIntoView({ block: 'nearest', inline: 'nearest' });
        tabs[next].click();
      }

      /* Which row "the map just chosen" is: a choice made in the question
         shortlist stays in view there, where the author is reading, rather
         than the library scrolling away to the same map in the full list. */
      let revealIn = 'list';
      // Until when a drawer resize reveals the map just chosen again.
      let revealUntil = 0;
      let libraryResize = null;

      function revealActiveLayerButton() {
        const active = (revealIn === 'shortlist'
          && node('map-task-views')?.querySelector?.('.map-task-view.active'))
          || elements.layerBar?.querySelector?.('.layer-btn.active');
        if (!active) {
          updateLayerScrollControls();
          return;
        }
        // The shortlist row is a short step from where the author pressed
        // it, and the list is drawn again as the map arrives: a smooth
        // scroll toward it was cut short there, leaving the row under the
        // legend, so it moves at once.
        active.scrollIntoView({
          behavior: revealIn === 'shortlist' ? 'auto' : 'smooth',
          block: 'nearest', inline: 'nearest',
        });
        setTimeoutFn(updateLayerScrollControls, 220);
      }

      /* A row's picture: this world's own map, or its key colours. */
      function layerThumb(view) {
        const url = thumbnailUrl(state.activeWorldId, view);
        const colours = keyColours(view);
        const bands = colours.length > 1
          ? ` style="background: linear-gradient(90deg, ${colours.map((colour, index) =>
            `${colour} ${Math.round(index * 100 / colours.length)}% ${Math.round((index + 1) * 100 / colours.length)}%`).join(', ')})"`
          : '';
        const image = url ? `<img alt="" decoding="async" data-thumb-src="${escapeHtml(url)}"${
          thumbnails.shown(url) ? ` src="${escapeHtml(url)}"` : ''}>` : '';
        return `<span class="layer-thumb${url ? '' : ' is-missing'}" aria-hidden="true"${bands}>${image}</span>`;
      }

      /* What the map shows, in one plain line under its name
         (world/map_catalog.py PLAIN_LINES and the shortlist's lines). */
      function layerLine(view) {
        const line = view?.line || '';
        return line ? `<span class="layer-line">${escapeHtml(t(line))}</span>` : '';
      }

      /* Why a map is not available: the server's English (world/map_catalog.py
         availability_contract) is its reason's sentences, then the map's
         description. Each is said in the reader's language; words the
         catalogue does not hold stay as sent. */
      function availabilityText(view) {
        const message = String(view.contract?.availability?.message || '');
        if (!message) return '';
        const description = String(view.description || '').trim();
        const head = description && message.endsWith(` ${description}`)
          ? message.slice(0, -description.length - 1) : message;
        const sentences = head.split(/(?<=\.)\s+(?=[A-Z])/).map(sentence => t(sentence));
        return [...sentences, ...(head === message ? [] : [t(description)])].join(' ');
      }

      function renderMapLibraryEntry(entry) {
        if (!entry.variantGroup) {
          const view = entry.views[0];
          const kind = view.render_state === 'deferred' ? t('Deferred · draws on open') : mapViewKindLabel(view);
          const name = t(view.title);
          const canCreate = Boolean(
            !view.available && view.create_action?.endpoint);
          const unavailable = (view.available || canCreate) ? '' : 'disabled';
          const title = (!view.available
            && availabilityText(view))
            || (view.description && t(view.description)) || (view.available
              ? name
              : t('{map} is not present in this saved world. Re-simulate it with the current version to create this view.', { map: name }));
          return `<div class="map-layer-entry"><div class="map-layer-name-row"><button type="button" class="layer-btn ${view.id === state.activeLayer ? 'active' : ''} ${canCreate ? 'can-create' : ''}"
                          data-layer="${escapeHtml(view.id)}"
                          ${canCreate ? `data-create-map-view="${escapeHtml(view.id)}"` : ''}
                          aria-pressed="${view.id === state.activeLayer}"
                          tabindex="${view.id === state.activeLayer ? '0' : '-1'}"
                          aria-controls="map-viewport" ${unavailable}
                          aria-label="${escapeHtml(name)}${kind ? ` (${escapeHtml(kind)})` : ''}"
                          title="${escapeHtml(title || name)}">
                    ${layerThumb(view)}<span class="layer-text"><span class="layer-name">${escapeHtml(name)}${canCreate
                      ? `<span class="view-kind">${escapeHtml(t(view.create_action.label || 'create'))}</span>`
                      : (kind ? `<span class="view-kind">${escapeHtml(kind)}</span>` : '')}</span>${layerLine(view)}</span>
                  </button>${keyViewButton(view)}</div></div>`;
        }

        const activeView = entry.views.find(
          view => view.id === state.activeLayer);
        const primary = activeView
          || entry.views.find(view => view.variant === 'named' && view.available)
          || entry.views.find(view => view.available)
          || entry.views.find(view => view.create_action?.endpoint)
          || entry.views[0];
        const active = Boolean(activeView);
        const kind = mapViewKindLabel(primary);
        const canCreatePrimary = Boolean(
          !primary.available && primary.create_action?.endpoint);
        const unavailable = (primary.available || canCreatePrimary)
          ? '' : 'disabled';
        const title = (!primary.available
          && availabilityText(primary))
          || (primary.description && t(primary.description)) || t(entry.title);
        const variants = entry.views.map(view => {
          const selected = view.id === state.activeLayer;
          const canCreate = Boolean(
            !view.available && view.create_action?.endpoint);
          const disabled = (view.available || canCreate) ? '' : 'disabled';
          const label = view.variant === 'unlabelled' ? t('No labels') : t('Labelled');
          const variantTitle = (!view.available
            && availabilityText(view))
            || (view.description && t(view.description)) || t(view.title);
          return `<button type="button"
                          class="map-atlas-variant ${selected ? 'active' : ''} ${canCreate ? 'can-create' : ''}"
                          data-map-atlas-variant data-layer="${escapeHtml(view.id)}"
                          ${canCreate ? `data-create-map-view="${escapeHtml(view.id)}"` : ''}
                          aria-pressed="${selected}" ${disabled}
                          title="${escapeHtml(variantTitle)}">
                    ${escapeHtml(label)}${canCreate ? '<span data-i18n="create">create</span>' : ''}
                  </button>`;
        }).join('');
        return `<div class="map-layer-entry atlas-map-entry ${active ? 'active' : ''}"
                     data-map-entry="${escapeHtml(entry.id)}">
                  <div class="map-layer-name-row"><button type="button" class="layer-btn ${active ? 'active' : ''} ${canCreatePrimary ? 'can-create' : ''}"
                          data-layer="${escapeHtml(primary.id)}"
                          ${canCreatePrimary ? `data-create-map-view="${escapeHtml(primary.id)}"` : ''}
                          aria-pressed="${active}"
                          tabindex="${active ? '0' : '-1'}"
                          aria-controls="map-viewport" ${unavailable}
                          aria-label="${escapeHtml(t(entry.title))}${kind ? ` (${escapeHtml(kind)})` : ''}"
                          title="${escapeHtml(title)}">
                    ${layerThumb(primary)}<span class="layer-text"><span class="layer-name">${escapeHtml(t(entry.title))}${kind
                      ? `<span class="view-kind">${escapeHtml(kind)}</span>` : ''}</span>${layerLine(primary)}</span>
                  </button>${keyViewButton(primary)}</div>
                  <div class="map-atlas-variants" role="group"
                       aria-label="${escapeHtml(t('{map} lettering', { map: t(entry.title) }))}">
                    ${variants}
                  </div>
                </div>`;
      }

      function renderEvidenceFilter() {
        const select = elements.mapEvidenceFilter;
        if (!select) return;
        const counts = new Map((state.mapEvidenceClasses || []).map(
          row => [row.id, state.mapCatalog.filter(view =>
            (mapEvidence(view)?.included_classes || []).includes(row.id)
          ).length]));
        if (state.mapEvidenceFilter !== 'all'
            && !counts.get(state.mapEvidenceFilter)) {
          state.mapEvidenceFilter = 'all';
        }
        select.innerHTML = [
          `<option value="all">${escapeHtml(t('All methods ({count})', { count: state.mapCatalog.length }))}</option>`,
          ...(state.mapEvidenceClasses || []).map(row => {
            const count = counts.get(row.id) || 0;
            return `<option value="${escapeHtml(row.id)}" ${count ? '' : 'disabled'}
              title="${escapeHtml(t(row.description || ''))}">
              ${escapeHtml(t(row.label))} (${count})
            </option>`;
          }),
        ].join('');
        select.value = state.mapEvidenceFilter;
        select.disabled = !state.mapCatalog.length;
      }

      function renderActiveMapEvidence(view) {
        const raw = mapEvidence(view);
        const evidence = globalThis.AtlasInterfaceLanguage?.sayAll?.(raw) ?? raw;
        const projection = view?.projection || view?.contract?.projection;
        if (elements.activeMapEvidenceClass) {
          elements.activeMapEvidenceClass.textContent = evidence?.primary_label
            || t('Unavailable');
          elements.activeMapEvidenceClass.title =
            evidence?.classification_summary || '';
        }
        if (elements.activeMapEvidenceDefinition) {
          elements.activeMapEvidenceDefinition.textContent =
            evidence?.classification_summary
            || t('This map does not yet publish an evidence classification.');
        }
        if (elements.activeMapEvidenceScale) {
          elements.activeMapEvidenceScale.textContent = evidence?.scale?.statement
            || t('Open a saved map to see scale.');
        }
        if (elements.activeMapProjection) {
          const shortProjection = String(projection?.label || '').split(' (')[0];
          elements.activeMapProjection.textContent = shortProjection
            ? t('Projection · {projection}', { projection: shortProjection }) : t('Projection unavailable');
          // What the projection keeps and loses, in the reader's language
          // (world/map_catalog.py PROJECTION_PRESENTATIONS); its kind is
          // filed under the projection context ("perspective|projection").
          const opening = text => text.charAt(0).toLocaleUpperCase() + text.slice(1);
          elements.activeMapProjection.title = projection
            ? `${opening(t(`${projection.property}|projection`))}. ${opening(t(projection.coverage))}. ${t(projection.distortion)}`
            : '';
        }
        if (elements.activeMapEvidenceLimitation) {
          elements.activeMapEvidenceLimitation.textContent = evidence
            ? (evidence.known_limitations || []).slice(0, 2).join(' ')
            : t('Known limitations will appear here.');
        }
        if (elements.activeMapEvidence) {
          elements.activeMapEvidence.dataset.evidenceClass =
            evidence?.primary_class || 'unavailable';
        }
      }

      /* The maps worth opening next (the catalogue's `related`), as one row
         of buttons under How this map was made. */
      function renderRelatedMaps(view) {
        const box = node('active-map-related');
        const list = node('active-map-related-list');
        if (!box || !list) return;
        const rows = (view?.related || [])
          .map(id => state.mapCatalog.find(row => row.id === id && row.available))
          .filter(Boolean);
        box.hidden = !rows.length;
        list.innerHTML = rows.map(row => `<button type="button" class="map-related-chip"
          data-tip="${escapeHtml(t(row.description || row.line || 'Open {name}', {name: t(row.title)}))}"
          data-map-related="${escapeHtml(row.id)}">${escapeHtml(t(row.title))}</button>`).join('');
      }

      function handleRelatedClick(event) {
        const id = event.target?.closest?.('[data-map-related]')?.dataset.mapRelated;
        if (id) selectMapView(id);
      }

      function visibleInteractionPoints(view) {
        const points = view?.interaction_points || [];
        if (!view?.dynamic || !points.length) return points;
        const filter = dynamicMapFilter(view);
        return points.filter(point => !point.overlay_key
          || filter?.overlays?.[point.overlay_key] !== false);
      }

      function renderInteractionPoints(view) {
        if (!view) {
          context.renderMapInteractionPoints?.(null);
          return;
        }
        context.renderMapInteractionPoints?.({
          ...view,
          interaction_points: visibleInteractionPoints(view),
        });
      }

      /* Both bars are drawn afresh on every change. A control in the map
         list (a map, its Make button, More maps) keeps the keyboard's focus
         through it (shared-helpers.js keepFocus); a category tab hands it to
         the tab now chosen, as tabs do. */
      function renderMapCatalog(options) {
        const keep = (context.window || globalThis).AtlasHelpers?.keepFocus;
        if (keep && doc.activeElement?.closest?.('#layer-bar')) keep(doc, () => drawMapCatalog(options));
        else drawMapCatalog(options);
      }

      function drawMapCatalog({reveal = true} = {}) {
        discovery?.syncWorld();
        context.surfaceDepth?.paintPins?.();
        const focusedBar = doc.activeElement?.closest?.('#map-category-bar')?.id || null;
        const groups = state.mapCatalogGroups.filter(group =>
          catalogViewsForGroup(group.id).length > 0);
        const leading = win.AtlasWorkspaceFocus?.instance?.lead('maps') || [];
        const rank = views => {
          let best = leading.length;
          for (const view of views) {
            const index = leading.indexOf(view.id);
            if (index >= 0) best = Math.min(best, index);
          }
          return best;
        };
        if (leading.length) groups.sort((a, b) => rank(catalogViewsForGroup(a.id)) - rank(catalogViewsForGroup(b.id)));
        if (!state.mapCatalog.length) {
          clearMapCatalog(
            state.activeWorldId ? 'Maps unavailable' : 'No world open');
          return;
        }
        renderEvidenceFilter();
        if (groups.length && !groups.some(group => group.id === state.activeMapGroup)) {
          state.activeMapGroup = groups[0].id;
        }
        const favouritesShown = discovery?.listing?.() === 'favourites';
        if (elements.mapCategoryBar) {
          elements.mapCategoryBar.innerHTML = groups.map(group => {
            const entries = mapLibraryEntriesForGroup(group.id);
            const available = entries.filter(entry => entry.available).length;
            const selected = !favouritesShown && group.id === state.activeMapGroup;
            // Keep every category's available/total count visible, including
            // complete groups. The tab also names it for assistive technology.
            const label = t('{group}, {available} available of {total} maps', {
              group: t(group.title), available, total: entries.length });
            const count = `<span class="map-category-count" aria-hidden="true">${available}/${entries.length}</span>`;
            return `<button type="button" class="map-category-btn ${selected ? 'active' : ''}"
                            data-map-group="${escapeHtml(group.id)}" role="tab" aria-label="${escapeHtml(label)}"
                            aria-selected="${selected}" tabindex="${selected ? '0' : '-1'}"
                            aria-controls="layer-bar"
                            title="${escapeHtml(group.description || group.title)}">
                      <span class="map-category-name">${escapeHtml(t(group.title))}</span>
                      ${count}
                    </button>`;
          }).join('') + favouritesTab(favouritesShown);
        }
        const searching = Boolean(discovery?.filtering());
        // Searching and saved shortcuts cross category and depth boundaries;
        // they narrow the list without changing or clearing the displayed map.
        const matches = searching ? discovery.filter(state.mapCatalog.filter(
          view => mapMatchesEvidence(view))) : null;
        const groupEntries = searching ? discovery.orderEntries(state.mapCatalogGroups.flatMap(
          group => mapLibraryEntriesForGroup(group.id, matches)))
          : mapLibraryEntriesForGroup(state.activeMapGroup);
        if (!searching && leading.length) groupEntries.sort((a, b) => rank(a.views) - rank(b.views));
        // Typing replaces the categories with what it finds; the
        // Favourites category keeps them in view.
        if (elements.mapCategoryBar) elements.mapCategoryBar.hidden = Boolean(discovery?.querying?.());
        // A search is already a narrower way in; the shortlist waits for it.
        mapTasks()?.render({hidden: searching});
        // Put results immediately after their search controls. Context and
        // related maps can still be read below the results in a short drawer.
        const strip = elements.layerBar?.closest?.('.layer-strip');
        // The count of what a search found, or an empty Favourites' note,
        // stands just above the list it is about.
        const after = discovery?.querying?.() ? node('map-discovery') : elements.mapCategoryBar;
        const status = node('map-discovery-status');
        if (after && status && after.nextElementSibling !== status) after.after(status);
        const anchor = status || after;
        if (strip && anchor && anchor.nextElementSibling !== strip) anchor.after(strip);
        if (elements.layerBar) {
          elements.layerBar.innerHTML = groupEntries.map(
            entry => renderMapLibraryEntry(entry)).join('');
          if (searching && !elements.layerBar.querySelector?.('.layer-btn.active')) {
            elements.layerBar.querySelector?.('.layer-btn:not(:disabled)')?.setAttribute('tabindex', '0');
          }
        }
        const allEntries = state.mapCatalogGroups.flatMap(
          group => mapLibraryEntriesForGroup(group.id));
        const availableCount = allEntries.filter(
          entry => entry.available).length;
        if (elements.mapViewCount) {
          // A count says something only when some views are missing.
          elements.mapViewCount.textContent = availableCount < allEntries.length
            ? t('{available} of {count} views', { available: availableCount, count: allEntries.length })
            : t('{count} views', { count: allEntries.length });
        }
        // Never silently fewer maps than the author remembers: the library
        // ends in "More maps · N", which shows them here (surface-depth.js
        // handles the press) and never moves the author to Everything.
        const held = heldBackEntryCount();
        if (elements.layerBar && held > 0 && !searching) {
          const open = Boolean(context.surfaceDepth?.isRevealed?.('maps'));
          const words = open ? t('Fewer maps') : `${t('More maps')} · ${held}`;
          elements.layerBar.insertAdjacentHTML('beforeend',
            `<button type="button" class="surface-more" data-depth-more="maps" data-tip="Show or hide the additional maps in this list."
                     aria-expanded="${open}">${escapeHtml(words)}</button>`);
        }
        if (focusedBar) {
          node(focusedBar)
            ?.querySelector?.('[role="tab"][aria-selected="true"]')
            ?.focus?.();
        }
        discovery?.render(groupEntries.length);
        thumbnails.watch(elements.layerBar);
        if (reveal) requestFrame(revealActiveLayerButton);
      }

      /* The Favourites category: shown once a map of this world is starred,
         and while it is the category being read, so emptying it does not
         take the tab from under the reader. */
      function favouritesTab(selected) {
        const ids = new Set(discovery?.favourites?.() || []);
        const count = state.mapCatalog.filter(view => ids.has(view.id) && view.available).length;
        if (!count && !selected) return '';
        const label = count === 1 ? t('Favourites, 1 map') : t('Favourites, {count} maps', { count });
        return `<button type="button" class="map-category-btn map-category-favourites ${selected ? 'active' : ''}"
                        data-map-list="favourites" role="tab" aria-label="${escapeHtml(label)}"
                        aria-selected="${selected}" tabindex="${selected ? '0' : '-1'}" aria-controls="layer-bar"
                        title="${escapeHtml(t('Show the maps you marked as favourites.'))}">
                  <span class="map-category-name"><span aria-hidden="true">★</span> ${escapeHtml(t('Favourites'))}</span>
                  <span class="map-category-count" aria-hidden="true">${count}</span>
                </button>`;
      }

      function selectMapGroup(groupId) {
        if (!state.mapCatalogGroups.some(group => group.id === groupId)) return;
        if (elements.layerBar) elements.layerBar.scrollLeft = 0;
        const firstAvailable = catalogViewsForGroup(groupId).find(
          view => view.available);
        if (firstAvailable) {
          selectMapView(firstAvailable.id);
        } else {
          state.activeMapGroup = groupId;
          renderMapCatalog();
          if (elements.activeMapViewTitle) {
            elements.activeMapViewTitle.textContent = t('Choose a generated layer');
          }
          if (elements.activeMapViewDescription) {
            elements.activeMapViewDescription.textContent =
              t('This category has no available map in the current world.');
          }
        }
      }

      function dynamicMapFilterKey(view) {
        return `${state.activeWorldId || 'preview'}:${view.id}`;
      }

      function dynamicMapFilter(view) {
        if (!view?.dynamic) return null;
        const key = dynamicMapFilterKey(view);
        // A continent or region map classed by its own things lists those
        // and keeps this state over the World map's classes and its own
        // together (`filterCategories`, continent-maps.js `worldKeyView`).
        const categories = view.dynamic.filterCategories || view.dynamic.categories || [];
        if (!state.dynamicMapFilters[key]) {
          const variants = view.dynamic.variants || [];
          state.dynamicMapFilters[key] = {
            selected: new Set(
              categories
                .filter(category => category.default !== false)
                .map(category => category.key)),
            overlays: Object.fromEntries(
              (view.dynamic.overlays || []).map(overlay => [
                overlay.key, overlay.default !== false,
              ])),
            variant: (variants.find(row => row.default) || variants[0])?.key
              || null,
            parameters: Object.fromEntries(
              (view.dynamic.parameters || []).map(parameter => [
                parameter.key, preferredParameter(view,parameter) || parameter.default
                  || parameter.options?.[0]?.key || '',
              ])),
            expanded: false,
          };
        }
        const filter = state.dynamicMapFilters[key];
        // A rebuild can change a view's classes (a nation added, provinces
        // drawn again): the filter kept from before it named only the old
        // ones, so a new nation or province was left out of the drawing
        // until the app restarted. New classes come in as they would on a
        // first visit; ones the author turned off stay off; gone ones go.
        const known = categories.map(category => category.key).join('\n');
        if (filter.known === undefined) {
          filter.known = known;
        } else if (filter.known !== known) {
          const before = new Set(filter.known ? filter.known.split('\n') : []);
          const present = new Set(categories.map(category => category.key));
          for (const selectedKey of Array.from(filter.selected)) {
            if (!present.has(selectedKey)) filter.selected.delete(selectedKey);
          }
          for (const category of categories) {
            if (!before.has(category.key) && category.default !== false) {
              filter.selected.add(category.key);
            }
          }
          filter.known = known;
        }
        if (!filter.parameters) filter.parameters = {};
        for (const parameter of view.dynamic.parameters || []) {
          if (!filter.parameters[parameter.key]) {
            filter.parameters[parameter.key] = parameter.default
              || parameter.options?.[0]?.key || '';
          }
        }
        const season = mapSeason(view);
        if (seasonParameter(view) && season?.effective) filter.parameters.season = season.effective;
        return filter;
      }

      function preferredParameter(view,parameter) {
        if (parameter.key !== 'palette') return null;
        try {
          const value=storage?.getItem(`cartovox.mapPalette.${view.id}`);
          return parameter.options?.some(row=>row.key===value) ? value : null;
        } catch (_) { return null; }
      }

      /* A thematic map's class key opens folded to its one-line swatch
         strip on a screen narrower than this, so it never covers the map;
         wider, the open list stands in the map's corner, clear of its
         centre (map-dock.css). The author's own choice is kept. */
      const WIDE_KEY_PX = 1800;
      function mapClassesAreCollapsed() {
        if (state.mapClassesCollapsed !== null) {
          return state.mapClassesCollapsed;
        }
        let saved = null;
        try {
          saved = storage.getItem(MAP_CLASSES_COLLAPSE_KEY);
        } catch (_error) {
          saved = null;
        }
        if (saved === 'true' || saved === 'false') {
          state.mapClassesCollapsed = saved === 'true';
          return state.mapClassesCollapsed;
        }
        // Not chosen yet: the screen decides, each time the key is drawn.
        return Number((context.window || globalThis).innerWidth) < WIDE_KEY_PX;
      }

      function setMapClassesCollapsed(collapsed) {
        state.mapClassesCollapsed = Boolean(collapsed);
        try {
          storage.setItem(
            MAP_CLASSES_COLLAPSE_KEY, String(state.mapClassesCollapsed));
        } catch (_error) {
          // Private browsing can reject persistence; session state still works.
        }
      }

      function mapViewUrl(view, options = {}) {
        const keyed = options.key ?? KeyView.enabled(state, view);
        if (!view?.dynamic?.endpoint) return KeyView.url(view?.url || null, context.origin, keyed);
        const filter = dynamicMapFilter(view);
        const url = new context.URL(view.dynamic.endpoint, context.origin);
        if (state.mapPresentation?.map_style) url.searchParams.set('appearance', state.mapPresentation.map_style);
        if (state.mapPresentation?.appearance_revision) url.searchParams.set('appearance_revision', state.mapPresentation.appearance_revision);
        const selected = Array.from(filter.selected).sort();
        url.searchParams.set(
          'include', selected.length ? selected.join(',') : '_none');
        if (filter.variant) url.searchParams.set('variant', filter.variant);
        for (const parameter of view.dynamic.parameters || []) {
          const value = filter.parameters?.[parameter.key];
          if (value) url.searchParams.set(parameter.key, value);
        }
        for (const overlay of view.dynamic.overlays || []) {
          url.searchParams.set(
            overlay.key, filter.overlays[overlay.key] ? '1' : '0');
        }
        return KeyView.url(`${url.pathname}${url.search}`, context.origin, keyed);
      }

      /* The open map's names -- its title, the viewport's accessible name,
         its description and picture -- in the reader's language. Set from
         script, so they are said again when the language arrives or changes. */
      function sayMapViewNames(view) {
        if (elements.activeMapViewTitle) {
          elements.activeMapViewTitle.textContent = t(view.title);
        }
        const keyButton = node('map-key-toggle');
        if (keyButton) {
          keyButton.disabled = !view?.available;
          keyButton.setAttribute('aria-pressed', String(Boolean(view?.key_mode)));
          keyButton.setAttribute('aria-label', t('{map} key view', { map: t(view.title) }));
          keyButton.title = view.key_mode ? t('Return to the normal map') : t('Show the key inside the map');
        }
        const viewName = node('map-view-name');
        if (viewName) viewName.textContent = view.title ? t(view.title) : view.id;
        node('map-viewport')?.setAttribute?.('aria-label', t('{map} map', { map: t(view.title) }));
        node('tab-studio')?.classList?.toggle('key-view-open', Boolean(view.key_mode));
        node('map-viewport')?.classList?.toggle('is-key-view', Boolean(view.key_mode));
        node('map-viewport')?.classList?.toggle('is-species-map', view.id === 'species_ranges');
        if (elements.activeMapViewDescription) {
          elements.activeMapViewDescription.textContent = view.description ? t(view.description) : '';
        }
        if (elements.activeMapImg) {
          // The contract's alt text is the server's English; its usual form
          // is said in the reader's language, anything else as it was sent.
          const alt = view.contract?.visual_encoding?.accessibility?.alt_text;
          elements.activeMapImg.alt = !alt || alt === `${view.title} map for the active world`
            ? t('{map} map for the active world', { map: t(view.title) }) : alt;
        }
      }

      function sayActiveMapNames() {
        if (!state.activeWorldId) return;
        syncPlanetPaletteOptions();
        const view = state.mapCatalog?.find?.(item => item.id === state.activeLayer);
        if (view) {
          const displayed = KeyView.display(state, view.source_view || view);
          sayMapViewNames(displayed);
          renderActiveMapEvidence(displayed);
        }
        renderEvidenceFilter();
      }

      function updateMapViewDetails(view, activeUrl = mapViewUrl(view)) {
        view = KeyView.display(state, view?.source_view || view);
        sayMapViewNames(view);
        renderActiveMapEvidence(view);
        renderRelatedMaps(view);
        // Every overlay and pointer reading follows the sheet's projection.
        win.AtlasMapProjection?.setActive?.(view?.id === 'globes' ? 'equirectangular'
          : view?.projection?.id || 'equirectangular');
        context.syncEditorProjection?.();
        if (elements.btnDownloadMapProvenance) {
          elements.btnDownloadMapProvenance.disabled = !mapEvidence(view);
        }
        context.updateMapDrawingActions?.(view, {
          url: activeUrl,
          scale: context.mapDetailOriginalScale?.(view),
          original: true,
        });
        if (elements.mapMouseCoords && !state.atlasRectangleArmed) {
          const points = visibleInteractionPoints(view);
          elements.mapMouseCoords.textContent = view.inspectable === false
            ? t('No cell readings on this sheet')
            : (points.length
              ? (points.length === 1 ? t('1 clickable pin') : t('{count} clickable pins', { count: points.length }))
              : turnHint('Hover for coordinates'));
          elements.mapMouseCoords.title = points.length
            ? t('Select any numbered pin to open its saved farming details.')
            : '';
        }
      }

      let displayedWorld = null;
      // The camera a picture still loading keeps. A reselect while it loads
      // (an appearance change reloads the catalogue, then reopens the map)
      // cannot measure the plate, and fell back to the whole world.
      let loadingCamera = null;
      function displayMapView(view, previous = null, camera = null) {
        if (!state.activeWorldId || !view?.available || !view.url) return;
        const displayTicket = ++displayVersion;
        view = KeyView.display(state, view?.source_view || view);
        context.cancelMapDetailRequest?.();
        const worldId = state.activeWorldId;
        // Framed analytical sheets include a title and a colour bar.
        // Get the axes before installing the first camera or pointer hit test.
        if (view.frame_on_demand && !view.key_mode && request) {
          const path = `/api/worlds/${encodeURIComponent(worldId)}/maps?part=frame&file=${encodeURIComponent(view.frame_on_demand)}`;
          const image = elements.activeMapImg;
          if (image) setMapFiltering(image, true);
          const current = () => displayTicket === displayVersion && state.activeWorldId === worldId;
          request(path).then(response => {
            if (!response.ok) throw new Error(response.statusText);
            return response.json();
          }).then(({ geo_frame }) => {
            if (!current()) return;
            delete view.frame_on_demand;
            view.geo_frame = geo_frame;
            displayMapView(view, previous, camera);
          }).catch(() => {
            if (!current()) return;
            if (image) setMapFiltering(image, false);
            if (elements.activeMapViewDescription) elements.activeMapViewDescription.textContent =
              t('The map file could not be reached. Restart CartoVox if needed, then select this layer again.');
          });
          return;
        }
        const keepCamera = displayedWorld === worldId && camera
          && node('map-keep-view')?.checked !== false
          && previous?.layout === 'world-map' && view.layout === 'world-map'
          && (previous.projection?.id || 'equirectangular') === (view.projection?.id || 'equirectangular');
        displayedWorld = worldId;
        const activeUrl = mapViewUrl(view);
        view._mapDetailWorldId = worldId;
        state.mapDetailActiveScale = context.mapDetailOriginalScale?.(view);
        state.mapDetailActiveUrl = activeUrl;
        state.mapDetailFailedUrl = null;
        context.updateMapResolutionBadge?.(view);
        updateMapViewDetails(view, activeUrl);
        context.updateMapDetailControl?.(view);
        context.renderMapLayerLegend?.(view);
        renderInteractionPoints(view);
        const image = elements.activeMapImg;
        if (!image) return;
        // Choose the retained or home camera before choosing drawing density.
        const reset = keepCamera ? {zoom: state.mapZoom, pan: state.mapPan} : workspace?.resetView?.() || {
          zoom: 1, pan: { x: 0, y: 0 },
        };
        // A deep zoom on a tiled map is past what a saved picture can show;
        // keep the same centre at the picture's own limit.
        const limit = workspace?.maxZoomFor?.(view, state.mapStreetZoom,
          globalThis.AtlasMapSharpen?.instance?.deepens?.(view)) ?? reset.zoom;
        if (reset.zoom > limit) {
          reset.pan = { x: reset.pan.x * limit / reset.zoom, y: reset.pan.y * limit / reset.zoom };
          reset.zoom = limit;
        }
        if (camera?.zoom > limit) camera = { ...camera, zoom: limit };
        state.mapZoom = reset.zoom;
        state.mapPan = reset.pan;
        const retainedPosition = {zoom: state.mapZoom, x: state.mapPan.x, y: state.mapPan.y};
        loadingCamera = keepCamera ? { worldId, camera } : null;
        // Seen before at the density it would settle on: show that drawing
        // straight away rather than the plain sheet and then the swap.
        const detail = context.mapDetailTarget?.(view);
        const held = detail?.url && !detail.original && pictures.has(detail.url)
          ? detail : null;
        const shownUrl = held ? held.url : activeUrl;
        if (held) {
          state.mapDetailActiveScale = held.scale;
          state.mapDetailActiveUrl = held.url;
          context.updateMapDrawingActions?.(view, held);
        }
        setMapFiltering(image, (Boolean(view.dynamic) || view.render_state === 'deferred') && !pictures.has(shownUrl));
        if(view.render_state === 'deferred' && elements.activeMapViewDescription)elements.activeMapViewDescription.textContent=t('Drawing {map} from saved world fields. The finished style is kept for later visits.',{map:t(view.title)});
        // One answer is heard per picture shown. The pair left on the image
        // by an earlier view (its load answered, its error never would)
        // goes now: they could only return early, and each view added two
        // more that the map image held for the rest of the session.
        pictureListeners?.abort();
        pictureListeners = new AbortController();
        const listening = { once: true, signal: pictureListeners.signal };
        image.addEventListener('error', async () => {
          if (displayTicket !== displayVersion || state.activeWorldId !== worldId
              || state.activeLayer !== view.id
              || image.getAttribute('src') !== shownUrl) return;
          setMapFiltering(image, false);
          let reason = t('The map file could not be reached. Restart CartoVox if needed, then select this layer again.');
          if (elements.activeMapViewDescription) elements.activeMapViewDescription.textContent = reason;
          if (request) {
            try {
              const response = await request(shownUrl);
              if (!response.ok) {
                const result = await response.json();
                if (typeof result.error === 'string') reason = result.error;
              }
            } catch (_error) { /* The connection failure message remains readable. */ }
          }
          if (displayTicket !== displayVersion || state.activeWorldId !== worldId
              || state.activeLayer !== view.id || image.getAttribute('src') !== shownUrl) return;
          if (elements.activeMapViewDescription) elements.activeMapViewDescription.textContent = reason;
          // The description sits in the folded map library, so a map that
          // failed left only a blank sheet (a tester's Languages and Faiths
          // maps): the failure and its reason are said where the author is.
          drawFailure?.remove?.();
          drawFailure = context.announce?.('failed', t('The map could not be drawn'), `${t(view.title)}: ${reason}`);
        }, listening);
        image.addEventListener('load', () => {
          if (displayTicket !== displayVersion || state.activeWorldId !== worldId
              || state.activeLayer !== view.id
              || image.getAttribute('src') !== shownUrl) return;
          setMapFiltering(image, false);
          // A map that is drawn after all takes its failure off the screen.
          drawFailure?.remove?.();
          drawFailure = null;
          loadingCamera = null;
          // A gesture made while this image loads is a newer camera choice.
          if (keepCamera && state.mapZoom === retainedPosition.zoom
              && state.mapPan.x === retainedPosition.x && state.mapPan.y === retainedPosition.y) {
            context.restoreMapCamera?.(camera);
          }
          if(view.render_state === 'deferred'){view.render_state='ready';renderMapCatalog();if(elements.activeMapViewDescription)elements.activeMapViewDescription.textContent=view.description;}
          if (held) context.updateMapResolutionBadge?.(view);
          const selectedDetail = context.mapDetailSelection?.(view);
          if (selectedDetail === 'auto') context.scheduleAutoMapDetail?.();
          else if (selectedDetail !== 'original' && !state.mapDetailPending) {
            context.requestMapDetail?.(view);
          }
        }, listening);
        image.src = shownUrl;

        const relief = state.mapCatalog.find(
          item => item.id === 'relief' && item.available);
        const globeView = view.layout === 'world-map' ? view : relief;
        const globeUrl = globeView
          ? context.mapGlobeTextureUrl?.(globeView) : null;
        // An analytical sheet's frame says where the world is on the page;
        // the globe wraps that box, not the title band and colour bar.
        context.updateGlobeTextureFrom?.(
          globeUrl === activeUrl ? image : null, globeUrl,
          globeView?.geo_frame || null);

        // Retain the meridian only when both views support the same turn.
        // Otherwise the picture and its geographic overlays could disagree.
        if (!keepCamera || previous?.turnable !== view.turnable) context.resetMapTurn?.();
        context.updateMapTransform?.();
        // Start screen-density rendering while the preview loads. A first
        // opening no longer waits for a coarse sheet before asking for detail.
        context.requestMapDetail?.(view);
        context.refreshLoreOverlayVisibility?.();
        context.refreshMapMeasurementVisibility?.();
        syncProjectionControl();
      }

      function refreshActiveDynamicMap(options = {}) {
        displayVersion += 1;
        const view = KeyView.display(state, state.mapCatalog.find(
          item => item.id === state.activeLayer));
        if (!view?.dynamic) return;
        context.cancelMapDetailRequest?.();
        const worldId = state.activeWorldId;
        const baseUrl = mapViewUrl(view);
        const activeUrl = options.refresh
          ? `${baseUrl}${baseUrl.includes('?') ? '&' : '?'}_refresh=${Date.now()}`
          : baseUrl;
        state.mapDetailFailedUrl = null;
        updateMapViewDetails(view, activeUrl);
        context.renderMapLayerLegend?.(view);
        renderInteractionPoints(view);
        context.updateMapDetailControl?.(view);
        const image = elements.activeMapImg;
        if (!image) return;
        const detailTarget = context.mapDetailTarget?.(view);
        if (detailTarget && !detailTarget.original) {
          context.requestMapDetail?.(view, { force: true, refresh: Boolean(options.refresh) });
          if (view.layout === 'world-map') {
            context.updateGlobeTextureFrom?.(
              null, context.mapGlobeTextureUrl?.(view), view.geo_frame || null);
          }
          return;
        }
        setMapFiltering(image, true);
        state.mapDetailActiveScale = context.mapDetailOriginalScale?.(view);
        state.mapDetailActiveUrl = activeUrl;
        context.updateMapResolutionBadge?.(view);
        image.addEventListener('load', () => {
          if (state.activeWorldId !== worldId
              || state.activeLayer !== view.id
              || image.getAttribute('src') !== activeUrl) return;
          setMapFiltering(image, false);
          context.updateMapDetailControl?.(view);
          context.scheduleAutoMapDetail?.();
        }, { once: true });
        image.src = activeUrl;
        if (view.layout === 'world-map') {
          const globeUrl = context.mapGlobeTextureUrl?.(view);
          context.updateGlobeTextureFrom?.(globeUrl === activeUrl ? image : null,
            globeUrl, view.geo_frame || null);
        }
      }

      /* Reports whether the view could be shown. Callers that follow a link
         from somewhere else — a piece of cell evidence, a finding — need to
         be able to say "that map is not in this world" instead of leaving a
         click that plainly did nothing. */
      /* Choose which layer of a dynamic map shows next, before it is
         opened: a finding on the World panel opens the water-security map
         at its drought-exposure layer, not at whichever layer was last. */
      function setDynamicVariant(viewId, variantKey) {
        const view = state.mapCatalog.find(item => item.id === viewId);
        const filter = dynamicMapFilter(view);
        if (!filter || !(view.dynamic.variants || []).some(
          row => row.key === variantKey)) return false;
        filter.variant = variantKey;
        return true;
      }

      function selectMapView(viewId, options = {}) {
        const view = state.mapCatalog.find(item => item.id === viewId);
        if (!view || !view.available) return false;
        const previous = state.mapCatalog.find(item => item.id === state.activeLayer);
        const camera = options.preserveCamera === false ? null : context.captureMapCamera?.()
          || (loadingCamera?.worldId === state.activeWorldId ? loadingCamera.camera : null);
        if (windSeason(view)) {
          // A named sheet is an explicit season choice; do not silently open
          // a differently named sheet because of the previous preference.
          seasonPreferences.set(state.activeWorldId, windSeason(view));
        }
        state.activeLayer = view.id;
        state.activeMapGroup = view.group;
        rememberView(state.activeWorldId, view.id);
        discovery?.record(view);
        revealIn = options.revealIn === 'shortlist' ? 'shortlist' : 'list';
        revealUntil = Date.now() + 2000;
        renderMapCatalog();
        const viewName = node('map-view-name');
        if (viewName) viewName.textContent = view.title ? t(view.title) : view.id;
        displayMapView(view, previous, camera);
        if (doc.getElementById?.('underworld-editor') && win.CustomEvent && doc.dispatchEvent) {
          doc.dispatchEvent(new win.CustomEvent('atlas:map-view-changed', {
            detail: { view: view.id, worldId: state.activeWorldId },
          }));
        }
        return true;
      }

      function prepareGenerationModal(worldId) {
        elements.generationModal?.classList?.remove('hidden');
        if (elements.generationProgressBar) {
          elements.generationProgressBar.style.width = '0%';
          elements.generationProgressBar.classList.add('working');
          elements.generationProgressBar.classList.remove('failed');
        }
        if (elements.generationStepText) {
          elements.generationStepText.textContent =
            t('Loading the saved atlas source…');
        }
        if (elements.generationSubtitle) {
          elements.generationSubtitle.textContent =
            t('{world} · no-label world plate only', { world: worldId });
        }
        if (elements.generationClock) {
          elements.generationClock.textContent = t('0%  ·  elapsed 0s');
        }
        if (elements.generationLogTerminal) {
          elements.generationLogTerminal.innerHTML = '';
        }
        elements.btnViewGeneratedWorld?.classList?.add('hidden');
        context.setGenerationCancellationAvailable?.(false);
      }

      async function createMapView(view) {
        if (!initialized || !state.activeWorldId || state.isGenerating
            || !view?.create_action?.endpoint) return;
        const worldId = state.activeWorldId;
        const version = ++creationVersion;
        state.isGenerating = true;
        prepareGenerationModal(worldId);
        try {
          const response = await request(view.create_action.endpoint, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
          });
          const result = await response.json();
          if (!initialized || version !== creationVersion
              || state.activeWorldId !== worldId) return;
          if (!response.ok) {
            throw new Error(
              result.error || t('Could not create the no-label plate'));
          }
          state.activeJobId = result.world_id;
          context.pollGenerationLogs?.(result.world_id, {
            doneText: 'The no-label world plate is ready.',
            onComplete: async () => {
              await loadMapCatalog();
              await context.loadAtlasPlates?.();
              selectMapView('atlas_world_unlabelled');
            },
          });
        } catch (error) {
          if (!initialized || version !== creationVersion
              || state.activeWorldId !== worldId) return;
          state.isGenerating = false;
          state.activeJobId = null;
          context.setGenerationCancellationAvailable?.(false);
          elements.generationProgressBar?.classList?.remove('working');
          elements.generationProgressBar?.classList?.add('failed');
          if (elements.generationModal) {
            elements.generationModal.dataset.interactionState = 'failed';
          }
          if (elements.generationStepText) {
            elements.generationStepText.textContent =
              t('Could not create the no-label plate: {error}. Existing atlas plates remain unchanged.', { error: error.message });
          }
        }
      }

      /* The projection control shows the world's presentation and, when
         changed, saves it with the world and redraws the open map in it. */
      let presentationSaving = false;
      let namesSaving = false;

      function syncPlanetPaletteOptions() {
        const select = node('map-planet-palette-select');
        if (!select) return;
        const presentation = state.mapPresentation;
        select.innerHTML = (presentation?.planet_palette_options || []).map(option =>
          `<option value="${escapeHtml(option.id)}">${escapeHtml(t(option.label))}</option>`).join('');
        select.value = presentation?.planet_palette || 'earth';
      }

      function syncProjectionControl() {
        const presentation = state.mapPresentation;
        const current = state.mapCatalog?.find(view => view.id === state.activeLayer);
        const disabled = presentationSaving || namesSaving || !presentation || !state.activeWorldId
          || KeyView.enabled(state, current);
        const select = elements.mapProjectionSelect;
        if (select) {
          select.disabled = disabled;
          if (presentation?.projection) select.value = presentation.projection;
        }
        syncPolyhedralTurnControl(disabled);
        syncMeridianControl(disabled);
        globalThis.AtlasMapNameStyle?.controls(doc, presentation?.map_names, disabled);
        const styleSelect = node('map-style-select');
        const options = presentation?.style_options || [];
        // A picture-only sheet has lettering, but no fields for the painters.
        // A sheet with no settlement layer cannot take even a saved realm ramp.
        const sheet = presentation?.projection === 'flat_sheet';
        const noGround = sheet && !options.length;
        for (const id of ['map-style-select', 'map-planet-palette-select', 'map-shallows-select']) {
          node(id)?.closest?.('label')?.toggleAttribute?.('hidden', noGround);
        }
        node('map-realm-palette-select')?.closest?.('label')?.toggleAttribute?.(
          'hidden', sheet && presentation.can_colour_realms === false);
        doc.querySelector?.('[data-look-gallery-for="map-style-select"]')?.toggleAttribute?.('hidden', noGround);
        node('btn-map-rivers')?.toggleAttribute?.('hidden', noGround);
        if (styleSelect) {
          styleSelect.disabled = disabled || !options.length;
          styleSelect.innerHTML = options.map(option =>
            `<option value="${escapeHtml(option.id)}">${escapeHtml(t(option.label))}</option>`).join('');
          styleSelect.value = presentation?.map_style || 'natural';
        }
        const active = options.find(option => option.id === presentation?.map_style);
        const planetPaletteSelect = node('map-planet-palette-select');
        if (planetPaletteSelect) {
          syncPlanetPaletteOptions();
          planetPaletteSelect.disabled = disabled || !presentation?.planet_palette_options?.length;
        }
        const shallowsSelect = node('map-shallows-select');
        if (shallowsSelect) {
          // Layer tints are flat bands: there is no shelf glow to choose. The
          // Satellite look colours its own water.
          shallowsSelect.disabled = disabled || Boolean(active?.tints || active?.own_water);
          shallowsSelect.value = presentation?.shallows || 'glow';
        }
        const realmPaletteSelect = node('map-realm-palette-select');
        if (realmPaletteSelect) {
          const palettes = presentation?.realm_palette_options || [];
          realmPaletteSelect.innerHTML = `<option value="">${escapeHtml(t('Default palette'))}</option>`
            + palettes.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('');
          const chosen = presentation?.realm_palette || '';
          realmPaletteSelect.value = palettes.some(row => row.id === chosen) ? chosen : '';
          realmPaletteSelect.disabled = disabled || !palettes.length;
        }
        syncRiversControl();
        const swatches = node('map-style-swatches');
        if (swatches) swatches.innerHTML = (active?.swatches || [])
          .filter(color => /^#[0-9a-f]{6}$/i.test(color))
          .map(color => `<i style="--swatch:${color}"></i>`).join('');
        const note = node('map-style-note');
        // State only: saving, or why the look cannot change. The look itself
        // is on the map; it needs no description (cut pass, 2026-10-02).
        if (note) note.textContent = presentationSaving ? t('Saving map appearance…')
          : presentation && !active ? t('This world has no map fields to recolour.')
          : '';
      }

      /* A new projection or map look is only done when the redrawn picture
         has arrived: the first warp of a projection is the slow part, and it
         happens after the setting is saved. The lock used to lift the moment
         the catalogue reloaded, with nothing on screen, so an author clicked
         view after view until one happened to land. */
      function setPresentationBusy(busy, updates = {}) {
        const panel = elements.mapLoadingState || node('map-loading-state');
        if (panel) {
          if (busy) {
            const title = panel.querySelector?.('strong');
            const detail = panel.querySelector?.('small');
            if (title) title.textContent = updates.projection
              ? t('Redrawing the map in the new projection')
              : updates.polyhedral_turn
                ? t('Turning the polyhedral map')
              : 'central_meridian' in updates
                ? t('Opening the map at its new middle')
              : 'rivers' in updates
                ? (updates.rivers ? t('Drawing the rivers back in') : t('Redrawing the map without its rivers'))
              : 'realm_palette' in updates
                ? t('Repainting realms in the new palette')
                : t('Repainting the map in the new look');
            // True since the pictures are kept (world/render_cache.py and
            // the viewer's held images): it used to promise this and redraw
            // every map on every visit.
            if (detail) detail.textContent = t('Each map is drawn once per look and projection, then kept.');
          }
          panel.classList?.toggle('hidden', !busy);
        }
        node('map-viewport')?.setAttribute?.('aria-busy', String(Boolean(busy)));
        for (const id of ['map-projection-select', 'map-polyhedral-turn-select', 'map-meridian-range', 'map-meridian-ocean',
          'map-style-select', 'map-shallows-select', 'map-planet-palette-select',
          'map-realm-palette-select', 'btn-map-rivers']) {
          node(id)?.setAttribute?.('aria-busy', String(Boolean(busy)));
        }
      }

      function waitForMapImage(previousSrc, timeoutMs = 120000) {
        const image = elements.activeMapImg || node('active-map-img');
        // Only a real <img> reports `complete`; anything else has no load to
        // wait for.
        if (!image || !('complete' in image) || !image.src
            || image.src === previousSrc
            || (image.complete && image.naturalWidth)) return Promise.resolve();
        return new Promise(resolve => {
          let finished = false;
          let timer = null;
          const finish = () => {
            if (finished) return;
            finished = true;
            image.removeEventListener?.('load', finish);
            image.removeEventListener?.('error', finish);
            if (timer) (context.clearTimeout || clearTimeout)(timer);
            resolve();
          };
          image.addEventListener?.('load', finish);
          image.addEventListener?.('error', finish);
          timer = (context.setTimeout || setTimeout)(finish, timeoutMs);
        });
      }

      async function changePresentation(updates) {
        if (!state.activeWorldId || presentationSaving || namesSaving) return false;
        const worldId = state.activeWorldId;
        const layer = state.activeLayer;
        // A "Saved" under Make these my defaults spoke of the look before this one.
        const lookStatus = node('map-look-defaults-status');
        if (lookStatus) lookStatus.textContent = '';
        // The PATCH changes tile inputs before the refreshed catalogue and
        // picture arrive. Keep old-view pan/zoom from requesting stale tiles.
        const drawingOwner = {worldId, release: context.pauseMapDrawing?.(), released: false};
        presentationPause = drawingOwner;
        presentationSaving = true;
        syncProjectionControl();
        setPresentationBusy(true, updates);
        const previousSrc = (elements.activeMapImg || node('active-map-img'))?.src || '';
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/presentation`,
            { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(updates) });
          if (!response.ok) throw new Error(t('presentation request failed ({status})', { status: response.status }));
          if (state.activeWorldId !== worldId || !initialized) return false;
          if ('rivers' in updates) followRivers(worldId, updates.rivers);
          const loaded = await loadMapCatalog();
          if (!loaded) throw new Error(t('Appearance saved, but maps could not be refreshed. Reopen the world to retry.'));
          if (layer && state.activeWorldId === worldId) selectMapView(layer);
          await waitForMapImage(previousSrc);
          // Existing Library images must also refetch when returning to it.
          for (const img of doc.querySelectorAll?.('#archive-grid img') || []) {
            const url = new context.URL(img.src, context.origin);
            if (url.pathname.includes(`/worlds/${encodeURIComponent(worldId)}/`)) {
              url.searchParams.set('appearance', state.mapPresentation?.map_style || 'natural');
              url.searchParams.set('appearance_revision', state.mapPresentation?.appearance_revision || '');
              img.src = `${url.pathname}${url.search}`;
            }
          }
          return loaded;
        } catch (error) {
          context.logError?.('Failed to change map appearance:', error);
          if (state.activeWorldId === worldId) {
            presentationSaving = false;
            syncProjectionControl();
            const note = node('map-style-note');
            if (note) note.textContent = t('Could not update map appearance. {error}', { error: error.message });
          }
          return false;
        } finally {
          releasePresentationDrawing(drawingOwner);
          presentationSaving = false;
          setPresentationBusy(false);
          const select = elements.mapProjectionSelect;
          if (select) select.disabled = !state.mapPresentation || !state.activeWorldId;
          syncPolyhedralTurnControl(!state.mapPresentation || !state.activeWorldId);
          syncMeridianControl(!state.mapPresentation || !state.activeWorldId);
          const styleSelect = node('map-style-select');
          if (styleSelect) styleSelect.disabled = !state.mapPresentation?.style_options?.length || !state.activeWorldId;
          const planetPaletteSelect = node('map-planet-palette-select');
          if (planetPaletteSelect) {
            planetPaletteSelect.disabled = !state.mapPresentation?.planet_palette_options?.length || !state.activeWorldId;
          }
          const shallowsSelect = node('map-shallows-select');
          const look = state.mapPresentation?.style_options?.find(
            option => option.id === state.mapPresentation?.map_style);
          if (shallowsSelect) {
            shallowsSelect.disabled = !state.mapPresentation || !state.activeWorldId || Boolean(look?.tints || look?.own_water);
          }
          const realmPaletteSelect = node('map-realm-palette-select');
          if (realmPaletteSelect) {
            realmPaletteSelect.disabled = !state.mapPresentation?.realm_palette_options?.length || !state.activeWorldId;
          }
          syncRiversControl();
          const note = node('map-style-note');
          if (note?.textContent === t('Saving map appearance…')) syncProjectionControl();
        }
      }

      function changeProjection(projection) {
        return changePresentation({ projection: String(projection || 'equirectangular') });
      }

      /* The polyhedral World map's turn: a corner on each pole, or the turn
         whose cut edges cross the least of this world's land (found once on
         the server, kept with the world and found again when the land
         changes). Shown only while the World map is polyhedral. */
      function openDymaxion() {
        const world = state.activeWorldId;
        if (world) win.AtlasDymaxionEditor?.open(world, async projection => state.activeWorldId === world
          && changePresentation({projection: 'dymaxion', dymaxion_net: projection}));
      }

      function syncPolyhedralTurnControl(disabled) {
        const edit = node('map-dymaxion-edit');
        if (edit) {
          edit.hidden = state.mapPresentation?.projection !== 'dymaxion';
          edit.disabled = Boolean(disabled);
        }
        const planet = node('planet-dymaxion-edit');
        if (planet) planet.disabled = Boolean(disabled);
        const presentation = state.mapPresentation;
        const control = node('map-polyhedral-turn-control');
        const select = node('map-polyhedral-turn-select');
        if (!control || !select) return;
        control.hidden = presentation?.projection !== 'icosahedron';
        select.disabled = Boolean(disabled);
        select.value = presentation?.polyhedral_turn === 'fewest-cuts' ? 'fewest-cuts' : 'pole';
      }

      function changePolyhedralTurn(turn) {
        return changePresentation({ polyhedral_turn: turn === 'fewest-cuts' ? 'fewest-cuts' : 'pole' });
      }

      function handlePolyhedralTurnChange(event) {
        changePolyhedralTurn(event.target?.value);
      }

      /* The flat World map's central meridian: which meridian sits at its
         middle, so a continent the prime meridian's seam would cut in two
         can be brought whole into the middle. Saved with the world; the
         maps, its plates and its exports are opened about it. Shown only
         in a projection cut open at a meridian. */
      function meridianText(degrees) {
        const value = Math.round(Number(degrees) * 100) / 100 || 0;
        if (!value) return '0°';
        return value > 0 ? t('{degrees}°E', { degrees: Math.abs(value) })
          : t('{degrees}°W', { degrees: Math.abs(value) });
      }

      function savedMeridian() {
        return Number(state.mapPresentation?.central_meridian) || 0;
      }

      function syncMeridianControl(disabled) {
        const presentation = state.mapPresentation;
        const control = node('map-meridian-control');
        const range = node('map-meridian-range');
        const ocean = node('map-meridian-ocean');
        if (!control || !range) return;
        const bases = win.AtlasMapProjection?.MERIDIAN_BASES || [];
        control.hidden = !presentation || !bases.includes(presentation.projection);
        range.disabled = Boolean(disabled);
        if (ocean) ocean.disabled = Boolean(disabled);
        range.value = String(Math.round(savedMeridian()));
        const label = node('map-meridian-label');
        if (label) label.textContent = meridianText(savedMeridian());
      }

      function changeCentralMeridian(meridian) {
        const value = meridian === 'ocean' ? 'ocean'
          : Math.max(-180, Math.min(180, Number(meridian) || 0));
        if (value !== 'ocean' && Math.abs(value - savedMeridian()) < 1e-9) return Promise.resolve(false);
        return changePresentation({ central_meridian: value });
      }

      function handleMeridianInput(event) {
        const label = node('map-meridian-label');
        if (label) label.textContent = meridianText(event.target?.value);
      }

      function handleMeridianChange(event) {
        changeCentralMeridian(event.target?.value);
      }

      function handleMeridianOcean() {
        changeCentralMeridian('ocean');
      }

      function previewNameStyle(event) {
        const input = event.target;
        if (!input?.dataset?.mapNameStyle || input.type !== 'range' || namesSaving) return;
        const out = node(`${input.id}-value`);
        const value = t('{percent}%', { percent: input.value });
        input.setAttribute('aria-valuetext', value);
        if (out) out.textContent = value;
      }

      async function saveNameStyle(event) {
        const worldId = state.activeWorldId;
        const helper = globalThis.AtlasMapNameStyle;
        if (!helper || !worldId || !event.target?.dataset?.mapNameStyle || presentationSaving || namesSaving) return;
        const before = state.mapPresentation?.map_names;
        const names = helper.inputStyle(doc, event.target, before);
        const status = node('map-name-style-status');
        if (!names || !status) return;
        namesSaving = true;
        syncProjectionControl();
        helper.controls(doc, names, true);
        status.textContent = t('Saving map appearance…');
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/presentation`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ map_names: names }),
          });
          if (!response.ok) throw Error();
          const saved = await response.json();
          if (state.activeWorldId !== worldId || !initialized) return;
          state.mapPresentation = { ...state.mapPresentation, map_names: saved.map_names };
          status.textContent = '';
          doc.dispatchEvent(new CustomEvent('cartovox:map-name-style'));
          // Clear baked-name URLs for other sheets without reopening the
          // current map if it draws its names on a separate layer.
          await loadMapCatalog(null, undefined, { keepCurrentDrawing: true });
        } catch (_error) {
          if (state.activeWorldId === worldId) status.textContent = t('Could not save the map name settings.');
        } finally {
          namesSaving = false;
          if (worldId !== state.activeWorldId) status.textContent = '';
          syncProjectionControl();
        }
      }

      function changeMapStyle(style) {
        return changePresentation({ map_style: String(style || 'natural') });
      }

      function handleProjectionChange(event) {
        changeProjection(event.target?.value);
      }

      function handleMapStyleChange(event) {
        changeMapStyle(event.target?.value);
      }

      // The sea by a coast: a shelf glow, soft shallows or one flat colour.
      function changeShallows(shallows) {
        return changePresentation({ shallows: String(shallows || 'glow') });
      }

      function handleShallowsChange(event) {
        changeShallows(event.target?.value);
      }

      function handlePlanetPaletteChange(event) {
        changePresentation({ planet_palette: event.target.value });
      }

      function changeRealmPalette(paletteId) {
        return changePresentation({ realm_palette: String(paletteId || '') });
      }

      function handleRealmPaletteChange(event) {
        changeRealmPalette(event.target?.value);
      }

      function handleColourRampsChanged(event) {
        if (!state.activeWorldId) return;
        if (event?.detail?.worldId && event.detail.worldId !== state.activeWorldId) return;
        loadMapCatalog().catch(() => {});
      }

      /* Rivers drawn or left off, saved with the world like the shallows. A
         tester: "the rivers sort of ruin my maps most of the times". Only
         the drawing changes; nothing is rebuilt. */
      function riversShown() {
        return state.mapPresentation?.rivers !== false;
      }

      /* Your defaults (M3): the look on screen becomes where a new world's
         map starts. The look and shallows go to the app's preferences
         (app-settings.js `defaults.mapLook`, applied by generation-runner.js
         once Create has built a world); the projection goes to Create's own
         projection control, which keeps it with Create's choices. This
         world's presentation.json is not touched. */
      /* Only a look this world offers can become the default: a flat, ring
         or torus world (and its continent maps) draws in one fixed look,
         with no looks to choose from, so pressing the button there said
         "Saved" while the preferences dropped the look and kept only the
         shallows. */
      const FIXED_LOOK_REASON = 'This map draws in one fixed look. Open a planet’s map to make its look your default.';

      function lookIsOffered(presentation) {
        const look = presentation?.map_style || 'natural';
        return (presentation?.style_options || []).some(option => option.id === look);
      }

      function syncLookDefaultsControl() {
        const button = node('btn-map-look-defaults');
        if (!button) return;
        const presentation = state.mapPresentation;
        const waiting = presentationSaving || !presentation || !state.activeWorldId;
        const fixed = !waiting && !lookIsOffered(presentation);
        if (interactionState?.setDisabled) interactionState.setDisabled(button, waiting || fixed, fixed ? FIXED_LOOK_REASON : '');
        else button.disabled = waiting || fixed;
      }

      function saveLookDefaults() {
        const presentation = state.mapPresentation;
        const settings = context.preferences || globalThis.atlasAppSettings;
        const status = node('map-look-defaults-status');
        if (!presentation || !settings?.set || !lookIsOffered(presentation)) return false;
        settings.set({ defaults: { mapLook: {
          map_style: presentation.map_style || 'natural', shallows: presentation.shallows || 'glow' } } });
        const create = node('header-map-projection');
        const projection = String(presentation.projection || '');
        const offered = [...(create?.options || [])].some(option => option.value === projection);
        if (offered && create.value !== projection) {
          create.value = projection;
          const Event = context.Event || win.Event || globalThis.Event;
          if (Event) create.dispatchEvent?.(new Event('change', { bubbles: true }));
        }
        if (status) status.textContent = offered
          ? t('Saved. New worlds start in this look and projection.')
          : t('Saved. New worlds start in this look.');
        return true;
      }

      function syncRiversControl() {
        syncLookDefaultsControl();
        const button = node('btn-map-rivers');
        if (!button) return;
        // Pressed while the rivers are drawn, as Grid is pressed while the
        // grid is. The tooltip stays one sentence (map-extras.js) so the
        // shortcut the command palette adds to it is not written over.
        button.setAttribute?.('aria-pressed', String(riversShown()));
        button.disabled = presentationSaving || !state.mapPresentation || !state.activeWorldId;
      }

      function changeRivers(shown) {
        return changePresentation({ rivers: Boolean(shown) });
      }

      function handleRiversClick(event) {
        const button = event?.target?.closest?.('#btn-map-rivers');
        if (!button || button.disabled) return;
        changeRivers(!riversShown());
      }

      /* A data map keeps its own Rivers box. When the world's rivers are
         switched, every data map of the world follows; the box can still
         bring them back on one map. */
      function followRivers(worldId, shown) {
        const prefix = `${worldId}:`;
        for (const [key, filter] of Object.entries(state.dynamicMapFilters || {})) {
          if (key.startsWith(prefix) && filter?.overlays
              && Object.prototype.hasOwnProperty.call(filter.overlays, 'rivers')) {
            filter.overlays.rivers = Boolean(shown);
          }
        }
      }

      async function loadMapCatalog(openingCatalog = null, signal, {
        preserveCamera = true, keepCurrentDrawing = false, onOpening,
      } = {}) {
        if (presentationPause && presentationPause.worldId !== state.activeWorldId) {
          releasePresentationDrawing();
        }
        if (!initialized) return false;
        if (!state.activeWorldId) {
          clearMapCatalog('Preview only');
          return false;
        }
        const version = ++catalogVersion;
        const worldId = state.activeWorldId;
        const openingGraticule = state.mapPresentation?.graticule;
        let lastError = null;
        for (let attempt = 0; attempt < 3; attempt += 1) {
          if (signal?.aborted || version !== catalogVersion || state.activeWorldId !== worldId) return false;
          try {
            const response = openingCatalog && attempt === 0 ? await openingCatalog : await request(
              `/api/worlds/${encodeURIComponent(worldId)}/maps`,
              { cache: 'no-store', signal });
            const text = await response.text();
            let catalog = {};
            try {
              catalog = text ? JSON.parse(text) : {};
            } catch (_parseError) {
              const error = new Error(
                t('The map service returned an unreadable response (HTTP {status}).', { status: response.status }));
              error.serviceResponded = true;
              throw error;
            }
            if (!response.ok) {
              const error = new Error(catalog.error
                || t('map catalogue request failed ({status})', { status: response.status }));
              error.serviceResponded = true;
              throw error;
            }
            if (signal?.aborted || !initialized || version !== catalogVersion
                || state.activeWorldId !== worldId) return false;
            state.mapEvidenceClasses = catalog.evidence_classes || [];
            state.mapCatalogTasks = Array.isArray(catalog.tasks) ? catalog.tasks : [];
            // A grid line edited during this read is newer than its catalogue.
            const currentGraticule = state.mapPresentation?.graticule;
            if (homeViewShownFor === worldId && catalog.presentation && currentGraticule !== openingGraticule) {
              if (currentGraticule) catalog.presentation.graticule = currentGraticule;
              else delete catalog.presentation.graticule;
            }
            const previousLook = state.mapPresentation?.appearance_revision;
            const previousRealms = state.mapPresentation?.realm_palette_revision;
            state.mapPresentation = catalog.presentation || null;
            syncProjectionControl();
            if (state.mapEvidenceFilter !== 'all'
                && !state.mapEvidenceClasses.some(
                  row => row.id === state.mapEvidenceFilter)) {
              state.mapEvidenceFilter = 'all';
            }
            // Arriving at a world -- a page load, or a switch from another
            // one -- opens the map it was last left on in this window, then
            // its home view. After that the open view stands.
            const arriving = homeViewShownFor !== worldId;
            const leftOn = arriving ? rememberedViews()[worldId] : null;
            const homeView = arriving ? catalog.presentation?.home_view : null;
            homeViewShownFor = worldId;
            const resolved = workspace?.catalogueSelection?.(
              catalog, leftOn || homeView || state.activeLayer) || {
              views: [], groups: [], selected: null,
            };
            const previous = keepCurrentDrawing
              ? state.mapCatalog.find(view => view.id === state.activeLayer) : null;
            state.mapCatalog = resolved.views;
            state.mapCatalogGroups = resolved.groups;
            if (win.CustomEvent && (state.mapPresentation?.appearance_revision !== previousLook
                || state.mapPresentation?.realm_palette_revision !== previousRealms)) {
              doc.dispatchEvent?.(new win.CustomEvent('cartovox:map-look-changed', { detail: { worldId } }));
            }
            const selected = resolved.selected;
            if (catalog.record_part === 'opening') onOpening?.();
            if (!selected) {
              renderMapCatalog();
              return true;
            }
            state.activeMapGroup = selected.group;
            renderMapCatalog();
            const sameDrawing = previous && previous.id === selected.id
              && previous.url === selected.url && previous.projection?.id === selected.projection?.id
              && previous.resolution?.tiles?.revision === selected.resolution?.tiles?.revision;
            if (sameDrawing) selected._mapDetailWorldId = worldId;
            else selectMapView(selected.id, { preserveCamera });
            return true;
          } catch (error) {
            lastError = error;
            if (signal?.aborted || !initialized || version !== catalogVersion
                || state.activeWorldId !== worldId) return false;
            if (attempt < 2) {
              await new Promise(resolve => setTimeoutFn(
                resolve, 350 * (attempt + 1)));
            }
          }
        }
        context.logError?.(
          'Failed to load generated map catalogue:', lastError);
        const serviceResponded = Boolean(lastError?.serviceResponded);
        const failure = {
          title: serviceResponded ? 'Saved maps could not be loaded' : null,
          message: serviceResponded
            ? t('CartoVox is running, but could not load the saved map list. {error}', { error: lastError.message })
            : t('The saved maps are still on disk, but the local CartoVox service could not be reached. Restart CartoVox if needed, then retry.'),
          recovery: serviceResponded
            ? 'The map files remain on disk. Retry maps; if this continues, restart CartoVox and open this world again.'
            : null,
          retry: true,
        };
        if (keepCurrentDrawing) offerCatalogueRetry(failure);
        else clearMapCatalog(serviceResponded ? 'Maps unavailable' : 'Connection interrupted', failure);
        return false;
      }

      async function toggleBestQualityMaps() {
        if (!state.activeWorldId) return;
        const enabled = !context.bestMapDrawingsPreferred?.();
        context.saveBestMapDrawingPreference?.(enabled);
        if (!state.mapCatalog.length && !await loadMapCatalog()) return;
        // Best quality means four times the saved simulation grid. A saved
        // sheet's own denser drawings stay the author's choice per sheet.
        const eligible = state.mapCatalog.filter(view => {
          const capability = context.mapDetailCapability?.(view);
          const supported = capability?.supported_scales || [];
          return view.available && capability?.mode !== 'sheet_redraw'
            && supported.map(Number).includes(4);
        });
        for (const view of eligible) {
          state.mapDetailSelections[context.mapDetailKey?.(view)] =
            enabled ? '4' : 'auto';
        }
        context.renderWorldDashboard?.(state.activeWorldData || {});
        const status = node('best-map-quality-status');
        if (!eligible.length) {
          if (status) {
            status.textContent =
              t('This world has no maps that can be redrawn sharper.');
          }
          return;
        }
        context.setWorkbenchOpen?.(null, false);
        context.openMapLibrary?.();
        const active = context.currentMapView?.();
        const target = active && eligible.some(view => view.id === active.id)
          ? active
          : eligible.find(view => view.id === 'relief') || eligible[0];
        selectMapView(target.id);
        context.requestMapDetail?.(target, { force: true });
        if (status) {
          status.textContent = enabled
            ? t('Best-quality mode is on for {count} eligible maps. Each 4× drawing is generated and cached when opened.', { count: eligible.length })
            : t('Automatic map detail is restored.');
        }
      }

      const controller = Object.freeze({
        forgetView,
        changeProjection, changePolyhedralTurn, changeCentralMeridian, changeMapStyle, changeShallows, changeRivers, riversShown,
        syncProjectionControl,
        init,
        dispose,
        setMapActionLink,
        clearMapCatalog,
        mapEvidence,
        mapMatchesEvidence,
        handleEvidenceFilterChange,
        catalogViewsForGroup,
        mapLibraryEntriesForGroup,
        mapViewKindLabel,
        updateLayerScrollControls,
        scrollLayerViews,
        handleTablistKey,
        revealActiveLayerButton,
        renderMapLibraryEntry,
        renderEvidenceFilter,
        renderActiveMapEvidence,
        visibleInteractionPoints,
        renderInteractionPoints,
        renderMapCatalog,
        selectMapGroup,
        mapSeason,
        setMapSeason,
        restoreMapSeason,
        dynamicMapFilterKey,
        dynamicMapFilter,
        mapClassesAreCollapsed,
        setMapClassesCollapsed,
        toggleMapKey,
        mapViewUrl,
        updateMapViewDetails,
        displayMapView,
        refreshActiveDynamicMap,
        changePresentation,
        saveLookDefaults,
        selectMapView,
        showSpecies,
        setDynamicVariant,
        createMapView,
        loadMapCatalog,
        toggleBestQualityMaps,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, createPictureCache, thumbnailUrl, keyColours };
  }));
