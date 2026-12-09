/* A ruined or recovering home on a saved world.

The button in the Tools menu loads this module. It reads the sidecar, moves
a recovering world's epoch, quotes a copy, and starts the costed job. The
original stays unless the author chooses to replace it.
*/
const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
  ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

const EPOCHS = Object.freeze(['wasteland', 'pioneer', 'grass', 'recovered']);

function say(message, english) {
  if (message && typeof message === 'object' && message.key) return t(message.key, message.values || {});
  return english == null ? '' : String(english);
}

function epochLabel(epoch) {
  if (epoch === 'wasteland') return t('Wasteland');
  if (epoch === 'pioneer') return t('Pioneer scrub');
  if (epoch === 'grass') return t('Grass and forest');
  if (epoch === 'recovered') return t('Recovered');
  return '';
}

function node(id) {
  return document.getElementById(id);
}

// The page keeps the open world on a classic-script binding. This file is a
// module, so the tool that loads it hands that binding in.
let worldReader = () => globalThis.state?.activeWorldId || '';

export function useWorld(reader) {
  if (typeof reader === 'function') worldReader = reader;
}

function worldId() {
  const value = worldReader();
  return value == null ? '' : String(value);
}

let bound = false;
let shown = null;
let polling = 0;

function setStatus(text, key) {
  const status = node('home-fate-status');
  if (!status) return;
  if (key) status.setAttribute('data-i18n', key);
  status.textContent = text;
}

function paint(record) {
  shown = record;
  const line = node('home-fate-line');
  if (line) {
    const message = record?.i18n?.chronicle_line;
    const english = record?.chronicle_line || t('This world is still living.');
    line.textContent = say(message, english);
    if (message?.key) line.setAttribute('data-i18n', message.key);
  }
  const row = node('home-fate-epoch-row');
  const slider = node('home-fate-epoch');
  const recovering = Boolean(record?.present && record.kind === 'recovering');
  if (row) row.hidden = !recovering;
  if (recovering && slider) {
    const index = Math.max(0, EPOCHS.indexOf(record.epoch));
    slider.value = String(index);
    const name = node('home-fate-epoch-name');
    if (name) {
      name.textContent = epochLabel(record.epoch);
      name.setAttribute('data-i18n', record.epoch === 'wasteland' ? 'Wasteland'
        : record.epoch === 'pioneer' ? 'Pioneer scrub'
          : record.epoch === 'grass' ? 'Grass and forest' : 'Recovered');
    }
  }
}

async function post(body) {
  const response = await fetch(`/api/worlds/${encodeURIComponent(worldId())}/home-fate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(say(data.i18n?.error, data.error) || t('Could not ruin this world.'));
    error.body = data;
    throw error;
  }
  return data;
}

async function refresh() {
  if (!worldId()) {
    paint(null);
    return;
  }
  try {
    paint(await post({ action: 'read' }));
  } catch (error) {
    setStatus(error.message || t('Could not read this world\'s fate.'), 'Could not read this world\'s fate.');
  }
}

function close() {
  node('home-fate-panel')?.classList.add('hidden');
  node('btn-ruin-home')?.setAttribute('aria-pressed', 'false');
}

function chosen(name, fallback) {
  return document.querySelector(`input[name="${name}"]:checked`)?.value || fallback;
}

async function quote() {
  setStatus(t('Quote the cost'), 'Quote the cost');
  try {
    const data = await post({ action: 'quote' });
    const text = say(data.cost?.i18n?.text, data.cost?.text) || t('Quote the cost');
    setStatus(text);
  } catch (error) {
    setStatus(error.message, 'Could not ruin this world.');
  }
}

async function poll(jobId, token) {
  const wait = () => new Promise((resolve) => { setTimeout(resolve, 700); });
  for (let step = 0; step < 120 && token === polling; step += 1) {
    const response = await fetch(`/api/generate/status?world_id=${encodeURIComponent(jobId)}`);
    const body = await response.json().catch(() => ({}));
    if (token !== polling) return;
    if (body.status === 'completed') {
      const made = body.outputs?.world_id;
      const same = !made || made === worldId();
      setStatus(same ? t('The original was replaced. This world is the ruined one.')
        : t('Open the new world from the Library.'),
      same ? 'The original was replaced. This world is the ruined one.'
        : 'Open the new world from the Library.');
      document.dispatchEvent(new CustomEvent('cartovox:home-fate'));
      await refresh();
      return;
    }
    if (body.status === 'failed' || body.status === 'cancelled') {
      setStatus(say(body.i18n?.error, body.error) || t('Could not ruin this world.'),
        'Could not ruin this world.');
      return;
    }
    const stepText = say(body.i18n?.current_step, body.current_step);
    if (stepText) setStatus(stepText);
    await wait();
  }
}

async function apply() {
  const kind = chosen('home-fate-kind', 'ruined');
  const destination = chosen('home-fate-destination', 'new');
  setStatus(t('Writing the ruined world…'), 'Writing the ruined world…');
  try {
    const data = await post({
      action: 'apply',
      kind,
      destination,
      overwrite: destination === 'overwrite',
    });
    const jobId = data.world_id;
    if (!jobId) {
      setStatus(t('The ruined world is ready.'), 'The ruined world is ready.');
      return;
    }
    polling += 1;
    await poll(jobId, polling);
  } catch (error) {
    setStatus(error.message || t('Could not ruin this world.'), 'Could not ruin this world.');
  }
}

async function moveEpoch() {
  const slider = node('home-fate-epoch');
  const epoch = EPOCHS[Number(slider?.value)] || 'pioneer';
  try {
    paint(await post({ action: 'epoch', epoch }));
    document.dispatchEvent(new CustomEvent('cartovox:home-fate'));
  } catch (error) {
    setStatus(error.message || t('Could not ruin this world.'), 'Could not ruin this world.');
  }
}

function bind() {
  if (bound) return;
  bound = true;
  node('btn-close-home-fate')?.addEventListener('click', close);
  node('btn-home-fate-quote')?.addEventListener('click', () => { quote(); });
  node('btn-home-fate-apply')?.addEventListener('click', () => { apply(); });
  node('home-fate-epoch')?.addEventListener('change', () => { moveEpoch(); });
  window.addEventListener?.('atlas:interface-language-changed', () => { if (shown) paint(shown); });
}

export function toggle() {
  bind();
  const panel = node('home-fate-panel');
  const button = node('btn-ruin-home');
  if (!panel) return;
  const opening = panel.classList.contains('hidden');
  panel.classList.toggle('hidden', !opening);
  button?.setAttribute('aria-pressed', String(opening));
  if (opening) refresh();
  else close();
}
