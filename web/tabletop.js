/* Native GM desk and a fail-closed player display over the tabletop engine. */
(function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const preferences = window.AtlasAppSettings.install(window);
  const language = window.AtlasInterfaceLanguage.install(window);
  const t = (key, values) => language.t(key, values);
  let statusMessage = {key: 'Opening tabletop…', values: {}};
  addEventListener('storage', event => {if (event.key === window.AtlasAppSettings.STORAGE_KEY || event.key === null) preferences.set(window.AtlasAppSettings.read(localStorage));});
  const node = id => document.getElementById(id), params = new URLSearchParams(location.search);
  const player = params.get('players') === '1', sessionToken = document.querySelector('meta[name="atlas-session-token"]').content;
  const paint = window.AtlasFogPaint, board = node('tabletop-board'), sheet = node('tabletop-sheet'), image = node('tabletop-map');
  const makeId = () => crypto.randomUUID().replace(/-/g, '');
  let scene = params.get('scene') || '', map = params.get('document') || 'composition', floor = params.has('floor') ? Number(params.get('floor')) : null;
  const world = params.get('world_id') || '';
  // A table opened from a world's campaign sends its scene links to that
  // world's scenes, where New settlement offers the world's own towns.
  if (world) {
    const scenes = '/scene-studio.html?' + new URLSearchParams({world_id: world});
    for (const link of document.querySelectorAll('#tabletop-scenes, #tabletop-empty a[href="/scene-studio.html"]')) link.href = scenes;
  }
  if (!player && world) {
    const back = node('tabletop-back');
    back.href = '/?' + new URLSearchParams({scene_world: world});
    const campaign = params.get('campaign') && CartoVoxPage.embedded
      && parent.document.querySelector('.tab-btn[data-tab="campaign"]');
    back.dataset.i18n = campaign ? 'Back to Campaign' : 'Back to the world';
    back.textContent = t(back.dataset.i18n);
    if (campaign) back.addEventListener('click', async event => {
      event.preventDefault(); event.stopPropagation();
      if (await window.CartoVoxTabletopSession.flush()) campaign.click();
    });
  }
  const channel = /^[a-f0-9]{32}$/.test(params.get('channel') || '') ? params.get('channel') : makeId();
  const channelKey = `cartovox.tabletop.display.${channel}`;
  /* The scene each campaign's table was last run on, so Open tabletop from
     the campaign resumes it instead of asking for a scene every session. */
  const LAST_TABLE_KEY = 'cartovox.tabletopLastScene.v1';
  function lastTable(campaign) {
    try {return String(JSON.parse(localStorage.getItem(LAST_TABLE_KEY) || '{}')[campaign] || '');} catch (_) {return '';}
  }
  function keepLastTable(campaign, id) {
    if (!campaign || player) return;
    try {
      const kept = JSON.parse(localStorage.getItem(LAST_TABLE_KEY) || '{}');
      delete kept[campaign];
      // The newest last, and no more than fifty campaigns remembered.
      const rows = Object.entries({...kept, [campaign]: id}).slice(-50);
      localStorage.setItem(LAST_TABLE_KEY, JSON.stringify(Object.fromEntries(rows)));
    } catch (_) { /* the table still opens; it is only not remembered */ }
  }
  const displayBus = typeof BroadcastChannel === 'function' ? new BroadcastChannel('cartovox-tabletop-' + channel) : null;
  let displayTarget = null;
  /* The desk tells the player window the moment the table changes, and
     hands it the pointer directly, so neither waits for the next poll. */
  if (displayBus && player) displayBus.onmessage = event => {
    displayTarget = event.data;
    if (event.data?.pointer && data && event.data.scene === scene && event.data.document === map && event.data.floor === data.floor) drawPointers([event.data.pointer]);
    wake();
  };
  if (player) addEventListener('storage', event => {if (event.key === channelKey) wake();});
  let data = null, context = null, sceneRows = [], selected = null, draft = null, tokenDirty = false, notesDirty = false;
  let busy = false, loading = false, epoch = 0, renderKey = '', imageUrl = null, tool = 'select', drag = null, previousParty = [];
  let zoom = 1, offset = {x: 0, y: 0}, fitScale = 1, previousWorld = null, previousCampaign = '';
  let invite = null, inviteBusy = false, inviteOpener = null, invitePolling = false, quickNpc = null;
  const seenPings = new Set();
  // A pinned note being written, and the notes the player window has shown.
  let pinDraft = null, noteCard = null, notesKnown = false, noteTimer = null;
  const seenNotes = new Set();
  const status = (key, values = {}) => {
    statusMessage = {key, values};
    const translated = {...values};
    for (const field of ['message', 'error']) if (typeof translated[field] === 'string') translated[field] = t(translated[field]);
    node('tabletop-status').textContent = t(key, translated);
  };
  const suffix = () => `?document=${encodeURIComponent(map)}${floor === null ? '' : '&floor=' + floor}`;
  const base = () => `/api/scenes/${scene}/tabletop`;
  function goodScene(id) {return /^scene_[0-9a-f]{32}$/.test(id);}
  function worldIdentity() {const link = context?.scene.link; return link ? {id: link.world_id, created_at: link.world_created_at} : null;}
  function sameWorld(a, b) {return Boolean(a && b && a.id === b.id && a.created_at === b.created_at);}
  async function json(path, body) {
    const response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Atlas-Session': sessionToken}, body: JSON.stringify(body)});
    const value = await response.json();
    if (!response.ok) throw Error(value.error || t('The table could not be read.'));
    return value;
  }
  function tab(name) {
    if (!player) showInspector(true);
    document.querySelectorAll('[data-tab]').forEach(el => el.setAttribute('aria-pressed', String(el.dataset.tab === name)));
    document.querySelectorAll('[data-panel]').forEach(el => {el.hidden = el.dataset.panel !== name;});
  }
  function showInspector(show) {
    if (player) return;
    node('tabletop-inspector').hidden = !show;
    document.body.classList.toggle('tabletop-controls-collapsed', !show);
    node('tabletop-controls-toggle').setAttribute('aria-expanded', String(show));
  }
  // `action` is the change just saved (an initiative roll, a turn...). The
  // player window reads only the scene; the window this table is embedded
  // in also hears the channel, and the guided tutorial's combat step waits
  // for initiative rolled or a turn begun on it.
  function announceDisplay(action = '', extra = {}) {
    if (player || !data) return;
    const target = {scene, document: map, floor: data.floor};
    displayBus?.postMessage({...target, action, round: data.state.round || 0, ...extra});
    // A changing stamp, so a window without the channel hears the storage event.
    try {localStorage.setItem(channelKey, JSON.stringify({...target, at: Date.now()}));} catch (_) { /* channel or fixed URL still works */ }
  }
  function choices(select, rows, current, emptyLabel = null) {
    select.replaceChildren();
    if (emptyLabel !== null) select.add(new Option(t(emptyLabel), ''));
    rows.forEach(row => select.add(new Option(row.name, row.id)));
    select.value = current || '';
  }
  function controls() {
    const disabled = busy || loading || !data;
    // With no map open, a greyed tool says why on hover instead of nothing.
    const waiting = !data && !busy && !loading ? t('Choose a saved scene above.') : '';
    const said = t('Choose a saved scene above.');
    document.querySelectorAll('#tabletop-inspector button,#tabletop-inspector input,#tabletop-inspector select,#tabletop-inspector textarea,#tabletop-tools [data-tool],#tabletop-players,#tabletop-snap').forEach(el => {
      el.disabled = disabled;
      // A tool with a tip of its own says why there, under what it does: a
      // title as well drew a second tip over the first.
      const own = el.querySelector(':scope > .tabletop-tip');
      if (own) {
        let reason = own.querySelector('.tabletop-tip-wait');
        if (waiting && !reason) {
          reason = document.createElement('small');
          reason.className = 'tabletop-tip-wait';
          own.append(reason);
        }
        if (reason && waiting) reason.textContent = waiting;
        else reason?.remove();
        return;
      }
      // The page's tooltip layer (ui-hints.js) moves a title into data-tip, so
      // the control's own words are kept here and handed back through title.
      if (waiting) {
        if (el.ownTip === undefined) el.ownTip = el.getAttribute('title') ?? el.dataset.tip ?? '';
        if (el.ownTip === said) el.ownTip = '';
        el.title = waiting;
      } else if (el.ownTip !== undefined) {
        el.title = el.ownTip;
        delete el.ownTip;
      }
    });
    node('tabletop-players').disabled = disabled;
    node('tabletop-invite-open').disabled = disabled && !invite?.open;
    node('tabletop-snap').disabled = disabled;
    node('tabletop-floor').disabled = busy || loading || !scene;
    node('tabletop-scene').disabled = busy || loading;
    node('tabletop-document').disabled = busy || loading || !scene;
    node('tabletop-reload').disabled = busy || loading;
    if (data && !disabled) {
      node('tabletop-fog-undo').disabled = !data.state.fog_undo.length;
      node('tabletop-turn').disabled = !data.state.tokens.some(row => row.initiative !== null);
      node('tabletop-turn-back').disabled = !data.state.active;
      // Before a fight there is no turn to go back to or combat to end: the
      // one button starts it.
      const fighting = Boolean(data.state.round);
      node('tabletop-turn-back').hidden = !fighting;
      node('tabletop-end-combat').hidden = !fighting;
      node('tabletop-turn').dataset.i18n = fighting ? 'Next turn' : 'Start combat';
      node('tabletop-turn').textContent = fighting ? t('Next turn') : t('Start combat');
      node('tabletop-template-clear').disabled = !data.state.templates.length;
      node('tabletop-drawing-clear').disabled = !data.state.drawings.length;
      node('tabletop-recap-clear').disabled = !data.state.events.length;
      // Greyed on a scene with no linked place, saying why.
      node('tabletop-quick-npc').disabled = !context?.scene?.link;
      node('tabletop-quick-npc').title = context?.scene?.link
        ? t("Someone the party might meet here, named in the tongue spoken at the scene's linked place")
        : t('Link this scene to a place in a world first: a quick NPC is named in the tongue spoken there.');
      node('tabletop-copy-party').disabled = !previousParty.length;
      node('tabletop-scene-pins').querySelectorAll('[data-unavailable]').forEach(el => {el.disabled = true;});
      if (data.state.visibility === 'party') {
        for (const id of ['tabletop-fog-undo', 'tabletop-reveal-all', 'tabletop-cover-all']) node(id).disabled = true;
        for (const el of document.querySelectorAll('[data-tool=sight],[data-tool=reveal],[data-tool=cover]')) el.disabled = true;
        if (['sight', 'reveal', 'cover'].includes(tool)) {tool = 'select'; drag = null; guide();}
      }
      node('tabletop-tools').dataset.currentTool = tool;
      document.querySelectorAll('[data-tool]').forEach(el => el.setAttribute('aria-pressed', String(el.dataset.tool === tool)));
    }
    /* The shared save vocabulary: what is pending, and what is kept where.
       Each finished action saves the table; an open form is the only thing
       that can be pending. */
    const saveState = node('tabletop-save-state');
    saveState.textContent = busy ? t('Saving…') : loading ? t('Opening…') : tokenDirty || notesDirty ? t('Changes not saved yet') : data ? t('Saved with this table · version {version}', {version: data.revision}) : '';
    saveState.dataset.saveState = busy || tokenDirty || notesDirty ? 'pending' : data && !loading ? 'saved' : '';
  }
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
  function fogSteps() {
    return data.state.visibility === 'party' ? data.vision.filter(p => p.length >= 3).map(points => ({op: 'reveal', points})) : data.state.fog;
  }
  /* The players' window is all fog until the game master reveals some of
     it: it says so, rather than showing a black screen. Read from a small
     copy of the fog, so it costs nothing on a large map. */
  let fogProbe = null;
  function nothingRevealed(steps) {
    fogProbe ??= document.createElement('canvas');
    fogProbe.width = fogProbe.height = 100;
    const context = fogProbe.getContext('2d', {willReadFrequently: true});
    paint.paint(context, 100, 100, steps);
    return paint.revealed(context, 100, 100) < 0.001;
  }
  // A reduced copy of the same player projection used by Download. Never
  // expose the GM overlay, even while a new floor or a new revision loads.
  const monitor = node('tabletop-monitor');
  let monitorKey = '';
  function monitorState(state) {
    if (player) return;
    monitor.hidden = false;
    monitor.dataset.state = state;
    monitor.querySelector('canvas').hidden = state !== 'ready' && state !== 'blank';
    node('tabletop-to-vision').hidden = state !== 'blank';
    node('tabletop-monitor-state').textContent = t({
      loading: 'Loading…', disconnected: 'Connection lost. Trying again…',
      blank: 'Nothing revealed yet', ready: 'Player preview', hold: "The players' screen is held."
    }[state]);
  }
  async function updateMonitor() {
    if (player || !data || renderKey !== `${scene}/${map}/${data.floor}/${data.render_key}`) return;
    if (data.display?.hold) {
      monitorKey = 'hold';
      monitorState('hold');
      return;
    }
    const key = `${epoch}/${renderKey}/${data.revision}/${data.map_revision}`;
    if (monitorKey === key) return;
    monitorKey = key;
    const canvas = monitor.querySelector('canvas');
    if (nothingRevealed(fogSteps())) {
      canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
      monitorState('blank'); return;
    }
    monitorState('loading');
    try {
      const view = await json(base() + '/player' + suffix());
      if (monitorKey !== key) return;
      if (view.revision !== data.revision || view.map_revision !== data.map_revision) {
        monitorKey = ''; return;
      }
      canvas.width = 192;
      canvas.height = Math.max(1, Math.round(192 * image.naturalHeight / image.naturalWidth));
      paintPlayerMap(view, canvas, canvas.width, canvas.height);
      monitorState('ready');
    } catch {
      if (monitorKey === key) { monitorKey = ''; monitorState('disconnected'); }
    }
  }
  function drawFog() {
    if (!data || !image.naturalWidth) return;
    const canvas = node('tabletop-fog'); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    canvas.hidden = !player && !node('tabletop-show-fog').checked;
    const steps = fogSteps();
    paint.paint(canvas.getContext('2d'), canvas.width, canvas.height, steps);
    if (player) {
      const empty = node('tabletop-player-empty');
      empty.dataset.i18n = 'Nothing revealed yet';
      empty.textContent = t(empty.dataset.i18n);
      empty.hidden = !nothingRevealed(steps);
    } else updateMonitor();
  }
  /* An area's outline in sheet pixels (world/tabletop.py template): a
     circle round its origin, a cone as wide at its end as it is long, a line
     one cell wide, a square with the origin at a corner. */
  function areaPath(c, row, width, height) {
    const ax = row.x / 100 * width, ay = row.y / 100 * height, bx = row.to_x / 100 * width, by = row.to_y / 100 * height;
    const dx = bx - ax, dy = by - ay, length = Math.hypot(dx, dy);
    c.beginPath();
    if (row.shape === 'circle') c.arc(ax, ay, length, 0, Math.PI * 2);
    else if (row.shape === 'square') {
      const side = Math.max(Math.abs(dx), Math.abs(dy));
      c.rect(dx < 0 ? ax - side : ax, dy < 0 ? ay - side : ay, side, side);
    } else if (length > 0) {
      const ux = dx / length, uy = dy / length;
      const half = row.shape === 'cone' ? length / 2 : width / data.grid.columns / 2;
      const start = row.shape === 'cone' ? 0 : half;
      c.moveTo(ax - uy * start, ay + ux * start); c.lineTo(bx - uy * half, by + ux * half);
      c.lineTo(bx + uy * half, by - ux * half); c.lineTo(ax + uy * start, ay - ux * start); c.closePath();
    }
  }
  function areaSize(row) {
    const a = {x: row.x, y: row.y}, b = {x: row.to_x, y: row.to_y};
    if (row.shape !== 'square') return measure(a, b, true);
    const across = data.grid.columns * data.grid.cell_size, aspect = image.naturalWidth / image.naturalHeight;
    return Math.max(Math.abs(b.x - a.x) / 100 * across, Math.abs(b.y - a.y) / 100 * across / aspect);
  }
  const AREA_NAMES = {circle: 'Circle, {size} radius', cone: 'Cone, {size} long', line: 'Line, {size} long', square: 'Square, {size} a side'};
  function areaLabel(row) {
    const size = areaSize(row);
    const name = t(AREA_NAMES[row.shape], {size: `${Number(size.toFixed(1))} ${data.grid.unit}`});
    return row.label ? `${row.label} · ${name}` : name;
  }
  /* Where an area's mark is written: a circle's centre, halfway along a cone
     or a line, a square's middle. */
  function areaMiddle(row, width, height) {
    const ax = row.x / 100 * width, ay = row.y / 100 * height, bx = row.to_x / 100 * width, by = row.to_y / 100 * height;
    if (row.shape === 'circle') return [ax, ay];
    if (row.shape !== 'square') return [(ax + bx) / 2, (ay + by) / 2];
    const side = Math.max(Math.abs(bx - ax), Math.abs(by - ay));
    return [ax + Math.sign(bx - ax || 1) * side / 2, ay + Math.sign(by - ay || 1) * side / 2];
  }
  function areaMark(c, row, width, height) {
    if (!row.label) return;
    const [x, y] = areaMiddle(row, width, height), size = Math.max(14, Math.round(width / data.grid.columns / 1.8));
    c.save(); c.font = `600 ${size}px sans-serif`; c.textAlign = 'center'; c.textBaseline = 'middle';
    c.lineWidth = Math.max(3, size / 4); c.strokeStyle = '#10141d'; c.strokeText(row.label, x, y);
    c.fillStyle = '#ffffff'; c.fillText(row.label, x, y); c.restore();
  }
  // The marks offered under the Area tool; any other words may be typed.
  const AREA_MARKS = ['Difficult terrain', 'Fire', 'Darkness', 'Fog', 'Web', 'Ice', 'Spikes', 'Deep water', 'Trap'];
  function areaMarks() {
    node('tabletop-area-labels').replaceChildren(...AREA_MARKS.map(mark => new Option(t(mark))));
  }
  function drawTemplates() {
    if (!data || !image.naturalWidth) return;
    const canvas = node('tabletop-templates'); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    const c = canvas.getContext('2d');
    c.lineWidth = Math.max(2, canvas.width / 400);
    for (const row of data.state.templates || []) {
      c.strokeStyle = row.color; c.fillStyle = row.color + '40'; areaPath(c, row, canvas.width, canvas.height); c.fill(); c.stroke();
      areaMark(c, row, canvas.width, canvas.height);
    }
  }
  /* Pen strokes, under the players' fog like the areas, so the players
     see a drawing only where they have explored. */
  function strokePath(c, row, width, height) {
    c.lineWidth = row.width * width / 400; c.lineCap = 'round'; c.lineJoin = 'round';
    c.beginPath();
    row.points.forEach(([x, y], i) => c[i ? 'lineTo' : 'moveTo'](x / 100 * width, y / 100 * height));
    if (row.points.length === 1) c.lineTo(row.points[0][0] / 100 * width + .01, row.points[0][1] / 100 * height);
  }
  function drawDrawings() {
    if (!data || !image.naturalWidth) return;
    const canvas = node('tabletop-drawings'); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    const c = canvas.getContext('2d');
    for (const row of data.state.drawings || []) {c.strokeStyle = row.color; strokePath(c, row, canvas.width, canvas.height); c.stroke();}
  }
  /* The drawing under a point, the latest first, for the eraser. */
  function strokeAt(at) {
    const c = node('tabletop-drawings').getContext('2d'), width = image.naturalWidth, height = image.naturalHeight;
    return [...data.state.drawings].reverse().find(row => {
      strokePath(c, row, width, height);
      c.lineWidth = Math.max(c.lineWidth, 6) + 12 / Math.max(.3, zoom);
      return c.isPointInStroke(at.x / 100 * width, at.y / 100 * height);
    });
  }
  /* A stroke keeps at most 400 points (world/tabletop.py): a long one keeps
     every so many, with its last. */
  function strokePoints(points) {
    const rounded = points.map(p => [Number(p.x.toFixed(3)), Number(p.y.toFixed(3))]);
    if (rounded.length <= 400) return rounded;
    const step = (rounded.length - 1) / 399;
    return Array.from({length: 400}, (_, i) => rounded[Math.round(i * step)]);
  }
  /* Pinned notes. The game master's pins open the note; the players' window
     shows the shown ones, and opens a note when it is newly shown. */
  function drawPins() {
    const layer = node('tabletop-pins'); layer.replaceChildren();
    if (!data) return;
    for (const row of data.state.pins || []) {
      const el = document.createElement(player ? 'div' : 'button');
      el.className = 'tabletop-pin'; el.dataset.pin = row.id;
      el.style.left = row.x + '%'; el.style.top = row.y + '%';
      el.textContent = row.title;
      if (!player) {
        el.type = 'button'; el.classList.toggle('is-hidden', !row.shown);
        el.setAttribute('aria-label', t(row.shown ? '{title} · shown to the players' : '{title} · GM only', {title: row.title}));
        el.disabled = busy || loading;
        el.addEventListener('click', () => openPin(row));
      }
      layer.append(el);
    }
  }
  function drawPinList() {
    const list = node('tabletop-pin-list'); list.replaceChildren();
    for (const row of data.state.pins) {
      const el = button(`${row.title} · ${t(row.shown ? 'Shown to the players' : 'GM only')}`, () => openPin(row));
      el.dataset.pinRow = row.id; list.append(el);
    }
    if (!data.state.pins.length) list.textContent = t('No notes pinned yet.');
  }
  function openPin(row) {
    if (busy || loading) return;
    pinDraft = {...row};
    node('tabletop-pin-title').value = row.title; node('tabletop-pin-text').value = row.text; node('tabletop-pin-shown').checked = row.shown;
    node('tabletop-pin-remove').hidden = !row.id;
    node('tabletop-pin-form').hidden = false; tab('fog'); node('tabletop-pin-title').focus();
  }
  function closePin() {pinDraft = null; node('tabletop-pin-form').hidden = true;}
  function drawPointers(rows) {
    const layer = node('tabletop-pings');
    for (const row of rows || []) {
      if (seenPings.has(row.id)) continue;
      seenPings.add(row.id);
      const ping = document.createElement('span'); ping.className = 'tabletop-ping is-pointer';
      ping.style.left = row.x + '%'; ping.style.top = row.y + '%';
      const label = document.createElement('span'); label.textContent = t('Game master'); ping.append(label);
      layer.append(ping); setTimeout(() => ping.remove(), 4000);
    }
  }
  /* How the game master shows the players' screen (world/tabletop.py
     show_display): a held screen covers everything with its picture and
     caption, and a place to look at moves the view once. */
  let shownView = '', heldPicture = '';
  function showDisplay(value) {
    const hold = value?.hold || null;
    node('tabletop-player-hold').hidden = !hold;
    if (hold) {
      node('tabletop-player-hold-caption').textContent = hold.caption;
      const picture = node('tabletop-player-hold-picture');
      picture.hidden = !hold.picture;
      if (hold.picture && hold.picture !== heldPicture) picture.src = `${base()}/hold-picture?document=${encodeURIComponent(map)}&floor=${data.floor}&v=${hold.picture}`;
      heldPicture = hold.picture;
    }
    const view = value?.view;
    if (view && view.id !== shownView && image.naturalWidth) {shownView = view.id; lookAt(view);}
    if (player) playerAmbience(value?.ambience || null);
  }
  /* The table's ambience (tabletop-ambience.js). The desk reads the scene
     (world/tabletop_ambience.py), chooses each layer, lays the game
     master's own settings over that and sends only the choice; the desk,
     the player window and every player's device make the sound themselves.
     Audio starts only after a click on the page, as browsers require. */
  const sound = window.CartoVoxAmbience;
  const LAYER_NAMES = {wind: 'Wind', rain: 'Rain', surf: 'Sea surf', river: 'River or stream', birds: 'Birds and insects by day',
    night: 'Crickets and owls by night', cave: 'Cave drips', city: 'Town murmur and bells', fire: 'Fire crackle'};
  const SETTING_NAMES = {auto: 'Auto', off: 'Off', low: 'Faint', medium: 'Medium', high: 'Loud'};
  const CONDITIONS = {clear: 'clear', rain: 'rain', snow: 'snow', storm: 'a storm', heat: 'heat'};
  let ambienceReading = null, ambienceOverrides = {}, ambienceSent = '', ambienceTimer = null;
  let ambienceEngine = null, ambiencePlayed = null, hearing = !player;
  const soundsAllowed = () => preferences.get().workspace?.sounds !== false;
  /* Play a message on this device, or fade it out. */
  function hearAmbience(value) {
    ambiencePlayed = value || null;
    const audible = Boolean(value?.on) && hearing && soundsAllowed();
    if (!ambienceEngine && !audible) return;
    if (!ambienceEngine) ambienceEngine = sound.start(window);
    ambienceEngine?.apply(audible ? value : null);
  }
  // A page opened with the ambience already on starts it at the first click.
  document.addEventListener('pointerdown', () => {if (ambiencePlayed) hearAmbience(ambiencePlayed);}, {once: true, capture: true});
  addEventListener('atlas:preferences-changed', () => {
    if (!player) node('tabletop-ambience-muted').hidden = soundsAllowed();
    hearAmbience(ambiencePlayed);
  });
  /* The player window: the game master's ambience, heard once asked for. */
  function playerAmbience(value) {
    const hear = node('tabletop-hear');
    hear.hidden = !value?.on;
    hear.setAttribute('aria-pressed', String(hearing));
    hearAmbience(value);
  }
  function ambienceChoice() {
    const chosen = sound.chooseLayers(ambienceReading, {weather: node('tabletop-ambience-weather').value, time: node('tabletop-ambience-time').value});
    return {chosen, mixed: sound.mix(chosen, ambienceOverrides)};
  }
  function windWords(speed) {
    return speed < 2 ? 'calm' : speed < 5 ? 'a light breeze' : speed < 9 ? 'a fresh wind' : speed < 14 ? 'a strong wind' : 'a gale';
  }
  /* What the ambience is chosen from, in words, and each layer's row. */
  function drawAmbience() {
    if (player) return;
    const reading = ambienceReading, said = [];
    const place = reading?.place, scene = reading?.scene || {};
    if (!reading) said.push(t('Open a scene to hear its ambience.'));
    else if (!place) said.push(t('This scene is linked to no place, so its sound comes from the map alone.'));
    else {
      const where = [place.biome ? t(place.biome) : t('Open ground')];
      if (place.coastal) where.push(t('on the coast'));
      if (place.river) where.push(t('by a river'));
      if (place.settlement) where.push(t(place.settlement));
      said.push(where.join(' · ') + '.');
    }
    const inside = [];
    if (scene.cave || scene.below) inside.push(t('under the ground'));
    if (scene.fire) inside.push(t('a fire burning'));
    if (scene.night) inside.push(t('dark lighting'));
    if (inside.length) said.push(t('The map: {things}.', {things: inside.join(', ')}));
    const day = reading?.weather;
    if (place && day) {
      said.push(t('The day\'s weather: {condition}, {wind}.', {condition: t(CONDITIONS[day.condition] || day.condition), wind: t(windWords(day.wind_ms ?? 0))}));
      said.push(reading.day?.campaign ? t('Read on {campaign}\'s clock.', {campaign: reading.day.campaign})
        : t('Read on the year\'s first day; link a campaign to follow its clock.'));
    } else if (place) said.push(t('This world has no weather year to read; choose the weather above.'));
    node('tabletop-ambience-reading').textContent = said.join(' ');
    const {chosen, mixed} = ambienceChoice(), rows = node('tabletop-ambience-layers');
    if (rows.children.length !== sound.LAYERS.length) {
      rows.replaceChildren(...sound.LAYERS.map(name => {
        const row = document.createElement('label'), title = document.createElement('span'), level = document.createElement('small');
        const select = document.createElement('select');
        select.dataset.ambienceLayer = name;
        select.append(...Object.keys(sound.OVERRIDES).map(value => new Option('', value)));
        level.dataset.ambienceLevel = name;
        row.append(title, select, level);
        return row;
      }));
    }
    for (const row of rows.children) {
      const select = row.querySelector('select'), name = select.dataset.ambienceLayer;
      row.querySelector('span').textContent = t(LAYER_NAMES[name]);
      [...select.options].forEach(option => {option.textContent = t(SETTING_NAMES[option.value]);});
      select.value = ambienceOverrides[name] || 'auto';
      row.querySelector('small').textContent = mixed.layers[name] > 0 ? t('{percent}%', {percent: Math.round(mixed.layers[name] * 100)}) : t('silent');
      row.classList.toggle('is-chosen', chosen.layers[name] > 0);
    }
    node('tabletop-ambience-muted').hidden = soundsAllowed();
  }
  /* Send the choice to the players when it changes, a moment after the
     last change, and play it here. */
  function sendAmbience() {
    if (player || !data) return;
    const {mixed} = ambienceChoice();
    const value = sound.message({on: node('tabletop-ambience-on').checked, volume: Number(node('tabletop-ambience-volume').value) / 100, ...mixed});
    hearing = node('tabletop-ambience-monitor').checked;
    hearAmbience(value);
    drawAmbience();
    const key = JSON.stringify([scene, map, data.floor, value]);
    // Nothing to tell a table that has never had any ambience.
    if (key === ambienceSent || (!value.on && !data.display?.ambience)) return;
    clearTimeout(ambienceTimer);
    ambienceTimer = setTimeout(async () => {
      if (!data || busy || loading) {ambienceTimer = setTimeout(sendAmbience, 400); return;}
      try {
        const answer = await json(base(), {action: 'ambience', document: map, floor: data.floor, ambience: value});
        data.display = answer.display; ambienceSent = key; announceDisplay('ambience');
      } catch (error) {status(error.message);}
    }, 300);
  }
  /* A scene opened (or its campaign changed): read what it sounds like. A
     table whose ambience the players already hear keeps it going. */
  async function readAmbience(version) {
    if (player || !data) return;
    const playing = data.display?.ambience;
    if (playing?.on && !node('tabletop-ambience-on').checked) {
      node('tabletop-ambience-on').checked = true;
      node('tabletop-ambience-volume').value = Math.round(playing.volume * 100);
    }
    try {
      const reading = await json(base() + '/ambience' + suffix());
      if (version !== epoch) return;
      ambienceReading = reading;
    } catch (_) {ambienceReading = null;}
    sendAmbience();
  }
  /* What the desk is looking at, as the centre and the share of the sheet's
     width it shows, and the same place brought into another window's view. */
  function lookingAt() {
    const width = image.naturalWidth * zoom, height = image.naturalHeight * zoom;
    const clamp = n => Math.max(0, Math.min(100, Number(n.toFixed(3))));
    return {x: clamp((board.clientWidth / 2 - offset.x) / width * 100), y: clamp((board.clientHeight / 2 - offset.y) / height * 100),
      span: Math.max(1, Math.min(400, Number((board.clientWidth / width * 100).toFixed(3))))};
  }
  function lookAt(view) {
    zoom = Math.min(fitScale * 10, Math.max(fitScale * .5, board.clientWidth / (image.naturalWidth * view.span / 100)));
    offset = {x: board.clientWidth / 2 - view.x / 100 * image.naturalWidth * zoom, y: board.clientHeight / 2 - view.y / 100 * image.naturalHeight * zoom};
    transform();
  }
  async function screenCommand(command, message) {
    if (!data || busy || loading) return;
    try {
      const value = await json(base(), {document: map, floor: data.floor, ...command});
      data.display = value.display; drawHold(); updateMonitor(); announceDisplay(command.action); status(message);
    } catch (error) {status(error.message);}
  }
  function drawHold() {
    const held = Boolean(data?.display?.hold);
    node('tabletop-hold').hidden = held; node('tabletop-hold-release').hidden = !held;
  }
  /* A picture for the held screen, made small enough to send: at most 1,600
     pixels across, as a JPEG. */
  async function holdPicture(file) {
    if (!file) return null;
    let bitmap;
    try {bitmap = await createImageBitmap(file);} catch (_) {throw Error(t('The picture could not be read'));}
    const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale)); canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', .85);
  }
  /* The placed area under a point, the topmost first, for dragging it. */
  function areaAt(at) {
    const c = node('tabletop-templates').getContext('2d'), width = image.naturalWidth, height = image.naturalHeight;
    return [...data.state.templates].reverse().find(row => {areaPath(c, row, width, height); return c.isPointInPath(at.x / 100 * width, at.y / 100 * height);});
  }
  /* The same area turned about its origin, measured on the sheet so a
     non-square map does not shear it. */
  function turnArea(row, degrees) {
    const width = image.naturalWidth, height = image.naturalHeight, angle = degrees * Math.PI / 180;
    const dx = (row.to_x - row.x) / 100 * width, dy = (row.to_y - row.y) / 100 * height;
    const clamp = n => Math.max(0, Math.min(100, Number(n.toFixed(4))));
    return {...row, to_x: clamp(row.x + (dx * Math.cos(angle) - dy * Math.sin(angle)) / width * 100),
      to_y: clamp(row.y + (dx * Math.sin(angle) + dy * Math.cos(angle)) / height * 100)};
  }
  function shiftArea(row, from, to) {
    const dx = Math.max(-Math.min(row.x, row.to_x), Math.min(100 - Math.max(row.x, row.to_x), to.x - from.x));
    const dy = Math.max(-Math.min(row.y, row.to_y), Math.min(100 - Math.max(row.y, row.to_y), to.y - from.y));
    return {...row, x: row.x + dx, y: row.y + dy, to_x: row.to_x + dx, to_y: row.to_y + dy};
  }
  function drawTemplateList() {
    const list = node('tabletop-template-list'); list.replaceChildren();
    for (const row of data.state.templates) {
      const div = document.createElement('div'); div.className = 'tabletop-template-row';
      const label = document.createElement('span'); label.textContent = areaLabel(row);
      const colour = document.createElement('input'); colour.type = 'color'; colour.value = row.color; colour.dataset.area = row.id;
      colour.setAttribute('aria-label', t('Colour of {area}', {area: label.textContent}));
      colour.addEventListener('change', () => change({action: 'template-update', template: {...row, color: colour.value}}, t('Area colour saved.')));
      const turns = [[-15, '↺'], [15, '↻']].map(([degrees, mark]) => {
        const el = button(mark, () => change({action: 'template-update', template: turnArea(row, degrees)}, t('Area turned.')));
        el.className = 'btn btn-ghost btn-sm'; el.dataset.areaTurn = `${row.id}:${degrees}`;
        el.setAttribute('aria-label', t(degrees < 0 ? 'Turn {area} left' : 'Turn {area} right', {area: label.textContent}));
        el.disabled = row.shape === 'circle';
        return el;
      });
      const move = button('✥', () => {});
      move.className = 'btn btn-ghost btn-sm'; move.dataset.areaMove = row.id;
      move.setAttribute('aria-label', t('Move {area} with the arrow keys', {area: label.textContent}));
      move.title = t('Focus and press the arrow keys to move the area; Shift for bigger steps');
      move.addEventListener('keydown', event => moveAreaByKey(event, row.id));
      const remove = button(t('Remove'), () => change({action: 'template-remove', id: row.id}, t('Area removed.')));
      remove.className = 'btn btn-ghost btn-sm'; remove.dataset.areaRemove = row.id; remove.setAttribute('aria-label', t('Remove {area}', {area: label.textContent}));
      div.append(label, colour, move, ...turns, remove); list.append(div);
    }
  }
  /* The keyboard's way to drag an area: each arrow moves it a step on the
     table at once, saved when the keys stop, and the focus comes back to
     the redrawn row's Move button. */
  let areaMoveTimer = null;
  function moveAreaByKey(event, id) {
    const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
    const row = data?.state?.templates?.find(item => item.id === id);
    if (!delta || !row || busy || player) return;
    event.preventDefault();
    const size = event.shiftKey ? 5 : 1;
    const moved = shiftArea(row, {x: 0, y: 0}, {x: delta[0] * size, y: delta[1] * size});
    Object.assign(row, moved);
    drawTemplates();
    clearTimeout(areaMoveTimer);
    areaMoveTimer = setTimeout(async () => {
      await change({action: 'template-update', template: {...row}}, t('Area moved.'));
      node('tabletop-template-list')?.querySelector(`[data-area-move="${CSS.escape(id)}"]`)?.focus();
    }, 400);
  }
  function button(text, onClick) {
    const el = document.createElement('button'); el.type = 'button'; el.textContent = text; el.addEventListener('click', onClick); return el;
  }
  function drawTokens() {
    if (!data) return;
    const layer = node('tabletop-tokens'); layer.replaceChildren();
    for (const row of data.state.tokens) {
      window.CartoVoxTokenMarks?.under(layer, row, data.grid, activeSlot(row));
      const el = document.createElement(player ? 'div' : 'button');
      if (!player) el.type = 'button';
      el.className = 'tabletop-token'; el.dataset.token = row.id;
      el.style.left = row.x + '%'; el.style.top = row.y + '%'; el.style.width = row.size / data.grid.columns * 100 + '%';
      el.style.setProperty('--token-color', row.color);
      el.classList.toggle('is-hidden', !player && !row.visible); el.classList.toggle('is-selected', !player && row.id === selected); el.classList.toggle('is-active', row.id === data.state.active);
      const name = player ? row.label : row.name;
      if (row.token_image) {
        el.classList.add('has-token-image');
        const img = document.createElement('img');
        img.className = 'tabletop-token-img';
        img.src = row.token_image;
        img.alt = '';
        el.append(img);
      } else {
        el.textContent = name.split(/\s+/).map(word => word[0]).slice(0, 2).join('');
      }
      el.title = name + (row.conditions.length ? ' · ' + conditionText(row.conditions) : ''); el.setAttribute('aria-label', name);
      const label = document.createElement('span'); label.className = 'tabletop-token-label'; label.textContent = name;
      el.classList.toggle('is-defeated', Boolean(row.defeated));
      el.append(label);
      window.CartoVoxTokenMarks?.on(el, row, data.grid);
      // The game master's health bar; players see one only for a token whose
      // health is shared, as a share of its maximum, never its hit points.
      const share = player ? row.health : health(row) && Math.max(0, Math.min(1, row.hp / row.max_hp)) * 100;
      const state = player ? (share === undefined ? null : share <= 0 ? 'down' : share <= 50 ? 'bloodied' : 'healthy') : health(row);
      if (state) {
        const bar = document.createElement('span'); bar.className = 'tabletop-token-hp'; bar.dataset.health = state;
        bar.style.setProperty('--hp', share + '%');
        el.append(bar);
      }
      layer.append(el);
      if (!player) el.addEventListener('click', () => selectToken(row.id));
    }
    window.CartoVoxTokenMarks?.spreadLabels(layer);
  }
  /* Conditions as the players read them ("Poisoned (2)") and as the form
     types them ("Poisoned 2"); world/tabletop.py conditions() reads both. */
  function conditionText(rows, typed = false) {
    return rows.map(row => row.rounds ? (typed ? `${row.name} ${row.rounds}` : t('{name} ({rounds})', row)) : row.name).join(', ');
  }
  function conditionChips(row) {
    const list = document.createElement('span'); list.className = 'tabletop-condition-chips';
    row.conditions.forEach((item, index) => {
      const chip = document.createElement('span'); chip.className = 'tabletop-condition-chip';
      chip.textContent = item.rounds ? t('{name} ({rounds})', item) : item.name;
      if (item.rounds) chip.title = t('{rounds} rounds left; one goes at the start of each of its turns', item);
      const remove = button('×', () => change({action: 'conditions', id: row.id, conditions: row.conditions.filter((_, i) => i !== index)}, t('Condition removed.')));
      remove.setAttribute('aria-label', t('Remove {condition}', {condition: item.name}));
      chip.append(remove); list.append(chip);
    });
    return list;
  }
  /* Healthy above half, bloodied at half or less, down at zero, as the
     tabletops' trackers colour them; null without hit points to read. */
  function health(row) {
    if (row.hp === null || row.hp === undefined || !(row.max_hp > 0)) return null;
    return row.hp <= 0 ? 'down' : row.hp * 2 <= row.max_hp ? 'bloodied' : 'healthy';
  }
  /* "-8" hurts, "+5" heals, "t5" gives temporary hit points, a bare number
     sets the hit points. */
  function hpCommand(text) {
    const value = String(text).trim().replace('−', '-');
    let match = /^t\s*(\d+(?:\.\d+)?)$/i.exec(value);
    if (match) return {temp_hp: Number(match[1])};
    match = /^([+-])\s*(\d+(?:\.\d+)?)$/.exec(value);
    if (match) return {delta: Number(match[2]) * (match[1] === '-' ? -1 : 1)};
    match = /^\d+(?:\.\d+)?$/.exec(value);
    return match ? {hp: Number(value)} : null;
  }
  function turnRow(row) {
    const li = document.createElement('li');
    li.className = 'tabletop-turn-row';
    li.classList.toggle('is-active', activeSlot(row));
    li.classList.toggle('is-defeated', row.defeated);
    li.classList.toggle('is-grouped', Boolean(row.group));
    const name = button(`${row.initiative} · ${row.group ? row.group + ' · ' : ''}${row.name}`, () => selectToken(row.id));
    name.className = 'tabletop-turn-name'; name.dataset.turnToken = row.id;
    const hp = document.createElement('input');
    hp.className = 'tabletop-turn-hp'; hp.inputMode = 'text'; hp.maxLength = 12; hp.dataset.turnHp = row.id;
    hp.placeholder = (row.hp === null ? t('HP') : row.max_hp ? `${row.hp}/${row.max_hp}` : String(row.hp)) + (row.temp_hp ? ` +${row.temp_hp}` : '');
    hp.setAttribute('aria-label', t('Hit points of {name}: type -8 to hurt, +5 to heal, t5 for temporary hit points', {name: row.name}));
    const state = health(row);
    if (state) hp.dataset.health = state;
    hp.addEventListener('keydown', event => {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      const command = hpCommand(hp.value);
      if (!command) {status('Type -8 to hurt, +5 to heal, t5 for temporary hit points, or a number to set the hit points.'); return;}
      change({action: 'hp', id: row.id, ...command}, command.temp_hp !== undefined ? t('Temporary hit points set.') : command.hp !== undefined ? t('Hit points set.') : command.delta < 0 ? t('Harm applied.') : t('Healing applied.'));
    });
    const defeated = document.createElement('label'); defeated.className = 'tabletop-check tabletop-turn-defeated';
    const box = document.createElement('input'); box.type = 'checkbox'; box.checked = row.defeated; box.dataset.turnDefeated = row.id;
    box.addEventListener('change', () => change({action: 'defeated', id: row.id, defeated: box.checked}, box.checked ? t('Marked defeated; its turns are passed over.') : t('Back in the fight.')));
    defeated.append(box, document.createTextNode(' ' + t('Defeated')));
    li.append(name, hp, defeated);
    if (row.conditions.length) li.append(conditionChips(row));
    return li;
  }
  /* A group shares its turn (world/tabletop.py _slots): every member of the
     active token's group at its initiative reads as acting. */
  function activeSlot(row) {
    const active = data.state.tokens.find(item => item.id === data.state.active);
    return Boolean(active) && (row.id === active.id || (Boolean(active.group) && row.group === active.group && row.initiative === active.initiative));
  }
  function drawDoors() {
    node('tabletop-door-markers').replaceChildren();
    if (player || !data) return;
    for (const row of data.doors) {
      const el = button(row.state === 'open' ? '○' : '▣', () => change({action: 'door', id: row.id, state: row.state === 'open' ? 'closed' : 'open'}, row.state === 'open' ? t('Door closed.') : t('Door opened.')));
      el.className = 'tabletop-door-marker'; el.dataset.state = row.state; el.style.left = row.x + '%'; el.style.top = row.y + '%'; el.title = row.name + ' · ' + t(row.state);
      el.setAttribute('aria-label', t('{name} · {state}. Toggle door', {name: row.name, state: t(row.state)})); el.disabled = busy || loading;
      el.dataset.door = row.id;
      node('tabletop-door-markers').append(el);
    }
  }
  function rollText(row) {return `${row.by ? row.by + ' · ' : ''}${row.expression}: ${row.values.join(/k[hl]/.test(row.expression) ? ', ' : ' + ')}${row.modifier ? (row.modifier > 0 ? ' + ' : ' − ') + Math.abs(row.modifier) : ''} = ${row.total}`;}
  function drawLists() {
    if (player || !data) return;
    node('tabletop-token-list').replaceChildren();
    for (const row of data.state.tokens) {
      const el = button(`${row.name} · ${t(row.visible ? 'shared when revealed' : 'GM only')}${row.hp === null ? '' : ' · ' + t('HP {hp}', {hp: row.hp})}`, () => selectToken(row.id));
      el.setAttribute('aria-pressed', String(selected === row.id)); el.dataset.tokenRow = row.id; node('tabletop-token-list').append(el);
    }
    if (!data.state.tokens.length) node('tabletop-token-list').textContent = t('No tokens yet.');
    node('tabletop-turn-list').replaceChildren();
    [...data.state.tokens].filter(row => row.initiative !== null).sort((a, b) => b.initiative - a.initiative || a.group.localeCompare(b.group) || a.id.localeCompare(b.id))
      .forEach(row => node('tabletop-turn-list').append(turnRow(row)));
    node('tabletop-round').textContent = data.state.round ? t('· round {round}', {round: data.state.round}) : '';
    node('tabletop-rolls').replaceChildren();
    [...data.state.log].reverse().forEach(row => {const li = document.createElement('li'); li.textContent = rollText(row) + (' · ' + t(row.public ? 'Shared' : 'GM only')); node('tabletop-rolls').append(li);});
    node('tabletop-doors').replaceChildren();
    for (const row of data.doors) {
      const div = document.createElement('div'); div.className = 'tabletop-door-row'; const label = document.createElement('span'); label.textContent = row.name || t('Door');
      const select = document.createElement('select'); select.setAttribute('aria-label', t('{name} state', {name: label.textContent})); select.dataset.door = row.id;
      ['closed', 'open', 'locked', 'secret'].forEach(state => select.add(new Option(t(state), state))); select.value = row.state;
      select.addEventListener('change', () => change({action: 'door', id: row.id, state: select.value}, t('Door state saved.')));
      div.append(label, select); node('tabletop-doors').append(div);
    }
    if (!data.doors.length) node('tabletop-doors').textContent = t('No authored doors on this floor.');
    drawTemplateList(); drawPinList(); drawHold();
    node('tabletop-drawing-count').textContent = data.state.drawings.length ? t('{count} drawings on the table', {count: data.state.drawings.length}) : t('No drawings yet.');
    node('tabletop-recap-count').textContent = t('{count} moments kept for the recap', {count: data.state.events.length});
    node('tabletop-snap').checked = data.state.snap; node('tabletop-visibility').value = data.state.visibility;
    if (!notesDirty) node('tabletop-notes').value = data.state.notes;
    document.querySelectorAll('.tabletop-unit').forEach(el => {el.textContent = data.grid.unit;});
    drawDoors(); controls();
  }
  function drawPlayerInfo() {
    if (!player || !data) return;
    const active = data.state.tokens.find(row => row.id === data.state.active);
    node('tabletop-player-turn').textContent = data.state.round ? t('Round {round}', {round: data.state.round}) + (active ? ' · ' + t("{name}'s turn", {name: active.label}) : '') : '';
    // The turn order the players may know (world/tabletop.py): the tokens
    // they can see, a group once, the one acting marked.
    const order = node('tabletop-player-order'); order.replaceChildren();
    for (const slot of data.state.round ? data.state.order || [] : []) {
      const rows = slot.map(id => data.state.tokens.find(row => row.id === id)).filter(Boolean);
      if (!rows.length) continue;
      const labels = [...new Set(rows.map(row => row.label))];
      const li = document.createElement('li');
      li.textContent = labels.length === 1 && rows.length > 1 ? t('{name} ×{count}', {name: labels[0], count: rows.length}) : labels.join(', ');
      li.classList.toggle('is-active', slot.includes(data.state.active));
      li.classList.toggle('is-defeated', rows.every(row => row.defeated));
      order.append(li);
    }
    node('tabletop-player-rolls').replaceChildren();
    data.state.log.slice(-3).forEach(row => {const li = document.createElement('li'); li.textContent = rollText(row); node('tabletop-player-rolls').append(li);});
    node('tabletop-player-info').hidden = !data.state.round && !data.state.log.length;
    drawNoteCard();
  }
  /* A note the game master has just shown opens on the player window, until
     another is shown, it is hidden again, or a minute passes. */
  function drawNoteCard() {
    const pins = data.state.pins || [];
    for (const id of [...seenNotes]) if (!pins.some(row => row.id === id)) seenNotes.delete(id);
    const fresh = pins.filter(row => !seenNotes.has(row.id));
    fresh.forEach(row => seenNotes.add(row.id));
    if (notesKnown && fresh.length) {
      noteCard = fresh[fresh.length - 1].id;
      clearTimeout(noteTimer);
      noteTimer = setTimeout(() => {noteCard = null; if (data) drawNoteCard();}, 60000);
    }
    notesKnown = true;
    const note = pins.find(row => row.id === noteCard);
    node('tabletop-player-note').hidden = !note;
    if (note) {node('tabletop-player-note-title').textContent = note.title; node('tabletop-player-note-text').textContent = note.text;}
  }
  function sync() {
    if (!data) return;
    node('tabletop-scale').textContent = t('Floor {floor} · {size} {unit} per cell', {floor: data.floor, size: data.grid.cell_size, unit: data.grid.unit}) + (data.grid.grid === 'none' ? ' · ' + t('gridless') : '');
    drawFog(); drawTemplates(); drawDrawings(); drawPins(); drawTokens(); drawLists(); drawPlayerInfo();
  }
  function updateTitle() {
    document.title = `${t(player ? 'Players' : 'Tabletop')} · ${player || !data ? 'CartoVox' : data.name + ' · CartoVox'}`;
  }
  addEventListener('atlas:interface-language-changed', event => {
    // Live UI is translated with t(), rather than the static marker observer.
    // Give it the same pronunciation, including English catalog-failure fallback.
    for (const id of ['tabletop-status', 'tabletop-save-state', 'tabletop-scale',
      'tabletop-measure', 'tabletop-token-list', 'tabletop-token-heading',
      'tabletop-token-source', 'tabletop-round', 'tabletop-rolls', 'tabletop-doors',
      'tabletop-door-markers', 'tabletop-related', 'tabletop-source',
      'tabletop-player-turn', 'tabletop-player-rolls', 'tabletop-player-order', 'tabletop-pin-list',
      'tabletop-drawing-count', 'tabletop-recap-count']) {
      node(id).lang = event.detail.failed ? 'en' : event.detail.language;
    }
    const source = node('tabletop-source').value;
    const choice = node('tabletop-scene').value;
    if (!player && sceneRows.length) choices(node('tabletop-scene'), sceneRows, choice, 'Choose a saved scene');
    if (!player) areaMarks();
    sync();
    if (!player && context && data) {relatedContext(); node('tabletop-source').value = source;}
    if (draft) node('tabletop-token-heading').textContent = t(selected ? 'Edit token' : 'New token');
    if (draft?.source) node('tabletop-token-source').textContent = t('Source: {source}', {source: draft.source});
    if (drag) guide();
    if (!player) controls();
    if (!player) drawInvite();
    if (!player && !node('tabletop-ambience').hidden) drawAmbience();
    if (!player && monitor.dataset.state) monitorState(monitor.dataset.state);
    updateTitle(); status(statusMessage.key, statusMessage.values);
  });
  async function render(version, reset = false) {
    const expected = `${scene}/${map}/${data.floor}/${data.render_key}`;
    if (expected === renderKey) return;
    const response = await fetch(base() + '/render', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Atlas-Session': sessionToken}, body: JSON.stringify({document: map, floor: data.floor})});
    if (!response.ok) throw Error((await response.json()).error || t('The scene could not be drawn.'));
    const url = URL.createObjectURL(await response.blob());
    if (version !== epoch) {URL.revokeObjectURL(url); return;}
    const next = new Image();
    await new Promise((resolve, reject) => {next.onload = resolve; next.onerror = () => reject(Error(t('The map image could not be read.'))); next.src = url;});
    if (version !== epoch) {URL.revokeObjectURL(url); return;}
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = url; image.src = url; renderKey = expected;
    await image.decode();
    sheet.style.width = image.naturalWidth + 'px'; sheet.style.height = image.naturalHeight + 'px';
    drawFog(); drawTemplates(); drawDrawings(); drawPins(); drawTokens(); // Paint the opaque player fog before showing a map.
    sheet.hidden = false; hideEmptyTable();
    if (reset) fit(); else transform();
    updateTitle();
  }
  /* Saving disables the inspector and redraws its lists, which would drop
     the keyboard's focus to the page: the control that had it, or its twin
     in the redrawn list, gets it back (shared-helpers.js keepFocus). */
  function change(command, message = 'Table saved.') {
    const keep = globalThis.AtlasHelpers?.keepFocus;
    return keep ? keep(document, () => save(command, message)) : save(command, message);
  }
  async function save(command, message) {
    if (busy || loading || !data || player) return false;
    busy = true; controls(); drawDoors(); status('Saving table…');
    try {
      const value = await json(base(), {revision: data.revision, document: map, floor: data.floor, map_revision: data.map_revision, ...command});
      data = value; floor = value.floor; sync(); announceDisplay(command.action);
      try {
        await render(epoch);
        // A token moved onto a linked stair went to the other floor's table.
        if (value.stairs) status('{token} took {stair} to floor {floor}. Choose that floor to see it.', value.stairs);
        else status(message);
      } catch (error) {status('{message} The picture could not refresh: {error}. Reload saved table to retry.', {message, error: error.message});}
      return true;
    } catch (error) {status(error.message); sync(); return false;}
    finally {busy = false; controls(); drawDoors(); drawPins();}
  }
  function fillToken(row) {
    draft = {...row}; selected = row.id || null;
    node('tabletop-token-heading').textContent = t(selected ? 'Edit token' : 'New token');
    const keys = ['name', 'label', 'kind', 'color', 'x', 'y', 'size', 'vision', 'hp', 'max_hp', 'temp_hp', 'initiative', 'initiative_bonus', 'group', 'notes', 'aura', 'aura_color', 'elevation', 'facing'];
    keys.forEach(key => {node('tabletop-token-' + key.replaceAll('_', '-')).value = row[key] ?? '';});
    node('tabletop-token-aura').value = row.aura || 0; node('tabletop-token-aura-color').value = row.aura_color || '#f6ce74';
    if (node('tabletop-token-image')) node('tabletop-token-image').value = row.token_image || '';
    node('tabletop-token-conditions').value = conditionText(row.conditions || [], true);
    node('tabletop-token-visible').checked = row.visible || false;
    node('tabletop-token-show-health').checked = row.show_health || false;
    node('tabletop-token-source').textContent = row.source ? t('Source: {source}', {source: row.source}) : '';
    const character = sameWorld(row.source_world, worldIdentity()) ? context?.characters.find(item => item.id === row.source) : null;
    node('tabletop-token-lore').hidden = !character || !context?.scene.link;
    if (character && context.scene.link) node('tabletop-token-lore').href = '/?' + new URLSearchParams({scene_world: context.scene.link.world_id, scene_page: character.path});
    node('tabletop-token-remove').hidden = !selected;
    quickNpc = null; node('tabletop-token-keep').hidden = true;
    showTokenForm(true); tokenDirty = false; tab('tokens'); drawTokens(); drawLists();
  }
  function selectToken(id) {
    if (busy || loading) return;
    if (tokenDirty) {status('Save or cancel the token edit first.'); return;}
    const row = data?.state.tokens.find(row => row.id === id);
    if (row) fillToken(row);
  }
  /* Where a new token goes: the middle of the sheet, or the next cell to the
     right that no token holds, so a second Add token is not hidden under
     the first. */
  function freeSpot() {
    const step = 100 / (data.grid.columns || 40);
    // Cell middles, as Snap leaves a token: the middle one, then rightwards.
    const middle = (Math.floor(50 / step) + 0.5) * step;
    const taken = data.state.tokens.map(row => [Number(row.x), Number(row.y)]);
    for (let i = 0; i < 12; i += 1) {
      const x = Math.min(100 - step / 2, middle + i * step);
      if (!taken.some(([tx, ty]) => Math.abs(tx - x) < step / 2 && Math.abs(ty - 50) < step * 2)) return {x, y: 50};
    }
    return {x: 50, y: 50};
  }
  function newToken(values = {}) {
    if (!data || busy || loading) return;
    if (tokenDirty) {status('Save or cancel the token edit first.'); return;}
    fillToken({name: t('New token'), label: t('Token'), color: '#ae7857', kind: 'npc', ...freeSpot(), size: 1, vision: 0, hp: null, max_hp: null, initiative: null, initiative_bonus: 0, defeated: false, conditions: [], notes: '', visible: false, source: '', temp_hp: null, group: '', show_health: false, ...values});
    tokenDirty = true; controls(); node('tabletop-token-name').focus();
  }
  function relatedContext() {
    if (!context || !data) return;
    node('tabletop-context').textContent = context.link.status === 'linked' ? context.link.message : t(context.link.message);
    node('tabletop-edit-scene').href = `/scene-studio.html?scene=${scene}`;
    const link = context.link.link, available = context.link.status === 'linked' || context.link.status === 'changed';
    node('tabletop-open-world').hidden = !available;
    if (available) node('tabletop-open-world').href = '/?' + new URLSearchParams({scene_world: link.world_id, scene_feature: link.feature_id || '', scene_region: link.region_id || '', scene_article: link.article_id || ''});
    node('tabletop-related').replaceChildren();
    const family = context.hierarchy;
    for (const row of [...(family.ancestors || []), ...(family.children || [])]) {
      const el = button(`${row.name} · ${t(family.children?.includes(row) ? 'Child scene' : 'Parent scene')}`, () => load(row.id, 'composition', null));
      node('tabletop-related').append(el);
    }
    node('tabletop-copy-party').hidden = !previousParty.length;
    node('tabletop-scene-pins').replaceChildren(); node('tabletop-imported-notes').replaceChildren();
    for (const pin of context.pins.filter(row => row.document === map)) {
      const destination = pin.destination;
      if (!destination && pin.target) {
        const el = button(pin.label + (pin.available ? '' : ' · ' + t('Unavailable')), () => load(pin.target.id));
        el.disabled = !pin.available; if (!pin.available) el.dataset.unavailable = ''; node('tabletop-scene-pins').append(el);
      } else if (destination && pin.available) {
        const el = document.createElement('a'); el.className = 'btn btn-ghost'; el.textContent = pin.label;
        if (destination.kind === 'article') el.href = '/?' + new URLSearchParams({scene_world: destination.world_id, scene_page: destination.path});
        else if (destination.kind === 'attachment') {el.href = `/api/worlds/${encodeURIComponent(destination.world_id)}/file/${destination.path.split('/').map(encodeURIComponent).join('/')}`; el.download = destination.name;}
        else el.href = '/scene-studio.html?' + new URLSearchParams({scene: pin.target?.id || scene, view: destination.view});
        node('tabletop-scene-pins').append(el);
      }
    }
    for (const note of context.imported_notes) {
      const details = document.createElement('details'), title = document.createElement('summary'), text = document.createElement('pre');
      title.textContent = note.name; text.textContent = note.text; text.style.whiteSpace = 'pre-wrap'; text.style.overflowWrap = 'anywhere';
      details.append(title, text); node('tabletop-imported-notes').append(details);
    }
    choices(node('tabletop-campaign'), context.campaigns, sameWorld(data.state.campaign_world, worldIdentity()) ? data.state.campaign : '', 'No campaign selected');
    sourceChoices();
  }
  function sourceChoices() {
    if (!context || !data) return;
    const campaign = context.campaigns.find(row => row.id === node('tabletop-campaign').value);
    node('tabletop-campaign-clock').textContent = campaign?.clock_label || '';
    const select = node('tabletop-source'); select.replaceChildren(new Option(t('Choose a character or campaign token'), ''));
    for (const row of context.characters) select.add(new Option(row.name + ' · ' + t('Character'), 'character:' + row.id));
    for (const row of campaign?.tokens || []) select.add(new Option(row.name + ' · ' + t('Campaign token'), 'campaign:' + row.id));
    for (const row of context.composed_tokens || []) select.add(new Option(row.name + ' · ' + t('Composed token'), 'composed:' + row.id));
    const imgSel = node('tabletop-token-image');
    if (imgSel) {
      const prevImg = imgSel.value;
      imgSel.replaceChildren(new Option(t('Initials disc (default)'), ''));
      for (const row of context.composed_tokens || []) imgSel.add(new Option(row.name, row.image_url));
      if ([...imgSel.options].some(o => o.value === prevImg)) imgSel.value = prevImg;
    }
    // The linked world's bestiary, strongest last.
    const creatures = node('tabletop-encounter-creature'), chosen = creatures.value;
    // A linked world with no creatures of the author's was told to link a
    // world, which it already was.
    const linked = ['linked', 'changed'].includes(context.link?.status);
    creatures.replaceChildren(new Option(context.creatures?.length ? t('Choose a creature')
      : linked ? t('This world’s bestiary has no creatures yet') : t('Link this scene to a world with a bestiary'), ''));
    for (const row of [...(context.creatures || [])].sort((a, b) => a.danger - b.danger || a.name.localeCompare(b.name))) {
      creatures.add(new Option(row.name + ' · ' + t('danger {danger}', {danger: row.danger}), row.id));
    }
    creatures.value = [...creatures.options].some(option => option.value === chosen) ? chosen : '';
  }
  async function load(id, document = 'composition', chosenFloor = null, {force = false} = {}) {
    if (busy || loading) return;
    if (!force && (tokenDirty || notesDirty)) {status('Save or cancel the open edits before changing tables.'); node('tabletop-scene').value = scene; node('tabletop-document').value = map; node('tabletop-floor').value = floor; return;}
    if (!goodScene(id)) {node('tabletop-scene').value = scene; status('Choose a saved scene above.'); return;}
    if (scene !== id || map !== document || (chosenFloor !== null && chosenFloor !== floor)) {
      previousParty = data?.state.tokens?.filter(row => row.kind === 'party').map(row => ({...row})) || [];
      previousWorld = worldIdentity(); previousCampaign = data?.state.campaign || '';
    }
    if (invite?.open && id !== scene) closeInvite(scene);
    const version = ++epoch; scene = id; map = document; floor = chosenFloor; data = null; context = null;
    node('tabletop-name').textContent = '';
    monitorKey = ''; monitorState('loading');
    loading = true; selected = null; draft = null; tokenDirty = notesDirty = false; renderKey = ''; drag = null;
    showTokenForm(false); sheet.hidden = true; hideEmptyTable(); closePin();
    controls(); status('Opening saved scene and table…');
    try {
      const results = await Promise.all([json(base() + suffix()), json(base() + '/context'), json(`/api/scenes/${scene}/map-documents`)]);
      if (version !== epoch) return;
      [data, context] = results; floor = data.floor;
      node('tabletop-name').textContent = context.scene.name;
      choices(node('tabletop-document'), results[2].documents, map);
      if (!sceneRows.some(row => row.id === scene)) {sceneRows.push(context.scene); choices(node('tabletop-scene'), sceneRows, scene, 'Choose a saved scene');}
      node('tabletop-scene').value = scene; node('tabletop-floor').value = floor;
      sync(); relatedContext(); await render(version, true); announceDisplay(); followInvite(); readAmbience(version);
      status('Table ready. Changes save as you finish each action.');
      keepLastTable(data.state.campaign || params.get('campaign') || '', scene);
      const url = new URL(location.href); url.searchParams.set('scene', scene); url.searchParams.set('document', map); url.searchParams.set('floor', floor); url.searchParams.set('channel', channel);
      url.searchParams.delete('campaign'); history.replaceState(null, '', url);
    } catch (error) {monitorState('disconnected'); status('{error}. Use Reload saved table to retry.', {error: error.message});}
    finally {loading = false; controls(); drawDoors();}
    // Opened from a campaign's desk, the first table linked to no campaign
    // takes that one: it said "No campaign selected" with the campaign open
    // behind it, and its tokens were not offered.
    const asked = params.get('campaign');
    if (version !== epoch || !asked || !data || data.state.campaign || !context?.campaigns.some(row => row.id === asked)) return;
    params.delete('campaign');
    if (await change({action: 'options', campaign: asked}, 'Campaign linked to this table.')) relatedContext();
  }
  function measure(a, b, direct = false) {
    const across = data.grid.columns * data.grid.cell_size, aspect = image.naturalWidth / image.naturalHeight;
    const dx = Math.abs(b.x - a.x) / 100 * across, dy = Math.abs(b.y - a.y) / 100 * across / aspect;
    const mode = direct ? 'direct' : node('tabletop-distance').value;
    return mode === 'grid' ? Math.max(dx, dy) : mode === 'alternating' ? Math.max(dx, dy) + Math.floor(Math.min(dx, dy) / data.grid.cell_size / 2) * data.grid.cell_size : Math.hypot(dx, dy);
  }
  function guide() {
    const canvas = node('tabletop-guide'); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    if (!drag?.from || !drag.to || drag.kind === 'pan' || drag.kind === 'token') return;
    const c = canvas.getContext('2d'), a = drag.from, b = drag.to;
    if (drag.kind === 'stroke') {
      c.strokeStyle = node('tabletop-pen-color').value;
      strokePath(c, {width: 3, points: drag.points.map(p => [p.x, p.y])}, canvas.width, canvas.height); c.stroke();
      return;
    }
    c.strokeStyle = '#ffdc8a'; c.fillStyle = '#ffdc8a33'; c.lineWidth = 3 / Math.max(.3, zoom); c.setLineDash([6 / zoom, 4 / zoom]);
    if (drag.kind === 'area-move') {
      const row = shiftArea(drag.row, a, b);
      areaPath(c, row, canvas.width, canvas.height); c.fill(); c.stroke();
      node('tabletop-measure').textContent = areaLabel(row);
    } else if (tool === 'area') {
      const row = {shape: node('tabletop-area-shape').value, x: a.x, y: a.y, to_x: b.x, to_y: b.y};
      areaPath(c, row, canvas.width, canvas.height); c.fill(); c.stroke();
      node('tabletop-measure').textContent = areaLabel(row);
    } else if (tool === 'ruler') {
      c.beginPath();
      c.moveTo(a.x / 100 * canvas.width, a.y / 100 * canvas.height); c.lineTo(b.x / 100 * canvas.width, b.y / 100 * canvas.height);
      c.stroke();
      node('tabletop-measure').textContent = decimalText(measure(a, b).toFixed(1)) + ' ' + data.grid.unit;
    } else {
      c.strokeRect(Math.min(a.x, b.x) / 100 * canvas.width, Math.min(a.y, b.y) / 100 * canvas.height, Math.abs(b.x - a.x) / 100 * canvas.width, Math.abs(b.y - a.y) / 100 * canvas.height);
    }
  }
  board.addEventListener('wheel', event => {if (!data || sheet.hidden) return; event.preventDefault(); const box = board.getBoundingClientRect(); zoomAt(event.deltaY < 0 ? 1.12 : 1 / 1.12, event.clientX - box.left, event.clientY - box.top);}, {passive: false});
  board.addEventListener('pointerdown', event => {
    if (event.button || !data || loading || sheet.hidden || event.target.closest('.tabletop-door-marker, .tabletop-pin') || (busy && !player)) return;
    board.focus({preventScroll: true}); const from = point(event), token = event.target.closest('[data-token]');
    if (!player && tool === 'sight') {change({action: 'fog', op: 'sight', x: from.x, y: from.y}, t('Sight revealed into manual fog.')); return;}
    if (!player && tool === 'erase') {
      const row = strokeAt(from);
      if (row) change({action: 'draw-remove', id: row.id}, t('Drawing erased.')); else status('Click on a drawing to erase it.');
      return;
    }
    if (!player && tool === 'point') {pointAt(from); return;}
    if (!player && tool === 'pin') {openPin({id: '', title: '', text: '', shown: false, x: Number(from.x.toFixed(3)), y: Number(from.y.toFixed(3))}); return;}
    if (!player && tool === 'draw') {drag = {kind: 'stroke', from, to: from, points: [from]}; board.setPointerCapture(event.pointerId); event.preventDefault(); return;}
    if (!player && tool === 'select' && token) {
      if (tokenDirty) {status('Save or cancel the token edit before moving.'); return;}
      selected = token.dataset.token; const row = data.state.tokens.find(row => row.id === selected);
      // Opening the inspector can change a compact page's scroll position.
      // Keep this canvas and token stable until the pointer is released.
      const box = sheet.getBoundingClientRect();
      drag = {kind: 'token', from, row: {...row}, target: token,
        start: {x: event.clientX, y: event.clientY}, width: box.width, height: box.height};
      token.classList.add('is-selected');
    } else if (player || tool === 'select') drag = {kind: 'pan', start: {x: event.clientX, y: event.clientY}, offset: {...offset}};
    else if (tool === 'area' && areaAt(from)) drag = {kind: 'area-move', from, to: from, row: areaAt(from)};
    else drag = {kind: 'tool', from, to: from};
    board.setPointerCapture(event.pointerId); event.preventDefault();
  });
  board.addEventListener('pointermove', event => {
    if (!drag) return;
    if (drag.kind === 'pan') {offset = {x: drag.offset.x + event.clientX - drag.start.x, y: drag.offset.y + event.clientY - drag.start.y}; transform(); return;}
    drag.to = point(event);
    if (drag.kind === 'stroke') {
      const last = drag.points[drag.points.length - 1];
      if (Math.hypot(drag.to.x - last.x, drag.to.y - last.y) > .25) {drag.points.push(drag.to); guide();}
      return;
    }
    if (drag.kind === 'token') {
      const x = Math.max(0, Math.min(100, drag.row.x + (event.clientX - drag.start.x) / drag.width * 100)),
        y = Math.max(0, Math.min(100, drag.row.y + (event.clientY - drag.start.y) / drag.height * 100));
      drag.target.style.left = x + '%'; drag.target.style.top = y + '%'; drag.position = {x, y};
    } else guide();
  });
  board.addEventListener('pointerup', async event => {
    if (!drag) return;
    const finished = drag; drag = null; if (board.hasPointerCapture(event.pointerId)) board.releasePointerCapture(event.pointerId);
    if (finished.kind === 'token') {
      if (finished.position) await change({action: 'move', id: finished.row.id, ...finished.position}, t('Token moved.'));
      if (data) selectToken(finished.row.id);
    }
    else if (finished.kind === 'stroke') {
      await change({action: 'draw', drawing: {points: strokePoints(finished.points), color: node('tabletop-pen-color').value, width: 3}}, t('Drawing kept; players see it where they have explored.'));
      guide();
    }
    else if (finished.kind === 'area-move') {
      const row = shiftArea(finished.row, finished.from, finished.to);
      if (row.x !== finished.row.x || row.y !== finished.row.y) await change({action: 'template-update', template: row}, t('Area moved.'));
      guide();
    }
    else if (finished.kind === 'tool' && finished.to && tool === 'area' && !player) {
      const row = {shape: node('tabletop-area-shape').value, x: finished.from.x, y: finished.from.y, to_x: finished.to.x, to_y: finished.to.y,
        label: node('tabletop-area-label').value.trim().slice(0, 40)};
      // A click without a drag measures nothing and places nothing.
      if (areaSize(row) >= data.grid.cell_size / 2) await change({action: 'template', template: row}, t('Area placed; players see it too. Remove it under Turns & dice.'));
      guide();
    }
    else if (finished.kind === 'tool' && finished.to && ['reveal', 'cover'].includes(tool)) {await change({action: 'fog', op: tool, points: paint.rectangle(finished.from, finished.to)}, tool === 'reveal' ? t('Area revealed.') : t('Area covered.')); guide();}
  });
  board.addEventListener('pointercancel', () => {drag = null; drawTokens(); guide();});
  board.addEventListener('keydown', event => {
    if (event.key === 'Escape') {drag = null; guide(); node('tabletop-measure').textContent = ''; return;}
    if (player || busy || loading || tokenDirty || !selected || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    const row = data.state.tokens.find(t => t.id === selected); if (!row) return;
    event.preventDefault(); const step = 100 / data.grid.columns * (event.shiftKey ? 5 : 1), vertical = step * image.naturalWidth / image.naturalHeight;
    change({action: 'move', id: selected, x: Math.max(0, Math.min(100, row.x + (event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0))), y: Math.max(0, Math.min(100, row.y + (event.key === 'ArrowUp' ? -vertical : event.key === 'ArrowDown' ? vertical : 0)))}, t('Token moved.')).then(() => selectToken(selected));
  });
  node('tabletop-fit').addEventListener('click', fit); node('tabletop-zoom-in').addEventListener('click', () => zoomAt(1.25)); node('tabletop-zoom-out').addEventListener('click', () => zoomAt(.8));
  node('tabletop-fullscreen').addEventListener('click', () => {if (document.fullscreenElement) document.exitFullscreen?.(); else document.documentElement.requestFullscreen?.();});
  new ResizeObserver(() => {if (image.naturalWidth && !drag) fit();}).observe(board);
  /* The player window polls as a fallback; the desk wakes it at once. */
  let pollTimer = null, polling = false, pollAgain = false;
  function wake() {
    if (polling) {pollAgain = true; return;}
    clearTimeout(pollTimer); poll();
  }
  async function poll() {
    polling = true;
    try {
      if (player) {
        let target = displayTarget;
        if (!target) try {target = JSON.parse(localStorage.getItem(channelKey));} catch (_) { /* unchanged URL */ }
        if (target && goodScene(target.scene) && /^[A-Za-z0-9_-]{1,80}$/.test(target.document) && Number.isInteger(target.floor) && target.floor >= -5 && target.floor <= 10 && (target.scene !== scene || target.document !== map || target.floor !== floor)) {
          ++epoch; scene = target.scene; map = target.document; floor = target.floor; data = null; renderKey = ''; sheet.hidden = true; notesKnown = false;
        }
      }
      if (!goodScene(scene) || loading || busy || drag || (!player && (tokenDirty || notesDirty))) return;
      const currentEpoch = epoch;
      const next = await json(base() + (player ? '/player' : '') + suffix());
      if (currentEpoch !== epoch) return;
      const changed = !data || data.revision !== next.revision || data.map_revision !== next.map_revision || data.floor !== next.floor;
      if (changed || !renderKey) {
        data = next; floor = next.floor; sync();
        if (!player && selected && !tokenDirty) selectToken(selected);
        await render(epoch, player && !renderKey); if (player) status(''); else status('Saved table refreshed.');
      }
      if (player) {drawPointers(next.pointer); showDisplay(next.display);}
      else {
        data.display = next.display;
        if (!monitorKey || monitorKey === 'hold' || data.display?.hold) updateMonitor();
      }
    } catch (error) {
      if (player) {
        sheet.hidden = true; renderKey = '';
        const empty = node('tabletop-player-empty');
        empty.dataset.i18n = 'Connection lost. Trying again…';
        empty.textContent = t(empty.dataset.i18n); empty.hidden = false;
      } else { monitorKey = ''; monitorState('disconnected'); }
      status('{error}. Trying again…', {error: error.message});
    }
    finally {
      polling = false; clearTimeout(pollTimer);
      pollTimer = setTimeout(poll, pollAgain ? 0 : 1500); pollAgain = false;
    }
  }
  if (!player) window.CartoVoxClose?.watch('table', () => {
    if (tokenDirty) return 'Token in Tabletop';
    if (notesDirty) return 'Session notes in Tabletop';
    return busy && 'Tabletop edits';
  }, () => window.CartoVoxTabletopSession.flush());
  window.CartoVoxTabletopSession = Object.freeze({
    // The sound graph this window plays the ambience on, or null before any.
    ambience: () => ambienceEngine?.graph() || null,
    async flush() {
    if (player) return true;
    const deadline = performance.now() + 8000;
    while (busy || loading) {
      if (performance.now() > deadline) return false;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    if (tokenDirty && !await saveToken()) return false;
    if (notesDirty && !await saveNotes()) return false;
    return !tokenDirty && !notesDirty && !busy;
  }});
  window.CartoVoxPage.onFlush(() => window.CartoVoxTabletopSession.flush());
  // Keep edits recoverable before following a scene, character or world link.
  document.addEventListener('click', async event => {
    const link = event.target.closest('a[href]');
    if (player || !link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.hasAttribute('download')) return;
    event.preventDefault();
    if (await window.CartoVoxTabletopSession.flush()) window.CartoVoxPage.go(link.href);
    else status('Save or cancel the open edits before following this link.');
  }, true);
  node('tabletop-hear').addEventListener('click', () => {
    hearing = !hearing;
    node('tabletop-hear').setAttribute('aria-pressed', String(hearing));
    hearAmbience(ambiencePlayed);
  });
  function showTokenForm(show) {
    const form = node('tabletop-token-form');
    form.hidden = !show;
    form.closest('[data-panel="tokens"]')?.classList.toggle('editing-token', show);
  }

  function hideEmptyTable() {
    node('tabletop-empty').hidden = true;
    node('tabletop-board').classList.remove('empty-table');
    node('tabletop-board').closest('.tabletop-map-area')?.classList.remove('empty-table');
  }

  if (player) {
    document.body.classList.add('tabletop-player');
    ['studio-rail', 'tabletop-gm-head', 'tabletop-tools', 'tabletop-inspector', 'tabletop-controls-toggle', 'tabletop-invite'].forEach(id => {node(id).hidden = true;});
    hideEmptyTable(); node('tabletop-save-state').hidden = true;
    if (!goodScene(scene)) {status('Open the player window from Tabletop.'); return;}
    const empty = node('tabletop-player-empty');
    empty.dataset.i18n = 'Loading…'; empty.textContent = t(empty.dataset.i18n); empty.hidden = false;
    poll(); return;
  }
  node('tabletop-controls-toggle').addEventListener('click', () => showInspector(node('tabletop-inspector').hidden));
  function showAmbience(show) {
    node('tabletop-ambience').hidden = !show;
    node('tabletop-ambience-open').setAttribute('aria-expanded', String(show));
    if (show) {drawAmbience(); node('tabletop-ambience-on').focus();} else node('tabletop-ambience-open').focus();
  }
  node('tabletop-ambience-open').addEventListener('click', () => showAmbience(node('tabletop-ambience').hidden));
  node('tabletop-ambience-close').addEventListener('click', () => showAmbience(false));
  node('tabletop-ambience').addEventListener('keydown', event => {if (event.key === 'Escape') showAmbience(false);});
  node('tabletop-ambience').addEventListener('change', event => {
    const layer = event.target.dataset?.ambienceLayer;
    if (layer) ambienceOverrides = {...ambienceOverrides, [layer]: event.target.value};
    sendAmbience();
  });
  node('tabletop-ambience-volume').addEventListener('input', sendAmbience);
  document.querySelectorAll('[data-tab]').forEach(el => el.addEventListener('click', () => tab(el.dataset.tab)));
  document.querySelectorAll('[data-tool]').forEach(el => el.addEventListener('click', () => {
    tool = el.dataset.tool; drag = null; guide(); node('tabletop-measure').textContent = '';
    node('tabletop-tools').dataset.currentTool = tool;
    document.querySelectorAll('[data-tool]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.tool === tool)));
    status(tool === 'select' ? 'Drag tokens to move or drag the background to pan.' : tool === 'sight' ? 'Click a point to reveal its sight into manual fog.' : ({ruler: 'Drag on the map to measure a distance.', area: 'Drag from the origin to place an area, or drag a placed area to move it; players see it too.', reveal: 'Drag on the map to reveal an area.', cover: 'Drag on the map to cover an area.', draw: 'Drag on the map to draw; players see it where they have explored.', erase: 'Click on a drawing to erase it.', point: 'Click a place to point at it on the player window.', pin: 'Click the map where the note belongs.'})[tool]);
  }));
  node('tabletop-new-token').addEventListener('click', () => newToken());
  /* A quick NPC (world/quick_npc.py): a new, unsaved token named in the
     linked place's tongue, with who they are in its GM notes. */
  node('tabletop-quick-npc').addEventListener('click', async () => {
    if (!data || busy || loading) return;
    if (tokenDirty) {status('Save or cancel the token edit first.'); return;}
    try {
      const form = node('tabletop-quick-npc-form')?.value || '';
      const npc = await json(`${base()}/npc${form ? `?gender=${encodeURIComponent(form)}` : ''}`);
      const role = t(npc.role), label = role[0].toUpperCase() + role.slice(1), who = [];
      who.push(t('{name} ({say}), “{meaning}”.', npc));
      if (npc.people || npc.realm) who.push(t('{people} of {realm}, from {home}.', {people: npc.people || t('A stranger'), realm: npc.realm || t('no realm'), home: npc.home}));
      who.push(t('{role}: {manner}; {want}.', {role: label, manner: t(npc.manner), want: t(npc.want)}));
      // The faith they keep, one of the realm's where the lore records any.
      if (npc.faith) who.push(t('Keeps the faith of {faith}.', {faith: npc.faith}));
      newToken({name: npc.name, label, kind: 'npc', color: '#8a7a5a', notes: who.join(' ')});
      quickNpc = {...npc, role: label, manner: t(npc.manner), want: t(npc.want)};
      node('tabletop-token-keep').hidden = false;
      status('A new face: {name}. Save the token to put them on the table.', {name: npc.name});
    } catch (error) {status(error.message);}
  });
  node('tabletop-token-form').addEventListener('input', () => {tokenDirty = true; controls();});
  /* Keep the quick NPC as a character page in the linked world; the token
     then comes from that page, so its Compendium link opens it. */
  node('tabletop-token-keep').addEventListener('click', async () => {
    if (!quickNpc || busy || loading) return;
    try {
      const page = await json(`${base()}/npc`, {...quickNpc, name: node('tabletop-token-name').value.trim() || quickNpc.name,
        notes: node('tabletop-token-notes').value});
      quickNpc = null; node('tabletop-token-keep').hidden = true;
      context = await json(base() + '/context');
      draft = {...draft, source: 'characters:' + page.id, source_world: {id: page.world_id, created_at: page.world_created_at}};
      node('tabletop-token-source').textContent = t('Source: {source}', {source: draft.source});
      relatedContext(); tokenDirty = true; controls();
      status('{name} is kept as a character page. Save the token to put them on the table.', {name: page.name});
    } catch (error) {status(error.message);}
  });
  async function saveToken() {
    if (!draft || busy || loading || !node('tabletop-token-form').reportValidity()) return false;
    const row = {...draft, id: draft.id || makeId()};
    draft.id = row.id;
    ['name', 'label', 'kind', 'color', 'conditions', 'notes', 'group'].forEach(key => {row[key] = node('tabletop-token-' + key).value;});
    row.group = row.group.trim();
    ['x', 'y', 'size', 'vision', 'aura'].forEach(key => {row[key] = Number(node('tabletop-token-' + key).value);});
    row.aura_color = node('tabletop-token-aura-color').value;
    if (node('tabletop-token-image')) row.token_image = node('tabletop-token-image').value || '';
    ['hp', 'max_hp', 'temp_hp', 'initiative', 'elevation', 'facing'].forEach(key => {const value = node('tabletop-token-' + key.replace('_', '-')).value; row[key] = value === '' ? null : Number(value);});
    if (row.facing !== null) row.facing = ((row.facing % 360) + 360) % 360;
    if (row.temp_hp === 0) row.temp_hp = null;
    row.initiative_bonus = Number(node('tabletop-token-initiative-bonus').value) || 0;
    row.visible = node('tabletop-token-visible').checked;
    row.show_health = node('tabletop-token-show-health').checked;
    if (await change({action: 'token', token: row}, t('Token saved.'))) {tokenDirty = false; selectToken(row.id); controls(); return true;}
    return false;
  }
  node('tabletop-token-form').addEventListener('submit', event => {event.preventDefault(); saveToken();});
  node('tabletop-token-cancel').addEventListener('click', () => {tokenDirty = false; draft = null; selected = null; showTokenForm(false); sync(); status('Token edit cancelled.');});
  node('tabletop-token-remove').addEventListener('click', async () => {if (!selected) return; if (await change({action: 'remove', id: selected}, t('Token removed.'))) {selected = null; draft = null; tokenDirty = false; showTokenForm(false); sync();}});
  node('tabletop-scene').addEventListener('change', () => load(node('tabletop-scene').value));
  node('tabletop-document').addEventListener('change', () => load(scene, node('tabletop-document').value, null));
  node('tabletop-floor').addEventListener('change', () => load(scene, map, Number(node('tabletop-floor').value)));
  node('tabletop-to-vision').addEventListener('click', () => {
    showInspector(true);
    const tab = document.querySelector('.tabletop-tabs [data-tab="fog"]');
    tab.click(); tab.focus();
  });
  function confirmTable(trigger, description, accept) {
    const dialog = node('tabletop-confirm');
    const snapshot = epoch;
    node('tabletop-confirm-heading').textContent = trigger.textContent;
    node('tabletop-confirm-description').textContent = t(description);
    dialog.querySelector('[value="accept"]').textContent = trigger.textContent;
    dialog.returnValue = 'cancel';
    dialog.addEventListener('close', () => {
      trigger.focus();
      if (dialog.returnValue === 'accept' && epoch === snapshot && !trigger.disabled) accept();
    }, {once: true});
    dialog.showModal();
  }
  node('tabletop-reveal-all').addEventListener('click', event => confirmTable(event.currentTarget,
    'Everyone will see this entire floor. Covering it again cannot undo what players saw.',
    () => change({action: 'fog', op: 'all'}, t('Manual fog saved.'))));
  node('tabletop-reload').addEventListener('click', event => {
    if (tokenDirty || notesDirty) {
      confirmTable(event.currentTarget, 'Replace unsaved token edits and session notes with the last saved table?',
        () => load(scene, map, floor, {force: true}));
      return;
    }
    load(scene, map, floor, {force: true});
  });
  node('tabletop-players').addEventListener('click', () => {
    announceDisplay();
    window.CartoVoxTabletop.open({scene, document: map, floor: data.floor, players: true, channel}).then(() => {
      // A new table is all fog, so the player window opened black and
      // nothing at the desk said why.
      const fog = node('tabletop-fog');
      if (fog.width && paint.revealed(fog.getContext('2d'), fog.width, fog.height) < 0.001) {
        status('The players see only fog until you reveal part of the map: Reveal area, Reveal by sight, or Live token sight under Vision.');
      }
    }).catch(error => status(error.message));
  });
  node('tabletop-snap').addEventListener('change', () => change({action: 'options', snap: node('tabletop-snap').checked}));
  node('tabletop-visibility').addEventListener('change', () => change({action: 'options', visibility: node('tabletop-visibility').value}, t('Player visibility saved.')));
  node('tabletop-show-fog').addEventListener('change', drawFog);
  for (const [id, op] of [['tabletop-reveal-party', 'party'], ['tabletop-fog-undo', 'undo'], ['tabletop-cover-all', 'reset'], ['tabletop-fog-clear-history', 'clear-history']]) node(id).addEventListener('click', () => change({action: 'fog', op}, t('Manual fog saved.')));
  for (const [id, command, message] of [
    ['tabletop-initiative-rest', {action: 'initiative', scope: 'rest'}, 'Initiative rolled for the tokens without it.'],
    ['tabletop-initiative', {action: 'initiative', scope: 'all'}, 'Initiative rolled for every token.'],
    ['tabletop-turn-back', {action: 'turn', step: -1}, 'Turn state saved.'],
    ['tabletop-turn', {action: 'turn'}, 'Turn state saved.'],
    ['tabletop-end-combat', {action: 'end-combat'}, 'Turn state saved.'],
  ]) node(id).addEventListener('click', () => change(command, message));
  node('tabletop-template-clear').addEventListener('click', () => change({action: 'template-clear'}, t('Every area cleared.')));
  const roll = expression => change({action: 'roll', expression, public: node('tabletop-dice-public').checked}, t('Dice rolled.'));
  node('tabletop-dice-form').addEventListener('submit', event => {event.preventDefault(); roll(node('tabletop-dice').value);});
  document.querySelectorAll('[data-dice]').forEach(el => el.addEventListener('click', () => {node('tabletop-dice').value = el.dataset.dice; roll(el.dataset.dice);}));
  node('tabletop-notes').addEventListener('input', () => {notesDirty = true; controls();});
  async function saveNotes() {
    if (await change({action: 'options', notes: node('tabletop-notes').value}, t('Session notes saved.'))) {notesDirty = false; controls(); return true;}
    return false;
  }
  node('tabletop-notes-save').addEventListener('click', saveNotes);
  node('tabletop-notes-cancel').addEventListener('click', () => {notesDirty = false; node('tabletop-notes').value = data.state.notes; controls(); status('Note edits cancelled.');});
  node('tabletop-campaign').addEventListener('change', async () => {if (await change({action: 'options', campaign: node('tabletop-campaign').value}, t('Campaign linked to this table.'))) {sourceChoices(); readAmbience(epoch);}});
  node('tabletop-add-source').addEventListener('click', () => {
    const value = node('tabletop-source').value, campaign = context.campaigns.find(row => row.id === node('tabletop-campaign').value);
    if (value.startsWith('character:')) {
      const row = context.characters.find(row => 'character:' + row.id === value);
      if (row) {
        const composed = (context.composed_tokens || []).find(tok => tok.subject_kind === 'character' && (tok.subject_key.toLowerCase() === row.name.toLowerCase() || tok.name.toLowerCase() === row.name.toLowerCase()));
        newToken({name: row.name.slice(0, 80), label: campaign?.known.includes(row.id) ? row.name.slice(0, 80) : t('Character'), kind: 'party', source: row.id, source_world: worldIdentity(), token_image: composed?.image_url || ''});
      }
    } else if (value.startsWith('composed:')) {
      const row = (context.composed_tokens || []).find(tok => 'composed:' + tok.id === value);
      if (row) newToken({name: row.name.slice(0, 80), label: row.name.slice(0, 80), kind: row.subject_kind === 'character' ? 'party' : 'npc', token_image: row.image_url, source_world: worldIdentity()});
    } else if (value.startsWith('campaign:')) {
      const row = campaign?.tokens.find(row => 'campaign:' + row.id === value); if (row) newToken({name: row.name, label: row.visible ? row.name : t('Token'), color: row.color, kind: row.kind === 'party' ? 'party' : 'marker', source: campaign.id + ':' + row.id, source_world: worldIdentity()});
    } else status('Choose a token source first. Link this scene to a world in Scene Studio to use its characters.');
  });
  /* An encounter from the bestiary, stood round the chosen token (a ring
     round the party) or the middle of the map (world/tabletop.py encounter). */
  node('tabletop-encounter-place').addEventListener('click', () => {
    const creature = node('tabletop-encounter-creature').value;
    if (!creature) {
      if (context?.creatures?.length || !['linked', 'changed'].includes(context?.link?.status)) status('Choose a creature first. Link this scene to a world in Scene Studio to use its bestiary.');
      else status('This world’s bestiary has no creatures yet: add one under Bestiary on the Campaign desk.');
      return;
    }
    const count = Math.round(Number(node('tabletop-encounter-count').value));
    if (!(count >= 1 && count <= 20)) {status('Place 1 to 20 creatures at a time.'); return;}
    const centre = data.state.tokens.find(row => row.id === selected) || {x: 50, y: 50};
    change({action: 'encounter', creature, count, formation: node('tabletop-encounter-formation').value, x: centre.x, y: centre.y},
      t('Encounter placed, hidden from the players. Show the tokens when they come into view.'));
  });
  node('tabletop-copy-party').addEventListener('click', async () => {
    let completed = true;
    for (const row of previousParty) {
      const existing = data.state.tokens.find(t => t.id === row.id);
      const copy = {...row, x: existing?.x ?? 50, y: existing?.y ?? 50};
      if (!sameWorld(previousWorld, worldIdentity())) {copy.source = ''; copy.source_world = null;}
      if (!await change({action: 'token', token: copy}, t('Party token copied.'))) {completed = false; break;}
    }
    if (completed && previousCampaign && sameWorld(previousWorld, worldIdentity()) && context.campaigns.some(row => row.id === previousCampaign)) {
      completed = await change({action: 'options', campaign: previousCampaign}, t('Party and campaign copied to this table.')); relatedContext();
    }
    if (completed) {previousParty = []; node('tabletop-copy-party').hidden = true;}
  });
  node('tabletop-show-here').addEventListener('click', () => {
    if (image.naturalWidth) screenCommand({action: 'show-here', ...lookingAt()}, t('The players now see what you see.'));
  });
  node('tabletop-hold-form').addEventListener('submit', async event => {
    event.preventDefault();
    let picture = null;
    try {picture = await holdPicture(node('tabletop-hold-picture').files[0]);} catch (error) {status(error.message); return;}
    screenCommand({action: 'hold', caption: node('tabletop-hold-caption').value, picture}, t("The players' screen is held."));
  });
  node('tabletop-hold-release').addEventListener('click', () => screenCommand({action: 'release'}, t("The players' screen is released.")));
  node('tabletop-drawing-clear').addEventListener('click', () => change({action: 'draw-clear'}, t('Every drawing erased.')));
  /* The pointer is a moment, not part of the table: it is not saved, and
     the player window shows it for a few seconds (world/tabletop.py point). */
  async function pointAt(at) {
    try {
      const value = await json(base(), {action: 'point', document: map, floor: data.floor, x: Number(at.x.toFixed(3)), y: Number(at.y.toFixed(3))});
      drawPointers([value.pointer]); announceDisplay('point', {pointer: value.pointer}); status('Pointed out on the player window.');
    } catch (error) {status(error.message);}
  }
  node('tabletop-pin-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!pinDraft || !node('tabletop-pin-form').reportValidity()) return;
    const row = {...pinDraft, id: pinDraft.id || makeId(), title: node('tabletop-pin-title').value.trim(),
      text: node('tabletop-pin-text').value, shown: node('tabletop-pin-shown').checked};
    if (!row.title) {status('Give the note a title.'); return;}
    if (await change({action: 'pin', pin: row}, row.shown ? t('Note saved and shown to the players.') : t('Note saved for you alone.'))) closePin();
  });
  node('tabletop-pin-cancel').addEventListener('click', closePin);
  node('tabletop-pin-remove').addEventListener('click', async () => {
    if (pinDraft?.id && await change({action: 'pin-remove', id: pinDraft.id}, t('Note removed.'))) closePin();
  });
  /* The session recap as Markdown: what the table kept (world/tabletop.py
     events) and the dice log, in the order they happened, then the harm and
     healing each token took and the session notes. */
  const AREA_SHAPES = {circle: 'Circle', cone: 'Cone', line: 'Line', square: 'Square'};
  function eventText(row) {
    const values = {name: row.name, value: row.value};
    switch (row.kind) {
      case 'harm': return t('{name} took {value} harm.', values);
      case 'heal': return t('{name} was healed by {value}.', values);
      case 'hp': return t("{name}'s hit points were set to {value}.", values);
      case 'temp': return t('{name} has {value} temporary hit points.', values);
      case 'defeated': return t('{name} was defeated.', values);
      case 'standing': return t('{name} is back in the fight.', values);
      case 'conditions': return row.value ? t('{name}: {value}.', values) : t('{name} is free of conditions.', values);
      case 'initiative': return row.value === 'rest' ? t('Initiative rolled for the tokens without it.') : t('Initiative rolled for every token.');
      case 'round': return t('Round {value} began.', values);
      case 'turn': return t("{name}'s turn", values) + '.';
      case 'end': return t('The fight ended in round {value}.', values);
      case 'shown': return t('{name} came into view.', values);
      case 'removed': return t('{name} left the table.', values);
      case 'encounter': return t('{name} ×{count} placed, hidden.', {name: row.name, count: row.value});
      case 'door': return t('{name}: {state}.', {name: row.name || t('Door'), state: t(row.value)});
      case 'reveal': return row.value === 'all' ? t('The whole map was revealed.') : t('Part of the map was revealed.');
      case 'area': return row.name ? t('An area was placed: {shape}, {name}.', {shape: t(AREA_SHAPES[row.value] || row.value), name: row.name})
        : t('An area was placed: {shape}.', {shape: t(AREA_SHAPES[row.value] || row.value)});
      case 'pin': return t('The players were shown “{name}”.', values);
      case 'moved': return t('{name} moved {value}.', values);
      case 'noted': return t('{name} pinned “{value}”.', values);
      default: return '';
    }
  }
  function recap() {
    const events = data.state.events.map(row => ({at: row.at, round: row.round, kind: row.kind, text: eventText(row)}));
    const since = events.length ? events[0].at : 0;
    const rolls = data.state.log.filter(row => row.at >= since).map(row => ({at: row.at, round: null,
      text: t('Roll {roll} · {who}', {roll: rollText(row), who: t(row.public ? 'Shared' : 'GM only')})}));
    const rows = [...events, ...rolls].sort((a, b) => a.at - b.at);
    const name = context?.scene?.name || data.name;
    const lines = [`# ${t('Session recap')} · ${name}`, '', new Date().toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.()), '', `## ${t('What happened')}`, ''];
    /* Each round is a heading over what happened in it, so a line does not
       say its round again, and the round's own "began" line is the heading.
       The same thing said twice running (initiative rolled again, a door
       opened twice) is one line with a count. Rolls carry no round: they
       go under the round in force when they were made. */
    let round = 0, last = null;
    for (const row of rows) {
      const at = row.round ?? round;
      if (at !== round && at) {
        lines.push('', `### ${t('Round {round}', {round: at})}`, '');
        last = null;
      }
      round = at;
      if (row.kind === 'round' || !row.text) continue;
      if (last && last.text === row.text) {
        last.count += 1;
        lines[last.index] = `- ${row.text} (×${last.count})`;
        continue;
      }
      last = {text: row.text, count: 1, index: lines.length};
      lines.push(`- ${row.text}`);
    }
    if (!rows.length) lines.push(t('Nothing has happened at this table yet.'));
    const tally = new Map();
    for (const row of data.state.events.filter(row => row.kind === 'harm' || row.kind === 'heal')) {
      const sums = tally.get(row.name) || {harm: 0, heal: 0}; sums[row.kind] += row.value; tally.set(row.name, sums);
    }
    if (tally.size) {
      lines.push('', `## ${t('Harm and healing')}`, '', `| ${t('Token')} | ${t('Harm taken')} | ${t('Healing')} |`, '|---|---:|---:|');
      for (const [who, sums] of tally) lines.push(`| ${who.replaceAll('|', '/')} | ${sums.harm} | ${sums.heal} |`);
    }
    if (data.state.notes.trim()) lines.push('', `## ${t('Session notes')}`, '', data.state.notes.trim());
    return lines.join('\n') + '\n';
  }
  node('tabletop-recap').addEventListener('click', () => {
    const url = URL.createObjectURL(new Blob([recap()], {type: 'text/markdown'})), link = document.createElement('a');
    link.href = url; link.download = `${(context?.scene?.name || 'scene').replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'scene'}-recap.md`;
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    status('The session recap is downloaded.');
  });
  node('tabletop-recap-clear').addEventListener('click', () => {
    const dialog = node('tabletop-confirm');
    node('tabletop-confirm-heading').textContent = t('Start a new recap');
    node('tabletop-confirm-description').textContent = t('Start a new recap? What this one holds so far is forgotten; download it first to keep it.');
    dialog.querySelector('[value="accept"]').textContent = t('Start a new recap');
    dialog.returnValue = 'cancel';
    dialog.addEventListener('close', () => {
      if (dialog.returnValue === 'accept') change({action: 'events-clear'}, t('A new recap begins.'));
    }, {once: true});
    dialog.showModal();
  });
  /* The players' picture as a PNG handout: exactly what the player window
     shows (the map under their fog, their tokens and the placed areas),
     with a strip naming the map and its scale. Read from the players' own
     view, so nothing kept for the game master can reach it. */
  function paintPlayerMap(view, canvas, width, height) {
    const c = canvas.getContext('2d');
    c.drawImage(image, 0, 0, width, height);
    const fog = document.createElement('canvas'); fog.width = width; fog.height = height;
    const steps = view.state.visibility === 'party' ? view.vision.filter(p => p.length >= 3).map(points => ({op: 'reveal', points})) : view.state.fog;
    paint.paint(fog.getContext('2d'), width, height, steps);
    for (const row of view.state.templates || []) {
      areaPath(c, row, width, height); c.fillStyle = row.color + '40'; c.strokeStyle = row.color; c.lineWidth = Math.max(2, width / 400); c.fill(); c.stroke();
      areaMark(c, row, width, height);
    }
    for (const row of view.state.drawings || []) {c.strokeStyle = row.color; strokePath(c, row, width, height); c.stroke();}
    c.drawImage(fog, 0, 0);
    const cell = width / data.grid.columns;
    const miniature = canvas.parentElement === monitor;
    c.textAlign = 'center'; c.textBaseline = 'top';
    for (const row of view.state.tokens) {
      const x = row.x / 100 * width, y = row.y / 100 * height, r = Math.max(miniature ? 2 : 6, row.size * cell / 2);
      c.beginPath(); c.arc(x, y, r, 0, Math.PI * 2); c.fillStyle = row.color; c.fill();
      c.lineWidth = Math.max(2, r / 8); c.strokeStyle = '#ffffff'; c.stroke();
      if (row.defeated) {
        const d = r * .6; c.beginPath(); c.moveTo(x - d, y - d); c.lineTo(x + d, y + d); c.moveTo(x + d, y - d); c.lineTo(x - d, y + d); c.stroke();
      }
      if (miniature) continue;
      c.font = `600 ${Math.max(11, Math.round(cell / 2.4))}px sans-serif`;
      c.lineWidth = 4; c.strokeStyle = '#10141d'; c.strokeText(row.label, x, y + r + 4); c.fillStyle = '#ffffff'; c.fillText(row.label, x, y + r + 4);
    }
    return c;
  }
  async function playerPicture() {
    const view = await json(`${base()}/player?document=${encodeURIComponent(map)}&floor=${data.floor}`);
    const width = image.naturalWidth, height = image.naturalHeight, strip = Math.round(Math.max(36, width / 28));
    const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height + strip;
    const c = paintPlayerMap(view, canvas, width, height);
    c.fillStyle = '#10141d'; c.fillRect(0, height, width, strip);
    c.fillStyle = '#f2ead8'; c.textAlign = 'left'; c.textBaseline = 'middle'; c.font = `600 ${Math.round(strip * .42)}px serif`;
    const scale = data.grid.unit === 'squares' ? '' : ' · ' + t('{size} {unit} per cell', {size: data.grid.cell_size, unit: data.grid.unit});
    c.fillText((context?.scene?.name || data.name) + scale, strip / 3, height + strip / 2);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = `${(context?.scene?.name || 'scene').replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'scene'}-players.png`;
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  node('tabletop-player-picture').addEventListener('click', () => playerPicture()
    .then(() => status('The players\' picture is downloaded: only what they have seen.'))
    .catch(error => status(error.message)));
  node('tabletop-backup').addEventListener('click', () => {
    const value = {format: 'cartovox-tabletop', version: 1, scene, document: map, floor: data.floor, map_revision: data.map_revision, state: data.state};
    const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type: 'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = 'tabletop-state.json'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  node('tabletop-restore').addEventListener('change', async event => {
    const file = event.target.files[0]; event.target.value = ''; if (!file) return;
    try {
      if (file.size > 4 * 1024 * 1024) throw Error(t('Table-state files support up to 4 MiB.'));
      const value = JSON.parse(await file.text());
      if (value.format !== 'cartovox-tabletop' || value.version !== 1 || value.scene !== scene || value.document !== map || value.floor !== data.floor || value.map_revision !== data.map_revision) throw Error(t('This table-state file belongs to a different scene, map, floor or map revision. Use a scene backup to transfer maps.'));
      // Keep a download of the current table before replacing it.
      node('tabletop-backup').click();
      await change({action: 'restore', state: value.state}, t('Table state restored; the previous table was downloaded as a safety copy.'));
    } catch (error) {status(error.message);}
  });

  // Player-only transport: studio_routes/tabletop_lan.py serves them
  // the same player projection as the player window, from their own devices.
  const inviteStatus = (key, values = {}) => {node('tabletop-invite-status').textContent = key ? t(key, values) : '';};
  function showInvite(show) {
    node('tabletop-invite').hidden = !show;
    node('tabletop-invite-open').setAttribute('aria-expanded', String(show));
    if (show) {inviteOpener = document.activeElement; drawInvite(); (invite?.open ? node('tabletop-invite-copy') : node('tabletop-invite-begin')).focus();}
    else if (inviteOpener?.isConnected) inviteOpener.focus();
  }
  function qrCode(rows) {
    const box = node('tabletop-invite-qr'); box.replaceChildren(); box.hidden = !rows;
    if (rows) box.append(window.CartoVoxTabletop.inviteCode(rows));
  }
  function drawInvite() {
    const open = Boolean(invite?.open);
    node('tabletop-invite-start').hidden = open; node('tabletop-invite-live').hidden = !open;
    node('tabletop-invite-open').textContent = t(open ? 'Players invited' : 'Invite players');
    node('tabletop-invite-begin').disabled = inviteBusy || !data;
    node('tabletop-invite-revoke').disabled = inviteBusy;
    // Your own HTTPS web server is a specialist route: Essentials offers the
    // local network only.
    const essentials = preferences?.get?.()?.workspace?.surface === 'essentials';
    node('tabletop-invite-transport-row').hidden = essentials;
    if (essentials) node('tabletop-invite-transport').value = 'lan';
    const proxy = node('tabletop-invite-transport').value === 'proxy', vpn = node('tabletop-invite-transport').value === 'vpn';
    node('tabletop-invite-proxy').hidden = !proxy;
    node('tabletop-invite-vpn').hidden = !vpn;
    node('tabletop-invite-lan').hidden = proxy || vpn;
    node('tabletop-invite-address').disabled = inviteBusy;
    node('tabletop-invite-origin').required = proxy;
    node('tabletop-invite-transport').disabled = inviteBusy;
    node('tabletop-invite-origin').disabled = inviteBusy;
    if (!open) return;
    node('tabletop-invite-backend-row').hidden = !invite.backend;
    node('tabletop-invite-backend').value = invite.backend || '';
    if (node('tabletop-invite-url').value !== invite.url) {node('tabletop-invite-url').value = invite.url; qrCode(invite.qr);}
    node('tabletop-invite-moves').value = invite.moves;
    window.CartoVoxInviteGrants?.draw({players: node('tabletop-invite-players'), everyone: node('tabletop-invite-everyone'),
      extra: node('tabletop-invite-extra')}, invite, {
      t, journeys: false, command: inviteCommand,
      tokens: (data?.state.tokens.filter(token => token.visible) || []).map(token => ({id: token.id, name: token.name})),
      requestConfirmation: options => new Promise(resolve => {
        const dialog = node('tabletop-confirm');
        node('tabletop-confirm-heading').textContent = options.title || '';
        node('tabletop-confirm-description').textContent = options.description || '';
        dialog.querySelector('[value="accept"]').textContent = options.confirmLabel || t('Delete');
        dialog.returnValue = 'cancel';
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'accept'), {once: true});
        dialog.showModal();
      })});
  }
  function drawPings(pings) {
    const layer = node('tabletop-pings');
    for (const row of pings || []) {
      if (seenPings.has(row.id)) continue;
      seenPings.add(row.id);
      const ping = document.createElement('span'); ping.className = 'tabletop-ping';
      ping.style.left = row.x + '%'; ping.style.top = row.y + '%'; ping.style.setProperty('--player-color', row.color);
      const label = document.createElement('span'); label.textContent = row.name; ping.append(label);
      layer.append(ping); setTimeout(() => ping.remove(), 2600);
    }
  }
  async function inviteRequest(body, path = inviteBase()) {
    const value = await json(path, body);
    invite = value; drawInvite(); controls();
    if (invite.open && !invitePolling) pollInvite();
    return value;
  }
  const inviteBase = () => base() + '/invite';
  async function inviteCommand(body, message, values = {}) {
    if (inviteBusy) return;
    inviteBusy = true; drawInvite(); inviteStatus(body.action === 'open' ? 'Opening the invitation…' : 'Saving…');
    try {await inviteRequest(body); inviteStatus(message, values);}
    catch (error) {inviteStatus(error.message);}
    finally {inviteBusy = false; drawInvite();}
  }
  function closeInvite(previous) {
    // The invitation belongs to one table: a different scene closes it.
    const path = `/api/scenes/${previous}/tabletop/invite`;
    invite = null; drawInvite();
    json(path, {action: 'close'}).catch(() => { /* it also lapses on its own */ });
  }
  function followInvite() {
    if (!data) return;
    if (!invite?.open) {json(inviteBase()).then(value => {invite = value; drawInvite(); controls(); if (invite.open && !invitePolling) pollInvite();}).catch(() => {}); return;}
    if (invite.document !== map || invite.floor !== data.floor) inviteCommand({action: 'follow', document: map, floor: data.floor}, 'Players follow this map and floor.');
  }
  async function pollInvite() {
    // Also the desk's heartbeat: without it the invitation lapses.
    invitePolling = true;
    try {
      while (invite?.open && goodScene(scene)) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        if (!invite?.open) break;
        try {
          const value = await json(inviteBase());
          if (!value.open && invite?.open) inviteStatus('The invitation ended.');
          invite = value; drawInvite(); drawPings(value.pings); controls();
        } catch (_) { /* the next beat retries */ }
      }
    } finally {invitePolling = false;}
  }
  node('tabletop-invite-open').addEventListener('click', () => showInvite(node('tabletop-invite').hidden));
  node('tabletop-invite-close').addEventListener('click', () => showInvite(false));
  node('tabletop-invite').addEventListener('keydown', event => {if (event.key === 'Escape') {event.stopPropagation(); showInvite(false);}});
  node('tabletop-invite-transport').addEventListener('change', drawInvite);
  node('tabletop-invite-begin').addEventListener('click', () => {
    const transport = node('tabletop-invite-transport').value;
    if (transport === 'proxy' && !node('tabletop-invite-origin').reportValidity()) return;
    inviteCommand({action: 'open', document: map, floor: data.floor, transport,
      origin: transport === 'proxy' ? node('tabletop-invite-origin').value.trim() : undefined,
      address: transport === 'vpn' ? node('tabletop-invite-address').value.trim() : undefined},
    'Players can join with the link or the code.');
  });
  node('tabletop-invite-revoke').addEventListener('click', () => inviteCommand({action: 'close'}, 'Invitation revoked. Everyone who joined is disconnected.'));
  node('tabletop-invite-moves').addEventListener('change', () => inviteCommand({action: 'moves', moves: node('tabletop-invite-moves').value}, 'Player moves saved.'));
  node('tabletop-invite-copy').addEventListener('click', async () => {
    try {await navigator.clipboard.writeText(invite.url); inviteStatus('Link copied.');}
    catch (_) {node('tabletop-invite-url').select(); inviteStatus('Select the link and copy it.');}
  });
  addEventListener('pagehide', () => {
    // Closing or leaving the desk closes the table to players as well.
    if (!invite?.open || !goodScene(scene)) return;
    fetch(inviteBase(), {method: 'POST', keepalive: true, headers: {'Content-Type': 'application/json', 'X-Atlas-Session': sessionToken}, body: JSON.stringify({action: 'close'})}).catch(() => {});
  });
  addEventListener('beforeunload', event => {if (busy || loading || tokenDirty || notesDirty) {event.preventDefault(); event.returnValue = '';}});
  /* Opened from a campaign's desk with no scene to play on: a battle map
     of where the party stands, laid out from the world (world/battle_ground.py
     make_for_campaign), and the table opened on it for that campaign. */
  const battleCampaign = params.get('campaign') || '';
  const battleButton = node('tabletop-battle-map');
  battleButton.hidden = !(world && battleCampaign);
  battleButton.addEventListener('click', async () => {
    if (busy || loading) return;
    battleButton.disabled = true;
    const label = battleButton.textContent;
    battleButton.textContent = t('Laying out…');
    status('Laying out the ground where the party stands…');
    try {
      const made = await json('/api/scenes/battle-map', {world_id: world, campaign_id: battleCampaign});
      sceneRows.push(made.scene); choices(node('tabletop-scene'), sceneRows, made.scene.id, 'Choose a saved scene');
      await load(made.scene.id, 'composition', null);
      const reading = (made.reading || []).map(row => t(row.key, row.values)).join(', ');
      if (reading) status('Battle map laid out: {reading}.', {reading});
    } catch (error) {status(error.message);}
    finally {battleButton.disabled = false; battleButton.textContent = label;}
  });
  (async () => {
    controls(); areaMarks();
    try {
      const all = await json('/api/scenes' + (world ? '?world_id=' + encodeURIComponent(world) : ''));
      sceneRows = all.scenes; choices(node('tabletop-scene'), sceneRows, scene, 'Choose a saved scene');
      const resumed = !goodScene(scene) && battleCampaign ? lastTable(battleCampaign) : '';
      if (goodScene(scene)) await load(scene, map, floor);
      else if (resumed && sceneRows.some(row => row.id === resumed)) await load(resumed);
      else if (world && battleCampaign) status(sceneRows.length ? 'Choose a saved scene, or make a battle map of where the party stands.' : 'No saved scene yet: make a battle map of where the party stands, or create one in Scene Studio.');
      else status(sceneRows.length ? 'Choose a saved scene to start or resume a table.' : 'Create or import a scene in Scene Studio, then return here.');
    } catch (error) {status(error.message);}
    poll();
  })();
}());
