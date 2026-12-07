/* Maps of the world's moons and of the other planets in its system, in
   Sky & planet (world/body_maps.py). The viewer takes the sky window's body
   while it is open, as the constellation editor does: the map to pan and
   zoom, the face seen from the world as a disc, a globe to turn, feature
   names and a key; beside it why the body looks as it does, its gazetteer,
   and the author's choices (type, crater age and density, mare and ice
   share, a new roll of the seed), which are a specialist's and wait for
   Everything in Tools shown. Loads with the World workspace. */
(function attachAtlasBodyMaps(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBodyMaps = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function bodyMapsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const TYPES = [['airless', 'Airless rock'], ['icy', 'Icy'], ['volcanic', 'Volcanic'],
    ['desert', 'Dusty desert'], ['cloudy', 'Cloud-covered'], ['temperate', 'Temperate'], ['giant', 'Giant']];
  /* Each feature kind as the gazetteer names it, after the IAU's terms. */
  const KINDS = {
    crater: 'Crater', basin: 'Basin', mare: 'Mare', oceanus: 'Oceanus', mons: 'Mons',
    linea: 'Linea', sulcus: 'Sulcus', regio: 'Regio', sulci: 'Tiger stripes', patera: 'Patera',
    plume: 'Plume', planitia: 'Planitia', planum: 'Planum', valles: 'Valles', vallis: 'Vallis',
    labyrinthus: 'Labyrinthus', chaos: 'Chaos', fossae: 'Fossae', undae: 'Dune field',
    catena: 'Catena', dorsum: 'Dorsum', rupes: 'Rupes', facula: 'Facula', montes: 'Montes',
    corona: 'Corona', terra: 'Terra', tessera: 'Tessera', oval: 'Storm',
  };
  const MORPHOLOGY = {
    simple: 'Bowl-shaped crater', central_peak: 'Crater with a central peak',
    peak_ring: 'Peak-ring basin', multi_ring: 'Multi-ring basin',
  };
  const ROLES = {moon: 'Moon of this world', host_moon: 'Moon of the giant host', planet: 'Planet of this system',
    host: 'The giant this world orbits'};
  const NAMES = {'Dominant moon': 'Dominant moon', 'Giant host': 'Giant host'};
  /* The foot's Export: what each file is and its name. */
  const EXPORTS = [['map', 'Map (PNG)'], ['disc', 'Disc seen from this world (PNG)'],
    ['height', 'Height field (16-bit PNG)'], ['radar', 'Radar view (PNG)'],
    ['svg', 'Map with names (SVG)'], ['geojson', 'Named features (GeoJSON)']];
  const ENDINGS = {map: '-map.png', disc: '-disc.png', height: '-height.png', radar: '-radar.png',
    svg: '-map.svg', geojson: '.geojson'};
  const MAX_ZOOM = 8;

  /* A body's name as the reader says it: the two the app names itself in
     English are translated, an author's are kept. Exported for tests. */
  function bodyName(body) {
    return NAMES[body?.name] ? t(NAMES[body.name]) : String(body?.name ?? '');
  }

  /* A feature's line in the gazetteer: its kind, its size and its story. */
  function featureNote(row) {
    const kind = t(KINDS[row.kind] || 'Feature');
    const parts = [row.morphology ? t(MORPHOLOGY[row.morphology]) : kind];
    if (row.size_km > 0) parts.push(t('{size} km across', {size: Math.round(row.size_km)}));
    if (row.height_m > 0) parts.push(t('{height} m high', {height: Math.round(row.height_m)}));
    if (row.age_gyr > 0) parts.push(t('about {age} billion years old', {age: Number(row.age_gyr).toFixed(1)}));
    if (row.meaning) parts.push(t('“{meaning}”', {meaning: row.meaning}));
    return parts.join(' · ');
  }

  /* Where a latitude and longitude falls in a picture of the whole body,
     equirectangular, ``width`` by ``height`` pixels. Exported for tests. */
  function mapPoint(lat, lon, width, height) {
    return [(Number(lon) + 180) / 360 * width, (90 - Number(lat)) / 180 * height];
  }

  const DOT_RADIUS = 2.5;
  const overlaps = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];

  /* Where a feature's dot and name go among the names (``names``) and dots
     (``dots``) already drawn, each a box [left, top, right, bottom]: null
     when its dot would sit on a name or a dot, else its dot's box and, if one side
     of the dot is clear of every name and dot (and inside ``bounds``, the
     picture's box, when given), its name's box and the text's baseline
     start (``box`` null when none is). Right of the dot first, then left,
     above and below. Exported for tests. */
  function placeLabel(x, y, across, size, names, dots, bounds = null) {
    const reach = DOT_RADIUS + 1.5;
    const dot = [x - reach, y - reach, x + reach, y + reach];
    if (names.some(other => overlaps(dot, other)) || dots.some(other => overlaps(dot, other))) return null;
    const gap = DOT_RADIUS + 2.5;
    const sides = [[x + gap, y + size * 0.35], [x - gap - across, y + size * 0.35],
      [x - across / 2, y - gap - size * 0.25 - 1], [x - across / 2, y + gap + size * 0.8]];
    for (const [left, base] of sides) {
      const box = [left - 1, base - size * 0.8 - 1, left + across + 1, base + size * 0.25 + 1];
      const inside = !bounds || (box[0] >= bounds[0] && box[1] >= bounds[1] && box[2] <= bounds[2] && box[3] <= bounds[3]);
      if (inside && !names.some(other => overlaps(box, other)) && !dots.some(other => overlaps(box, other))
          && !overlaps(box, dot)) {
        return {dot, box, x: left, y: base};
      }
    }
    return {dot, box: null};
  }

  /* The orthographic view centred on (lat0, lon0): where a point falls,
     in units of the disc's radius, or null on the far side. */
  function globePoint(lat, lon, lat0, lon0) {
    const p = lat * Math.PI / 180, l = lon * Math.PI / 180, p0 = lat0 * Math.PI / 180, l0 = lon0 * Math.PI / 180;
    const cosc = Math.sin(p0) * Math.sin(p) + Math.cos(p0) * Math.cos(p) * Math.cos(l - l0);
    if (cosc < 0) return null;
    return [Math.cos(p) * Math.sin(l - l0),
      Math.cos(p0) * Math.sin(p) - Math.sin(p0) * Math.cos(p) * Math.cos(l - l0)];
  }

  function create(context = {}) {
    const doc = context.document;
    const win = context.window || doc?.defaultView || globalThis;
    const request = context.fetch;
    const worldId = typeof context.worldId === 'function' ? context.worldId : () => context.worldId;
    let host = null;
    let opened = false;
    let bodies = [];
    let answer = null;
    let current = null;
    let version = 0;
    let view = 'map';
    let materials = [];
    let zoom = 1;
    let pan = [0, 0];
    let turn = [0, 0];
    let pictures = {};
    let pixels = null;
    let drag = null;
    let resize = null;
    const listeners = [];
    const node = id => doc?.getElementById(id);

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push([target, type, handler, options]);
    }

    function status(text) {
      const line = node('sky-bm-status');
      if (line) line.textContent = text;
    }

    function base() {
      return `/api/worlds/${encodeURIComponent(worldId())}/body-maps`;
    }

    function fileUrl(what, download = false) {
      const params = new URLSearchParams({body: current, what, v: answer?.revision || ''});
      if (download) params.set('download', '1');
      return `${base()}/file?${params}`;
    }

    function surfaceColour(key, label, pickerLabel) {
      return `<div class="sky-bm-colour">
        <label><span>${escape(t(label))}</span><input data-bm-surface="${key}" type="text" maxlength="7" placeholder="#rrggbb" spellcheck="false"></label>
        <input data-bm-colour="${key}" type="color" aria-label="${escape(t(pickerLabel))}">
      </div>`;
    }

    function markup() {
      return `<div class="sky-bm-head">
        <button type="button" id="sky-bm-back" class="btn btn-ghost btn-sm">${escape(t('Back to the sky'))}</button>
        <h3 id="sky-bm-title">${escape(t('Body map'))}</h3>
        <label class="sky-field sky-bm-pick"><span>${escape(t('Body'))}</span><select id="sky-bm-body"></select></label>
      </div>
      <div class="sky-bm-body">
        <div class="sky-bm-main">
          <div class="sky-bm-tools">
            <div class="sky-bm-views" role="group" aria-label="${escape(t('View'))}">
              <button type="button" class="btn btn-ghost btn-sm" data-bm-view="map" aria-pressed="true">${escape(t('Map'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-bm-view="disc" aria-pressed="false">${escape(t('Disc'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-bm-view="globe" aria-pressed="false">${escape(t('Globe'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-bm-view="radar" aria-pressed="false" hidden>${escape(t('Radar'))}</button>
            </div>
            <label class="sky-bm-check"><input type="checkbox" id="sky-bm-names" checked> <span>${escape(t('Feature names'))}</span></label>
            <button type="button" class="btn btn-ghost btn-sm" id="sky-bm-zoom-in" aria-label="${escape(t('Zoom in'))}" title="${escape(t('Zoom in'))}">+</button>
            <button type="button" class="btn btn-ghost btn-sm" id="sky-bm-zoom-out" aria-label="${escape(t('Zoom out'))}" title="${escape(t('Zoom out'))}">−</button>
            <button type="button" class="btn btn-ghost btn-sm" id="sky-bm-reset">${escape(t('Reset view'))}</button>
          </div>
          <div class="sky-bm-stage" id="sky-bm-stage" aria-busy="false">
            <canvas id="sky-bm-canvas" tabindex="0" role="img" aria-label="${escape(t('Body map: drag to move, scroll to zoom'))}"></canvas>
          </div>
          <p id="sky-bm-hint" class="sky-hint"></p>
          <div id="sky-bm-legend" class="sky-key"></div>
        </div>
        <div class="sky-bm-side">
          <p id="sky-bm-kind" class="sky-bm-kind"></p>
          <details id="sky-bm-surface" class="sky-bm-section">
            <summary>${escape(t('Surface appearance'))}</summary>
            <div class="sky-fields">
              <label><span>${escape(t('Describe the surface'))}</span><input data-bm-surface="description" type="text" maxlength="160" placeholder="${escape(t('White marble with veins of iron'))}"></label>
              <label><span>${escape(t('Surface material'))}</span><select data-bm-surface="material"></select></label>
              ${surfaceColour('base_colour', 'Base colour', 'Pick a base colour')}
              ${surfaceColour('vein_colour', 'Vein colour', 'Pick a vein colour')}
            </div>
            <p class="side-note">${escape(t('Material and colour choices take priority over the description. Empty colour fields use the described or generated colours.'))}</p>
            <p id="sky-bm-unread" role="status" hidden></p>
            <div class="sky-bm-actions">
              <button type="button" class="btn btn-primary btn-sm" id="sky-bm-apply-surface">${escape(t('Apply appearance'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" id="sky-bm-clear-surface">${escape(t('Use generated appearance'))}</button>
            </div>
          </details>
          <section class="sky-bm-section"><h4>${escape(t('Why it looks like this'))}</h4><ul id="sky-bm-why"></ul></section>
          <section class="sky-bm-section"><h4>${escape(t('Gazetteer'))}</h4><ol id="sky-bm-features" class="sky-bm-features"></ol></section>
          <details id="sky-bm-adjust" class="sky-bm-section" data-depth="advanced">
            <summary>${escape(t('Adjust this body'))}</summary>
            <div class="sky-fields">
              <label><span>${escape(t('Body type'))}</span><select data-bm-choice="type"></select></label>
              <label><span>${escape(t('Surface age (billion years)'))}</span><input data-bm-choice="crater_age_gyr" type="number" min="0" max="4.5" step="0.001"></label>
              <label><span>${escape(t('Crater density (× the age’s)'))}</span><input data-bm-choice="crater_density" type="number" min="0" max="3" step="0.001"></label>
              <label><span>${escape(t('Mare share (%)'))}</span><input data-bm-choice="mare_share" type="number" min="0" max="60" step="0.001"></label>
              <label><span>${escape(t('Ice share (%)'))}</span><input data-bm-choice="ice_share" type="number" min="0" max="100" step="0.001"></label>
            </div>
            <label class="sky-bm-check"><input type="checkbox" data-bm-choice="near_side"> <span>${escape(t('Maria gather on the near side'))}</span></label>
            <p class="side-note">${escape(t('Leave a box empty for what the body’s physics gives. The near side is the face a locked moon turns to what it orbits.'))}</p>
            <div class="sky-bm-actions">
              <button type="button" class="btn btn-primary btn-sm" id="sky-bm-apply">${escape(t('Apply'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" id="sky-bm-reroll">${escape(t('Roll again'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" id="sky-bm-clear">${escape(t('Use its physics'))}</button>
            </div>
          </details>
        </div>
      </div>
      <div class="sky-bm-foot">
        <p id="sky-bm-status" role="status" aria-live="polite"></p>
        <label class="sky-export-what"><span class="sr-only">${escape(t('What to export'))}</span><select id="sky-bm-export-what"></select></label>
        <button type="button" class="btn btn-secondary" id="sky-bm-export">${escape(t('Export'))}</button>
      </div>`;
    }

    function fillSurface(body) {
      const surface = body.choices?.surface || {};
      const read = body.appearance || {};
      const material = host.querySelector('[data-bm-surface="material"]');
      material.innerHTML = `<option value="">${escape(t('Automatic'))}</option>`
        + sayAll(materials).map(row => `<option value="${escape(row.id)}">${escape(row.label)}</option>`).join('');
      for (const field of host.querySelectorAll('[data-bm-surface]')) {
        field.value = surface[field.dataset.bmSurface] || '';
      }
      for (const picker of host.querySelectorAll('[data-bm-colour]')) {
        picker.value = read[picker.dataset.bmColour] || '#808080';
      }
      const unread = node('sky-bm-unread');
      unread.hidden = !read.unread?.length;
      unread.textContent = read.unread?.length
        ? t('Words we could not use: {words}', {words: read.unread.join(', ')}) : '';
    }

    function saveSurface(clear = false) {
      if (answer?.body.id !== current || node('sky-bm-stage').getAttribute('aria-busy') === 'true') return;
      const choices = {...answer.body.choices};
      delete choices.surface;
      if (!clear) {
        choices.surface = Object.fromEntries([...host.querySelectorAll('[data-bm-surface]')]
          .map(field => [field.dataset.bmSurface, field.value.trim()]));
      }
      load(current, 'PATCH', {body: current, choices});
    }

    function fillChoices() {
      const pick = host.querySelector('[data-bm-choice="type"]');
      const body = answer?.body;
      const automatic = TYPES.find(([key]) => key === body?.auto_type)?.[1] || 'Airless rock';
      pick.innerHTML = `<option value="">${escape(t('From its physics ({type})', {type: t(automatic)}))}</option>`
        + TYPES.map(([key, label]) => `<option value="${key}">${escape(t(label))}</option>`).join('');
      const choices = body?.choices || {};
      pick.value = choices.type || '';
      const set = (key, value) => { host.querySelector(`[data-bm-choice="${key}"]`).value = value ?? ''; };
      set('crater_age_gyr', choices.crater_age_gyr);
      set('crater_density', choices.crater_density);
      set('mare_share', choices.mare_share === undefined ? '' : Math.round(choices.mare_share * 100));
      set('ice_share', choices.ice_share === undefined ? '' : Math.round(choices.ice_share * 100));
      const near = host.querySelector('[data-bm-choice="near_side"]');
      near.checked = choices.near_side ?? Boolean(body?.locked);
      near.disabled = !body?.locked;
    }

    function readChoices() {
      const out = {};
      const value = key => host.querySelector(`[data-bm-choice="${key}"]`).value;
      if (value('type')) out.type = value('type');
      for (const key of ['crater_age_gyr', 'crater_density']) if (value(key) !== '') out[key] = Number(value(key));
      for (const key of ['mare_share', 'ice_share']) if (value(key) !== '') out[key] = Number(value(key)) / 100;
      // A locked moon gathers its maria on the near side unless told not to.
      const near = host.querySelector('[data-bm-choice="near_side"]');
      if (!near.disabled && !near.checked) out.near_side = false;
      if (answer?.body?.choices?.seed !== undefined) out.seed = answer.body.choices.seed;
      if (answer?.body?.choices?.surface) out.surface = answer.body.choices.surface;
      return out;
    }

    function exports() {
      const pick = node('sky-bm-export-what');
      const images = new Set(answer?.images || []);
      const rows = EXPORTS.filter(([key]) => key !== 'radar' || images.has('radar'));
      const kept = pick.value;
      pick.innerHTML = rows.map(([key, label]) => `<option value="${key}">${escape(t(label))}</option>`).join('');
      if (rows.some(([key]) => key === kept)) pick.value = kept;
    }

    function renderSide() {
      const data = sayAll(answer);
      const body = data.body;
      node('sky-bm-title').textContent = bodyName(body);
      const type = TYPES.find(([key]) => key === data.type)?.[1] || '';
      node('sky-bm-kind').textContent = `${t(type)} · ${t(ROLES[body.role] || 'Body')} · ${t('{radius} km radius', {radius: Math.round(body.radius_km)})}`;
      node('sky-bm-why').innerHTML = (data.why || []).map(line => `<li>${escape(line)}</li>`).join('');
      node('sky-bm-features').innerHTML = (data.features || []).map(row => `<li><button type="button" class="sky-bm-feature" data-bm-feature="${escape(row.id)}"><strong>${escape(row.name)}</strong><span>${escape(featureNote(row))}</span></button></li>`).join('')
        || `<li class="side-note">${escape(t('No named features.'))}</li>`;
      node('sky-bm-legend').innerHTML = (data.legend || []).map(row => `<span class="sky-key-item"><i aria-hidden="true" style="--sky-key:${escape(row.colour)}"></i>${escape(row.label)}</span>`).join('');
      const radar = (data.images || []).includes('radar');
      const button = host.querySelector('[data-bm-view="radar"]');
      button.hidden = !radar;
      if (!radar && view === 'radar') view = 'map';
      fillChoices();
      fillSurface(body);
      exports();
      hint();
    }

    function hint() {
      const locked = answer?.body?.locked;
      node('sky-bm-hint').textContent = view === 'disc'
        ? t(locked ? 'The face it always turns to what it orbits.' : 'One face of it, as a telescope would show it.')
        : view === 'globe' ? t('Drag to turn the globe.') : t('Drag to move the map; scroll or use + and − to zoom.');
      for (const button of host.querySelectorAll('[data-bm-view]')) {
        button.setAttribute('aria-pressed', String(button.dataset.bmView === view));
      }
    }

    function picture(what) {
      if (pictures[what]?.revision === answer.revision) return pictures[what].promise;
      const image = new win.Image();
      const promise = new Promise((resolve, reject) => {
        image.onload = () => resolve(image);
        image.onerror = () => reject(Error(t('The body map could not be drawn.')));
      });
      image.src = fileUrl(what);
      pictures[what] = {revision: answer.revision, promise};
      return promise;
    }

    function canvasSize() {
      const canvas = node('sky-bm-canvas');
      const box = canvas.getBoundingClientRect();
      const ratio = Math.min(win.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.round(box.width * ratio));
      canvas.height = Math.max(1, Math.round(box.height * ratio));
      const ctx = canvas.getContext('2d');
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      return {ctx, width: box.width, height: box.height};
    }

    /* One feature's dot and name, placed so nothing covers anything else:
       the gazetteer lists the largest first, so a smaller feature whose dot
       would sit on a larger one's name or dot is left out, and its name goes
       beside its dot on whichever side is clear of every name and dot
       already drawn, or is left out when none is (``placeLabel``). */
    let placed = [];
    let dots = [];
    // The canvas's box: a name is never cut off at its edge.
    let stage = null;
    function label(ctx, text, x, y) {
      const size = parseFloat(ctx.font) || 12;
      const spot = placeLabel(x, y, ctx.measureText(text).width, size, placed, dots, stage);
      if (!spot) return;
      dots.push(spot.dot);
      ctx.lineWidth = 3;
      ctx.strokeStyle = 'rgba(0,0,0,0.75)';
      ctx.fillStyle = '#ffffff';
      ctx.beginPath();
      ctx.arc(x, y, DOT_RADIUS, 0, 2 * Math.PI);
      ctx.fill();
      ctx.stroke();
      if (!spot.box) return;
      placed.push(spot.box);
      ctx.strokeText(text, spot.x, spot.y);
      ctx.fillText(text, spot.x, spot.y);
    }

    async function draw() {
      if (!answer || !opened) return;
      const token = version;
      const {ctx, width, height} = canvasSize();
      const font = Math.max(12, parseFloat(win.getComputedStyle(node('sky-bm-canvas')).fontSize) || 12);
      ctx.font = `${font}px sans-serif`;
      const names = node('sky-bm-names').checked;
      let image;
      try {
        image = await picture(view === 'radar' ? 'radar' : view === 'disc' ? 'disc' : 'map');
      } catch (error) {
        status(error.message);
        return;
      }
      if (token !== version) return;
      ctx.clearRect(0, 0, width, height);
      placed = [];
      dots = [];
      stage = [0, 0, width, height];
      if (view === 'disc') {
        const side = Math.min(width, height) * zoom;
        const left = (width - side) / 2 + pan[0];
        const top = (height - side) / 2 + pan[1];
        ctx.drawImage(image, left, top, side, side);
        if (names) {
          const [lat0, lon0] = answer.centre || [0, 0];
          for (const row of answer.features) {
            const at = globePoint(row.lat, row.lon, lat0, lon0);
            if (at) label(ctx, row.name, left + side / 2 * (1 + at[0]), top + side / 2 * (1 - at[1]));
          }
        }
        return;
      }
      if (view === 'globe') {
        drawGlobe(ctx, image, width, height, names);
        return;
      }
      // The map: as wide as the stage at zoom 1, repeated round the body.
      const mapWidth = width * zoom;
      const mapHeight = mapWidth / 2;
      const top = Math.min(0, Math.max(height - mapHeight, (height - mapHeight) / 2 + pan[1]));
      const shift = ((pan[0] % mapWidth) + mapWidth) % mapWidth;
      for (let left = shift - mapWidth; left < width; left += mapWidth) {
        ctx.drawImage(image, left, mapHeight < height ? (height - mapHeight) / 2 : top, mapWidth, mapHeight);
        if (!names) continue;
        for (const row of answer.features) {
          const [x, y] = mapPoint(row.lat, row.lon, mapWidth, mapHeight);
          const sx = left + x;
          if (sx < -40 || sx > width + 40) continue;
          label(ctx, row.name, sx, (mapHeight < height ? (height - mapHeight) / 2 : top) + y);
        }
      }
    }

    /* The globe: each pixel of the disc read back from the map, turned by
       dragging. Drawn at no more than 360 pixels across. */
    function drawGlobe(ctx, image, width, height, names) {
      if (!pixels || pixels.revision !== answer.revision) {
        const sheet = doc.createElement('canvas');
        sheet.width = image.naturalWidth;
        sheet.height = image.naturalHeight;
        const pen = sheet.getContext('2d');
        pen.drawImage(image, 0, 0);
        pixels = {revision: answer.revision, width: sheet.width, height: sheet.height,
          data: pen.getImageData(0, 0, sheet.width, sheet.height).data};
      }
      const ratio = Math.min(win.devicePixelRatio || 1, 2);
      const across = Math.max(16, Math.min(width, height, 360));
      const side = Math.round(across * ratio);
      const out = ctx.createImageData(side, side);
      const [lat0, lon0] = turn;
      const p0 = lat0 * Math.PI / 180;
      const sin0 = Math.sin(p0), cos0 = Math.cos(p0);
      for (let j = 0; j < side; j++) {
        const y = 1 - 2 * (j + 0.5) / side;
        for (let i = 0; i < side; i++) {
          const x = 2 * (i + 0.5) / side - 1;
          const rho = Math.hypot(x, y);
          if (rho > 1) continue;
          const c = Math.asin(rho);
          const lat = Math.asin(Math.cos(c) * sin0 + (rho ? y * Math.sin(c) * cos0 / rho : 0));
          const lon = lon0 * Math.PI / 180 + Math.atan2(x * Math.sin(c), rho * Math.cos(c) * cos0 - y * Math.sin(c) * sin0);
          const u = Math.floor(((lon / (2 * Math.PI) + 0.5) % 1 + 1) % 1 * pixels.width);
          const v = Math.min(pixels.height - 1, Math.floor((0.5 - lat / Math.PI) * pixels.height));
          const from = (v * pixels.width + u) * 4, to = (j * side + i) * 4;
          const light = 0.75 + 0.25 * Math.sqrt(Math.max(0, 1 - rho * rho));
          out.data[to] = pixels.data[from] * light;
          out.data[to + 1] = pixels.data[from + 1] * light;
          out.data[to + 2] = pixels.data[from + 2] * light;
          out.data[to + 3] = 255;
        }
      }
      // putImageData writes device pixels, whatever the context's scale.
      const left = Math.round((width - across) / 2), top = Math.round((height - across) / 2);
      ctx.putImageData(out, Math.round(left * ratio), Math.round(top * ratio));
      if (!names) return;
      for (const row of answer.features) {
        const at = globePoint(row.lat, row.lon, lat0, lon0);
        if (at) label(ctx, row.name, left + across / 2 * (1 + at[0]), top + across / 2 * (1 - at[1]));
      }
    }

    function setView(next) {
      view = next;
      zoom = 1;
      pan = [0, 0];
      hint();
      draw();
    }

    async function load(id, method = 'GET', body = null) {
      const token = ++version;
      current = id;
      node('sky-bm-stage').setAttribute('aria-busy', 'true');
      status(t('Drawing the body map…'));
      try {
        const response = method === 'GET'
          ? await request(`${base()}?body=${encodeURIComponent(id)}`)
          : await request(base(), {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        const data = await response.json();
        if (token !== version || !opened) return;
        if (!response.ok) throw Error(sayAll(data).error || t('The body map could not be drawn.'));
        answer = data;
        node('sky-bm-body').value = id;
        turn = [0, ...(answer.centre || [0, 0]).slice(1)];
        renderSide();
        status('');
        await draw();
      } catch (error) {
        if (token === version) status(error.message || t('The body map could not be drawn.'));
      } finally {
        if (token === version) node('sky-bm-stage')?.setAttribute('aria-busy', 'false');
      }
    }

    async function loadList() {
      const response = await request(base());
      const data = await response.json();
      if (!response.ok) throw Error(sayAll(data).error || t('The body map could not be drawn.'));
      bodies = data.bodies || [];
      materials = data.materials || [];
      node('sky-bm-body').innerHTML = bodies.map(row => `<option value="${escape(row.id)}">${escape(bodyName(row))}</option>`).join('');
    }

    async function exportFile() {
      const what = node('sky-bm-export-what').value || 'map';
      if (!answer) return;
      status(t('Preparing the export…'));
      try {
        const response = await request(fileUrl(what, true));
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw Error(sayAll(body).error || t('The export could not be made.'));
        }
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const a = doc.createElement('a');
        const name = `${String(answer.body.name).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'body'}${ENDINGS[what]}`;
        a.href = url;
        a.download = name;
        a.click();
        win.setTimeout(() => URL.revokeObjectURL(url), 1000);
        status(t('Exported.'));
      } catch (error) {
        status(error.message);
      }
    }

    function bind() {
      listen(node('sky-bm-back'), 'click', () => close());
      listen(node('sky-bm-body'), 'change', () => load(node('sky-bm-body').value));
      listen(host, 'click', event => {
        const button = event.target.closest?.('[data-bm-view]');
        if (button) setView(button.dataset.bmView);
        const feature = event.target.closest?.('[data-bm-feature]');
        if (feature && answer) {
          const row = answer.features.find(item => item.id === feature.dataset.bmFeature);
          if (row) focusFeature(row);
        }
      });
      listen(node('sky-bm-names'), 'change', draw);
      listen(node('sky-bm-zoom-in'), 'click', () => { zoom = Math.min(MAX_ZOOM, zoom * 1.5); draw(); });
      listen(node('sky-bm-zoom-out'), 'click', () => { zoom = Math.max(1, zoom / 1.5); draw(); });
      listen(node('sky-bm-reset'), 'click', () => setView(view));
      const canvas = node('sky-bm-canvas');
      listen(canvas, 'pointerdown', event => {
        drag = {x: event.clientX, y: event.clientY, pan: [...pan], turn: [...turn]};
        canvas.setPointerCapture?.(event.pointerId);
      });
      listen(canvas, 'pointermove', event => {
        if (!drag) return;
        const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
        if (view === 'globe') {
          turn = [Math.max(-90, Math.min(90, drag.turn[0] + dy * 0.5)), drag.turn[1] - dx * 0.5];
        } else {
          pan = [drag.pan[0] + dx, drag.pan[1] + dy];
        }
        draw();
      });
      listen(canvas, 'pointerup', () => { drag = null; });
      listen(canvas, 'pointercancel', () => { drag = null; });
      listen(canvas, 'wheel', event => {
        if (view === 'globe') return;
        event.preventDefault();
        const box = canvas.getBoundingClientRect();
        const before = zoom;
        zoom = Math.max(1, Math.min(MAX_ZOOM, zoom * (event.deltaY < 0 ? 1.2 : 1 / 1.2)));
        const x = event.clientX - box.left;
        pan[0] = x - (x - pan[0]) * zoom / before;
        draw();
      }, {passive: false});
      listen(canvas, 'keydown', event => {
        const step = 40;
        const moves = {ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step]};
        if (moves[event.key]) {
          event.preventDefault();
          if (view === 'globe') turn = [Math.max(-90, Math.min(90, turn[0] - moves[event.key][1] / 4)), turn[1] - moves[event.key][0] / 4];
          else pan = [pan[0] + moves[event.key][0], pan[1] + moves[event.key][1]];
          draw();
        } else if (event.key === '+' || event.key === '=') {
          zoom = Math.min(MAX_ZOOM, zoom * 1.5); draw();
        } else if (event.key === '-') {
          zoom = Math.max(1, zoom / 1.5); draw();
        }
      });
      listen(node('sky-bm-apply-surface'), 'click', () => saveSurface());
      listen(node('sky-bm-clear-surface'), 'click', () => saveSurface(true));
      for (const picker of host.querySelectorAll('[data-bm-colour]')) {
        const field = host.querySelector(`[data-bm-surface="${picker.dataset.bmColour}"]`);
        listen(picker, 'input', () => { field.value = picker.value; });
        listen(field, 'input', () => { if (/^#[a-f0-9]{6}$/i.test(field.value)) picker.value = field.value; });
      }
      listen(node('sky-bm-apply'), 'click', () => load(current, 'PATCH', {body: current, choices: readChoices()}));
      listen(node('sky-bm-reroll'), 'click', () => {
        const choices = readChoices();
        choices.seed = ((Number(answer?.body?.choices?.seed) || 0) + 1 + Math.floor(Math.random() * 997)) % 1000000;
        load(current, 'PATCH', {body: current, choices});
      });
      listen(node('sky-bm-clear'), 'click', () => load(current, 'PATCH', {body: current, choices: {}}));
      listen(node('sky-bm-export'), 'click', exportFile);
      if (win.ResizeObserver) {
        resize = new win.ResizeObserver(() => { if (opened) draw(); });
        resize.observe(node('sky-bm-stage'));
      }
      listen(win, 'atlas:interface-language-changed', () => {
        if (!host) return;
        const keep = {view, zoom, pan: [...pan]};
        host.innerHTML = markup();
        while (listeners.length) {
          const [target, type, handler, options] = listeners.pop();
          target.removeEventListener(type, handler, options);
        }
        resize?.disconnect();
        bind();
        ({view, zoom} = keep);
        pan = keep.pan;
        node('sky-bm-body').innerHTML = bodies.map(row => `<option value="${escape(row.id)}">${escape(bodyName(row))}</option>`).join('');
        if (answer) { node('sky-bm-body').value = current; renderSide(); draw(); }
      });
    }

    function focusFeature(row) {
      if (view === 'globe') {
        turn = [row.lat, row.lon];
      } else if (view === 'map' || view === 'radar') {
        const box = node('sky-bm-canvas').getBoundingClientRect();
        zoom = Math.max(zoom, 3);
        const [x, y] = mapPoint(row.lat, row.lon, box.width * zoom, box.width * zoom / 2);
        pan = [box.width / 2 - x, box.height / 2 - y - (box.height - box.width * zoom / 2) / 2];
      }
      draw();
    }

    /* Open the viewer in ``section`` on ``bodyId`` (or the first body). */
    async function open(section, bodyId = null) {
      host = section;
      if (!host) return;
      if (!host.dataset.bmReady) {
        host.innerHTML = markup();
        host.dataset.bmReady = '1';
        bind();
      }
      opened = true;
      host.hidden = false;
      pictures = {};
      pixels = null;
      answer = null;
      view = 'map';
      zoom = 1;
      pan = [0, 0];
      hint();
      try {
        await loadList();
      } catch (error) {
        status(error.message);
        return;
      }
      const first = bodyId && bodies.some(row => row.id === bodyId) ? bodyId : bodies[0]?.id;
      if (!first) {
        status(t('This sky has no moons or planets to map. Add them in the Sky setup.'));
        return;
      }
      await load(first);
      node('sky-bm-canvas')?.focus({preventScroll: true});
    }

    function close() {
      if (!opened) return;
      opened = false;
      version++;
      if (host) host.hidden = true;
      context.onClose?.();
    }

    function dispose() {
      close();
      resize?.disconnect();
      while (listeners.length) {
        const [target, type, handler, options] = listeners.pop();
        target.removeEventListener(type, handler, options);
      }
      if (host) delete host.dataset.bmReady;
      host = null;
    }

    return Object.freeze({open, close, dispose, isOpen: () => opened});
  }

  return {create, bodyName, featureNote, mapPoint, globePoint, placeLabel};
}));
