/* Direct, reviewed connections from a saved event to its world and writing. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasChronicleConnections = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  // A history year as the world's calendar writes it (web/world-calendar.js).
  const calendarYear = year => globalThis.AtlasWorldCalendar?.year?.(year) ?? year;
  // A sentence of a history record, its years in the world's calendar.
  const told = (row, field) => globalThis.AtlasWorldCalendar?.told?.(row, field) ?? String(row?.[field] ?? '');
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create(ctx) {
    const {document: doc, state, escapeHtml: esc} = ctx;
    const host = () => doc.getElementById('chronicle-connections');
    let selected = null, data = null, sequence = 0, error = '', busy = false, active = false;
    let placeId = '', actionError = '', opener = null;
    const listeners = [];
    const current = () => selected && selected.world === state.activeWorldId
      && selected.branch === state.historicalMapData?.branch_id;
    const listen = (node, type, fn) => { if (node?.addEventListener) {
      node.addEventListener(type, fn); listeners.push([node, type, fn]);
    }};
    function close({restoreFocus = false} = {}) {
      sequence++; selected = null; data = null; error = ''; busy = false;
      placeId = ''; actionError = '';
      if (host()) { host().hidden = true; host().innerHTML = ''; }
      if (restoreFocus && opener?.isConnected && opener.closest?.('#tab-chronicle')) opener.focus();
      opener = null;
    }
    function reconcile() { if (selected && !current()) close(); }
    function render() {
      const box = host(); if (!box) return;
      box.hidden = !selected;
      if (!selected) return;
      const event = data?.event;
      const title = told(event, 'title') || t('Places & writing');
      // Edit event sits by the title: reading comes first, editing is one
      // click from it wherever the account is scrolled.
      const edit = data && !error ? '<button type="button" class="btn btn-secondary btn-sm" data-connection-edit data-i18n="Edit event">Edit event</button>' : '';
      const heading = `<div class="chronicle-connection-head"><h2 id="chronicle-connection-heading" tabindex="-1">${esc(title)}</h2><div class="chronicle-connection-head-actions">${edit}<button type="button" class="btn btn-ghost btn-sm" data-connection-close aria-label="Close event connections" data-i18n="Close" data-i18n-attrs="aria-label">Close</button></div></div>`;
      if (error || !data) {
        box.innerHTML = heading + `<p role="status">${esc(error || t('Reading event connections…'))}</p>${error ? '<button type="button" class="btn btn-ghost btn-sm" data-connection-retry data-i18n="Retry">Retry</button>' : ''}`;
        return;
      }
      const named = data.places.filter(row => row.relation);
      const others = data.places.filter(row => !row.relation);
      const choices = (rows, label) => rows.length ? `<optgroup label="${esc(t(label))}">${rows.map(row => `<option value="${esc(row.id)}" ${row.id === placeId ? 'selected' : ''}>${esc(row.name)} · ${esc(row.relation || row.kind)}${row.presence === 'absent' ? ` · ${esc(t('absent in this year'))}` : ''}</option>`).join('')}</optgroup>` : '';
      box.innerHTML = heading + `<p class="chronicle-connection-meta">${esc(ctx.provenance(event).label)} · ${esc(data.branch.title)} · ${esc(globalThis.AtlasWorldCalendar?.eraTitle?.(data.era.title) ?? data.era.title)} · ${esc(data.year === null ? t('Undated') : event.day_of_year ? t('Year {year} · day {day}', {year: calendarYear(data.year), day: event.day_of_year}) : t('Year {year}', {year: calendarYear(data.year)}))}</p>
        ${event.description ? `<p class="chronicle-connection-description">${esc(told(event, 'description'))}</p>` : ''}
        ${causes()}
        <div class="chronicle-connection-actions"><button type="button" class="btn btn-ghost btn-sm" data-connection-map ${event.geometry?.coordinates?.length ? '' : 'disabled'} data-i18n="Show mapped event">Show mapped event</button></div>
        <div class="chronicle-connection-columns"><section aria-label="Places for this event" data-i18n-attrs="aria-label">
          <label for="chronicle-connection-place" data-i18n="Place for this scene"><svg class="icon" aria-hidden="true"><use href="#i-map"/></svg> Place for this scene</label>
          <select id="chronicle-connection-place"><option value="" data-i18n="Choose a place…">Choose a place…</option>${choices(named, 'Event connections')}${choices(others, 'Other world places')}</select>
          <p class="side-note" data-keep-note>${esc(named.length ? t('Event connections use recorded names, map targets or the exact mapped point.') : t('No named place is linked to this event. Choose a world place for your scene.'))}</p>
          <p class="side-note" data-keep-note>${esc(data.history.note || '')}</p>
          <div class="chronicle-connection-actions"><button type="button" class="btn btn-ghost btn-sm" data-connection-place data-i18n="Open place dossier">Open place dossier</button><button type="button" class="btn btn-primary btn-sm" data-connection-write data-i18n="Write a scene">Write a scene</button></div>
          <p id="chronicle-connection-status" role="status"></p>
        </section><section aria-label="Linked manuscript scenes" data-i18n-attrs="aria-label"><h3 data-i18n="Linked manuscript scenes"><svg class="icon" aria-hidden="true"><use href="#i-library"/></svg> Linked manuscript scenes</h3>
          ${data.scenes.length ? `<ul class="chronicle-linked-scenes">${data.scenes.map((scene, index) => `<li><button type="button" class="btn btn-ghost" data-connection-scene="${index}"><strong>${esc(scene.title)}</strong><span>${esc(scene.book_title)} / ${esc(scene.chapter_title)}${scene.year === null ? '' : ` · ${esc(t('year {year}', {year: calendarYear(scene.year)}))}`}</span></button></li>`).join('')}</ul>` : '<p data-i18n="No manuscript scene is linked yet.">No manuscript scene is linked yet.</p>'}
        </section></div>`;
      syncPlace();
    }
    /* What led to the event and what it led to (a run's causes cite the
       events they name, world/chronicle_connections.py causal_links): each
       a way to the other event, as a reader follows a footnote. */
    function causes() {
      const lists = [['because', 'Because of'], ['followed', 'What it led to']]
        .filter(([key]) => (data[key] || []).length);
      if (!lists.length) return '';
      const row = item => `<li><button type="button" class="btn btn-ghost" data-connection-follow="${esc(item.id)}"><span class="chronicle-cause-year">${esc(item.year === null || item.year === undefined ? t('Undated') : t('Year {year}', {year: calendarYear(item.year)}))}</span><strong>${esc(told(item, 'title'))}</strong></button></li>`;
      return `<div class="chronicle-connection-causes">${lists.map(([key, label]) => `<section aria-labelledby="chronicle-causes-${key}"><h3 id="chronicle-causes-${key}">${esc(t(label))}</h3><ul class="chronicle-cause-list">${data[key].map(row).join('')}</ul></section>`).join('')}</div>`;
    }
    function place() {
      return data?.places.find(row => row.id === host()?.querySelector('#chronicle-connection-place')?.value);
    }
    function syncPlace() {
      const row = place(), box = host();
      if (!box) return;
      const inspect = box.querySelector('[data-connection-place]'), write = box.querySelector('[data-connection-write]');
      if (inspect) inspect.disabled = !row || busy;
      if (write) write.disabled = !row?.can_start || busy;
      const status = box.querySelector('#chronicle-connection-status');
      if (status) status.textContent = actionError || (row?.presence === 'absent'
        ? t('This settlement is absent in the event’s year. Choose another place, or edit the event’s date.')
        : row?.can_start ? t('Review the destination and date before creating a scene. No prose is generated.')
          : t('Choose an available place to start a scene.'));
    }
    async function open(id, {reveal = true} = {}) {
      const world = state.activeWorldId, branch = state.historicalMapData?.branch_id;
      if (!world || !branch) return false;
      if (selected?.id !== id || !current()) placeId = '';
      if (reveal) opener = doc.activeElement;
      const mine = ++sequence;
      selected = {world, branch, id}; data = null; error = ''; actionError = ''; render();
      const revealHeading = () => {
        if (reveal) { host()?.scrollIntoView?.({block: 'nearest'}); host()?.querySelector?.('h2')?.focus?.({preventScroll: true}); }
      };
      try {
        const response = await ctx.fetch(`/api/worlds/${encodeURIComponent(world)}/chronicle-connections?event=${encodeURIComponent(id)}&branch=${encodeURIComponent(branch)}`);
        const result = await response.json();
        if (mine !== sequence || !current()) return false;
        if (!response.ok) throw new Error(result.error || t('Event connections could not be read.'));
        data = result;
        if (!data.places.some(row => row.id === placeId)) placeId = data.places.find(row => row.relation)?.id || '';
        render(); revealHeading(); return true;
      } catch (reason) {
        if (mine === sequence && current()) { error = reason.message; render(); revealHeading(); }
        return false;
      }
    }
    function refresh() { reconcile(); if (selected) return open(selected.id, {reveal: false}); }
    async function act(event) {
      const target = event.target;
      if (target.closest('[data-connection-close]')) { close({restoreFocus: true}); return; }
      if (target.closest('[data-connection-retry]')) { if (selected) await open(selected.id); return; }
      if (!current() || !data || busy) return;
      const captured = selected, report = data;
      try {
        busy = true; actionError = ''; syncPlace();
        const follow = target.closest('[data-connection-follow]');
        if (follow) { busy = false; await ctx.onFollow?.(follow.dataset.connectionFollow); return; }
        if (target.closest('[data-connection-edit]')) await ctx.onEdit(report.event.id);
        else if (target.closest('[data-connection-map]')) ctx.onMap(report.event);
        else if (target.closest('[data-connection-place]')) { const row = place(); if (row) await ctx.onPlace(row); }
        else if (target.closest('[data-connection-write]')) {
          const row = place();
          if (row?.can_start) await ctx.onWrite(row, {id: report.event.id, title: report.event.title, dated: report.event.dated,
            year: report.year, day: report.event.day_of_year, history_branch: report.branch.id});
        } else {
          const button = target.closest('[data-connection-scene]');
          const scene = button && report.scenes[Number(button.dataset.connectionScene)];
          if (scene) await ctx.onScene(scene);
        }
      } catch (reason) {
        if (selected === captured && current()) {
          actionError = reason.message;
        }
      } finally { busy = false; if (selected === captured && current()) syncPlace(); }
    }
    function init() {
      if (active) return; active = true;
      listen(host(), 'click', act);
      listen(host(), 'change', () => { placeId = place()?.id || ''; actionError = ''; syncPlace(); });
      listen(host(), 'keydown', event => {
        if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close({restoreFocus: true}); }
      });
    }
    function dispose() { close(); active = false; listeners.splice(0).forEach(([node, type, fn]) => node.removeEventListener(type, fn)); }
    return {init, open, close, refresh, reconcile, dispose};
  }
  return {create};
}));
