/* A temporary reading desk. Decisions and persistence stay with the owners. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasProjectReview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SOURCES = [
    ['atlas', 'Atlas sheets', 'atlas'], ['naming', 'Names', 'lore'],
    ['continuity', 'Continuity', 'chronicle'], ['plausibility', 'Plausibility', 'review'],
    ['questions', 'Author questions', 'search'],
  ];
  const SOURCE_ORDER = Object.fromEntries(SOURCES.map(([id], index) => [id, index]));
  function create({document: doc, state, fetch: request, escapeHtml: esc, model, flush, openTarget}) {
    const node = id => doc.getElementById(`review-${id}`);
    const dialog = () => doc.getElementById('project-review');
    const listeners = [];
    let initialized = false, generation = 0, world = null, filter = 'all', query = '', page = 0, sources = {}, opening = false;
    let checkedAt = 0, restore = null;
    const current = token => token === generation && world === state.activeWorldId && dialog().open;
    const key = row => JSON.stringify([row.source, row.target]);
    const rows = () => SOURCES.flatMap(([id]) => sources[id]?.items || []);
    function render() {
      const all = rows();
      const pending = all.filter(row => !row.optional)
        .sort((a, b) => Number(Boolean(b.blocker)) - Number(Boolean(a.blocker))
          || (SOURCE_ORDER[a.source] ?? 99) - (SOURCE_ORDER[b.source] ?? 99));
      const possibilities = all.filter(row => row.optional);
      const pool = filter === 'all' ? pending : filter === 'possibilities' ? possibilities
        : [...pending, ...possibilities].filter(row => row.source === filter);
      const visible = pool.filter(row => `${row.title} ${row.detail} ${row.label}`.toLocaleLowerCase().includes(query.toLocaleLowerCase()));
      const changed = world !== state.activeWorldId;
      const busy = !changed && Object.values(sources).some(row => row.loading);
      const failed = Object.values(sources).filter(row => row.error || row.partial).length;
      node('status').textContent = changed ? t('The active world changed. Refresh reports to review it.') : !world ? t('Open a saved world, then refresh reports to review it.') : busy ? t('Reading saved reports…')
        : failed ? t('{count} items to consider · {failed} sources need another look. Decisions stay in their original tools.', {count: pending.length, failed})
          : t('{count} items to consider. Decisions stay in their original tools.', {count: pending.length});
      node('reload').disabled = busy || opening;
      const checked = node('checked');
      if (checked) {
        checked.textContent = !world ? t('Not checked yet')
          : busy ? t('Checking saved reports')
            : checkedAt ? t('Last checked {time}', {time: globalThis.AtlasFormatting?.dateText?.(checkedAt, {dateStyle: 'medium', timeStyle: 'short'})
              || new Intl.DateTimeFormat(globalThis.AtlasInterfaceLanguage?.locale?.(), {dateStyle: 'medium', timeStyle: 'short'}).format(new Date(checkedAt * 1000))})
              : t('Not checked yet');
      }
      node('all').setAttribute('aria-pressed', String(filter === 'all'));
      node('all').textContent = t('Your decisions · {count}', {count: pending.length});
      node('possibilities').textContent = t('Possibilities · {count}', {count: possibilities.length});
      node('possibilities').setAttribute('aria-pressed', String(filter === 'possibilities'));
      for (const [id] of SOURCES) {
        const source = sources[id], count = source?.items.length || 0;
        node(`source-${id}`).setAttribute('aria-pressed', String(filter === id));
        node(`source-${id}-count`).textContent = source?.loading ? t('Reading…') : source?.error ? t('Unavailable')
          : source ? `${count === 1 ? t('1 item') : t('{count} items', {count})}${source.partial ? ` · ${t('partial')}` : ''}` : t('Not read');
      }
      node('coverage').innerHTML = SOURCES.filter(([id]) => filter === 'all' || filter === id || (filter === 'possibilities' && sources[id]?.items.some(row => row.optional))).map(([id, label]) => {
        const source = sources[id];
        return source && !source.loading ? `<p><strong>${esc(t(label))}.</strong> ${esc(source.error || source.note || '')}</p>` : '';
      }).join('');
      page = Math.max(0, Math.min(page, Math.ceil(visible.length / 25) - 1));
      const resultsHtml = visible.slice(page * 25, (page + 1) * 25).map(row => `<article class="review-item" data-source="${row.source}" data-review-key="${esc(key(row))}">
        <div class="review-item-copy"><span class="eyebrow">${row.blocker ? esc(t('Blocker')) + ' · ' : ''}${esc(t(row.label))}</span><h3>${esc(row.title)}</h3><p>${esc(row.detail)}</p></div>
        <div class="review-item-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-review-item="${esc(key(row))}" ${changed || opening || sources[row.source]?.loading ? 'disabled' : ''} title="${esc(t('Go to this finding in its original tool.'))}">${esc(row.action)} <span aria-hidden="true">↗</span></button>
        <button type="button" class="btn btn-ghost btn-sm" data-review-recheck="${esc(row.source)}" ${changed || opening || sources[row.source]?.loading ? 'disabled' : ''} title="${esc(t('Read this source again.'))}">${esc(t('Recheck'))}</button>
        </div></article>`).join('')
        || `<p class="review-empty">${esc(busy ? t('Opening the field notes…') : !world ? t('Your world’s unfinished threads will gather here.') : query ? t('No matching items. Try a different name or phrase.') : failed ? t('No items from the reports read so far. Check source coverage below.') : filter === 'all' && possibilities.length ? t('Nothing needs your decision. Explore Possibilities for writing prompts and optional ideas.') : t('No open items in these reports. There is always more to invent.'))}</p>`;
      if (node('results').innerHTML !== resultsHtml) node('results').innerHTML = resultsHtml;
      node('pagination').hidden = visible.length <= 25;
      node('previous').disabled = page === 0;
      node('next').disabled = (page + 1) * 25 >= visible.length;
      node('page').textContent = `${page + 1} / ${Math.max(1, Math.ceil(visible.length / 25))}`;
    }
    async function read(url) {
      const result = await request(url), data = await result.json();
      if (!result.ok) throw new Error(data.error || t('This report could not be read. Try Refresh reports.'));
      return data;
    }
    async function reload() {
      if (world !== state.activeWorldId) { filter = 'all'; query = ''; node('search').value = ''; page = 0; }
      world = state.activeWorldId;
      node('world').textContent = state.activeWorldData?.name || t('Your world');
      const token = ++generation, worldId = world;
      if (!worldId) { sources = {}; checkedAt = 0; render(); return; }
      sources = Object.fromEntries(SOURCES.map(([id]) => [id, {loading: true, items: []}]));
      node('notice').textContent = ''; render();
      const base = `/api/worlds/${encodeURIComponent(worldId)}`;
      const load = async (id, task) => {
        try { const result = await task(); if (current(token)) sources[id] = result; }
        catch (error) { if (current(token)) sources[id] = {items: [], error: error.message}; }
        if (current(token)) render();
      };
      await Promise.allSettled([
        load('atlas', async () => model.atlas(await read(`${base}/plates`))),
        load('naming', async () => model.naming(await read(`${base}/names`))),
        load('questions', async () => model.questions(await read(base))),
        load('plausibility', async () => model.plausibility(await read(`${base}/climate-plausibility`))),
        load('continuity', async () => {
          if (!await flush()) throw new Error(t('Save or resolve the open manuscript draft before checking continuity.'));
          if (!current(token)) return {items: []};
          const listing = await read(`${base}/manuscript`);
          if (!Array.isArray(listing.books)) throw new Error(t('The book listing could not be read.'));
          const queue = [...listing.books], results = new Map();
          const worker = async () => {
            while (queue.length && current(token)) {
              const book = queue.shift();
              try { results.set(book.id, model.continuity(await read(`${base}/manuscript/continuity?book=${encodeURIComponent(book.id)}`))); }
              catch (error) { results.set(book.id, {items: [], partial: true, note: `${book.title}: ${error.message}`}); }
              if (current(token)) {
                sources.continuity = {loading: true, items: listing.books.flatMap(row => results.get(row.id)?.items || [])}; render();
              }
            }
          };
          await Promise.allSettled([worker(), worker()]);
          const reports = listing.books.map(book => results.get(book.id)).filter(Boolean);
          return {items: reports.flatMap(row => row.items), partial: reports.some(row => row.partial) || Boolean(listing.unavailable_books?.length),
            note: reports.map(row => row.note).concat((listing.unavailable_books || []).map(row => `${row.id}: ${row.reason}`)).join(' ') || 'No listed books to check.'};
        }),
      ]);
      if (token === generation && dialog().open && world !== state.activeWorldId) render();
      if (token === generation && worldId && current(token)) {
        checkedAt = Date.now() / 1000;
        render();
        if (restore?.itemKey) {
          const escaped = globalThis.CSS?.escape ? CSS.escape(restore.itemKey) : restore.itemKey.replace(/"/g, '\\"');
          const item = node('results').querySelector?.(`[data-review-key="${escaped}"]`);
          item?.scrollIntoView?.({block: 'nearest'});
          item?.querySelector?.('[data-review-item]')?.focus?.();
          restore = null;
        }
      }
    }
    async function recheck(sourceId) {
      if (!world || world !== state.activeWorldId || opening) return;
      const token = generation, worldId = world;
      const base = `/api/worlds/${encodeURIComponent(worldId)}`;
      sources[sourceId] = {loading: true, items: sources[sourceId]?.items || []};
      render();
      try {
        let result;
        if (sourceId === 'atlas') result = model.atlas(await read(`${base}/plates`));
        else if (sourceId === 'naming') result = model.naming(await read(`${base}/names`));
        else if (sourceId === 'questions') result = model.questions(await read(base));
        else if (sourceId === 'plausibility') result = model.plausibility(await read(`${base}/climate-plausibility`));
        else {
          if (!await flush()) throw new Error(t('Save or resolve the open manuscript draft before checking continuity.'));
          const listing = await read(`${base}/manuscript`);
          const reports = [];
          for (const book of listing.books || []) {
            try { reports.push(model.continuity(await read(`${base}/manuscript/continuity?book=${encodeURIComponent(book.id)}`))); }
            catch (error) { reports.push({items: [], partial: true, note: `${book.title}: ${error.message}`}); }
          }
          result = {items: reports.flatMap(row => row.items), partial: reports.some(row => row.partial) || Boolean(listing.unavailable_books?.length),
            note: reports.map(row => row.note).concat((listing.unavailable_books || []).map(row => `${row.id}: ${row.reason}`)).join(' ') || 'No listed books to check.'};
        }
        if (token === generation && world === state.activeWorldId) {
          sources[sourceId] = result;
          checkedAt = Date.now() / 1000;
        }
      } catch (error) {
        if (token === generation && world === state.activeWorldId) sources[sourceId] = {items: [], error: error.message};
      }
      if (dialog().open) render();
    }
    function hideReturn() {
      const strip = doc.getElementById('review-return');
      if (strip) strip.hidden = true;
      doc.body?.classList?.remove('has-review-return');
    }
    function showReturn() {
      const strip = doc.getElementById('review-return');
      if (strip) strip.hidden = false;
      doc.body?.classList?.add('has-review-return');
      if (strip && doc.body?.style) {
        doc.body.style.setProperty('--guide-return-h', `${Math.ceil(strip.getBoundingClientRect().height)}px`);
      }
    }
    // Source filters belong to this visit. Back should leave Review only
    // after the reader has stepped back through the filters they chose.
    const trail = [];
    function choose(id) {
      if (filter === id) return;
      trail.push({filter, query, page});
      filter = id;
      page = 0;
      render();
    }
    function back(event) {
      if (!dialog().open || !trail.length || world !== state.activeWorldId) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.repeat) return;
      ({filter, query, page} = trail.pop());
      node('search').value = query;
      render();
    }
    async function open() {
      trail.length = 0;
      hideReturn();
      if (world !== state.activeWorldId) { filter = 'all'; query = ''; node('search').value = ''; page = 0; }
      world = state.activeWorldId;
      node('world').textContent = state.activeWorldData?.name || t('Your world');
      if (restore) {
        filter = restore.filter; query = restore.query; page = restore.page;
        node('search').value = restore.query;
      } else {
        filter = 'all'; query = ''; page = 0; node('search').value = '';
      }
      dialog().showModal();
      await reload();
    }
    function close() { generation += 1; dialog().close(); hideReturn(); node('open').focus(); }
    async function follow(itemKey) {
      const row = rows().find(row => key(row) === itemKey), worldId = world, token = generation;
      if (!row || opening) return;
      if (worldId !== state.activeWorldId) { node('notice').textContent = t('The active world changed. Close and reopen Project review.'); return; }
      opening = true; render();
      try {
        if (!await flush()) throw new Error(t('Save or resolve the open manuscript draft before leaving it.'));
        if (!current(token)) return;
        generation += 1;
        for (const source of Object.values(sources)) if (source.loading) { source.loading = false; source.error = 'Reading interrupted. Refresh reports to finish.'; }
        restore = {filter, query, page, itemKey};
        dialog().close();
        await openTarget(row, worldId);
        showReturn();
      } catch (error) {
        if (worldId === state.activeWorldId) {
          if (!dialog().open) dialog().showModal();
          node('notice').textContent = error.message;
        }
      } finally { opening = false; if (dialog().open) render(); }
    }
    function init() {
      if (initialized) return controller;
      initialized = true;
      const on = (target, type, callback) => { target.addEventListener(type, callback); listeners.push([target, type, callback]); };
      const win = doc.defaultView;
      if (win?.addEventListener) {
        const capture = (type, handler) => {
          win.addEventListener(type, handler, true);
          listeners.push([win, type, handler, true]);
        };
        capture('click', event => { if (event.target.closest?.('#app-back')) back(event); });
        capture('keydown', event => {
          if (event.altKey && event.key === 'ArrowLeft' && !event.shiftKey && !event.ctrlKey && !event.metaKey)
            back(event);
        });
        capture('mouseup', event => { if (event.button === 3) back(event); });
      }
      on(node('open'), 'click', open); on(node('close'), 'click', close); on(node('reload'), 'click', reload);
      on(dialog(), 'cancel', event => { event.preventDefault(); close(); });
      on(node('search'), 'input', event => { query = event.target.value.trim(); page = 0; render(); });
      on(node('all'), 'click', () => choose('all'));
      on(node('possibilities'), 'click', () => choose('possibilities'));
      on(node('sources'), 'click', event => { const id = event.target.closest('[data-review-source]')?.dataset.reviewSource; if (id) choose(id); });
      on(node('results'), 'click', event => {
        const recheckButton = event.target.closest('[data-review-recheck]');
        if (recheckButton?.dataset?.reviewRecheck) return recheck(recheckButton.dataset.reviewRecheck);
        const button = event.target.closest('[data-review-item]');
        if (button?.dataset?.reviewItem) return follow(button.dataset.reviewItem);
      });
      const returnBack = doc.getElementById('review-return-back');
      if (returnBack) on(returnBack, 'click', () => open());
      on(node('previous'), 'click', () => { page -= 1; render(); node('results').scrollTop = 0; });
      on(node('next'), 'click', () => { page += 1; render(); node('results').scrollTop = 0; });
      return controller;
    }
    function dispose() { generation += 1; for (const [target, type, callback, capture] of listeners.splice(0)) target.removeEventListener(type, callback, capture); initialized = false; }
    const controller = Object.freeze({init, dispose, open, reload});
    return controller;
  }
  return {create};
}));
