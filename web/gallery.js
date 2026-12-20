/* Map gallery: every drawn sheet across every world, on one wall.
 *
 * The Atlas tab shows one world's plates. This surface lists the plates,
 * style renders and city plans of every committed world in the library. It
 * opens as one shelf per world: that world's best sheet large, then one card
 * per kind (the best city plan, the best regional sheet...) saying how many
 * there are, so twenty city plans read as one card that says twenty, not
 * twenty look-alike tiles. A shelf's "See all", or any filter, shows the
 * flat wall, with filters by world, kind and lettering. It reads one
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

  /* Which sheet speaks for a world or a kind: a whole-world sheet over a
     continent over a region over a style render over a city plan; a named
     sheet over its unlabelled twin; one drawn for the world as it is now
     over one that predates an edit; then the newest. */
  const KIND_RANK = Object.freeze({ world: 0, continent: 1, region: 2, style: 3, city: 4 });

  function sheetRank(item) {
    return [
      // A disc, region or flat world's own map speaks for it first.
      item.own_map ? -1 : KIND_RANK[item.kind] ?? 9,
      item.variant === 'unlabelled' ? 1 : 0,
      item.stale ? 1 : 0,
      -(Number(item.drawn_at) || 0),
    ];
  }

  function bestFirst(a, b) {
    const left = sheetRank(a);
    const right = sheetRank(b);
    for (let index = 0; index < left.length; index += 1) {
      if (left[index] !== right[index]) return left[index] - right[index];
    }
    return String(a.title).localeCompare(String(b.title));
  }

  /* A named sheet and its unlabelled twin are one drawing, twice. */
  function twinKey(item) {
    const file = String(item.file || item.title).replace(/-unlabelled(?=\.|$)/, '');
    return `${item.world_id}|${item.kind}|${file}`;
  }

  function withoutTwins(items) {
    const kept = new Map();
    for (const item of (items || []).slice().sort(bestFirst)) {
      const key = twinKey(item);
      if (!kept.has(key)) kept.set(key, item);
    }
    return [...kept.values()];
  }

  /* One shelf per world, its best sheet first:
       [{world_id, world_name, best, count, kinds: [{kind, best, count}]}]
     A world's count is its sheets, as the wall's own count says them; a
     kind's count is its drawings (a named sheet and its unlabelled twin are
     one), which is what its card stands for. The hero already shows its own kind's best, so that kind's card shows
     the next one (or is left out when there is none). Worlds drawn most
     recently come first. Pure, so it can be tested without a document. */
  function shelves(items) {
    const sheetsOf = new Map();
    for (const item of items || []) sheetsOf.set(item.world_id, (sheetsOf.get(item.world_id) || 0) + 1);
    const byWorld = new Map();
    for (const item of withoutTwins(items)) {
      if (!byWorld.has(item.world_id)) byWorld.set(item.world_id, []);
      byWorld.get(item.world_id).push(item);
    }
    const rows = [...byWorld.values()].map(sheets => {
      sheets.sort(bestFirst);
      const best = sheets[0];
      const byKind = new Map();
      for (const sheet of sheets) {
        if (!byKind.has(sheet.kind)) byKind.set(sheet.kind, []);
        byKind.get(sheet.kind).push(sheet);
      }
      const kinds = [...byKind.entries()].map(([kind, list]) => ({
        kind,
        count: list.length,
        best: list[0] === best ? list[1] || null : list[0],
      })).filter(row => row.best);
      return {
        world_id: best.world_id,
        world_name: best.world_name,
        best,
        count: sheetsOf.get(best.world_id),
        newest: Math.max(...sheets.map(sheet => Number(sheet.drawn_at) || 0)),
        kinds,
      };
    });
    return rows.sort((a, b) => b.newest - a.newest
      || String(a.world_name).localeCompare(String(b.world_name)));
  }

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

  /* A world's own map is titled by the server in the reader's language. */
  function titleOf(item) {
    return item.i18n?.title ? say(item.i18n.title, item.title) : String(item.title ?? '');
  }

  function letteringLabel(item) {
    if (item.kind === 'style' || item.kind === 'city' || item.own_map) return '';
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
      return Number.isFinite(date.getTime()) ? date.toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.()) : '';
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

    function cardHtml(item, index, shelf = null) {
      const lettering = letteringLabel(item);
      const meta = [item.world_name, kindNoun(item), lettering]
        .filter(Boolean).map(escapeHtml).join(' · ');
      const drawn = item.drawn_at ? escapeHtml(t('Drawn {date}', { date: formatDate(item.drawn_at) })) : '';
      const stale = item.stale
        ? `<span class="gallery-stale" title="${escapeHtml(item.stale.label || t('Earlier saved world'))}">`
          + `${escapeHtml(t('Before {reason}', { reason: staleReason(item) }))}</span>`
        : '';
      // On a world's shelf a kind's card says which kind it stands for and
      // how many there are; on the flat wall each card is one sheet.
      const kindName = KIND_LABELS[item.kind] ? t(KIND_LABELS[item.kind]) : item.kind;
      const kindLine = shelf && !shelf.hero
        ? `<span class="gallery-kind-line"><b>${escapeHtml(kindName)}</b>`
          + `${shelf.count > 1 ? ` · ${escapeHtml(t('best of {count}', { count: shelf.count }))}` : ''}</span>`
        : '';
      const seeAll = shelf && !shelf.hero && shelf.count > 1
        ? `<button type="button" class="text-btn gallery-see-all" data-gallery-shelf="${escapeHtml(item.world_id)}"`
          + ` data-gallery-shelf-kind="${escapeHtml(item.kind)}">${escapeHtml(t('See all {count}', { count: shelf.count }))}</button>`
        : '';
      // A shelf's hero is shown large, so it reads the 720-wide preview; a
      // card offers that one to a sharp screen.
      const wide = item.preview_url
        ? `${item.preview_url}${item.preview_url.includes('?') ? '&' : '?'}w=720` : '';
      const source = shelf?.hero && wide ? wide : (item.preview_url || item.url);
      const sharp = !shelf?.hero && wide
        ? ` srcset="${escapeHtml(item.preview_url)} 1x, ${escapeHtml(wide)} 2x"` : '';
      return `
        <article class="gallery-card${shelf?.hero ? ' gallery-hero' : ''}" data-gallery-item="${index}" data-kind="${escapeHtml(item.kind)}" data-world-shape="${escapeHtml(item.world_shape || 'globe')}">
          <button type="button" class="gallery-card-open" data-gallery-open="${index}"
                  aria-label="${escapeHtml(t('View {title} from {world}', { title: titleOf(item), world: item.world_name }))}">
            <img src="${escapeHtml(source)}"${sharp} alt="" loading="lazy" decoding="async">
          </button>
          <div class="gallery-card-body">
            ${kindLine}
            <strong>${escapeHtml(titleOf(item))}</strong>
            ${shelf ? '' : `<span>${meta}</span>`}
            <small>${drawn}${drawn && stale ? ' · ' : ''}${stale}</small>
            ${seeAll}
          </div>
        </article>`;
    }

    function grouped() {
      return !filters.world && !filters.kind && !filters.lettering;
    }

    /* The opening wall: one shelf per world. `visible` holds every sheet the
       shelves show, so the lightbox opens any of them by index. */
    function shelvesHtml() {
      visible = [];
      const place = item => { visible.push(item); return visible.length - 1; };
      return shelves(data.items).map(row => {
        const hero = cardHtml(row.best, place(row.best), { hero: true, count: 1 });
        const kinds = row.kinds.map(kind => cardHtml(kind.best, place(kind.best), kind)).join('');
        const summary = row.count === 1 ? t('1 sheet') : t('{count} sheets', { count: row.count });
        const every = row.count > 1
          ? `<button type="button" class="btn btn-ghost btn-sm" data-gallery-shelf="${escapeHtml(row.world_id)}"`
            + ` data-gallery-shelf-kind="">${escapeHtml(t('See every sheet'))}</button>`
          : '';
        return `
        <section class="gallery-shelf" data-gallery-world="${escapeHtml(row.world_id)}" aria-label="${escapeHtml(row.world_name)}">
          <header class="gallery-shelf-head">
            <h2>${escapeHtml(row.world_name)}</h2>
            <span>${escapeHtml(summary)}</span>
            ${every}
          </header>
          <div class="gallery-shelf-body${kinds ? ' has-kinds' : ''}">${hero}${kinds ? `<div class="gallery-shelf-kinds">${kinds}</div>` : ''}</div>
        </section>`;
      }).join('');
    }

    /* A shelf's "See all": the flat wall, narrowed to that world (and kind). */
    function openShelf(worldId, kind = '') {
      filters.world = String(worldId || '');
      filters.kind = String(kind || '');
      const world = el('gallery-world');
      const kindSelect = el('gallery-kind');
      if (world) world.value = filters.world;
      if (kindSelect) kindSelect.value = filters.kind;
      render();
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
      grid.classList.toggle('grouped', Boolean(visible.length && grouped()));
      if (!total) {
        grid.innerHTML = `<div class="empty-state"><p>${escapeHtml(t('No drawn sheets yet. Generate a world with Atlas checked, or draw an atlas for a saved world from its Atlas tab, and it appears here.'))}</p></div>`;
        return;
      }
      if (!visible.length) {
        grid.innerHTML = `<div class="empty-state"><p>${escapeHtml(t('Nothing matches these filters.'))}</p></div>`;
        return;
      }
      if (grouped()) {
        grid.innerHTML = shelvesHtml();
        wireWholePictures(grid);
        return;
      }
      grid.innerHTML = visible.map((item, index) => cardHtml(item, index)).join('');
      wireWholePictures(grid);
    }

    function wireWholePictures(grid) {
      const fit = img => {
        if (img?.naturalWidth > 0 && img?.naturalHeight > 0) {
          img.style?.setProperty?.('--picture-aspect', String(img.naturalWidth / img.naturalHeight));
          if (img.dataset) img.dataset.pictureSized = 'true';
        }
      };
      grid?.querySelectorAll?.('.gallery-card-open img')?.forEach?.(img => {
        img.addEventListener?.('load', () => fit(img));
        if (img.complete && img.naturalWidth > 0) fit(img);
      });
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

    function zoomImage() {
      const image = el('gallery-lightbox-img');
      if (!image?.style) return;
      const zoom = Number(el('gallery-zoom')?.value || 1);
      image.style.maxWidth = zoom === 1 ? '' : 'none';
      image.style.maxHeight = zoom === 1 ? '' : 'none';
      image.style.width = zoom === 1 ? '' : zoom * 100 + '%';
      image.parentElement?.scrollTo?.(0, 0);
    }

    function openLightbox(index) {
      const item = visible[Number(index)];
      const dialog = el('gallery-lightbox');
      if (!item || !dialog) return null;
      current = item;
      const image = el('gallery-lightbox-img');
      const title = el('gallery-lightbox-title');
      const meta = el('gallery-lightbox-meta');
      const full = el('gallery-lightbox-full');
      if (el('gallery-zoom')) el('gallery-zoom').value = '1';
      zoomImage();
      if (image) {
        // The 720-wide preview, not the 4800-wide sheet: the lightbox is a
        // look, and the Atlas tab and the Original link are the real thing.
        const preview = item.preview_url
          ? `${item.preview_url}${item.preview_url.includes('?') ? '&' : '?'}w=720`
          : item.url;
        image.src = preview;
        image.alt = titleOf(item);
      }
      if (title) title.textContent = titleOf(item);
      // A world's own map is no Atlas plate: it opens as the world.
      const atlas = el('btn-gallery-open-atlas');
      if (atlas) atlas.hidden = Boolean(item.own_map);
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
        const shelf = event?.target?.closest?.('[data-gallery-shelf]');
        if (shelf) {
          openShelf(shelf.dataset.galleryShelf, shelf.dataset.galleryShelfKind);
          return;
        }
        const open = event?.target?.closest?.('[data-gallery-open]');
        if (open) openLightbox(open.dataset.galleryOpen);
      });
      listen(el('btn-gallery-open-atlas'), 'click', () => { openInAtlas(); });
      listen(el('btn-gallery-open-world'), 'click', () => { openWorldMap(); });
      listen(el('btn-gallery-close'), 'click', () => { closeLightbox(); });
      listen(el('gallery-zoom'), 'change', zoomImage);
      listen(el('gallery-lightbox'), 'keydown', event => {
        if (event.target === el('gallery-zoom') || !current) return;
        const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!step) return;
        event.preventDefault();
        openLightbox((visible.indexOf(current) + step + visible.length) % visible.length);
      });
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
      init, load, render, dispose, openLightbox, closeLightbox, openInAtlas, openWorldMap, openShelf,
      filters: () => ({ ...filters }),
      visible: () => visible.slice(),
      current: () => current,
    };
    return controller;
  }

  return { create, filterItems, sortItems, shelves, withoutTwins, titleOf, KIND_LABELS };
}));
