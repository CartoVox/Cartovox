/* Story canvases (world/story_canvas.py): an infinite board for a mystery
   or a plot, beside the campaign board's lanes and the manuscript's
   corkboard.

   A world keeps any number of boards. On one: sticky notes in Markdown,
   cards for the world's characters, places, realms and lore (read again
   from the gazetteer by id each time, so a rename follows and a thing the
   world lost shows as missing), faction nodes, live crops of the world's
   own map pictures (drawn from the saved file, so a rebuild refreshes
   them), the author's pictures and frames that group cards, all tied by
   red-string arrows with labels, straight or curved.

   Pan with the wheel, a two-finger drag, Space and drag or one finger on a
   touch screen; zoom with Ctrl or Cmd and the wheel or a pinch. Drag on the
   empty board to select, Shift to add; drag a card's knob to another card
   to tie a string. Delete removes, Ctrl+Z undoes, Ctrl+Shift+Z redoes.

   Every card and string can be hidden from the players. The player view
   leaves them out and changes nothing; in a campaign's player mode it is
   the only view, and the hidden ones are never sent to the window.

   The board is saved whole, naming the revision it was read at. When
   another window saved first, the answer is 409 with the board as it
   stands: this change is put back on top of it card by card and saved
   again, or, when both changed the same card, kept here unsaved with a
   way to load the saved board. Opened from Play, from Write and from the
   command palette (web/app-help.js loads this file on first use). */
(function attachAtlasStoryCanvas(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasStoryCanvas = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function storyCanvasModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english) ?? english ?? '';

  // The paint behind each colour name: content, as the exports paint it
  // (world/story_canvas_render.py FILLS).
  const COLOURS = Object.freeze({
    yellow: '#f6e48a', rose: '#f3c0b8', sage: '#cfe0bf', sky: '#c2dbef',
    lilac: '#dccdee', paper: '#f4ecdc', slate: '#46505e',
  });
  const COLOUR_NAMES = Object.freeze([['yellow', 'Yellow'], ['rose', 'Rose'], ['sage', 'Sage'], ['sky', 'Sky'],
    ['lilac', 'Lilac'], ['paper', 'Paper'], ['slate', 'Slate']]);
  const STRING = '#b8322a';
  const CARD_PAPER = '#fbf8f1', INK = '#2a2622', INK_LIGHT = '#f5f1ea';
  // What the world-card search looks through (world/gazetteer.py KINDS).
  const FILTERS = Object.freeze([['', 'Anything in the world'], ['kind:characters', 'Characters'],
    ['group:places', 'Places'], ['group:peoples', 'Realms, peoples and faiths'], ['group:lands', 'Lands'],
    ['group:waters', 'Waters'], ['group:world', 'The world and its sky']]);
  const FACTION_FILTERS = Object.freeze([['kind:realms', 'Realms'], ['kind:cultures', 'Cultures'],
    ['kind:religions', 'Faiths'], ['kind:divisions', 'Divisions']]);
  const EXPORTS = Object.freeze([['png', 'Picture (.png)'], ['svg', 'Vector (.svg)'], ['pdf', 'PDF (.pdf)'],
    ['json', 'Board data (.json)'], ['canvas', 'Obsidian canvas (.canvas)']]);
  const SIZES = Object.freeze({note: [220, 160], entity: [240, 150], faction: [220, 110], map: [320, 200],
    image: [260, 200], frame: [640, 420]});
  const GRID = 20;
  const MIN_ZOOM = 0.08, MAX_ZOOM = 4;
  const MAX_HISTORY = 120;
  const MAX_CARDS = 600;

  const clone = value => JSON.parse(JSON.stringify(value));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => (
    {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char]));
  const fresh = prefix => `${prefix}_${Array.from({length: 12}, () => Math.floor(Math.random() * 16).toString(16)).join('')}`;
  const encodePath = path => String(path).split('/').map(encodeURIComponent).join('/');
  const round = value => Math.round(Number(value) || 0);

  /* A note's Markdown as a little page: headings, bullets, bold, italics,
     code and [[links]] said by their label. Author words are escaped first. */
  function markdown(text) {
    const inline = line => esc(line)
      .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, '<span class="sc-wiki">$2</span>')
      .replace(/\[\[([^\]]+)\]\]/g, '<span class="sc-wiki">$1</span>')
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>')
      .replace(/`([^`]+)`/g, '<code>$1</code>');
    const out = [];
    let list = false;
    for (const raw of String(text || '').split('\n')) {
      const line = raw.trim();
      const bullet = line.match(/^[-*+]\s+(.*)$/);
      if (bullet) {
        if (!list) out.push('<ul>');
        list = true;
        out.push(`<li>${inline(bullet[1])}</li>`);
        continue;
      }
      if (list) out.push('</ul>');
      list = false;
      const heading = line.match(/^(#{1,3})\s+(.*)$/);
      if (heading) out.push(`<p class="sc-md-h${heading[1].length}">${inline(heading[2])}</p>`);
      else if (line) out.push(`<p>${inline(line)}</p>`);
    }
    if (list) out.push('</ul>');
    return out.join('');
  }

  /* Where the line from a card's middle towards (tx, ty) leaves the card. */
  function edgePoint(card, tx, ty) {
    const cx = card.x + card.w / 2, cy = card.y + card.h / 2;
    const dx = tx - cx, dy = ty - cy;
    if (!dx && !dy) return [cx, cy];
    const scale = Math.min(dx ? (card.w / 2) / Math.abs(dx) : Infinity, dy ? (card.h / 2) / Math.abs(dy) : Infinity);
    return [cx + dx * scale, cy + dy * scale];
  }

  /* A string's two ends and its bend, as world/story_canvas_render.py draws it. */
  function stringPath(link, from, to) {
    const p0 = edgePoint(from, to.x + to.w / 2, to.y + to.h / 2);
    const p1 = edgePoint(to, from.x + from.w / 2, from.y + from.h / 2);
    if (link.style === 'straight') {
      return {d: `M${p0[0]} ${p0[1]} L${p1[0]} ${p1[1]}`, start: p0, mid: [(p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2]};
    }
    const dx = p1[0] - p0[0], dy = p1[1] - p0[1];
    const length = Math.hypot(dx, dy) || 1;
    const bend = Math.min(160, length * 0.18);
    const c = [(p0[0] + p1[0]) / 2 - dy / length * bend, (p0[1] + p1[1]) / 2 + dx / length * bend];
    return {d: `M${p0[0]} ${p0[1]} Q${c[0]} ${c[1]} ${p1[0]} ${p1[1]}`, start: p0,
      mid: [0.25 * p0[0] + 0.5 * c[0] + 0.25 * p1[0], 0.25 * p0[1] + 0.5 * c[1] + 0.25 * p1[1]]};
  }

  /* What the players see: no hidden card, no hidden string, and no string
     to or from a card they are not shown (world/story_canvas.py player_view). */
  function playerView(board) {
    const cards = (board?.cards || []).filter(card => !card.hidden);
    const shown = new Set(cards.map(card => card.id));
    const links = (board?.links || []).filter(link => !link.hidden && shown.has(link.from) && shown.has(link.to));
    return {...board, cards, links};
  }

  /* A board as records keyed by id, with each card's place in the stack, so
     two windows' changes merge card by card rather than as two lists. */
  function keyed(board) {
    return {title: board.title,
      cards: Object.fromEntries((board.cards || []).map((card, at) => [card.id, {...card, at}])),
      links: Object.fromEntries((board.links || []).map((link, at) => [link.id, {...link, at}]))};
  }

  function unkeyed(map) {
    const rows = value => Object.values(value || {}).sort((a, b) => a.at - b.at || String(a.id).localeCompare(String(b.id)))
      .map(({at: _at, ...row}) => row);
    const cards = rows(map.cards);
    const ids = new Set(cards.map(card => card.id));
    return {title: map.title, cards, links: rows(map.links).filter(link => ids.has(link.from) && ids.has(link.to))};
  }

  /* This window's change (base -> mine) on top of what was saved since
     (theirs), or null when both changed the same thing differently. */
  function rebase(base, mine, theirs, merge = globalThis.AtlasHelpers?.mergeEdits) {
    if (typeof merge !== 'function') return null;
    const conflicts = [];
    const merged = merge(keyed(base), keyed(mine), keyed(theirs), conflicts);
    return conflicts.length ? null : unkeyed(merged);
  }

  /* The share of a picture a crop keeps, as CSS that fills a box with it. */
  function cropStyle(crop) {
    const [x0, y0, x1, y1] = Array.isArray(crop) && crop.length === 4 ? crop : [0, 0, 1, 1];
    const cw = Math.max(0.002, x1 - x0), ch = Math.max(0.002, y1 - y0);
    const px = cw < 1 ? (x0 / (1 - cw)) * 100 : 0, py = ch < 1 ? (y0 / (1 - ch)) * 100 : 0;
    return `background-size:${(100 / cw).toFixed(3)}% ${(100 / ch).toFixed(3)}%;background-position:${px.toFixed(3)}% ${py.toFixed(3)}%`;
  }

  function fileName(title, format, player) {
    const stem = String(title || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'story';
    return `${stem}-story-canvas${player ? '-players' : ''}.${format}`;
  }

  let host = null;
  let ui = null;
  let s = null;

  function node(id) { return host?.ownerDocument.getElementById(id); }

  function status(text, isError = false) {
    const line = node('story-canvas-status');
    if (!line) return;
    line.textContent = text || '';
    line.classList.toggle('is-error', Boolean(isError));
  }

  /* ---------------------------------------------------------------- shell */

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'story-canvas';
    host.className = 'story-canvas';
    host.setAttribute('aria-labelledby', 'story-canvas-title');
    const option = ([value, label]) => `<option value="${esc(value)}">${esc(t(label))}</option>`;
    host.innerHTML = `
      <header class="sc-head">
        <div class="sc-head-title">
          <span class="eyebrow" id="story-canvas-eyebrow">${esc(t('Play'))}</span>
          <h2 id="story-canvas-title">${esc(t('Story canvas'))}</h2>
        </div>
        <select id="story-canvas-board" class="sc-board-pick" aria-label="${esc(t('Canvas'))}"></select>
        <input id="story-canvas-name" class="sc-name" type="text" maxlength="160" aria-label="${esc(t('Canvas name'))}">
        <div class="sc-head-actions">
          <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-new">${esc(t('New canvas'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-import">${esc(t('Import a board'))}</button>
          <input type="file" id="story-canvas-import-file" accept=".json,application/json" hidden>
          <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-copy">${esc(t('Duplicate'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-delete">${esc(t('Delete'))}</button>
          <details id="story-canvas-trash" class="sc-export" hidden>
            <summary class="btn btn-ghost btn-sm">${esc(t('Deleted canvases'))}</summary>
            <div id="story-canvas-restore" class="sc-export-menu"></div>
          </details>
          <button type="button" class="btn btn-secondary btn-sm" id="story-canvas-present">${esc(t('Present frames'))}</button>
          <button type="button" class="btn btn-secondary btn-sm" id="story-canvas-player" aria-pressed="false"
                  title="${esc(t('Show the board as the players see it, without anything hidden from them'))}">${esc(t('Player view'))}</button>
          <details class="sc-export" id="story-canvas-export">
            <summary class="btn btn-ghost btn-sm">${esc(t('Export'))}</summary>
            <div class="sc-export-menu">
              ${EXPORTS.map(([format, label]) => `<button type="button" class="btn btn-ghost btn-sm" data-sc-export="${format}">${esc(t(label))}</button>`).join('')}
              <label class="sc-check"><input type="checkbox" id="story-canvas-export-safe"> <span>${esc(t('Player-safe: leave out what players must not see'))}</span></label>
            </div>
          </details>
          <button type="button" class="close-modal" id="story-canvas-close" data-panel-close aria-label="${esc(t('Close Story canvas'))}">×</button>
        </div>
      </header>
      <div class="sc-toolbar" role="toolbar" aria-label="${esc(t('Canvas tools'))}">
        <button type="button" class="btn btn-ghost btn-sm" data-sc-add="note" title="${esc(t('A sticky note in Markdown (N)'))}">${esc(t('Sticky note'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-sc-add="entity" title="${esc(t('A character, place, realm or anything else the world names'))}">${esc(t('From the world'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-sc-add="faction" title="${esc(t('A node for a faction, guild or house'))}">${esc(t('Faction'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-sc-add="map" title="${esc(t('A live crop of one of the world’s maps'))}">${esc(t('Map crop'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-sc-add="image" title="${esc(t('A picture of your own'))}">${esc(t('Picture'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-sc-add="frame" title="${esc(t('A frame that groups cards; it moves what it holds'))}">${esc(t('Frame'))}</button>
        <input type="file" id="story-canvas-image-file" accept="image/png,image/jpeg,image/webp,image/gif" hidden>
        <span class="sc-tool-gap" aria-hidden="true"></span>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-undo" title="${esc(t('Undo (Ctrl+Z)'))}">${esc(t('Undo'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-redo" title="${esc(t('Redo (Ctrl+Shift+Z)'))}">${esc(t('Redo'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-snap" aria-pressed="true" title="${esc(t('Line cards up on a grid as they move'))}">${esc(t('Snap'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-minimap" aria-pressed="false">${esc(t('Minimap'))}</button>
        <span class="sc-tool-gap" aria-hidden="true"></span>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-zoom-out" aria-label="${esc(t('Zoom out'))}">−</button>
        <output id="story-canvas-zoom" class="sc-zoom" aria-live="polite">100%</output>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-zoom-in" aria-label="${esc(t('Zoom in'))}">+</button>
        <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-fit" title="${esc(t('Show every card (0)'))}">${esc(t('Fit'))}</button>
      </div>
      <div class="sc-body">
        <div class="sc-stage" id="story-canvas-stage" tabindex="0" aria-label="${esc(t('Story canvas board'))}">
          <div class="sc-world" id="story-canvas-world">
            <div class="sc-frames" id="story-canvas-frames"></div>
            <div class="sc-cards" id="story-canvas-cards"></div>
            <svg class="sc-links" id="story-canvas-links" width="1" height="1" aria-hidden="true">
              <defs><marker id="story-canvas-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="${STRING}"/></marker></defs>
              <g id="story-canvas-link-paths"></g>
              <path id="story-canvas-pending" class="sc-pending" d=""/>
            </svg>
          </div>
          <div class="sc-marquee" id="story-canvas-marquee" hidden></div>
          <div class="sc-empty" id="story-canvas-empty" hidden></div>
          <svg class="sc-minimap" id="story-canvas-map" hidden role="img" aria-label="${esc(t('Minimap'))}"></svg>
        </div>
        <aside class="sc-inspector" id="story-canvas-inspector" hidden aria-label="${esc(t('Selected'))}"></aside>
        <section class="sc-picker" id="story-canvas-picker" hidden aria-labelledby="story-canvas-picker-title">
          <div class="sc-picker-head">
            <h3 id="story-canvas-picker-title">${esc(t('Pin something from the world'))}</h3>
            <button type="button" class="close-modal" id="story-canvas-picker-close" data-panel-close aria-label="${esc(t('Close the world search'))}">×</button>
          </div>
          <div class="sc-picker-fields">
            <input type="search" id="story-canvas-search" placeholder="${esc(t('Name of a character, place, realm…'))}" aria-label="${esc(t('Search the world'))}">
            <select id="story-canvas-filter" aria-label="${esc(t('Look among'))}">${FILTERS.map(option).join('')}</select>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-own-faction" hidden>${esc(t('A faction of your own'))}</button>
          <ul class="sc-results" id="story-canvas-results"></ul>
        </section>
        <section class="sc-picker sc-cropper" id="story-canvas-cropper" hidden aria-labelledby="story-canvas-cropper-title">
          <div class="sc-picker-head">
            <h3 id="story-canvas-cropper-title">${esc(t('Crop a map'))}</h3>
            <button type="button" class="close-modal" id="story-canvas-cropper-close" data-panel-close aria-label="${esc(t('Close the map crop'))}">×</button>
          </div>
          <label class="sc-field"><span>${esc(t('Map'))}</span><select id="story-canvas-crop-map"></select></label>
          <p class="side-note">${esc(t('Drag across the map to choose the part to pin. It is drawn from the world’s saved map, so it follows a rebuild.'))}</p>
          <div class="sc-crop-frame" id="story-canvas-crop-frame">
            <img id="story-canvas-crop-image" alt="" draggable="false">
            <div class="sc-crop-box" id="story-canvas-crop-box"></div>
          </div>
          <div class="btn-row">
            <button type="button" class="btn btn-primary btn-sm" id="story-canvas-crop-place">${esc(t('Place on the canvas'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" id="story-canvas-crop-whole">${esc(t('The whole map'))}</button>
          </div>
        </section>
      </div>
      <dialog id="story-canvas-slides" class="sc-slides" aria-label="${esc(t('Present frames'))}">
        <div class="sc-screen"><div id="story-canvas-slide"></div></div>
        <nav aria-label="${esc(t('Present frames'))}">
          <button type="button" class="btn btn-secondary" id="story-canvas-prev">${esc(t('Previous'))}</button>
          <output id="story-canvas-slide-name" aria-live="polite"></output>
          <button type="button" class="btn btn-secondary" id="story-canvas-next">${esc(t('Next'))}</button>
          <button type="button" class="btn btn-ghost" id="story-canvas-end">${esc(t('End presentation'))}</button>
        </nav>
      </dialog>
      <p class="sc-status" id="story-canvas-status" role="status" data-panel-status></p>`;
    // Inside the app, as Props Studio is, so its pickers and fields wear the
    // app's field style rather than the browser's white boxes.
    (doc.getElementById?.('app') || doc.body).append(host);
    wire(doc);
    return host;
  }

  /* --------------------------------------------------------------- loading */

  function api(query = '', options) {
    return s.fetch(`/api/worlds/${encodeURIComponent(s.worldId)}/story-canvases?${query}`, options);
  }

  async function answer(response) {
    let body = {};
    try { body = await response.json(); } catch (_error) { body = {}; }
    if (!response.ok && response.status !== 409) {
      throw new Error(say(body.i18n?.error, body.error) || t('The story canvas could not be read.'));
    }
    return {status: response.status, body};
  }

  async function post(payload) {
    return answer(await api('', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)}));
  }

  async function loadList() {
    const {body} = await answer(await api(s.forced ? 'player=1' : ''));
    s.trash = body.trash || [];
    s.boards = body.boards || [];
    s.maps = body.maps || [];
    drawBoardList();
  }

  async function loadBoard(id) {
    if (!id) {
      s.base = null;
      s.work = null;
      render();
      return;
    }
    const {body} = await answer(await api(`board=${encodeURIComponent(id)}${s.forced ? '&player=1' : ''}`));
    adopt(body, true);
    s.history = [];
    s.future = [];
    s.selection = new Set();
    s.link = null;
    s.conflict = null;
    fit();
    render();
  }

  /* Take a server answer: the board as saved, and what its cards say now. */
  function adopt(body, replace) {
    s.base = clone(body.board);
    s.revision = body.board.revision;
    s.refs = {...(replace ? {} : s.refs), ...(body.refs || {})};
    s.files = {...(replace ? {} : s.files), ...(body.files || {})};
    if (body.maps) s.maps = body.maps;
    if (replace) s.work = {title: body.board.title, cards: clone(body.board.cards), links: clone(body.board.links)};
    const row = s.boards.find(board => board.id === body.board.id);
    if (row) Object.assign(row, {title: body.board.title, revision: body.board.revision,
      cards: body.board.cards.length, links: body.board.links.length});
  }

  function drawBoardList() {
    const select = node('story-canvas-board');
    select.replaceChildren(...s.boards.map(board => {
      const choice = host.ownerDocument.createElement('option');
      choice.value = board.id;
      choice.textContent = board.title;
      return choice;
    }));
    select.value = s.boardId || '';
    select.disabled = !s.boards.length;
    node('story-canvas-trash').hidden = s.forced || !s.trash?.length;
    node('story-canvas-restore').innerHTML = (s.trash || []).map(row =>
      `<button class="btn btn-ghost btn-sm" type="button" data-restore="${esc(row.id)}">${esc(t('Restore {name}', {name: row.title}))}</button>`).join('');
  }

  /* ---------------------------------------------------------------- saving */

  const stored = work => ({title: work.title, cards: work.cards, links: work.links});
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  function scheduleSave() {
    if (s.forced || s.conflict) return;
    globalThis.clearTimeout(s.saveTimer);
    status(t('Unsaved changes…'));
    s.saveTimer = globalThis.setTimeout(() => { flush().catch(() => {}); }, 500);
  }

  globalThis.CartoVoxClose?.watch('story', () => s?.work && s.boardId && !s.forced
    && (s.saving || s.conflict || !same(stored(s.work), stored(s.base))) && 'Board in Story', flush);

  /* Save now if anything changed; resolves once the board is saved. */
  function flush() {
    globalThis.clearTimeout(s?.saveTimer);
    if (!s?.work || !s.boardId || s.forced || s.conflict) return Promise.resolve(true);
    s.queue = s.queue.then(async () => {
      const sent = clone(stored(s.work));
      if (same(sent, stored(s.base))) {
        if (!s.conflict) status(t('Saved.'));
        return true;
      }
      const boardId = s.boardId;
      const session = s;
      session.saving = true;
      const {status: code, body} = await post({action: 'save', board_id: boardId, revision: s.revision, board: sent})
        .finally(() => { session.saving = false; });
      if (s.boardId !== boardId) return false;
      if (code === 409) return conflict(body, sent);
      adopt(body, false);
      // Take the board as the server kept it (trimmed words, rounded places)
      // unless the author changed it again while it was saving.
      if (same(stored(s.work), sent)) s.work = {title: body.board.title, cards: clone(body.board.cards), links: clone(body.board.links)};
      else scheduleSave();
      render({inspector: false});
      status(t('Saved.'));
      return true;
    }).catch(error => {
      status(error.message, true);
      return false;
    });
    return s.queue;
  }

  async function conflict(body, sent) {
    const theirs = body.board;
    const merged = rebase(stored(s.base), sent, stored(theirs));
    if (!merged) {
      s.conflict = body;
      status(t('Another window changed the same cards. This change is kept here but not saved.'), true);
      showConflict();
      return false;
    }
    adopt(body, false);
    s.work = merged;
    render({inspector: false});
    s.queue = Promise.resolve();
    return flush();
  }

  function showConflict() {
    const line = node('story-canvas-status');
    const button = host.ownerDocument.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-ghost btn-sm';
    button.textContent = t('Load the saved canvas');
    button.addEventListener('click', () => {
      const body = s.conflict;
      s.conflict = null;
      adopt(body, true);
      s.history = [];
      s.future = [];
      render();
      status(t('The saved canvas is loaded.'));
    });
    line.append(' ', button);
  }

  /* --------------------------------------------------------------- changes */

  function editable() { return Boolean(s?.work && !s.playerView && !s.forced); }

  /* Change the board: what it was is kept for Undo (a run of typing in one
     field is one step), then it is drawn and saved. */
  function change(apply, {coalesce = '', inspector = true} = {}) {
    if (!editable()) return;
    if (!coalesce || coalesce !== s.coalesce) {
      s.history.push(JSON.stringify(s.work));
      if (s.history.length > (globalThis.AtlasUndoDepth?.steps?.(MAX_HISTORY) ?? MAX_HISTORY)) s.history.shift();
      s.future = [];
    }
    s.coalesce = coalesce;
    apply(s.work);
    render({inspector});
    scheduleSave();
  }

  function step(back) {
    if (!editable()) return;
    const from = back ? s.history : s.future, to = back ? s.future : s.history;
    if (!from.length) return;
    to.push(JSON.stringify(s.work));
    s.work = JSON.parse(from.pop());
    s.coalesce = '';
    const ids = new Set(s.work.cards.map(card => card.id));
    s.selection = new Set([...s.selection].filter(id => ids.has(id)));
    if (s.link && !s.work.links.some(link => link.id === s.link)) s.link = null;
    render();
    scheduleSave();
  }

  const cardById = id => s.work?.cards.find(card => card.id === id);

  function viewCentre() {
    const stage = node('story-canvas-stage');
    return toBoard(stage.clientWidth / 2, stage.clientHeight / 2);
  }

  function toBoard(x, y) {
    return [(x - s.view.x) / s.view.zoom, (y - s.view.y) / s.view.zoom];
  }

  function snap(value) { return s.snap ? Math.round(value / GRID) * GRID : round(value); }

  function addCard(card, at) {
    if (s.work.cards.length >= MAX_CARDS) {
      status(t('A canvas holds at most {count} cards.', {count: MAX_CARDS}), true);
      return null;
    }
    const [w, h] = SIZES[card.type];
    const [cx, cy] = at || viewCentre();
    const made = {id: fresh('card'), w, h, hidden: false, ...card};
    made.x = snap(cx - made.w / 2);
    made.y = snap(cy - made.h / 2);
    // A card added where another already sits steps down and aside.
    while (made.type !== 'frame' && s.work.cards.some(card => card.type !== 'frame' && Math.abs(card.x - made.x) < GRID * 2 && Math.abs(card.y - made.y) < GRID * 2)) {
      made.x += GRID * 2;
      made.y += GRID * 2;
    }
    change(work => {
      // Frames sit beneath everything; a new card goes on top.
      if (made.type === 'frame') work.cards.unshift(made);
      else work.cards.push(made);
    });
    s.selection = new Set([made.id]);
    s.link = null;
    render();
    return made;
  }

  function removeSelection() {
    if (!editable()) return;
    if (s.link) {
      const id = s.link;
      s.link = null;
      change(work => { work.links = work.links.filter(link => link.id !== id); });
      return;
    }
    if (!s.selection.size) return;
    const gone = new Set(s.selection);
    s.selection = new Set();
    change(work => {
      work.cards = work.cards.filter(card => !gone.has(card.id));
      work.links = work.links.filter(link => !gone.has(link.from) && !gone.has(link.to));
    });
    status(t('Removed. Ctrl+Z puts it back.'));
  }

  function duplicateSelection() {
    if (!editable() || !s.selection.size) return;
    const copies = new Map();
    change(work => {
      for (const card of work.cards.filter(row => s.selection.has(row.id))) {
        const copy = {...clone(card), id: fresh('card'), x: card.x + GRID * 2, y: card.y + GRID * 2};
        copies.set(card.id, copy.id);
        if (copy.type === 'frame') work.cards.unshift(copy);
        else work.cards.push(copy);
      }
      for (const link of work.links.filter(row => copies.has(row.from) && copies.has(row.to))) {
        work.links.push({...clone(link), id: fresh('link'), from: copies.get(link.from), to: copies.get(link.to)});
      }
    });
    s.selection = new Set(copies.values());
    render();
  }

  function tie(from, to) {
    if (!editable() || !from || !to || from === to) return;
    if (s.work.links.some(link => link.from === from && link.to === to)) return;
    const id = fresh('link');
    change(work => { work.links.push({id, from, to, label: '', style: 'curved', hidden: false}); });
    s.selection = new Set();
    s.link = id;
    render();
    node('story-canvas-link-label')?.focus();
  }

  /* A frame around the selected cards, or at the middle of the view. */
  function addFrame() {
    const chosen = s.work.cards.filter(card => s.selection.has(card.id) && card.type !== 'frame');
    if (!chosen.length) return addCard({type: 'frame', title: t('Frame'), color: 'paper'});
    const pad = GRID * 2;
    const left = Math.min(...chosen.map(card => card.x)) - pad, top = Math.min(...chosen.map(card => card.y)) - pad * 2;
    const right = Math.max(...chosen.map(card => card.x + card.w)) + pad;
    const bottom = Math.max(...chosen.map(card => card.y + card.h)) + pad;
    return addCard({type: 'frame', title: t('Frame'), color: 'paper', w: round(right - left), h: round(bottom - top)},
      [(left + right) / 2, (top + bottom) / 2]);
  }

  /* -------------------------------------------------------------- drawing */

  function shownBoard() {
    if (!s.work) return {cards: [], links: []};
    return s.playerView || s.forced ? playerView(s.work) : s.work;
  }

  function fileUrl(file) {
    const map = s.maps.find(row => row.file === file);
    const stamp = map?.stamp ?? s.files[file] ?? '';
    if (file.startsWith('closer-maps/')) {
      return `/api/worlds/${encodeURIComponent(s.worldId)}/story-canvases?sheet=${encodeURIComponent(file.slice(12))}&v=${encodeURIComponent(stamp)}`;
    }
    return `/api/worlds/${encodeURIComponent(s.worldId)}/file/${encodePath(file)}?v=${encodeURIComponent(stamp)}`;
  }

  function refOf(card) { return card.ref ? (s.refs[card.ref] || null) : null; }

  function cardBody(card) {
    const ref = refOf(card);
    const parts = [];
    if (card.type === 'note') {
      // The prompt to write is the game master's; the players see a blank note.
      const prompt = editable() ? `<p class="sc-placeholder">${esc(t('Double-click to write'))}</p>` : '';
      parts.push(`<div class="sc-md">${markdown(card.text) || prompt}</div>`);
    } else if (card.type === 'entity' || card.type === 'faction') {
      const missing = ref?.missing;
      const name = missing || !ref ? (card.label || card.ref || '') : ref.name;
      const kindLine = missing ? t('Not in the world any more')
        : card.type === 'faction' ? (card.title && ref ? name : (ref ? say(ref.i18n?.kind_label, ref.kind_label) : t('Faction')))
          : say(ref?.i18n?.kind_label, ref?.kind_label || '');
      const title = card.type === 'faction' ? (card.title || name || t('Faction')) : name;
      if (ref?.arms && !missing) {
        parts.push(`<img class="sc-arms" src="${esc(fileUrl(ref.arms))}" alt="">`);
      }
      parts.push(`<span class="sc-kind">${esc(kindLine)}</span><strong class="sc-title">${esc(title)}</strong>`);
      if (card.type === 'entity' && ref && !missing) {
        const subtitle = say(ref.i18n?.subtitle, ref.subtitle);
        if (subtitle && subtitle !== say(ref.i18n?.kind_label, ref.kind_label)) parts.push(`<span class="sc-sub">${esc(subtitle)}</span>`);
        const facts = (ref.facts || []).map(fact => `<li><span>${esc(say(fact.i18n?.label, fact.label))}</span> ${esc(say(fact.i18n?.value, fact.value))}</li>`).join('');
        if (facts) parts.push(`<ul class="sc-facts">${facts}</ul>`);
      }
      if (card.text) parts.push(`<div class="sc-md">${markdown(card.text)}</div>`);
    } else if (card.type === 'map' || card.type === 'image') {
      const gone = s.files[card.map || card.image] === null;
      if (gone) parts.push(`<div class="sc-picture sc-gone">${esc(t('This picture is no longer in the world'))}</div>`);
      else if (card.type === 'map') parts.push(`<div class="sc-picture sc-crop" style="background-image:url('${esc(fileUrl(card.map))}');${cropStyle(card.crop)}"></div>`);
      else parts.push(`<img class="sc-picture" src="${esc(fileUrl(card.image))}" alt="${esc(card.title || '')}" draggable="false">`);
      const caption = card.title || String(card.text || '').split('\n')[0];
      if (caption) parts.push(`<span class="sc-caption">${esc(caption)}</span>`);
    }
    return parts.join('');
  }

  function cardHtml(card, presenting = false) {
    const classes = ['sc-card', `sc-${card.type}`];
    if (!presenting && s.selection.has(card.id)) classes.push('is-selected');
    if (card.hidden) classes.push('is-hidden');
    if (card.color === 'slate' && card.type !== 'frame') classes.push('sc-dark');
    if (refOf(card)?.missing) classes.push('is-missing');
    // The card's paper and ink are content colours, the same in every theme.
    const dark = card.color === 'slate' && card.type !== 'frame';
    const paper = card.type === 'note' || card.type === 'faction' ? (COLOURS[card.color] || COLOURS.yellow)
      : card.type === 'frame' ? `color-mix(in srgb, ${COLOURS[card.color] || COLOURS.paper} 45%, transparent)` : CARD_PAPER;
    const fill = `background-color:${paper};color:${dark ? INK_LIGHT : INK};`;
    const frameFill = '';
    const label = card.type === 'frame' ? (card.title || t('Frame'))
      : card.type === 'note' ? t('Sticky note') : (card.title || refOf(card)?.name || card.label || t('Card'));
    const handles = !presenting && editable()
      ? `<span class="sc-knob" data-sc-knob aria-hidden="true" title="${esc(t('Drag to another card to tie a red string'))}"></span><span class="sc-resize" data-sc-resize aria-hidden="true"></span>` : '';
    const badge = card.hidden && !s.playerView && !s.forced ? `<span class="sc-gm">${esc(t('GM only'))}</span>` : '';
    const inner = card.type === 'frame'
      ? `<span class="sc-frame-title">${esc(card.title || '')}</span>` : `<div class="sc-card-inner">${cardBody(card)}</div>`;
    return `<div class="${classes.join(' ')}" data-sc-card="${esc(card.id)}" tabindex="${presenting ? -1 : 0}" role="group" aria-label="${esc(label)}"
      style="left:${card.x}px;top:${card.y}px;width:${card.w}px;height:${card.h}px;${fill}${frameFill}">${inner}${badge}${handles}</div>`;
  }

  function linksHtml(board) {
    const cards = new Map(board.cards.map(card => [card.id, card]));
    return board.links.map(link => {
      const from = cards.get(link.from), to = cards.get(link.to);
      if (!from || !to) return '';
      const path = stringPath(link, from, to);
      const classes = ['sc-string', link.hidden ? 'is-hidden' : '', s.link === link.id ? 'is-selected' : ''].join(' ');
      let label = link.label || '';
      if (link.hidden && !s.playerView && !s.forced) label = label ? `${label} · ${t('GM only')}` : t('GM only');
      const width = label.length * 6.6 + 14;
      const tag = label ? `<g class="sc-string-label"><rect x="${path.mid[0] - width / 2}" y="${path.mid[1] - 10}" width="${width}" height="20" rx="4"/>
        <text x="${path.mid[0]}" y="${path.mid[1] + 4}" text-anchor="middle">${esc(label)}</text></g>` : '';
      return `<g class="${classes}" data-sc-link="${esc(link.id)}"><path class="sc-string-hit" d="${path.d}"/>
        <path class="sc-string-line" d="${path.d}" stroke="${STRING}" marker-end="url(#story-canvas-arrow)"/>
        <circle cx="${path.start[0]}" cy="${path.start[1]}" r="5" fill="${STRING}"/>${tag}</g>`;
    }).join('');
  }

  function applyView() {
    const world = node('story-canvas-world');
    if (!world || !s) return;
    world.style.transform = `translate(${s.view.x}px, ${s.view.y}px) scale(${s.view.zoom})`;
    node('story-canvas-stage').style.backgroundSize = `${GRID * s.view.zoom}px ${GRID * s.view.zoom}px`;
    node('story-canvas-stage').style.backgroundPosition = `${s.view.x}px ${s.view.y}px`;
    node('story-canvas-zoom').textContent = `${Math.round(s.view.zoom * 100)}%`;
    drawMinimap();
  }

  function render({inspector = true} = {}) {
    if (!host || !s) return;
    const board = shownBoard();
    const frames = board.cards.filter(card => card.type === 'frame');
    const cards = board.cards.filter(card => card.type !== 'frame');
    node('story-canvas-frames').innerHTML = frames.map(cardHtml).join('');
    node('story-canvas-cards').innerHTML = cards.map(cardHtml).join('');
    node('story-canvas-link-paths').innerHTML = linksHtml(board);
    const empty = node('story-canvas-empty');
    empty.hidden = Boolean(s.work && board.cards.length);
    empty.innerHTML = !s.boards.length
      ? `<p>${esc(t('A story canvas is an endless board for clues, suspects and plot threads.'))}</p>
         <div class="btn-row"><button type="button" class="btn btn-primary" data-sc-first>${esc(t('Make a story canvas'))}</button>
         <button type="button" class="btn btn-ghost" data-sc-first-import>${esc(t('Import a board'))}</button></div>`
      : s.work && (s.playerView || s.forced) ? `<p>${esc(t('Nothing on this canvas is shown to the players yet.'))}</p>`
        : `<p>${esc(t('Double-click the board to add a sticky note, or add a card from the toolbar.'))}</p>`;
    const locked = !editable();
    host.classList.toggle('is-player-view', Boolean(s.playerView || s.forced));
    for (const control of host.querySelectorAll('[data-sc-add], #story-canvas-undo, #story-canvas-redo')) control.disabled = locked;
    node('story-canvas-undo').disabled = locked || !s.history.length;
    node('story-canvas-redo').disabled = locked || !s.future.length;
    for (const id of ['story-canvas-copy', 'story-canvas-delete', 'story-canvas-name']) node(id).disabled = !s.work || s.forced;
    node('story-canvas-present').disabled = !s.work?.cards.some(card => card.type === 'frame' && !card.hidden);
    node('story-canvas-new').disabled = s.forced;
    node('story-canvas-import').disabled = s.forced;
    node('story-canvas-player').disabled = s.forced || !s.work;
    node('story-canvas-player').setAttribute('aria-pressed', String(Boolean(s.playerView || s.forced)));
    const name = node('story-canvas-name');
    if (host.ownerDocument.activeElement !== name) name.value = s.work?.title || '';
    // With no canvas yet the picker and the name are two empty boxes; the
    // board's own message says how to begin.
    name.hidden = !s.boards.length;
    node('story-canvas-board').hidden = !s.boards.length;
    applyView();
    if (inspector) drawInspector();
    // A redraw replaces the cards; focus on one that went goes back to the board.
    const doc = host.ownerDocument;
    if (host.open && (!doc.activeElement || doc.activeElement === doc.body || !doc.activeElement.isConnected)) {
      node('story-canvas-stage').focus({preventScroll: true});
    }
  }

  /* ------------------------------------------------------------- inspector */

  function drawInspector() {
    const panel = node('story-canvas-inspector');
    const card = s.selection.size === 1 ? cardById([...s.selection][0]) : null;
    const link = s.link ? s.work?.links.find(row => row.id === s.link) : null;
    if (!editable() || (!card && !link && s.selection.size < 2)) {
      panel.hidden = true;
      panel.replaceChildren();
      return;
    }
    panel.hidden = false;
    s.coalesce = '';
    const hidden = value => `<label class="sc-check"><input type="checkbox" id="story-canvas-hidden" ${value ? 'checked' : ''}>
      <span>${esc(t('Hidden from players'))}</span></label>`;
    if (link) {
      panel.innerHTML = `<h3>${esc(t('Red string'))}</h3>
        <label class="sc-field"><span>${esc(t('Label'))}</span><input id="story-canvas-link-label" type="text" maxlength="160" value="${esc(link.label)}"></label>
        <label class="sc-field"><span>${esc(t('Line'))}</span><select id="story-canvas-link-style">
          <option value="curved" ${link.style !== 'straight' ? 'selected' : ''}>${esc(t('Curved'))}</option>
          <option value="straight" ${link.style === 'straight' ? 'selected' : ''}>${esc(t('Straight'))}</option></select></label>
        ${hidden(link.hidden)}
        <div class="btn-row"><button type="button" class="btn btn-ghost btn-sm" data-sc-do="reverse">${esc(t('Reverse'))}</button>
        <button type="button" class="btn btn-danger btn-sm" data-sc-do="delete">${esc(t('Delete'))}</button></div>`;
      return;
    }
    if (!card) {
      panel.innerHTML = `<h3>${esc(t('{count} cards selected', {count: s.selection.size}))}</h3>
        <div class="btn-row sc-stack">
          <button type="button" class="btn btn-ghost btn-sm" data-sc-do="hide">${esc(t('Hide from players'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sc-do="show">${esc(t('Show to players'))}</button>
          ${s.selection.size === 2 ? `<button type="button" class="btn btn-ghost btn-sm" data-sc-do="tie">${esc(t('Tie a red string (L)'))}</button>` : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-sc-do="frame">${esc(t('Frame them'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sc-do="duplicate">${esc(t('Duplicate'))}</button>
          <button type="button" class="btn btn-danger btn-sm" data-sc-do="delete">${esc(t('Delete'))}</button></div>`;
      return;
    }
    const parts = [];
    const ref = refOf(card);
    const heading = {note: 'Sticky note', entity: 'From the world', faction: 'Faction', map: 'Map crop', image: 'Picture', frame: 'Frame'}[card.type];
    parts.push(`<h3>${esc(t(heading))}</h3>`);
    if (card.ref) {
      const name = ref && !ref.missing ? ref.name : card.label;
      parts.push(`<p class="sc-ref">${esc(name || card.ref)}${ref?.missing ? ` <em>${esc(t('Not in the world any more'))}</em>` : ''}</p>
        <div class="btn-row">${ref && !ref.missing && s.openEntry ? `<button type="button" class="btn btn-ghost btn-sm" data-sc-do="dossier">${esc(t('Open dossier'))}</button>` : ''}
        <button type="button" class="btn btn-ghost btn-sm" data-sc-do="repin">${esc(t('Pin something else'))}</button></div>`);
    } else if (card.type === 'faction') {
      parts.push(`<button type="button" class="btn btn-ghost btn-sm" data-sc-do="repin">${esc(t('Stand for a realm, culture or faith'))}</button>`);
    }
    if (['faction', 'frame', 'map', 'image'].includes(card.type)) {
      parts.push(`<label class="sc-field"><span>${esc(t(card.type === 'faction' || card.type === 'frame' ? 'Name' : 'Caption'))}</span>
        <input id="story-canvas-card-title" type="text" maxlength="160" value="${esc(card.title || '')}"></label>`);
    }
    if (card.type !== 'frame') {
      const label = card.type === 'note' ? 'Text (Markdown)' : 'Notes (Markdown)';
      parts.push(`<label class="sc-field"><span>${esc(t(label))}</span>
        <textarea id="story-canvas-card-text" rows="${card.type === 'note' ? 8 : 5}" maxlength="8000">${esc(card.text || '')}</textarea></label>`);
    }
    if (['note', 'faction', 'frame'].includes(card.type)) {
      parts.push(`<div class="sc-swatches" role="group" aria-label="${esc(t('Colour'))}">${COLOUR_NAMES.map(([key, label]) => `<button type="button" class="sc-swatch${card.color === key ? ' is-on' : ''}"
        data-sc-colour="${key}" style="background-color:${COLOURS[key]}" aria-label="${esc(t(label))}" aria-pressed="${card.color === key}"></button>`).join('')}</div>`);
    }
    if (card.type === 'map') {
      parts.push(`<button type="button" class="btn btn-ghost btn-sm" data-sc-do="recrop">${esc(t('Choose the area again'))}</button>`);
    }
    parts.push(hidden(card.hidden));
    parts.push(`<div class="btn-row sc-stack">
      <button type="button" class="btn btn-ghost btn-sm" data-sc-do="duplicate">${esc(t('Duplicate'))}</button>
      ${card.type !== 'frame' ? `<button type="button" class="btn btn-ghost btn-sm" data-sc-do="front">${esc(t('Bring to front'))}</button>` : ''}
      <button type="button" class="btn btn-danger btn-sm" data-sc-do="delete">${esc(t('Delete'))}</button></div>`);
    panel.innerHTML = parts.join('');
  }

  function inspectorInput(event) {
    const target = event.target;
    const card = s.selection.size === 1 ? cardById([...s.selection][0]) : null;
    const link = s.link ? s.work.links.find(row => row.id === s.link) : null;
    if (target.id === 'story-canvas-card-title' && card) {
      change(() => { card.title = target.value; }, {coalesce: `title:${card.id}`, inspector: false});
    } else if (target.id === 'story-canvas-card-text' && card) {
      change(() => { card.text = target.value; }, {coalesce: `text:${card.id}`, inspector: false});
    } else if (target.id === 'story-canvas-link-label' && link) {
      change(() => { link.label = target.value; }, {coalesce: `label:${link.id}`, inspector: false});
    }
  }

  function inspectorChange(event) {
    const target = event.target;
    const card = s.selection.size === 1 ? cardById([...s.selection][0]) : null;
    const link = s.link ? s.work.links.find(row => row.id === s.link) : null;
    if (target.id === 'story-canvas-hidden') {
      if (link) change(() => { link.hidden = target.checked; }, {inspector: false});
      else if (card) change(() => { card.hidden = target.checked; }, {inspector: false});
    } else if (target.id === 'story-canvas-link-style' && link) {
      change(() => { link.style = target.value === 'straight' ? 'straight' : 'curved'; }, {inspector: false});
    }
  }

  function inspectorClick(event) {
    const swatch = event.target.closest('[data-sc-colour]');
    const card = s.selection.size === 1 ? cardById([...s.selection][0]) : null;
    if (swatch && card) {
      change(() => { card.color = swatch.dataset.scColour; });
      return;
    }
    const action = event.target.closest('[data-sc-do]')?.dataset.scDo;
    if (!action) return;
    const link = s.link ? s.work.links.find(row => row.id === s.link) : null;
    const chosen = new Set(s.selection);
    if (action === 'delete') removeSelection();
    else if (action === 'duplicate') duplicateSelection();
    else if (action === 'reverse' && link) change(() => { [link.from, link.to] = [link.to, link.from]; });
    else if (action === 'hide' || action === 'show') {
      change(work => { for (const row of work.cards) if (chosen.has(row.id)) row.hidden = action === 'hide'; });
    } else if (action === 'tie') tie(...chosen);
    else if (action === 'frame') addFrame();
    else if (action === 'front' && card) {
      change(work => { work.cards = [...work.cards.filter(row => row.id !== card.id), card]; });
    } else if (action === 'dossier' && card?.ref) {
      const id = card.ref;
      close().then(() => s?.openEntry?.(id));
    } else if (action === 'repin' && card) openPicker(card.type === 'faction' ? 'faction' : 'entity', card.id);
    else if (action === 'recrop' && card) openCropper(card.id);
  }

  /* ------------------------------------------------------------- pointers */

  function cardsInFrame(frame) {
    return s.work.cards.filter(card => card.type !== 'frame'
      && card.x >= frame.x && card.y >= frame.y && card.x + card.w <= frame.x + frame.w && card.y + card.h <= frame.y + frame.h);
  }

  function stagePoint(event) {
    const box = node('story-canvas-stage').getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  }

  function zoomAt(factor, sx, sy) {
    const zoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, s.view.zoom * factor));
    const [bx, by] = toBoard(sx, sy);
    s.view.zoom = zoom;
    s.view.x = sx - bx * zoom;
    s.view.y = sy - by * zoom;
    applyView();
  }

  function fit() {
    const stage = node('story-canvas-stage');
    const cards = shownBoard().cards;
    if (!stage) return;
    const width = stage.clientWidth || 900, height = stage.clientHeight || 600;
    if (!cards.length) {
      s.view = {x: width / 2, y: height / 2, zoom: 1};
      applyView();
      return;
    }
    const left = Math.min(...cards.map(card => card.x)), top = Math.min(...cards.map(card => card.y));
    const right = Math.max(...cards.map(card => card.x + card.w)), bottom = Math.max(...cards.map(card => card.y + card.h));
    const zoom = Math.max(MIN_ZOOM, Math.min(1.25, Math.min((width - 80) / (right - left || 1), (height - 80) / (bottom - top || 1))));
    s.view = {zoom, x: width / 2 - (left + right) / 2 * zoom, y: height / 2 - (top + bottom) / 2 * zoom};
    applyView();
  }

  /* Centre one card at full size and select it. */
  function focusCard(id) {
    const card = shownBoard().cards.find(row => row.id === id);
    const stage = node('story-canvas-stage');
    if (!card || !stage) return false;
    const width = stage.clientWidth || 900, height = stage.clientHeight || 600;
    s.view = {zoom: 1, x: width / 2 - (card.x + card.w / 2), y: height / 2 - (card.y + card.h / 2)};
    s.selection = new Set([card.id]);
    applyView();
    render();
    return true;
  }

  function onPointerDown(event) {
    if (!s?.work && !event.target.closest('[data-sc-first]')) return;
    const stage = node('story-canvas-stage');
    const [sx, sy] = stagePoint(event);
    s.pointers.set(event.pointerId, [sx, sy]);
    if (s.pointers.size === 2) {
      // A pinch: whatever the first finger began becomes a zoom.
      const [a, b] = [...s.pointers.values()];
      s.drag = {kind: 'pinch', distance: Math.hypot(a[0] - b[0], a[1] - b[1]), zoom: s.view.zoom,
        mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], view: {...s.view}};
      return;
    }
    if (event.target.closest('.sc-minimap, .sc-empty button')) return;
    // The board keeps focus: a card under the pointer is redrawn at once,
    // and the browser would focus the one that went, leaving the keys deaf.
    event.preventDefault();
    stage.focus({preventScroll: true});
    const knob = event.target.closest('[data-sc-knob]');
    const resize = event.target.closest('[data-sc-resize]');
    const cardNode = event.target.closest('[data-sc-card]');
    const linkNode = event.target.closest('[data-sc-link]');
    const pan = s.space || event.button === 1 || (event.pointerType === 'touch' && !cardNode) || (!editable() && !cardNode);
    stage.setPointerCapture?.(event.pointerId);
    if (pan) {
      s.drag = {kind: 'pan', sx, sy, view: {...s.view}};
      stage.classList.add('is-panning');
      return;
    }
    if (!editable()) return;
    if (knob && cardNode) {
      s.drag = {kind: 'tie', from: cardNode.dataset.scCard};
      return;
    }
    if (resize && cardNode) {
      const card = cardById(cardNode.dataset.scCard);
      s.history.push(JSON.stringify(s.work));
      s.future = [];
      s.coalesce = '';
      s.drag = {kind: 'resize', card, sx, sy, w: card.w, h: card.h, ratio: card.h / card.w};
      return;
    }
    if (cardNode) {
      const id = cardNode.dataset.scCard;
      s.link = null;
      if (event.shiftKey || event.metaKey || event.ctrlKey) {
        if (s.selection.has(id)) s.selection.delete(id);
        else s.selection.add(id);
      } else if (!s.selection.has(id)) s.selection = new Set([id]);
      const moving = new Map();
      for (const card of s.work.cards.filter(row => s.selection.has(row.id))) {
        moving.set(card.id, [card.x, card.y]);
        if (card.type === 'frame') for (const inside of cardsInFrame(card)) moving.set(inside.id, [inside.x, inside.y]);
      }
      s.drag = {kind: 'move', sx, sy, moving, lead: id, moved: false, snapshot: JSON.stringify(s.work)};
      render();
      return;
    }
    if (linkNode) {
      s.link = linkNode.dataset.scLink;
      s.selection = new Set();
      render();
      return;
    }
    s.link = null;
    if (!event.shiftKey) s.selection = new Set();
    s.drag = {kind: 'marquee', sx, sy, kept: new Set(s.selection)};
    render();
  }

  function onPointerMove(event) {
    if (!s?.drag || !s.pointers.has(event.pointerId)) return;
    const [sx, sy] = stagePoint(event);
    s.pointers.set(event.pointerId, [sx, sy]);
    const drag = s.drag;
    if (drag.kind === 'pinch') {
      if (s.pointers.size < 2) return;
      const [a, b] = [...s.pointers.values()];
      const distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
      const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      s.view = {...drag.view};
      zoomAt((distance / (drag.distance || 1)) * drag.zoom / drag.view.zoom, drag.mid[0], drag.mid[1]);
      s.view.x += mid[0] - drag.mid[0];
      s.view.y += mid[1] - drag.mid[1];
      applyView();
    } else if (drag.kind === 'pan') {
      s.view.x = drag.view.x + sx - drag.sx;
      s.view.y = drag.view.y + sy - drag.sy;
      applyView();
    } else if (drag.kind === 'move') {
      const dx = (sx - drag.sx) / s.view.zoom, dy = (sy - drag.sy) / s.view.zoom;
      if (!drag.moved && Math.hypot(dx, dy) * s.view.zoom < 3) return;
      drag.moved = true;
      const [lx, ly] = drag.moving.get(drag.lead);
      // The card held snaps; the rest keep their places beside it.
      const ox = snap(lx + dx) - lx, oy = snap(ly + dy) - ly;
      for (const [id, [x, y]] of drag.moving) {
        const card = cardById(id);
        if (!card) continue;
        card.x = round(x + ox);
        card.y = round(y + oy);
        const element = host.querySelector(`[data-sc-card="${CSS.escape(id)}"]`);
        if (element) {
          element.style.left = `${card.x}px`;
          element.style.top = `${card.y}px`;
        }
      }
      node('story-canvas-link-paths').innerHTML = linksHtml(shownBoard());
    } else if (drag.kind === 'resize') {
      const card = drag.card;
      let w = Math.max(60, drag.w + (sx - drag.sx) / s.view.zoom);
      let h = Math.max(50, drag.h + (sy - drag.sy) / s.view.zoom);
      // A map crop keeps its shape, so the map is never stretched.
      if (card.type === 'map') h = w * drag.ratio;
      card.w = s.snap ? Math.max(GRID * 3, snap(w)) : round(w);
      card.h = card.type === 'map' ? round(card.w * drag.ratio) : (s.snap ? Math.max(GRID * 2, snap(h)) : round(h));
      render({inspector: false});
    } else if (drag.kind === 'tie') {
      const from = cardById(drag.from);
      const [bx, by] = toBoard(sx, sy);
      const [x0, y0] = edgePoint(from, bx, by);
      node('story-canvas-pending').setAttribute('d', `M${x0} ${y0} L${bx} ${by}`);
    } else if (drag.kind === 'marquee') {
      const box = node('story-canvas-marquee');
      const left = Math.min(sx, drag.sx), top = Math.min(sy, drag.sy);
      Object.assign(box.style, {left: `${left}px`, top: `${top}px`, width: `${Math.abs(sx - drag.sx)}px`, height: `${Math.abs(sy - drag.sy)}px`});
      box.hidden = false;
      const [bx0, by0] = toBoard(left, top), [bx1, by1] = toBoard(left + Math.abs(sx - drag.sx), top + Math.abs(sy - drag.sy));
      s.selection = new Set(drag.kept);
      for (const card of shownBoard().cards) {
        if (card.x < bx1 && card.x + card.w > bx0 && card.y < by1 && card.y + card.h > by0) s.selection.add(card.id);
      }
      for (const element of host.querySelectorAll('[data-sc-card]')) {
        element.classList.toggle('is-selected', s.selection.has(element.dataset.scCard));
      }
    }
  }

  function onPointerUp(event) {
    if (!s) return;
    s.pointers.delete(event.pointerId);
    const drag = s.drag;
    if (!drag) return;
    if (drag.kind === 'pinch' && s.pointers.size) return;
    s.drag = null;
    node('story-canvas-stage').classList.remove('is-panning');
    node('story-canvas-marquee').hidden = true;
    node('story-canvas-pending').setAttribute('d', '');
    if (drag.kind === 'move' && drag.moved) {
      s.history.push(drag.snapshot);
      if (s.history.length > (globalThis.AtlasUndoDepth?.steps?.(MAX_HISTORY) ?? MAX_HISTORY)) s.history.shift();
      s.future = [];
      s.coalesce = '';
      render();
      scheduleSave();
    } else if (drag.kind === 'resize') {
      render();
      scheduleSave();
    } else if (drag.kind === 'tie') {
      const target = host.ownerDocument.elementFromPoint(event.clientX, event.clientY)?.closest?.('[data-sc-card]');
      if (target) tie(drag.from, target.dataset.scCard);
    } else if (drag.kind === 'marquee') {
      render();
    }
  }

  function onWheel(event) {
    if (!s?.work) return;
    event.preventDefault();
    const [sx, sy] = stagePoint(event);
    // A pinch on a trackpad arrives as a wheel with Ctrl held.
    if (event.ctrlKey || event.metaKey) zoomAt(Math.exp(-event.deltaY * 0.01), sx, sy);
    else {
      s.view.x -= event.deltaX;
      s.view.y -= event.deltaY;
      applyView();
    }
  }

  function onDoubleClick(event) {
    if (!editable()) return;
    const cardNode = event.target.closest('[data-sc-card]');
    if (cardNode) {
      s.selection = new Set([cardNode.dataset.scCard]);
      s.link = null;
      render();
      (node('story-canvas-card-text') || node('story-canvas-card-title'))?.focus();
      return;
    }
    if (event.target.closest('[data-sc-link], .sc-minimap')) return;
    const [sx, sy] = stagePoint(event);
    addCard({type: 'note', text: '', color: 'yellow'}, toBoard(sx, sy));
    node('story-canvas-card-text')?.focus();
  }

  function typing(target) {
    return target?.closest?.('input, textarea, select, [contenteditable="true"]');
  }

  function onKeyDown(event) {
    if (!s) return;
    const mod = event.ctrlKey || event.metaKey;
    if (typing(event.target)) {
      if (event.key === 'Escape') {
        event.target.blur();
        node('story-canvas-stage').focus();
        event.preventDefault();
      }
      return;
    }
    const key = event.key.toLowerCase();
    // The board's keys belong to the board. On a button, a menu or a tab,
    // Space and Enter press it and the arrows move between them: Space was
    // taken for panning everywhere in the dialog, so no button could be
    // pressed with it, and Delete on a toolbar button deleted the cards.
    const control = event.target?.closest?.('button, a[href], summary, [role="tab"], [role="menuitem"]');
    if (control && (event.key === ' ' || event.key === 'Enter' || event.key.startsWith('Arrow')
        || event.key === 'Delete' || event.key === 'Backspace')) return;
    if (event.key === ' ') {
      s.space = true;
      node('story-canvas-stage').classList.add('is-grab');
      event.preventDefault();
    } else if (mod && key === 'z') {
      step(!event.shiftKey);
      event.preventDefault();
    } else if (mod && key === 'y') {
      step(false);
      event.preventDefault();
    } else if (mod && key === 'a' && editable()) {
      s.selection = new Set(s.work.cards.map(card => card.id));
      render();
      event.preventDefault();
    } else if (mod && key === 'd') {
      duplicateSelection();
      event.preventDefault();
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      removeSelection();
      event.preventDefault();
    } else if (event.key.startsWith('Arrow') && editable() && s.selection.size) {
      const amount = event.shiftKey ? GRID : (s.snap ? GRID / 2 : 1);
      const dx = {ArrowLeft: -amount, ArrowRight: amount}[event.key] || 0;
      const dy = {ArrowUp: -amount, ArrowDown: amount}[event.key] || 0;
      change(work => { for (const card of work.cards) if (s.selection.has(card.id)) { card.x += dx; card.y += dy; } },
        {coalesce: 'nudge', inspector: false});
      event.preventDefault();
    } else if (mod) {
      return;
    } else if (key === '+' || key === '=') zoomAt(1.2, ...stageMiddle());
    else if (key === '-') zoomAt(1 / 1.2, ...stageMiddle());
    else if (key === '0') fit();
    else if (key === 'n' && editable()) {
      addCard({type: 'note', text: '', color: 'yellow'});
      node('story-canvas-card-text')?.focus();
      event.preventDefault();
    } else if (key === 'l' && s.selection.size === 2) tie(...s.selection);
  }

  function stageMiddle() {
    const stage = node('story-canvas-stage');
    return [stage.clientWidth / 2, stage.clientHeight / 2];
  }

  function onKeyUp(event) {
    if (event.key === ' ' && s) {
      s.space = false;
      node('story-canvas-stage')?.classList.remove('is-grab');
    }
  }

  /* ---------------------------------------------------------------- minimap */

  function drawMinimap() {
    const map = node('story-canvas-map');
    if (!map) return;
    // An SVG element has no hidden property: the attribute is set itself.
    const hidden = !s.minimap || !s.work;
    map.toggleAttribute('hidden', hidden);
    if (hidden) return;
    const cards = shownBoard().cards;
    const stage = node('story-canvas-stage');
    const [vx0, vy0] = toBoard(0, 0), [vx1, vy1] = toBoard(stage.clientWidth, stage.clientHeight);
    const xs = [vx0, vx1, ...cards.flatMap(card => [card.x, card.x + card.w])];
    const ys = [vy0, vy1, ...cards.flatMap(card => [card.y, card.y + card.h])];
    const left = Math.min(...xs), top = Math.min(...ys);
    const width = Math.max(...xs) - left || 1, height = Math.max(...ys) - top || 1;
    map.setAttribute('viewBox', `${left} ${top} ${width} ${height}`);
    map.dataset.box = JSON.stringify([left, top, width, height]);
    map.innerHTML = cards.map(card => `<rect class="${card.type === 'frame' ? 'sc-mini-frame' : 'sc-mini-card'}" x="${card.x}" y="${card.y}" width="${card.w}" height="${card.h}"/>`).join('')
      + `<rect class="sc-mini-view" x="${vx0}" y="${vy0}" width="${vx1 - vx0}" height="${vy1 - vy0}" vector-effect="non-scaling-stroke"/>`;
  }

  function onMinimapClick(event) {
    const map = node('story-canvas-map');
    const [left, top, width, height] = JSON.parse(map.dataset.box || '[0,0,1,1]');
    const box = map.getBoundingClientRect();
    const scale = Math.max(width / box.width, height / box.height);
    const bx = left + (event.clientX - box.left - (box.width - width / scale) / 2) * scale;
    const by = top + (event.clientY - box.top - (box.height - height / scale) / 2) * scale;
    const [mx, my] = stageMiddle();
    s.view.x = mx - bx * s.view.zoom;
    s.view.y = my - by * s.view.zoom;
    applyView();
  }

  /* ---------------------------------------------------------- world search */

  function openPicker(mode, replacing = null) {
    s.picker = {mode, replacing, token: 0};
    node('story-canvas-cropper').hidden = true;
    const picker = node('story-canvas-picker');
    picker.hidden = false;
    node('story-canvas-picker-title').textContent = mode === 'faction' ? t('A faction node') : t('Pin something from the world');
    node('story-canvas-own-faction').hidden = mode !== 'faction' || Boolean(replacing);
    const filter = node('story-canvas-filter');
    const rows = mode === 'faction' ? FACTION_FILTERS : FILTERS;
    filter.innerHTML = rows.map(([value, label]) => `<option value="${esc(value)}">${esc(t(label))}</option>`).join('');
    const search = node('story-canvas-search');
    search.value = '';
    search.focus();
    runSearch();
  }

  async function runSearch() {
    if (!s?.picker) return;
    const token = ++s.picker.token;
    const [scope, value] = (node('story-canvas-filter').value || ':').split(':');
    const params = new URLSearchParams({search: '1', q: node('story-canvas-search').value.trim(), limit: '40'});
    if (scope === 'kind') params.set('kind', value);
    if (scope === 'group') params.set('group', value);
    const list = node('story-canvas-results');
    try {
      const {body} = await answer(await api(String(params)));
      if (!s?.picker || token !== s.picker.token) return;
      s.picker.rows = body.entries || [];
      list.innerHTML = s.picker.rows.length ? s.picker.rows.map((row, index) => `<li><button type="button" class="sc-result" data-sc-result="${index}">
        <strong>${esc(row.name)}</strong><span>${esc(say(row.i18n?.kind_label, row.kind_label))}${row.subtitle ? ` · ${esc(say(row.i18n?.subtitle, row.subtitle))}` : ''}</span></button></li>`).join('')
        : `<li class="side-note">${esc(t('Nothing in the world goes by that name.'))}</li>`;
    } catch (error) {
      list.innerHTML = `<li class="side-note">${esc(error.message)}</li>`;
    }
  }

  function pickResult(row) {
    const picker = s.picker;
    s.refs[row.id] = s.refs[row.id] || {name: row.name, kind: row.kind, kind_label: row.kind_label, subtitle: row.subtitle,
      i18n: row.i18n};
    closePicker();
    if (picker.replacing) {
      const card = cardById(picker.replacing);
      if (card) change(() => { card.ref = row.id; card.label = row.name; });
      return;
    }
    if (picker.mode === 'faction') addCard({type: 'faction', ref: row.id, label: row.name, title: '', text: '', color: 'slate'});
    else addCard({type: 'entity', ref: row.id, label: row.name, text: ''});
  }

  function closePicker() {
    s.picker = null;
    node('story-canvas-picker').hidden = true;
    node('story-canvas-stage').focus({preventScroll: true});
  }

  /* -------------------------------------------------------------- cropping */

  function openCropper(replacing = null) {
    if (!s.maps.length) {
      status(t('This world has no saved map pictures to crop yet.'), true);
      return;
    }
    closePicker();
    const card = replacing ? cardById(replacing) : null;
    s.crop = {replacing, rect: card?.crop ? [...card.crop] : [0.25, 0.25, 0.75, 0.75]};
    const select = node('story-canvas-crop-map');
    select.innerHTML = s.maps.map(map => `<option value="${esc(map.file)}">${esc(say(map.i18n?.title, t(map.title)))}</option>`).join('');
    select.value = card?.map && s.maps.some(map => map.file === card.map) ? card.map : s.maps[0].file;
    node('story-canvas-cropper').hidden = false;
    showCropImage();
  }

  function showCropImage() {
    const image = node('story-canvas-crop-image');
    image.src = fileUrl(node('story-canvas-crop-map').value);
    drawCropBox();
  }

  function drawCropBox() {
    const [x0, y0, x1, y1] = s.crop.rect;
    Object.assign(node('story-canvas-crop-box').style, {left: `${x0 * 100}%`, top: `${y0 * 100}%`,
      width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%`});
  }

  function cropPointer(event) {
    const frame = node('story-canvas-crop-frame');
    const box = node('story-canvas-crop-image').getBoundingClientRect();
    const at = moved => [Math.max(0, Math.min(1, (moved.clientX - box.left) / (box.width || 1))),
      Math.max(0, Math.min(1, (moved.clientY - box.top) / (box.height || 1)))];
    const start = at(event);
    frame.setPointerCapture?.(event.pointerId);
    const move = moved => {
      const end = at(moved);
      s.crop.rect = [Math.min(start[0], end[0]), Math.min(start[1], end[1]), Math.max(start[0], end[0]), Math.max(start[1], end[1])];
      drawCropBox();
    };
    const up = () => {
      frame.removeEventListener('pointermove', move);
      frame.removeEventListener('pointerup', up);
      const [x0, y0, x1, y1] = s.crop.rect;
      if (x1 - x0 < 0.01 || y1 - y0 < 0.01) {
        s.crop.rect = [0, 0, 1, 1];
        drawCropBox();
      }
    };
    frame.addEventListener('pointermove', move);
    frame.addEventListener('pointerup', up);
    event.preventDefault();
  }

  function placeCrop(whole = false) {
    const file = node('story-canvas-crop-map').value;
    const rect = whole ? [0, 0, 1, 1] : s.crop.rect.map(value => Math.round(value * 100000) / 100000);
    const image = node('story-canvas-crop-image');
    const aspect = ((rect[3] - rect[1]) * (image.naturalHeight || 1)) / (((rect[2] - rect[0]) * (image.naturalWidth || 2)) || 1);
    const w = 320, h = Math.max(60, Math.min(900, round(w * aspect)));
    const title = s.maps.find(map => map.file === file)?.title || '';
    const replacing = s.crop.replacing;
    node('story-canvas-cropper').hidden = true;
    s.crop = null;
    if (replacing) {
      const card = cardById(replacing);
      if (card) change(() => { card.map = file; card.crop = rect; card.h = round(card.w * aspect); });
    } else {
      addCard({type: 'map', map: file, crop: rect, title: t(title), text: '', w, h});
    }
  }

  /* -------------------------------------------------------------- pictures */

  async function addPicture(file) {
    if (!file) return;
    status(t('Adding the picture…'));
    try {
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error(t('This picture could not be read. Use a PNG, JPEG or WebP image.')));
        reader.readAsDataURL(file);
      });
      const {body} = await post({action: 'image', data});
      s.files[body.image] = Date.now();
      const w = 260, h = Math.max(60, Math.min(900, round(w * (body.height / (body.width || 1)))));
      addCard({type: 'image', image: body.image, title: '', text: '', w, h});
      status(t('Picture added.'));
    } catch (error) {
      status(error.message, true);
    }
  }

  /* ------------------------------------------------------------- boards */

  async function newBoard(fromBoard = null) {
    if (!(await flush())) return;
    try {
      const title = fromBoard ? t('{name} (copy)', {name: s.work?.title || ''}) : t('Story canvas');
      const {body} = await post({action: 'create', title, from_board: fromBoard});
      s.boards = body.boards || s.boards;
      s.boardId = body.board.id;
      drawBoardList();
      adopt(body, true);
      s.history = [];
      s.future = [];
      s.selection = new Set();
      fit();
      render();
      const name = node('story-canvas-name');
      name.focus();
      name.select();
    } catch (error) {
      status(error.message, true);
    }
  }

  async function importBoard(file) {
    if (!file || s.forced) return;
    if (!(await flush())) return;
    status(t('Importing board…'));
    try {
      const text = await file.text();
      let data;
      try { data = JSON.parse(text); } catch (_error) { throw new Error(t('This file is not a Story canvas export.')); }
      const {body} = await post({action: 'import', data});
      s.boards = body.boards || s.boards;
      s.boardId = body.board.id;
      drawBoardList();
      adopt(body, true);
      s.history = [];
      s.future = [];
      s.selection = new Set();
      s.link = null;
      s.conflict = null;
      fit();
      render();
      status(t('Board imported.'));
    } catch (error) {
      status(error.message, true);
    }
  }

  async function deleteBoard() {
    const button = node('story-canvas-delete');
    if (!s.boardId) return;
    // Two presses: the first asks, the second deletes.
    if (!button.dataset.armed) {
      button.dataset.armed = '1';
      button.textContent = t('Delete this canvas?');
      button.classList.add('btn-danger');
      globalThis.setTimeout(() => disarm(button), 4000);
      return;
    }
    disarm(button);
    if (!(await flush())) return;
    try {
      const {status: code, body} = await post({action: 'delete', board_id: s.boardId, revision: s.revision});
      if (code === 409) {
        status(t('Another window changed this canvas. It was not deleted.'), true);
        adopt(body, true);
        render();
        return;
      }
      s.boards = body.boards || [];
      s.trash = body.trash || [];
      s.boardId = s.boards[s.boards.length - 1]?.id || '';
      drawBoardList();
      await loadBoard(s.boardId);
      status(t('Canvas deleted.'));
    } catch (error) {
      status(error.message, true);
    }
  }

  async function restoreBoard(id) {
    if (!id || s.forced || !(await flush())) return;
    try {
      const {body} = await post({action: 'restore', board_id: id});
      s.trash = body.trash;
      s.boards = body.boards;
      s.boardId = body.board.id;
      node('story-canvas-trash').open = false;
      drawBoardList();
      await loadBoard(s.boardId);
      status(t('Canvas restored.'));
    } catch (error) {
      status(error.message, true);
    }
  }

  function showSlide(index) {
    const dialog = node('story-canvas-slides');
    if (!dialog.open || !s.work) return;
    const board = playerView(s.work);
    // Frames are inserted underneath the other cards; present in creation order.
    const frames = board.cards.filter(card => card.type === 'frame').reverse();
    if (!frames.length) { dialog.close(); return; }
    s.slide = Math.max(0, Math.min(frames.length - 1, index));
    const frame = frames[s.slide];
    const slide = node('story-canvas-slide');
    const scale = Math.min(slide.parentElement.clientWidth / frame.w, slide.parentElement.clientHeight / frame.h);
    Object.assign(slide.style, {width: frame.w + 'px', height: frame.h + 'px', transform: `scale(${scale})`});
    const cards = board.cards.filter(card => card.type !== 'frame' && card.x >= frame.x && card.y >= frame.y
      && card.x + card.w <= frame.x + frame.w && card.y + card.h <= frame.y + frame.h);
    const positioned = cards.map(card => ({...card, x: card.x - frame.x, y: card.y - frame.y}));
    slide.innerHTML = positioned.map(card => cardHtml(card, true)).join('')
      + `<svg class="sc-links" width="1" height="1" aria-hidden="true">${linksHtml({cards: positioned, links: board.links})}</svg>`;
    node('story-canvas-slide-name').textContent = `${s.slide + 1} / ${frames.length} · ${frame.title || t('Frame')}`;
    node('story-canvas-prev').disabled = s.slide === 0;
    node('story-canvas-next').disabled = s.slide === frames.length - 1;
  }

  function disarm(button) {
    delete button.dataset.armed;
    button.textContent = t('Delete');
    button.classList.remove('btn-danger');
  }

  async function exportBoard(format) {
    node('story-canvas-export').removeAttribute('open');
    if (!s.boardId) return;
    if (!(await flush())) return;
    const player = Boolean(s.forced || s.playerView || node('story-canvas-export-safe').checked);
    const language = globalThis.AtlasInterfaceLanguage?.language?.() || 'en';
    const params = new URLSearchParams({board: s.boardId, format, lang: language});
    if (player) params.set('player', '1');
    status(t('Exporting…'));
    try {
      const response = await s.fetch(`/api/worlds/${encodeURIComponent(s.worldId)}/export/story-canvas?${params}`);
      if (!response.ok) await answer(response);
      const blob = await response.blob();
      const href = globalThis.URL.createObjectURL(blob);
      try {
        const link = host.ownerDocument.createElement('a');
        link.href = href;
        link.download = fileName(s.work?.title, format, player);
        link.click?.();
      } finally {
        globalThis.setTimeout(() => globalThis.URL.revokeObjectURL?.(href), 1000);
      }
      status(player ? t('Exported without what players must not see.') : t('Exported.'));
    } catch (error) {
      status(error.message, true);
    }
  }

  /* ----------------------------------------------------------------- wiring */

  function wire(doc) {
    const on = (id, type, handler) => node(id).addEventListener(type, handler);
    on('story-canvas-close', 'click', () => { close(); });
    host.addEventListener('cancel', event => {
      event.preventDefault();
      if (s?.picker) closePicker();
      else if (s?.crop) node('story-canvas-cropper').hidden = true;
      else if (s?.selection.size || s?.link) {
        s.selection = new Set();
        s.link = null;
        render();
      } else close();
    });
    host.addEventListener('keydown', onKeyDown);
    host.addEventListener('keyup', onKeyUp);
    const stage = node('story-canvas-stage');
    stage.addEventListener('pointerdown', onPointerDown);
    stage.addEventListener('pointermove', onPointerMove);
    stage.addEventListener('pointerup', onPointerUp);
    stage.addEventListener('pointercancel', onPointerUp);
    stage.addEventListener('wheel', onWheel, {passive: false});
    stage.addEventListener('dblclick', onDoubleClick);
    stage.addEventListener('click', event => {
      if (event.target.closest('[data-sc-first]')) newBoard();
      else if (event.target.closest('[data-sc-first-import]')) node('story-canvas-import-file').click();
    });
    stage.addEventListener('keydown', event => {
      const cardNode = event.target.closest?.('[data-sc-card]');
      if (event.key === 'Enter' && cardNode && editable()) {
        s.selection = new Set([cardNode.dataset.scCard]);
        render();
        (node('story-canvas-card-text') || node('story-canvas-card-title'))?.focus();
        event.preventDefault();
      }
    });
    stage.addEventListener('focusin', event => {
      const cardNode = event.target.closest?.('[data-sc-card]');
      if (cardNode && !s.drag && !s.selection.has(cardNode.dataset.scCard) && editable()) {
        s.selection = new Set([cardNode.dataset.scCard]);
        s.link = null;
        drawInspector();
        for (const element of host.querySelectorAll('[data-sc-card]')) element.classList.toggle('is-selected', s.selection.has(element.dataset.scCard));
      }
    });
    on('story-canvas-map', 'click', onMinimapClick);
    const inspector = node('story-canvas-inspector');
    inspector.addEventListener('input', inspectorInput);
    inspector.addEventListener('change', inspectorChange);
    inspector.addEventListener('click', inspectorClick);
    inspector.addEventListener('focusout', () => { s.coalesce = ''; });
    for (const button of host.querySelectorAll('[data-sc-add]')) {
      button.addEventListener('click', () => {
        const kind = button.dataset.scAdd;
        if (!s.work) return;
        if (kind === 'note') {
          addCard({type: 'note', text: '', color: 'yellow'});
          node('story-canvas-card-text')?.focus();
        } else if (kind === 'entity' || kind === 'faction') openPicker(kind);
        else if (kind === 'map') openCropper();
        else if (kind === 'image') node('story-canvas-image-file').click();
        else if (kind === 'frame') addFrame();
      });
    }
    on('story-canvas-image-file', 'change', event => {
      const file = event.target.files?.[0];
      event.target.value = '';
      addPicture(file);
    });
    on('story-canvas-undo', 'click', () => step(true));
    on('story-canvas-redo', 'click', () => step(false));
    on('story-canvas-snap', 'click', event => {
      s.snap = !s.snap;
      event.currentTarget.setAttribute('aria-pressed', String(s.snap));
    });
    on('story-canvas-minimap', 'click', event => {
      s.minimap = !s.minimap;
      event.currentTarget.setAttribute('aria-pressed', String(s.minimap));
      drawMinimap();
    });
    on('story-canvas-zoom-in', 'click', () => zoomAt(1.2, ...stageMiddle()));
    on('story-canvas-zoom-out', 'click', () => zoomAt(1 / 1.2, ...stageMiddle()));
    on('story-canvas-fit', 'click', () => fit());
    on('story-canvas-player', 'click', () => {
      s.playerView = !s.playerView;
      s.selection = new Set();
      s.link = null;
      render();
      status(s.playerView ? t('Player view: what the players see. Nothing can be changed here.') : '');
    });
    on('story-canvas-board', 'change', async event => {
      const id = event.target.value;
      if (!(await flush())) {
        event.target.value = s.boardId;
        return;
      }
      s.boardId = id;
      try { await loadBoard(id); } catch (error) { status(error.message, true); }
    });
    on('story-canvas-name', 'input', event => {
      const value = event.target.value;
      change(work => { work.title = value; }, {coalesce: 'board-title', inspector: false});
      const option = node('story-canvas-board').selectedOptions[0];
      if (option) option.textContent = value;
    });
    on('story-canvas-new', 'click', () => newBoard());
    on('story-canvas-import', 'click', () => node('story-canvas-import-file').click());
    on('story-canvas-import-file', 'change', event => {
      const file = event.target.files?.[0];
      event.target.value = '';
      importBoard(file);
    });
    on('story-canvas-copy', 'click', () => newBoard(s.boardId));
    on('story-canvas-restore', 'click', event => restoreBoard(event.target.closest('[data-restore]')?.dataset.restore));
    const slides = node('story-canvas-slides');
    on('story-canvas-present', 'click', () => {
      slides.showModal();
      showSlide(0);
      node('story-canvas-end').focus();
    });
    on('story-canvas-prev', 'click', () => showSlide(s.slide - 1));
    on('story-canvas-next', 'click', () => showSlide(s.slide + 1));
    on('story-canvas-end', 'click', () => slides.close());
    slides.addEventListener('cancel', event => event.stopPropagation());
    slides.addEventListener('close', () => node('story-canvas-present').focus());
    slides.addEventListener('keydown', event => {
      event.stopPropagation();
      if (['ArrowLeft', 'ArrowRight'].includes(event.key)) {
        event.preventDefault();
        showSlide(s.slide + (event.key === 'ArrowLeft' ? -1 : 1));
      }
    });
    doc.defaultView?.addEventListener('resize', () => { if (slides.open) showSlide(s.slide); });
    on('story-canvas-delete', 'click', () => deleteBoard());
    for (const button of host.querySelectorAll('[data-sc-export]')) {
      button.addEventListener('click', () => exportBoard(button.dataset.scExport));
    }
    on('story-canvas-picker-close', 'click', closePicker);
    let searchTimer = 0;
    on('story-canvas-search', 'input', () => {
      globalThis.clearTimeout(searchTimer);
      searchTimer = globalThis.setTimeout(runSearch, 180);
    });
    on('story-canvas-filter', 'change', runSearch);
    on('story-canvas-results', 'click', event => {
      const index = event.target.closest('[data-sc-result]')?.dataset.scResult;
      if (index !== undefined && s.picker?.rows?.[index]) pickResult(s.picker.rows[index]);
    });
    on('story-canvas-own-faction', 'click', () => {
      closePicker();
      addCard({type: 'faction', title: t('New faction'), text: '', color: 'slate'});
      node('story-canvas-card-title')?.focus();
      node('story-canvas-card-title')?.select();
    });
    on('story-canvas-cropper-close', 'click', () => {
      node('story-canvas-cropper').hidden = true;
      s.crop = null;
    });
    on('story-canvas-crop-map', 'change', showCropImage);
    on('story-canvas-crop-frame', 'pointerdown', cropPointer);
    on('story-canvas-crop-place', 'click', () => placeCrop(false));
    on('story-canvas-crop-whole', 'click', () => placeCrop(true));
    doc.defaultView?.addEventListener('resize', () => { if (host.open) applyView(); });
  }

  /* ------------------------------------------------------------ open/close */

  async function close() {
    if (!host?.open) return;
    await flush();
    host.close();
    s?.opener?.focus?.({preventScroll: true});
  }

  /* Opens the canvases of a world: { document, worldId, fetch?, from
     ('play' or 'write'), player (a campaign's player mode), openEntry? }. */
  async function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    if (s && s.worldId !== String(options.worldId)) await flush();
    if (!s || s.worldId !== String(options.worldId) || s.forced !== Boolean(options.player)) {
      s = {worldId: String(options.worldId), fetch: options.fetch || ((...args) => globalThis.fetch(...args)),
        forced: Boolean(options.player), playerView: false, boards: [], maps: [], boardId: '', base: null, work: null,
        refs: {}, files: {}, revision: 0, view: {x: 0, y: 0, zoom: 1}, selection: new Set(), link: null,
        history: [], future: [], coalesce: '', saveTimer: 0, queue: Promise.resolve(), conflict: null,
        snap: true, minimap: false, pointers: new Map(), drag: null, space: false, picker: null, crop: null};
    }
    s.openEntry = options.openEntry || null;
    s.opener = doc.activeElement;
    node('story-canvas-eyebrow').textContent = options.from === 'write' ? t('Write') : t('Play');
    if (!host.open) host.showModal();
    status(t('Opening…'));
    try {
      await loadList();
      // The palette's world search opens the board it found.
      if (options.board && s.boards.some(board => board.id === String(options.board))) s.boardId = String(options.board);
      if (!s.boards.some(board => board.id === s.boardId)) {
        s.boardId = [...s.boards].sort((a, b) => (b.updated || 0) - (a.updated || 0))[0]?.id || '';
      }
      drawBoardList();
      await loadBoard(s.boardId);
      if (options.card) focusCard(String(options.card));
      status(s.forced ? t('Player view: what the players see. Nothing can be changed here.') : '');
    } catch (error) {
      render();
      status(error.message, true);
    }
    node('story-canvas-stage').focus({preventScroll: true});
    return host;
  }

  return {open, close, markdown, playerView, rebase, stringPath, edgePoint, cropStyle, fileName};
}));
