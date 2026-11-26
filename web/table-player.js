/* A player's own device at the table (studio_routes/tabletop_lan.py): join,
   watch the shared map, ping it, and, as the game master grants, roll (for
   the table or the game master alone), move their own token, pin notes and
   read their own sheet. Every request is relative to the invitation's own
   path, and the server decides what the player may see and do; this page
   only draws what it is sent. Actions are numbered so they run in the
   order they were made, and shown at once, then set right by the answer. */
(function () {
  'use strict';
  const node = id => document.getElementById(id);
  const board = node('tabletop-board'), sheet = node('tabletop-sheet'), image = node('tabletop-map');
  const seenPings = new Set(), seenNotes = new Set();
  let noteCard = null, notesKnown = false, noteTimer = null;
  let messages = {}, view = null, picture = '', stream = null, pinging = false, drag = null;
  let zoom = 1, offset = {x: 0, y: 0}, fitScale = 1, fitted = false, ended = false;
  let seq = 0, noting = false, notePoint = null, pending = [];
  const t = (key, values = {}) => (Object.hasOwn(messages, key) ? messages[key] : key)
    .replace(/\{([A-Za-z]\w*)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const status = (key, values) => {node('table-status').textContent = key ? t(key, values) : '';};

  function translate() {
    // The static markers of the GM desk's pages, read with this page's catalog.
    document.querySelectorAll('[data-i18n]').forEach(el => {
      const text = [...el.childNodes].find(child => child.nodeType === 3 && child.nodeValue.trim());
      if (text) text.nodeValue = text.nodeValue.replace(text.nodeValue.trim(), t(el.dataset.i18n));
    });
    document.querySelectorAll('[data-i18n-attrs]').forEach(el => {
      for (const name of el.dataset.i18nAttrs.split(' ')) if (el.hasAttribute(name)) el.setAttribute(name, t(el.getAttribute(name)));
    });
    document.title = t('Players') + ' · CartoVox';
  }
  async function post(path, body) {
    const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const value = await response.json().catch(() => ({}));
    if (!response.ok) {const error = Error(value.error ? t(value.error) : t('The table did not answer.')); error.status = response.status; error.code = value.code; throw error;}
    return value;
  }
  function screen(name) {
    for (const id of ['table-join', 'table-ended', 'table-removed', 'table-play']) node(id).hidden = id !== name;
  }
  function close(removed = false) {
    ended = true; stream?.close(); stream = null; screen(removed === true ? 'table-removed' : 'table-ended'); status('');
    sound?.close(); sound = null;
    // Nothing of the table stays on screen: an open note or a held picture.
    node('tabletop-player-note').hidden = true; node('tabletop-player-hold').hidden = true;
  }
  // The stream ends both when the table closes and when this player is
  // removed; the state says which.
  async function ending() {
    try {close((await fetch('state')).status === 403);} catch (_) {close();}
  }
  const granted = grant => Boolean(view?.you.grants?.includes(grant));

  function transform() {
    sheet.style.transform = `translate(${offset.x}px,${offset.y}px) scale(${zoom})`;
    sheet.style.setProperty('--tabletop-zoom', zoom);
    window.CartoVoxTokenMarks?.spreadLabels(node('tabletop-tokens'), zoom);
  }
  function fit() {
    if (!image.naturalWidth) return;
    fitScale = Math.min(board.clientWidth / image.naturalWidth, board.clientHeight / image.naturalHeight) * .96;
    zoom = fitScale; offset = {x: (board.clientWidth - image.naturalWidth * zoom) / 2, y: (board.clientHeight - image.naturalHeight * zoom) / 2};
    transform();
  }
  function zoomAt(factor, x = board.clientWidth / 2, y = board.clientHeight / 2) {
    const next = Math.min(fitScale * 10, Math.max(fitScale * .5, zoom * factor));
    const k = next / zoom; offset = {x: x - (x - offset.x) * k, y: y - (y - offset.y) * k}; zoom = next; transform();
  }
  function point(event) {
    const box = sheet.getBoundingClientRect();
    return {x: Math.max(0, Math.min(100, (event.clientX - box.left) / box.width * 100)), y: Math.max(0, Math.min(100, (event.clientY - box.top) / box.height * 100))};
  }

  function rollText(row) {
    return `${row.by ? row.by + ' · ' : ''}${row.expression}: ${row.values.join(' + ')}${row.modifier ? (row.modifier > 0 ? ' + ' : ' − ') + Math.abs(row.modifier) : ''} = ${row.total}`;
  }
  function drawTokens() {
    const layer = node('tabletop-tokens'); layer.replaceChildren();
    const table = view.table;
    for (const row of table.state.tokens) {
      window.CartoVoxTokenMarks?.under(layer, row, table.grid, row.id === table.state.active);
      const mine = row.id === view.you.token, el = document.createElement('div');
      el.className = 'tabletop-token'; el.dataset.token = row.id;
      el.classList.toggle('is-active', row.id === table.state.active); el.classList.toggle('is-mine', mine);
      el.classList.toggle('can-move', mine && view.you.can_move);
      el.style.left = row.x + '%'; el.style.top = row.y + '%'; el.style.width = row.size / table.grid.columns * 100 + '%';
      el.style.setProperty('--token-color', row.color);
      el.textContent = row.label.split(/\s+/).map(word => word[0]).slice(0, 2).join('');
      el.title = row.label + (row.conditions.length ? ' · ' + row.conditions.map(item => item.rounds ? t('{name} ({rounds})', item) : item.name).join(', ') : ''); el.setAttribute('aria-label', mine ? t('{name} · your token', {name: row.label}) : row.label);
      const label = document.createElement('span'); label.className = 'tabletop-token-label'; label.textContent = row.label;
      el.classList.toggle('is-defeated', Boolean(row.defeated));
      el.append(label);
      window.CartoVoxTokenMarks?.on(el, row, table.grid);
      // A health bar only for a token whose health the game master shares,
      // as a share of its maximum (world/tabletop.py _player_token).
      if (row.health !== undefined) {
        const bar = document.createElement('span'); bar.className = 'tabletop-token-hp';
        bar.dataset.health = row.health <= 0 ? 'down' : row.health <= 50 ? 'bloodied' : 'healthy';
        bar.style.setProperty('--hp', row.health + '%');
        el.append(bar);
      }
      layer.append(el);
    }
    window.CartoVoxTokenMarks?.spreadLabels(layer);
  }
  /* The notes the game master has shown: a pin to tap and read again, and
     the newest opens by itself, as on the table's player window. */
  function drawPins() {
    const layer = node('tabletop-pins'); layer.replaceChildren();
    const pins = view.table.state.pins || [];
    for (const row of [...pins, ...pending.filter(note => !pins.some(pin => pin.id === note.id))]) {
      const el = document.createElement('button'); el.type = 'button';
      el.className = 'tabletop-pin'; el.dataset.pin = row.id; el.textContent = row.title;
      el.classList.toggle('is-pending', !pins.includes(row));
      if (row.by) el.title = t('{title} · {name}', {title: row.title, name: row.by});
      el.style.left = row.x + '%'; el.style.top = row.y + '%';
      el.addEventListener('pointerdown', event => event.stopPropagation());
      el.addEventListener('click', () => openNote(row.id));
      layer.append(el);
    }
    for (const id of [...seenNotes]) if (!pins.some(row => row.id === id)) seenNotes.delete(id);
    const fresh = pins.filter(row => !seenNotes.has(row.id));
    fresh.forEach(row => seenNotes.add(row.id));
    if (notesKnown && fresh.length) openNote(fresh[fresh.length - 1].id);
    notesKnown = true;
    drawNote();
  }
  function openNote(id) {
    noteCard = id; clearTimeout(noteTimer);
    noteTimer = setTimeout(() => {noteCard = null; drawNote();}, 60000);
    drawNote();
  }
  function drawNote() {
    const note = (view?.table.state.pins || []).find(row => row.id === noteCard);
    node('tabletop-player-note').hidden = !note;
    if (note) {
      node('tabletop-player-note-title').textContent = note.title;
      node('tabletop-player-note-text').textContent = note.by ? `${note.text}${note.text ? '\n' : ''}— ${note.by}` : note.text;
    }
  }
  /* The game master pointing at a place, for a few seconds. */
  function drawPointers() {
    const layer = node('tabletop-pings');
    for (const row of view.table.pointer || []) {
      if (seenPings.has(row.id)) continue;
      seenPings.add(row.id);
      const ping = document.createElement('span'); ping.className = 'tabletop-ping is-pointer';
      ping.style.left = row.x + '%'; ping.style.top = row.y + '%';
      const label = document.createElement('span'); label.textContent = t('Game master'); ping.append(label);
      layer.append(ping); setTimeout(() => ping.remove(), 4000);
    }
  }
  /* The turn order as the players may know it: the tokens they can see, a
     group once, the one acting marked, no initiative numbers. */
  function drawOrder() {
    const state = view.table.state, order = node('tabletop-player-order'); order.replaceChildren();
    for (const slot of state.round ? state.order || [] : []) {
      const rows = slot.map(id => state.tokens.find(row => row.id === id)).filter(Boolean);
      if (!rows.length) continue;
      const labels = [...new Set(rows.map(row => row.label))];
      const li = document.createElement('li');
      li.textContent = labels.length === 1 && rows.length > 1 ? t('{name} ×{count}', {name: labels[0], count: rows.length}) : labels.join(', ');
      li.classList.toggle('is-active', slot.includes(state.active));
      li.classList.toggle('is-defeated', rows.every(row => row.defeated));
      order.append(li);
    }
  }
  function drawPings() {
    const layer = node('tabletop-pings');
    for (const row of view.pings) {
      if (seenPings.has(row.id)) continue;
      seenPings.add(row.id);
      const ping = document.createElement('span'); ping.className = 'tabletop-ping';
      ping.style.left = row.x + '%'; ping.style.top = row.y + '%'; ping.style.setProperty('--player-color', row.color);
      const label = document.createElement('span'); label.textContent = row.name; ping.append(label);
      layer.append(ping); setTimeout(() => ping.remove(), 2600);
    }
  }
  function drawInfo() {
    const state = view.table.state, active = state.tokens.find(row => row.id === state.active);
    let turn = state.round ? t('Round {round}', {round: state.round}) + (active ? ' · ' + t("{name}'s turn", {name: active.label}) : '') : '';
    if (view.you.token && state.active === view.you.token) turn = t('Your turn') + (state.round ? ' · ' + t('Round {round}', {round: state.round}) : '');
    if (view.you.can_move && !turn) turn = t('Drag your token to move it.');
    node('table-turn').textContent = turn; node('table-turn').hidden = !turn;
    node('table-rolls').replaceChildren();
    // The shared rolls, and this player's own rolls for the game master alone.
    const rolls = [...state.log, ...(view.you.rolls || [])].sort((a, b) => a.at - b.at);
    rolls.reverse().slice(0, 6).forEach(row => {
      const li = document.createElement('li');
      li.textContent = row.public ? rollText(row) : t('{roll} · game master only', {roll: rollText(row)});
      node('table-rolls').append(li);
    });
    node('table-company').textContent = t('At the table: {names}', {names: view.players.map(row => row.name).join(', ')});
    drawGrants();
  }
  /* What this player may do, as the game master grants it. */
  function drawGrants() {
    node('table-dice-tools').hidden = !granted('roll');
    node('table-note').hidden = !granted('mark');
    if (!granted('mark')) {noting = false; notePoint = null; node('table-note-form').hidden = true;}
    node('table-note').setAttribute('aria-pressed', String(noting));
    const mine = (view.table.state.pins || []).filter(row => (view.you.pinned || []).includes(row.id));
    node('table-mine').hidden = !granted('mark') || !mine.length;
    node('table-mine-list').replaceChildren(...mine.map(row => {
      const li = document.createElement('li'), remove = document.createElement('button');
      li.append(document.createTextNode(row.title + ' '));
      remove.type = 'button'; remove.className = 'btn btn-ghost btn-sm'; remove.textContent = t('Remove');
      remove.setAttribute('aria-label', t('Remove the note “{title}”', {title: row.title}));
      remove.addEventListener('click', () => act({action: 'note-remove', id: row.id}, t('Note removed.')));
      li.append(remove);
      return li;
    }));
    const sheet = view.sheet;
    node('table-sheet').hidden = !sheet;
    if (!sheet) return;
    const rows = [[t('Name'), sheet.label],
      [t('Hit points'), sheet.hp === null && sheet.max_hp === null ? '—' : `${sheet.hp ?? sheet.max_hp} / ${sheet.max_hp ?? '—'}${sheet.temp_hp ? ' + ' + sheet.temp_hp : ''}`],
      [t('Initiative'), sheet.initiative ?? (sheet.initiative_bonus ? (sheet.initiative_bonus > 0 ? '+' : '') + sheet.initiative_bonus : '—')],
      [t('Conditions'), sheet.conditions.map(item => item.rounds ? t('{name} ({rounds})', item) : item.name).join(', ') || '—']];
    if (sheet.vision) rows.push([t('Sight'), String(sheet.vision)]);
    if (sheet.elevation !== null) rows.push([t('Elevation'), String(sheet.elevation)]);
    if (sheet.defeated) rows.push([t('Defeated'), '✓']);
    node('table-sheet-rows').replaceChildren(...rows.flatMap(([term, value]) => {
      const dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = term; dd.textContent = String(value);
      return [dt, dd];
    }));
  }
  /* A held screen (world/tabletop_invite.py view) covers everything; the
     table comes back when it is released. A place the game master shows
     moves the view once. */
  let shownView = '', heldPicture = '';
  function drawHold(hold) {
    node('tabletop-player-hold').hidden = !hold;
    if (!hold) return;
    node('tabletop-player-hold-caption').textContent = hold.caption;
    const picture = node('tabletop-player-hold-picture');
    picture.hidden = !hold.picture;
    if (hold.picture && hold.picture !== heldPicture) picture.src = 'hold.png?v=' + encodeURIComponent(hold.picture);
    heldPicture = hold.picture;
  }
  function lookAt(place) {
    if (!place || place.id === shownView || !image.naturalWidth) return;
    shownView = place.id;
    zoom = Math.min(fitScale * 10, Math.max(fitScale * .5, board.clientWidth / (image.naturalWidth * place.span / 100)));
    offset = {x: board.clientWidth / 2 - place.x / 100 * image.naturalWidth * zoom, y: board.clientHeight / 2 - place.y / 100 * image.naturalHeight * zoom};
    transform();
  }
  /* The game master's ambience (tabletop-ambience.js), made on this device
     once the player asks to hear it; the button starts the audio, as
     browsers require a tap first. */
  let ambience = null, sound = null, hearing = false;
  function hear(value) {
    ambience = value || null;
    const button = node('table-hear');
    button.hidden = !ambience?.on;
    button.setAttribute('aria-pressed', String(hearing));
    const audible = Boolean(ambience?.on) && hearing;
    if (!sound && !audible) return;
    if (!sound) sound = window.CartoVoxAmbience?.start(window) || null;
    sound?.apply(audible ? ambience : null);
  }
  async function show(value) {
    drawHold(value.hold);
    if (value.hold || value.table) hear(value.hold ? value.ambience : value.table.display?.ambience);
    if (value.hold) {screen('table-play'); status(''); return;}
    view = value; screen('table-play');
    seq = Math.max(seq, value.you.seq || 0);
    pending = pending.filter(note => !(value.table.state.pins || []).some(pin => pin.title === note.title && pin.by === value.you.name && Math.abs(pin.x - note.x) < .01));
    drawTokens(); drawPins(); drawPings(); drawPointers(); drawOrder(); drawInfo();
    if (value.picture !== picture) {
      picture = value.picture;
      const next = new Image(), wanted = picture;
      next.src = 'map.png?v=' + encodeURIComponent(wanted);
      try {await next.decode();} catch (_) {status('The map could not be drawn. Trying again…'); picture = ''; return;}
      if (wanted !== picture) return;
      image.src = next.src; await image.decode().catch(() => {});
      sheet.style.width = image.naturalWidth + 'px'; sheet.style.height = image.naturalHeight + 'px';
      sheet.hidden = false;
      if (!fitted) {fitted = true; fit();} else transform();
    }
    lookAt(value.table.display?.view);
    status('');
  }
  function connect() {
    stream?.close();
    stream = new EventSource('events');
    stream.onmessage = event => {
      const value = JSON.parse(event.data);
      if (value.error) status('{error}. Trying again…', {error: value.error}); else show(value);
    };
    stream.addEventListener('closed', ending);
    stream.onerror = async () => {
      if (ended) return;
      try {
        const response = await fetch('state');
        if (response.status === 410 || response.status === 404) close();
        else if (response.status === 403) close(true);
        else if (response.status === 401) {stream.close(); join();}
      } catch (_) {status('Connection lost. Trying again…');}
    };
  }
  function join() {
    let saved = {};
    try {saved = JSON.parse(localStorage.getItem('cartovox.tablePlayer')) || {};} catch (_) { /* first visit */ }
    if (typeof saved.name === 'string') node('table-name').value = saved.name.slice(0, 40);
    if (/^#[0-9a-f]{6}$/i.test(saved.color || '')) node('table-color').value = saved.color;
    screen('table-join'); node('table-name').focus();
  }
  /* Every action carries the next number, so the table runs them in the
     order they were made. True when the table took it. */
  async function act(body, message) {
    try {
      const value = await post('act', {...body, seq: ++seq});
      if (message) status(typeof message === 'function' ? message(value) : message);
      return true;
    } catch (error) {
      status(error.message);
      if (error.status === 410) close();
      else if (error.code === 'removed') close(true);
      return false;
    }
  }
  const rolled = value => value.roll ? t(value.roll.public ? 'You rolled {roll}.' : 'You rolled {roll}; only the game master sees it.', {roll: rollText({...value.roll, by: ''})}) : t('Dice rolled.');
  const roll = expression => act({action: 'roll', expression, public: !node('table-dice-private').checked}, rolled);

  node('table-join-form').addEventListener('submit', async event => {
    event.preventDefault();
    const name = node('table-name').value.trim(), color = node('table-color').value;
    try {
      await post('join', {name, color});
      try {localStorage.setItem('cartovox.tablePlayer', JSON.stringify({name, color}));} catch (_) { /* private browsing */ }
      status('Joining the table…'); connect();
    } catch (error) {status(error.message); if (error.status === 410) close(); else if (error.code === 'removed') close(true);}
  });
  document.querySelectorAll('[data-dice]').forEach(el => el.addEventListener('click', () => {node('table-dice').value = el.dataset.dice; roll(el.dataset.dice);}));
  node('table-dice-form').addEventListener('submit', event => {event.preventDefault(); roll(node('table-dice').value.trim());});
  node('table-note').addEventListener('click', () => {
    noting = !noting; node('table-note').setAttribute('aria-pressed', String(noting));
    if (noting) {pinging = false; node('table-ping').setAttribute('aria-pressed', 'false');}
    status(noting ? 'Tap the map where your note goes.' : '');
  });
  node('table-note-cancel').addEventListener('click', () => {notePoint = null; node('table-note-form').hidden = true; status('');});
  node('table-note-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!notePoint) return;
    const note = {id: 'pending-' + Date.now(), ...notePoint, title: node('table-note-title').value.trim(), text: node('table-note-text').value.trim(), by: view?.you.name};
    notePoint = null; node('table-note-form').hidden = true;
    // Shown at once; the table's answer keeps it or takes it away.
    pending.push(note); drawPins();
    if (!await act({action: 'note', x: note.x, y: note.y, title: note.title, text: note.text}, t('Note pinned for everyone at the table.'))) {
      pending = pending.filter(row => row !== note); if (view) drawPins();
    }
    node('table-note-title').value = ''; node('table-note-text').value = '';
  });
  node('table-ping').addEventListener('click', () => {
    pinging = !pinging; node('table-ping').setAttribute('aria-pressed', String(pinging));
    status(pinging ? 'Tap the map to ping a place.' : '');
  });
  node('table-note-close').addEventListener('click', () => {noteCard = null; clearTimeout(noteTimer); drawNote();});
  node('table-fit').addEventListener('click', fit);
  node('table-hear').addEventListener('click', () => {hearing = !hearing; hear(ambience);});
  node('table-zoom-in').addEventListener('click', () => zoomAt(1.25));
  node('table-zoom-out').addEventListener('click', () => zoomAt(.8));
  board.addEventListener('wheel', event => {if (sheet.hidden) return; event.preventDefault(); const box = board.getBoundingClientRect(); zoomAt(event.deltaY < 0 ? 1.12 : 1 / 1.12, event.clientX - box.left, event.clientY - box.top);}, {passive: false});
  board.addEventListener('pointerdown', event => {
    if (event.button || !view || sheet.hidden) return;
    const token = event.target.closest('[data-token]');
    if (pinging) {
      const at = point(event); pinging = false; node('table-ping').setAttribute('aria-pressed', 'false');
      act({action: 'ping', ...at}, t('Ping sent.')); return;
    }
    if (noting) {
      const at = point(event); noting = false; node('table-note').setAttribute('aria-pressed', 'false');
      notePoint = {x: Number(at.x.toFixed(3)), y: Number(at.y.toFixed(3))};
      node('table-note-form').hidden = false; node('table-note-title').focus(); status(''); return;
    }
    if (token && token.dataset.token === view.you.token && view.you.can_move) {
      const row = view.table.state.tokens.find(row => row.id === token.dataset.token), box = sheet.getBoundingClientRect();
      drag = {kind: 'token', row, target: token, start: {x: event.clientX, y: event.clientY}, width: box.width, height: box.height};
    } else drag = {kind: 'pan', start: {x: event.clientX, y: event.clientY}, offset: {...offset}};
    board.setPointerCapture(event.pointerId); event.preventDefault();
  });
  board.addEventListener('pointermove', event => {
    if (!drag) return;
    if (drag.kind === 'pan') {offset = {x: drag.offset.x + event.clientX - drag.start.x, y: drag.offset.y + event.clientY - drag.start.y}; transform(); return;}
    const x = Math.max(0, Math.min(100, drag.row.x + (event.clientX - drag.start.x) / drag.width * 100)),
      y = Math.max(0, Math.min(100, drag.row.y + (event.clientY - drag.start.y) / drag.height * 100));
    drag.target.style.left = x + '%'; drag.target.style.top = y + '%'; drag.position = {x, y};
  });
  board.addEventListener('pointerup', async event => {
    if (!drag) return;
    const finished = drag; drag = null;
    if (board.hasPointerCapture(event.pointerId)) board.releasePointerCapture(event.pointerId);
    if (finished.kind === 'token' && finished.position) {
      // The token stays where it was dropped while the table answers; a
      // refusal (the fog, the turn, the game master moving it first) puts
      // it back where the table has it.
      const moved = await act({action: 'move', id: finished.row.id, ...finished.position, from: [finished.row.x, finished.row.y]}, t('Token moved.'));
      if (!moved && view) drawTokens();
    }
  });
  board.addEventListener('pointercancel', () => {drag = null; if (view) drawTokens();});
  new ResizeObserver(() => {if (image.naturalWidth && !drag) fit();}).observe(board);

  (async () => {
    try {
      const catalog = await (await fetch('locale.json')).json();
      if (catalog && typeof catalog.messages === 'object') messages = catalog.messages;
      document.documentElement.lang = catalog.locale || 'en';
    } catch (_) { /* English remains */ }
    translate();
    try {
      const response = await fetch('state');
      if (response.ok) {await show(await response.json()); connect();}
      else if (response.status === 401) join();
      else if (response.status === 403) close(true);
      else close();
    } catch (_) {status('The table did not answer.');}
  })();
}());
