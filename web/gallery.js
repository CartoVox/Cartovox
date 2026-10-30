/* Map gallery: every drawn sheet across every world, on one wall.
 *
 * The Atlas tab shows one world's plates. This surface lists the plates,
 * style renders and city plans of every committed world in the library,
 * newest first, with filters by world, kind and lettering. It reads one
 * endpoint and never draws anything; thumbnails are the Atlas tab's own
 * preview cache, built on first view. A sheet opens in a lightbox, and from
 * there in the world's Atlas tab at that very plate, or as the world itself.
 */
(function attachAtlasGallery(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGallery = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function atlasGalleryModule() {
  'use strict';

  // The wall's words in the reader's language (web/interface-language.js),
  // and a sentence the server wrote from the message it sent beside it.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
    ?? String(english ?? '');

  const KIND_LABELS = Object.freeze({
    world: 'World sheets', continent: 'Continent sheets', region: 'Regional sheets',
    city: 'City plans', style: 'Style renders',
  });
  const KIND_NOUN = Object.freeze({
    world: 'world sheet', continent: 'continent sheet', region: 'regional sheet',
    city: 'city plan', style: 'style render',
  });
  const SORTS = Object.freeze({
    newest: (a, b) => (b.drawn_at || 0) - (a.drawn_at || 0),
    oldest: (a, b) => (a.drawn_at || 0) - (b.drawn_at || 0),
    world: (a, b) => String(a.world_name).localeCompare(String(b.world_name))
      || (b.drawn_at || 0) - (a.drawn_at || 0),
    title: (a, b) => String(a.title).localeCompare(String(b.title))
      || String(a.world_name).localeCompare(String(b.world_name)),
  });

  /* Pure, so the filter can be tested without a document. */
  function filterItems(items, filters = {}) {
    const world = String(filters.world || '');
    const kind = String(filters.kind || '');
    const lettering = String(filters.lettering || '');
    return (items || []).filter(item => {
      if (world && item.world_id !== world) return false;
      if (kind && item.kind !== kind) return false;
      if (lettering === 'named' && item.variant !== 'named') return false;
      if (lettering === 'unlabelled' && item.variant !== 'unlabelled') return false;
      return true;
    });
  }

  function sortItems(items, sort = 'newest') {
    const compare = SORTS[sort] || SORTS.newest;
    return (items || []).slice().sort(compare);
  }

  function kindNoun(item) {
    return KIND_NOUN[item.kind] ? t(KIND_NOUN[item.kind]) : item.kind;
  }

  // Which later edit the sheet predates, as the server said it.
  function staleReason(item) {
    return item.stale?.reason ? say(item.stale.i18n?.reason, item.stale.reason) : t('a later edit');
  }

  function letteringLabel(item) {
    if (item.kind === 'style' || item.kind === 'city') return '';
    return item.variant === 'unlabelled' ? t('no labels') : t('named');
  }

  function create(context = {}) {
    const doc = context.document;
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const openWorld = context.openWorld || (async () => {});
    const switchTab = context.switchTab || (() => {});
    const logError = context.logError || (() => {});
    const formatDate = context.formatDate || (seconds => {
      const date = new Date(Number(seconds) * 1000);
      return Number.isFinite(date.getTime()) ? date.toLocaleDateString() : '';
    });
    const ownedListeners = [];
    const filters = { world: '', kind: '', lettering: '', sort: 'newest' };
    let data = null;
    let visible = [];
    let current = null;
    let loadVersion = 0;
    let initialized = false;

    function el(id) { return doc?.getElementById?.(id) || null; }

    function listen(target, type, handler) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler);
      ownedListeners.push(() => target.removeEventListener(type, handler));
    }

    function status(message, isError = false) {
      const status = el('gallery-status');
      if (!status) return;
      status.textContent = message || '';
      status.classList.toggle('is-error', Boolean(isError));
    }

    /* --- rendering ------------------------------------------------------- */

    function renderWorldOptions() {
      const select = el('gallery-world');
      if (!select) return;
      const worlds = data?.worlds || [];
      select.innerHTML = ['<option value="" data-i18n="Every world">Every world</option>']
        .concat(worlds.map(world => `<option value="${escapeHtml(world.id)}">`
          + `${escapeHtml(world.name)} (${world.item_count})</option>`)).join('');
      if (!worlds.some(world => world.id === filters.world)) filters.world = '';
      select.value = filters.world;
    }

    function renderKindOptions() {
      const select = el('gallery-kind');
      if (!select) return;
      const counts = data?.counts?.by_kind || {};
      const kinds = (data?.kinds || Object.keys(KIND_LABELS)).filter(kind => counts[kind]);
      select.innerHTML = ['<option value="" data-i18n="Every kind">Every kind</option>']
        .concat(kinds.map(kind => `<option value="${escapeHtml(kind)}">`
          + `${escapeHtml(KIND_LABELS[kind] ? t(KIND_LABELS[kind]) : kind)} (${counts[kind]})</option>`)).join('');
      if (filters.kind && !counts[filters.kind]) filters.kind = '';
      select.value = filters.kind;
    }

    function cardHtml(item, index) {
      const lettering = letteringLabel(item);
      const meta = [item.world_name, kindNoun(item), lettering]
        .filter(Boolean).map(escapeHtml).join(' · ');
      const drawn = item.drawn_at ? escapeHtml(t('Drawn {date}', { date: formatDate(item.drawn_at) })) : '';
      const stale = item.stale
        ? `<span class="gallery-stale" title="${escapeHtml(item.stale.label || t('Earlier saved world'))}">`
          + `${escapeHtml(t('Before {reason}', { reason: staleReason(item) }))}</span>`
        : '';
      return `
        <article class="gallery-card" data-gallery-item="${index}" data-kind="${escapeHtml(item.kind)}">
          <button type="button" class="gallery-card-open" data-gallery-open="${index}"
                  aria-label="${escapeHtml(t('View {title} from {world}', { title: item.title, world: item.world_name }))}">
            <img src="${escapeHtml(item.preview_url || item.url)}" alt="" loading="lazy" decoding="async">
          </button>
          <div class="gallery-card-body">
            <strong>${escapeHtml(item.title)}</strong>
            <span>${meta}</span>
            <small>${drawn}${drawn && stale ? ' · ' : ''}${stale}</small>
          </div>
        </article>`;
    }

    function render() {
      const grid = el('gallery-grid');
      const count = el('gallery-count');
      if (!grid) return;
      if (!data) {
        grid.innerHTML = '';
        if (count) count.textContent = '';
        return;
      }
      visible = sortItems(filterItems(data.items, filters), filters.sort);
      const total = data.items?.length || 0;
      if (count) {
        const worlds = data.counts?.worlds || 0;
        count.textContent = visible.length !== total
          ? t('{visible} of {total} sheets', { visible: visible.length, total })
          : total === 1 && worlds === 1 ? t('1 sheet across 1 world')
          : total === 1 ? t('1 sheet across {worlds} worlds', { worlds })
          : worlds === 1 ? t('{total} sheets across 1 world', { total })
          : t('{total} sheets across {worlds} worlds', { total, worlds });
      }
      if (!total) {
        grid.innerHTML = `<div class="empty-state"><p>${escapeHtml(t('No drawn sheets yet. Generate a world with Atlas checked, or draw an atlas for a saved world from its Atlas tab, and it appears here.'))}</p></div>`;
        return;
      }
      if (!visible.length) {
        grid.innerHTML = `<div class="empty-state"><p>${escapeHtml(t('Nothing matches these filters.'))}</p></div>`;
        return;
      }
      grid.innerHTML = visible.map((item, index) => cardHtml(item, index)).join('');
    }

    /* --- loading --------------------------------------------------------- */

    async function load() {
      const version = ++loadVersion;
      status(t('Listing every drawn sheet…'));
      try {
        const response = await request('/api/gallery');
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || t('The gallery could not be listed'));
        if (version !== loadVersion) return data;
        data = body;
        renderWorldOptions();
        renderKindOptions();
        render();
        status('');
      } catch (error) {
        if (version !== loadVersion) return data;
        logError('Failed to load the gallery:', error);
        status(t('The gallery could not be listed: {error}', { error: error.message }), true);
        const grid = el('gallery-grid');
        if (grid) grid.innerHTML = '';
      }
      return data;
    }

    /* --- the lightbox ---------------------------------------------------- */

    function openLightbox(index) {
      const item = visible[Number(index)];
      const dialog = el('gallery-lightbox');
      if (!item || !dialog) return null;
      current = item;
      const image = el('gallery-lightbox-img');
      const title = el('gallery-lightbox-title');
      const meta = el('gallery-lightbox-meta');
      const full = el('gallery-lightbox-full');
      if (image) {
        // The 720-wide preview, not the 4800-wide sheet: the lightbox is a
        // look, and the Atlas tab and the Original link are the real thing.
        const preview = item.preview_url
          ? `${item.preview_url}${item.preview_url.includes('?') ? '&' : '?'}w=720`
          : item.url;
        image.src = preview;
        image.alt = item.title;
      }
      if (title) title.textContent = item.title;
      if (meta) {
        const parts = [item.world_name, kindNoun(item), letteringLabel(item)]
          .filter(Boolean);
        if (item.drawn_at) parts.push(t('drawn {date}', { date: formatDate(item.drawn_at) }));
        if (item.stale) parts.push(t('before {reason}', { reason: staleReason(item) }));
        meta.textContent = parts.join(' · ');
      }
      if (full) full.href = item.url;
      if (typeof dialog.showModal === 'function' && !dialog.open) dialog.showModal();
      return item;
    }

    function closeLightbox() {
      const dialog = el('gallery-lightbox');
      if (dialog && typeof dialog.close === 'function' && dialog.open) dialog.close();
      current = null;
    }

    /* --- leaving for the world ------------------------------------------- */

    async function openInAtlas(item = current) {
      if (!item) return false;
      // The Atlas tab selects this sheet instead of its first plate once
      // the world's plates have listed; see atlas-browser.js.
      state.pendingAtlasPlate = { worldId: item.world_id, url: item.url };
      closeLightbox();
      await openWorld(item.world_id, { restoreTab: false });
      switchTab('atlas');
      return true;
    }

    async function openWorldMap(item = current) {
      if (!item) return false;
      closeLightbox();
      await openWorld(item.world_id);
      return true;
    }

    /* --- wiring ---------------------------------------------------------- */

    function bindFilter(id, key) {
      listen(el(id), 'change', event => {
        filters[key] = String(event?.target?.value ?? el(id)?.value ?? '');
        render();
      });
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(el('btn-open-gallery'), 'click', () => { switchTab('gallery'); });
      listen(el('btn-gallery-back'), 'click', () => { switchTab('archive'); });
      listen(el('btn-gallery-refresh'), 'click', () => { load(); });
      bindFilter('gallery-world', 'world');
      bindFilter('gallery-kind', 'kind');
      bindFilter('gallery-lettering', 'lettering');
      bindFilter('gallery-sort', 'sort');
      listen(el('gallery-grid'), 'click', event => {
        const open = event?.target?.closest?.('[data-gallery-open]');
        if (open) openLightbox(open.dataset.galleryOpen);
      });
      listen(el('btn-gallery-open-atlas'), 'click', () => { openInAtlas(); });
      listen(el('btn-gallery-open-world'), 'click', () => { openWorldMap(); });
      listen(el('btn-gallery-close'), 'click', () => { closeLightbox(); });
      listen(el('gallery-lightbox'), 'close', () => { current = null; });
      return controller;
    }

    function dispose() {
      ownedListeners.splice(0).forEach(off => off());
      initialized = false;
      data = null;
      visible = [];
      current = null;
    }

    const controller = {
      init, load, render, dispose, openLightbox, closeLightbox, openInAtlas, openWorldMap,
      filters: () => ({ ...filters }),
      visible: () => visible.slice(),
      current: () => current,
    };
    return controller;
  }

  return { create, filterItems, sortItems, KIND_LABELS };
}));
