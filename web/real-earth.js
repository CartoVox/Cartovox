/* The Create card hands its build to the ordinary generation window.
   A region (or a box drawn on Earth's map) is built the ordinary region
   world's way: the host is Real Earth, then the chosen window is framed as
   the world's home map (world/earth_regions.py, world/region_worlds.py). */
let starting = false;
let previewGeneration = 0;

function t(key, values) {
  return window.AtlasInterfaceLanguage?.t(key, values) ?? key;
}

function regionSelect(card) {
  return card.querySelector('[data-earth-region]');
}

function selectedRegion(card) {
  return String(regionSelect(card)?.value || '');
}

function boxOf(card) {
  return card?._earthBox || null;
}

function regionPayload(card) {
  const region = selectedRegion(card);
  if (!region) return {};
  if (region === 'box') return {region: 'box', box: boxOf(card) || undefined};
  return {region};
}

function fitBudget(card) {
  const raw = card.querySelector('[data-earth-fit-memory]')?.value;
  if (raw === '' || raw === null || raw === undefined) return null;
  const gb = Number(raw);
  return Number.isFinite(gb) && gb >= 0 ? Math.round(gb * 1e9) : null;
}

function fitText(card) {
  const fit = card.earthPreview?.fit;
  if (!fit) return '';
  const said = window.AtlasFormatting?.fitMemoryText?.(fit, t) || '';
  const note = fit.resampled
    ? t('Real Earth’s 0.25° foundation is 1440 × 720; a finer grid resamples it rather than adding measured ground.')
    : '';
  return [said, note].filter(Boolean).join(' · ');
}

function rememberFit(card, fit) {
  if (!fit) return;
  const input = card.querySelector('[data-earth-fit-memory]');
  const total = Number(fit.total_bytes || 0);
  if (input) {
    if (!input.value && Number(fit.budget_bytes) > 0) {
      input.value = (Number(fit.budget_bytes) / 1e9).toFixed(1);
    }
    if (total > 0) input.max = (total / 1e9).toFixed(1);
    else input.removeAttribute?.('max');
  }
  const grid = card.querySelector('[data-earth-fit-grid]');
  if (grid && fit.width) grid.textContent = `${fit.width} × ${fit.height}`;
}

function payload(card, button) {
  const mode = card.querySelector('[data-earth-mode]:checked').value;
  const budget = fitBudget(card);
  return {tier: button.dataset.earthTier, earth_mode: mode,
    physical_names: mode === 'observed' || card.querySelector('[data-earth-names]').checked,
    name: regionName(card),
    memory_profile: document.getElementById('header-memory-profile')?.value || 'standard',
    ...(button.dataset.earthTier === 'fit' && budget !== null
      ? {fit_budget_bytes: budget} : {}),
    ...seasonPayload(card),
    ...regionPayload(card)};
}

/* The author's seasons (world/author_seasons.py): a ready-made choice names
   the part of the year that is kept, the strength slider how much of the
   swing round it is left. As on Earth sends nothing. */
function seasonsOf(card) {
  const select = card.querySelector('[data-season-preset]');
  if (!select) return null;
  const warmer = Number(card.querySelector('[data-season-warmer]').value);
  return {preset: select.value,
    strength: Number(card.querySelector('[data-season-strength]').value) / 100,
    warmer_c: Number.isFinite(warmer) ? Math.max(-30, Math.min(30, warmer)) : 0};
}

function seasonPayload(card) {
  const seasons = seasonsOf(card);
  return seasons && (seasons.strength !== 1 || seasons.warmer_c) ? {seasons} : {};
}

/* What the choice makes of the chosen place, in plain words, before any
   build: the coldest and the warmest month against Earth's own. */
let seasonsAsked = 0;
let seasonsTimer = 0;
export function readSeasons(card, wait = 0) {
  clearTimeout(seasonsTimer);
  seasonsTimer = setTimeout(() => askSeasons(card).catch(() => {}), wait);
}

async function askSeasons(card) {
  const seasons = seasonsOf(card);
  if (!seasons) return;
  const asked = ++seasonsAsked;
  const region = selectedRegion(card);
  const box = boxOf(card);
  const query = new URLSearchParams({preset: seasons.preset, strength: seasons.strength, warmer: seasons.warmer_c});
  if (region && (region !== 'box' || box)) query.set('region', region);
  if (region === 'box' && box) for (const [edge, value] of Object.entries(box)) query.set(edge, value);
  const response = await fetch('/api/real-earth/seasons?' + query);
  const answer = await response.json();
  if (asked !== seasonsAsked) return;
  card.earthSeasons = response.ok ? answer : null;
  saySeasons(card);
}

function saySeasons(card) {
  const meaning = card.querySelector('[data-season-meaning]');
  const reading = card.querySelector('[data-season-reading]');
  if (!meaning || !reading) return;
  const answer = card.earthSeasons;
  const say = window.AtlasInterfaceLanguage?.say || ((_message, text) => text);
  meaning.textContent = answer ? say(answer.i18n?.meaning, answer.meaning) : '';
  sayGround(card);
  const seen = answer?.reading;
  if (!seen) {
    reading.textContent = '';
    return;
  }
  const degrees = value => window.AtlasUnits.format('temperature-c', value);
  const place = selectedRegion(card) && (selectedRegion(card) !== 'box' || boxOf(card))
    ? t('In the middle of this region') : t('In the middle of Germany');
  const observed = card.querySelector('[data-earth-mode]:checked')?.value === 'observed';
  reading.textContent = [
    answer.changed
      ? t('{place}, the coldest month is about {cold} and the warmest about {warm}. On Earth they are {earthCold} and {earthWarm}.', {
        place, cold: degrees(seen.coldest_c), warm: degrees(seen.warmest_c),
        earthCold: degrees(seen.earth.coldest_c), earthWarm: degrees(seen.earth.warmest_c)})
      : t('{place}, the coldest month is about {cold} and the warmest about {warm}.', {
        place, cold: degrees(seen.coldest_c), warm: degrees(seen.warmest_c)}),
    say(seen.i18n?.note, seen.note),
    answer.changed && !observed ? t('Simulated Earth works out its own ice and winds, so it can end a few degrees from this.') : '',
  ].filter(Boolean).join(' ');
}

/* A small region's hills are only as good as the heights installed: say so,
   and offer the middle height pack (world/earth_heights.py) where none is. */
const GROUND_PACK = 'earth-heights-1m';
let groundTimer = 0;
function sayGround(card) {
  const holder = card.querySelector('[data-earth-ground]');
  if (!holder) return;
  const answer = card.earthSeasons;
  const say = window.AtlasInterfaceLanguage?.say || ((_message, text) => text);
  const pack = answer?.pack;
  const get = holder.querySelector('[data-earth-ground-get]');
  // The card says this line again at every quote and language change: a
  // running download keeps its own words until it ends.
  const percent = card.heightsPercent;
  const following = pack && percent !== undefined;
  holder.hidden = !answer?.ground;
  holder.querySelector('[data-earth-ground-note]').textContent = following
    ? t('Downloading finer heights: {percent}%', {percent})
    : [answer?.ground && say(answer.i18n?.ground, answer.ground), pack && card.heightsError]
      .filter(Boolean).join(' ');
  get.hidden = !pack;
  if (pack) {
    get.textContent = following ? t('Cancel')
      : t('Download finer heights, {size} MB', {size: Math.round(pack.size / 1048576)});
    // Started on another page, or before this one was opened again.
    if (!following && pack.phase === 'downloading') followHeights(card);
  }
}

async function followHeights(card, action = null) {
  clearTimeout(groundTimer);
  card.heightsError = '';
  card.heightsPercent ??= 0;
  sayGround(card);
  try {
    const response = await fetch('/api/real-earth/heights', action ? {method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action, pack: GROUND_PACK})} : {});
    const answer = await response.json();
    const say = window.AtlasInterfaceLanguage?.say || ((_message, text) => text);
    if (!response.ok) throw new Error(say(answer.i18n?.error, answer.error));
    const pack = answer.packs.find(item => item.id === GROUND_PACK);
    if (pack.phase === 'downloading') {
      card.heightsPercent = Math.min(100, Math.round(100 * pack.received / pack.size));
      sayGround(card);
      clearTimeout(groundTimer);
      groundTimer = setTimeout(() => followHeights(card), 700);
      return;
    }
    if (pack.error) throw new Error(say(pack.i18n?.error, pack.error));
  } catch (error) {
    card.heightsError = error.message;
  }
  delete card.heightsPercent;
  // Installed or not, the card asks again what the hills come from.
  if (card.earthSeasons?.pack) card.earthSeasons.pack.phase = 'idle';
  sayGround(card);
  readSeasons(card);
}

function wireSeasons(card) {
  card.querySelector('[data-earth-ground-get]')?.addEventListener('click', () => {
    followHeights(card, card.heightsPercent === undefined ? 'download' : 'cancel');
  });
  const select = card.querySelector('[data-season-preset]');
  const strength = card.querySelector('[data-season-strength]');
  const warmer = card.querySelector('[data-season-warmer]');
  if (!select || !strength || !warmer) return;
  const value = card.querySelector('[data-season-strength-value]');
  const shown = () => {
    value.textContent = window.AtlasFormatting.localeString(Number(strength.value) / 100, {style: 'percent'});
    card._earthPreview = null;
    delete card.earthPreview;
  };
  select.addEventListener('change', () => {
    strength.value = String(Math.round(Number(select.selectedOptions[0].dataset.strength) * 100));
    shown();
    readSeasons(card);
  });
  strength.addEventListener('input', () => {
    // Round the yearly average the slider is the choice: the menu follows it.
    const share = Number(strength.value) / 100;
    if (select.selectedOptions[0].dataset.hold === 'year') {
      const named = [...select.options].find(option => option.dataset.hold === 'year'
        && Number(option.dataset.strength) === share);
      select.value = named ? named.value : share < 1 ? 'gentle' : 'strong';
    }
    shown();
    readSeasons(card, 120);
  });
  warmer.addEventListener('input', () => { shown(); readSeasons(card, 120); });
  shown();
}

function regionName(card) {
  const select = regionSelect(card);
  if (!select || !selectedRegion(card)) return t('Earth');
  if (selectedRegion(card) === 'box') return t('Real Earth: drawn region');
  const option = select.selectedOptions?.[0];
  return t('Real Earth: {region}', {region: t(option.dataset.i18n)});
}

async function send(body) {
  const url = '/api/real-earth/build' + (body.estimate_only ? '?estimate=1' : '');
  const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)});
  return {ok: response.ok, body: await response.json()};
}

function show(card, value) {
  const status = card.querySelector('[data-earth-status]');
  window.AtlasJobCosts.display(status, value);
}

export async function preview(card, button) {
  const preview = Symbol();
  card._earthPreview = preview;
  if (selectedRegion(card) === 'box' && !boxOf(card)) {
    show(card, boxHint(card));
    return;
  }
  const body = payload(card, button);
  const tier = body.earth_mode + '/' + body.tier;
  card.dataset.previewTier = tier;
  const generation = ++previewGeneration;
  const result = await send({...body, estimate_only: true});
  if (starting || card._earthPreview !== preview || generation !== previewGeneration
      || card.dataset.previewTier !== tier) return;
  card.earthPreview = result.body;
  rememberFit(card, result.body.fit);
  resay(card);
}

export function resay(card) {
  saySeasons(card);
  if (selectedRegion(card) === 'box') updateBoxReading(card);
  if (selectedRegion(card) === 'box' && !boxOf(card)) {
    show(card, boxHint(card));
    return true;
  }
  const body = card.earthPreview;
  if (!body) return false;
  const message = body.cost ? window.AtlasJobCosts.text(body.cost, body.cost.error ? 'error' : 'text')
    : window.AtlasInterfaceLanguage.say(body.i18n?.error, body.error);
  show(card, [message, fitText(card)].filter(Boolean).join(' · '));
  return true;
}

async function buildRegion(card, region, name, worldId, openWorld, startJob) {
  const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/region-world`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({lat: region.lat, lon: region.lon, width: region.width,
      height: region.height, unit: region.unit || 'km', level: region.level || 'standard',
      name, choices: {}})});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    show(card, window.AtlasInterfaceLanguage.say(data.i18n?.error, data.error)
      || t('That region could not be started just now.'));
    return false;
  }
  if (data.status === 'ready') {
    await openWorld(worldId);
    show(card, t('{name} is ready', {name}));
    return true;
  }
  startJob(data.world_id || worldId, {kind: 'region_map', subtitle: name, reveal: true,
    onComplete: data => openWorld(data.world_id || worldId),
    startText: t('Framing {name} on Earth’s ground…', {name})});
  show(card, '');
  return true;
}

export async function build(card, button, {prepareWorld, startJob, openWorld}) {
  if (starting) return;
  starting = true;
  previewGeneration += 1;
  delete card.earthPreview;
  const buttons = document.querySelectorAll('[data-earth-tier]');
  buttons.forEach(item => { item.disabled = true; });
  const tier = button.dataset.earthTier;
  try {
    card._earthPreview = null;
    if (selectedRegion(card) === 'box' && !boxOf(card)) {
      show(card, boxHint(card));
      return;
    }
    const request = payload(card, button);
    if (request.tier === 'fit') {
      // Name the chosen grid before the build starts, even when the author
      // clicked without first hovering for a preview.
      const review = await send({...request, estimate_only: true});
      if (review.ok && review.body.fit) {
        card.earthPreview = review.body;
        rememberFit(card, review.body.fit);
        request.fit_budget_bytes = review.body.fit.budget_bytes;
        resay(card);
      }
    }
    const result = await window.AtlasJobCosts.start(send, request, value =>
      show(card, [value, fitText(card)].filter(Boolean).join(' · ')));
    if (!result.ok || !result.body.world_id) {
      show(card, window.AtlasInterfaceLanguage.say(result.body.i18n?.error, result.body.error)
        || t('This world could not be started just now.'));
      return;
    }
    const region = result.body.region;
    prepareWorld()?.catch?.(() => {});
    const options = {kind: 'generation', startText: t('Setting the world in motion…'),
      subtitle: t(tier === 'quick' ? 'Quick Earth' : tier === 'fit' ? 'Fit to my memory' : 'Full Earth')};
    if (region) {
      // The host is only the region's ground: the region's own build opens
      // the reveal, so the host does not open a world in Studio first.
      options.reveal = true;
      options.nextStep = t('Framing {name} on Earth’s ground…', {name: t(region.name)});
      options.next = t('The whole globe is built first; {region} is drawn from it next.', {region: t(region.name)});
      options.subtitle = t(tier === 'quick' ? 'Quick Earth: {region}'
        : tier === 'fit' ? 'Fit to my memory: {region}' : 'Full Earth: {region}',
        {region: t(region.name)});
      options.onComplete = data => buildRegion(card, region, request.name, data.world_id || result.body.world_id,
        openWorld, startJob).catch(() => {
        show(card, t('That region could not be started just now.'));
        return false;
      });
    }
    startJob(result.body.world_id, options);
    show(card, '');
  } catch (error) {
    show(card, t('This world could not be started just now.'));
  } finally {
    starting = false;
    buttons.forEach(item => { item.disabled = false; });
  }
}

/* The box an author draws on Earth's map. The picture is a whole-world
   equirectangular image, so fractions read straight to longitude and
   latitude; the rectangle is clamped to the map and refused across the
   date line, which the server would have to turn into two frames. */
function degree(value, positive, negative) {
  const number = window.AtlasFormatting.localeString(Math.abs(value), {maximumFractionDigits: 3});
  return `${number}°${value < 0 ? negative : positive}`;
}

function boxHint(card) {
  return card._earthBoxError ? t(card._earthBoxError) : t('Drag between opposite corners or enter the four edges below.');
}

function updateBoxReading(card) {
  const caption = card.querySelector('[data-earth-box-reading]');
  const box = boxOf(card);
  if (!caption) return;
  caption.lang = document.documentElement.lang;
  caption.textContent = box
    ? t('Box: {west} to {east}, {south} to {north}', {
      west: degree(box.west, 'E', 'W'), east: degree(box.east, 'E', 'W'),
      south: degree(box.south, 'N', 'S'), north: degree(box.north, 'N', 'S')})
    : (card._earthBoxError ? t(card._earthBoxError) : t('Drag a box on Earth’s map.'));
}

function setupBox(card) {
  const layer = card.querySelector('[data-earth-box-layer]');
  const image = card.querySelector('[data-earth-box-image]');
  const rectNode = card.querySelector('[data-earth-box-rect]');
  if (!layer || !image || !rectNode || layer.dataset.ready) return;
  layer.dataset.ready = '1';
  let start = null;

  const point = event => {
    const rect = image.getBoundingClientRect();
    if (!(rect.width > 0 && rect.height > 0)) return null;
    const nx = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    return {nx, ny, lat: 90 - ny * 180, lon: nx * 360 - 180};
  };
  image.src = image.dataset.src;
  const edges = [...card.querySelectorAll('[data-earth-edge]')];
  const draw = box => {
    rectNode.hidden = !box;
    if (!box) return;
    Object.assign(rectNode.style, {
      left: (box.west + 180) / 360 * 100 + '%', top: (90 - box.north) / 180 * 100 + '%',
      width: (box.east - box.west) / 360 * 100 + '%', height: (box.north - box.south) / 180 * 100 + '%',
    });
  };
  const bounds = (a, b) => ({
    west: Math.min(a.lon, b.lon), east: Math.max(a.lon, b.lon),
    south: Math.min(a.lat, b.lat), north: Math.max(a.lat, b.lat),
  });
  const change = (box, error = null) => {
    if (box) {
      // Use the same centre-latitude measurement as earth_regions.drawn_box.
      const kmPerDegree = Math.PI * 6371 / 180;
      const width = (box.east - box.west) * kmPerDegree * Math.cos((box.north + box.south) * Math.PI / 360);
      const height = (box.north - box.south) * kmPerDegree;
      if (Math.min(width, height) < 10 || Math.max(width, height) > 8000) {
        box = null;
        error = 'Each side of an Earth region must be between 10 and 8,000 km.';
      }
    }
    card._earthBoxError = error;
    card._earthPreview = null;
    delete card.earthPreview;
    card._earthBox = box;
    draw(box);
    updateBoxReading(card);
    show(card, '');
    readSeasons(card, 120);
  };
  for (const edge of edges) edge.addEventListener('input', () => {
    const box = Object.fromEntries(edges.map(input => [input.dataset.earthEdge, input.valueAsNumber]));
    if (edges.some(input => !input.value)) return change(null);
    if (box.west < -180 || box.east > 180 || box.west >= box.east) {
      return change(null, 'Choose west and east between −180° and 180°, without crossing the date line.');
    }
    if (box.south < -90 || box.north > 90 || box.south >= box.north) {
      return change(null, 'Enter a southern edge below the northern edge, both between −90° and 90°.');
    }
    change(box);
  });
  layer.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    start = point(event);
    layer.setPointerCapture?.(event.pointerId);
  });
  layer.addEventListener('pointermove', event => {
    if (!start) return;
    const now = point(event);
    if (now) draw(bounds(start, now));
  });
  layer.addEventListener('pointerup', event => {
    if (!start) return;
    const end = point(event);
    const first = start;
    start = null;
    if (!end) return;
    if (end.lon === first.lon || end.lat === first.lat) {
      draw(boxOf(card));
      show(card, t('Drag a larger box.'));
      return;
    }
    const box = bounds(first, end);
    for (const edge of edges) edge.value = box[edge.dataset.earthEdge].toFixed(5);
    change(box);
  });
  layer.addEventListener('pointercancel', () => { start = null; draw(boxOf(card)); });
}

export function wire(card) {
  const select = regionSelect(card);
  if (!select || select.dataset.wired) return;
  select.dataset.wired = '1';
  const sync = () => {
    card._earthPreview = null;
    delete card.earthPreview;
    const box = card.querySelector('[data-earth-box]');
    if (box) box.hidden = selectedRegion(card) !== 'box';
    if (selectedRegion(card) === 'box') setupBox(card);
    updateBoxReading(card);
    show(card, '');
    readSeasons(card);
  };
  wireSeasons(card);
  for (const mode of card.querySelectorAll('[data-earth-mode]')) mode.addEventListener('change', sync);
  select.addEventListener('change', sync);
  const budget = card.querySelector('[data-earth-fit-memory]');
  budget?.addEventListener('change', () => {
    card._earthPreview = null;
    delete card.earthPreview;
    show(card, '');
  });
  sync();
}
