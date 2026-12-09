/* A ruined or recovering home on a saved world.

The button in the Tools menu loads this module. It reads the sidecar, moves
a recovering world's epoch, quotes a copy, and starts the costed job. The
original stays unless the author chooses to replace it.
*/
const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
  ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

const EPOCHS = Object.freeze(['wasteland', 'pioneer', 'grass', 'recovered']);

function say(message, english) {
  if (globalThis.AtlasInterfaceLanguage?.say) return globalThis.AtlasInterfaceLanguage.say(message, english);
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

function setStatus(text) {
  const status = node('home-fate-status');
  if (!status) return;
  status.removeAttribute('data-i18n');
  status.textContent = text;
}

function paint(record) {
  shown = record;
  const line = node('home-fate-line');
  if (line) {
    const message = record?.i18n?.chronicle_line;
    const english = record?.chronicle_line || t('This world is still living.');
    line.textContent = say(message, english);
    line.removeAttribute('data-i18n');
    line.setAttribute('data-i18n-live', '');
  }
  const ring = node('btn-home-fate-ring');
  if (ring) {
    ring.hidden = !record?.ring_preset;
    ring.textContent = record?.kind === 'recovering' ? t('Backup colony ring') : t('Hubris ring');
  }
  const row = node('home-fate-epoch-row');
  const slider = node('home-fate-epoch');
  const recovering = Boolean(record?.present && record.kind === 'recovering');
  if (row) row.hidden = !recovering;
  if (recovering && slider) {
    const index = Math.max(0, EPOCHS.indexOf(record.epoch));
    slider.value = String(index);
    slider.setAttribute('aria-valuetext', epochLabel(record.epoch));
    const name = node('home-fate-epoch-name');
    if (name) {
      name.textContent = epochLabel(record.epoch);
      name.setAttribute('data-i18n', record.epoch === 'wasteland' ? 'Wasteland'
        : record.epoch === 'pioneer' ? 'Pioneer scrub'
          : record.epoch === 'grass' ? 'Grass and forest' : 'Recovered');
    }
  }
}

async function post(body, id = worldId()) {
  const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/home-fate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({lang: document.documentElement.lang, ...body}),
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
    const id = worldId();
    const record = await post({ action: 'read' }, id);
    if (id === worldId()) paint(record);
  } catch (error) {
    setStatus(error.message || t('Could not read this world\'s fate.'));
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
  setStatus(t('Quote the cost'));
  try {
    const data = await post({action: 'quote', destination: chosen('home-fate-destination', 'new'), ring: shown?.ring});
    const text = say(data.cost?.i18n?.text, data.cost?.text) || t('Quote the cost');
    setStatus(text);
  } catch (error) {
    setStatus(error.message);
  }
}

async function poll(jobId, token, id) {
  const wait = () => new Promise((resolve) => { setTimeout(resolve, 700); });
  while (token === polling && id === worldId()) {
    const response = await fetch(`/api/generate/status?world_id=${encodeURIComponent(jobId)}`);
    const body = await response.json().catch(() => ({}));
    if (token !== polling || id !== worldId()) return;
    if (!response.ok || !body.status || body.status === 'idle') throw new Error(say(body.i18n?.error, body.error) || t('Could not ruin this world.'));
    if (body.status === 'completed') {
      const made = body.outputs?.world_id;
      const same = made === id;
      setStatus(same ? t('The selected fate now applies to the original.')
        : t('Open the new world from the Library.'));
      if (same) notify(id);
      await refresh();
      return;
    }
    if (body.status === 'failed' || body.status === 'cancelled') {
      setStatus(say(body.i18n?.error, body.error) || t('Could not ruin this world.'));
      return;
    }
    const stepText = say(body.i18n?.current_step, body.current_step);
    if (stepText) setStatus(stepText);
    await wait();
  }
}

function notify(id) {
  document.dispatchEvent(new CustomEvent('cartovox:home-fate', {detail: {worldId: id}}));
}

async function apply() {
  const id = worldId();
  const submit = node('btn-home-fate-apply');
  if (submit.disabled) return;
  submit.disabled = true;
  const kind = chosen('home-fate-kind', 'ruined');
  const destination = chosen('home-fate-destination', 'new');
  setStatus(t('Saving…'));
  try {
    const data = await post({
      action: 'apply', ring: shown?.ring,
      kind,
      destination,
      overwrite: destination === 'overwrite',
    });
    if (id !== worldId()) return;
    const jobId = data.world_id;
    if (!jobId) {
      setStatus(t('Ready'));
      return;
    }
    polling += 1;
    await poll(jobId, polling, id);
  } catch (error) {
    setStatus(error.message || t('Could not ruin this world.'));
  } finally {
    submit.disabled = false;
  }
}

async function moveEpoch() {
  const slider = node('home-fate-epoch');
  const id = worldId();
  const previous = shown;
  const epoch = EPOCHS[Number(slider?.value)] || 'pioneer';
  slider.disabled = true;
  try {
    const record = await post({ action: 'epoch', epoch, ring: previous.ring }, id);
    if (id !== worldId()) return;
    paint({...previous, ...record});
    notify(id);
  } catch (error) {
    if (id === worldId()) { paint(previous); setStatus(error.message); }
  } finally {
    slider.disabled = false;
  }
}

function bind() {
  if (bound) return;
  bound = true;
  for (const input of document.querySelectorAll('[name="home-fate-destination"]')) {
    input.addEventListener('change', () => {
      const note = node('home-fate-destination-note');
      const key = input.value === 'overwrite' ? 'The selected fate will change the original.' : 'The original stays as it is.';
      note.setAttribute('data-i18n', key);
      note.textContent = t(key);
    });
  }
  node('btn-home-fate-ring')?.addEventListener('click', () => {
    if (shown?.ring_preset) document.dispatchEvent(new CustomEvent('cartovox:home-ring', {detail: {
      settings: {...shown.ring_preset, name: shown.kind === 'recovering' ? t('Backup colony ring') : t('Hubris ring')},
    }}));
  });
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
  if (opening) { paint(null); setStatus(''); refresh(); }
  else close();
}
