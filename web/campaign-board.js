/* The campaign board: where a game master plans sessions and arcs.

   Lanes of cards ("Ideas", "Next session", "In play", "Done", renamed and
   added to at will) for sessions, scenes, quests and hooks, people and
   threats. A card keeps notes, a campaign day, links to things in the world
   (places, story pins, realms, regiments and fleets, journeys, Chronicle
   events, manuscript scenes) that open where they live, and whether the
   players are shown it. Cards are dragged between and within lanes, or
   moved from the keyboard (Alt with an arrow key) or the card's buttons.

   The board is saved whole inside the campaign (world/campaign_board.py),
   naming the revision it was read at. When another window saved first the
   answer is 409 with the board as it stands; this change is put back on top
   of it (card by card, lane by lane) and saved again, or, when both changed
   the same card, left unsaved with a plain message.

   It takes the map's place in the campaign stage while it is open. In
   player mode it shows only the cards shown to players, without their
   links, and nothing can be changed. */
(function attachAtlasCampaignBoard(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignBoard = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignBoardModule() {
  'use strict';

  const CARD_KINDS = [['session', 'Session'], ['scene', 'Scene'], ['quest', 'Quest or hook'], ['npc', 'Person'], ['threat', 'Threat']];
  const LINK_KINDS = [['place', 'Place'], ['pin', 'Story pin'], ['realm', 'Realm'], ['force', 'Regiment or fleet'],
    ['journey', 'Journey'], ['event', 'Chronicle event'], ['scene', 'Manuscript scene']];
  const MAX_LANES = 12, MAX_CARDS = 400, MAX_LINKS = 24;
  // A progress clock's sizes (world/campaign_board.py CLOCK_SEGMENTS).
  const CLOCK_SEGMENTS = [4, 6, 8, 12];
  // What in the world may move a clock as the campaign's days pass
  // (world/living_world.py), and how often a war moves one.
  const CLOCK_DRIVERS = [['', 'Only by hand or at a session’s end'], ['war', 'While a realm is at war'],
    ['famine', 'At each bad harvest in a realm']];
  const WAR_EVERY = [7, 14, 30];
  const SVG_NS = 'http://www.w3.org/2000/svg';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const kindLabel = (rows, key) => t((rows.find(row => row[0] === key) || [key, key])[1]);
  const clone = value => JSON.parse(JSON.stringify(value));
  // A lane's name: a first lane the game master has not renamed is said in
  // the reader's language, from the message the server sent with it.
  const laneTitle = lane => globalThis.AtlasInterfaceLanguage?.say(lane?.i18n?.title, lane?.title) ?? lane?.title;

  /* The board as it is saved: the dates the server adds on reading left out. */
  function stored(board) {
    const value = clone(board || {lanes: [], cards: []});
    value.cards = (value.cards || []).map(({date_label: _date, ...card}) => card);
    return value;
  }

  /* A progress clock drawn as a pie of segments, the filled ones inked. */
  function clockPie(clock, size = 30) {
    const segments = Number(clock?.segments) || 0, filled = Number(clock?.filled) || 0;
    if (!segments) return '';
    const r = size / 2 - 1.5, c = size / 2;
    const point = turn => [c + r * Math.sin(turn * 2 * Math.PI), c - r * Math.cos(turn * 2 * Math.PI)];
    const slices = Array.from({length: segments}, (_, index) => {
      const [x0, y0] = point(index / segments), [x1, y1] = point((index + 1) / segments);
      return `<path d="M${c} ${c} L${x0.toFixed(2)} ${y0.toFixed(2)} A${r} ${r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)} Z"
        class="${index < filled ? 'is-filled' : ''}"/>`;
    }).join('');
    return `<svg class="campaign-board-clock-pie" xmlns="${SVG_NS}" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" aria-hidden="true">${slices}</svg>`;
  }

  /* The board's cards lane by lane, in each lane's order. */
  function byLane(board) {
    const lanes = new Map(board.lanes.map(lane => [lane.id, []]));
    for (const card of board.cards) (lanes.get(card.lane) || lanes.get(board.lanes[0]?.id))?.push(card);
    return lanes;
  }

  function flatten(board, lanes) {
    board.cards = board.lanes.flatMap(lane => lanes.get(lane.id) || []);
    return board;
  }

  /* Put a card into a lane at a place in it (the end when index is past it). */
  function moveCard(board, cardId, laneId, index) {
    const next = clone(board);
    const card = next.cards.find(row => row.id === cardId);
    if (!card || !next.lanes.some(lane => lane.id === laneId)) return null;
    const lanes = byLane(next);
    for (const rows of lanes.values()) {
      const at = rows.indexOf(card);
      if (at >= 0) rows.splice(at, 1);
    }
    card.lane = laneId;
    const target = lanes.get(laneId);
    target.splice(Math.max(0, Math.min(target.length, index)), 0, card);
    return flatten(next, lanes);
  }

  /* A board as records keyed by id, with each card's place in its lane, so
     two windows' changes merge card by card rather than as two lists. */
  function keyed(board) {
    const cards = {};
    for (const rows of byLane(board).values()) rows.forEach((card, at) => { cards[card.id] = {...card, at}; });
    return {lanes: Object.fromEntries(board.lanes.map((lane, at) => [lane.id, {...lane, at}])), cards};
  }

  function unkeyed(map) {
    const lanes = Object.values(map.lanes || {}).sort((a, b) => a.at - b.at).map(({at: _at, ...lane}) => lane);
    const order = new Map(lanes.map((lane, index) => [lane.id, index]));
    const cards = Object.values(map.cards || {})
      .sort((a, b) => (order.get(a.lane) ?? -1) - (order.get(b.lane) ?? -1) || a.at - b.at || String(a.id).localeCompare(String(b.id)))
      .map(({at: _at, ...card}) => card);
    return {lanes, cards};
  }

  /* This window's change (base -> mine) on top of what was saved since
     (theirs), or null when both changed the same thing differently. */
  function rebase(base, mine, theirs, merge = globalThis.AtlasHelpers?.mergeEdits) {
    if (typeof merge !== 'function') return null;
    const conflicts = [];
    const merged = merge(keyed(stored(base)), keyed(stored(mine)), keyed(stored(theirs)), conflicts);
    return conflicts.length ? null : unkeyed(merged);
  }

  /* A card's words without its "> [!secret]" quotes, which players never get
     (world/lore_scope.py split_secrets reads the same lines). */
  function withoutSecrets(text) {
    let secret = false;
    return String(text || '').split('\n').filter(line => {
      if (/^[ \t]*>[ \t]*\[!secret\]/i.test(line)) secret = true;
      else if (!/^\s*>/.test(line)) secret = false;
      return !secret;
    }).join('\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  /* What player mode shows: the lanes, and only the cards shown to players,
     without their links or the secrets in their notes. */
  function playerView(board) {
    return {lanes: clone(board?.lanes || []),
      cards: (board?.cards || []).filter(card => card.player_visible)
        .map(({links: _links, ...card}) => clone({...card, body: withoutSecrets(card.body)}))};
  }

  function create({document: doc, state, campaign, escapeHtml, requestConfirmation, fetch: request, open = {}}) {
    const node = id => doc.getElementById(id);
    let mounted = false, editing = null, drag = null, opener = null, queue = Promise.resolve();
    let linkRows = [], linkSearch = 0;
    const active = () => campaign.active();
    const playerMode = () => Boolean(state.campaignPlayerMode);
    const isOpen = () => Boolean(node('campaign-board') && !node('campaign-board').classList.contains('hidden'));

    function status(text, isError = false) {
      const line = node('campaign-board-status');
      if (!line) return;
      line.textContent = text || '';
      line.classList.toggle('is-error', Boolean(isError));
    }

    function shown() {
      const current = active();
      if (!current?.board) return null;
      return playerMode() ? playerView(current.board) : current.board;
    }

    /* Save one change to the board. Changes go one at a time, each from the
       board the last one left, and a save another window overtook is put
       back on top of what it saved. */
    function change(mutate, done) {
      const run = async () => {
        const current = active();
        if (!current || playerMode()) return false;
        const base = stored(current.board);
        const mine = mutate(clone(base));
        if (!mine) return false;
        let attempt = {board: mine, revision: current.board_revision};
        for (let tries = 0; tries < 4; tries += 1) {
          try {
            await campaign.command({action: 'save_board', campaign_id: current.id, board: attempt.board, revision: attempt.revision});
            if (done) status(done);
            return true;
          } catch (error) {
            if (error.status !== 409 || !error.conflict?.board) { status(error.message, true); return false; }
            const merged = rebase(base, mine, error.conflict.board);
            if (!merged) {
              await campaign.load({force: true}).catch(() => {});
              status(t('Not saved: this card was changed in another window since this one read the board. The board now shows the saved version; make your change again.'), true);
              return false;
            }
            attempt = {board: merged, revision: error.conflict.revision};
          }
        }
        status(t('Not saved: the board kept changing in another window while this was saving. Try again.'), true);
        return false;
      };
      queue = queue.then(run, run);
      globalThis.CartoVoxClose?.follow('campaign-board', 'Board in Campaign', queue);
      return queue;
    }

    const newId = prefix => `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;

    function mount() {
      if (mounted) return;
      if (!node('campaign-board') || !node('campaign-board-open')) return;
      mounted = true;
      wire();
    }

    function setOpen(next, {focus = true} = {}) {
      const panel = node('campaign-board');
      if (!panel) return;
      if (next && !isOpen()) opener = doc.activeElement;
      panel.classList.toggle('hidden', !next);
      node('campaign-workspace')?.classList.toggle('campaign-board-open', Boolean(next));
      node('campaign-board-open')?.setAttribute('aria-expanded', String(Boolean(next)));
      if (!next) {
        editing = null;
        if (focus) (opener?.isConnected ? opener : node('campaign-board-open'))?.focus?.();
        opener = null;
        return;
      }
      render();
      if (focus) node('campaign-board-heading')?.focus?.();
    }

    /* The session secrets that are about a card (world/campaign.py
       ``card_id``), each with its session's number: the game master's own. */
    function cardSecrets(card) {
      return (active()?.sessions || []).flatMap(session => (session.secrets || [])
        .filter(row => row.card_id === card.id).map(row => ({...row, session: session.number})));
    }

    function cardMarkup(card, author) {
      const links = card.links?.length || 0;
      const secrets = author ? cardSecrets(card).filter(row => !row.found).length : 0;
      const released = (card.links || []).filter(link => link.released).length;
      const facts = [kindLabel(CARD_KINDS, card.kind), card.date_label || (card.day == null ? '' : t('Day {day}', {day: card.day + 1}))].filter(Boolean);
      return `<li class="campaign-board-card is-${escapeHtml(card.kind)}${card.player_visible ? ' is-shown' : ' is-secret'}${editing === card.id ? ' is-editing' : ''}"
          data-card="${escapeHtml(card.id)}" data-ui-action="board-card" tabindex="0"${author ? ' draggable="true"' : ''}
          aria-label="${escapeHtml(card.title)}, ${escapeHtml(facts.join(', '))}${author ? `, ${card.player_visible ? t('shown to players') : t('GM only')}` : ''}">
        <span class="campaign-board-card-kind">${escapeHtml(facts.join(' · '))}</span>
        <strong>${escapeHtml(card.title)}</strong>
        ${card.clock ? `<span class="campaign-board-clock" aria-label="${escapeHtml(t('Clock: {filled} of {segments}', card.clock))}">
          ${clockPie(card.clock)}<span>${card.clock.filled}/${card.clock.segments}</span>
          ${author ? `<button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-clock-back" data-clock-tick="-1" data-clock-card="${escapeHtml(card.id)}"
              aria-label="${escapeHtml(t('Turn back the clock on {name}', {name: card.title}))}"${card.clock.filled <= 0 ? ' disabled' : ''}>−</button>
            <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-clock-on" data-clock-tick="1" data-clock-card="${escapeHtml(card.id)}"
              aria-label="${escapeHtml(t('Advance the clock on {name}', {name: card.title}))}"${card.clock.filled >= card.clock.segments ? ' disabled' : ''}>+</button>` : ''}
        </span>` : ''}
        ${author ? `<span class="campaign-board-card-meta">${card.player_visible ? t('Shown to players') : t('GM only')}${links ? ` · ${links === 1 ? t('1 link') : t('{count} links', {count: links})}` : ''}${secrets ? ` · ${secrets === 1 ? t('1 secret to find') : t('{count} secrets to find', {count: secrets})}` : ''}</span>
          ${released ? `<span class="campaign-board-card-meta is-released">${released === 1 ? t('A linked place was not found when the world was rebuilt')
            : t('{count} linked places were not found when the world was rebuilt', {count: released})}</span>` : ''}` : ''}
      </li>`;
    }

    function laneMarkup(lane, cards, author, index, count) {
      const title = laneTitle(lane);
      return `<section class="campaign-board-lane" data-lane="${escapeHtml(lane.id)}" role="listitem" aria-label="${escapeHtml(title)}">
        <header class="campaign-board-lane-head">
          ${author
            ? `<input class="campaign-board-lane-title" maxlength="60" value="${escapeHtml(title)}" data-lane-title="${escapeHtml(lane.id)}" aria-label="Lane name" data-i18n-attrs="aria-label">`
            : `<h3>${escapeHtml(title)}</h3>`}
          <span class="campaign-board-count" aria-label="${cards.length === 1 ? t('1 card') : t('{count} cards', {count: cards.length})}">${cards.length}</span>
        </header>
        <ol class="campaign-board-cards" data-lane-cards="${escapeHtml(lane.id)}">${cards.map(card => cardMarkup(card, author)).join('')}</ol>
        ${author ? `<div class="campaign-board-lane-foot">
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Create a planning card in this column." data-card-add="${escapeHtml(lane.id)}" data-ui-action="board-add-card" data-i18n="Add a card">Add a card</button>
          <details class="campaign-board-lane-menu"><summary class="btn btn-ghost btn-sm" data-i18n="Lane">Lane</summary>
            <div class="campaign-board-lane-options">
              <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-lane-left" data-lane-move="-1" data-lane-id="${escapeHtml(lane.id)}"${index === 0 ? ' disabled' : ''} data-i18n="Move lane left">Move lane left</button>
              <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-lane-right" data-lane-move="1" data-lane-id="${escapeHtml(lane.id)}"${index === count - 1 ? ' disabled' : ''} data-i18n="Move lane right">Move lane right</button>
              <button type="button" class="btn btn-danger btn-sm action-apart" data-ui-action="board-lane-remove" data-lane-remove="${escapeHtml(lane.id)}"${count === 1 ? ' disabled' : ''} data-i18n="Remove lane">Remove lane</button>
            </div></details>
        </div>` : ''}
      </section>`;
    }

    /* A link to a place a rebuild did not find stays on the card, saying
       what it pointed at; it opens nothing, since its number may belong to
       another place now. */
    function linkMarkup(link, index) {
      if (link.released) {
        return `<li class="campaign-board-link is-released">
        <span class="campaign-board-link-released">${escapeHtml(kindLabel(LINK_KINDS, link.kind))}: ${escapeHtml(link.label)}
          <small data-i18n="Not found when the world was rebuilt; the link is kept so you know what it was.">Not found when the world was rebuilt; the link is kept so you know what it was.</small></span>
        <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-link-remove" data-link-remove="${index}" aria-label="${escapeHtml(t('Remove the link to {name}', {name: link.label}))}" data-i18n="Remove">Remove</button>
      </li>`;
      }
      return `<li class="campaign-board-link">
        <button type="button" class="btn btn-ghost btn-sm campaign-board-link-open" data-ui-action="board-link-open" data-link-open="${index}"
                title="${escapeHtml(t('Open {name}', {name: link.label}))}">${escapeHtml(kindLabel(LINK_KINDS, link.kind))}: ${escapeHtml(link.label)}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-link-remove" data-link-remove="${index}" aria-label="${escapeHtml(t('Remove the link to {name}', {name: link.label}))}" data-i18n="Remove">Remove</button>
      </li>`;
    }

    /* What in the world moves a card's clock: a realm's war every so many
       days, or each bad harvest at the realm's markets. */
    function driverMarkup(clock) {
      const driver = clock.driver || null;
      const realms = state.campaignData?.realms || [];
      const kind = driver?.kind || '';
      const realm = kind ? `<label class="travel-field"><span data-i18n="Realm">Realm</span><select data-card-field="clock_driver_realm">
          ${realms.map(row => `<option value="${escapeHtml(row.key)}"${row.key === driver.realm ? ' selected' : ''}>${escapeHtml(row.name)}</option>`).join('')}</select></label>` : '';
      const every = kind === 'war' ? `<label class="travel-field"><span data-i18n="Every">Every</span><select data-card-field="clock_driver_every">
          ${WAR_EVERY.map(days => `<option value="${days}"${days === driver.every_days ? ' selected' : ''}>${escapeHtml(t('{count} days', {count: days}))}</option>`).join('')}</select></label>` : '';
      return `<div class="campaign-board-editor-row campaign-board-driver">
          <label class="travel-field"><span data-i18n="Moved by the world">Moved by the world</span><select data-card-field="clock_driver_kind">
            ${CLOCK_DRIVERS.map(([value, label]) => `<option value="${value}"${value === kind ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>
          ${realm}${every}</div>`;
    }

    function secretsMarkup(card) {
      const rows = cardSecrets(card);
      return `<section class="campaign-board-links" aria-label="${escapeHtml(t('Secrets and clues about this card'))}">
          <span class="eyebrow">${escapeHtml(t('Secrets and clues'))}</span>
          ${rows.length ? `<ul>${rows.map(row => `<li class="${row.found ? 'is-found' : ''}">${escapeHtml(row.text)}
            <span class="campaign-board-card-meta">${escapeHtml(t('Session {number}', {number: row.session}))} · ${escapeHtml(row.found ? t('found') : t('not found yet'))}</span></li>`).join('')}</ul>`
            : `<p class="side-note" data-keep-note>${escapeHtml(t('No session secret is about this card yet: choose it beside a secret in a session’s Prep.'))}</p>`}
        </section>`;
    }

    function editorMarkup(card, current, author) {
      if (!author) {
        return `<div class="campaign-board-editor-head"><strong>${escapeHtml(card.title)}</strong>
            <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-done" data-card-done data-i18n="Done">Done</button></div>
          <p class="side-note" data-keep-note>${escapeHtml([kindLabel(CARD_KINDS, card.kind), card.date_label || '',
            card.clock ? t('Clock: {filled} of {segments}', card.clock) : ''].filter(Boolean).join(' · '))}</p>
          <p class="campaign-board-body-text">${escapeHtml(card.body || '')}</p>`;
      }
      const board = current.board;
      const lanes = byLane(board);
      const laneIndex = board.lanes.findIndex(lane => lane.id === card.lane);
      const position = (lanes.get(card.lane) || []).findIndex(row => row.id === card.id);
      const inLane = (lanes.get(card.lane) || []).length;
      return `<div class="campaign-board-editor-head"><strong data-i18n="Card">Card</strong>
          <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-done" data-card-done data-i18n="Done">Done</button></div>
        <label class="travel-field"><span data-i18n="Title">Title</span>
          <input maxlength="160" value="${escapeHtml(card.title)}" data-card-field="title"></label>
        <div class="campaign-board-editor-row">
          <label class="travel-field"><span data-i18n="Kind">Kind</span><select data-card-field="kind">${CARD_KINDS.map(([value, label]) =>
            `<option value="${value}"${value === card.kind ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>
          <label class="travel-field"><span data-i18n="Lane">Lane</span><select data-card-field="lane">${board.lanes.map(lane =>
            `<option value="${escapeHtml(lane.id)}"${lane.id === card.lane ? ' selected' : ''}>${escapeHtml(laneTitle(lane))}</option>`).join('')}</select></label>
        </div>
        <div class="campaign-board-editor-row">
          <label class="travel-field"><span data-i18n="Campaign day">Campaign day</span>
            <input type="number" min="1" max="1000001" step="1" value="${card.day == null ? '' : card.day + 1}" data-card-field="day" placeholder="No date" data-i18n-attrs="placeholder"></label>
          <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-today" data-card-today data-i18n="Today">Today</button>
        </div>
        <p class="side-note" data-keep-note data-card-date>${escapeHtml(card.date_label || t('No date yet.'))}</p>
        <label class="campaign-table-line"><input type="checkbox" data-card-field="player_visible"${card.player_visible ? ' checked' : ''}> <span data-i18n="Players see this card">Players see this card</span></label>
        <div class="campaign-board-editor-row">
          <label class="travel-field"><span data-i18n="Progress clock">Progress clock</span><select data-card-field="clock_segments">
            <option value=""${card.clock ? '' : ' selected'}>${escapeHtml(t('None'))}</option>${CLOCK_SEGMENTS.map(count =>
              `<option value="${count}"${card.clock?.segments === count ? ' selected' : ''}>${escapeHtml(t('{count} segments', {count}))}</option>`).join('')}</select></label>
        </div>
        ${card.clock ? `<label class="campaign-table-line"><input type="checkbox" data-card-field="clock_session_end"${card.clock.session_end ? ' checked' : ''}>
          <span data-i18n="Tick at the end of each session">Tick at the end of each session</span></label>
          ${driverMarkup(card.clock)}` : ''}
        <label class="travel-field"><span data-i18n="Notes">Notes</span>
          <textarea rows="7" maxlength="8000" data-card-field="body" placeholder="Plain text or Markdown. Players read it only if they see the card." data-i18n-attrs="placeholder">${escapeHtml(card.body || '')}</textarea></label>
        ${secretsMarkup(card)}
        <section class="campaign-board-links" aria-label="Linked things" data-i18n-attrs="aria-label">
          <span class="eyebrow" data-i18n="Linked">Linked</span>
          ${card.links?.length ? `<ul>${card.links.map(linkMarkup).join('')}</ul>` : '<p class="side-note" data-keep-note data-i18n="Nothing linked yet.">Nothing linked yet.</p>'}
          <div class="campaign-board-editor-row">
            <select data-link-kind aria-label="Kind of thing to link" data-i18n-attrs="aria-label">${LINK_KINDS.map(([value, label]) =>
              `<option value="${value}">${escapeHtml(t(label))}</option>`).join('')}</select>
            <input type="search" data-link-search placeholder="Find by name" aria-label="Find a thing to link"${(card.links?.length || 0) < MAX_LINKS ? '' : ' disabled'} data-i18n-attrs="placeholder aria-label">
          </div>
          <ul class="campaign-board-link-results" data-link-results></ul>
        </section>
        <div class="campaign-board-editor-moves" role="group" aria-label="Move the card" data-i18n-attrs="aria-label">
          <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-up" data-card-move="up"${position <= 0 ? ' disabled' : ''} data-i18n="Move up">Move up</button>
          <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-down" data-card-move="down"${position >= inLane - 1 ? ' disabled' : ''} data-i18n="Move down">Move down</button>
          <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-left" data-card-move="left"${laneIndex <= 0 ? ' disabled' : ''} data-i18n="Previous lane">Previous lane</button>
          <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-right" data-card-move="right"${laneIndex >= board.lanes.length - 1 ? ' disabled' : ''} data-i18n="Next lane">Next lane</button>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-card-delete" data-card-delete data-i18n="Delete this card">Delete this card</button>`;
    }

    function render() {
      if (!mounted) mount();
      if (!mounted) return;
      const current = active();
      const author = !playerMode();
      const openButton = node('campaign-board-open');
      if (openButton) openButton.disabled = !current;
      if (!current && isOpen()) setOpen(false, {focus: false});
      for (const id of ['campaign-board-add-lane', 'campaign-board-download']) {
        const control = node(id);
        if (control) { control.hidden = !author; control.disabled = !current; }
      }
      if (!isOpen() || !current) return;
      const board = shown();
      const lanes = byLane(board);
      const focused = doc.activeElement?.closest?.('[data-card]')?.dataset.card;
      const typing = doc.activeElement?.closest?.('#campaign-board-lanes') && doc.activeElement.matches('input');
      if (!typing) {
        node('campaign-board-lanes').innerHTML = board.lanes.map((lane, index) =>
          laneMarkup(lane, lanes.get(lane.id) || [], author, index, board.lanes.length)).join('');
        if (focused) node('campaign-board-lanes').querySelector(`[data-card="${CSS.escape(focused)}"]`)?.focus();
      }
      node('campaign-board-hint').hidden = !author;
      node('campaign-board-empty').hidden = board.cards.length > 0;
      node('campaign-board-empty').textContent = author
        ? t('No cards yet. Add a card to a lane: a session to run, a scene, a hook, a person or a threat.')
        : t('The game master has not shared any plans yet.');
      renderEditor(current, author);
    }

    function renderEditor(current, author) {
      const editor = node('campaign-board-editor');
      const card = (author ? current.board : playerView(current.board)).cards.find(row => row.id === editing);
      editor.parentElement?.classList.toggle('editor-open', Boolean(card));
      if (!card) { editing = null; editor.classList.add('hidden'); editor.innerHTML = ''; return; }
      // A save while a field is being typed in would wipe it; the editor
      // catches up when the field is left (its change saves it).
      const field = doc.activeElement?.closest?.('#campaign-board-editor') && doc.activeElement.matches('input:not([type=checkbox]), textarea');
      if (field && editor.dataset.card === card.id) return;
      editor.dataset.card = card.id;
      editor.innerHTML = editorMarkup(card, current, author);
      editor.classList.remove('hidden');
      editor.setAttribute('aria-label', t('Card: {title}', {title: card.title}));
    }

    function openCard(cardId, focusEditor = true) {
      editing = cardId;
      render();
      // On a narrower screen the editor opens under the lanes: bring it into sight.
      const editor = node('campaign-board-editor');
      editor?.scrollIntoView?.({block: 'nearest'});
      if (focusEditor) (editor?.querySelector('[data-card-field="title"]') || editor?.querySelector('[data-card-done]'))?.focus();
    }

    function editCard(cardId, edit, done) {
      return change(board => {
        const card = board.cards.find(row => row.id === cardId);
        if (!card) return null;
        edit(card, board);
        return board;
      }, done);
    }

    function moveBy(cardId, direction) {
      const board = stored(active()?.board);
      const card = board.cards.find(row => row.id === cardId);
      if (!card) return null;
      const lanes = byLane(board);
      const laneIndex = board.lanes.findIndex(lane => lane.id === card.lane);
      const at = lanes.get(card.lane).indexOf(card);
      let lane = card.lane, index = at;
      if (direction === 'up') index = at - 1;
      else if (direction === 'down') index = at + 1;
      else {
        const next = board.lanes[laneIndex + (direction === 'left' ? -1 : 1)];
        if (!next) return null;
        lane = next.id;
        index = Math.min(at, lanes.get(lane).length);
      }
      if (index < 0 || (lane === card.lane && index >= lanes.get(lane).length)) return null;
      const title = laneTitle(board.lanes.find(row => row.id === lane));
      return change(current => moveCard(current, cardId, lane, index),
        lane === card.lane ? (direction === 'up' ? t('{card} moved up in {lane}.', {card: card.title, lane: title})
          : t('{card} moved down in {lane}.', {card: card.title, lane: title}))
          : t('{card} moved to {lane}.', {card: card.title, lane: title}));
    }

    /* Things a card can link to, by kind, matching what was typed. */
    async function linkCandidates(kind, query) {
      const needle = query.trim().toLocaleLowerCase();
      const matches = text => !needle || String(text || '').toLocaleLowerCase().includes(needle);
      const worldId = state.activeWorldId;
      const json = async path => {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/${path}`);
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('The world could not be read'));
        return result;
      };
      if (kind === 'place') {
        if (!needle) return [];
        const result = await json(`gazetteer?q=${encodeURIComponent(query.trim())}&limit=12`);
        return (result.entries || []).map(row => ({kind, id: row.id, label: row.name, detail: row.kind_label}));
      }
      if (kind === 'pin') {
        return (state.loreMapData?.features || []).filter(row => (row.category === 'story_pins' || row.category === 'wonders') && matches(row.name))
          .map(row => ({kind, id: row.id, label: row.name, detail: row.kind || t('Story pin')}));
      }
      if (kind === 'realm') {
        return (state.campaignData?.realms || []).filter(row => matches(row.name)).map(row => ({kind, id: row.key, label: row.name, detail: t('Realm')}));
      }
      if (kind === 'force') {
        return (state.campaignData?.military_sources || []).filter(row => matches(row.name))
          .map(row => ({kind, id: row.id, label: row.name, detail: [row.kind === 'fleet' ? t('Fleet') : t('Regiment'), row.realm_name].filter(Boolean).join(' · ')}));
      }
      if (kind === 'journey') {
        return (active()?.tracks || []).filter(row => matches(row.title)).map(row => ({kind, id: row.id, label: row.title, detail: t('Journey')}));
      }
      if (kind === 'event') {
        const result = await json('historical-map');
        return (result.branches || []).flatMap(branch => (branch.eras || []).flatMap(era => (era.events || [])
          .filter(event => matches(event.title))
          .map(event => ({kind, id: event.id, branch: branch.id, label: event.title,
            detail: [era.title || era.name, branch.id === 'canon' ? '' : branch.title || branch.name || branch.id].filter(Boolean).join(' · ')}))));
      }
      if (kind === 'scene') {
        const result = await json('manuscript');
        return (result.books || []).flatMap(book => (book.chapters || []).flatMap(chapter => (chapter.scenes || []).map((scene, index) => ({
          kind, id: scene.id, book: book.id, chapter: chapter.file,
          label: scene.title || t('{chapter}, scene {number}', {chapter: chapter.title || chapter.file, number: index + 1}),
          detail: `${book.title} · ${chapter.title || chapter.file}`,
        })))).filter(row => matches(`${row.label} ${row.detail}`));
      }
      return [];
    }

    async function searchLinks() {
      const editor = node('campaign-board-editor');
      const list = editor?.querySelector('[data-link-results]');
      if (!list) return;
      const kind = editor.querySelector('[data-link-kind]').value;
      const query = editor.querySelector('[data-link-search]').value;
      const ticket = ++linkSearch;
      let rows;
      try { rows = await linkCandidates(kind, query); } catch (error) { if (ticket === linkSearch) status(error.message, true); return; }
      if (ticket !== linkSearch) return;
      const card = active()?.board?.cards?.find(row => row.id === editing);
      // A released link's number may be another place's now: that place can still be linked.
      const have = new Set((card?.links || []).filter(link => !link.released)
        .map(link => `${link.kind}|${link.id}|${link.book || ''}|${link.chapter || ''}`));
      linkRows = rows.filter(row => !have.has(`${row.kind}|${row.id}|${row.book || ''}|${row.chapter || ''}`)).slice(0, 12);
      list.innerHTML = linkRows.length ? linkRows.map((row, index) => `<li><button type="button" class="btn btn-ghost btn-sm" data-ui-action="board-link-pick" data-link-pick="${index}">
          <strong>${escapeHtml(row.label)}</strong>${row.detail ? `<small>${escapeHtml(row.detail)}</small>` : ''}</button></li>`).join('')
        : `<li class="side-note" data-keep-note>${escapeHtml(kind === 'place' && !query.trim() ? t('Type a name to find a place.') : t('Nothing found.'))}</li>`;
    }

    /* Open a linked thing where it lives: a dossier, the map, the
       Chronicle or the manuscript. */
    async function openLink(link) {
      try {
        if (link.kind === 'place' || link.kind === 'realm') {
          await open.gazetteer?.(link.kind === 'realm' ? `realms:${link.id}` : link.id);
        } else if (link.kind === 'pin') {
          const feature = (state.loreMapData?.features || []).find(row => row.id === link.id);
          if (!feature) throw new Error(t('{name} is no longer on the map.', {name: link.label}));
          await open.map?.(feature.lat, feature.lon, feature.name);
          open.loreFeature?.(feature.id);
        } else if (link.kind === 'force') {
          const row = (state.campaignData?.military_sources || []).find(item => item.id === link.id);
          if (!row?.position) throw new Error(t('{name} has no saved station on the map.', {name: link.label}));
          await open.map?.(row.position.lat, row.position.lon, row.name);
        } else if (link.kind === 'journey') {
          const toggle = node('campaign-tracks')?.querySelector(`[data-campaign-track-visible="${CSS.escape(link.id)}"]`);
          if (!toggle) throw new Error(t("{name} is no longer one of this campaign's journeys.", {name: link.label}));
          setOpen(false, {focus: false});
          const row = toggle.closest('.campaign-link-row');
          row?.scrollIntoView?.({block: 'center'});
          toggle.focus();
        } else if (link.kind === 'event') {
          await open.chronicleEvent?.(link.id, link.branch || 'canon');
        } else if (link.kind === 'scene') {
          await open.scene?.({book: link.book, chapter: link.chapter, scene: link.id});
        }
      } catch (error) {
        status(error.message, true);
      }
    }

    function dropIndex(list, clientY) {
      const cards = [...list.querySelectorAll('[data-card]')].filter(card => card.dataset.card !== drag?.id);
      const at = cards.findIndex(card => {
        const box = card.getBoundingClientRect();
        return clientY < box.top + box.height / 2;
      });
      return {index: at < 0 ? cards.length : at, before: at < 0 ? null : cards[at]};
    }

    function clearDropMarks() {
      node('campaign-board-lanes')?.querySelectorAll('.is-drop-before, .is-drop-target').forEach(element =>
        element.classList.remove('is-drop-before', 'is-drop-target'));
    }

    function wire() {
      const lanesHost = node('campaign-board-lanes'), editor = node('campaign-board-editor');
      node('campaign-board-open').addEventListener('click', () => setOpen(!isOpen()));
      node('campaign-board-close').addEventListener('click', () => setOpen(false));
      node('campaign-board').addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        if (event.target.closest?.('.campaign-board-lane-menu[open]')) return;
        event.preventDefault();
        if (editing) { const id = editing; editing = null; render(); lanesHost.querySelector(`[data-card="${CSS.escape(id)}"]`)?.focus(); return; }
        setOpen(false);
      });
      node('campaign-board-add-lane').addEventListener('click', () => {
        const board = active()?.board;
        if (!board) return;
        if (board.lanes.length >= MAX_LANES) { status(t('A board holds at most {count} lanes.', {count: MAX_LANES}), true); return; }
        change(next => { next.lanes.push({id: newId('lane'), title: t('New lane')}); return next; },
          t('Lane added. Name it in its heading.'));
      });
      node('campaign-board-download').addEventListener('click', async () => {
        const current = active();
        if (!current || !state.activeWorldId) return;
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/export/campaign-board?campaign=${encodeURIComponent(current.id)}`);
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.error || t('The board could not be exported.'));
          }
          const blob = await response.blob();
          const Helpers = globalThis.AtlasHelpers;
          Helpers.saveBlob(blob, `${Helpers.safeFilename(current.name || 'Campaign')}-board.md`, {document: doc});
          status(t('Board downloaded as Markdown: every card, including the ones kept from the players.'));
        } catch (error) { status(error.message, true); }
      });

      lanesHost.addEventListener('click', async event => {
        const tick = event.target.closest('[data-clock-tick]');
        if (tick) {
          const step = Number(tick.dataset.clockTick);
          const name = active()?.board?.cards.find(row => row.id === tick.dataset.clockCard)?.title || t('The card');
          editCard(tick.dataset.clockCard, card => {
            if (!card.clock) return;
            card.clock.filled = Math.max(0, Math.min(card.clock.segments, card.clock.filled + step));
          }, step > 0 ? t('The clock on {name} moves on.', {name}) : t('The clock on {name} turns back.', {name}));
          return;
        }
        const add = event.target.closest('[data-card-add]');
        if (add) {
          const board = active()?.board;
          if (!board) return;
          if (board.cards.length >= MAX_CARDS) { status(t('A board holds at most {count} cards.', {count: MAX_CARDS}), true); return; }
          const id = newId('card'), lane = add.dataset.cardAdd;
          const saved = await change(next => {
            const lanes = byLane(next);
            lanes.get(lane)?.push({id, lane, kind: 'scene', title: t('New card'), body: '', day: null, player_visible: false, links: []});
            return flatten(next, lanes);
          }, t('Card added. Only you see it until you tick Players see this card.'));
          if (saved) openCard(id);
          return;
        }
        const move = event.target.closest('[data-lane-move]');
        if (move) {
          const laneId = move.dataset.laneId, step = Number(move.dataset.laneMove);
          change(next => {
            const at = next.lanes.findIndex(lane => lane.id === laneId), to = at + step;
            if (at < 0 || to < 0 || to >= next.lanes.length) return null;
            const [lane] = next.lanes.splice(at, 1);
            next.lanes.splice(to, 0, lane);
            return flatten(next, byLane(next));
          }, t('Lane moved.'));
          return;
        }
        const remove = event.target.closest('[data-lane-remove]');
        if (remove) {
          const board = active()?.board;
          const lane = board?.lanes.find(row => row.id === remove.dataset.laneRemove);
          if (!lane || board.lanes.length < 2) return;
          const count = board.cards.filter(card => card.lane === lane.id).length;
          const first = board.lanes.find(row => row.id !== lane.id);
          if (count && !await requestConfirmation({eyebrow: t('Campaign board'), title: t('Remove the lane “{lane}”?', {lane: laneTitle(lane)}),
            description: count === 1 ? t('Its card moves to “{lane}”. No card is deleted.', {lane: laneTitle(first)})
              : t('Its {count} cards move to “{lane}”. No card is deleted.', {count, lane: laneTitle(first)}),
            confirmLabel: t('Remove lane')})) return;
          change(next => {
            const kept = next.lanes.filter(row => row.id !== lane.id);
            next.cards.forEach(card => { if (card.lane === lane.id) card.lane = kept[0].id; });
            next.lanes = kept;
            return flatten(next, byLane(next));
          }, t('Lane “{lane}” removed.', {lane: laneTitle(lane)}));
          return;
        }
        const card = event.target.closest('[data-card]');
        if (card) openCard(card.dataset.card, false);
      });
      lanesHost.addEventListener('change', event => {
        const title = event.target.closest('[data-lane-title]');
        if (!title) return;
        const value = title.value.trim().slice(0, 60);
        if (!value) { render(); return; }
        change(next => {
          const lane = next.lanes.find(row => row.id === title.dataset.laneTitle);
          if (!lane || laneTitle(lane) === value) return null;
          lane.title = value;
          delete lane.i18n;
          return next;
        }, t('Lane renamed “{lane}”.', {lane: value}));
      });
      lanesHost.addEventListener('keydown', event => {
        const card = event.target.closest('[data-card]');
        if (!card || event.target !== card) return;
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openCard(card.dataset.card); return; }
        const direction = {ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right'}[event.key];
        if (!direction || !event.altKey || playerMode()) return;
        event.preventDefault();
        moveBy(card.dataset.card, direction);
      });

      lanesHost.addEventListener('dragstart', event => {
        const card = event.target.closest?.('[data-card]');
        if (!card || playerMode()) return;
        drag = {id: card.dataset.card};
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('text/plain', card.dataset.card);
        card.classList.add('is-dragging');
      });
      lanesHost.addEventListener('dragover', event => {
        const list = event.target.closest?.('[data-lane-cards]') || event.target.closest?.('[data-lane]')?.querySelector('[data-lane-cards]');
        if (!drag || !list) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'move';
        clearDropMarks();
        list.classList.add('is-drop-target');
        dropIndex(list, event.clientY).before?.classList.add('is-drop-before');
      });
      lanesHost.addEventListener('drop', event => {
        const list = event.target.closest?.('[data-lane-cards]') || event.target.closest?.('[data-lane]')?.querySelector('[data-lane-cards]');
        if (!drag || !list) return;
        event.preventDefault();
        const {index} = dropIndex(list, event.clientY);
        const id = drag.id, lane = list.dataset.laneCards;
        const title = laneTitle(active()?.board?.lanes.find(row => row.id === lane)) || t('the lane');
        const name = active()?.board?.cards.find(row => row.id === id)?.title || t('The card');
        drag = null;
        clearDropMarks();
        change(board => moveCard(board, id, lane, index), t('{card} moved to {lane}.', {card: name, lane: title}));
      });
      lanesHost.addEventListener('dragend', () => {
        drag = null;
        clearDropMarks();
        lanesHost.querySelectorAll('.is-dragging').forEach(card => card.classList.remove('is-dragging'));
      });

      editor.addEventListener('change', event => {
        const input = event.target.closest('[data-card-field]');
        if (!input || !editing) return;
        const field = input.dataset.cardField;
        if (field === 'lane') {
          const lane = input.value;
          const id = editing;
          const title = laneTitle(active()?.board?.lanes.find(row => row.id === lane));
          change(board => moveCard(board, id, lane, Infinity), t('Moved to {lane}.', {lane: title}));
          return;
        }
        let value = input.type === 'checkbox' ? input.checked : input.value;
        if (field === 'day') {
          const day = Math.round(Number(value));
          value = value === '' || !Number.isFinite(day) ? null : Math.max(0, day - 1);
        }
        if (field === 'title' && !String(value).trim()) { render(); return; }
        if (field === 'clock_segments') {
          const segments = Number(value);
          editCard(editing, card => {
            card.clock = segments ? {segments, filled: Math.min(card.clock?.filled || 0, segments),
              session_end: Boolean(card.clock?.session_end),
              ...(card.clock?.driver ? {driver: card.clock.driver} : {})} : null;
          }, segments ? t('The card keeps a clock of {count} segments.', {count: segments}) : t('The clock is removed.'));
          return;
        }
        if (field.startsWith('clock_driver_')) {
          const realms = state.campaignData?.realms || [];
          editCard(editing, card => {
            if (!card.clock) return;
            const driver = {...(card.clock.driver || {})};
            if (field === 'clock_driver_kind') {
              if (!value) { delete card.clock.driver; return; }
              driver.kind = value;
              driver.realm = driver.realm || realms[0]?.key || '';
            } else if (field === 'clock_driver_realm') driver.realm = value;
            else driver.every_days = Number(value);
            if (driver.kind === 'war') driver.every_days = driver.every_days || WAR_EVERY[0];
            else delete driver.every_days;
            driver.label = realms.find(row => row.key === driver.realm)?.name || driver.realm;
            card.clock.driver = driver;
          }, field === 'clock_driver_kind' && !value ? t('The clock moves only by hand.') : t('The world moves this clock as the days pass.'));
          return;
        }
        if (field === 'clock_session_end') {
          editCard(editing, card => { if (card.clock) card.clock.session_end = Boolean(value); },
            value ? t('The clock ticks at the end of each session.') : t('The clock moves only by hand.'));
          return;
        }
        editCard(editing, card => { card[field] = value; },
          field === 'player_visible' ? (value ? t('Players see this card now.') : t('This card is kept from the players.')) : t('Saved.'));
      });
      editor.addEventListener('input', event => {
        if (event.target.matches('[data-link-search]')) searchLinks();
      });
      editor.addEventListener('click', event => {
        if (event.target.closest('[data-card-done]')) {
          const id = editing; editing = null; render();
          lanesHost.querySelector(`[data-card="${CSS.escape(id)}"]`)?.focus();
          return;
        }
        if (event.target.closest('[data-card-today]')) {
          const today = active()?.clock?.day || 0;
          editCard(editing, card => { card.day = today; }, t('Dated today.'));
          return;
        }
        const move = event.target.closest('[data-card-move]');
        if (move) { moveBy(editing, move.dataset.cardMove); return; }
        const pick = event.target.closest('[data-link-pick]');
        if (pick) {
          const row = linkRows[Number(pick.dataset.linkPick)];
          if (!row) return;
          const {detail: _detail, ...link} = row;
          editCard(editing, card => { card.links = [...(card.links || []), link].slice(0, MAX_LINKS); },
            t('Linked {name}.', {name: row.label})).then(() => node('campaign-board-editor')?.querySelector('[data-link-search]')?.focus());
          return;
        }
        const remove = event.target.closest('[data-link-remove]');
        if (remove) {
          const index = Number(remove.dataset.linkRemove);
          editCard(editing, card => { card.links.splice(index, 1); }, t('Link removed.'));
          return;
        }
        const opened = event.target.closest('[data-link-open]');
        if (opened) {
          const link = active()?.board?.cards?.find(row => row.id === editing)?.links?.[Number(opened.dataset.linkOpen)];
          if (link && !link.released) openLink(link);
          return;
        }
        if (event.target.closest('[data-card-delete]')) {
          const card = active()?.board?.cards?.find(row => row.id === editing);
          if (!card) return;
          requestConfirmation({eyebrow: t('Campaign board'), title: t('Delete the card “{card}”?', {card: card.title}),
            description: t('It leaves the board. Nothing in the world changes.'), confirmLabel: t('Delete card')}).then(ok => {
            if (!ok) return;
            const id = card.id;
            editing = null;
            change(board => { board.cards = board.cards.filter(row => row.id !== id); return board; }, t('{card} deleted.', {card: card.title}));
          });
        }
      });
      editor.addEventListener('focusin', event => {
        if (event.target.matches('[data-link-search]')) searchLinks();
      });
    }

    // Every campaign render (a save, a load, player mode) redraws the board.
    doc.addEventListener('atlas:campaign-rendered', render);
    // Plan the next session (web/campaign-table.js) opens the card it made.
    doc.addEventListener('atlas:campaign-board-open-card', event => {
      if (!event.detail?.id || playerMode()) return;
      mount();
      setOpen(true, {focus: false});
      openCard(event.detail.id);
    });
    // Text drawn here follows a change of interface language at once.
    doc.defaultView?.addEventListener('atlas:interface-language-changed', render);
    return Object.freeze({mount, render, open: () => setOpen(true), close: () => setOpen(false)});
  }

  return {create, moveCard, rebase, playerView, stored, clockPie, CARD_KINDS, LINK_KINDS};
}));
