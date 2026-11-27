/* Ships, airships and built dungeons as linked scenes (world/site_builder.py).

   Scene Studio's "Ship or dungeon" starter: choose what to build and, if
   the author likes, the world and place it belongs to; Preview draws every
   deck or floor and lists its rooms and wandering table; Create makes the
   levels as scenes and opens the entrance level. A Compendium page of a
   port, ruin, temple or settlement opens this with its place chosen
   (?generate=site&world_id=…&article_id=…&name=…). */
(function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const node = id => document.getElementById(id);
  const section = node('scene-site-setup');
  if (!section) return;
  const token = document.querySelector('meta[name="atlas-session-token"]')?.content || '';
  const scope = new URLSearchParams(location.search);
  let proposal = null, busy = false, urls = [];

  function picture() {
    /* Three decks of a ship stacked as levels, with a stair between. */
    const svg = document.querySelector('[data-starter-picture="site"]');
    if (!svg) return;
    const deck = (x, y, w, h) => {
      const bow = x + w, mid = y + h / 2;
      return `M${x} ${y}H${bow - h * .9}Q${bow} ${y} ${bow + h * .5} ${mid}Q${bow} ${y + h} ${bow - h * .9} ${y + h}H${x}Z`;
    };
    const parts = ['<rect class="scene-art-ground" width="320" height="200"/>'];
    [[34, 24], [52, 78], [70, 132]].forEach(([x, y], level) => {
      const w = 190, h = 44;
      parts.push(`<path class="scene-art-wall scene-art-site-hull" d="${deck(x, y, w, h)}"/>`);
      const grid = [];
      for (let gx = x + 11; gx < x + w - 12; gx += 11) grid.push(`M${gx} ${y + 2}v${h - 4}`);
      for (let gy = y + 11; gy < y + h; gy += 11) grid.push(`M${x + 2} ${gy}h${w - 24}`);
      parts.push(`<path class="scene-art-cave-grid" d="${grid.join('')}"/>`);
      parts.push(`<path class="scene-art-wall" d="M${x + 44} ${y}v${h}M${x + 150} ${y}v${h}"/>`);
      if (level < 2) parts.push(`<path class="scene-art-stairs" d="${[0, 1, 2, 3].map(step => `M${x + 96 + step * 3} ${y + 26}v12`).join('')}"/>`);
      parts.push(`<circle class="scene-art-pillar" cx="${x + 104}" cy="${y + h / 2}" r="2.6"/>`);
    });
    parts.push('<path class="scene-art-wall" d="M262 40h30v124h-30z"/>',
      '<path class="scene-art-cave-grid" d="M262 71h30M262 102h30M262 133h30"/>');
    svg.innerHTML = parts.join('');
  }

  async function call(url, body) {
    const response = await fetch(url, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Atlas-Session': token}, body: JSON.stringify(body)});
    const value = await response.json();
    if (!response.ok) throw Error(value.error || t('The scene request failed'));
    return value;
  }
  const say = (text, values) => { node('scene-site-status').textContent = t(text, values); };

  function open(focus = true) {
    section.hidden = false;
    node('scene-site-open').setAttribute('aria-expanded', 'true');
    if (focus) { section.scrollIntoView({block: 'start'}); section.focus(); }
    loadWorlds();
  }
  function close() {
    section.hidden = true;
    node('scene-site-open').setAttribute('aria-expanded', 'false');
    clearReview();
    node('scene-site-open').focus();
  }
  function clearReview() {
    proposal = null;
    urls.forEach(url => URL.revokeObjectURL(url));
    urls = [];
    node('scene-site-review').replaceChildren();
    node('scene-site-review').hidden = true;
    node('scene-site-create').disabled = true;
  }
  function setBusy(value) {
    busy = value;
    section.setAttribute('aria-busy', String(value));
    for (const control of section.querySelectorAll('select, input, button:not([data-panel-close])')) control.disabled = value;
    if (!value) {
      node('scene-site-place').disabled = !node('scene-site-world').value;
      node('scene-site-create').disabled = !proposal;
    }
  }

  let worldsLoaded = false;
  async function loadWorlds() {
    if (worldsLoaded) return;
    worldsLoaded = true;
    try {
      const data = await call('/api/scenes/targets');
      const select = node('scene-site-world');
      for (const row of data.worlds || []) select.append(new Option(row.name, row.id));
      const wanted = scope.get('world_id');
      if (wanted && [...select.options].some(option => option.value === wanted)) {
        select.value = wanted;
        await loadPlaces(wanted);
      }
    } catch (error) { say(error.message); }
  }
  async function loadPlaces(world) {
    const select = node('scene-site-place');
    select.replaceChildren(new Option(t('None'), ''));
    select.disabled = !world;
    if (!world) return;
    // A Compendium page names its place by its article; it leads the list.
    const article = scope.get('article_id');
    if (article && scope.get('world_id') === world) {
      select.append(new Option(scope.get('name') || article, `article:${article}`));
      select.value = `article:${article}`;
    }
    try {
      const data = await call(`/api/scenes/targets?world_id=${encodeURIComponent(world)}`);
      for (const row of data.features || []) select.append(new Option(row.name, `feature:${row.id}`));
    } catch (error) { say(error.message); }
  }

  function body() {
    const place = node('scene-site-place').value, world = node('scene-site-world').value;
    const out = {kind: node('scene-site-kind').value, variant: Number(node('scene-site-variant').value),
      name: node('scene-site-name').value.trim()};
    if (world) out.world_id = world;
    if (world && place.startsWith('feature:')) out.feature_id = place.slice(8);
    if (world && place.startsWith('article:')) out.article_id = place.slice(8);
    return out;
  }

  function review(result) {
    const host = node('scene-site-review');
    const heading = document.createElement('h3');
    heading.textContent = t('{name}: {kind}, {levels} levels, {rooms} numbered rooms', {
      name: result.name, kind: t(result.label), levels: result.levels.length, rooms: result.rooms});
    const grid = document.createElement('div');
    grid.className = 'scene-site-levels';
    for (const level of result.levels) {
      const figure = document.createElement('figure');
      const url = URL.createObjectURL(new Blob([level.svg], {type: 'image/svg+xml'}));
      urls.push(url);
      const image = document.createElement('img');
      image.src = url;
      image.alt = t('Plan of {level}', {level: level.name});
      const caption = document.createElement('figcaption');
      caption.textContent = t('{level} · {rooms} rooms', {level: level.name, rooms: level.rooms});
      figure.append(image, caption);
      grid.append(figure);
    }
    const table = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = t('Wandering table (d8)');
    const list = document.createElement('ol');
    for (const row of result.record.wandering) {
      const item = document.createElement('li');
      item.textContent = row.text;
      list.append(item);
    }
    table.append(summary, list);
    const note = document.createElement('p');
    note.className = 'side-note';
    const mode = result.record.mode;
    note.textContent = mode
      ? `${t(result.note)} ${t('It sails with Travel’s {mode}: about {km} km a day.', {mode: t(mode.label), km: Math.round(mode.speed_km_day)})}`
      : t(result.note);
    const parts = [heading, grid, table, note];
    const harbours = Array.isArray(result.harbour_scenes) ? result.harbour_scenes : [];
    if (harbours.length) {
      const moor = document.createElement('div');
      moor.className = 'scene-site-moor';
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.id = 'scene-site-moor';
      const text = document.createElement('span');
      text.textContent = t('Moor it in the port');
      label.append(box, ' ', text);
      moor.append(label);
      if (harbours.length > 1) {
        const pick = document.createElement('select');
        pick.id = 'scene-site-moor-scene';
        pick.setAttribute('aria-label', t('Harbour scene'));
        for (const row of harbours) pick.append(new Option(row.name, row.id));
        moor.append(pick);
      } else {
        const hint = document.createElement('p');
        hint.className = 'side-note';
        hint.textContent = t('Adds a ship marker and hotspot in {scene}.', {scene: harbours[0].name});
        moor.append(hint);
      }
      parts.push(moor);
    }
    host.replaceChildren(...parts);
    host.hidden = false;
  }

  async function preview(event) {
    event?.preventDefault();
    if (busy || !node('scene-site-form').reportValidity()) return;
    clearReview();
    const request = body();
    setBusy(true);
    say('Laying out the levels…');
    try {
      const result = await call('/api/scenes/site', {...request, action: 'preview'});
      proposal = {request, token: result.token, harbourScenes: result.harbour_scenes || []};
      // "What the place suggests" settles on a kind; show which.
      if (request.kind === 'auto') node('scene-site-kind').value = result.kind;
      proposal.request.kind = result.kind;
      review(result);
      say('Review the levels, then create the scenes. Change any choice to preview again.');
    } catch (error) { say(error.message); }
    finally { setBusy(false); }
  }
  async function create() {
    if (busy || !proposal) return;
    setBusy(true);
    say('Creating the scenes…');
    try {
      const payload = {...proposal.request, token: proposal.token, action: 'create'};
      if (node('scene-site-moor')?.checked) {
        const sceneId = node('scene-site-moor-scene')?.value || proposal.harbourScenes?.[0]?.id || '';
        if (sceneId) payload.moor_scene_id = sceneId;
      }
      const result = await call('/api/scenes/site', payload);
      say('Created {levels} scenes with {rooms} numbered rooms. Opening the entrance level…', {levels: result.levels.length, rooms: result.rooms});
      location.assign(result.url);
    } catch (error) { say(error.message); setBusy(false); }
  }

  picture();
  node('scene-site-open').addEventListener('click', () => open());
  node('scene-site-close').addEventListener('click', close);
  node('scene-site-form').addEventListener('submit', preview);
  node('scene-site-create').addEventListener('click', create);
  node('scene-site-world').addEventListener('change', async event => {
    clearReview();
    await loadPlaces(event.target.value);
  });
  for (const id of ['scene-site-kind', 'scene-site-place', 'scene-site-variant', 'scene-site-name']) {
    node(id).addEventListener('input', () => { if (proposal) { clearReview(); say('Options changed. Preview again before creating.'); } });
  }
  addEventListener('atlas:interface-language-changed', picture);
  if (scope.get('generate') === 'site') {
    if (scope.get('kind')) node('scene-site-kind').value = scope.get('kind');
    open();
  }
}());
