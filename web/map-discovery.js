/* Layer discovery preferences. Map selection and rendering stay in map-catalog. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapDiscovery = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const STORAGE_KEY = 'cartovox.mapDiscovery.v1';
  const words = value => String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const ids = value => [...new Set(Array.isArray(value) ? value.filter(id => typeof id === 'string' && id) : [])];

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create({state, storage, document: doc = {}, window: win = {}, onChange = () => {}}) {
    const node = id => doc.getElementById?.(id);
    let saved = new Map(), raw = null, world = null, query = '', list = 'all';
    let temporary = false, initialized = false;
    const listeners = [];
    function read() {
      try {
        const next = storage?.getItem(STORAGE_KEY) || null;
        if (next === raw) return;
        const value = JSON.parse(next || '{}');
        saved = new Map(Object.entries(value && typeof value === 'object' && !Array.isArray(value) ? value : {})
          .map(([key, row]) => [key, {favourites: ids(row?.favourites), recent: ids(row?.recent).slice(0, 12)}]));
        raw = next;
        temporary = false;
      } catch (_error) { /* An unavailable store must not prevent browsing. */ }
    }
    read();
    function write() {
      const next = JSON.stringify(Object.fromEntries(saved));
      try {
        if (!storage?.setItem) throw new Error(t('Storage unavailable'));
        storage.setItem(STORAGE_KEY, next); raw = next; temporary = false;
      } catch (_error) { temporary = true; }
    }
    function syncWorld() {
      if (world === state.activeWorldId) return;
      world = state.activeWorldId; query = ''; list = 'all';
      const search = node('map-layer-search');
      if (search) search.value = '';
      showSearch(false);
    }
    /* The search field waits behind its button in the window's header
       (owner, 20 Dec): the categories and their maps lead the window. */
    function searchShown() { return node('map-discovery')?.hidden === false; }
    function showSearch(open) {
      const box = node('map-discovery');
      if (box) box.hidden = !open;
      node('btn-map-search')?.setAttribute?.('aria-expanded', String(Boolean(open)));
    }
    function openSearch() {
      const search = node('map-layer-search');
      if (!search || search.disabled) return false;
      showSearch(true);
      search.focus?.({preventScroll: true});
      search.select?.();
      const drawer = node('generated-map-library');
      if (drawer) drawer.scrollTop = 0;
      return true;
    }
    function closeSearch(focusButton = true) {
      const had = Boolean(query);
      query = '';
      const search = node('map-layer-search');
      if (search) search.value = '';
      showSearch(false);
      if (had) onChange();
      if (focusButton) node('btn-map-search')?.focus?.({preventScroll: true});
    }
    /* Favourites are one of the categories: their tab lists the starred maps. */
    function showList(next) {
      const mode = next === 'favourites' ? 'favourites' : 'all';
      if (mode === list) return false;
      list = mode;
      onChange();
      return true;
    }
    function preferences() {
      syncWorld();
      return saved.get(world) || {favourites: [], recent: []};
    }
    function filtering() { syncWorld(); return Boolean(query.trim()) || list !== 'all'; }
    function querying() { syncWorld(); return Boolean(query.trim()); }
    function listing() { syncWorld(); return list; }
    function filter(views) {
      const preferencesForWorld = preferences();
      const terms = words(query);
      const result = views.filter(view => {
        // A search looks through every map, whichever category is open.
        if (list !== 'all' && !terms.length && !preferencesForWorld[list].includes(view.id)) return false;
        const group = state.mapCatalogGroups?.find(row => row.id === view.group);
        // The view's own keywords and the catalogue's synonyms ("rain" finds
        // Annual rainfall), and the title as the reader sees it translated.
        const said = globalThis.AtlasInterfaceLanguage?.t?.(view.title || '') || '';
        const tokens = words(`${view.title || ''} ${said} ${view.description || ''} ${group?.title || ''} ${view.kind || ''} ${view.keywords || ''} ${view.search_terms || ''}`);
        // Each typed word starts a word of the view's, so "rain" does not
        // find every terrain map and "vol" still finds Volcanoes.
        return terms.every(term => tokens.some(token => token.startsWith(term)));
      });
      if (list === 'recent' && !terms.length) result.sort((a, b) => preferencesForWorld.recent.indexOf(a.id) - preferencesForWorld.recent.indexOf(b.id));
      return result;
    }
    function orderEntries(entries) {
      if (list !== 'recent') {
        // A map whose title the search names comes first, so "biomes" then
        // Enter opens Biomes rather than Underworld, whose description
        // mentions subterranean biomes and whose category is listed earlier.
        const terms = words(query);
        if (!terms.length) return entries;
        const titled = entry => entry.views.some(view => {
          const tokens = words(`${view.title || ''} ${globalThis.AtlasInterfaceLanguage?.t?.(view.title || '') || ''}`);
          return terms.every(term => tokens.some(token => token.startsWith(term)));
        });
        return [...entries.filter(titled), ...entries.filter(entry => !titled(entry))];
      }
      const recent = preferences().recent;
      const rank = entry => Math.min(...entry.views.map(view => recent.indexOf(view.id)).filter(index => index >= 0));
      return [...entries].sort((a, b) => rank(a) - rank(b));
    }
    function record(view) {
      const current = preferences();
      if (!world || !view?.available || current.recent[0] === view.id) return;
      saved.set(world, {...current, recent: [view.id, ...current.recent.filter(id => id !== view.id)].slice(0, 12)});
      write();
    }
    function toggleFavourite() {
      const current = preferences();
      const view = state.mapCatalog.find(row => row.id === state.activeLayer && row.available);
      if (!world || !view) return;
      const favourites = current.favourites.includes(view.id)
        ? current.favourites.filter(id => id !== view.id) : [...current.favourites, view.id];
      saved.set(world, {...current, favourites}); write(); onChange();
    }
    function reset() {
      query = ''; state.mapEvidenceFilter = 'all';
      const search = node('map-layer-search');
      if (search) search.value = '';
      onChange(); search?.focus?.({preventScroll: true});
    }
    function render(count) {
      const current = preferences();
      const active = state.mapCatalog.find(row => row.id === state.activeLayer && row.available);
      const favourite = node('btn-favourite-map');
      if (favourite) {
        const on = Boolean(active && current.favourites.includes(active.id));
        favourite.disabled = !active;
        favourite.setAttribute('aria-pressed', String(on));
        favourite.textContent = on ? '★' : '☆';
        // The map's title as the key says it (map-legend.js).
        const title = active ? t(active.title) : '';
        const label = !active ? t('Favourite this map layer')
          : on ? t('Remove {map} from favourites', { map: title }) : t('Add {map} to favourites', { map: title });
        favourite.setAttribute('aria-label', label);
        // The star's name is short; the tip says what happens to the map.
        favourite.title = !active ? label
          : on ? t('Take this map style out of your favourites.')
          : t('Save this map style to your favourites so it is easy to find again.');
      }
      const enabled = Boolean(world && state.mapCatalog.length);
      const search = node('map-layer-search');
      if (search) search.disabled = !enabled;
      const opener = node('btn-map-search');
      if (opener) opener.disabled = !enabled;
      if (!enabled && searchShown()) showSearch(false);
      const clear = node('map-discovery-reset');
      // The field clears itself (its ×, or Escape); Reset also clears the
      // method filter set under How this map was made.
      if (clear) clear.hidden = state.mapEvidenceFilter === 'all';
      const status = node('map-discovery-status');
      if (status) {
        // A search says how many it found; the Favourites category speaks
        // only when it is empty.
        const empty = list === 'favourites' && !count;
        status.hidden = !querying() && !empty && !temporary;
        const none = list === 'favourites' && !query.trim()
          ? t('No favourite layers match. Open a layer and use the star below its title.')
          : list === 'recent' && !query.trim() ? t('No recently opened layers match.')
            : t('No matching layers. Try another search or reset the filters.');
        status.textContent = `${querying() || empty ? count ? (count === 1 ? t('1 matching map.') : t('{count} matching maps.', { count })) : none : ''}${temporary
          ? ` ${t('Favourites and recent layers are kept for this session only; local storage is unavailable.')}` : ''}`.trim();
      }
    }
    function listen(target, event, callback) {
      if (!target?.addEventListener) return;
      target.addEventListener(event, callback); listeners.push(() => target.removeEventListener(event, callback));
    }
    function init() {
      if (initialized) return; initialized = true;
      listen(node('map-layer-search'), 'input', event => {
        if (query === event.target.value) return;
        query = event.target.value;
        onChange();
        // A new result list starts below the sticky search controls, even
        // when the drawer was scrolled to the previous map's reading.
        const drawer = node('generated-map-library');
        if (drawer) drawer.scrollTop = 0;
      });
      listen(node('btn-map-search'), 'click', () => {
        if (searchShown()) closeSearch(); else openSearch();
      });
      // Ctrl+F (Cmd+F on a Mac) or / within the window opens its search.
      listen(node('generated-map-library'), 'keydown', event => {
        const typing = event.target?.closest?.('input, textarea, select, [contenteditable="true"]');
        const find = (event.key === 'f' || event.key === 'F') && (event.ctrlKey || event.metaKey) && !event.altKey;
        const slash = event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey && !typing;
        if ((find || slash) && openSearch()) { event.preventDefault(); event.stopPropagation(); }
      });
      listen(node('map-discovery'), 'keydown', event => {
        // Escape empties the search first, then folds it back to its button.
        if (event.key === 'Escape') {
          event.preventDefault(); event.stopPropagation();
          if (query.trim() || state.mapEvidenceFilter !== 'all') reset();
          else closeSearch();
          return;
        }
        if (event.key === 'Enter' && event.target === node('map-layer-search')) {
          event.preventDefault(); node('layer-bar')?.querySelector('.layer-btn:not(:disabled)')?.click();
        }
      });
      listen(node('btn-favourite-map'), 'click', toggleFavourite);
      listen(node('map-discovery-reset'), 'click', reset);
      listen(win, 'storage', event => { if (event.key === STORAGE_KEY || event.key === null) { read(); onChange(); } });
      listen(win, 'atlas:preferences-changed', event => {
        if (event?.detail?.resetAll) { saved.clear(); temporary = false; }
        else read();
        onChange();
      });
    }
    function dispose() { for (const remove of listeners.splice(0)) remove(); initialized = false; }
    function recent() { return [...preferences().recent]; }
    function favourites() { return [...preferences().favourites]; }
    return {init, dispose, syncWorld, filtering, querying, listing, showList, openSearch, closeSearch,
      searchShown, filter, orderEntries, record, recent, favourites, render, toggleFavourite};
  }
  return {create};
}));
