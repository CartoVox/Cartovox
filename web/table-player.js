/* A player's own device at the table (studio_routes/tabletop_lan.py): join,
   watch the shared map, roll, ping and move their own token. Every request
   is relative to the invitation's own path, and the server decides what the
   player may see and do; this page only draws what it is sent. */
(function () {
  'use strict';
  const node = id => document.getElementById(id);
  const board = node('tabletop-board'), sheet = node('tabletop-sheet'), image = node('tabletop-map');
  const seenPings = new Set();
  let messages = {}, view = null, picture = '', stream = null, pinging = false, drag = null;
  let zoom = 1, offset = {x: 0, y: 0}, fitScale = 1, fitted = false, ended = false;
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
    if (!response.ok) {const error = Error(value.error || t('The table did not answer.')); error.status = response.status; throw error;}
    return value;
  }
  function screen(name) {
    for (const id of ['table-join', 'table-ended', 'table-play']) node(id).hidden = id !== name;
  }
  function close() {
    ended = true; stream?.close(); stream = null; screen('table-ended'); status('');
  }

  function transform() {
    sheet.style.transform = `translate(${offset.x}px,${offset.y}px) scale(${zoom})`;
    sheet.style.setProperty('--tabletop-zoom', zoom);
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
      const mine = row.id === view.you.token, el = document.createElement('div');
      el.className = 'tabletop-token'; el.dataset.token = row.id;
      el.classList.toggle('is-active', row.id === table.state.active); el.classList.toggle('is-mine', mine);
      el.classList.toggle('can-move', mine && view.you.can_move);
      el.style.left = row.x + '%'; el.style.top = row.y + '%'; el.style.width = row.size / table.grid.columns * 100 + '%';
      el.style.setProperty('--token-color', row.color);
      el.textContent = row.label.split(/\s+/).map(word => word[0]).slice(0, 2).join('');
      el.title = row.label + (row.conditions.length ? ' · ' + row.conditions.map(item => item.rounds ? t('{name} ({rounds})', item) : item.name).join(', ') : ''); el.setAttribute('aria-label', mine ? t('{name} · your token', {name: row.label}) : row.label);
      const label = document.createElement('span'); label.className = 'tabletop-token-label'; label.textContent = row.label;
      el.append(label); layer.append(el);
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
    [...state.log].reverse().slice(0, 6).forEach(row => {const li = document.createElement('li'); li.textContent = rollText(row); node('table-rolls').append(li);});
    node('table-company').textContent = t('At the table: {names}', {names: view.players.map(row => row.name).join(', ')});
  }
  async function show(value) {
    view = value; screen('table-play');
    drawTokens(); drawPings(); drawInfo();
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
    status('');
  }
  function connect() {
    stream?.close();
    stream = new EventSource('events');
    stream.onmessage = event => {
      const value = JSON.parse(event.data);
      if (value.error) status('{error}. Trying again…', {error: value.error}); else show(value);
    };
    stream.addEventListener('closed', close);
    stream.onerror = async () => {
      if (ended) return;
      try {
        const response = await fetch('state');
        if (response.status === 410 || response.status === 404) close();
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
  async function act(body, message) {
    try {await post('act', body); if (message) status(message);}
    catch (error) {status(error.message); if (error.status === 410) close();}
  }

  node('table-join-form').addEventListener('submit', async event => {
    event.preventDefault();
    const name = node('table-name').value.trim(), color = node('table-color').value;
    try {
      await post('join', {name, color});
      try {localStorage.setItem('cartovox.tablePlayer', JSON.stringify({name, color}));} catch (_) { /* private browsing */ }
      status('Joining the table…'); connect();
    } catch (error) {status(error.message); if (error.status === 410) close();}
  });
  document.querySelectorAll('[data-dice]').forEach(el => el.addEventListener('click', () => {node('table-dice').value = el.dataset.dice; act({action: 'roll', expression: el.dataset.dice}, t('Dice rolled.'));}));
  node('table-dice-form').addEventListener('submit', event => {event.preventDefault(); act({action: 'roll', expression: node('table-dice').value.trim()}, t('Dice rolled.'));});
  node('table-ping').addEventListener('click', () => {
    pinging = !pinging; node('table-ping').setAttribute('aria-pressed', String(pinging));
    status(pinging ? 'Tap the map to ping a place.' : '');
  });
  node('table-fit').addEventListener('click', fit);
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
      await act({action: 'move', id: finished.row.id, ...finished.position}, t('Token moved.'));
      if (view) drawTokens();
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
      else close();
    } catch (_) {status('The table did not answer.');}
  })();
}());
