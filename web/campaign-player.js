/* A player's own device on a shared Campaign map. The live player handout
   is isolated in its frame; this shell beside it does what the game master
   grants (world/campaign_invite.py): roll dice (for the table or the game
   master alone), move their own token, pin notes, propose a journey and read
   their own sheet. The frame only tells the shell where the player tapped
   (postMessage) and shows the shell's pending marks; the server checks
   every action against the grants and the fog. Actions are numbered so they
   run in the order they were made. */
(function () {
  'use strict';
  const node = id => document.getElementById(id);
  let version = '', timer = null, ended = false, messages = {}, readVersion = 0, stream = null;
  let view = null, seq = 0, picking = '', pickedNote = null, pending = [];
  const t = (key, values = {}) => (Object.hasOwn(messages, key) ? messages[key] : key)
    .replace(/\{([A-Za-z]\w*)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const status = text => {node('campaign-status').textContent = text;};
  const granted = grant => Boolean(view?.you?.grants?.includes(grant));
  const frame = () => node('campaign-live').contentWindow;
  function screen(name) {
    for (const id of ['campaign-join', 'campaign-ended', 'campaign-removed', 'campaign-play']) node(id).hidden = id !== name;
  }
  function blank() { node('campaign-live').src = 'about:blank'; version = ''; }
  function close(removed = false) {
    ended = true; clearTimeout(timer); stream?.close(); stream = null; blank();
    screen(removed === true ? 'campaign-removed' : 'campaign-ended');
  }
  async function post(path, body) {
    const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const value = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = Error(value.error ? t(value.error) : t('The game master’s computer did not answer.'));
      error.status = response.status; error.code = value.code; throw error;
    }
    return value;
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
  function marks() {
    // The shell's actions not yet on the map: drawn in the frame until the
    // next handout shows them, or the table refuses.
    frame()?.postMessage({type: 'cvx-pending', marks: pending.map(({lat, lon}) => ({lat, lon}))}, '*');
  }
  function pick(kind) {
    picking = picking === kind ? '' : kind;
    node('campaign-move').setAttribute('aria-pressed', String(picking === 'move'));
    node('campaign-note').setAttribute('aria-pressed', String(picking === 'note'));
    frame()?.postMessage({type: 'cvx-pick', on: Boolean(picking)}, '*');
    status(picking === 'move' ? t('Tap the map where your token goes.') : picking === 'note' ? t('Tap the map where your note goes.') : '');
  }
  window.addEventListener('message', async event => {
    // Only the handout's own frame speaks to this page, and only to say where.
    if (event.source !== frame() || event.data?.type !== 'cvx-point' || !picking) return;
    const lat = Number(event.data.lat), lon = Number(event.data.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
    const kind = picking; pick(kind);
    const place = {lat: Number(lat.toFixed(4)), lon: Number(lon.toFixed(4))};
    if (kind === 'note') {
      pickedNote = place; node('campaign-note-form').hidden = false; node('campaign-note-title').focus();
      return;
    }
    const mark = {...place}; pending.push(mark); marks();
    const from = view?.token ? [view.token.lat, view.token.lon] : undefined;
    if (!await act({action: 'move', ...place, from}, t('Token moved.'))) {pending = pending.filter(row => row !== mark); marks();}
  });

  function rollText(row) {
    return `${row.by ? row.by + ' · ' : ''}${row.expression}: ${row.values.join(' + ')}${row.modifier ? (row.modifier > 0 ? ' + ' : ' − ') + Math.abs(row.modifier) : ''} = ${row.total}`;
  }
  function list(target, rows) { node(target).replaceChildren(...rows); }
  function item(text, button) {
    const li = document.createElement('li');
    li.append(document.createTextNode(text + (button ? ' ' : '')));
    if (button) li.append(button);
    return li;
  }
  function drawSheet() {
    const sheet = view.sheet;
    node('campaign-sheet').hidden = !sheet;
    if (!sheet) return;
    const days = value => value === null || value === undefined ? '—' : t('{days} days', {days: value});
    const rows = [[t('Name'), sheet.name], [t('Rations'), days(sheet.supplies_days)], [t('Water'), days(sheet.water_days)],
      [t('Days on the road'), String(sheet.days_on_the_road)]];
    if (sheet.reveal_km) rows.push([t('Sight'), `${sheet.reveal_km} km`]);
    node('campaign-sheet-rows').replaceChildren(...rows.flatMap(([term, value]) => {
      const dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = term; dd.textContent = value;
      return [dt, dd];
    }));
  }
  function draw() {
    const you = view.you;
    node('campaign-turn').hidden = !view.token;
    node('campaign-turn').textContent = view.token ? t('Your token: {name}', {name: view.token.name}) : '';
    node('campaign-token').hidden = !(view.token && granted('move'));
    node('campaign-note').hidden = !granted('mark');
    node('campaign-dice').hidden = !granted('roll');
    if (!granted('move') && picking === 'move' || !granted('mark') && picking === 'note') pick(picking);
    const rolls = [...view.rolls, ...(you.rolls || [])].sort((a, b) => a.at - b.at).reverse().slice(0, 6);
    list('campaign-rolls', rolls.map(row => item(row.public ? rollText(row) : t('{roll} · game master only', {roll: rollText(row)}))));
    const mine = you.pinned || [];
    node('campaign-mine').hidden = !granted('mark') || !mine.length;
    list('campaign-mine-list', mine.map(note => {
      const remove = document.createElement('button');
      remove.type = 'button'; remove.className = 'btn btn-ghost btn-sm'; remove.textContent = t('Remove');
      remove.setAttribute('aria-label', t('Remove the note “{title}”', {title: note.title}));
      remove.addEventListener('click', () => act({action: 'note-remove', id: note.id}, t('Note removed.')));
      return item(note.title, remove);
    }));
    const form = node('campaign-journey-form'), select = node('campaign-journey-to');
    form.hidden = !granted('journey') || !(view.places || []).length;
    if (!form.hidden && select.options.length !== view.places.length) {
      const chosen = select.value;
      select.replaceChildren(...view.places.map(place => new Option(place.name, place.id)));
      if (chosen) select.value = chosen;
    }
    const words = {waiting: 'Journey to {place}: waiting for the game master.', accepted: 'Journey to {place}: accepted.',
      declined: 'Journey to {place}: declined.'};
    list('campaign-journeys', (view.proposals || []).slice().reverse().map(row => {
      let cancel = null;
      if (row.status === 'waiting') {
        cancel = document.createElement('button');
        cancel.type = 'button'; cancel.className = 'btn btn-ghost btn-sm'; cancel.textContent = t('Withdraw');
        cancel.addEventListener('click', () => act({action: 'journey-cancel', id: row.id}, t('Journey withdrawn.')));
      }
      return item(t(words[row.status], {place: row.to.name}), cancel);
    }));
    drawSheet();
    node('campaign-company').textContent = t('At the table: {names}', {names: view.players.map(row => row.name).join(', ')});
  }
  async function read() {
    const mine = ++readVersion;
    clearTimeout(timer);
    try {
      const response = await fetch('state');
      if (ended || mine !== readVersion) return;
      if ([404, 410].includes(response.status)) return close();
      if (response.status === 403) return close(true);
      if (response.status === 401) { blank(); screen('campaign-join'); return; }
      const data = await response.json();
      if (ended || mine !== readVersion) return;
      if (!response.ok) throw Error(data.error ? t(data.error) : t('The game master’s computer did not answer.'));
      show(data);
      if (!stream) {
        stream = new EventSource('events');
        stream.onmessage = event => {
          const value = JSON.parse(event.data);
          if (!value.error && !ended) show(value);
        };
        // The stream ends when the map stops being shared and when this
        // player is removed; the state says which.
        stream.addEventListener('closed', async () => {
          try { close((await fetch('state')).status === 403); } catch (_) { close(); }
        });
      }
    } catch (error) {
      if (ended || mine !== readVersion) return;
      blank(); screen('campaign-play'); status(error.message);
    }
    if (!ended) timer = setTimeout(read, 3000);
  }
  function show(data) {
    view = data;
    seq = Math.max(seq, data.you?.seq || 0);
    if (version !== data.version) {
      version = data.version;
      // A new handout carries what was pending.
      pending = [];
      node('campaign-live').src = 'handout?v=' + encodeURIComponent(version);
    }
    screen('campaign-play');
    if (data.you) draw();
  }
  node('campaign-live').addEventListener('load', () => { marks(); if (picking) frame()?.postMessage({type: 'cvx-pick', on: true}, '*'); });
  node('campaign-join-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter; if (button) button.disabled = true;
    try {
      await post('join', {name: node('campaign-name').value, color: node('campaign-color').value});
      await read();
    } catch (error) {
      status(error.message);
      if (error.code === 'removed') close(true);
    } finally { if (button) button.disabled = false; }
  });
  node('campaign-move').addEventListener('click', () => pick('move'));
  node('campaign-note').addEventListener('click', () => pick('note'));
  node('campaign-note-cancel').addEventListener('click', () => { pickedNote = null; node('campaign-note-form').hidden = true; status(''); });
  node('campaign-note-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!pickedNote) return;
    const mark = {...pickedNote}, title = node('campaign-note-title').value.trim(), text = node('campaign-note-text').value.trim();
    pickedNote = null; node('campaign-note-form').hidden = true;
    pending.push(mark); marks();
    try {
      await post('act', {action: 'note', ...mark, title, text, seq: ++seq});
      status(t('Note pinned for everyone at the table.'));
      node('campaign-note-title').value = ''; node('campaign-note-text').value = '';
    } catch (error) {
      pending = pending.filter(row => row !== mark); marks(); status(error.message);
      if (error.code === 'removed') close(true);
    }
  });
  node('campaign-journey-form').addEventListener('submit', event => {
    event.preventDefault();
    act({action: 'journey', to: node('campaign-journey-to').value, note: node('campaign-journey-note').value.trim()},
      t('Journey proposed. The game master will answer.'));
    node('campaign-journey-note').value = '';
  });
  const rolled = value => value.roll ? t(value.roll.public ? 'You rolled {roll}.' : 'You rolled {roll}; only the game master sees it.', {roll: rollText({...value.roll, by: ''})}) : t('Dice rolled.');
  const roll = expression => act({action: 'roll', expression, public: !node('campaign-dice-private').checked}, rolled);
  document.querySelectorAll('[data-dice]').forEach(el => el.addEventListener('click', () => { node('campaign-dice-expression').value = el.dataset.dice; roll(el.dataset.dice); }));
  node('campaign-dice-form').addEventListener('submit', event => { event.preventDefault(); roll(node('campaign-dice-expression').value.trim()); });
  window.addEventListener('pagehide', () => { ended = true; clearTimeout(timer); stream?.close(); });
  fetch('locale.json').then(response => response.json()).then(data => {
    messages = data.messages || {};
    document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
    document.querySelectorAll('[data-i18n-attrs]').forEach(el => {
      for (const name of el.dataset.i18nAttrs.split(' ')) if (el.hasAttribute(name)) el.setAttribute(name, t(el.getAttribute(name)));
    });
  }).catch(() => {});
  read();
}());
