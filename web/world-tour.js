/* The world tour (world/world_tour.py): saved views played in order with
   captions. A dialog edits the stops -- a saved view, a caption, notes, how
   long to stay, and whether it is for the game master alone -- and plays
   them over the live map, full screen, stepping on the arrow keys, the space
   bar or a game controller. It downloads as one offline HTML page, whole or
   as the players' copy. Opened from Saved views; built here on first use. */
(function attachAtlasWorldTour(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldTour = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function worldTourModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english) ?? english;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const MAX_STOPS = 60;

  let host = null;
  let session = null;   // {document, fetch, worldId, views, restore, tour, dirty}
  let player = null;    // {index, timer, card, keys, frame}

  const url = path => `/api/worlds/${encodeURIComponent(session.worldId)}/${path}`;

  function status(text) {
    const line = host?.querySelector('#world-tour-status');
    if (line) line.textContent = text || '';
  }

  async function read(response) {
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error((body.i18n?.error && say(body.i18n.error, body.error)) || body.error
        || t('The world tour could not be read'));
    }
    return body;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'world-tour';
    host.className = 'world-tour';
    host.setAttribute('aria-labelledby', 'world-tour-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Saved views">${escape(t('Saved views'))}</span>
        <h2 id="world-tour-title" data-i18n="World tour">${escape(t('World tour'))}</h2></div>
        <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close World tour'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="world-tour-body">
        <p class="world-tour-intro" data-i18n="Walk an audience round your world: each stop is a saved view with a caption. Notes and stops marked for the game master stay out of the players' copy.">${escape(t("Walk an audience round your world: each stop is a saved view with a caption. Notes and stops marked for the game master stay out of the players' copy."))}</p>
        <label class="world-tour-name"><span data-i18n="Tour title">${escape(t('Tour title'))}</span>
          <input id="world-tour-name" maxlength="120" autocomplete="off"></label>
        <ol id="world-tour-stops" class="world-tour-stops"></ol>
        <button type="button" class="btn btn-ghost btn-sm" data-tour-action="add" data-i18n="Add a stop">${escape(t('Add a stop'))}</button>
      </div>
      <div class="world-tour-foot">
        <button type="button" class="btn btn-primary btn-sm" data-tour-action="save" data-i18n="Save tour">${escape(t('Save tour'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-tour-action="play" data-i18n="Play">${escape(t('Play'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-tour-action="page" data-i18n="Download page">${escape(t('Download page'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-tour-action="players-page" data-i18n="Download players' page">${escape(t("Download players' page"))}</button>
        <span id="world-tour-status" class="world-tour-status" role="status"></span>
      </div>`;
    doc.body.appendChild(host);
    host.addEventListener('click', event => {
      if (event.target.closest('[data-panel-close]')) { host.close(); return; }
      const button = event.target.closest('[data-tour-action]');
      if (button) act(button.dataset.tourAction, button);
    });
    host.addEventListener('input', edit);
    host.addEventListener('change', edit);
    return host;
  }

  function viewName(id) {
    return session.views.find(view => view.id === id)?.name || '';
  }

  function render() {
    host.querySelector('#world-tour-name').value = session.tour.title || '';
    const options = view => session.views.map(row =>
      `<option value="${escape(row.id)}"${row.id === view ? ' selected' : ''}>${escape(row.name)}</option>`).join('');
    host.querySelector('#world-tour-stops').innerHTML = session.tour.stops.map((stop, index) => `
      <li class="world-tour-stop" data-stop="${index}">
        <div class="world-tour-row">
          <label><span data-i18n="View">${escape(t('View'))}</span>
            <select data-stop-field="view_id">${stop.missing || !viewName(stop.view_id)
              ? `<option value="${escape(stop.view_id)}" selected>${escape(t('A deleted view'))}</option>` : ''}${options(stop.view_id)}</select></label>
          <label><span data-i18n="Caption">${escape(t('Caption'))}</span>
            <input data-stop-field="caption" maxlength="160" value="${escape(stop.caption)}" placeholder="${escape(viewName(stop.view_id))}"></label>
          <label class="world-tour-seconds"><span data-i18n="Seconds">${escape(t('Seconds'))}</span>
            <input data-stop-field="seconds" type="number" min="2" max="120" value="${Number(stop.seconds) || 8}"></label>
          <label class="world-tour-gm"><input type="checkbox" data-stop-field="gm_only"${stop.gm_only ? ' checked' : ''}>
            <span data-i18n="Game master only">${escape(t('Game master only'))}</span></label>
        </div>
        <label class="world-tour-notes"><span data-i18n="Notes for the game master">${escape(t('Notes for the game master'))}</span>
          <textarea data-stop-field="notes" rows="2" maxlength="2000">${escape(stop.notes)}</textarea></label>
        <div class="world-tour-row-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-tour-action="up" ${index ? '' : 'disabled'}
                  aria-label="${escape(t('Move stop {number} earlier', {number: index + 1}))}">&uarr;</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tour-action="down" ${index < session.tour.stops.length - 1 ? '' : 'disabled'}
                  aria-label="${escape(t('Move stop {number} later', {number: index + 1}))}">&darr;</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tour-action="remove" data-i18n="Remove">${escape(t('Remove'))}</button>
        </div>
      </li>`).join('') || `<li class="world-tour-empty">${escape(t('No stops yet. Save a few views, then add them here.'))}</li>`;
    const playable = session.tour.stops.some(stop => viewName(stop.view_id));
    for (const action of ['play', 'page', 'players-page']) {
      host.querySelector(`[data-tour-action="${action}"]`).disabled = !playable || session.dirty;
    }
    host.querySelector('[data-tour-action="add"]').disabled = !session.views.length
      || session.tour.stops.length >= MAX_STOPS;
  }

  function changed() {
    session.dirty = true;
    render();
    status(t('Unsaved changes'));
  }

  function edit(event) {
    const field = event.target.dataset?.stopField;
    if (event.target.id === 'world-tour-name') {
      session.tour.title = event.target.value;
      session.dirty = true;
      status(t('Unsaved changes'));
      return;
    }
    if (!field) return;
    const index = Number(event.target.closest('[data-stop]')?.dataset.stop);
    const stop = session.tour.stops[index];
    if (!stop) return;
    if (field === 'gm_only') stop.gm_only = event.target.checked;
    else if (field === 'seconds') stop.seconds = Math.max(2, Math.min(120, Math.round(Number(event.target.value) || 8)));
    else stop[field] = event.target.value;
    session.dirty = true;
    if (event.type === 'change') { if (field === 'view_id') stop.missing = false; render(); }
    status(t('Unsaved changes'));
  }

  async function act(action, button) {
    const index = Number(button.closest('[data-stop]')?.dataset.stop);
    const stops = session.tour.stops;
    if (action === 'add') {
      const used = new Set(stops.map(stop => stop.view_id));
      const view = session.views.find(row => !used.has(row.id)) || session.views[0];
      if (view) stops.push({view_id: view.id, caption: '', notes: '', seconds: 8, gm_only: false});
      changed();
    } else if (action === 'remove') {
      stops.splice(index, 1);
      changed();
    } else if (action === 'up' || action === 'down') {
      const to = action === 'up' ? index - 1 : index + 1;
      if (to < 0 || to >= stops.length) return;
      [stops[index], stops[to]] = [stops[to], stops[index]];
      changed();
    } else if (action === 'save') {
      await save();
    } else if (action === 'play') {
      play();
    } else if (action === 'page' || action === 'players-page') {
      await download(action === 'players-page');
    }
  }

  async function save() {
    status(t('Saving the tour…'));
    try {
      const tour = await read(await session.fetch(url('world-tour'), {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({revision: session.tour.revision, title: session.tour.title,
          stops: session.tour.stops.map(({view_id, caption, notes, seconds, gm_only}) =>
            ({view_id, caption, notes, seconds, gm_only}))}),
      }));
      session.tour = tour;
      session.dirty = false;
      render();
      status(t('Tour saved with this world.'));
    } catch (error) { status(error.message); }
  }

  async function download(players) {
    status(t('Preparing the download…'));
    try {
      const response = await session.fetch(url(`world-tour/page${players ? '?players=1' : ''}`));
      if (!response.ok) await read(response);
      const Helpers = globalThis.AtlasHelpers;
      const stem = Helpers.safeFilename(session.tour.title || 'World tour');
      Helpers.saveBlob(await response.blob(), `${stem}${players ? '-players' : ''}.html`, {document: host.ownerDocument});
      status(t('Downloaded.'));
    } catch (error) { status(error.message); }
  }

  // --- playing over the live map -----------------------------------------

  function stopPlaying() {
    if (!player) return;
    clearTimeout(player.timer);
    cancelAnimationFrame(player.frame);
    session.document.removeEventListener('keydown', player.keys, true);
    player.card.remove();
    if (session.document.fullscreenElement) session.document.exitFullscreen?.().catch(() => {});
    player = null;
    host.showModal?.();
  }

  async function showStop(step) {
    const stops = session.tour.stops.filter(stop => viewName(stop.view_id));
    if (!player || !stops.length) return;
    player.index = (player.index + step + stops.length) % stops.length;
    const stop = stops[player.index];
    const view = session.views.find(row => row.id === stop.view_id);
    player.card.querySelector('h2').textContent = stop.caption || view.name;
    player.card.querySelector('p').textContent = stop.notes || '';
    player.card.querySelector('span').textContent = `${player.index + 1} / ${stops.length}`;
    clearTimeout(player.timer);
    const ticket = player;
    try {
      await session.restore(view, () => player === ticket);
    } catch (error) { player.card.querySelector('p').textContent = error.message; }
    if (player === ticket && player.playing) {
      player.timer = setTimeout(() => showStop(1), stop.seconds * 1000);
    }
  }

  function play() {
    const doc = session.document;
    const stage = doc.getElementById('map-viewport') || doc.body;
    host.close();
    const card = doc.createElement('section');
    card.className = 'world-tour-card';
    card.setAttribute('aria-live', 'polite');
    card.innerHTML = `<h2></h2><p></p><div class="world-tour-card-bar">
        <button type="button" data-tour-step="-1" aria-label="${escape(t('Previous stop'))}">&larr;</button>
        <button type="button" data-tour-step="pause" aria-pressed="false" aria-label="${escape(t('Pause the tour'))}">&#10074;&#10074;</button>
        <button type="button" data-tour-step="1" aria-label="${escape(t('Next stop'))}">&rarr;</button>
        <span></span>
        <button type="button" data-tour-step="end" data-i18n="End tour">${escape(t('End tour'))}</button></div>`;
    stage.appendChild(card);
    const keys = event => {
      if (event.key === 'Escape') { event.preventDefault(); stopPlaying(); return; }
      // Space on the card's own Pause or End tour presses it, and a field
      // keeps its arrows and spaces; the keys only steer the tour elsewhere.
      const target = event.target;
      if (target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
      if (event.key === ' ' && target?.closest?.('button, a[href], summary')) return;
      if (event.key === 'ArrowRight' || event.key === ' ' || event.key === 'PageDown') { event.preventDefault(); showStop(1); }
      else if (event.key === 'ArrowLeft' || event.key === 'PageUp') { event.preventDefault(); showStop(-1); }
    };
    player = {index: -1, timer: null, card, keys, playing: true, frame: 0, held: {}};
    card.addEventListener('click', event => {
      const step = event.target.closest('[data-tour-step]')?.dataset.tourStep;
      if (!step) return;
      if (step === 'end') stopPlaying();
      else if (step === 'pause') {
        player.playing = !player.playing;
        event.target.innerHTML = player.playing ? '&#10074;&#10074;' : '&#9658;';
        // A toggle, pressed while the tour is paused.
        event.target.setAttribute('aria-pressed', String(!player.playing));
        if (player.playing) showStop(0); else clearTimeout(player.timer);
      } else showStop(Number(step));
    });
    doc.addEventListener('keydown', keys, true);
    // A game controller: A or the right shoulder forward, B or the left back.
    const poll = () => {
      if (!player) return;
      for (const pad of globalThis.navigator?.getGamepads?.() || []) {
        if (!pad) continue;
        for (const [button, step] of [[0, 1], [5, 1], [1, -1], [4, -1]]) {
          const pressed = Boolean(pad.buttons[button]?.pressed);
          const key = `${pad.index}:${button}`;
          if (pressed && !player.held[key]) showStop(step);
          player.held[key] = pressed;
        }
      }
      player.frame = requestAnimationFrame(poll);
    };
    player.frame = requestAnimationFrame(poll);
    stage.requestFullscreen?.().catch(() => {});
    showStop(1);
  }

  /* Opens the dialog: {document, fetch, worldId, views, restore}. */
  async function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    session = {document: doc, fetch: options.fetch || globalThis.fetch?.bind(globalThis),
      worldId: options.worldId, views: options.views || [], restore: options.restore,
      tour: {revision: 0, title: '', stops: []}, dirty: false};
    render();
    if (!host.open) host.showModal?.();
    status(t('Reading the tour…'));
    try {
      session.tour = await read(await session.fetch(url('world-tour')));
      render();
      status(session.views.length ? '' : t('Save a view of the map first: a tour is made of saved views.'));
    } catch (error) { status(error.message); }
    return host;
  }

  return { open, MAX_STOPS };
}));
