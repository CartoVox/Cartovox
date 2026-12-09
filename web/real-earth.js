/* Both Earth cards hand their build to the ordinary generation window.
   A region (or a box drawn on Earth's map) is built the ordinary region
   world's way: the host is Real Earth, then the chosen window is framed as
   the world's home map (world/earth_regions.py, world/region_worlds.py). */
let starting = false;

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

function payload(card, button) {
  return {tier: button.dataset.earthTier, physical_names: card.querySelector('[data-earth-names]').checked,
    name: card.querySelector('[data-earth-name]')?.value?.trim()
      || (selectedRegion(card) ? regionName(card) : t('Earth')),
    memory_profile: document.getElementById('header-memory-profile')?.value || 'standard',
    ...regionPayload(card)};
}

function regionName(card) {
  const select = regionSelect(card);
  if (!select || !selectedRegion(card)) return t('Earth');
  if (selectedRegion(card) === 'box') return t('Real Earth: drawn region');
  const option = select.selectedOptions?.[0];
  return t('Real Earth: {region}', {region: t(option?.textContent?.trim() || '')});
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
  const body = payload(card, button);
  const tier = body.earth_mode + '/' + body.tier;
  card.dataset.previewTier = tier;
  if (selectedRegion(card) === 'box' && !boxOf(card)) {
    show(card, t('Drag a box on Earth’s map first.'));
    return;
  }
  const result = await send({...payload(card, button), estimate_only: true});
  if (!starting && card.dataset.previewTier === tier) {
    const message = result.body.cost ? window.AtlasJobCosts.text(result.body.cost, result.ok ? 'text' : 'error')
      : window.AtlasInterfaceLanguage.say(result.body.i18n?.error, result.body.error);
    show(card, message);
  }
}

async function buildRegion(card, region, worldId, tier, prepareWorld, startJob) {
  const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/region-world`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({lat: region.lat, lon: region.lon, width: region.width,
      height: region.height, unit: region.unit || 'km', level: region.level || 'standard',
      name: regionName(card), choices: {}})});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    show(card, window.AtlasInterfaceLanguage.say(data.i18n?.error, data.error)
      || t('That region could not be started just now.'));
    return false;
  }
  if (data.status === 'ready') {
    prepareWorld()?.catch?.(() => {});
    show(card, t('{name} is ready', {name: regionName(card)}));
    return true;
  }
  prepareWorld()?.catch?.(() => {});
  startJob(data.world_id || worldId, {kind: 'region_map', subtitle: regionName(card),
    startText: t('Framing {name} on Earth’s ground…', {name: regionName(card)})});
  show(card, '');
  return true;
}

export async function build(card, button, {prepareWorld, startJob}) {
  if (starting) return;
  starting = true;
  const buttons = document.querySelectorAll('[data-earth-tier]');
  buttons.forEach(item => { item.disabled = true; });
  const tier = button.dataset.earthTier;
  try {
    delete card.dataset.previewTier;
    if (selectedRegion(card) === 'box' && !boxOf(card)) {
      show(card, t('Drag a box on Earth’s map first.'));
      return;
    }
    const result = await window.AtlasJobCosts.start(send, payload(card, button), value => show(card, value));
    if (!result.ok || !result.body.world_id) {
      show(card, window.AtlasInterfaceLanguage.say(result.body.i18n?.error, result.body.error)
        || t('This world could not be started just now.'));
      return;
    }
    const region = result.body.region;
    prepareWorld()?.catch?.(() => {});
    const options = {kind: 'generation', startText: t('Setting the world in motion…'),
      subtitle: t(tier === 'quick' ? 'Quick Earth' : 'Full Earth')};
    if (region) {
      // The host is only the region's ground: the region's own build opens
      // the reveal, so the host does not open a world in Studio first.
      options.reveal = true;
      options.subtitle = t(tier === 'quick' ? 'Quick Earth: {region}' : 'Full Earth: {region}',
        {region: t(region.name)});
      options.onComplete = data => buildRegion(card, region, data.world_id || result.body.world_id,
        tier, prepareWorld, startJob);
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
  return `${Math.abs(value).toFixed(0)}°${value < 0 ? negative : positive}`;
}

function updateBoxReading(card) {
  const caption = card.querySelector('[data-earth-box-reading]');
  const box = boxOf(card);
  if (!caption) return;
  caption.textContent = box
    ? t('Box: {west} to {east}, {south} to {north}', {
      west: degree(box.west, 'E', 'W'), east: degree(box.east, 'E', 'W'),
      south: degree(box.south, 'N', 'S'), north: degree(box.north, 'N', 'S')})
    : t('Drag a box on Earth’s map.');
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
  const draw = (a, b) => {
    const box = layer.getBoundingClientRect();
    rectNode.hidden = false;
    rectNode.style.left = `${Math.min(a.nx, b.nx) * box.width}px`;
    rectNode.style.top = `${Math.min(a.ny, b.ny) * box.height}px`;
    rectNode.style.width = `${Math.abs(b.nx - a.nx) * box.width}px`;
    rectNode.style.height = `${Math.abs(b.ny - a.ny) * box.height}px`;
  };

  layer.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    start = point(event);
    layer.setPointerCapture?.(event.pointerId);
  });
  layer.addEventListener('pointermove', event => {
    if (!start) return;
    const now = point(event);
    if (now) draw(start, now);
  });
  layer.addEventListener('pointerup', event => {
    if (!start) return;
    const end = point(event);
    const first = start;
    start = null;
    if (!end) return;
    if (Math.abs(end.lon - first.lon) < 1 || Math.abs(end.lat - first.lat) < 1) {
      show(card, t('Drag a larger box.'));
      return;
    }
    card._earthBox = {west: Math.min(first.lon, end.lon), east: Math.max(first.lon, end.lon),
      south: Math.min(first.lat, end.lat), north: Math.max(first.lat, end.lat)};
    updateBoxReading(card);
    show(card, '');
  });
  layer.addEventListener('pointercancel', () => { start = null; });
}

export function wire(card) {
  const select = regionSelect(card);
  if (!select || select.dataset.wired) return;
  select.dataset.wired = '1';
  const sync = () => {
    const box = card.querySelector('[data-earth-box]');
    if (box) box.hidden = selectedRegion(card) !== 'box';
    if (selectedRegion(card) === 'box') setupBox(card);
    updateBoxReading(card);
    show(card, '');
  };
  select.addEventListener('change', sync);
  sync();
}
