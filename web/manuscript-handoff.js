/* The reviewed handoff from an inspected place to the manuscript desk. */
(function(root, factory) {
  const text = typeof module === 'object' && module.exports
    ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptHandoff = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function(Text) {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const DETAIL_FIELDS = ['title','pov','day','hour','year','history-branch','travel-mode','travel-profile','travel-party-size','travel-season'];
  function create(ctx) {
    const doc = ctx.document, manuscript = ctx.manuscript;
    const node = id => doc.getElementById(id);
    const value = id => node(`scene-start-${id}`)?.value || '';
    const escape = ctx.escapeHtml;
    let pending = null, review = null, version = 0, busy = false, created = null;
    function status(text) { node('scene-start-status').textContent = text || ''; }
    function options(id, rows, empty) {
      node(`scene-start-${id}`).innerHTML = `<option value="">${escape(empty)}</option>`
        + rows.map(row => `<option value="${escape(row.id || row.file)}">${escape(row.title || row.id || row.file)}</option>`).join('');
    }
    function book() { return review?.books.find(row => row.id === value('book')); }
    function chapter() { return book()?.chapters.find(row => row.file === value('chapter')); }
    function changedBook() {
      node('scene-start-book-new-label').hidden = Boolean(value('book'));
      options('chapter', book()?.chapters || [], t('New chapter…'));
      changedChapter();
    }
    function changedChapter() {
      node('scene-start-chapter-new-label').hidden = Boolean(value('chapter'));
      options('scene', (chapter()?.scenes || []).map((row, index) => ({id:row.id,title:row.title || t('Scene {number}', { number: index + 1 })})), t('New scene'));
      changedScene();
    }
    function changedScene() {
      const scene = chapter()?.scenes.find(row => row.id === value('scene'));
      const journey = pending?.journey;
      const event = pending?.event;
      const defaults = {'travel-mode':journey?.mode || '', 'travel-profile':journey?.profile || 'balanced',
                        'travel-party-size':journey?.party_size ?? 4, 'travel-season':journey?.season || '',
                        'year':event?.year ?? journey?.year ?? '', 'history-branch':event?.history_branch || journey?.history_branch || 'canon',
                        title:event?.title || '', day:event?.day ?? ''};
      for (const field of DETAIL_FIELDS) {
        const selected = (event && ['year','history-branch','day'].includes(field))
          || (journey && (field.startsWith('travel-') || field === 'year' || field === 'history-branch'))
          ? defaults[field] : scene?.[field.replaceAll('-', '_')] ?? defaults[field] ?? '';
        if (field === 'history-branch' && selected && ![...node('scene-start-history-branch').options].some(row => row.value === selected))
          node('scene-start-history-branch').innerHTML += `<option value="${escape(selected)}">${escape(t('Unavailable history ({branch})', { branch: selected }))}</option>`;
        node(`scene-start-${field}`).value = selected;
      }
    }
    async function readReview(keepSelection = false) {
      const mine = ++version;
      status(t('Reading this place and your manuscript destinations…'));
      node('scene-start-confirm').disabled = true;
      try {
        const response = await ctx.fetch(`/api/worlds/${encodeURIComponent(pending.worldId)}/manuscript/scene-start?place=${encodeURIComponent(pending.place.gazetteerId)}&year=${encodeURIComponent(value('year'))}&history_branch=${encodeURIComponent(value('history-branch') || 'canon')}`);
        const result = await response.json();
        if (mine !== version || !pending) return;
        if (!response.ok) throw new Error(result.error || t('The destination could not be read.'));
        review = result;
        Text?.applySceneCalendar?.(node('scene-start-day'), node('scene-start-hour'), result.calendar);
        const branch = value('history-branch') || 'canon';
        const histories = [...(result.history_branches || [{id:'canon',title:t('Canon')}])];
        if (!histories.some(row => row.id === branch)) histories.push({id:branch,title:t('Unavailable history')});
        node('scene-start-history-branch').innerHTML = histories.map(row => `<option value="${escape(row.id)}">${escape(row.id === 'canon' ? t(row.title) : row.title)}</option>`).join('');
        node('scene-start-history-branch').value = branch;
        node('scene-start-place').textContent = `${result.place.name} · ${result.place.id}`;
        if (keepSelection) {
          node('scene-start-confirm').disabled = false;
          status(t('Place and history reviewed. Your destination and scene details are kept.'));
          return;
        }
        options('book', result.books, t('New book…'));
        node('scene-start-book').value = manuscript.view.worldId === pending.worldId ? manuscript.view.bookId || '' : result.books[0]?.id || '';
        changedBook();
        if (book()?.chapters.some(row => row.file === manuscript.view.chapter?.chapter)) node('scene-start-chapter').value = manuscript.view.chapter.chapter;
        else node('scene-start-chapter').value = book()?.chapters[0]?.file || '';
        changedChapter(); changedScene();
        node('scene-start-confirm').disabled = false;
        status(t('Choose where this manuscript scene belongs. Its world place is kept; no prose is generated.'));
      } catch(error) { if (mine === version) status(error.message); }
    }
    async function open(place, journey = null, event = null) {
      if (busy || !ctx.state.activeWorldId) return false;
      pending = {place, journey, event, worldId:ctx.state.activeWorldId, source:{...ctx.captureSource(),
        ...(event ? {chronicleEventId:event.id, chronicleBranch:event.history_branch} : {})}};
      created = null; review = null;
      node('scene-start-confirm').textContent = t('Start scene');
      node('scene-start-place').textContent = `${place.name || t('Selected place')} · ${place.gazetteerId}`;
      for (const field of ['book-new','chapter-new','title','pov','day','hour','year']) node(`scene-start-${field}`).value = '';
      const branch = event?.history_branch || journey?.history_branch || 'canon';
      node('scene-start-year').value = event?.year ?? journey?.year ?? '';
      const eventNote = node('scene-start-event');
      const said = event ? t('Linked Chronicle event: {title}', { title: globalThis.AtlasWorldCalendar?.told?.(event, 'title') || event.title }) : journey?.note || '';
      if (eventNote) { eventNote.hidden = !said; eventNote.textContent = said; }
      node('scene-start-history-branch').innerHTML = `<option value="${escape(branch)}">${escape(branch)}</option>`;
      node('scene-start-modal').classList.remove('hidden');
      await readReview();
      return true;
    }
    function close() {
      if (busy) return;
      version++; pending = null; review = null;
      node('scene-start-modal').classList.add('hidden');
    }
    async function confirm() {
      if (busy || !pending || !review) return;
      if (pending.worldId !== ctx.state.activeWorldId) { status(t('The open world changed. Close this review and choose the place in its own world.')); return; }
      busy = true;
      const mine = version;
      for (const control of node('scene-start-modal').querySelectorAll('input,select')) control.disabled = true;
      for (const id of ['confirm','cancel','close','retry']) node(`scene-start-${id}`).disabled = true;
      try {
        const details = Object.fromEntries(DETAIL_FIELDS.map(field => [field.replaceAll('-', '_'), value(field)]));
        if (pending.event) {
          details.chronicle_event_id = pending.event.id;
          details.chronicle_event_branch = pending.event.history_branch;
        }
        // A planet journey leaves a settlement; a region journey names its region place.
        // A drawn line is kept even with no mode chosen, to be measured once there is one.
        const line = pending.journey?.drawn;
        if (pending.journey?.from && (details.travel_mode || line)) details.journey_from_id = /^regionplaces:/.test(String(pending.journey.from))
          ? String(pending.journey.from) : `cities:${String(pending.journey.from).replace(/^cities:/,'')}`;
        if (line) details.journey_drawn = {points:line, from:details.journey_from_id, to:review.place.id};
        status(t('Saving both manuscript panes before the handoff…'));
        if (!created) created = await manuscript.startLinkedScene({place_id:review.place.id,
          place_fingerprint:review.place_fingerprint,
          book:value('book') || value('book-new'), chapter:value('chapter') || value('chapter-new'),
          new_book:!value('book'), new_chapter:!value('chapter'), scene:value('scene'), details},
          {worldId:pending.worldId, source:pending.source, isCurrent:() => mine === version && !node('scene-start-modal').classList.contains('hidden')});
        else {
          const opened = await manuscript.openChapter(created.book, created.chapter);
          created.opened = Boolean(opened);
          if (opened) { manuscript.view.returnSource = pending.source; manuscript.selectScene(created.scene, {reveal:true}); }
        }
        if (!created) { status(t('The handoff was not applied. Resolve any save conflict, or review the place again, then retry. Your writing is kept.')); return; }
        if (!created.opened) {
          node('scene-start-confirm').textContent = t('Open created scene');
          status(t('The linked scene was created, but could not be opened. Retry opens that same scene without creating another.')); return;
        }
        ctx.openManuscript();
        node('scene-start-modal').classList.add('hidden');
        pending = null; review = null;
      } catch(error) { status(error.message || t('The scene could not be started; your writing was kept.')); }
      finally {
        busy = false;
        for (const control of node('scene-start-modal').querySelectorAll('input,select')) control.disabled = false;
        for (const id of ['confirm','cancel','close','retry']) node(`scene-start-${id}`).disabled = false;
      }
    }
    async function returnToSource() {
      const source = manuscript.view.returnSource;
      if (!source || !await manuscript.flush()) return false;
      return ctx.returnToSource(source);
    }
    function init() {
      node('scene-start-travel-mode').innerHTML = '<option value="" data-i18n="Not chosen">Not chosen</option>' + Text.SCENE_TRAVEL_OPTIONS;
      node('scene-start-book').addEventListener('change', () => {changedBook(); readReview(true);});
      node('scene-start-chapter').addEventListener('change', () => {changedChapter(); readReview(true);});
      node('scene-start-scene').addEventListener('change', () => {changedScene(); readReview(true);});
      node('scene-start-confirm').addEventListener('click', confirm);
      for (const id of ['cancel','close']) node(`scene-start-${id}`).addEventListener('click', close);
      node('scene-start-retry').addEventListener('click', () => readReview(true));
      node('scene-start-year').addEventListener('change', () => readReview(true));
      node('scene-start-history-branch').addEventListener('change', () => readReview(true));
      const returnButton = node('manuscript-source-return')
        || node('tab-manuscript')?.querySelector('template')?.content.getElementById('manuscript-source-return');
      returnButton?.addEventListener('click', returnToSource);
      node('scene-start-modal').addEventListener('keydown', event => {
        if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); }
      });
    }
    return {init, open, close, confirm, returnToSource};
  }
  return {create};
}));
